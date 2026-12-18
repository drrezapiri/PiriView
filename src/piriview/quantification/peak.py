"""Bounded evaluation of the original 1 mL, 1 mm quadrature SUVpeak method.

On integer-related lattices, aggregate identical trilinear weights once and apply
that sparse stencil to candidate chunks. Other mappings use batched original
sampling, never interpolation of a pre-smoothed image (which changes the method).
"""
import math
import numpy as np
from .models import CalculationError, CalculationCancelled
from .engine import _chunks
from .spatial import points_for, linear_index_samples


def _check(cancel):
    if cancel and cancel():
        raise CalculationCancelled()


def _stencil(offsets, inverse, phase):
    coordinates = offsets @ inverse.T + phase
    lower = np.floor(coordinates).astype(np.int64)
    fraction = coordinates-lower
    weights = {}
    for x in (0,1):
        for y in (0,1):
            for z in (0,1):
                corner = np.array((x,y,z))
                values = np.prod(np.where(corner, fraction, 1-fraction), axis=1)/len(offsets)
                for index, weight in zip(lower+corner, values):
                    if weight > 0:
                        key = tuple(index)
                        weights[key] = weights.get(key, 0.) + float(weight)
    return tuple((np.asarray(key), weight) for key,weight in weights.items())


def suv_peak(binding, inputs, limits, cancel, factor, progress=None):
    from .clinical import _sphere_offsets
    offsets = _sphere_offsets()
    # Scratch includes chunk coordinates, interpolation arrays and kernel storage.
    reserve = 2**20 + limits.chunk_positions*80
    available = limits.max_work_bytes-reserve
    if available < len(offsets)*400:
        raise CalculationError('resource_limit')
    source = binding.source.values
    source_affine = binding.source_grid.matrix
    inverse = np.linalg.inv(source_affine[:3,:3])
    radius = (3*1000/(4*math.pi))**(1/3)
    extent = radius*np.linalg.norm(inverse, axis=1)
    upper = np.asarray(binding.source_grid.shape_zyx[::-1])-1
    affine = inputs.region_grid.matrix
    transform = binding.request.spatial.transform if binding.request.spatial else None
    rotation = np.asarray(transform.rotation).reshape(3,3) if transform else np.eye(3)
    steps = inverse @ rotation @ affine[:3,:3]
    origin = affine[:3,3][None,:]
    if transform:
        origin = transform.points(origin)
    origin_index = (origin[0]-source_affine[:3,3]) @ inverse.T
    # Restrict stencil optimization to lattices provably sharing one phase.
    # Error bound covers the entire grid, not just the first few centres.
    error = np.abs(steps-np.rint(steps)) @ (np.asarray(inputs.region_grid.shape_zyx[::-1])-1)
    stencil = _stencil(offsets,inverse,origin_index-np.floor(origin_index)) if np.max(error)<1e-10 else None
    batch = min(16384, max(1,available//320)) if stencil else min(256, max(1,available//(400*len(offsets))))
    index_offsets = offsets @ inverse.T
    best = -math.inf
    for start,stop,labels in _chunks(inputs,limits,cancel):
        selected = np.flatnonzero(labels==binding.request.volume.label_value)+start
        for first in range(0,len(selected),batch):
            _check(cancel)
            centres = points_for(inputs.region_grid,selected[first:first+batch])
            if transform:
                centres = transform.points(centres)
            coordinates = (centres-source_affine[:3,3]) @ inverse.T
            if not np.isfinite(coordinates).all():
                raise CalculationError('numeric_overflow')
            if np.any(coordinates-extent < -1e-7) or np.any(coordinates+extent > upper+1e-7):
                raise CalculationError('incomplete_peak_sphere_coverage')
            if stencil:
                phase = origin_index-np.floor(origin_index)
                base = np.rint(coordinates-phase).astype(np.int64)
                means = np.zeros(len(base))
                for offset,weight in stencil:
                    _check(cancel)
                    indices = np.clip(base+offset,0,upper)
                    raw = source[indices[:,2],indices[:,1],indices[:,0]]
                    if not np.isfinite(raw).all():
                        raise CalculationError('nonfinite_peak_sphere')
                    if raw.dtype.kind in 'iu' and raw.size and (int(raw.min())<-(2**53) or int(raw.max())>2**53):
                        raise CalculationError('numeric_precision_unsupported')
                    means += raw*weight
            else:
                points = (coordinates[:,None,:]+index_offsets[None,:,:]).reshape(-1,3)
                values,covered = linear_index_samples(source,points)
                if not covered.all():
                    raise CalculationError('incomplete_peak_sphere_coverage')
                if not np.isfinite(values).all():
                    raise CalculationError('nonfinite_peak_sphere')
                means = np.mean(values.reshape(len(centres),len(offsets)),axis=1)
            best = max(best,float(np.max(means))*factor)
            if progress:
                progress((int(selected[min(first+batch,len(selected))-1])+1)/inputs.labels.size)
        if progress:
            progress(stop/inputs.labels.size)
    if not math.isfinite(best):
        raise CalculationError('empty_region' if best == -math.inf else 'numeric_overflow')
    return best
