from unittest.mock import patch

import numpy as np
import pytest

from piriview.core.slab import SlabMode, SlabSettings
from piriview.imaging.slab import project_slab
from piriview.navigation.service import NavigationService
from test_linked_spatial_tools import linked_controller


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
@pytest.mark.parametrize("explicit", [False, True])
def test_pet_ct_sync_maps_centre_planes_and_preserves_each_cells_slab(tmp_path, orientation, explicit):
    controller, ids = linked_controller(tmp_path, explicit=explicit, copies=True)
    configs = (SlabSettings(SlabMode.MIP, 4), SlabSettings(SlabMode.AVERAGE, 8),
               SlabSettings(), SlabSettings(SlabMode.MINIP, 2))
    for cell_id, settings in enumerate(configs):
        controller.set_orientation(cell_id, orientation)
        controller.set_slab(cell_id, settings)
        controller.set_scroll_sync_member(cell_id, True)
    controller.apply_ct_window_preset(0, "Lung")
    controller.set_pet_display_range(1, .1, 3)
    controller.set_scroll_sync_enabled(True)
    controller.select_cell(1)
    arrays = {i: controller.imaging.loaded_dataset(i).volume.copy() for i in ids}
    events = []
    controller.subscribe(events.append)
    for source, index, ct_index, pet_index in ((0, 6, 6, 3), (1, 1, 2, 1)):
        events.clear()
        controller.set_slice(source, index)
        assert len(events) == 1 and events[0].topic == "navigation_changed"
        assert tuple(controller.navigation.state(c).slice_index for c in range(4)) == (ct_index, pet_index, ct_index, pet_index)
        for cell, settings in enumerate(configs):
            assert controller.navigation.slab_settings(cell) == settings
        assert controller.active_cell_id() == 1
        assert controller.window_level_for_cell(0) == (-600, 1500)
        assert controller.navigation.state(1).pet_min == .1
        assert controller.navigation.state(1).pet_max == 3
    for dataset_id in ids:
        np.testing.assert_array_equal(controller.imaging.loaded_dataset(dataset_id).volume, arrays[dataset_id])


def test_display_only_slab_change_preserves_point_locators_and_other_cells(tmp_path):
    controller, _ = linked_controller(tmp_path)
    controller.set_orientation(1, "coronal")
    controller.select_crosshair(0, 2, 6)
    overlays = tuple(controller.viewport_overlay(c) for c in (0, 1))
    point = controller.navigation.crosshair()
    before = controller.navigation.snapshot()
    events = []
    controller.subscribe(events.append)
    controller.set_slab(0, SlabSettings(SlabMode.MIP, 4))
    assert [e.topic for e in events] == ["slab_changed"]
    assert tuple(controller.viewport_overlay(c) for c in (0, 1)) == overlays
    assert controller.navigation.crosshair() == point
    assert controller.navigation.snapshot()["cells"][1:] == before["cells"][1:]
    controller.set_slab(1, SlabSettings(SlabMode.AVERAGE, 8))
    controller.select_crosshair(0, 6, 2)
    # CT MIP includes brighter z=6, but the clicked point remains on centre z=4.
    assert controller.navigation.crosshair().patient_point == (2, 6, 4)
    assert controller.navigation.state(1).slice_index == 3
    assert controller.viewport_overlay(1).crosshair == pytest.approx((2, 1))
    assert controller.viewport_overlay(1).locator is not None


def test_hidden_cells_keep_slab_and_position_and_reassignment_resets_only_target(tmp_path):
    controller, ids = linked_controller(tmp_path, copies=True)
    config = SlabSettings(SlabMode.MINIP, 8)
    for cell in range(4):
        controller.set_slab(cell, config)
        controller.set_scroll_sync_member(cell, True)
    controller.set_scroll_sync_enabled(True)
    controller.set_visible_cells((0, 3))
    hidden = [controller.navigation.state(c).snapshot() for c in (1, 2)]
    assert controller.set_slab(1, SlabSettings()) is False
    controller.set_slice(0, 6)
    assert [controller.navigation.state(c).snapshot() for c in (1, 2)] == hidden
    assert controller.navigation.state(3).slice_index == 3
    controller.set_visible_cells((0, 1, 2, 3))
    assert controller.navigation.slab_settings(1) == config
    controller.set_orientation(0, "coronal")
    assert controller.navigation.slab_settings(0) == config
    controller.assign_series_to_cell(ids[1], cell_id=0)
    assert controller.navigation.slab_settings(0) == SlabSettings()
    assert controller.navigation.slab_settings(1) == config
    controller.open_dicom_folder(tmp_path)
    assert all(controller.navigation.slab_settings(c) == SlabSettings() for c in range(4))


