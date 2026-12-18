"""Linear patient-space sampling, following donor fusion/MPR semantics.

Sample planes on demand instead of allocating a second CT-sized 3D PET volume.
Missing coverage remains NaN. Source values and centre-plane geometry survive.
"""

from dataclasses import replace
from functools import lru_cache
import numpy as np
from piriview.core.cancellation import check_cancelled
from piriview.imaging.geometry import PlaneGeometry, VolumeGeometry
from piriview.imaging.transforms import RigidTransform


def _sample_tile(volume: np.ndarray, geometry: VolumeGeometry, plane: PlaneGeometry,
                 shape: tuple[int, int], moving_to_fixed: RigidTransform) -> np.ndarray:
    rows, columns = np.indices(shape, dtype=float)
    points = (np.asarray(plane.origin) + rows[..., None] * plane.row_step
              + columns[..., None] * plane.column_step)
    moving = moving_to_fixed.inverse().points(points)
    return sample_points(volume, geometry, moving)


def _sample_points_tile(volume, points, geometry, inverse):
    coordinates = (points - geometry.origin) @ inverse.T
    # Tiny rounding tolerance at voxel centres, without extending PET coverage.
    upper = np.asarray(volume.shape) - 1
    valid = np.all((coordinates >= -1e-7) & (coordinates <= upper + 1e-7), axis=-1)
    coordinates = np.clip(coordinates, 0, upper)
    lower = np.floor(coordinates).astype(np.intp)
    higher = np.minimum(lower + 1, upper)
    fraction = coordinates - lower
    shape = points.shape[:-1]
    result = np.zeros(shape, dtype=np.float64)
    # Contiguous per-axis arrays replace 24 strided weight passes and repeated
    # one/zero allocations. Keep the established z/y/x accumulation order and
    # zero-weight nonfinite-neighbour rule exactly.
    fractions = np.moveaxis(fraction, -1, 0).copy()
    indices_low = np.moveaxis(lower, -1, 0)
    indices_high = np.moveaxis(higher, -1, 0)
    weights = tuple((1-f, f) for f in fractions)
    temporary = np.empty(shape)
    for z in (0, 1):
        for y in (0, 1):
            zy = weights[0][z] * weights[1][y]
            for x in (0, 1):
                weight = zy * weights[2][x]
                values = volume[(indices_high if z else indices_low)[0],
                                (indices_high if y else indices_low)[1],
                                (indices_high if x else indices_low)[2]]
                temporary.fill(0)
                np.multiply(values, weight, out=temporary, where=weight > 0)
                np.add(result, temporary, out=result)
    result[~valid] = np.nan
    result = result.astype(np.float32)
    result.flags.writeable = False
    return result


@lru_cache(maxsize=32)
def _sampling_inverse(geometry):
    """Bounded geometry-only cache, never retaining volumes or patient pixels."""
    steps = np.column_stack((geometry.slice_step, geometry.row_step, geometry.column_step))
    if (steps.shape != (3, 3) or not np.isfinite(steps).all()
            or np.asarray(geometry.origin).shape != (3,) or not np.isfinite(geometry.origin).all()
            or np.linalg.cond(steps) > 1e8):
        raise ValueError('Sampling geometry is degenerate')
    inverse = np.linalg.inv(steps)
    inverse.flags.writeable = False
    return inverse


def sample_points(volume: np.ndarray, geometry: VolumeGeometry, points) -> np.ndarray:
    """Sample arbitrary source-LPS locations (..., 3), with NaN outside centres.

    Reuses the plane sampler's trilinear kernel and 1e-7 voxel edge tolerance.
    Only coordinate tiles are copied; the source volume is borrowed read-only.
    Nonfinite locations and degenerate geometry are rejected before sampling.
    """
    if (not isinstance(volume, np.ndarray) or volume.ndim != 3 or not all(volume.shape)
            or volume.dtype.kind not in 'uif'):
        raise ValueError('Sampling requires a real scalar 3D source volume')
    if not isinstance(geometry, VolumeGeometry):
        raise ValueError('Sampling requires physical volume geometry')
    points = np.asarray(points, dtype=float)
    if points.ndim < 1 or points.shape[-1] != 3 or not np.isfinite(points).all():
        raise ValueError('Sampling locations must be finite physical 3D points')
    try:
        inverse = _sampling_inverse(geometry)
    except TypeError:
        # VolumeGeometry historically also accepts list/array vectors. Those
        # callers keep the same validated sampler without entering the hash LRU.
        inverse = _sampling_inverse.__wrapped__(geometry)
    flat = points.reshape(-1, 3)
    result = np.empty(len(flat), dtype=np.float32)
    for first in range(0, len(flat), 65536):
        check_cancelled()
        result[first:first+65536] = _sample_points_tile(volume, flat[first:first+65536], geometry, inverse)
    result = result.reshape(points.shape[:-1])
    result.flags.writeable = False
    return result


def sample_plane(volume: np.ndarray, geometry: VolumeGeometry, plane: PlaneGeometry,
                 shape: tuple[int, int], moving_to_fixed: RigidTransform) -> np.ndarray:
    """Tile large planes to bound intermediate coordinates and interpolation arrays."""
    rows_per_tile = max(1, 65536 // shape[1])
    if shape[0] <= rows_per_tile:
        return _sample_tile(volume, geometry, plane, shape, moving_to_fixed)
    result = np.empty(shape, dtype=np.float32)
    for first in range(0, shape[0], rows_per_tile):
        count = min(rows_per_tile, shape[0]-first)
        tile = replace(plane, origin=plane.patient_point(first, 0))
        result[first:first+count] = _sample_tile(volume, geometry, tile, (count, shape[1]), moving_to_fixed)
    result.flags.writeable = False
    return result
