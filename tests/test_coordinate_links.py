"""Pair-specific identity assertions; synthetic offset grids with different slice spacing."""

from dataclasses import replace

import numpy as np
import pytest
from pydicom.uid import generate_uid

from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.relationships import CoordinateLink
from piriview.imaging.synchronization import SliceMatchBasis, SliceMatchReason as Reason, match_parallel_slice
from sync_fixtures import write_sync_pair, write_sync_series
from test_pet_ct_sync_integration import controller_for_pair


SYNTHETIC_CT = VolumeGeometry((-256, -256, -512.0), (0, 0, 2.79),
                           (0, 1.0, 0), (1.0, 0, 0), "ct-frame")
SYNTHETIC_PET = VolumeGeometry((-320, -320, -513.9), (0, 0, 2.8),
                            (0, 2.5, 0), (2.5, 0, 0), "pet-frame")
SYNTHETIC_LINK = CoordinateLink("ct", "pet", "ct-frame", "pet-frame")


@pytest.mark.parametrize("source_index,expected,distance", [(0, 1, .9),
                                                           (227, 227, .37),
                                                           (467, 466, .03)
                                                           ])
def test_synthetic_ct_geometry_needs_explicit_pair_then_matches_physical_plane(source_index, expected, distance):
    args = (SYNTHETIC_CT, (468, 512, 512), 0, source_index, SYNTHETIC_PET, (467, 256, 256), 0)
    assert match_parallel_slice(*args).reason == Reason.DIFFERENT_FRAME
    match = match_parallel_slice(*args, coordinate_link=SYNTHETIC_LINK,
                                 source_dataset_id="ct", target_dataset_id="pet")
    assert match.reason == Reason.MATCHED
    assert match.basis == SliceMatchBasis.USER_COORDINATES
    assert match.slice_index == expected
    assert match.distance_mm == pytest.approx(distance, abs=2e-5)


def test_synthetic_pet_reverse_mapping_and_first_slice_outside_ct_coverage():
    def match(index):
        return match_parallel_slice(SYNTHETIC_PET, (467, 256, 256), 0, index, SYNTHETIC_CT, (468, 512, 512), 0,
                                    coordinate_link=SYNTHETIC_LINK, source_dataset_id="pet", target_dataset_id="ct")
    assert match(206).slice_index == 206
    assert match(206).distance_mm == pytest.approx(.16, abs=1e-6)
    assert match(0).reason == Reason.OUTSIDE_COVERAGE  # no donor-style distant edge clamp


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_synthetic_geometry_all_orientations_uses_patient_coordinates(axis):
    source_index = (227, 200, 300)[axis]
    match = match_parallel_slice(SYNTHETIC_CT, (468, 512, 512), axis, source_index,
                                 SYNTHETIC_PET, (467, 256, 256), axis, coordinate_link=SYNTHETIC_LINK,
                                 source_dataset_id="ct", target_dataset_id="pet")
    assert match.reason == Reason.MATCHED
    point = [233.5, 255.5, 255.5]
    point[axis] = source_index
    coordinate = SYNTHETIC_PET.voxel_coordinates(SYNTHETIC_CT.patient_point(*point))[axis]
    assert match.slice_index == min(range((467, 256, 256)[axis]), key=lambda i: (abs(i-coordinate), i))


@pytest.mark.parametrize("changes,source_id,target_id,reason", [
    ({}, "other-ct", "pet", Reason.DIFFERENT_FRAME),
    ({}, "ct", "other-pet", Reason.DIFFERENT_FRAME),
    ({"frame_of_reference_uid": "new-pet-frame"}, "ct", "pet", Reason.DIFFERENT_FRAME),
    ({"frame_of_reference_uid": ""}, "ct", "pet", Reason.MISSING_FRAME),
    ({"origin": (10000, 10000, 10000)}, "ct", "pet", Reason.OUTSIDE_COVERAGE),
    ({"slice_step": (0, 2.8, 0), "row_step": (0, 0, -2.5)}, "ct", "pet", Reason.NONPARALLEL),
])
def test_link_does_not_bypass_pair_identity_or_remaining_geometry_checks(changes, source_id, target_id, reason):
    result = match_parallel_slice(SYNTHETIC_CT, (468, 512, 512), 0, 227,
                                  replace(SYNTHETIC_PET, **changes), (467, 256, 256), 0,
                                  coordinate_link=SYNTHETIC_LINK, source_dataset_id=source_id, target_dataset_id=target_id)
    assert result.reason == reason
    assert result.slice_index is None


def test_link_cannot_supply_missing_volume_geometry():
    result = match_parallel_slice(None, (468, 512, 512), 0, 227, SYNTHETIC_PET, (467, 256, 256), 0,
                                  coordinate_link=SYNTHETIC_LINK, source_dataset_id="ct", target_dataset_id="pet")
    assert result.reason == Reason.MISSING_GEOMETRY


