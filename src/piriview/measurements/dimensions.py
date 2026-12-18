"""Derived physical 2D axes; no image sampling or stored duplicate geometry."""
from dataclasses import dataclass
from functools import lru_cache
import numpy as np
from .roi import axes, radii


@dataclass(frozen=True)
class RoiDimensions:
    length_mm: float
    width_mm: float
    length_line: tuple
    width_line: tuple


def dimensions(item):
    if getattr(item,'surface',None) is not None:raise ValueError('Planar ROI axes are unavailable for a CPR surface')
    return _dimensions(item.kind, item.plane, item.points, item.extra_contours)


def convex_hull(vertices):
    """Monotone chain, retaining only extreme vertices for the exact diameter."""
    ordered = sorted(set(map(tuple, vertices)))
    def chain(sequence):
        result = []
        for p in sequence:
            while len(result) >= 2:
                a, b = result[-2:]
                if (b[0]-a[0])*(p[1]-a[1])-(b[1]-a[1])*(p[0]-a[0]) > 0:
                    break
                result.pop()
            result.append(p)
        return result
    return np.asarray(chain(ordered)[:-1]+chain(reversed(ordered))[:-1])


@lru_cache(maxsize=128)
def _dimensions(kind, plane, points, extra_contours):
    # Cache only geometry: recoloring, notes and W/L cannot change these axes.
    from types import SimpleNamespace
    item = SimpleNamespace(kind=kind, plane=plane, points=points)
    origin = np.asarray(points[0], dtype=float)
    if kind in ("circle", "ellipse"):
        u, v = radii(item)
        if np.linalg.norm(v) > np.linalg.norm(u):
            u, v = v, u
        return RoiDimensions(float(2*np.linalg.norm(u)), float(2*np.linalg.norm(v)),
                             (tuple(origin-u), tuple(origin+u)), (tuple(origin-v), tuple(origin+v)))
    column, row = axes(item)
    contours = [(np.asarray(contour)-origin) @ np.column_stack((column, row)) for contour in (points, *extra_contours)]
    vertices = np.concatenate(contours)
    hull = convex_hull(vertices)
    best, ends = -1., None
    # Bounded blocks, including for a 4096-vertex outline.
    for start in range(0, len(hull), 128):
        delta = hull[start:start+128, None, :]-hull[None, :, :]
        squared = np.einsum("ijk,ijk->ij", delta, delta)
        a, b = np.unravel_index(np.argmax(squared), squared.shape)
        if squared[a, b] > best:
            best, ends = float(squared[a, b]), (hull[start+a], hull[b])
    length = float(np.sqrt(best))
    direction = (ends[1]-ends[0])/length
    perpendicular = np.array((-direction[1], direction[0]))
    edges = []
    for contour in contours:
        t, s = contour @ direction, contour @ perpendicular
        edges.append((t, s, np.roll(t, -1), np.roll(s, -1)))
    stations = np.unique(vertices @ direction)
    epsilon = max(1e-10, length*1e-10)
    # Within each vertex interval a simple polygon's cross sections are linear.
    # Check both limits and the centre; extra uniform samples also bound behavior
    # for an even-odd self-crossing manual contour, as in the donor algorithm.
    candidates = np.unique(np.concatenate((stations, stations+epsilon, stations-epsilon,
                 (stations[:-1]+stations[1:])/2, np.linspace(stations[0], stations[-1], 257))))
    width, chord = 0., None
    for t in candidates:
        intervals = []
        for t1, s1, t2, s2 in edges:
            crosses = (t1 > t) != (t2 > t)
            values = np.sort(s1[crosses]+(t-t1[crosses])*(s2[crosses]-s1[crosses])/(t2[crosses]-t1[crosses]))
            intervals.extend(zip(values[::2], values[1::2]))
            parallel = (np.abs(t2-t1) <= epsilon) & (np.abs(t1-t) <= epsilon)
            intervals.extend(zip(np.minimum(s1, s2)[parallel], np.maximum(s1, s2)[parallel]))
        # Merge only touching/overlapping interior intervals. A width never
        # bridges a concavity or a gap between disconnected Smart components.
        merged = []
        for lo, hi in sorted(intervals):
            if merged and lo <= merged[-1][1]+epsilon:
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi])
        for lo, hi in merged:
            if hi-lo > width:
                width, chord = float(hi-lo), (direction*t+perpendicular*lo, direction*t+perpendicular*hi)
    def physical(p):
        return tuple(float(v) for v in origin+column*p[0]+row*p[1])
    if chord is None:
        raise ValueError("ROI has no measurable perpendicular interior width")
    return RoiDimensions(length, width, tuple(physical(p) for p in ends), tuple(physical(p) for p in chord))
