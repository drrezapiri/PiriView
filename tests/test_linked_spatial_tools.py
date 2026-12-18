from itertools import permutations

import numpy as np
import pytest
from pydicom.uid import generate_uid

from piriview.imaging.relationships import CoordinateBasis
from piriview.navigation.models import CrosshairSelection, DatasetSliceTarget, SliceTarget
from sync_fixtures import write_sync_pair
from test_pet_ct_sync_integration import controller_for_pair


PLANES = ("axial", "coronal", "sagittal")
# The patient point (6, 2, 4) on grids with 1 mm CT / 2 mm PET spacing.
CT_VIEWS = {"axial": (4, 2, 6), "coronal": (2, 4, 6), "sagittal": (6, 4, 2)}
PET_VIEWS = {"axial": (2, 1, 3), "coronal": (1, 2, 3), "sagittal": (3, 2, 1)}


def linked_controller(folder, *, explicit=True, pet_options=None, copies=False):
    options = {"frame_uid": generate_uid()} if explicit else {}
    options.update(pet_options or {})
    ids = write_sync_pair(folder, enhanced_pet=True, pet_options=options)
    controller = controller_for_pair(folder, (*ids, *ids) if copies else ids)
    if explicit:
        controller.set_series_coordinate_link(controller.coordinate_link_options(0)[0], True)
    return controller, ids


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("source_cell", [0, 1])
@pytest.mark.parametrize("source_plane,target_plane", [(s, t) for s in PLANES for t in PLANES])
def test_crosshair_maps_each_series_grid_in_both_directions_without_scroll_sync(
    tmp_path, explicit, source_cell, source_plane, target_plane,
):
    controller, ids = linked_controller(tmp_path, explicit=explicit)
    target_cell = 1 - source_cell
    tables = (CT_VIEWS, PET_VIEWS)
    source_index, row, column = tables[source_cell][source_plane]
    target_index, target_row, target_column = tables[target_cell][target_plane]
    controller.set_scroll_sync_enabled(False)
    for cell in (0, 1):
        controller.set_scroll_sync_member(cell, False)
    controller.set_orientation(source_cell, source_plane)
    controller.set_orientation(target_cell, target_plane)
    controller.set_slice(source_cell, source_index)
    controller.set_slice(target_cell, 0)
    controller.apply_ct_window_preset(0, "Lung")
    controller.set_pet_display_range(1, .1, 2)
    controller.select_cell(target_cell)  # direct addressed input does not select a different cell
    before = controller.navigation.snapshot()
    arrays = {i: controller.imaging.loaded_dataset(i).volume.copy() for i in ids}
    observations = []
    controller.subscribe(lambda e: observations.append((e, controller.navigation.snapshot())))
    assert controller.select_crosshair(source_cell, row, column)
    assert controller.navigation.crosshair() == CrosshairSelection(source_cell, ids[source_cell], (6, 2, 4))
    assert controller.navigation.state(target_cell).slice_index == target_index
    assert controller.navigation.state(target_cell).orientation == target_plane
    assert controller.navigation.locator_source_cell_id() == source_cell
    assert controller.active_cell_id() == target_cell
    assert len(observations) == 1
    event, snapshot = observations[0]
    assert event.topic == "crosshair_changed" and event.payload["changed_cells"] == (target_cell,)
    assert snapshot["cells"][target_cell]["slice_index"] == target_index
    overlay = controller.viewport_overlay(target_cell)
    assert overlay.crosshair == pytest.approx((target_row, target_column))
    assert overlay.crosshair_assumed == explicit
    assert controller.viewport_overlay(source_cell).crosshair_assumed is False
    assert controller.window_level_for_cell(0) == (-600, 1500)
    assert controller.navigation.state(1).pet_min == .1
    assert controller.navigation.scroll_sync().enabled is False
    assert controller.navigation.snapshot()["cells"][2:] == before["cells"][2:]
    for dataset_id in ids:
        np.testing.assert_array_equal(controller.imaging.loaded_dataset(dataset_id).volume, arrays[dataset_id])


