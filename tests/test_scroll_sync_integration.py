import pydicom
import pytest

from piriview.app.controller import ViewerController
from piriview.navigation.models import ScrollSyncState
from piriview.navigation.service import NavigationService
from test_mpr_dicom import write_spatial_series


def controller_with_sync(tmp_path, orientation="axial", enhanced=False):
    dataset_id = write_spatial_series(tmp_path / "first", enhanced=enhanced)
    other_id = write_spatial_series(tmp_path / "other")
    controller = ViewerController(NavigationService(5))
    controller.open_dicom_folder(tmp_path)
    for cell_id in (0, 1, 2):
        controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
    controller.assign_series_to_cell(other_id, cell_id=3)
    for cell_id in (0, 1):
        controller.set_orientation(cell_id, orientation)
        controller.set_scroll_sync_member(cell_id, True)
    controller.set_scroll_sync_member(3, True)
    controller.set_scroll_sync_enabled(True)
    controller.select_cell(2)
    return controller, dataset_id


@pytest.mark.parametrize("orientation,count", [("axial", 3), ("coronal", 4), ("sagittal", 5)])
@pytest.mark.parametrize("enhanced", [False, True])
def test_scroll_is_atomic_bounded_and_preserves_unrelated_cells(tmp_path, orientation, count, enhanced):
    controller, _ = controller_with_sync(tmp_path, orientation, enhanced)
    controller.apply_ct_window_preset(1, "Lung")
    before = [controller.navigation.state(i).snapshot() for i in (2, 3, 4)]
    observed = []
    controller.subscribe(lambda event: observed.append((event, tuple(
        controller.navigation.state(i).slice_index for i in (0, 1)
    ))))
    controller.step_slice(0, 999)
    assert len(observed) == 1
    assert observed[0][0].topic == "navigation_changed"
    assert observed[0][0].payload["changed_cells"] == (0, 1)
    assert observed[0][1] == (count - 1, count - 1)
    assert controller.active_cell_id() == 2
    assert controller.window_level_for_cell(1) == (-600, 1500)
    assert [controller.navigation.state(i).snapshot() for i in (2, 3, 4)] == before
    controller.step_slice(1, -999)
    assert [controller.viewport_frame(i).slice_index for i in (0, 1)] == [0, 0]
    assert controller.navigation.locator_source_cell_id() == 1


def test_next_scroll_aligns_exact_index_even_if_source_is_already_at_bound(tmp_path):
    controller, _ = controller_with_sync(tmp_path)
    controller.set_scroll_sync_enabled(False)
    controller.set_slice(0, 2)
    controller.set_slice(1, 0)
    controller.set_scroll_sync_enabled(True)
    assert controller.navigation.state(1).slice_index == 0
    controller.step_slice(0, 1)
    assert [controller.navigation.state(i).slice_index for i in (0, 1)] == [2, 2]


def test_sync_scroll_keeps_patient_point_fixed_and_locator_driven_by_source(tmp_path):
    controller, _ = controller_with_sync(tmp_path)
    controller.set_orientation(2, "coronal")
    controller.select_crosshair(0, 1, 2)
    selection = controller.navigation.crosshair()
    coronal = controller.navigation.state(2).snapshot()
    controller.step_slice(0, 1)
    assert controller.navigation.crosshair() == selection
    assert controller.viewport_overlay(0).crosshair is None
    assert controller.viewport_overlay(1).crosshair is None
    assert controller.viewport_overlay(2).crosshair is not None
    assert controller.viewport_overlay(2).locator.orientation == "axial"
    assert controller.navigation.locator_source_cell_id() == 0
    assert controller.navigation.state(2).snapshot() == coronal
    # Crosshair remains its own point action, including non-sync participants.
    sync = controller.navigation.scroll_sync()
    controller.select_crosshair(2, 2, 4)
    assert [controller.navigation.state(i).slice_index for i in (0, 1)] == [0, 0]
    assert controller.navigation.scroll_sync() == sync


def test_catalog_replacement_resets_membership_and_toggle(tmp_path):
    controller, _ = controller_with_sync(tmp_path)
    controller.open_dicom_folder(tmp_path)
    assert controller.navigation.scroll_sync() == ScrollSyncState()


def test_same_source_stack_sync_does_not_require_patient_geometry(tmp_path):
    dataset_id = write_spatial_series(tmp_path)
    for path in tmp_path.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        del ds.PixelSpacing
        ds.save_as(path, enforce_file_format=True)
    controller = ViewerController(NavigationService(2))
    controller.open_dicom_folder(tmp_path)
    for cell_id in (0, 1):
        controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        controller.set_scroll_sync_member(cell_id, True)
    assert not controller.crosshair_available(0)
    controller.set_scroll_sync_enabled(True)
    controller.step_slice(0, 1)
    assert [controller.viewport_frame(i).slice_index for i in (0, 1)] == [2, 2]
