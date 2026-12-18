from dataclasses import replace

import numpy as np
import pytest

from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.mpr import MprGeometryError, extract_plane, plane_count


def source_dataset(geometries=None):
    z, y, x = np.indices((3, 4, 5))
    if geometries is None:
        geometries = tuple(FrameGeometry(
            (10, 20, 30 + 4 * index), (1, 0, 0, 0, 1, 0), (2, 0.5), "frame"
        ) for index in range(3))
    return LoadedImageDataset(
        "test", "CT", "Asymmetric phantom", (100 * z + 10 * y + x).astype(np.float32),
        frame_geometries=geometries,
    )


def test_planes_match_donor_voxel_order_and_keep_physical_aspect_and_origin():
    loaded = source_dataset()
    axial = extract_plane(loaded, "axial", 1)
    coronal = extract_plane(loaded, "coronal", 1)
    sagittal = extract_plane(loaded, "sagittal", 2)
    assert [plane_count(loaded, name) for name in ("axial", "coronal", "sagittal")] == [3, 4, 5]
    np.testing.assert_array_equal(axial.pixels, [
        [100, 101, 102, 103, 104], [110, 111, 112, 113, 114],
        [120, 121, 122, 123, 124], [130, 131, 132, 133, 134],
    ])
    np.testing.assert_array_equal(coronal.pixels, [
        [210, 211, 212, 213, 214], [110, 111, 112, 113, 114], [10, 11, 12, 13, 14],
    ])
    np.testing.assert_array_equal(sagittal.pixels, [
        [202, 212, 222, 232], [102, 112, 122, 132], [2, 12, 22, 32],
    ])
    assert axial.pixel_spacing == (2, 0.5)
    assert coronal.pixel_spacing == (4, 0.5)
    assert sagittal.pixel_spacing == (4, 2)
    assert axial.geometry.patient_point(3, 4) == (12, 26, 34)
    assert coronal.geometry.patient_point(2, 4) == (12, 22, 30)
    assert sagittal.geometry.patient_point(2, 3) == (11, 26, 30)
    assert sagittal.geometry.origin == (11, 20, 38)
    assert sagittal.geometry.frame_of_reference_uid == "frame"
    for plane in (axial, coronal, sagittal):
        assert np.shares_memory(plane.pixels, loaded.volume)
        with pytest.raises(ValueError):
            plane.pixels[0, 0] = 0


def test_oblique_source_axes_keep_patient_coordinates_and_are_not_mislabeled():
    angle = np.deg2rad(30)
    c, s = np.cos(angle), np.sin(angle)
    frames = tuple(FrameGeometry(
        (10, 20 - 4 * i * s, 30 + 4 * i * c),
        (1, 0, 0, 0, c, s), (2, 0.5), "oblique",
    ) for i in range(3))
    loaded = source_dataset(frames)
    assert loaded.mpr_geometry is not None
    plane = extract_plane(loaded, "coronal", 1)
    assert plane.label == "Row reformat (source axes)"
    np.testing.assert_allclose(plane.geometry.patient_point(2, 4), (12, 20 + 2*c, 30 + 2*s))
    assert plane.pixel_spacing == pytest.approx((4, 0.5))
    assert extract_plane(loaded, "axial", 0).label == "Source plane"


@pytest.mark.parametrize("changes,reason", [
    ({"position": None}, "ImagePositionPatient"),
    ({"orientation": None}, "ImageOrientationPatient"),
    ({"pixel_spacing": (0, 0.5)}, "invalid"),
    ({"pixel_spacing": (2, float("nan"))}, "invalid"),
    ({"position": (10, 20, float("inf"))}, "invalid"),
    ({"orientation": (1, 0, 0, 1, 0, 0)}, "orthonormal"),
    ({"pixel_spacing": (3, 0.5)}, "inconsistent"),
    ({"orientation": (-1, 0, 0, 0, -1, 0)}, "inconsistent"),
    ({"position": (10, 20, 30)}, "repeated"),
    ({"position": (10, 20, 35)}, "irregular"),
    ({"frame_of_reference_uid": "another-frame"}, "FrameOfReferenceUID"),
])
def test_unsupported_geometry_disables_mpr_but_keeps_source_view(changes, reason):
    frames = list(source_dataset().frame_geometries)
    frames[1] = replace(frames[1], **changes)
    loaded = source_dataset(tuple(frames))
    with pytest.raises(MprGeometryError, match=reason):
        extract_plane(loaded, "coronal", 1)
    assert extract_plane(loaded, "axial", 1).pixels.shape == (4, 5)


def test_sheared_stack_is_not_shown_as_an_orthogonal_volume():
    frames = tuple(replace(g, position=(10 + i, 20, 30 + 4*i))
                   for i, g in enumerate(source_dataset().frame_geometries))
    loaded = source_dataset(frames)
    with pytest.raises(MprGeometryError, match="sheared"):
        plane_count(loaded, "sagittal")


def test_single_slice_and_missing_geometry_do_not_invent_through_plane_spacing():
    for volume, frames in ((np.zeros((1, 4, 5)), source_dataset().frame_geometries[:1]),
                           (np.zeros((3, 4, 5)), ())):
        loaded = LoadedImageDataset("test", "CT", "test", volume, frame_geometries=frames)
        assert plane_count(loaded, "axial") == volume.shape[0]
        with pytest.raises(MprGeometryError):
            plane_count(loaded, "sagittal")


@pytest.mark.parametrize("orientation,index", [("axial", 3), ("coronal", 4), ("sagittal", 5), ("axial", -1)])
def test_plane_bounds_are_explicit(orientation, index):
    with pytest.raises(IndexError):
        extract_plane(source_dataset(), orientation, index)


def test_oblique_tool_is_not_silently_treated_as_a_supported_orientation():
    with pytest.raises(ValueError, match="Unsupported"):
        extract_plane(source_dataset(), "oblique", 0)