def test_slab_cache_is_bounded_keyed_by_all_projection_inputs_and_cleared_on_reload(tmp_path):
    controller, ids = linked_controller(tmp_path)
    imaging = controller.imaging
    config = SlabSettings(SlabMode.MIP, 4)
    with patch("piriview.imaging.service.project_slab", wraps=project_slab) as calculate:
        first = imaging.slab_plane(ids[0], "axial", 0, config)
        assert imaging.slab_plane(ids[0], "axial", 0, config) is first
        assert calculate.call_count == 1
        for index in range(1, 9):
            imaging.slab_plane(ids[0], "axial", index, config)
        assert imaging.slab_plane(ids[0], "axial", 0, config) is not first
        count = calculate.call_count
        for dataset_id, orientation, settings in (
            (ids[1], "axial", config), (ids[0], "coronal", config),
            (ids[0], "axial", SlabSettings(SlabMode.MINIP, 4)),
            (ids[0], "axial", SlabSettings(SlabMode.MIP, 8)),
        ):
            imaging.slab_plane(dataset_id, orientation, 0, settings)
        assert calculate.call_count == count + 4
        controller.open_dicom_folder(tmp_path)
        imaging.slab_plane(ids[0], "axial", 0, config)
        assert calculate.call_count == count + 5


def test_navigation_context_roundtrip_preserves_slab_and_rejects_invalid_update_atomically():
    nav = NavigationService(2)
    nav.assign_series(0, 0, {"dataset_id": "synthetic", "slice": 4})
    nav.set_slab_settings(0, SlabSettings(SlabMode.MIP, 7.5))
    context = nav.context(0)
    restored = NavigationService(2)
    restored.import_context(0, context)
    assert restored.slab_settings(0) == nav.slab_settings(0)
    before = restored.snapshot()
    with pytest.raises(ValueError):
        restored.import_context(0, dict(context, slab_thickness_mm=float("nan")))
    assert restored.snapshot() == before
    restored.clear_cell(0)
    assert restored.slab_settings(0) == SlabSettings()
    with pytest.raises(ValueError):
        restored.set_slab_settings(0, SlabSettings(SlabMode.MIP, 5))


def test_slab_diagnostics_are_read_only_without_recalculating_projection(tmp_path):
    controller, ids = linked_controller(tmp_path)
    controller.set_slab(0, SlabSettings(SlabMode.MIP, 6))
    before = controller.navigation.snapshot()
    with patch("piriview.imaging.service.project_slab", side_effect=AssertionError("diagnostics projected pixels")):
        report = controller.series_details_report(ids[0])
    assert "Slab=MIP; requested thickness=6 mm" in report
    assert "navigation/tools use the centre plane" in report
    assert controller.navigation.snapshot() == before


def test_overlapping_slab_does_not_bypass_centre_coverage_guard(tmp_path):
    controller, _ = linked_controller(tmp_path, pet_options={"shape": (6, 5, 5), "origin": (0, 0, -2)})
    for cell in (0, 1):
        controller.set_slab(cell, SlabSettings(SlabMode.MIP, 20))
        controller.set_scroll_sync_member(cell, True)
    controller.set_scroll_sync_enabled(True)
    before = controller.navigation.state(0).snapshot()
    events = []
    controller.subscribe(events.append)
    controller.set_slice(1, 0)  # centre z=-2, though the thick PET slab overlaps CT
    assert controller.navigation.state(0).snapshot() == before
    assert events[-1].payload["sync_skipped"]
    controller.set_slice(1, 1)
    assert controller.navigation.state(0).slice_index == 0


@pytest.mark.parametrize("source_cell", [0, 1])
@pytest.mark.parametrize("target_plane", ["axial", "coronal", "sagittal"])
def test_slab_crosshair_uses_centre_point_in_both_series_and_all_target_planes(tmp_path, source_cell, target_plane):
    controller, _ = linked_controller(tmp_path)
    target_cell = 1 - source_cell
    controller.set_orientation(target_cell, target_plane)
    for cell in (0, 1):
        controller.set_slab(cell, SlabSettings(SlabMode.MIP, 8))
    row, column = (2, 6) if source_cell == 0 else (1, 3)
    assert controller.select_crosshair(source_cell, row, column)
    assert controller.navigation.crosshair().patient_point == (6, 2, 4)
    expected = ({"axial": 4, "coronal": 2, "sagittal": 6} if target_cell == 0
                else {"axial": 2, "coronal": 1, "sagittal": 3})
    assert controller.navigation.state(target_cell).slice_index == expected[target_plane]
