import pytest

from piriview.app.controller import ViewerController
from piriview.navigation.models import CrosshairSelection, SliceTarget
from piriview.navigation.service import NavigationService
from test_mpr_dicom import write_spatial_series


def controller_with_views(tmp_path):
    dataset_id = write_spatial_series(tmp_path / "first")
    other_id = write_spatial_series(tmp_path / "second")
    controller = ViewerController(NavigationService(5))
    controller.open_dicom_folder(tmp_path)
    for cell_id, orientation in enumerate(("axial", "coronal", "sagittal")):
        controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        controller.set_orientation(cell_id, orientation)
    controller.assign_series_to_cell(other_id, cell_id=3)
    controller.select_cell(0)
    return controller, dataset_id, other_id


def test_crosshair_moves_same_dataset_views_atomically_preserving_wl_and_selection(tmp_path):
    controller, dataset_id, _ = controller_with_views(tmp_path)
    controller.apply_ct_window_preset(1, "Lung")
    untouched = [controller.navigation.state(i).snapshot() for i in (3, 4)]
    observations = []
    controller.subscribe(lambda event: observations.append((event, controller.navigation.snapshot())))
    assert controller.select_crosshair(0, 3, 4)
    selection = controller.navigation.crosshair()
    assert selection == CrosshairSelection(0, dataset_id, (12, 26, 34))
    assert [controller.navigation.state(i).slice_index for i in range(3)] == [1, 3, 4]
    assert [controller.navigation.state(i).orientation for i in range(3)] == ["axial", "coronal", "sagittal"]
    assert controller.window_level_for_cell(1) == (-600, 1500)
    assert controller.active_cell_id() == 0
    assert [controller.navigation.state(i).snapshot() for i in (3, 4)] == untouched
    assert len(observations) == 1
    event, snapshot = observations[0]
    assert event.topic == "crosshair_changed"
    assert event.payload["changed_cells"] == (1, 2)
    assert [cell["slice_index"] for cell in snapshot["cells"][:3]] == [1, 3, 4]
    assert controller.viewport_overlay(0).crosshair == (3, 4)
    assert controller.viewport_overlay(1).crosshair == (1, 4)
    assert controller.viewport_overlay(2).crosshair == (1, 3)
    assert controller.viewport_overlay(3).crosshair is None
    assert controller.viewport_overlay(4).crosshair is None


def test_scroll_hides_crosshair_on_adjacent_slice_and_locators_never_move_targets(tmp_path):
    controller, _, _ = controller_with_views(tmp_path)
    controller.select_crosshair(0, 3, 4)
    other_states = [controller.navigation.state(i).snapshot() for i in (0, 2, 3, 4)]
    controller.step_slice(1, -1)  # hovered coronal cell; selected cell remains axial
    assert controller.active_cell_id() == 0
    assert controller.navigation.locator_source_cell_id() == 1
    assert controller.viewport_overlay(1).crosshair is None
    assert controller.viewport_overlay(0).crosshair == (3, 4)
    snapshot = controller.navigation.snapshot()
    line = controller.viewport_overlay(0).locator
    assert line is not None and line.orientation == "coronal"
    assert sorted((line.start, line.end)) == [(2, -0.5), (2, 4.5)]
    assert controller.navigation.snapshot() == snapshot
    assert [controller.navigation.state(i).snapshot() for i in (0, 2, 3, 4)] == other_states
    controller.step_slice(1, 1)
    assert controller.viewport_overlay(1).crosshair == (1, 4)


def test_empty_selection_and_other_dataset_have_no_locator(tmp_path):
    controller, _, _ = controller_with_views(tmp_path)
    controller.select_cell(3)
    assert all(controller.viewport_overlay(i).locator is None for i in range(5))
    controller.select_cell(4)
    assert controller.navigation.locator_source_cell_id() is None
    assert all(controller.viewport_overlay(i).locator is None for i in range(5))
    snapshot = controller.navigation.snapshot()
    assert not controller.select_crosshair(4, 1, 1)
    assert not controller.select_crosshair(0, -10, 2)
    assert controller.navigation.snapshot() == snapshot


def test_same_orientation_target_moves_and_crosshair_position_is_remembered(tmp_path):
    controller, dataset_id, _ = controller_with_views(tmp_path)
    controller.assign_series_to_cell(dataset_id, cell_id=4)
    controller.step_slice(4, -1)
    controller.select_crosshair(0, 3, 4)
    assert controller.navigation.state(4).slice_index == 1
    assert controller.viewport_overlay(4).crosshair == (3, 4)
    assert controller.viewport_overlay(4).locator is None
    controller.set_orientation(1, "axial")
    controller.set_orientation(1, "coronal")
    assert controller.navigation.state(1).slice_index == 3
    assert controller.viewport_overlay(1).crosshair == (1, 4)


def test_context_import_of_another_dataset_invalidates_the_source_point(tmp_path):
    controller, _, other_id = controller_with_views(tmp_path)
    controller.select_crosshair(0, 1, 1)
    context = controller.navigation.context(0)
    context["dataset_id"] = other_id
    controller.navigation.import_context(0, context)
    assert controller.navigation.crosshair() is None


def test_clear_reassignment_and_catalog_replacement_remove_stale_points(tmp_path):
    controller, dataset_id, other_id = controller_with_views(tmp_path)
    controller.select_crosshair(0, 1, 1)
    controller.clear_crosshair()
    assert controller.navigation.crosshair() is None
    controller.select_crosshair(0, 1, 1)
    controller.assign_series_to_cell(other_id, cell_id=0)
    assert controller.navigation.crosshair() is None
    controller.assign_series_to_cell(dataset_id, cell_id=0)
    controller.select_crosshair(0, 1, 1)
    controller.navigation.clear_cell(0)
    assert controller.navigation.crosshair() is None
    controller.select_crosshair(1, 1, 1)
    controller.open_dicom_folder(tmp_path)
    assert controller.navigation.crosshair() is None
    assert controller.navigation.locator_source_cell_id() is None


@pytest.mark.parametrize("invalid", [
    SliceTarget(3, "axial", 1, 3),  # different dataset
    SliceTarget(4, "axial", 1, 3),  # empty
    SliceTarget(99, "axial", 1, 3),  # must not allocate a cell on rejection
    SliceTarget(1, "axial", 1, 3),  # would change orientation
    SliceTarget(1, "coronal", 4, 4),
    SliceTarget(0, "axial", 0, 3),  # duplicate source
])
def test_invalid_point_transaction_cannot_partially_move_cells(tmp_path, invalid):
    controller, dataset_id, _ = controller_with_views(tmp_path)
    snapshot = controller.navigation.snapshot()
    with pytest.raises(ValueError):
        controller.navigation.move_to_patient_point(
            CrosshairSelection(0, dataset_id, (10, 20, 30)),
            (SliceTarget(0, "axial", 0, 3), invalid),
        )
    assert controller.navigation.snapshot() == snapshot


def test_nonfinite_transaction_is_rejected_without_mutation(tmp_path):
    controller, dataset_id, _ = controller_with_views(tmp_path)
    snapshot = controller.navigation.snapshot()
    with pytest.raises(ValueError, match="finite"):
        controller.navigation.move_to_patient_point(
            CrosshairSelection(0, dataset_id, (float("nan"), 0, 0)),
            (SliceTarget(0, "axial", 0, 3),),
        )
    assert controller.navigation.snapshot() == snapshot
