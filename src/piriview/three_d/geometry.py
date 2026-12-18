"""Index-to-scene geometry. Array storage is z/y/x; affine inputs are x/y/z."""
from itertools import product

import numpy as np

from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.transforms import RigidTransform


def scene_affine(geometry: VolumeGeometry, mapping: RigidTransform) -> np.ndarray:
    """Map voxel centers into LPS scene millimetres, applying the mapping once."""
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    affine[:3, 3] = geometry.origin
    if not np.isfinite(affine).all() or abs(np.linalg.det(affine[:3, :3])) < 1e-12:
        raise ValueError("3D rendering needs finite, nonsingular physical geometry")
    transform = np.eye(4)
    transform[:3, :3] = np.asarray(mapping.rotation).reshape(3, 3)
    transform[:3, 3] = mapping.translation
    result = transform @ affine
    result.flags.writeable = False
    return result


def transform_points(points_xyz, affine):
    return np.asarray(points_xyz) @ affine[:3, :3].T + affine[:3, 3]


def grid_bounds(shape_zyx, affine, *, voxel_faces=False):
    if len(shape_zyx) != 3 or any(type(v) is not int or v < 1 for v in shape_zyx):
        raise ValueError("Expected a positive three-dimensional grid")
    offset = .5 if voxel_faces else 0.
    corners = list(product(*[(-offset, n - 1 + offset) for n in shape_zyx[::-1]]))
    points = transform_points(corners, affine)
    return tuple(float(v) for pair in zip(points.min(axis=0), points.max(axis=0)) for v in pair)
