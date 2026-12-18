"""Conservative physical centripetal Catmull–Rom v1; original anchors stay exact."""
from functools import lru_cache
import numpy as np

INTERPOLATING_METHOD = 'centripetal-catmull-rom-v1'
CHORDS_PER_INTERVAL = 16


@lru_cache(maxsize=8)
def interpolating_points(points):
    """Sixteen chords per interval, including each input anchor exactly once.

    Knots advance by sqrt(distance in mm). Reversals >=120 degrees, extreme
    spacing ratios (>100), or excursions outside a 15%-of-chord capsule use a
    local straight interval. This bounds local interpolation, not anatomical
    correctness or global self-intersections already present in the input path.
    """
    p = np.asarray(points, dtype=float)
    if p.size == 0:
        return ()
    if p.ndim != 2 or p.shape[1] != 3 or len(p) > 4096 or not np.isfinite(p).all():
        raise ValueError('Interpolation requires finite physical 3D points')
    if len(p) <= 2:
        return points
    extended = np.concatenate(((2*p[0]-p[1])[None], p, (2*p[-1]-p[-2])[None]))
    before, a, b, after = extended[:-3], extended[1:-2], extended[2:-1], extended[3:]
    d = np.column_stack((np.linalg.norm(a-before, axis=1), np.linalg.norm(b-a, axis=1),
                         np.linalg.norm(after-b, axis=1)))
    safe = np.all(d > 1e-9, axis=1) & (d.max(axis=1) <= 100*d.min(axis=1))
    denominator = np.maximum(d, 1e-9)
    incoming, chord, outgoing = ((a-before)/denominator[:, 0, None],
                                 (b-a)/denominator[:, 1, None], (after-b)/denominator[:, 2, None])
    safe &= (np.sum(incoming*chord, axis=1) > -.5) & (np.sum(chord*outgoing, axis=1) > -.5)
    h0, h1, h2 = (np.sqrt(denominator)[:, i, None] for i in range(3))
    m1 = h1*((a-before)/h0 - (b-before)/(h0+h1) + (b-a)/h1)
    m2 = h1*((b-a)/h1 - (after-a)/(h1+h2) + (after-b)/h2)
    u = np.arange(1, CHORDS_PER_INTERVAL, dtype=float)[None, :, None]/CHORDS_PER_INTERVAL
    curve = ((2*u**3-3*u**2+1)*a[:, None] + (u**3-2*u**2+u)*m1[:, None]
             + (-2*u**3+3*u**2)*b[:, None] + (u**3-u**2)*m2[:, None])
    along = np.sum((curve-a[:, None])*chord[:, None], axis=2)
    transverse = np.linalg.norm(curve-a[:, None]-along[..., None]*chord[:, None], axis=2)
    ordered = np.column_stack((np.zeros(len(a)), along, d[:, 1]))
    safe &= (np.isfinite(curve).all(axis=(1, 2)) & np.all(np.diff(ordered, axis=1) >= -1e-10, axis=1)
             & np.all(transverse <= .15*d[:, 1, None], axis=1))
    curve = np.where(safe[:, None, None], curve, (1-u)*a[:, None]+u*b[:, None])
    output = np.empty(((len(p)-1)*CHORDS_PER_INTERVAL+1, 3))
    output[:-1].reshape(-1, CHORDS_PER_INTERVAL, 3)[:, 1:] = curve
    # Every anchor is assigned directly, never reconstructed by interpolation.
    output[::CHORDS_PER_INTERVAL] = p
    return tuple(tuple(float(v) for v in row) for row in output)
