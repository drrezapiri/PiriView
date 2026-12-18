"""Versioned local edit support for an already displayed smooth physical curve.

This captures the existing *represented polyline*, not a refit of its anchors.
Control-point deltas interpolate with a C2 partition of unity on fixed physical
arc knots. Thus changing one anchor has compact support, and cannot trigger the
Catmull–Rom safety/parameterization branches again. Samples are geometry detail,
not additional editable control points. Original smoothing provenance is retained.
"""
from dataclasses import dataclass
from functools import lru_cache
from numbers import Real
import numpy as np

MAX_SUPPORT_POINTS = 100000
SHAPE_TOLERANCE_MM = 1e-6


def triples(value, maximum):
    try:a = np.asarray(value, dtype=float)
    except (TypeError,ValueError) as error:raise ValueError('Invalid smooth-path support coordinates') from error
    if (not isinstance(value, (list, tuple)) or a.ndim != 2 or a.shape[1] != 3
            or not 2 <= len(a) <= maximum or not np.isfinite(a).all() or np.any(np.abs(a) > 1e9)):
        raise ValueError('Invalid smooth-path support coordinates')
    if any(not isinstance(v,Real) or isinstance(v,(bool,np.bool_)) for row in value for v in row):
        raise ValueError('Invalid smooth-path support coordinates')
    return tuple(map(tuple, a.tolist()))


def ordered(value, count):
    try:a = np.asarray(value, dtype=float)
    except (TypeError,ValueError) as error:raise ValueError('Invalid ordered smooth-path support positions') from error
    if (not isinstance(value, (list, tuple)) or a.shape != (count,) or not np.isfinite(a).all()
            or a[0] != 0. or a[-1] > 1e12 or np.any(np.diff(a) <= 1e-9)):
        raise ValueError('Invalid ordered smooth-path support positions')
    if any(not isinstance(v,Real) or isinstance(v,(bool,np.bool_)) for v in value):
        raise ValueError('Invalid ordered smooth-path support positions')
    return tuple(a.tolist())


@dataclass(frozen=True)
class SmoothSupport:
    anchors: tuple
    knots_mm: tuple
    points: tuple
    stations_mm: tuple
    version: int = 1

    def __post_init__(self):
        if type(self.version) is not int or self.version != 1:
            raise ValueError('Unsupported smooth-path support version')
        object.__setattr__(self, 'anchors', triples(self.anchors, 4096))
        object.__setattr__(self, 'points', triples(self.points, MAX_SUPPORT_POINTS))
        object.__setattr__(self, 'knots_mm', ordered(self.knots_mm, len(self.anchors)))
        object.__setattr__(self, 'stations_mm', ordered(self.stations_mm, len(self.points)))
        if abs(self.knots_mm[-1] - self.stations_mm[-1]) > SHAPE_TOLERANCE_MM:
            raise ValueError('Smooth-path support must span the complete ordered path')
        # Every anchor must have its explicit ordered geometry station. Legacy
        # Chaikin anchors need not coincide with the curve at that station.
        if not np.all(np.isin(self.knots_mm, self.stations_mm)):
            raise ValueError('Missing smooth-path support knot')
        if self.points[0]!=self.anchors[0] or self.points[-1]!=self.anchors[-1]:
            raise ValueError('Smooth-path support must preserve its endpoint anchors')
        arc=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(self.points,axis=0),axis=1))]
        if np.max(np.abs(arc-self.stations_mm)) > SHAPE_TOLERANCE_MM:
            raise ValueError('Smooth-path support positions must be physical arc lengths')

    def curve(self, points):
        return supported_points(self, points)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) != set(cls.__dataclass_fields__):
            raise ValueError('Invalid smooth-path support fields')
        return cls(**value)


@lru_cache(maxsize=8)
def supported_points(support, points):
    if points == support.anchors:
        return support.points
    if len(points) != len(support.anchors):
        raise ValueError('Smooth-path support does not match its control points')
    knots = np.asarray(support.knots_mm)
    stations = np.asarray(support.stations_mm)
    intervals = np.clip(np.searchsorted(knots, stations, side='right')-1, 0, len(knots)-2)
    t = np.clip((stations-knots[intervals])/(knots[intervals+1]-knots[intervals]), 0., 1.)
    h = t**3*(10.-15.*t+6.*t**2)
    delta = np.asarray(points)-support.anchors
    curve = np.asarray(support.points)+(1-h[:, None])*delta[intervals]+h[:, None]*delta[intervals+1]
    # Retain exact interpolating anchors (including endpoints/new handles),
    # without snapping legacy off-curve interior anchors onto the curve.
    indices=np.searchsorted(stations,knots)
    exact=np.all(np.asarray(support.points)[indices]==support.anchors,axis=1)
    curve[indices[exact]]=np.asarray(points)[exact]
    return tuple(map(tuple, curve.tolist()))