@pytest.mark.parametrize("source_cell", [0, 1])
@pytest.mark.parametrize("source_plane,target_plane", list(permutations(PLANES, 2)))
def test_locators_use_both_finite_image_geometries_and_never_move_views(tmp_path, source_cell, source_plane, target_plane):
    controller, ids = linked_controller(tmp_path)
    target_cell = 1 - source_cell
    tables = (CT_VIEWS, PET_VIEWS)
    controller.set_scroll_sync_enabled(False)
    for cell, orientation in ((source_cell, source_plane), (target_cell, target_plane)):
        controller.set_orientation(cell, orientation)
        controller.set_slice(cell, tables[cell][orientation][0])
    controller.select_cell(source_cell)
    before = controller.navigation.snapshot()
    events = []
    controller.subscribe(events.append)
    source = controller.imaging.plane(ids[source_cell], source_plane, tables[source_cell][source_plane][0])
    target = controller.imaging.plane(ids[target_cell], target_plane, tables[target_cell][target_plane][0])
    locator = controller.viewport_overlay(target_cell).locator
    assert locator is not None and locator.assumed_alignment
    assert locator.label.startswith("CT " if source_cell == 0 else "PT ")
    for pixel in (locator.start, locator.end):
        point = target.geometry.patient_point(*pixel)
        row, column, distance = source.geometry.pixel_coordinates(point)
        assert distance == pytest.approx(0, abs=1e-7)
        assert -.5 - 1e-7 <= row <= source.pixels.shape[0] - .5 + 1e-7
        assert -.5 - 1e-7 <= column <= source.pixels.shape[1] - .5 + 1e-7
        assert -.5 - 1e-7 <= pixel[0] <= target.pixels.shape[0] - .5 + 1e-7
        assert -.5 - 1e-7 <= pixel[1] <= target.pixels.shape[1] - .5 + 1e-7
    if source_cell == 0 and source_plane == "axial" and target_plane == "coronal":
        np.testing.assert_allclose(sorted((locator.start, locator.end)), [(2, -.25), (2, 4.25)])
    assert events == [] and controller.navigation.snapshot() == before


@pytest.mark.parametrize("pixel", [(0, 4), (4, 0), (8, 8)])
def test_outside_target_point_skips_peer_but_updates_valid_same_series_views(tmp_path, pixel):
    controller, ids = linked_controller(tmp_path, copies=True, pet_options={"shape": (3, 3, 3), "origin": (2, 2, 2)})
    controller.set_scroll_sync_enabled(False)
    controller.set_orientation(2, "coronal")
    controller.set_slice(0, 4)
    before = {cell: controller.navigation.state(cell).snapshot() for cell in (1, 3)}
    events = []
    controller.subscribe(events.append)
    assert controller.select_crosshair(0, *pixel)
    assert controller.navigation.state(2).slice_index == pixel[0]
    assert controller.viewport_overlay(0).crosshair == pytest.approx(pixel)
    for cell in (1, 3):
        assert controller.navigation.state(cell).snapshot() == before[cell]
        assert controller.viewport_overlay(cell).crosshair is None
    assert events[0].payload["crosshair_skipped"] == (
        (1, "Selected point is outside target coverage"), (3, "Selected point is outside target coverage"))


def test_remove_link_hides_cross_series_tools_without_erasing_source_point_or_moving_views(tmp_path):
    controller, ids = linked_controller(tmp_path)
    controller.set_orientation(1, "coronal")
    controller.select_crosshair(0, 2, 6)
    assert controller.viewport_overlay(1).crosshair is not None
    assert controller.viewport_overlay(1).locator is not None
    before = controller.navigation.snapshot()
    controller.set_series_coordinate_link(controller.coordinate_link_options(0)[0], False)
    assert controller.navigation.snapshot() == before
    assert controller.viewport_overlay(0).crosshair is not None
    assert controller.viewport_overlay(1).crosshair is None
    assert controller.viewport_overlay(1).locator is None
    controller.set_series_coordinate_link(controller.coordinate_link_options(0)[0], True)
    controller.open_dicom_folder(tmp_path)
    assert controller.navigation.crosshair() is None
    assert controller.viewport_overlay(1).locator is None
    assert controller.imaging.spatial_pair_basis(*ids) is None


def test_single_nearest_plane_marker_and_nonprefix_hidden_view_behavior(tmp_path):
    controller, ids = linked_controller(tmp_path, copies=True)
    controller.navigation.set_visible_cells((0, 3))
    controller.set_scroll_sync_enabled(False)
    controller.set_orientation(3, "coronal")
    hidden = [controller.navigation.state(c).snapshot() for c in (1, 2)]
    controller.select_crosshair(0, 2, 6)
    assert controller.viewport_overlay(3).crosshair == (2, 3)
    assert [controller.navigation.state(c).snapshot() for c in (1, 2)] == hidden
    assert controller.viewport_overlay(1).crosshair is None
    controller.step_slice(3, 1)
    assert controller.viewport_overlay(3).crosshair is None
    assert controller.viewport_overlay(0).crosshair is not None
    before = controller.navigation.snapshot()
    assert controller.viewport_overlay(0).locator is not None
    assert controller.navigation.snapshot() == before
    controller.navigation.set_visible_cells((1, 3))
    # A point remains meaningful after hiding its source, without moving hidden cells.
    assert controller.navigation.crosshair().dataset_id == ids[0]
    assert controller.viewport_overlay(1).crosshair == (1, 3)


