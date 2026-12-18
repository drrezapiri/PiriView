"""Native-grid slab projection, adapted from the donor's regular-volume path.

Samples whose centres lie within half the requested thickness are included.
Projection changes intensities only; geometry always describes the centre plane.
"""

from dataclasses import dataclass, replace
import math
import warnings

import numpy as np

from piriview.core.slab import SlabMode, SlabSettings
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.mpr import ImagePlane, MprGeometryError, ORIENTATIONS, extract_plane


@dataclass(frozen=True)
class SlabExtent:
    settings: SlabSettings
    first_index: int
    last_index: int
    spacing_mm: float
    clipped: bool

    @property
    def sample_count(self) -> int:
        return self.last_index - self.first_index + 1

    @property
    def sample_span_mm(self) -> float:
        """Distance between first/last sample centres, not acquisition thickness."""
        return (self.last_index - self.first_index) * self.spacing_mm


@dataclass(frozen=True)
class SlabProjection:
    plane: ImagePlane
    extent: SlabExtent | None


def project_slab(dataset: LoadedImageDataset, orientation: str, slice_index: int,
                 settings: SlabSettings) -> SlabProjection:
    centre = extract_plane(dataset, orientation, slice_index)
    if settings.mode == SlabMode.OFF:
        return SlabProjection(centre, None)
    if not isinstance(dataset, LoadedImageDataset):
        raise MprGeometryError("Slab needs scalar image values; segmentation canvases and RGB images are not intensity volumes")
    if dataset.mpr_geometry is None:
        raise MprGeometryError("Slab needs a validated regular volume. " + dataset.mpr_unavailable_reason)
    axis = ORIENTATIONS.index(centre.orientation)
    spacing = dataset.mpr_geometry.spacing[axis]
    # Match donor selection on the existing lattice; no resampling/padding.
    radius = int(math.floor(settings.thickness_mm / (2 * spacing) + 1e-6))
    index, count = centre.slice_index, centre.slice_count
    first, last = max(0, index - radius), min(count - 1, index + radius)
    bounds = [slice(None)] * 3
    bounds[axis] = slice(first, last + 1)
    samples = dataset.volume[tuple(bounds)]
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="All-NaN slice encountered", category=RuntimeWarning)
        warnings.filterwarnings("ignore", message="Mean of empty slice", category=RuntimeWarning)
        if settings.mode == SlabMode.MIP:
            pixels = np.nanmax(samples, axis=axis)
        elif settings.mode == SlabMode.MINIP:
            pixels = np.nanmin(samples, axis=axis)
        else:
            # Accumulate in float64 so a thick slab cannot overflow a float32 sum.
            pixels = np.nanmean(samples, axis=axis, dtype=np.float64)
    if centre.orientation != "axial":
        pixels = pixels[::-1, :]
    pixels = np.ascontiguousarray(pixels, dtype=np.float32)
    pixels.flags.writeable = False
    extent = SlabExtent(settings, first, last, spacing,
                        index - radius < 0 or index + radius >= count)
    return SlabProjection(replace(centre, pixels=pixels), extent)
