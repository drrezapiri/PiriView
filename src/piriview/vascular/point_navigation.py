"""Ordered control-point correspondence on the unchanged represented CPR curve."""
import numpy as np
from .models import VesselPath, smooth_points
from .interpolation import INTERPOLATING_METHOD, CHORDS_PER_INTERVAL


def control_point_arcs_mm(path: VesselPath):
    """Return physical arc, never a reconstruction row or a global nearest point.

    Original and interpolating anchors occur at known ordered curve knots. Legacy
    Chaikin approximates anchors: transport their ordered scalar parameters through
    the *same* corner cutting, then interpolate cumulative physical chord lengths.
    This retains lineage at crossings instead of choosing another nearby branch.
    Legacy interior positions need not pass through the original anchor in 3-D.
    """
    if not isinstance(path, VesselPath):
        raise ValueError('Select a valid ordered path')
    curve = np.asarray(path.curve, dtype=float)
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(curve, axis=0), axis=1))]
    if len(curve) < 2 or not np.isfinite(arc).all() or arc[-1] <= 1e-9:
        raise ValueError('Control point has no valid represented path position')
    if path.smooth_support is not None:
        return np.interp(path.smooth_support.knots_mm, path.smooth_support.stations_mm, arc)
    if not path.smooth or len(path.points) == 2:
        return arc.copy()
    if path.smoothing_method == INTERPOLATING_METHOD:
        return arc[np.arange(len(path.points)) * CHORDS_PER_INTERVAL]
    parameters = smooth_points(tuple((float(i), 0., 0.) for i in range(len(path.points))),
                               path.smoothing_iterations)
    ordered = np.asarray(parameters)[:, 0]
    if len(ordered) != len(arc) or np.any(np.diff(ordered) <= 0):
        raise ValueError('Control point correspondence is ambiguous')
    return np.interp(np.arange(len(path.points)), ordered, arc)


def control_point_arc_mm(path: VesselPath, index: int) -> float:
    if not isinstance(path, VesselPath) or type(index) is not int or not 0 <= index < len(path.points):
        raise ValueError('Select a valid ordered control point')
    return float(control_point_arcs_mm(path)[index])
