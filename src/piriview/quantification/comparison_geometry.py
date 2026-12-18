"""Bounded native voxel-face-centre surface comparison, method version 1.

Distances are exact between the declared finite point sets (float64 arithmetic),
not continuous mesh distances. Cavity and image-border faces are included.
No registration, rendering, mask resampling, or optional scientific dependency.
"""
import numpy as np

from .dimensions import _check, _selected_chunks
from .geometry import voxel_face_areas
from .models import CalculationError

SURFACE_METHOD = 'native_voxel_face_centres_v1'
SURFACE_METRICS = ('hd100_mm', 'hd95_mm', 'surface_dice')
MAX_SURFACE_POINTS = 2_000_000  # combined; also constrained by Limits.max_work_bytes
MAX_DISTANCE_PAIRS = 64_000_000
MAX_NODE_VISITS = 4_000_000


def _faces(labels, label, chunk, cancel):
    """Yield bounded XYZ face-centre chunks plus their normal axis."""
    upper = np.asarray(labels.shape[::-1])
    for xyz in _selected_chunks(labels, label, chunk, cancel):
        indices = xyz.astype(np.intp)
        for axis in range(3):
            for sign in (-1, 1):
                _check(cancel)
                neighbours = indices.copy()
                neighbours[:, axis] += sign
                inside = np.all((neighbours >= 0) & (neighbours < upper), axis=1)
                exposed = ~inside
                n = neighbours[inside]
                exposed[inside] = labels[n[:, 2], n[:, 1], n[:, 0]] != label
                centres = xyz[exposed].copy()
                centres[:, axis] += sign * .5
                yield centres, axis


def _count_faces(labels, label, chunk, budget, cancel):
    count = 0
    for centres, _ in _faces(labels, label, chunk, cancel):
        count += len(centres)
        if count > budget:
            raise CalculationError('resource_limit')
    return count


def _surface(labels, label, affine, count, chunk, transform, cancel):
    points = np.empty((count, 3), dtype=np.float64)
    weights = np.empty(count, dtype=np.float64)
    areas = voxel_face_areas(affine)
    if not np.isfinite(areas).all() or np.any(areas <= 0):
        raise CalculationError('numeric_overflow')
    offset = 0
    for xyz, axis in _faces(labels, label, chunk, cancel):
        with np.errstate(over='ignore', invalid='ignore'):
            physical = xyz @ affine[:3, :3].T + affine[:3, 3]
            if transform is not None:
                physical = transform.points(physical)
        if not np.isfinite(physical).all():
            raise CalculationError('numeric_overflow')
        end = offset + len(xyz)
        points[offset:end] = physical
        weights[offset:end] = areas[axis]
        offset = end
    return points, weights


def _nearest(source, target, cancel, work):
    """Exact bounded KD-tree search; leaf tiles are at most 128 by 32.

    Both directed searches share operation budgets. No approximate neighbour,
    thinning, or all-pairs allocation is used when a limit is reached.
    """
    points = target.copy()
    nodes = []

    def build(start, stop):
        _check(cancel)
        data = points[start:stop]
        low, high = data.min(axis=0), data.max(axis=0)
        node = len(nodes)
        nodes.append(None)
        children = None
        if stop - start > 32:
            axis = int(np.argmax(high - low))
            middle = (stop - start) // 2
            order = np.argpartition(data[:, axis], middle)
            data[:] = data[order]
            children = (build(start, start + middle), build(start + middle, stop))
        nodes[node] = (low, high, start, stop, children)
        return node

    build(0, len(points))
    distances = np.empty(len(source), dtype=np.float64)
    for start in range(0, len(source), 128):
        _check(cancel)
        query = source[start:start + 128]
        best = np.full(len(query), np.inf)
        stack = [(0, np.arange(len(query)))]
        while stack:
            _check(cancel)
            node, active = stack.pop()
            work[1] += 1
            if work[1] > MAX_NODE_VISITS:
                raise CalculationError('resource_limit')
            low, high, first, last, children = nodes[node]
            delta = np.maximum(np.maximum(low - query[active], query[active] - high), 0)
            bound = np.einsum('ij,ij->i', delta, delta)
            # Retain ties and roundoff-close candidates at a bounding plane.
            active = active[bound <= best[active] * (1 + 1e-12) + 1e-24]
            if not len(active):
                continue
            if children is None:
                work[0] += len(active) * (last - first)
                if work[0] > MAX_DISTANCE_PAIRS:
                    raise CalculationError('resource_limit')
                delta = query[active, None, :] - points[None, first:last, :]
                squared = np.einsum('ijk,ijk->ij', delta, delta)
                if not np.isfinite(squared).all():
                    raise CalculationError('numeric_overflow')
                best[active] = np.minimum(best[active], squared.min(axis=1))
            else:
                # Visit the closer child first for each point, reducing exact work.
                a, b = children
                def lower(child):
                    lo, hi = nodes[child][:2]
                    d = np.maximum(np.maximum(lo - query[active], query[active] - hi), 0)
                    return np.einsum('ij,ij->i', d, d)
                first_a = lower(a) <= lower(b)
                for near, far, selected in ((a, b, active[first_a]), (b, a, active[~first_a])):
                    if len(selected):
                        stack.append((far, selected))
                        stack.append((near, selected))
        distances[start:start + len(query)] = np.sqrt(best)
    return distances


def surface_metrics(reference, comparison, reference_label, comparison_label,
                    comparison_to_reference, tolerance_mm, limits, cancel=None):
    """Return values/reason without losing valid overlap metrics on resource failure."""
    _check(cancel)
    try:
        chunk = min(limits.chunk_positions, reference.values.size, comparison.values.size)
        reserve = chunk * 384 + 2 * 1024**2
        # Includes native points/areas/distances, copied tree points, tree objects,
        # sorting and temporary arrays; input masks are borrowed immutable buffers.
        budget = min(MAX_SURFACE_POINTS, limits.max_quantile_samples,
                     max(0, (limits.max_work_bytes - reserve) // 256))
        if not budget:
            raise CalculationError('resource_limit')
        nr = _count_faces(reference.values, reference_label, chunk, budget, cancel)
        nc = _count_faces(comparison.values, comparison_label, chunk, budget - nr, cancel)
        if not nr or not nc:
            return {}, 'both_empty_no_surfaces' if not nr and not nc else 'one_surface_absent'
        rp, ra = _surface(reference.values, reference_label, reference.affine, nr, chunk, None, cancel)
        cp, ca = _surface(comparison.values, comparison_label, comparison.affine, nc, chunk,
                          comparison_to_reference, cancel)
        work = [0, 0]
        rd = _nearest(rp, cp, cancel, work)
        cd = _nearest(cp, rp, cancel, work)
        _check(cancel)
        area = float(ra.sum() + ca.sum())
        matched = float(ra[rd <= tolerance_mm].sum() + ca[cd <= tolerance_mm].sum())
        pooled = np.concatenate((rd, cd))
        # NumPy method='linear' is Hyndman-Fan type 7, on pooled directed samples.
        values = {'hd100_mm': float(max(rd.max(), cd.max())),
                  'hd95_mm': float(np.quantile(pooled, .95, method='linear')),
                  'surface_dice': matched / area}
        _check(cancel)
        if not all(np.isfinite(v) for v in values.values()):
            raise CalculationError('numeric_overflow')
        return values, None
    except MemoryError:
        return {}, 'resource_limit'
    except CalculationError as error:
        return {}, error.reason
