from dataclasses import replace

import numpy as np
import pytest

from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.mpr import extract_plane
from piriview.imaging.spatial import crosshair_pixel, nearest_slice, patient_from_pixel, plane_intersection
from test_mpr import source_dataset


@pytest.mark.parametrize("orientation,index,pixel,patient", [
    ("axial", 1, (2, 4), (12, 24, 34)),
    ("coronal", 2, (0, 4), (12, 24, 38)),
    ("sagittal", 4, (2, 3), (12, 26, 30)),
    ("axial", 2, (1.25, 2.5), (11.25, 22.5, 38)),
])
def test_pixel_patient_roundtrip_preserves_asymmetric_physical_geometry(orientation, index, pixel, patient):
    loaded = source_dataset()
    point = patient_from_pixel(loaded, orientation, index, *pixel)
    assert point == pytest.approx(patient)
    assert nearest_slice(loaded, orientation, point) == index
    assert crosshair_pixel(loaded, orientation, index, point) == pytest.approx(pixel)
    row, column, distance = extract_plane(loaded, orientation, index).geometry.pixel_coordinates(point)
    assert (row, column, distance) == pytest.approx((*pixel, 0))


@pytest.mark.parametrize("orientation,expected", [("axial", 1), ("coronal", 2), ("sagittal", 4)])
def test_nearest_slice_and_single_plane_visibility(orientation, expected):
    loaded = source_dataset()
    point = (11.9, 24.4, 34)
    assert nearest_slice(loaded, orientation, point) == expected
    assert crosshair_pixel(loaded, orientation, expected, point) is not None
    assert crosshair_pixel(loaded, orientation, expected - 1, point) is None


def test_nearest_slice_ties_choose_lower_index_as_donor():
    loaded = source_dataset()
    assert nearest_slice(loaded, "axial", (10, 20, 32)) == 0
    assert nearest_slice(loaded, "axial", (10, 20, 32.0001)) == 1


@pytest.mark.parametrize("row,column", [(-0.51, 0), (0, 4.51), (3.51, 0), (np.nan, 0), (0, np.inf)])
def test_outside_image_and_nonfinite_input_do_not_create_points(row, column):
    assert patient_from_pixel(source_dataset(), "axial", 1, row, column) is None


def test_pixel_boundary_clamps_to_valid_center_and_outside_volume_is_rejected():
    loaded = source_dataset()
    assert patient_from_pixel(loaded, "axial", 0, -0.5, 4.5) == (12, 20, 30)
    assert nearest_slice(loaded, "axial", (12.26, 20, 34)) is None
    assert nearest_slice(loaded, "coronal", (10, 20, 100)) is None
    with pytest.raises(ValueError, match="finite"):
        nearest_slice(loaded, "axial", (0, 0, np.nan))


@pytest.mark.parametrize("source,source_index,target,target_index,expected", [
    ("axial", 0, "coronal", 2, ((2, -0.5), (2, 4.5))),
    ("axial", 2, "sagittal", 4, ((0, -0.5), (0, 3.5))),
    ("coronal", 3, "axial", 1, ((3, -0.5), (3, 4.5))),
    ("coronal", 3, "sagittal", 1, ((-0.5, 3), (2.5, 3))),
    ("sagittal", 4, "axial", 1, ((-0.5, 4), (3.5, 4))),
    ("sagittal", 4, "coronal", 1, ((-0.5, 4), (2.5, 4))),
])
def test_all_six_orthogonal_locator_directions(source, source_index, target, target_index, expected):
    loaded = source_dataset()
    source_plane = extract_plane(loaded, source, source_index)
    target_plane = extract_plane(loaded, target, target_index)
    line = plane_intersection(source_plane.geometry, target_plane.geometry, target_plane.pixels.shape)
    np.testing.assert_allclose(sorted(line), sorted(expected))


def test_oblique_volume_preserves_point_and_plane_intersection_semantics():
    loaded = source_dataset()
    angle = np.deg2rad(30)
    c, s = np.cos(angle), np.sin(angle)
    rotation = np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    frames = tuple(replace(frame,
        position=tuple(rotation @ frame.position),
        orientation=tuple(rotation @ np.array((1, 0, 0))) + tuple(rotation @ np.array((0, 1, 0))),
    ) for frame in loaded.frame_geometries)
    loaded = source_dataset(frames)
    point = patient_from_pixel(loaded, "sagittal", 4, 0, 3)
    np.testing.assert_allclose(point, rotation @ (12, 26, 38))
    assert crosshair_pixel(loaded, "axial", 2, point) == pytest.approx((3, 4))
    source, target = extract_plane(loaded, "axial", 1), extract_plane(loaded, "coronal", 2)
    line = plane_intersection(source.geometry, target.geometry, target.pixels.shape)
    np.testing.assert_allclose(sorted(line), [(1, -0.5), (1, 4.5)])


def test_parallel_coincident_and_outside_planes_do_not_draw_false_locators():
    target = PlaneGeometry((0, 0, 0), (0, 1, 0), (1, 0, 0))
    assert plane_intersection(target, target, (5, 5)) is None
    assert plane_intersection(replace(target, origin=(0, 0, 1)), target, (5, 5)) is None
    outside = PlaneGeometry((20, 0, 0), (0, 0, 1), (0, 1, 0))
    assert plane_intersection(outside, target, (5, 5)) is None


def test_general_intersection_clips_a_diagonal_line_without_axis_assumptions():
    target = PlaneGeometry((0, 0, 0), (0, 1, 0), (1, 0, 0))
    diagonal = PlaneGeometry((0, 0, 0), (0, 0, 1), (1, 1, 0))
    line = plane_intersection(diagonal, target, (4, 6))
    np.testing.assert_allclose(sorted(line), [(-0.5, -0.5), (3.5, 3.5)])


def test_missing_geometry_is_not_replaced_with_index_space():
    loaded = source_dataset(())
    assert patient_from_pixel(loaded, "axial", 0, 1, 1) is None
    assert nearest_slice(loaded, "axial", (0, 0, 0)) is None


def test_finite_source_footprint_removes_false_line_and_clips_partial_overlap():
    target = PlaneGeometry((-10, 0, -10), (0, 0, 1), (1, 0, 0))
    remote_source = PlaneGeometry((30, -2, 0), (0, 1, 0), (1, 0, 0))
    assert plane_intersection(remote_source, target, (21, 21)) is not None
    assert plane_intersection(remote_source, target, (21, 21), source_shape=(5, 5)) is None
    partial = replace(remote_source, origin=(0, -2, 0))
    line = plane_intersection(partial, target, (21, 21), source_shape=(5, 5))
    np.testing.assert_allclose(sorted(line), [(10, 9.5), (10, 14.5)])


def test_finite_oblique_source_clips_diagonal_to_both_footprints():
    target = PlaneGeometry((0, 0, 0), (0, 1, 0), (1, 0, 0))
    source = PlaneGeometry((1, 1, 0), (0, 0, 1), (1, 1, 0))
    line = plane_intersection(source, target, (4, 6), source_shape=(3, 2))
    np.testing.assert_allclose(sorted(line), [(.5, .5), (2.5, 2.5)])
