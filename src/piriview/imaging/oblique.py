"""On-demand oblique planes in patient coordinates; source arrays stay intact."""
from dataclasses import replace
from itertools import product
import math
import numpy as np

from piriview.core.oblique import ObliqueStack
from piriview.core.slab import SlabMode, SlabSettings
from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.file_models import ImageKind
from piriview.imaging.mpr import ImagePlane, MprGeometryError
from piriview.imaging.resampling import sample_plane
from piriview.imaging.slab import SlabExtent, SlabProjection
from piriview.imaging.transforms import RigidTransform


def require_volume(dataset):
    if (dataset.mpr_geometry is None or min(dataset.shape) < 2
            or getattr(dataset, "kind", ImageKind.SCALAR) == ImageKind.COLOR):
        raise MprGeometryError("Oblique MPR requires a regular three-dimensional volume")


def build_stack(dataset, anchor, column, row, *, step_mm=None, base_axis=0):
    require_volume(dataset)
    geometry = dataset.mpr_geometry
    u, v = np.array(column, dtype=float, copy=True), np.array(row, dtype=float, copy=True)
    u /= np.linalg.norm(u)
    v -= u * np.dot(u, v)
    v /= np.linalg.norm(v)
    normal = np.cross(u, v)
    points = np.asarray([geometry.patient_point(*corner) for corner in product(*[(0, n-1) for n in dataset.shape])]) - anchor
    half = np.max(np.abs(points @ np.column_stack((v, u))), axis=0)
    spacing = max(.01, min(geometry.spacing), float(max(half)*2/2047))
    shape = tuple(int(min(2048, max(2, math.ceil(2*h/spacing)+1))) for h in half)
    step = float(step_mm if step_mm is not None else max(.01, min(geometry.spacing)))
    limits = points @ normal
    first = math.floor(float(min(limits))/step)
    last = math.ceil(float(max(limits))/step)
    return ObliqueStack(tuple(anchor), tuple(u), tuple(v), shape, spacing, step, first*step, last-first+1, base_axis)


def plane_geometry(stack, index, frame_uid="", offset_mm=0.):
    if not 0 <= index < stack.count:
        raise IndexError(index)
    row = np.asarray(stack.row)*stack.spacing_mm
    col = np.asarray(stack.column)*stack.spacing_mm
    centre = np.asarray(stack.centre(index)) + np.asarray(stack.normal)*offset_mm
    origin = centre - row*(stack.shape[0]-1)/2 - col*(stack.shape[1]-1)/2
    return PlaneGeometry(tuple(origin), tuple(row), tuple(col), frame_uid)


def nearest_index(dataset, stack, point):
    require_volume(dataset)
    coordinates = np.asarray(dataset.mpr_geometry.voxel_coordinates(point))
    if not np.all((coordinates >= -.5-1e-7) & (coordinates <= np.asarray(dataset.shape)-.5+1e-7)):
        return None
    continuous = (np.dot(np.asarray(point)-stack.anchor, stack.normal)-stack.first_mm)/stack.step_mm
    index = int(math.ceil(float(continuous)-.5-1e-7))
    if not 0 <= index < stack.count:
        return None
    row, col, _ = plane_geometry(stack, index).pixel_coordinates(point)
    return index if -.5 <= row <= stack.shape[0]-.5 and -.5 <= col <= stack.shape[1]-.5 else None


def offsets(dataset, stack, index, settings):
    if settings.mode == SlabMode.OFF:
        return (0.,), None
    spacing = max(.01, min(dataset.mpr_geometry.spacing))
    radius = int(math.floor(settings.thickness_mm/(2*spacing)+1e-6))
    # Bounds refer to signed offsets from the central plane, in sample-spacing units.
    low = max(-radius, math.ceil((-index*stack.step_mm)/spacing-1e-6))
    high = min(radius, math.floor(((stack.count-1-index)*stack.step_mm)/spacing+1e-6))
    extent = SlabExtent(settings, low, high, spacing, low != -radius or high != radius)
    return tuple(i*spacing for i in range(low, high+1)), extent


def project(dataset, stack, index, settings=SlabSettings(), *, sampled_dataset=None, mapping=RigidTransform()):
    require_volume(dataset)
    geometry = plane_geometry(stack, index, dataset.mpr_geometry.frame_of_reference_uid)
    sampling = sampled_dataset if sampled_dataset is not None else dataset
    distances, extent = offsets(dataset, stack, index, settings)
    result = counts = None
    for distance in distances:
        plane = plane_geometry(stack, index, offset_mm=distance)
        if hasattr(sampling, "volume"):
            values = sample_plane(sampling.volume, sampling.mpr_geometry, plane, stack.shape, mapping)
        else:
            # A segmentation-only canvas has geometry, but no invented intensity volume.
            values = np.zeros(stack.shape, dtype=np.float32)
        if settings.mode == SlabMode.AVERAGE:
            if result is None:
                result, counts = np.zeros(stack.shape), np.zeros(stack.shape, dtype=np.int32)
            finite = np.isfinite(values)
            result += np.where(finite, values, 0)
            counts += finite
        elif result is None:
            result = values.copy()
        else:
            result = (np.fmin if settings.mode == SlabMode.MINIP else np.fmax)(result, values)
    if counts is not None:
        result = np.divide(result, counts, out=np.full(stack.shape, np.nan), where=counts > 0)
    pixels = np.asarray(result, dtype=np.float32)
    pixels.flags.writeable = False
    image = ImagePlane(pixels, "oblique", index, stack.count, (stack.spacing_mm,)*2, geometry, "Oblique")
    return SlabProjection(image, extent)


def preview_stack(stack, maximum=384):
    """A transient coarser sampling grid, with the same centre and plane indices."""
    factor = max(1., (max(stack.shape)-1)/(maximum-1))
    return replace(stack, shape=tuple(max(2, int((v-1)/factor)+1) for v in stack.shape),
                   spacing_mm=stack.spacing_mm*factor)


def validate_stack(dataset, stack):
    """Validate a restored stack's bounds against its verified original volume."""
    require_volume(dataset)
    points = np.asarray([dataset.mpr_geometry.patient_point(*corner)
                         for corner in product(*[(0, n-1) for n in dataset.shape])]) - stack.anchor
    normal = points @ stack.normal
    first, last = stack.first_mm, stack.first_mm+(stack.count-1)*stack.step_mm
    tolerance = 1e-5
    if (first > min(normal)+tolerance or first < min(normal)-stack.step_mm-tolerance
            or last < max(normal)-tolerance or last > max(normal)+stack.step_mm+tolerance):
        raise ValueError('Saved oblique bounds do not match the original volume')
    limits = np.max(np.abs(points @ np.column_stack((stack.row, stack.column))),axis=0)
    half = (np.asarray(stack.shape)-1)*stack.spacing_mm/2
    if np.any(half < limits-tolerance) or np.any(half > limits+stack.spacing_mm+tolerance):
        raise ValueError('Saved oblique field of view does not match the original volume')
