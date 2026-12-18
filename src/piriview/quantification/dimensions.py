"""Bounded physical-space dimensions for a committed 3D label region.

Plane metrics use voxel-cell corners, not only voxel centres. The reported width
is the convex-hull breadth perpendicular to the maximum Feret diameter on the
same source plane. The three 3D values are sorted extents of a PCA-oriented box;
the full affine, including reflection and shear, is applied in physical space.
"""
import math
import numpy as np

from .models import CalculationCancelled


_PLANES = {
    "axial": (0, 1, 0),       # fixed z; row y, column x
    "coronal": (1, 2, 0),     # fixed y; row z, column x
    "sagittal": (2, 2, 1),    # fixed x; row z, column y
}


def _check(cancel):
    if cancel is not None and cancel():
        raise CalculationCancelled("Statistics calculation cancelled")


def _plane(labels, fixed_axis, index):
    if fixed_axis == 0:
        return labels[index, :, :]
    if fixed_axis == 1:
        return labels[:, index, :]
    return labels[:, :, index]


def _hull(points):
    points = np.unique(np.asarray(points, dtype=np.float64), axis=0)
    if len(points) <= 1:
        return points
    order = np.lexsort((points[:, 1], points[:, 0]))
    ordered = points[order]
    def chain(sequence):
        result = []
        for point in sequence:
            while len(result) >= 2:
                a, b = result[-2], result[-1]
                ab, ap = b-a, point-a
                if ab[0]*ap[1] - ab[1]*ap[0] > 0:
                    break
                result.pop()
            result.append(point)
        return result
    return np.asarray(chain(ordered)[:-1] + chain(ordered[::-1])[:-1])


def _plane_dimensions(mask, row_step, column_step):
    occupied = np.flatnonzero(np.any(mask, axis=1))
    if not occupied.size:
        return None
    corners = []
    for row in occupied:
        columns = np.flatnonzero(mask[row])
        left, right = float(columns[0]) - .5, float(columns[-1]) + .5
        low, high = float(row) - .5, float(row) + .5
        corners.extend(((low, left), (low, right), (high, left), (high, right)))
    corners = np.asarray(corners)
    row_step, column_step = np.asarray(row_step), np.asarray(column_step)
    e1 = column_step / np.linalg.norm(column_step)
    normal = np.cross(column_step, row_step)
    normal /= np.linalg.norm(normal)
    e2 = np.cross(normal, e1)
    physical = corners[:, :1] * row_step + corners[:, 1:] * column_step
    hull = _hull(np.column_stack((physical @ e1, physical @ e2)))
    best, ends = -1., None
    for start in range(0, len(hull), 128):
        delta = hull[start:start+128, None, :] - hull[None, :, :]
        squared = np.einsum("ijk,ijk->ij", delta, delta)
        a, b = np.unravel_index(np.argmax(squared), squared.shape)
        if squared[a, b] > best:
            best, ends = float(squared[a, b]), (hull[start+a], hull[b])
    length = math.sqrt(best)
    if length == 0:
        return 0., 0.
    direction = (ends[1] - ends[0]) / length
    perpendicular = np.array((-direction[1], direction[0]))
    projection = hull @ perpendicular
    return length, float(projection.max() - projection.min())


def _plane_maxima(labels, label, affine, cancel, progress, requested=None):
    values = {}
    for plane_number, (name, (fixed, row_axis, column_axis)) in enumerate(_PLANES.items()):
        if requested is not None and not any(k.startswith(name+"_") for k in requested):
            continue
        best = None
        count = labels.shape[fixed]
        for index in range(count):
            _check(cancel)
            found = _plane_dimensions(_plane(labels, fixed, index) == label,
                                      affine[:3, row_axis], affine[:3, column_axis])
            if found is not None and (best is None or found[0] > best[0]):
                best = (*found, index)
            if progress:
                progress((plane_number + (index+1)/count) / 5)
        if best is not None:
            values[f"{name}_max_length_mm"] = best[0]
            values[f"{name}_perpendicular_width_mm"] = best[1]
            values[f"{name}_slice_index"] = best[2]
    return values


