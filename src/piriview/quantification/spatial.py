"""Recorded physical sampling and bounded scalar interpolation for statistics.

Transforms map region-anchor LPS points into source LPS. This module never
establishes a relationship, owns a volume, or changes viewer navigation.
"""
from dataclasses import dataclass
import math
import numpy as np
from piriview.imaging.transforms import RigidTransform
from .models import CalculationError, CalculationCancelled, Grid, VolumeInputs


@dataclass(frozen=True)
class SpatialSampling:
    anchor_id: str
    rotation: tuple
    translation: tuple
    basis: str
    region_grid: Grid | None = None
    plane_shape: tuple = ()
    method: str = "linear_float64_v1"

    def __post_init__(self):
        if (type(self.anchor_id) is not str or not 0 < len(self.anchor_id) <= 128
                or type(self.basis) is not str or not 0 < len(self.basis) <= 256
                or type(self.rotation) is not tuple or type(self.translation) is not tuple
                or self.method != "linear_float64_v1"):
            raise ValueError("invalid_spatial_sampling")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (*self.rotation, *self.translation)):
            raise ValueError("invalid_spatial_transform")
        RigidTransform(self.rotation, self.translation)
        if self.region_grid is not None and type(self.region_grid) is not Grid:
            raise ValueError("invalid_spatial_region_grid")
        if type(self.plane_shape) is not tuple or (self.plane_shape and
                (len(self.plane_shape) != 2 or any(type(n) is not int or not 1 <= n <= 16384 for n in self.plane_shape))):
            raise ValueError("invalid_spatial_plane_shape")

    @property
    def transform(self):
        return RigidTransform(self.rotation, self.translation)

    def record(self):
        grid = None if self.region_grid is None else (self.region_grid.shape_zyx, self.region_grid.affine_xyz_to_lps_mm)
        return (self.anchor_id, self.rotation, self.translation, self.basis, grid, self.plane_shape, self.method)

    @classmethod
    def from_record(cls, record):
        if type(record) is not tuple or len(record) != 7:
            raise ValueError("invalid_spatial_record")
        anchor, rotation, translation, basis, grid, shape, method = record
        if grid is not None and (type(grid) is not tuple or len(grid) != 2):
            raise ValueError("invalid_spatial_region_grid")
        return cls(anchor, rotation, translation, basis, None if grid is None else Grid(*grid), shape, method)


def recorded_sampling(spec):
    rows = dict(spec.extensions).get("spatial_sampling_v1", ())
    result = {}
    for row in rows:
        if type(row) is not tuple or len(row) != 4 or tuple(row[:3]) not in spec.bindings:
            raise ValueError("invalid_spatial_binding")
        key = tuple(row[:3])
        if key in result:
            raise ValueError("duplicate_spatial_binding")
        result[key] = SpatialSampling.from_record(row[3])
    return result


def points_for(grid, indices):
    xyz = np.column_stack(np.unravel_index(indices, grid.shape_zyx))[:, ::-1]
    affine = grid.matrix
    return xyz @ affine[:3, :3].T + affine[:3, 3]


def nearest_label_samples(values, grid, points):
    """Native cell support [-.5, size-.5), floor(x+.5) ties; outside = background.

    Integer label values never pass through a floating-point interpolation buffer.
    Spatial authorization is the caller's responsibility, as for linear_samples.
    """
    affine = grid.matrix
    with np.errstate(over='ignore', invalid='ignore'):
        coordinates = (points - affine[:3, 3]) @ np.linalg.inv(affine[:3, :3]).T
    if not np.isfinite(coordinates).all():
        raise CalculationError('numeric_overflow')
    upper = np.asarray(values.shape[::-1])
    covered = np.all((coordinates >= -.5) & (coordinates < upper - .5), axis=1)
    indices = np.floor(coordinates[covered] + .5).astype(np.intp)
    output = np.zeros(len(points), dtype=values.dtype)
    output[covered] = values[indices[:, 2], indices[:, 1], indices[:, 0]]
    return output


def linear_samples(values, grid, points, *, with_precision=False):
    """Float64 trilinear values plus independent voxel-centre coverage.

    Exact samples ignore zero-weight neighbours; NaN/Inf in contributing support
    stays nonfinite. Never infer coverage from returned values.
    """
    affine = grid.matrix
    with np.errstate(over="ignore", invalid="ignore"):
        coordinates = (points - affine[:3, 3]) @ np.linalg.inv(affine[:3, :3]).T
    return linear_index_samples(values, coordinates, with_precision=with_precision)


