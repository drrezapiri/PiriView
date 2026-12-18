"""Bounded adaptive editable handles, preserving accepted smooth geometry."""
from dataclasses import replace
import numpy as np
from .smooth_support import SmoothSupport, MAX_SUPPORT_POINTS, SHAPE_TOLERANCE_MM

# Precise support targets 5 mm per side on curved regions, 10 mm on nearly
# straight regions. Three guards also bound the automatic flexible radius.
CURVED_SPACING_MM = 5.
STRAIGHT_SPACING_MM = 10.
STRAIGHT_DEVIATION_MM = .05
MAX_NEW_HANDLES = 9  # Curve handle, three guards/side, two flexible boundary caps.
MIN_ARC_GAP_MM = .02


def curve_arcs(curve):
    p = np.asarray(curve, dtype=float)
    return np.r_[0., np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]


def at_arc(curve, arcs, position):
    return tuple(float(np.interp(position, arcs, np.asarray(curve)[:, i])) for i in range(3))


def local_spacing(curve, arcs, center):
    a, b = max(0., center-10.), min(arcs[-1], center+10.)
    samples = np.asarray([at_arc(curve, arcs, s) for s in np.linspace(a, b, 33)])
    chord = samples[-1]-samples[0]
    length = np.linalg.norm(chord)
    if length < MIN_ARC_GAP_MM:
        return CURVED_SPACING_MM
    direction = chord/length
    deviation = np.linalg.norm(samples-samples[0]-((samples-samples[0])@direction)[:, None]*direction, axis=1)
    return STRAIGHT_SPACING_MM if max(deviation) <= STRAIGHT_DEVIATION_MM else CURVED_SPACING_MM


def capture(path, anchors, knots, densify=()):
    """Retain every original chord; only split chords, never refit a spline.

    Sixteen subintervals across a newly controlled interval sample the C2 offset
    field. The original vertices remain, so the pre-edit represented shape and
    length are preserved to 1e-6 mm (in practice roundoff). Repeated drags without
    new handles reuse the identical support rather than adding geometry samples.
    """
    curve = np.asarray(path.curve)
    arcs = curve_arcs(curve)
    keep = np.r_[True, np.diff(arcs) > 1e-9]
    curve, arcs = curve[keep], arcs[keep]
    if len(curve) < 2 or np.any(np.diff(knots) <= 1e-9):
        raise ValueError('Degenerate smooth geometry cannot be refined safely')
    stations = list(arcs) + list(knots)
    for i in densify:
        stations.extend(np.linspace(knots[i], knots[i+1], 17))
    stations = np.unique(stations)
    # Near-identical floating stations can occur when an existing knot was
    # already an original vertex; keep the exact knots, drop numerical slivers.
    knot_set = set(knots)
    cleaned = []
    for s in stations:
        if cleaned and s-cleaned[-1] <= 1e-9:
            if s in knot_set:cleaned[-1] = s
        else:cleaned.append(s)
    stations = np.asarray(cleaned)
    if len(stations) > MAX_SUPPORT_POINTS:
        raise ValueError('Smooth-path detail limit reached; refinement was not applied')
    represented = tuple(at_arc(curve, arcs, s) for s in stations)
    support = SmoothSupport(tuple(anchors), tuple(knots), represented, tuple(stations))
    # In addition to chord preservation, validate the independent length oracle.
    if abs(curve_arcs(represented)[-1]-arcs[-1]) > SHAPE_TOLERANCE_MM:
        raise ValueError('Refinement could not preserve the physical curve tolerance')
    return support


