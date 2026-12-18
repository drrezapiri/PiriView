"""Centered physical CPR slabs. No Qt, display intensities or source-volume copies."""
from dataclasses import dataclass, replace
import math
import numpy as np
from piriview.core.cancellation import check_cancelled

SLAB_MODES = ('thin', 'mip', 'minip', 'average')
MAX_DEPTH_SAMPLES = 65
TILE_PIXELS = 32768
THICKNESS_LIMITS = (.5, 40.)


@dataclass(frozen=True)
class SlabSettings:
    mode: str = 'thin'
    thickness_mm: float | None = None  # None is resolution-based Automatic.
    last_thick_mode: str = 'mip'

    def __post_init__(self):
        if self.mode not in SLAB_MODES or self.last_thick_mode not in SLAB_MODES[1:]:
            raise ValueError('Invalid CPR slab mode')
        t = self.thickness_mm
        if t is not None and (isinstance(t, bool) or not isinstance(t, (int, float))
                              or not math.isfinite(t) or not .5 <= t <= 40.):
            raise ValueError('CPR slab thickness must be 0.5–40 mm')
        if t is not None:object.__setattr__(self,'thickness_mm',round(float(t),2))
        if self.mode != 'thin':
            object.__setattr__(self, 'last_thick_mode', self.mode)


def automatic_thickness(source):
    spacing = np.linalg.norm([source.slice_step, source.row_step, source.column_step], axis=1)
    return round(float(np.clip(6 * spacing.min(), 2., 12.)),2)


def effective_slab(view, source):
    if view.kind not in ('straightened', 'stretched') or view.slab.mode == 'thin':
        return 'thin', 0.
    return view.slab.mode, (automatic_thickness(source) if view.slab.thickness_mm is None else view.slab.thickness_mm)


@dataclass(frozen=True)
class SlabSampling:
    mode: str
    thickness_mm: float
    offsets_mm: np.ndarray
    density_limited: bool
    undefined_normals: int
    # points_lps remains the CENTER SURFACE map, not the intensity contributor.
    intensity_location: str


def surface_normals(surface, geometry):
    """Normals to the physical sheet, not the source acquisition or screen plane.

    Straightened uses derivatives of its sampled ruled sheet, including lateral
    variation of the longitudinal derivative in a twisting frame. Interior rows
    use symmetric differences, endpoints one-sided differences (discrete-sheet
    convention at creases). Stretched's constant rulings permit exact per-segment
    derivatives; use the outgoing segment at a corner, incoming at the last end.
    Undefined/near-collinear derivatives remain invalid, never arbitrary axes.
    """
    points = surface.points_lps
    footprint = np.isfinite(points).all(axis=-1)
    mapping = surface.mapping
    if surface.surface_context is not None and surface.surface_context.representation=='stretched':
        y,x=np.meshgrid(surface.row_mm,surface.column_mm,indexing='ij')
        return surface.surface_context.normals(np.stack((y,x),axis=-1))
    if mapping is not None and mapping.mode == 'stretched':
        arcs = mapping.row_arcs
        indices = np.clip(np.searchsorted(geometry.curve_arc_mm, arcs, side='right')-1,
                          0, len(geometry.curve_tangents)-1)
        tangent = geometry.curve_tangents[indices]
        cross = np.cross(tangent, mapping.axes[0])[:, None, :]
        cross = np.broadcast_to(cross, points.shape)
    else:
        along = np.gradient(points, surface.row_mm, axis=0)
        across = np.gradient(points, surface.column_mm, axis=1)
        cross = np.cross(along, across)
        scale = np.linalg.norm(along, axis=-1) * np.linalg.norm(across, axis=-1)
        footprint &= np.isfinite(scale) & (scale > 1e-12)
        cross = np.divide(cross, scale[..., None], out=np.full_like(cross, np.nan), where=scale[..., None]>1e-12)
    length = np.linalg.norm(cross, axis=-1)
    valid = footprint & np.isfinite(length) & (length > 1e-6)
    normal = np.divide(cross, length[..., None], out=np.full(points.shape, np.nan), where=valid[..., None])
    return normal, valid


def depth_offsets(thickness, normals, dataset):
    from .cpr import _readonly
    basis = np.array([dataset.mpr_geometry.slice_step, dataset.mpr_geometry.row_step,
                      dataset.mpr_geometry.column_step]).T
    voxel_rates = normals @ np.linalg.inv(basis).T
    # At most half a voxel in every source index direction, for every slab ray.
    step = .5 / float(np.abs(voxel_rates).max())
    wanted = max(1, math.ceil(thickness / (2 * step)))
    half = min((MAX_DEPTH_SAMPLES-1)//2, wanted)
    return _readonly(np.linspace(-thickness/2, thickness/2, 2*half+1)), half < wanted


def composite_slab(surface, geometry, dataset, mode, thickness):
    from .cpr import _sample
    if mode == 'thin':
        return surface  # Preserve thin values and maps exactly, without derivatives.
    if mode not in SLAB_MODES[1:]:
        raise ValueError('Invalid CPR slab mode')
    if surface.plane is not None:raise ValueError('Vessel-orthogonal views are thin-only')
    if surface.surface_context is None and surface.mapping is not None and surface.mapping.mode != 'stretched':
        raise ValueError('Projected CPR is thin-only')
    SlabSettings(mode, thickness)
    normals, valid = surface_normals(surface, geometry)
    ids = np.flatnonzero(valid)
    if not len(ids):
        raise ValueError('CPR surface has no defined slab normals; edit the path or use Thin')
    flat_normals = normals.reshape(-1, 3)
    offsets, limited = depth_offsets(thickness, flat_normals[ids], dataset)
    values = np.full(surface.values.size, np.nan, dtype=np.float32)
    centers = surface.points_lps.reshape(-1, 3)
    for start in range(0, len(ids), TILE_PIXELS):
        index = ids[start:start+TILE_PIXELS]
        center, normal = centers[index], flat_normals[index]
        count = np.zeros(len(index), dtype=np.uint16)
        accumulator = np.zeros(len(index)) if mode == 'average' else np.full(len(index), -np.inf if mode == 'mip' else np.inf)
        for offset in offsets:
            check_cancelled()
            sample = _sample(geometry, dataset, center + offset*normal)
            finite = np.isfinite(sample)
            count += finite
            if mode == 'average':
                accumulator[finite] += sample[finite]
            elif mode == 'mip':
                np.maximum(accumulator, sample, out=accumulator, where=finite)
            else:
                np.minimum(accumulator, sample, out=accumulator, where=finite)
        if mode == 'average':
            np.divide(accumulator, count, out=accumulator, where=count>0)
        values[index] = np.where(count>0, accumulator, np.nan)
    values = values.reshape(surface.values.shape)
    values.flags.writeable = False
    info = SlabSampling(mode, thickness, offsets, limited, int(np.count_nonzero(np.isfinite(surface.points_lps).all(axis=-1) & ~valid)),
                        'no_unique_source' if mode == 'average' else 'extremum_along_surface_normal')
    return replace(surface, values=values, slab=info)
