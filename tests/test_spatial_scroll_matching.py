from dataclasses import replace

import numpy as np
import pytest

from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.synchronization import SliceMatchReason as Reason, match_parallel_slice


CT = VolumeGeometry((0, 0, 0), (0, 0, 1), (0, 1, 0), (1, 0, 0), "frame")
PET = VolumeGeometry((0, 0, 0), (0, 0, 2), (0, 2, 0), (2, 0, 0), "frame")


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_different_grids_match_physical_positions_in_both_directions(axis):
    match = match_parallel_slice(CT, (9, 9, 9), axis, 6, PET, (5, 5, 5), axis)
    assert (match.reason, match.slice_index, match.distance_mm) == (Reason.MATCHED, 3, 0)
    reverse = match_parallel_slice(PET, (5, 5, 5), axis, 4, CT, (9, 9, 9), axis)
    assert (reverse.slice_index, reverse.distance_mm) == (8, 0)
    # Deterministic tie to the lower target index, including odd lower neighbours.
    for source_index in (3, 5, 7):
        tied = match_parallel_slice(CT, (9, 9, 9), axis, source_index, PET, (5, 5, 5), axis)
        assert (tied.slice_index, tied.distance_mm) == (source_index // 2, 1)


def test_antiparallel_stack_maps_reverse_indices():
    reversed_pet = replace(PET, origin=(0, 8, 8), slice_step=(0, 0, -2), row_step=(0, -2, 0))
    match = match_parallel_slice(CT, (9, 9, 9), 0, 6, reversed_pet, (5, 5, 5), 0)
    assert (match.slice_index, match.distance_mm) == (1, 0)


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_shared_oblique_rotation_and_translation_do_not_change_matching(axis):
    angle = np.deg2rad(27)
    rotation = np.array([[np.cos(angle), 0, np.sin(angle)], [0, 1, 0],
                         [-np.sin(angle), 0, np.cos(angle)]])
    def transformed(geometry):
        return VolumeGeometry((150, -80, 23), *(tuple(rotation @ step) for step in (
            geometry.slice_step, geometry.row_step, geometry.column_step)), "frame")
    match = match_parallel_slice(transformed(CT), (9, 9, 9), axis, 6,
                                 transformed(PET), (5, 5, 5), axis)
    assert match.slice_index == 3
    assert match.distance_mm == pytest.approx(0, abs=1e-10)


@pytest.mark.parametrize("target,reason", [
    (None, Reason.MISSING_GEOMETRY),
    (replace(PET, frame_of_reference_uid=""), Reason.MISSING_FRAME),
    (replace(PET, frame_of_reference_uid="other"), Reason.DIFFERENT_FRAME),
    (replace(PET, slice_step=(2, 0, 0), column_step=(0, 0, -2)), Reason.NONPARALLEL),
    (replace(PET, origin=(100, 0, 0)), Reason.OUTSIDE_COVERAGE),
    (replace(PET, origin=(0, 100, 0)), Reason.OUTSIDE_COVERAGE),
    (replace(PET, origin=(0, 0, 100)), Reason.OUTSIDE_COVERAGE),
])
def test_incompatible_geometry_never_returns_an_index(target, reason):
    result = match_parallel_slice(CT, (9, 9, 9), 0, 4, target, (5, 5, 5), 0)
    assert result.reason == reason
    assert result.slice_index is None and result.distance_mm is None


@pytest.mark.parametrize("z,expected", [(-1.02, None), (-1.0, 0), (0.0, 0),
                                        (8.0, 4), (9.0, 4), (9.02, None)])
def test_coverage_uses_half_voxel_support_without_clamping_distant_planes(z, expected):
    source = replace(CT, origin=(0, 0, z))
    match = match_parallel_slice(source, (9, 9, 9), 0, 0, PET, (5, 5, 5), 0)
    assert match.slice_index == expected
    assert match.reason == (Reason.MATCHED if expected is not None else Reason.OUTSIDE_COVERAGE)


def test_similar_but_tilted_normals_are_rejected():
    # The donor's 0.995 dot threshold would accept this 2-degree mismatch.
    angle = np.deg2rad(2)
    target = replace(PET, slice_step=(2*np.sin(angle), 0, 2*np.cos(angle)),
                     column_step=(2*np.cos(angle), 0, -2*np.sin(angle)))
    assert match_parallel_slice(CT, (9, 9, 9), 0, 4, target, (5, 5, 5), 0).reason == Reason.NONPARALLEL