@pytest.mark.parametrize("enhanced", [False, True])
def test_pair_lifecycle_preserves_nav_display_pixels_and_metadata(tmp_path, enhanced):
    ids = write_sync_pair(tmp_path, enhanced_pet=enhanced, pet_options={"frame_uid": generate_uid()})
    controller = controller_for_pair(tmp_path, ids)
    controller.apply_ct_window_preset(0, "Lung")
    controller.set_pet_display_range(1, .1, 3)
    controller.select_crosshair(0, 2, 3)
    before = controller.navigation.snapshot()
    loaded = {i: controller.imaging.loaded_dataset(i) for i in ids}
    arrays = {i: loaded[i].volume.copy() for i in ids}
    geometries = {i: loaded[i].frame_geometries for i in ids}
    events = []
    controller.subscribe(events.append)
    option = controller.coordinate_link_options(0)[0]
    assert option.status.available and not option.status.linked
    controller.set_series_coordinate_link(option, True)
    assert controller.navigation.snapshot() == before
    assert [event.topic for event in events] == ["coordinate_links_changed"]
    assert "alignment assumed" in controller.series_details_report(ids[0])
    for orientation in ("axial", "coronal", "sagittal"):
        controller.set_orientation(0, orientation)
        controller.set_orientation(1, orientation)
        events.clear()
        controller.set_slice(0, 6)
        assert [controller.navigation.state(i).slice_index for i in (0, 1)] == [6, 3]
        assert len(events) == 1 and events[0].payload["changed_cells"] == (0, 1)
        assert "User-linked coordinates" in controller.scroll_sync_links(0)[0].description
        controller.set_slice(1, 1)
        assert controller.navigation.state(0).slice_index == 2
    for dataset_id in ids:
        assert controller.imaging.loaded_dataset(dataset_id) is loaded[dataset_id]
        assert loaded[dataset_id].frame_geometries == geometries[dataset_id]
        np.testing.assert_array_equal(loaded[dataset_id].volume, arrays[dataset_id])
    assert controller.window_level_for_cell(0) == (-600, 1500)
    assert controller.navigation.state(1).pet_min == .1
    controller.set_series_coordinate_link(controller.coordinate_link_options(1)[0], False)
    target = controller.navigation.state(1).snapshot()
    controller.set_slice(0, 6)
    assert controller.navigation.state(1).snapshot() == target
    assert "Frames of reference differ" in controller.scroll_sync_links(0)[0].description
    controller.set_series_coordinate_link(option, True)
    controller.open_dicom_folder(tmp_path)
    assert controller.imaging.coordinate_link(*ids) is None


def test_links_are_exact_pairs_not_frame_wide_or_transitive(tmp_path):
    ct_frame, pet_frame = generate_uid(), generate_uid()
    ids = tuple(write_sync_series(tmp_path / name, modality=modality, study_uid=generate_uid(), frame_uid=frame)
                for name, modality, frame in (("a", "CT", ct_frame), ("b", "PT", pet_frame),
                                               ("c", "CT", ct_frame), ("d", "PT", pet_frame)))
    controller = controller_for_pair(tmp_path, ids)
    controller.imaging.set_coordinate_link(ids[0], ids[1], True)
    controller.imaging.set_coordinate_link(ids[2], ids[1], True)
    for first, second, expected in ((0, 1, Reason.MATCHED), (2, 1, Reason.MATCHED),
                                     (0, 3, Reason.DIFFERENT_FRAME), (2, 3, Reason.DIFFERENT_FRAME)):
        assert controller.imaging.cross_series_slice_match(ids[first], "axial", 4, ids[second], "axial").reason == expected
    controller.imaging.clear()
    assert controller.imaging.coordinate_link(ids[0], ids[1]) is None


@pytest.mark.parametrize("change", ["hidden_source", "hidden_target", "reassigned_target", "reloaded", "reloaded_and_reassigned"])
def test_stale_dialog_requests_cannot_link_changed_or_hidden_views(tmp_path, change):
    ids = write_sync_pair(tmp_path, pet_options={"frame_uid": generate_uid()})
    controller = controller_for_pair(tmp_path, ids)
    option = controller.coordinate_link_options(0)[0]
    if change == "hidden_source":
        controller.navigation.set_visible_cells((1, 3))
    elif change == "hidden_target":
        controller.navigation.set_visible_cells((0, 3))
    elif change == "reassigned_target":
        controller.assign_series_to_cell(ids[0], cell_id=1)
    else:
        controller.open_dicom_folder(tmp_path)
        if change == "reloaded_and_reassigned":
            for cell_id, dataset_id in enumerate(ids):
                controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
    with pytest.raises(ValueError, match="changed"):
        controller.set_series_coordinate_link(option, True)
    assert controller.imaging.coordinate_link(*ids) is None


@pytest.mark.parametrize("pet_options,reason", [({}, "already share"),
                                               ({"frame_uid": ""}, "nonempty"),
                                               ({"modality": "MR"}, "PET/CT"),
                                               ({"shape": (1, 5, 5)}, "regular volume")])
def test_ineligible_pair_cannot_be_linked(tmp_path, pet_options, reason):
    ids = write_sync_pair(tmp_path, pet_options=pet_options)
    controller = controller_for_pair(tmp_path, ids)
    option = controller.coordinate_link_options(0)[0]
    assert not option.status.available
    with pytest.raises(ValueError, match=reason):
        controller.set_series_coordinate_link(option, True)
    assert controller.imaging.coordinate_link(*ids) is None


def test_only_visible_nonprefix_options_and_no_new_sync_membership(tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"frame_uid": generate_uid()})
    controller = controller_for_pair(tmp_path, (*ids, *ids))
    controller.navigation.set_visible_cells((0, 3))
    controller.set_scroll_sync_enabled(False)
    controller.set_scroll_sync_member(3, False)
    before = controller.navigation.snapshot()
    options = controller.coordinate_link_options(0)
    assert [o.target_cell_id for o in options] == [3]
    controller.set_series_coordinate_link(options[0], True)
    assert controller.navigation.snapshot() == before
    assert controller.scroll_sync_links(0) == ()