@pytest.mark.parametrize("pet_options", [{"frame_uid": generate_uid()}, {"frame_uid": ""},
                                          {"shape": (1, 5, 5)}, {"modality": "MR"}])
def test_incompatible_cross_series_tools_never_move_or_overlay_peer(tmp_path, pet_options):
    ids = write_sync_pair(tmp_path, pet_options=pet_options)
    controller = controller_for_pair(tmp_path, ids)
    before = controller.navigation.state(1).snapshot()
    controller.select_crosshair(0, 2, 6)
    assert controller.navigation.state(1).snapshot() == before
    assert controller.viewport_overlay(1).crosshair is None
    assert controller.viewport_overlay(1).locator is None
    assert controller.imaging.spatial_pair_basis(*ids) is None


@pytest.mark.parametrize("failure", ["identity", "hidden", "orientation", "bounds", "fraction", "boolean", "duplicate", "source"])
def test_mapped_point_transaction_validates_all_targets_before_any_change(tmp_path, failure):
    controller, ids = linked_controller(tmp_path, copies=True)
    nav = controller.navigation
    target = DatasetSliceTarget(1, "axial", 1, 5, ids[1])
    source = CrosshairSelection(0, ids[0], (2, 2, 2))
    if failure == "identity":
        target = DatasetSliceTarget(1, "axial", 1, 5, "replaced-series")
    elif failure == "hidden":
        nav.set_visible_cells((0, 2))
    elif failure == "orientation":
        target = DatasetSliceTarget(1, "coronal", 1, 5, ids[1])
    elif failure == "bounds":
        target = DatasetSliceTarget(1, "axial", 5, 5, ids[1])
    elif failure == "fraction":
        target = DatasetSliceTarget(1, "axial", 1.5, 5, ids[1])
    elif failure == "boolean":
        target = DatasetSliceTarget(True, "axial", 1, 5, ids[1])
    elif failure == "source":
        source = CrosshairSelection(0, ids[1], (2, 2, 2))
    mapped = (target, target) if failure == "duplicate" else (target,)
    before = nav.snapshot()
    with pytest.raises(ValueError):
        nav.move_to_patient_point(source, (SliceTarget(0, "axial", 2, 9), SliceTarget(2, "axial", 2, 9)),
                                   mapped_targets=mapped)
    assert nav.snapshot() == before


def test_same_dataset_with_missing_frame_uid_retains_point_tools(tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"frame_uid": ""})
    controller = controller_for_pair(tmp_path, (ids[1], ids[1]))
    controller.set_orientation(1, "coronal")
    assert controller.imaging.spatial_pair_basis(ids[1], ids[1]) == CoordinateBasis.SAME_DATASET
    assert controller.select_crosshair(0, 1, 3)
    assert controller.viewport_overlay(1).crosshair is not None


@pytest.mark.parametrize("explicit", [False, True])
def test_different_source_axes_use_physical_points_and_plane_equations(tmp_path, explicit):
    controller, ids = linked_controller(tmp_path, explicit=explicit,
                                        pet_options={"origin": (8, 0, 0), "orientation": (0, 1, 0, -1, 0, 0)})
    controller.set_scroll_sync_enabled(False)
    controller.set_orientation(1, "coronal")
    assert controller.select_crosshair(0, 2, 6)
    assert controller.navigation.state(1).slice_index == 1
    assert controller.viewport_overlay(1).crosshair == (2, 1)
    controller.set_orientation(0, "coronal")
    controller.set_slice(0, 2)
    # Both are labelled coronal, but these source axes intersect physically.
    locator = controller.viewport_overlay(1).locator
    assert locator is not None
    np.testing.assert_allclose(sorted((locator.start, locator.end)), [(-.25, 1), (4.25, 1)])
    # These differently labelled planes are physically coincident: no unique line.
    controller.set_orientation(1, "sagittal")
    controller.set_slice(1, 1)
    controller.select_cell(0)
    assert controller.viewport_overlay(1).locator is None
