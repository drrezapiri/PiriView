"""Pure plane extraction, adapted from the original Nav2 MPR engine.

The source volume is (slice, row, column). Coronal and sagittal planes are
source-aligned, not resampled to world axes; the last source slice is at the
top, matching the donor. Patient geometry always follows the displayed pixels.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from piriview.imaging.geometry import PlaneGeometry, frame_basis
from piriview.imaging.models import LoadedImageDataset


ORIENTATIONS = ("axial", "coronal", "sagittal")


class MprGeometryError(ValueError):
    """Source pixels can be viewed, but cannot safely form this MPR plane."""


@dataclass(frozen=True)
class ImagePlane:
    pixels: np.ndarray
    orientation: str
    slice_index: int
    slice_count: int
    pixel_spacing: tuple[float, float]
    geometry: PlaneGeometry | None
    label: str


def normalize_orientation(orientation: str) -> str:
    result = str(orientation).strip().lower()
    if result not in ORIENTATIONS:
        raise ValueError(f"Unsupported MPR orientation: {orientation}")
    return result


def plane_count(dataset: LoadedImageDataset, orientation: str) -> int:
    orientation = normalize_orientation(orientation)
    if orientation != "axial" and dataset.mpr_geometry is None:
        raise MprGeometryError(dataset.mpr_unavailable_reason)
    return int(dataset.shape[ORIENTATIONS.index(orientation)])


def extract_plane(dataset: LoadedImageDataset, orientation: str, slice_index: int) -> ImagePlane:
    orientation = normalize_orientation(orientation)
    count = plane_count(dataset, orientation)
    index = int(slice_index)
    if not 0 <= index < count:
        raise IndexError(index)
    pixels = dataset.plane_pixels(orientation, index)
    geometry = None
    spacing = (1.0, 1.0)
    canonical = False
    if dataset.frame_geometries:
        frame = dataset.frame_geometries[index if orientation == "axial" else 0]
        canonical = (frame.orientation is not None and np.allclose(
            frame.orientation, (1, 0, 0, 0, 1, 0), rtol=0, atol=1e-4
        ))
    if orientation == "axial":
        if dataset.frame_geometries:
            frame = dataset.frame_geometries[index]
            try:
                origin, row, column = frame_basis(frame)
                geometry = PlaneGeometry(tuple(origin), tuple(row), tuple(column), frame.frame_of_reference_uid)
                spacing = (float(np.linalg.norm(row)), float(np.linalg.norm(column)))
            except ValueError:
                # Native source viewing remains available without valid MPR geometry.
                pass
        label = "Axial" if canonical else "Source plane"
    else:
        basis = dataset.mpr_geometry
        assert basis is not None  # checked by plane_count before any state change
        z_spacing, row_spacing, column_spacing = basis.spacing
        if orientation == "coronal":
            origin = basis.patient_point(dataset.slice_count - 1, index, 0)
            column = basis.column_step
            spacing = (z_spacing, column_spacing)
            label = "Coronal" if canonical else "Row reformat (source axes)"
        else:
            origin = basis.patient_point(dataset.slice_count - 1, 0, index)
            column = basis.row_step
            spacing = (z_spacing, row_spacing)
            label = "Sagittal" if canonical else "Column reformat (source axes)"
        geometry = PlaneGeometry(origin, tuple(-v for v in basis.slice_step), column, basis.frame_of_reference_uid)
    pixels = pixels.view()
    pixels.flags.writeable = False
    return ImagePlane(pixels, orientation, index, count, spacing, geometry, label)
