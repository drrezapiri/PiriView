"""Patient-point mapping and plane intersections, independent of UI/navigation.

The donor's source-axis convention and single-nearest-plane crosshair visibility
are preserved. General plane equations also handle oblique source bases without
pretending that their intersections are aligned to patient LPS axes.
"""

from __future__ import annotations

from itertools import combinations
from math import floor

import numpy as np

from piriview.imaging.geometry import PlaneGeometry, Vector3
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.mpr import ORIENTATIONS, extract_plane, normalize_orientation


PixelPoint = tuple[float, float]  # row, column, with integer pixel centers
PixelLine = tuple[PixelPoint, PixelPoint]


def _inside(values, shape) -> bool:
    return all(np.isfinite(value) and -0.5 - 1e-7 <= value <= size - 0.5 + 1e-7
               for value, size in zip(values, shape))


def patient_from_pixel(
    dataset: LoadedImageDataset, orientation: str, slice_index: int,
    row: float, column: float,
) -> Vector3 | None:
    if dataset.mpr_geometry is None:
        return None
    plane = extract_plane(dataset, orientation, slice_index)
    if not _inside((row, column), plane.pixels.shape):
        return None
    row = float(np.clip(row, 0, plane.pixels.shape[0] - 1))
    column = float(np.clip(column, 0, plane.pixels.shape[1] - 1))
    return plane.geometry.patient_point(row, column)


def nearest_slice(
    dataset: LoadedImageDataset, orientation: str, point: Vector3,
) -> int | None:
    orientation = normalize_orientation(orientation)
    basis = dataset.mpr_geometry
    if basis is None:
        return None
    coordinates = basis.voxel_coordinates(point)
    if not _inside(coordinates, dataset.shape):
        return None
    axis = ORIENTATIONS.index(orientation)
    value = float(np.clip(coordinates[axis], 0, dataset.shape[axis] - 1))
    # As in the donor's distance/index minimum, exact ties select the lower index.
    return max(0, min(floor(value + 0.5 - 1e-9), dataset.shape[axis] - 1))


def crosshair_pixel(
    dataset: LoadedImageDataset, orientation: str, slice_index: int, point: Vector3,
) -> PixelPoint | None:
    # Do not project the crosshair onto neighboring parallel slices (donor v358).
    if nearest_slice(dataset, orientation, point) != slice_index:
        return None
    plane = extract_plane(dataset, orientation, slice_index)
    row, column, _distance = plane.geometry.pixel_coordinates(point)
    if not _inside((row, column), plane.pixels.shape):
        return None
    return (float(np.clip(row, 0, plane.pixels.shape[0] - 1)),
            float(np.clip(column, 0, plane.pixels.shape[1] - 1)))


def plane_intersection(
    source: PlaneGeometry, target: PlaneGeometry, target_shape: tuple[int, int],
    *, source_shape: tuple[int, int] | None = None,
) -> PixelLine | None:
    """Clip a source plane's visual intersection to the target image rectangle.

    Coordinates describe pixel centers; the image boundary is half a pixel beyond
    the first/last center. Parallel or coincident planes have no unique line.
    The caller must establish dataset/frame compatibility before using this math.
    With source_shape, clip to both finite image rectangles, so a cross-series
    locator cannot imply coverage beyond the source image's field of view.
    """
    height, width = target_shape
    if height < 1 or width < 1:
        return None
    normal = np.cross(source.row_step, source.column_step)
    length = float(np.linalg.norm(normal))
    if not np.isfinite(length) or length < 1e-12:
        return None
    normal = normal / length
    a = float(np.dot(normal, target.row_step))
    b = float(np.dot(normal, target.column_step))
    d = float(np.dot(normal, np.asarray(target.origin) - source.origin))
    if not np.isfinite((a, b, d)).all() or max(abs(a), abs(b)) < 1e-9:
        return None
    candidates = []
    if abs(b) > 1e-9:
        candidates.extend((row, -(a * row + d) / b) for row in (-0.5, height - 0.5))
    if abs(a) > 1e-9:
        candidates.extend((-(b * col + d) / a, col) for col in (-0.5, width - 0.5))
    points = []
    for row, column in candidates:
        if _inside((row, column), target_shape):
            point = (float(np.clip(row, -0.5, height - 0.5)),
                     float(np.clip(column, -0.5, width - 0.5)))
            if not any(np.allclose(point, old, atol=1e-7, rtol=0) for old in points):
                points.append(point)
    if len(points) < 2:
        return None
    start, end = max(combinations(points, 2), key=lambda pair: float(
        np.linalg.norm(np.asarray(pair[0]) - pair[1])
    ))
    if source_shape is None:
        return start, end
    if len(source_shape) != 2 or min(source_shape) < 1:
        return None
    first = np.asarray(source.pixel_coordinates(target.patient_point(*start))[:2])
    last = np.asarray(source.pixel_coordinates(target.patient_point(*end))[:2])
    lower, upper = 0.0, 1.0
    for value, delta, size in zip(first, last - first, source_shape):
        if abs(delta) < 1e-12:
            if not -0.5 - 1e-7 <= value <= size - 0.5 + 1e-7:
                return None
            continue
        bounds = sorted(((-0.5 - value) / delta, (size - 0.5 - value) / delta))
        lower, upper = max(lower, bounds[0]), min(upper, bounds[1])
    if lower >= upper - 1e-9:
        return None
    delta = np.asarray(end) - start
    return tuple(float(v) for v in np.asarray(start) + lower * delta), tuple(
        float(v) for v in np.asarray(start) + upper * delta)
