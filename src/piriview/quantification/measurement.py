"""Saved-ROI bridge: original sampling geometry, explicit geometric coverage.

The overlay's existing ROI service is preserved. This adapter qualifies its native
and saved-oblique methods for immutable statistics runs, without live owner calls.
"""
from dataclasses import replace
from hashlib import sha256
import math
import numpy as np
from piriview.core.slab import SlabSettings
from piriview.imaging.oblique import offsets, plane_geometry
from piriview.imaging.resampling import sample_plane
from piriview.imaging.slab import project_slab
from piriview.imaging.transforms import RigidTransform
from piriview.measurements.recall import geometry_for_view
from piriview.measurements.roi import rasterize
from .models import CalculationCancelled, CalculationError, Grid, VolumeInputs
from .runs import Scope


def measurement_scope(item, plane=None):
    view = item.view
    display = view.display
    kind = "measurement_plane" if display.slab_mode == "Off" else "measurement_slab"
    method = ("saved_oblique_linear_v1" if view.oblique else
              "saved_native_slab_v1" if display.slab_mode != "Off" else "native_exact")
    plane = plane or item.plane
    return Scope("roi:" + sha256(item.annotation_id.encode()).hexdigest(), kind,
                 plane_origin_lps_mm=plane.origin, row_step_mm=plane.row_step,
                 column_step_mm=plane.column_step, slab_mode=display.slab_mode,
                 slab_thickness_mm=display.slab_thickness_mm, sampling_method=method,
                 measurement_view=view)


def _check(cancel):
    if cancel and cancel():
        raise CalculationCancelled()


def validate_measurement(binding, limits):
    item = binding.region.item
    if binding.request.volume.scope_id != measurement_scope(item).scope_id:
        raise CalculationError("invalid_measurement_scope")
    expected_scope = measurement_scope(item)
    if binding.request.spatial:
        if item.view.display.slab_mode != "Off":
            raise CalculationError("mapped_slab_unsupported")
        expected_scope = replace(expected_scope, sampling_method="mapped_linear_v1")
    if binding.request.scope is not None and binding.request.scope != expected_scope:
        raise CalculationError("invalid_measurement_scope")
    if binding.dataset is None:
        raise CalculationError("source_not_loaded")
    plane = geometry_for_view(binding.dataset, item.view)
    if not plane.coplanar(item.plane):
        raise CalculationError("measurement_plane_mismatch")
    # Keep the existing rasterizer ceiling; budget full-plane projection scratch.
    pixels = math.prod(plane.shape)
    if pixels > min(limits.max_positions, 16_777_216) or pixels * 128 + 2**20 > limits.max_work_bytes:
        raise CalculationError("resource_limit")
    if not item.view.oblique and item.view.display.slab_mode != "Off":
        # np.nan* reducers may copy their source slab. Conservative bound avoids
        # unaccounted whole-volume scratch in the legacy projection routine.
        if binding.dataset.volume.size * 16 + pixels * 128 + 2**20 > limits.max_work_bytes:
            raise CalculationError("resource_limit")


def _coverage(shape, geometry, plane, output_shape):
    """Use the same voxel-centre footprint/tolerance as sample_plane, not NaNs."""
    rows, columns = np.indices(output_shape, dtype=float)
    points = (np.asarray(plane.origin) + rows[..., None]*plane.row_step
              + columns[..., None]*plane.column_step)
    basis = np.column_stack((geometry.slice_step, geometry.row_step, geometry.column_step))
    coordinates = (points - geometry.origin) @ np.linalg.inv(basis).T
    return np.all((coordinates >= -1e-7) & (coordinates <= np.asarray(shape)-1+1e-7), axis=-1)