def _selected_chunks(labels, label, chunk_positions, cancel):
    size = labels.size
    yz = labels.shape[1] * labels.shape[2]
    x_size = labels.shape[2]
    for start in range(0, size, chunk_positions):
        _check(cancel)
        flat = labels.flat[start:min(size, start+chunk_positions)]
        local = np.flatnonzero(flat == label).astype(np.int64, copy=False) + start
        if not local.size:
            continue
        z = local // yz
        remainder = local - z*yz
        y = remainder // x_size
        x = remainder - y*x_size
        yield np.column_stack((x, y, z)).astype(np.float64, copy=False)


def _stable_principal_axes(values, axes, voxel_basis):
    """Choose an affine-covariant orientation inside degenerate eigenspaces."""
    result = axes.copy()
    tolerance = max(float(np.max(np.abs(values)))*1e-10, 1e-12)
    start = 0
    while start < 3:
        stop = start + 1
        while stop < 3 and abs(values[stop]-values[start]) <= tolerance:
            stop += 1
        if stop-start > 1:
            subspace = axes[:, start:stop]
            chosen = []
            candidates = tuple(voxel_basis[:, index] for index in range(3)) + tuple(np.eye(3))
            for candidate in candidates:
                vector = subspace @ (subspace.T @ candidate)
                for prior in chosen:
                    vector -= prior * np.dot(prior, vector)
                norm = np.linalg.norm(vector)
                if norm > 1e-10:
                    chosen.append(vector/norm)
                if len(chosen) == stop-start:
                    break
            result[:, start:stop] = np.column_stack(chosen)
        start = stop
    return result


def _oriented_box(labels, label, affine, chunk_positions, cancel, progress):
    count = 0
    mean = np.zeros(3)
    scatter = np.zeros((3, 3))
    for indices in _selected_chunks(labels, label, chunk_positions, cancel):
        points = indices @ affine[:3, :3].T + affine[:3, 3]
        chunk_count = len(points)
        chunk_mean = points.mean(axis=0)
        centred = points - chunk_mean
        chunk_scatter = centred.T @ centred
        total = count + chunk_count
        delta = chunk_mean - mean
        scatter += chunk_scatter + np.outer(delta, delta) * (count*chunk_count/total)
        mean += delta * (chunk_count/total)
        count = total
    if count == 0:
        return None
    _check(cancel)
    # Include the uniform voxel-cell covariance so singleton and thin regions
    # have a defined physical orientation instead of relying on zero-eigenvalue
    # basis choices. This also makes the PCA describe occupied voxel volume.
    basis = affine[:3, :3]
    covariance = scatter / count + basis @ basis.T / 12
    eigenvalues, axes = np.linalg.eigh(covariance)
    eigenvalues, axes = eigenvalues[::-1], axes[:, ::-1]
    axes = _stable_principal_axes(eigenvalues, axes, basis)
    for column in range(3):
        vector = axes[:, column]
        pivot = int(np.argmax(np.abs(vector)))
        if vector[pivot] < 0:
            axes[:, column] = -vector
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for indices in _selected_chunks(labels, label, chunk_positions, cancel):
        points = indices @ affine[:3, :3].T + affine[:3, 3]
        projected = points @ axes
        low = np.minimum(low, projected.min(axis=0))
        high = np.maximum(high, projected.max(axis=0))
    support = .5 * np.sum(np.abs(affine[:3, :3].T @ axes), axis=0)
    extents = np.sort((high-low) + 2*support)[::-1]
    if progress:
        progress(1.)
    return tuple(float(value) for value in extents)


def calculate_dimensions(labels, label, affine, chunk_positions, cancel=None, progress=None, requested=None):
    """Return available dimension values; an empty region returns an empty map."""
    values = _plane_maxima(labels, label, affine, cancel, progress, requested)
    box = (_oriented_box(labels, label, affine, chunk_positions, cancel, progress)
           if requested is None or any(k.startswith("obb_") for k in requested) else None)
    if box is not None:
        values.update(obb_long_axis_mm=box[0], obb_intermediate_axis_mm=box[1], obb_short_axis_mm=box[2])
    _check(cancel)
    return values
