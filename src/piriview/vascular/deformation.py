"""Drag-start physical deformation snapshots, shared by native and CPR gestures."""
from dataclasses import dataclass, replace
from functools import lru_cache
import numpy as np
from .models import VesselPath, point
from .point_navigation import control_point_arcs_mm


def automatic_radius(arcs, index):
    """Reach three available neighbors per side; physical distances retain uneven spacing.

    The outer neighbor retains a small influence. Short paths use their available
    anchors. A 0.001-mm floor also makes degenerate input deterministic.
    """
    arcs = np.asarray(arcs, dtype=float)
    if arcs.ndim != 1 or not np.isfinite(arcs).all() or np.any(np.diff(arcs) < 0):
        raise ValueError('Invalid ordered physical path positions')
    if type(index) is not int or not 0 <= index < len(arcs):
        raise ValueError('Select a valid control point')
    distances = [abs(arcs[j]-arcs[index]) for j in (max(0,index-3),min(len(arcs)-1,index+3)) if j != index]
    return max(.001, 1.2*max(distances, default=0.))


@lru_cache(maxsize=32)
def radius_limits(path):
    arcs = control_point_arcs_mm(path)
    gaps = np.diff(arcs); positive = gaps[gaps > 1e-9]
    low = max(.001, min(.1, float(positive.min()/10) if len(positive) else .001))
    return low, max(low, float(arcs[-1]))


@dataclass(frozen=True)
class Deformation:
    path: VesselPath
    index: int
    arcs: tuple
    radius_mm: float
    weights: tuple
    original_path: VesselPath
    original_index: int | None

    @classmethod
    def begin(cls, path, index, flexible=False, radius_mm=None, *, refine=False, arc_mm=None):
        original = path
        original_index = index
        if refine:
            from .refinement import refine as prepare
            path, index = prepare(path, index, arc_mm, flexible, radius_mm)
        if type(index) is not int or not 0 <= index < len(path.points):
            raise ValueError('Select a valid control point')
        arcs = control_point_arcs_mm(path)
        radius = automatic_radius(arcs,index) if radius_mm is None else float(radius_mm)
        if not np.isfinite(radius) or radius <= 0:
            raise ValueError('Influence radius must be positive finite millimeters')
        radius = float(np.clip(radius,.001,1e6))
        t = np.minimum(1.,np.abs(arcs-arcs[index])/radius)
        # C2 compact support: flat derivative at the center and at the boundary.
        weights = 1.-(6*t**5-15*t**4+10*t**3) if flexible else np.zeros(len(arcs))
        weights[t >= 1] = 0.
        weights[index] = 1.
        return cls(path,index,tuple(arcs),radius,tuple(np.clip(weights,0.,1.)),original,original_index)

    def displaced(self, delta):
        delta = np.asarray(point(tuple(delta)))
        points = np.asarray(self.path.points)+np.asarray(self.weights)[:,None]*delta
        # Model validation happens before publication: invalid positions never
        # partially mutate the service, transaction or last valid preview.
        return replace(self.path, points=tuple(map(tuple,points)))
