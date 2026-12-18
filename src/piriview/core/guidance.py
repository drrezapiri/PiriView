"""Shared bounded 2D guidance on original scalar samples. No Qt or workspace mutation.

Adapts the donor's gradient cost / shortest path and seed SD tolerance rules.
Coordinates here are integer-centred (row, column); distances are physical.
"""
from dataclasses import dataclass
from heapq import heappop, heappush
from math import hypot
import numpy as np
import SimpleITK as sitk

MAX_GUIDE_PIXELS = 4_194_304
MAX_SEARCH_PIXELS = 65_536


@dataclass(frozen=True)
class GuidanceImage:
    pixels: np.ndarray
    spacing: tuple
    cost: np.ndarray | None = None


def prepare(pixels, plane, options, window=None, *, magnetic=False):
    values = np.asarray(pixels, dtype=np.float64)
    if values.ndim != 2 or min(values.shape) < 2 or values.size > MAX_GUIDE_PIXELS:
        raise ValueError("Assisted ROI requires a scalar plane of at most 4,194,304 pixels")
    finite = np.isfinite(values)
    if not finite.any():
        raise ValueError("This plane has no finite scalar values")
    spacing = (float(np.linalg.norm(plane.row_step)), float(np.linalg.norm(plane.column_step)))
    # Native and planned grids are orthogonal; do not reinterpret a sheared grid.
    if abs(np.dot(plane.row_step, plane.column_step)) > 1e-6 * spacing[0] * spacing[1]:
        raise ValueError("Assisted ROI requires an orthogonal sampling grid")
    cost = None
    if magnetic:
        work = np.where(finite, values, np.median(values[finite]))
        if window is not None:
            work = np.clip(work, *window)
        if options.smoothing_mm:
            image = sitk.GetImageFromArray(work)
            image.SetSpacing(spacing[::-1])
            work = sitk.GetArrayFromImage(sitk.DiscreteGaussian(image, options.smoothing_mm**2))
        gradient = np.hypot(*np.gradient(work, *spacing))
        scale = float(np.percentile(gradient[finite], 95))
        if scale <= 1e-12:
            scale = max(float(gradient[finite].max()), 1e-12)
        cost = 1 + options.edge_attraction * (1 - np.clip(gradient / scale, 0, 1))**2
        cost[~finite] = np.inf
        cost.setflags(write=False)
    values = values.copy()
    values.setflags(write=False)
    return GuidanceImage(values, spacing, cost)


def pixel(point, shape):
    result = tuple(int(round(v)) for v in point)
    if len(result) != 2 or any(not 0 <= v < n for v, n in zip(result, shape)):
        raise ValueError("Place the seed or anchor inside the image")
    return result


def compress(points, *, closed=False):
    """Remove only collinear grid points, preserving the exact pixel footprint."""
    points = list(points)
    if len(points) < 3:
        return tuple(points)
    result = []
    for i, p in enumerate(points):
        if not closed and i in (0, len(points)-1):
            result.append(p)
            continue
        a, b = points[i-1], points[(i+1) % len(points)]
        u, v = (p[0]-a[0], p[1]-a[1]), (b[0]-p[0], b[1]-p[1])
        if u[0]*v[1] != u[1]*v[0] or u[0]*v[0]+u[1]*v[1] <= 0:
            result.append(p)
    return tuple(result)


def magnetic_path(guide, start, end, margin_mm):
    start, end = pixel(start, guide.pixels.shape), pixel(end, guide.pixels.shape)
    if start == end:
        return (start,)
    cost = guide.cost
    if cost is None or not np.isfinite([cost[start], cost[end]]).all():
        raise ValueError("Magnetic anchors require finite source samples")
    margin = [int(np.ceil(margin_mm/s)) for s in guide.spacing]
    low = tuple(max(0, min(a, b)-m) for a, b, m in zip(start, end, margin))
    high = tuple(min(n, max(a, b)+m+1) for a, b, m, n in zip(start, end, margin, cost.shape))
    if (high[0]-low[0])*(high[1]-low[1]) > MAX_SEARCH_PIXELS:
        raise ValueError("Place Magnetic anchors closer together or reduce the search margin")
    steps = [(r, c, hypot(r*guide.spacing[0], c*guide.spacing[1]))
             for r in (-1, 0, 1) for c in (-1, 0, 1) if r or c]
    heuristic = lambda p: hypot((end[0]-p[0])*guide.spacing[0], (end[1]-p[1])*guide.spacing[1])
    best, previous, queue = {start: 0.}, {}, [(heuristic(start), 0., start)]
    while queue:
        _, distance, current = heappop(queue)
        if distance != best[current]:
            continue
        if current == end:
            path = [end]
            while path[-1] != start:
                path.append(previous[path[-1]])
            return compress(tuple(reversed(path)))
        for dr, dc, length in steps:
            nxt = current[0]+dr, current[1]+dc
            if not (low[0] <= nxt[0] < high[0] and low[1] <= nxt[1] < high[1]):
                continue
            candidate = distance + length * .5 * (cost[current]+cost[nxt])
            if candidate < best.get(nxt, float("inf")):
                best[nxt], previous[nxt] = candidate, current
                heappush(queue, (candidate+heuristic(nxt), candidate, nxt))
    raise ValueError("No finite Magnetic path connects these anchors")

