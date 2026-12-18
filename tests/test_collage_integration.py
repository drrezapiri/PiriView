import pytest

from piriview.rendering.overlays import ViewportOverlay
from test_scroll_sync_integration import controller_with_sync


@pytest.mark.parametrize("enhanced", [False, True])
def test_hidden_cells_are_isolated_from_scroll_point_and_stale_ui_intentions(tmp_path, enhanced):
    controller, dataset_id = controller_with_sync(tmp_path, enhanced=enhanced)
    nav = controller.navigation
    controller.set_orientation(2, "coronal")
    controller.select_crosshair(0, 2, 3)
    controller.select_cell(2)
    events = []
    controller.subscribe(events.append)
    controller.set_visible_cells((0,))
    assert len(events) == 1 and events[0].topic == "visible_cells_changed"
    assert events[0].cell_id == nav.active_cell_id() == 0
    assert nav.locator_source_cell_id() == 0
    hidden = [nav.state(i).snapshot() for i in (1, 2, 3, 4)]
    membership = nav.scroll_sync()
    controller.step_slice(0, 1)
    controller.select_crosshair(0, 0, 0)
    assert [nav.state(i).snapshot() for i in (1, 2, 3, 4)] == hidden
    assert nav.scroll_sync() == membership
    assert all(controller.viewport_overlay(i) == ViewportOverlay() for i in (1, 2, 3, 4))
    before = nav.snapshot()
    events.clear()
    controller.select_cell(1)
    controller.step_slice(1, -1)
    controller.set_slice(1, 0)
    controller.set_scroll_sync_member(1, False)
    assert not controller.select_crosshair(1, 1, 1)
    assert not controller.set_orientation(1, "sagittal")
    assert not controller.adjust_window_level(1, 50, 50)
    assert not controller.apply_ct_window_preset(1, "Lung")
    assert not controller.reset_window_level(1)
    with pytest.raises(ValueError, match="visible viewport"):
        controller.assign_series_to_cell(dataset_id, cell_id=1)
    assert nav.snapshot() == before and not events
    controller.set_visible_cells((0, 1, 2, 3))
    assert [nav.state(i).snapshot() for i in (1, 2, 3, 4)] == hidden
    assert nav.snapshot()["crosshair"] == before["crosshair"]
    assert controller.viewport_overlay(2).locator.orientation == "axial"
    controller.step_slice(0, 1)  # at bound; newly visible peer now aligns
    assert nav.state(1).slice_index == nav.state(0).slice_index == 2
    assert nav.state(2).snapshot() == hidden[1]
    controller.select_crosshair(0, 0, 0)
    assert nav.state(2).slice_index == 0


def test_visible_hover_source_survives_layout_change_and_hidden_source_is_replaced(tmp_path):
    controller, _ = controller_with_sync(tmp_path)
    controller.select_cell(0)
    controller.step_slice(1, 1)
    controller.set_visible_cells((0, 1))
    assert controller.navigation.locator_source_cell_id() == 1
    controller.set_visible_cells((0,))
    assert controller.navigation.locator_source_cell_id() == 0


def test_catalog_reset_clears_hidden_cells_but_preserves_layout_and_assignment_target(tmp_path):
    controller, dataset_id = controller_with_sync(tmp_path)
    controller.set_visible_cells((0,))
    controller.open_dicom_folder(tmp_path)
    assert controller.navigation.visible_cell_ids() == (0,)
    assert controller.active_cell_id() == 0
    assert not any(controller.navigation.state(i).assigned for i in range(5))
    controller.assign_series_to_cell(dataset_id)
    assert controller.viewport_frame(0).dataset_id == dataset_id
    assert controller.viewport_frame(1) is None
