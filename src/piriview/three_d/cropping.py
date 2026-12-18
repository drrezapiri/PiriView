"""Display-only CT crop geometry in the original voxel-boundary lattice."""
import numpy as np

from piriview.three_d.geometry import transform_points
from piriview.three_d.models import SceneState


def native_crop_bounds(shape, fractions):
    """Return x/y/z boundary pairs; arrays remain z/y/x, never resampled."""
    fractions = SceneState(crop_bounds=fractions).crop_bounds
    if len(shape) != 3 or any(n < 1 for n in shape):
        raise ValueError('Crop needs a nonempty 3D source')
    return tuple(-.5 + fractions[i] * shape[::-1][i // 2] for i in range(6))


def crop_fractions_from_world(points, affine, shape):
    """Recover a source-aligned box from dragged world corners, then clamp."""
    native = transform_points(np.asarray(points), np.linalg.inv(affine))
    if native.shape != (8, 3) or not np.isfinite(native).all():
        raise ValueError('Invalid crop box corners')
    sizes = np.asarray(shape[::-1])
    lower = np.clip((native.min(axis=0) + .5) / sizes, 0., 1.)
    upper = np.clip((native.max(axis=0) + .5) / sizes, 0., 1.)
    fractions = tuple(np.column_stack((lower, upper)).ravel().tolist())
    return SceneState(crop_bounds=fractions).crop_bounds


def interactive_crop_supported(affine):
    """VTK face dragging is orthogonal; sheared grids use numeric cropping."""
    axes = np.asarray(affine)[:3, :3]
    unit = axes / np.linalg.norm(axes, axis=0)
    return bool(np.allclose(unit.T @ unit, np.eye(3), atol=1e-6))