def refine(path, index=None, arc_mm=None, flexible=False, radius_mm=None):
    """Return an unpublished refined baseline and selected index for one drag.

    Original anchors keep their order/coordinates, including legacy off-curve
    anchors. New handles are exact locations on the current represented curve.
    Refinement is local to three spacing lengths and flexible support boundaries,
    with at most nine new handles.
    Calling this function alone never changes service state, history or saving.
    """
    from .models import MAX_POINTS
    from .point_navigation import control_point_arcs_mm
    if not path.smooth:
        if arc_mm is not None:raise ValueError('Curve handles require a smoothed path')
        return path, index
    curve = path.curve
    arcs = curve_arcs(curve)
    knots = control_point_arcs_mm(path)
    if arc_mm is None:
        if type(index) is not int or not 0 <= index < len(path.points):
            raise ValueError('Select a valid control point')
        center = float(knots[index])
    else:
        center = float(arc_mm)
        if not np.isfinite(center) or not 0 <= center <= arcs[-1]:
            raise ValueError('Select a valid physical curve location')
        nearest = int(np.argmin(abs(knots-center)))
        index = nearest if abs(knots[nearest]-center) < MIN_ARC_GAP_MM else None
        if index is not None:center = float(knots[index])
    reuse=False
    if path.smooth_support is not None and index is not None:
        # Hysteresis: a small edit can turn a previously straight region curved.
        # Do not halve its established handle spacing on the very next gesture.
        # Revisit only if motion has actually stretched adjacent support beyond
        # the 15-mm reuse bound, or a new, unprepared curve location is chosen.
        adjacent=np.diff(knots)[max(0,index-1):min(len(knots)-1,index+1)]
        reuse=max(adjacent,default=0.) <= 1.5*STRAIGHT_SPACING_MM
    spacing = local_spacing(curve, arcs, center)
    entries = [(float(s), p, i) for i, (s, p) in enumerate(zip(knots, path.points))]
    if index is None:entries.append((center, at_arc(curve, arcs, center), 'handle'))
    # Decide once from the original spacing, in order outwards from the handle.
    for direction in (() if reuse else (-1, 1)):
        for n in (1, 2, 3):
            s = center+direction*n*spacing
            if not MIN_ARC_GAP_MM < s < arcs[-1]-MIN_ARC_GAP_MM:continue
            ordered = sorted(e[0] for e in entries)
            j = np.searchsorted(ordered, s)
            if (ordered[j]-ordered[j-1] <= 1.5*spacing
                    or min(s-ordered[j-1], ordered[j]-s) < .5*spacing):continue
            p = at_arc(curve, arcs, s)
            # A pre-existing smooth excursion may be outside the source volume.
            # Never turn it into an invalid stored control point.
            if not path.source.contains(p):continue
            entries.append((s, p, 'guard'))
    if flexible:
        # Cap long intervals at the influence boundary. Otherwise a positively
        # weighted inner anchor could drag a distant section of a sparse curve
        # even though every anchor outside R correctly has zero weight.
        from .deformation import automatic_radius
        ordered=sorted(entries,key=lambda e:e[0])
        chosen=next(i for i,e in enumerate(ordered) if e[2]==('handle' if index is None else index))
        radius=automatic_radius(tuple(e[0] for e in ordered),chosen) if radius_mm is None else float(radius_mm)
        if not np.isfinite(radius) or radius<=0:raise ValueError('Influence radius must be positive finite millimeters')
        radius=float(np.clip(radius,.001,1e6))
        for s in (center-radius,center+radius):
            if not MIN_ARC_GAP_MM < s < arcs[-1]-MIN_ARC_GAP_MM:continue
            # Reuse a nearby established cap after modest deformation instead
            # of adding a slightly shifted one on every subsequent gesture.
            tolerance=max(MIN_ARC_GAP_MM,.25*min(spacing,radius))
            if min(abs(s-e[0]) for e in entries)<tolerance:continue
            p=at_arc(curve,arcs,s)
            if path.source.contains(p):entries.append((s,p,'guard'))
    entries.sort(key=lambda e:e[0])
    if len(entries) > MAX_POINTS or len(entries)-len(path.points) > MAX_NEW_HANDLES:
        raise ValueError('Path control-point limit reached; refinement was not applied')
    # Omit guard points that would collide physically with their ordered neighbor.
    for j in range(len(entries)-1, -1, -1):
        if entries[j][2] != 'guard':continue
        p = np.asarray(entries[j][1])
        if any(np.linalg.norm(p-entries[k][1]) < .01 for k in (j-1,j+1) if 0 <= k < len(entries)):
            entries.pop(j)
    selected = next(i for i, e in enumerate(entries) if e[2] == ('handle' if index is None else index))
    if path.smooth_support is not None and len(entries) == len(path.points):
        return path, selected
    anchors = tuple(e[1] for e in entries)
    positions = tuple(e[0] for e in entries)
    local = tuple(i for i in range(len(entries)-1)
                  if positions[i+1] >= center-3*spacing and positions[i] <= center+3*spacing)
    support = capture(path, anchors, positions, local)
    return replace(path, points=anchors, smooth_support=support), selected


def reanchor(path, points, knots, references=None, densify=()):
    """Manual ordered insertion/deletion retains captured smooth detail."""
    anchors=tuple(points) if references is None else tuple(references)
    return replace(path, points=tuple(points), smooth_support=capture(path, anchors, tuple(knots), densify))


def curve_hit(segments, pointer, radius=7.):
    """Unique ordered hit among screen segments (index, a, b, start_arc, end_arc).

    Adjacent chords form one candidate. Distinct in-halo branches refuse instead
    of choosing an unrelated segment by nearest 2-D proximity at an overlap.
    """
    hits = []
    pointer = np.asarray(pointer)
    for index, a, b, sa, sb in segments:
        a, b = np.asarray(a), np.asarray(b)
        d = b-a;length2 = d@d
        t = float(np.clip((pointer-a)@d/length2, 0, 1)) if length2 > 1e-12 else 0.
        distance = float(np.linalg.norm(pointer-(a+t*d)))
        if distance <= radius:hits.append((index, distance, sa+t*(sb-sa)))
    if not hits:return None
    hits.sort()
    if any(b[0] > a[0]+1 for a, b in zip(hits, hits[1:])):
        raise ValueError('Overlapping path segments are ambiguous here; select a numbered control point')
    return min(hits, key=lambda h:h[1])[2]
