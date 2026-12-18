import numpy as np
import pytest

from piriview.app.controller import ViewerController
from piriview.core.display import PetColormap, PetDisplay
from piriview.navigation.service import NavigationService
from piriview.rendering.pet import default_pet_range
from test_mpr_dicom import write_spatial_series
from test_pet_loading import write_pet_series


def pet_controller(tmp_path, *, enhanced=False):
    pet_id = write_pet_series(tmp_path / "pet", enhanced=enhanced)
    ct_id = write_spatial_series(tmp_path / "ct")
    controller = ViewerController(NavigationService(4))
    controller.open_dicom_folder(tmp_path)
    for cell_id in (0, 1, 2):
        controller.assign_series_to_cell(pet_id, cell_id=cell_id)
    controller.assign_series_to_cell(ct_id, cell_id=3)
    controller.set_orientation(2, "coronal")
    controller.select_cell(0)
    return controller, pet_id, ct_id


@pytest.mark.parametrize("enhanced", [False, True])
def test_pet_updates_are_exact_cell_atomic_and_keep_pixels_and_navigation_intact(tmp_path, enhanced):
    controller, pet_id, _ = pet_controller(tmp_path, enhanced=enhanced)
    nav = controller.navigation
    loaded = controller.imaging.loaded_dataset(pet_id)
    volume = loaded.volume.copy()
    before = nav.snapshot()
    events = []
    controller.subscribe(events.append)
    assert controller.set_pet_display_range(1, .0001, .01)
    assert len(events) == 1 and events[0].cell_id == 1 and events[0].topic == "display_changed"
    assert controller.set_pet_colormap(1, PetColormap.INVERSE_GRAY)
    assert nav.pet_display(1) == PetDisplay(.0001, .01, PetColormap.INVERSE_GRAY)
    for cell_id in (0, 2, 3):
        assert nav.state(cell_id).snapshot() == before["cells"][cell_id]
    for field in ("orientation", "slice_index", "orientation_indices", "window_center", "window_width",
                  "zoom", "pan", "series_index"):
        assert nav.state(1).snapshot()[field] == before["cells"][1][field]
    assert nav.active_cell_id() == 0 and nav.locator_source_cell_id() == before["locator_source_cell_id"]
    assert controller.viewport_frame(1).pet_units == "Bq/mL"
    assert controller.imaging.loaded_dataset(pet_id) is loaded
    np.testing.assert_array_equal(loaded.volume, volume)
    assert controller.reset_pet_display_range(1)
    assert nav.pet_display(1) == PetDisplay(*default_pet_range(volume), PetColormap.INVERSE_GRAY)


@pytest.mark.parametrize("action", ["reversed", "nan", "colormap", "hidden", "ct", "empty", "unknown"])
def test_rejected_pet_commands_have_no_state_or_event_side_effects(tmp_path, action):
    controller, _, _ = pet_controller(tmp_path)
    nav = controller.navigation
    if action == "hidden":
        controller.set_visible_cells((0,))
    elif action == "empty":
        nav.clear_cell(1)
    before = nav.snapshot()
    events = []
    controller.subscribe(events.append)
    if action in {"reversed", "nan", "colormap"}:
        with pytest.raises(ValueError):
            if action == "colormap":
                controller.set_pet_colormap(1, "unknown")
            else:
                controller.set_pet_display_range(1, 3 if action == "reversed" else float("nan"), 2)
    else:
        cell_id = {"ct": 3, "unknown": 99}.get(action, 1)
        assert not controller.set_pet_display_range(cell_id, 0, 2)
        assert not controller.set_pet_colormap(cell_id, PetColormap.HOT)
        assert not controller.reset_pet_display_range(cell_id)
    assert nav.snapshot() == before and not events


def test_navigation_service_rejects_nonpet_or_hidden_display_targets(tmp_path):
    controller, _, _ = pet_controller(tmp_path)
    nav = controller.navigation
    nav.set_visible_cells((0, 3))
    before = nav.snapshot()
    for cell_id in (1, 3, 99):
        with pytest.raises(ValueError):
            nav.set_pet_display(cell_id, PetDisplay(0, 10))
        assert nav.snapshot() == before


def test_mpr_sync_crosshair_and_layout_changes_preserve_pet_display_and_do_not_link_ct(tmp_path):
    controller, _, _ = pet_controller(tmp_path)
    nav = controller.navigation
    controller.set_pet_display_range(0, 0, 10)
    controller.set_pet_display_range(1, 1, 4)
    controller.set_pet_colormap(1, PetColormap.RAINBOW)
    display = [nav.pet_display(i) for i in (0, 1, 2)]
    ct = nav.state(3).snapshot()
    for cell_id in range(4):
        controller.set_scroll_sync_member(cell_id, True)
    controller.set_scroll_sync_enabled(True)
    controller.step_slice(0, 1)
    assert [nav.state(i).slice_index for i in (0, 1)] == [2, 2]
    assert nav.state(3).snapshot() == ct
    controller.select_crosshair(0, 1, 2)
    controller.set_orientation(1, "sagittal")
    controller.step_slice(1, 1)
    controller.set_orientation(1, "axial")
    assert nav.state(1).slice_index == 2
    for visible in ((0,), (0, 1), (0, 1, 2), (0, 1, 2, 3)):
        controller.set_visible_cells(visible)
        assert [nav.pet_display(i) for i in (0, 1, 2)] == display
    assert nav.state(3).snapshot() == ct
    assert not controller.apply_ct_window_preset(0, "Lung")
    assert not controller.adjust_window_level(0, 10, 10)


def test_reassignment_and_catalog_reset_clear_pet_state_without_leaking_colormaps(tmp_path):
    controller, pet_id, ct_id = pet_controller(tmp_path)
    nav = controller.navigation
    controller.set_pet_colormap(0, PetColormap.RAINBOW)
    controller.set_pet_display_range(0, 2, 3)
    controller.assign_series_to_cell(ct_id, cell_id=0)
    assert nav.pet_display(0) is None
    assert controller.viewport_frame(0).pet_units == ""
    controller.assign_series_to_cell(pet_id, cell_id=0)
    assert nav.pet_display(0).colormap == PetColormap.HOT
    assert nav.pet_display(0).minimum == 0
    controller.set_visible_cells((0,))
    controller.open_dicom_folder(tmp_path)
    assert nav.visible_cell_ids() == (0,)
    assert all(nav.pet_display(i) is None for i in range(4))
