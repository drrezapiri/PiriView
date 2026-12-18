"""Slice-proximity clipping of physical 3D paths; never whole-volume flattening."""
from dataclasses import dataclass
import numpy as np
from piriview.imaging.geometry import PlaneGeometry
from .models import PathSource


@dataclass(frozen=True)
class PathPlane:
    source: PathSource
    geometry: PlaneGeometry
    shape: tuple
    half_thickness: float
    stamp: tuple

    @property
    def normal(self):
        n = np.cross(self.geometry.row_step, self.geometry.column_step)
        return n / np.linalg.norm(n)

    def signed_distance(self, physical):
        return float(np.dot(np.asarray(physical) - self.geometry.origin, self.normal))

    def pixel(self, physical):
        return self.geometry.pixel_coordinates(physical)[:2]

    def point(self, row, column):
        if not np.isfinite([row, column]).all() or not all(-.5 <= v <= n - .5 for v, n in zip((row, column), self.shape)):
            return None
        p = self.geometry.patient_point(float(row), float(column))
        return p if self.source.contains(p) else None


def clipped_segments(points, plane):
    """Return original edge index, clipped physical endpoints and edge fractions."""
    p = np.asarray(points, dtype=float)
    if len(p) < 2:
        return ()
    distances = (p - plane.geometry.origin) @ plane.normal
    delta = np.diff(distances)
    parallel = np.abs(delta) < 1e-12
    safe = np.where(parallel, 1., delta)
    u = (-plane.half_thickness - distances[:-1]) / safe
    v = (plane.half_thickness - distances[:-1]) / safe
    low = np.where(parallel, 0., np.maximum(0., np.minimum(u, v)))
    high = np.where(parallel, 1., np.minimum(1., np.maximum(u, v)))
    valid = (low <= high) & (~parallel | (np.abs(distances[:-1]) <= plane.half_thickness + 1e-8))
    return tuple((int(i), tuple(p[i] + (p[i+1]-p[i])*low[i]),
                  tuple(p[i] + (p[i+1]-p[i])*high[i]), float(low[i]), float(high[i]))
                 for i in np.flatnonzero(valid))


def projected_geometry(control, curve, plane):
    segments = clipped_segments(curve, plane)
    basis = np.column_stack((plane.geometry.row_step, plane.geometry.column_step))
    inverse = np.linalg.pinv(basis)
    def pixels(points):
        if not len(points):
            return ()
        coordinates = (np.asarray(points)-plane.geometry.origin) @ inverse.T
        return tuple(tuple(float(x) for x in row) for row in coordinates)
    ends = pixels([p for _, a, b, _, _ in segments for p in (a, b)])
    handles = [(i, p) for i, p in enumerate(control) if abs(plane.signed_distance(p)) <= plane.half_thickness + 1e-8]
    return tuple(zip(ends[::2], ends[1::2])), tuple(zip((i for i, _ in handles), pixels([p for _, p in handles])))
