"""Headless CPR reference geometry in source LPS mm; no Viewer/cell/job state.

A PathGeometry binds an immutable VesselPath snapshot. Rows of longitudinal output
are physical arc positions; columns offset along transported N. Orthogonal planes
use rows=N, columns=B, with T cross N = B. Outputs retain the full physical map.
This module provides thin reference reslices only, not a graphical CPR workflow.
"""
from dataclasses import dataclass
from math import ceil
import numpy as np
from piriview.core.cancellation import check_cancelled
from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.resampling import sample_points
from .models import PathSource, VesselPath

MAX_SAMPLES = 1_000_000
_EPS = 1e-9


def _readonly(values):
    values = np.asarray(values, dtype=float)
    values.flags.writeable = False
    return values


def _positive(value, name):
    if isinstance(value, (bool, np.bool_)) or not np.isscalar(value):
        raise ValueError(f'{name} must be a positive finite number')
    value = float(value)
    if not np.isfinite(value) or value <= 0:
        raise ValueError(f'{name} must be a positive finite number')
    return value


def _unit(vector):
    length = np.linalg.norm(vector)
    if not np.isfinite(length) or length < _EPS:
        raise ValueError('Degenerate vascular direction')
    return vector / length


def _transport(normal, previous, tangent):
    """Minimal Rodrigues rotation; exact reversal uses the previous transverse axis."""
    axis = np.cross(previous, tangent)
    sine = np.linalg.norm(axis)
    cosine = float(np.clip(np.dot(previous, tangent), -1, 1))
    if sine > 1e-10:
        axis /= sine
        normal = cosine*normal + sine*np.cross(axis, normal) + (1-cosine)*np.dot(axis, normal)*axis
    # At 180 degrees, rotation about N leaves N fixed. Handed B necessarily flips.
    return _unit(normal - np.dot(normal, tangent)*tangent)


def path_curve(path):
    """The represented physical curve and chord arc stations, without image sampling."""
    if not isinstance(path, VesselPath):
        raise ValueError('CPR geometry requires a VesselPath snapshot')
    curve = np.asarray(path.curve, dtype=float)
    # Discard numerically coincident consecutive derived samples, never edit anchors.
    keep = np.r_[True, np.linalg.norm(np.diff(curve, axis=0), axis=1) > _EPS]
    curve = curve[keep]
    if len(curve) < 2:
        raise ValueError('CPR requires a nonzero physical path length')
    arc = np.r_[0., np.cumsum(np.linalg.norm(np.diff(curve, axis=0), axis=1))]
    return curve, arc


def arc_length_mm(path):
    """Length of the path's displayed representation, a chordal approximation if smooth."""
    return float(path_curve(path)[1][-1])


def _position(curve, arc, position):
    if isinstance(position, (bool, np.bool_)) or not np.isscalar(position):
        raise ValueError('Path position must be finite millimetres within the path')
    s = float(position)
    if not np.isfinite(s) or not 0 <= s <= arc[-1]:
        raise ValueError('Path position must be finite millimetres within the path')
    index = min(int(np.searchsorted(arc, s, side='right'))-1, len(curve)-2)
    segment = curve[index+1]-curve[index]
    tangent = _unit(segment)
    center = curve[index] + ((s-arc[index])/(arc[index+1]-arc[index]))*segment
    if s == arc[-1]:
        center = curve[-1].copy()
    elif s == arc[index] and index > 0:
        bisector = _unit(curve[index]-curve[index-1]) + tangent
        if np.linalg.norm(bisector) > _EPS:
            tangent = _unit(bisector)
    return center, tangent