def linear_index_samples(values, coordinates, *, with_precision=False):
    """Same original-source trilinear kernel for precomputed XYZ index points."""
    if not np.isfinite(coordinates).all():
        raise CalculationError("numeric_overflow")
    upper = np.asarray(values.shape[::-1]) - 1
    covered = np.all((coordinates >= -1e-7) & (coordinates <= upper + 1e-7), axis=1)
    coordinates = np.clip(coordinates, 0, upper)
    # Affine -> physical -> inverse-affine round trips can leave native centres
    # a few float64 ULPs off their integer index. Preserve exact-centre support:
    # a round-off weight must not import a neighbouring NaN/Inf. This is a
    # machine-precision correction, not nearest-neighbour resampling.
    nearest = np.rint(coordinates)
    tolerance = 32*np.finfo(np.float64).eps*np.maximum(1., np.abs(coordinates))
    coordinates = np.where(np.abs(coordinates-nearest) <= tolerance, nearest, coordinates)
    lower = np.floor(coordinates).astype(np.intp)
    higher = np.minimum(lower + 1, upper)
    fraction = coordinates - lower
    output = np.zeros(len(coordinates), np.float64)
    precision = False
    for x in (0, 1):
        for y in (0, 1):
            for z in (0, 1):
                choices = (x, y, z)
                weight = np.ones(len(coordinates))
                indices = []
                for axis, choice in enumerate(choices):
                    weight *= fraction[:, axis] if choice else 1 - fraction[:, axis]
                    indices.append((higher if choice else lower)[:, axis])
                active = covered & (weight > 0)
                raw = values[indices[2][active], indices[1][active], indices[0][active]]
                if raw.dtype.kind in "iu" and raw.size:
                    precision |= int(raw.min()) < -(2**53) or int(raw.max()) > 2**53
                with np.errstate(invalid="ignore", over="ignore"):
                    output[active] += raw * weight[active]
    output[~covered] = np.nan
    if with_precision:
        return output, covered, precision
    if precision:
        raise CalculationError("numeric_precision_unsupported")
    return output, covered


@dataclass(frozen=True, eq=False)
class ScalarSampler:
    region_grid: Grid
    source_grid: Grid
    source: np.ndarray
    transform: RigidTransform

    def sample(self, start, stop, selected):
        indices = np.flatnonzero(selected) + start
        points = self.transform.points(points_for(self.region_grid, indices))
        return linear_samples(self.source, self.source_grid, points, with_precision=True)


def plane_grid(scope, shape):
    affine = np.eye(4)
    affine[:3, 0], affine[:3, 1] = scope.column_step_mm, scope.row_step_mm
    normal = np.cross(affine[:3, 0], affine[:3, 1])
    affine[:3, 2] = normal / np.linalg.norm(normal)
    affine[:3, 3] = scope.plane_origin_lps_mm
    return Grid((1, *shape), tuple(float(v) for v in affine.flat))


def plane_inputs(binding, cancel, limits):
    """Nearest-label centre-plane raster on the explicitly frozen view lattice."""
    sampling = binding.request.spatial
    grid = plane_grid(binding.request.resolved_scope, sampling.plane_shape)
    size = math.prod(grid.shape_zyx)
    work = size * binding.region.values.dtype.itemsize + min(size, limits.chunk_positions) * 320 + 2**20
    if size > limits.max_positions or work > limits.max_work_bytes:
        raise CalculationError("resource_limit")
    labels = np.zeros(grid.shape_zyx, dtype=binding.region.values.dtype)
    original = binding.region_grid.matrix
    inverse = np.linalg.inv(original[:3, :3])
    upper = np.asarray(binding.region_grid.shape_zyx[::-1])
    # Uncovered positions must remain unselected even for background label 0.
    selected_label = binding.request.volume.label_value
    labels.fill(1 if selected_label == 0 else 0)
    for start in range(0, size, limits.chunk_positions):
        if cancel and cancel():
            raise CalculationCancelled()
        stop = min(size, start + limits.chunk_positions)
        coordinates = (points_for(grid, np.arange(start, stop)) - original[:3, 3]) @ inverse.T
        valid = np.all((coordinates >= -.5) & (coordinates < upper - .5), axis=1)
        indices = np.floor(coordinates[valid] + .5).astype(np.intp)
        chunk = labels.flat[start:stop]
        chunk[valid] = binding.region.values[indices[:, 2], indices[:, 1], indices[:, 0]]
        labels.flat[start:stop] = chunk
    sampler = ScalarSampler(grid, binding.source_grid, binding.source.values, sampling.transform) if binding.source else None
    return VolumeInputs(labels, grid, binding.source.values if binding.source else None,
                        binding.source_grid, binding.request.volume.source_key, sampler)
