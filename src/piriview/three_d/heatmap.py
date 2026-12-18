"""Quantitative surface sampling without changing source values or masks."""
import numpy as np

from piriview.three_d.geometry import transform_points


def sample_scalar_points(values, affine, points, *, tile_size=65536):
    """Linearly sample a scalar grid at scene-LPS points.

    Missing source coverage remains NaN. Arrays use (z, y, x), while the affine
    maps (x, y, z) voxel centres into the scene reference frame.
    """
    values = np.asarray(values)
    points = np.asarray(points, dtype=float)
    affine = np.asarray(affine, dtype=float)
    if (values.ndim != 3 or points.ndim != 2 or points.shape[1:] != (3,)
            or affine.shape != (4, 4) or type(tile_size) is not int or tile_size < 1):
        raise ValueError("Invalid quantitative 3D sampling input")
    inverse = np.linalg.inv(affine)
    upper = np.asarray(values.shape[::-1], dtype=float) - 1
    result = np.full(len(points), np.nan, dtype=np.float32)
    for first in range(0, len(points), tile_size):
        stop = min(len(points), first + tile_size)
        xyz = transform_points(points[first:stop], inverse)
        # Scalar ownership covers complete voxels, from the first centre - 0.5
        # through the last centre + 0.5. Clamp only that boundary half-voxel;
        # points beyond the physical source footprint stay unavailable.
        valid = np.all((xyz >= -.5 - 1e-7) & (xyz <= upper + .5 + 1e-7), axis=1)
        xyz = np.clip(xyz, 0, upper)
        lower = np.floor(xyz).astype(np.intp)
        higher = np.minimum(lower + 1, upper.astype(np.intp))
        fraction = xyz - lower
        sampled = np.zeros(stop - first, dtype=np.float64)
        for x_choice in (0, 1):
            for y_choice in (0, 1):
                for z_choice in (0, 1):
                    choices = np.array((x_choice, y_choice, z_choice))
                    indices_xyz = np.where(choices, higher, lower)
                    weight = np.prod(np.where(choices, fraction, 1 - fraction), axis=1)
                    source = values[indices_xyz[:, 2], indices_xyz[:, 1], indices_xyz[:, 0]]
                    np.add(sampled, np.multiply(source, weight, out=np.zeros_like(sampled),
                                                where=weight > 0), out=sampled)
        sampled[~valid] = np.nan
        result[first:stop] = sampled
    result.flags.writeable = False
    return result


def finite_range(values, fallback=(0., 1.)):
    """Return a stable finite span for status/tests without inferring units."""
    finite = np.asarray(values)[np.isfinite(values)]
    if not finite.size:
        return tuple(float(v) for v in fallback)
    low, high = float(finite.min()), float(finite.max())
    if high <= low:
        high = low + max(1., abs(low) * 1e-6)
    return low, high