@dataclass(frozen=True)
class PathGeometry:
    path: VesselPath
    curve: np.ndarray
    curve_arc_mm: np.ndarray
    curve_tangents: np.ndarray
    curve_normals: np.ndarray
    arc_mm: np.ndarray
    centers: np.ndarray
    tangents: np.ndarray
    normals: np.ndarray
    binormals: np.ndarray
    vertex_tangents: np.ndarray | None = None
    vertex_normals: np.ndarray | None = None

    @property
    def length_mm(self):
        return float(self.curve_arc_mm[-1])

    def at(self, position_mm):
        """Exact location on the represented curve, never a chord across resampled bends.

        Captured smooth curves interpolate vertex tangent/frame estimates.
        Legacy polylines retain local segment directions and knot bisectors.
        Both fields are independent of output sampling; pixels are not accessed.
        """
        check_cancelled()
        center, tangent = _position(self.curve, self.curve_arc_mm, position_mm)
        index = min(int(np.searchsorted(self.curve_arc_mm, position_mm, side='right'))-1, len(self.curve)-2)
        if self.vertex_tangents is not None:
            tangent, normal = _continuous_frame(self.curve_arc_mm, self.vertex_tangents,
                                                self.vertex_normals, position_mm)
        else:
            normal = _transport(self.curve_normals[index], self.curve_tangents[index], tangent)
        return center, tangent, normal, np.cross(tangent, normal)


def _continuous_frame(arc, tangents, normals, position):
    """Continuous minimal rotation between supported-curve vertex frames.

    Positions stay on the exact represented chords. Unit bisectors estimate the
    tangent at a vertex, instead of switching from a segment direction to a lone
    bisector exactly at a knot. True reversals remain geometrically ambiguous;
    choose the outgoing direction safely rather than normalizing a zero vector.
    """
    i = min(int(np.searchsorted(arc, position, side='right'))-1, len(arc)-2)
    fraction = float((position-arc[i])/(arc[i+1]-arc[i]))
    mixed = (1-fraction)*tangents[i]+fraction*tangents[i+1]
    tangent = (_unit(mixed) if np.linalg.norm(mixed) > _EPS
               else tangents[i if fraction < .5 else i+1])
    normal = _transport(normals[i], tangents[i], tangent)
    return tangent, normal


def initial_frame(curve, initial_reference=(1.,0.,0.)):
    """The authoritative initial path frame, without transporting the whole curve."""
    reference = np.asarray(initial_reference, dtype=float)
    if reference.shape != (3,) or not np.isfinite(reference).all() or np.linalg.norm(reference) < _EPS:
        raise ValueError('Initial reference must be a finite nonzero physical 3D direction')
    tangent = _unit(curve[1]-curve[0])
    normal = reference - np.dot(reference, tangent)*tangent
    if np.linalg.norm(normal) < _EPS:
        reference = np.eye(3)[np.argmin(np.abs(tangent))]
        normal = reference-np.dot(reference, tangent)*tangent
    normal = _unit(normal)
    return tangent,normal,np.cross(tangent,normal)


def parameterize_path(path, step_mm=1., initial_reference=(1., 0., 0.)):
    """Uniform physical arc intervals plus the exact final endpoint.

    Parallel transport walks EVERY curve vertex, even when the requested sample
    interval skips a bend. A parallel initial reference falls back to the least
    aligned LPS axis. Exact U-turns are ambiguous and use N as the rotation axis.
    """
    step = _positive(step_mm, 'Arc interval')
    curve, arc = path_curve(path)
    ratio = float(arc[-1])/step
    if not np.isfinite(ratio) or ratio > MAX_SAMPLES-1:
        raise ValueError('CPR path exceeds the sample limit; increase the arc interval')
    count = max(1, ceil(ratio-1e-10))
    positions = np.r_[np.arange(count, dtype=float)*step, arc[-1]]
    tangent,normal,_ = initial_frame(curve,initial_reference)
    segment_tangents = np.diff(curve, axis=0) / np.diff(arc)[:, None]
    segment_normals = [normal]
    for previous, current in zip(segment_tangents, segment_tangents[1:]):
        check_cancelled()
        normal = _transport(normal, previous, current)
        segment_normals.append(normal)
    segment_normals = np.asarray(segment_normals)
    vertex_tangents = vertex_normals = None
    if path.smooth_support is not None:
        # Captured dense geometry has a continuous orientation field; legacy
        # unsupported polylines retain their established corner semantics.
        bisectors = segment_tangents[:-1]+segment_tangents[1:]
        lengths = np.linalg.norm(bisectors, axis=1)
        bisectors = np.divide(bisectors, lengths[:, None], out=segment_tangents[1:].copy(),
                              where=lengths[:, None] > _EPS)
        vertex_tangents = np.vstack((segment_tangents[0], bisectors, segment_tangents[-1]))
        vertex_normals = [segment_normals[0]]
        for previous, current in zip(vertex_tangents, vertex_tangents[1:]):
            check_cancelled()
            vertex_normals.append(_transport(vertex_normals[-1], previous, current))
        vertex_normals = np.asarray(vertex_normals)
    centers, tangents, normals = [], [], []
    for s in positions:
        check_cancelled()
        center, current = _position(curve, arc, s)
        index = min(int(np.searchsorted(arc, s, side='right'))-1, len(curve)-2)
        if vertex_tangents is not None:
            current, normal = _continuous_frame(arc, vertex_tangents, vertex_normals, s)
        else:
            normal = _transport(segment_normals[index], segment_tangents[index], current)
        centers.append(center); tangents.append(current); normals.append(normal)
    centers, tangents, normals = map(np.asarray, (centers, tangents, normals))
    return PathGeometry(path, *map(_readonly, (curve, arc, segment_tangents, segment_normals,
                                              positions, centers, tangents, normals,
                                              np.cross(tangents, normals))),
                        None if vertex_tangents is None else _readonly(vertex_tangents),
                        None if vertex_normals is None else _readonly(vertex_normals))


