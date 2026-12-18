"""Physical oblique cutaway geometry; no camera, Qt or VTK state.

The native slice centre anchors two intrinsic tilts, first about its horizontal
axis, then its tilted vertical axis. Offset translates along the resulting
positive normal. Display sampling is bounded and never replaces a source volume.
"""
from dataclasses import dataclass, replace
from itertools import product
import numpy as np

from piriview.imaging.geometry import PlaneGeometry, VolumeGeometry
from piriview.imaging.resampling import sample_plane
from piriview.imaging.transforms import RigidTransform
from piriview.three_d.cutaway import plane_equation
from piriview.three_d.geometry import transform_points


@dataclass(frozen=True)
class ObliquePlane:
    origin: tuple[float, ...]
    normal: tuple[float, ...]
    geometry: PlaneGeometry
    shape: tuple[int, int]

    @property
    def corners(self):
        h, w = self.shape
        return np.asarray([self.geometry.patient_point(r, c)
                           for r, c in ((-.5, -.5), (-.5, w-.5), (h-.5, -.5))])


def _rotate(vectors, axis, degrees):
    angle = np.deg2rad(degrees)
    return (vectors * np.cos(angle) + np.cross(axis, vectors) * np.sin(angle)
            + np.outer(vectors @ axis, axis) * (1 - np.cos(angle)))


def oblique_plane(shape, affine, state, max_size=768):
    """Build the same physical plane for scalar texture and mesh/volume clipping."""
    axis = {'axial': 2, 'coronal': 1, 'sagittal': 0}[state.cut_orientation]
    centre = (np.asarray(shape[::-1], dtype=float) - 1) / 2
    centre[axis] = state.cut_index
    origin = transform_points(centre, affine)
    _, normal = plane_equation(affine, state.cut_orientation, state.cut_index)
    horizontal = affine[:3, 1 if axis == 0 else 0].copy()
    horizontal /= np.linalg.norm(horizontal)
    vertical = np.cross(normal, horizontal)
    vertical /= np.linalg.norm(vertical)
    basis = np.array([horizontal, vertical, normal])
    basis = _rotate(basis, basis[0], state.cut_tilt[0])
    horizontal, vertical, normal = _rotate(basis, basis[1], state.cut_tilt[1])
    origin += normal * state.cut_offset
    corners = transform_points(list(product(*[(-.5, n-.5) for n in shape[::-1]])), affine)
    projected = (corners - origin) @ np.array([horizontal, vertical]).T
    low, high = projected.min(axis=0), projected.max(axis=0)
    extent = high - low
    spacing = max(float(np.linalg.svd(affine[:3, :3], compute_uv=False).min()),
                  float(extent.max()) / max_size)
    width, height = np.minimum(max_size, np.maximum(1, np.ceil(extent / spacing).astype(int)))
    dx, dy = extent / (width, height)
    first = origin + horizontal * (low[0] + dx/2) + vertical * (low[1] + dy/2)
    geometry = PlaneGeometry(tuple(first), tuple(vertical * dy), tuple(horizontal * dx))
    return ObliquePlane(tuple(origin), tuple(normal), geometry, (int(height), int(width)))


def sample_scalar(values, affine, plane):
    geometry = VolumeGeometry(tuple(affine[:3, 3]), tuple(affine[:3, 2]),
                              tuple(affine[:3, 1]), tuple(affine[:3, 0]))
    return sample_plane(values, geometry, plane.geometry, plane.shape, RigidTransform())


def state_from_plane(shape, affine, state, origin, normal):
    """Convert a widget pose to existing typed tilts/offset, with no camera state."""
    origin, normal = np.asarray(origin, float), np.asarray(normal, float)
    if origin.shape != (3,) or normal.shape != (3,) or not np.isfinite([origin, normal]).all() or np.linalg.norm(normal) < 1e-8:
        raise ValueError('Invalid interactive cut plane')
    normal = normal / np.linalg.norm(normal)
    base = oblique_plane(shape, affine, replace(state, cut_tilt=(0.,0.), cut_offset=0.), max_size=2)
    horizontal = np.asarray(base.geometry.column_step); horizontal /= np.linalg.norm(horizontal)
    vertical = np.asarray(base.geometry.row_step); vertical /= np.linalg.norm(vertical)
    a = np.degrees(np.arctan2(-normal @ vertical, normal @ base.normal))
    b = np.degrees(np.arcsin(np.clip(normal @ horizontal, -1, 1)))
    return replace(state, cut_oblique=True, cut_tilt=(float(a), float(b)),
                   cut_offset=float((origin - base.origin) @ normal))


def sample_labels(values, affine, plane, *, with_coverage=False):
    """Nearest labels at the same physical pixel centres as the scalar face."""
    h, w = plane.shape
    result = np.zeros((h, w), dtype=values.dtype)
    coverage = np.zeros((h, w), dtype=bool) if with_coverage else None
    inverse = np.linalg.inv(affine)
    limits = np.asarray(values.shape[::-1])
    tile_height = max(1, 65536 // w)
    for first in range(0, h, tile_height):
        stop = min(h, first + tile_height)
        rows, cols = np.mgrid[first:stop, :w]
        points = (plane.geometry.origin + rows[..., None] * np.asarray(plane.geometry.row_step)
                  + cols[..., None] * np.asarray(plane.geometry.column_step))
        xyz = transform_points(points, inverse)
        valid = np.all((xyz >= -.5) & (xyz < limits - .5), axis=-1)
        if coverage is not None:
            coverage[first:stop] = valid
        indices = np.floor(xyz[valid] + .5).astype(np.intp)
        result[first:stop][valid] = values[indices[:, 2], indices[:, 1], indices[:, 0]]
    return (result, coverage) if with_coverage else result
