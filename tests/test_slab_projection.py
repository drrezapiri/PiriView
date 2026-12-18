from dataclasses import replace

import numpy as np
import pytest

from piriview.core.slab import SlabMode, SlabSettings
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.mpr import MprGeometryError, extract_plane, ORIENTATIONS
from piriview.imaging.slab import project_slab
from test_mpr import source_dataset


MODES = (SlabMode.MIP, SlabMode.MINIP, SlabMode.AVERAGE)


@pytest.mark.parametrize("orientation", ORIENTATIONS)
@pytest.mark.parametrize("mode,expected_index", [(SlabMode.MIP, 2), (SlabMode.MINIP, 0), (SlabMode.AVERAGE, 1)])
def test_anisotropic_slab_reduces_source_values_and_keeps_centre_geometry(orientation, mode, expected_index):
    dataset = source_dataset()
    before = dataset.volume.copy()
    axis = ORIENTATIONS.index(orientation)
    spacing = (4, 2, .5)[axis]
    result = project_slab(dataset, orientation, 1, SlabSettings(mode, 2 * spacing))
    expected = extract_plane(dataset, orientation, expected_index)
    centre = extract_plane(dataset, orientation, 1)
    np.testing.assert_array_equal(result.plane.pixels, expected.pixels)
    assert result.plane.geometry == centre.geometry
    assert result.plane.pixel_spacing == centre.pixel_spacing
    assert result.plane.slice_index == 1 and result.plane.slice_count == centre.slice_count
    assert result.extent.sample_count == 3
    assert result.extent.sample_span_mm == 2 * spacing
    assert not result.extent.clipped
    assert result.plane.pixels.dtype == np.float32
    assert not np.shares_memory(result.plane.pixels, dataset.volume)
    with pytest.raises(ValueError):
        result.plane.pixels[0, 0] = 0
    np.testing.assert_array_equal(dataset.volume, before)


@pytest.mark.parametrize("orientation", ORIENTATIONS)
@pytest.mark.parametrize("at_end", [False, True])
def test_edge_slab_clips_without_recentring_padding_or_moving_navigation(orientation, at_end):
    dataset = source_dataset()
    axis = ORIENTATIONS.index(orientation)
    count, spacing = dataset.volume.shape[axis], dataset.mpr_geometry.spacing[axis]
    index = count - 1 if at_end else 0
    peer_index = index - 1 if at_end else 1
    result = project_slab(dataset, orientation, index, SlabSettings(SlabMode.AVERAGE, 2 * spacing))
    centre, peer = extract_plane(dataset, orientation, index), extract_plane(dataset, orientation, peer_index)
    np.testing.assert_array_equal(result.plane.pixels, (centre.pixels + peer.pixels) / 2)
    assert result.plane.geometry == centre.geometry and result.plane.slice_index == index
    assert result.extent.clipped and result.extent.sample_count == 2
    assert result.extent.sample_span_mm == spacing


@pytest.mark.parametrize("orientation", ORIENTATIONS)
def test_thin_slab_is_one_sample_and_large_slab_is_bounded(orientation):
    dataset = source_dataset()
    axis = ORIENTATIONS.index(orientation)
    spacing = dataset.mpr_geometry.spacing[axis]
    thin = project_slab(dataset, orientation, 1, SlabSettings(SlabMode.MIP, spacing))
    np.testing.assert_array_equal(thin.plane.pixels, extract_plane(dataset, orientation, 1).pixels)
    assert thin.extent.sample_count == 1 and thin.extent.sample_span_mm == 0
    thick = project_slab(dataset, orientation, 1, SlabSettings(SlabMode.MIP, 1000))
    assert thick.extent.sample_count == dataset.volume.shape[axis]
    assert thick.extent.clipped


@pytest.mark.parametrize("mode", MODES)
def test_nan_samples_are_omitted_but_all_nan_pixels_stay_missing(mode):
    source = source_dataset()
    pixels = np.ones(source.volume.shape, dtype=np.float32)
    pixels[:, 0, 0] = np.nan
    pixels[0, 1, 1] = np.nan
    dataset = replace(source, volume=pixels)
    result = project_slab(dataset, "axial", 1, SlabSettings(mode, 8))
    assert np.isnan(result.plane.pixels[0, 0])
    assert result.plane.pixels[1, 1] == 1


def test_average_accumulation_does_not_overflow_finite_float32_values():
    source = source_dataset()
    dataset = replace(source, volume=np.full(source.volume.shape, 2e38, dtype=np.float32))
    result = project_slab(dataset, "axial", 1, SlabSettings(SlabMode.AVERAGE, 8))
    assert np.all(np.isfinite(result.plane.pixels))
    np.testing.assert_array_equal(result.plane.pixels, dataset.volume[1])


@pytest.mark.parametrize("orientation", ORIENTATIONS)
def test_rotated_regular_source_uses_own_axes_and_spacing(orientation):
    source = source_dataset()
    frames = tuple(replace(g, position=(10, 20 - 4*i, 30), orientation=(1, 0, 0, 0, 0, 1))
                   for i, g in enumerate(source.frame_geometries))
    rotated = replace(source, frame_geometries=frames)
    settings = SlabSettings(SlabMode.MIP, 8)
    actual = project_slab(rotated, orientation, 1, settings)
    expected = project_slab(source, orientation, 1, settings)
    np.testing.assert_array_equal(actual.plane.pixels, expected.plane.pixels)
    assert actual.plane.geometry == extract_plane(rotated, orientation, 1).geometry


@pytest.mark.parametrize("invalid", ["missing", "irregular", "single"])
def test_invalid_volume_rejects_slab_but_preserves_native_off_view(invalid):
    source = source_dataset()
    if invalid == "missing":
        dataset = replace(source, frame_geometries=())
    elif invalid == "irregular":
        frames = list(source.frame_geometries)
        frames[1] = replace(frames[1], position=(10, 20, 35))
        dataset = replace(source, frame_geometries=tuple(frames))
    else:
        dataset = LoadedImageDataset("one", "CT", "One plane", source.volume[:1],
                                     frame_geometries=source.frame_geometries[:1])
    assert dataset.mpr_geometry is None
    with pytest.raises(MprGeometryError, match="validated regular volume"):
        project_slab(dataset, "axial", 0, SlabSettings(SlabMode.MIP, 10))
    result = project_slab(dataset, "axial", 0, SlabSettings())
    assert result.extent is None and np.shares_memory(result.plane.pixels, dataset.volume)


@pytest.mark.parametrize("value", [0, -.1, .01, 1000.1, float("nan"), float("inf"), True])
def test_invalid_requested_thickness_is_rejected(value):
    with pytest.raises(ValueError):
        SlabSettings(SlabMode.MIP, value)


def test_unknown_projection_mode_is_not_silently_coerced_to_average():
    with pytest.raises(ValueError):
        SlabSettings("Std Dev", 10)