@dataclass(frozen=True)
class Reslice:
    """Physical surface map. With slab metadata, points_lps is NOT an intensity origin."""
    path: VesselPath
    values: np.ndarray
    points_lps: np.ndarray
    row_mm: np.ndarray
    column_mm: np.ndarray
    plane: PlaneGeometry | None = None
    position_mm: float | None = None
    mapping: object | None = None
    slab: object | None = None
    surface_context: object | None = None


def _axis(width_mm, pixel_mm):
    width = _positive(width_mm, 'Field of view')
    step = _positive(pixel_mm, 'Pixel interval')
    ratio = width/(2*step)
    if not np.isfinite(ratio) or ratio > (MAX_SAMPLES-1)//2:
        raise ValueError('CPR field of view exceeds the sample limit')
    half = max(1, ceil(ratio-1e-10))
    return np.arange(-half, half+1, dtype=float)*step


def _sample(geometry, dataset, locations):
    if (not isinstance(dataset, LoadedImageDataset)
            or dataset.mpr_geometry is None or PathSource.from_dataset(dataset) != geometry.path.source):
        raise ValueError('CPR sampling requires the path original source image and geometry')
    return sample_points(dataset.volume, dataset.mpr_geometry, locations)


def straightened_reslice(geometry, dataset, width_mm=40., pixel_mm=.5, rotation_deg=0.):
    """Thin reference longitudinal reslice, rows=arc mm, columns=transported N mm."""
    offsets = _axis(width_mm, pixel_mm)
    if len(offsets)*len(geometry.arc_mm) > MAX_SAMPLES:
        raise ValueError('CPR reslice exceeds the sample limit')
    if not np.isfinite(rotation_deg):raise ValueError('Invalid CPR rotation')
    angle=np.deg2rad(float(rotation_deg)%360.)
    directions=np.cos(angle)*geometry.normals+np.sin(angle)*geometry.binormals
    locations = geometry.centers[:, None, :] + offsets[None, :, None]*directions[:, None, :]
    return Reslice(geometry.path, _sample(geometry, dataset, locations), _readonly(locations),
                   geometry.arc_mm, _readonly(offsets))


def orthogonal_reslice(geometry, dataset, position_mm, size_mm=(40., 40.), pixel_mm=(.5, .5)):
    """Thin plane at exact path arc position; row=N, column=B, normal=T in LPS."""
    if len(size_mm) != 2 or len(pixel_mm) != 2:
        raise ValueError('Cross-section size and pixel intervals require two values')
    rows, columns = (_axis(width, step) for width, step in zip(size_mm, pixel_mm))
    if len(rows)*len(columns) > MAX_SAMPLES:
        raise ValueError('CPR reslice exceeds the sample limit')
    center, tangent, normal, binormal = geometry.at(position_mm)
    locations = center + rows[:, None, None]*normal + columns[None, :, None]*binormal
    plane = PlaneGeometry(tuple(locations[0, 0]), tuple(normal*pixel_mm[0]), tuple(binormal*pixel_mm[1]),
                          geometry.path.source.frame_uid)
    return Reslice(geometry.path, _sample(geometry, dataset, locations), _readonly(locations),
                   _readonly(rows), _readonly(columns), plane, float(position_mm))