def _oblique_samples(dataset, item, region, mask, cancel, limits):
    view = item.view
    settings = SlabSettings(view.display.slab_mode, view.display.slab_thickness_mm)
    distances, extent = offsets(dataset, view.oblique, view.slice_index, settings)
    if mask.size * len(distances) > limits.max_positions:
        raise CalculationError("resource_limit")
    result = np.full(mask.shape, np.nan, dtype=np.float32)
    coverage = np.ones(mask.shape, dtype=bool)
    sums = np.zeros(mask.shape, dtype=np.float64) if settings.mode == "Average" else None
    counts = np.zeros(mask.shape, dtype=np.int32) if sums is not None else None
    # Each interpolation call is <=65,536 pixels; cancellation between tiles and
    # slab samples bounds uninterrupted work without altering the shared sampler.
    tile_rows = max(1, 65536 // mask.shape[1])
    for distance in distances:
        original = plane_geometry(view.oblique, view.slice_index, offset_mm=distance)
        for first in range(0, mask.shape[0], tile_rows):
            _check(cancel)
            size = min(tile_rows, mask.shape[0] - first)
            plane = replace(original, origin=original.patient_point(region[0].start+first, region[1].start))
            shape = (size, mask.shape[1])
            tile = slice(first, first+size)
            covered = _coverage(dataset.shape, dataset.mpr_geometry, plane, shape)
            coverage[tile] &= covered
            values = sample_plane(dataset.volume, dataset.mpr_geometry, plane, shape, RigidTransform())
            if sums is not None:
                finite = np.isfinite(values)
                sums[tile] += np.where(finite, values, 0)
                counts[tile] += finite
            else:
                result[tile] = (np.fmin if settings.mode == "MinIP" else np.fmax)(result[tile], values)
    if sums is not None:
        result = np.divide(sums, counts, out=np.full(mask.shape, np.nan), where=counts > 0).astype(np.float32)
    warnings = ("slab_clipped_to_available_extent",) if extent and extent.clipped else ()
    return result, coverage, warnings


def measurement_inputs(binding, cancel, limits):
    _check(cancel)
    validate_measurement(binding, limits)
    if binding.request.spatial:
        return mapped_measurement_inputs(binding, cancel, limits)
    item, dataset = binding.region.item, binding.dataset
    plane = geometry_for_view(dataset, item.view)
    region, mask = rasterize(item, plane)
    _check(cancel)
    warnings = ()
    source = binding.source
    if source and (item.view.oblique or item.view.display.slab_mode != "Off") and dataset.volume.dtype.kind in "iu":
        if int(dataset.volume.min()) < -(2**53) or int(dataset.volume.max()) > 2**53:
            raise CalculationError("numeric_precision_unsupported")
    if not mask.size:
        # Valid empty ROI: one unselected sentinel, not an invented observation.
        mask = np.zeros((1, 1), dtype=bool)
        values = np.zeros((1, 1), dtype=np.float32) if source else None
        coverage = np.ones((1, 1), dtype=bool)
        origin = plane.origin
    else:
        origin = plane.geometry.patient_point(region[0].start, region[1].start)
        if source and item.view.oblique:
            values, coverage, warnings = _oblique_samples(dataset, item, region, mask, cancel, limits)
        elif source:
            settings = SlabSettings(item.view.display.slab_mode, item.view.display.slab_thickness_mm)
            projection = project_slab(dataset, item.view.orientation, item.view.slice_index, settings)
            values = projection.plane.pixels[region]
            coverage = np.ones(mask.shape, dtype=bool)
            if projection.extent and projection.extent.clipped:
                warnings = ("slab_clipped_to_available_extent",)
        else:
            values, coverage = None, np.ones(mask.shape, dtype=bool)
    _check(cancel)
    # A singleton computational grid reuses the volume core; only physical area
    # is exposed for plane/slab bindings. Original source grids stay in the run.
    affine = np.eye(4)
    affine[:3, 0], affine[:3, 1] = plane.column_step, plane.row_step
    affine[:3, 2], affine[:3, 3] = plane.normal, origin
    grid = Grid((1, *mask.shape), tuple(float(v) for v in affine.ravel()))
    labels = mask.astype(np.uint8)[None, ...]
    covered = mask & coverage
    counts = (int(covered.sum()), int((mask & ~coverage).sum()),
              int((covered & np.isfinite(values)).sum()) if values is not None else 0)
    if values is not None:
        # Incomplete projected pixels cannot enter a complete-coverage summary.
        values = np.where(coverage, values, np.nan)[None, ...] if not coverage.all() else values[None, ...]
    inputs = VolumeInputs(labels, grid, values, grid if source else None,
                          binding.request.volume.source_key if source else None)
    return inputs, counts if source else None, warnings


def mapped_measurement_inputs(binding, cancel, limits):
    from .spatial import plane_grid, ScalarSampler
    item = binding.region.item
    plane = geometry_for_view(binding.dataset, item.view)
    region, mask = rasterize(item, plane)
    _check(cancel)
    origin = plane.geometry.patient_point(region[0].start, region[1].start) if mask.size else plane.origin
    if not mask.size:
        mask = np.zeros((1, 1), bool)
    scope = replace(measurement_scope(item, plane), plane_origin_lps_mm=origin)
    grid = plane_grid(scope, mask.shape)
    labels = mask.astype(np.uint8)[None, ...]
    sampler = ScalarSampler(grid, binding.source_grid, binding.source.values, binding.request.spatial.transform)
    return VolumeInputs(labels, grid, binding.source.values, binding.source_grid,
                        binding.request.volume.source_key, sampler), None, ()
