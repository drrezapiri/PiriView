"""Bounded display-only scalar sampling in segmentation physical coordinates.

Zero is reserved for transparent missing/unselected voxels. Finite source samples
are encoded in [1, 2] for the GPU only; legend/range values stay in source units.
Nearest voxel rendering keeps this support from bleeding across label boundaries.
"""
from dataclasses import dataclass
import numpy as np

from piriview.three_d.geometry import transform_points
from piriview.three_d.heatmap import sample_scalar_points

from piriview.three_d.heatmap_budget import HeatmapBudget


@dataclass(frozen=True)
class HeatmapGrid:
    values: object
    affine: object
    minimum: float
    maximum: float
    sample_count: int

    factor: int = 1
    native_extent: tuple = ()

    def encode(self, value):
        return 1. + (np.asarray(value) - self.minimum) / (self.maximum - self.minimum)


def build_heatmap_grid(mask, affine, labels, source, *, resolution='automatic', budget=None,
                       max_voxels=None, cancel=None, progress=None):
    """Aggregate finite selected samples only. Zero is the transparent sentinel."""
    mask = np.asarray(mask)
    if mask.ndim != 3 or not np.issubdtype(mask.dtype, np.integer):
        raise ValueError('Volumetric heatmaps need a 3D integer mask')
    labels = tuple(labels)

    def selection(tile):
        return tile == labels[0] if len(labels) == 1 else np.isin(tile, labels)

    def check(z, phase, total):
        if cancel is not None and cancel.is_set():
            raise ValueError('Heatmap preparation cancelled')
        if progress is not None:
            progress(phase, z+1, total)

    low = np.asarray(mask.shape); high = np.full(3, -1)
    rows = max(1, 65536 // mask.shape[2])
    for z, plane in enumerate(mask):
        check(z, 'Finding selected bounds', len(mask))
        for y in range(0, len(plane), rows):
            occupied = selection(plane[y:y+rows])
            xs = np.flatnonzero(occupied.any(axis=0))
            if xs.size:
                ys = np.flatnonzero(occupied.any(axis=1))
                low = np.minimum(low, (z, y+ys[0], xs[0]))
                high = np.maximum(high, (z, y+ys[-1], xs[-1]))
    empty = np.any(high < low)
    if empty:
        low = high = np.zeros(3, dtype=int)
    factor, shape = (budget or HeatmapBudget.current()).grid(high-low+1, resolution)
    if max_voxels is not None and np.prod(shape) > max_voxels:
        raise ValueError('Heatmap exceeds caller display limit')
    grid = np.full(shape, -np.inf, dtype=np.float32)
    direct = np.array_equal(affine, source.affine) and mask.shape == source.values.shape
    count = 0
    minimum = float('inf'); maximum = -minimum
    for z in range(low[0], high[0]+1):
        check(z-low[0], 'Sampling selected voxels', high[0]-low[0]+1)
        out_z = (z-low[0])//factor+1
        for y in range(low[1], high[1]+1, rows):
            sl = (z, slice(y, min(y+rows, high[1]+1)), slice(low[2], high[2]+1))
            yy, xx = np.nonzero(selection(mask[sl]))
            if not len(xx):
                continue
            if direct:
                samples = np.asarray(source.values[sl][yy, xx], dtype=np.float32)
            else:
                indices = np.column_stack((xx+low[2], yy+y, np.full_like(xx,z)))
                samples = sample_scalar_points(source.values, source.affine, transform_points(indices, affine))
            finite = np.isfinite(samples)
            values = samples[finite]
            if values.size:
                count += values.size
                minimum = min(minimum, float(values.min())); maximum = max(maximum, float(values.max()))
                iy = (yy[finite]+y-low[1])//factor+1; ix = xx[finite]//factor+1
                if factor == 1:
                    grid[out_z, iy, ix] = values
                else:
                    np.maximum.at(grid[out_z], (iy, ix), values)
    if not count:
        minimum, maximum = 0., 1.
    if maximum <= minimum:
        maximum = minimum + max(1., abs(minimum)*1e-6)
    for z, plane in enumerate(grid):
        check(z, 'Encoding texture', len(grid))
        valid = np.isfinite(plane)
        plane[valid] = 1. + (plane[valid].astype(np.float64)-minimum)/(maximum-minimum)
        plane[~valid] = 0.
    physical = np.array(affine, dtype=float, copy=True)
    # First interior texel is centred on its block of native voxel centres.
    physical[:3, 3] = transform_points([low[::-1] - factor + (factor-1)/2], affine)[0]
    physical[:3, :3] *= factor
    grid.flags.writeable = physical.flags.writeable = False
    return HeatmapGrid(grid, physical, minimum, maximum, count, factor, tuple(high-low+1))
