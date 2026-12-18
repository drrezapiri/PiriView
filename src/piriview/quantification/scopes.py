"""Bounded scope adaptation around the unchanged native numerical kernel."""
from dataclasses import replace
import math
import numpy as np
from .engine import validate, calculate, same_grid
from .histogram import calculate_histogram
from .models import CalculationError, Grid, MetricRequest, MetricResult, VolumeInputs, VolumeResult
from .registry import CLINICAL_METRICS, DIMENSION_METRICS, HISTOGRAM_METRICS, GEOMETRY_METRICS, resolve
from .runs import Scope


def native_inputs(binding):
    inputs = binding.inputs()
    scope = binding.request.resolved_scope
    if scope.kind == "volume" or binding.scope_cropped:
        if binding.request.spatial and inputs.source is not None:
            from .spatial import ScalarSampler
            inputs = replace(inputs, sampler=ScalarSampler(inputs.region_grid, inputs.source_grid, inputs.source, binding.request.spatial.transform))
        return inputs
    if scope.kind not in ("native_slice", "native_stack"):
        raise CalculationError("unsupported_scope")
    axis = "zyx".index(scope.axis)
    if scope.indices[-1] >= inputs.region_grid.shape_zyx[axis]:
        raise CalculationError("slice_out_of_bounds")
    bounds = [slice(None)] * 3
    bounds[axis] = slice(scope.indices[0], scope.indices[-1] + 1)
    bounds = tuple(bounds)
    labels = inputs.labels[bounds]
    def grid(original):
        affine = original.matrix
        affine[:3, 3] += affine[:3, "xyz".index(scope.axis)] * scope.indices[0]
        return Grid(labels.shape, tuple(float(v) for v in affine.ravel()))
    if binding.request.spatial:
        from .spatial import ScalarSampler
        region_grid = grid(inputs.region_grid)
        sampler = ScalarSampler(region_grid, inputs.source_grid, inputs.source, binding.request.spatial.transform) if inputs.source is not None else None
        return VolumeInputs(labels, region_grid, inputs.source, inputs.source_grid, inputs.reviewed_source_key, sampler)
    return VolumeInputs(labels, grid(inputs.region_grid),
                        inputs.source[bounds] if inputs.source is not None else None,
                        grid(inputs.source_grid) if inputs.source is not None else None,
                        inputs.reviewed_source_key)


def resolved_scope(binding):
    scope = binding.request.resolved_scope
    if binding.request.spatial:
        scope = replace(scope, sampling_method="mapped_linear_v1")
    if binding.request.measurement_id:
        from .measurement import measurement_scope
        from piriview.measurements.recall import geometry_for_view
        result = measurement_scope(binding.region.item, geometry_for_view(binding.dataset, binding.region.item.view))
        return replace(result, sampling_method="mapped_linear_v1") if binding.request.spatial else result
    if scope.kind.startswith("native_"):
        affine = binding.region_grid.matrix
        xyz_axis = "xyz".index(scope.axis)
        position = affine[:3, 3] + affine[:3, xyz_axis] * scope.indices[0]
        # The recorded plane follows the viewer's coronal/sagittal vertical flip.
        if xyz_axis == 2:
            row, column = affine[:3, 1], affine[:3, 0]
        else:
            position = position + affine[:3, 2] * (binding.region_grid.shape_zyx[0] - 1)
            row, column = -affine[:3, 2], affine[:3, 0 if xyz_axis == 1 else 1]
        return replace(scope, plane_origin_lps_mm=tuple(float(v) for v in position),
                       row_step_mm=tuple(float(v) for v in row), column_step_mm=tuple(float(v) for v in column))
    return scope


def validate_binding(binding, limits):
    if binding.request.resolved_scope.kind == "oblique_plane":
        from .spatial import plane_grid
        if not binding.request.spatial or not binding.request.spatial.plane_shape:
            raise CalculationError("missing_spatial_plane")
        plane_grid(binding.request.resolved_scope, binding.request.spatial.plane_shape)
        return
    if binding.request.measurement_id:
        from .measurement import validate_measurement
        validate_measurement(binding, limits)
        return
    # Check the complete original grids before cropping; matching a subset cannot
    # conceal a source/mask mismatch elsewhere in the volume.
    if not binding.request.spatial and binding.source_grid is not None and not same_grid(binding.region_grid, binding.source_grid):
        raise CalculationError("grid_mismatch")
    report = validate(binding.request.volume, native_inputs(binding) if binding.request.spatial else binding.inputs(), limits)
    if not report.ok:
        raise CalculationError(report.errors[0])
    native_inputs(binding)


def calculate_binding(binding, cancel, progress, *, limits, compute=calculate):
    validate_binding(binding, limits)
    scope = resolved_scope(binding)
    coverage = None
    if scope.kind == "oblique_plane":
        from .spatial import plane_inputs
        inputs, warnings = plane_inputs(binding, cancel, limits), ("nearest_label_plane_lattice_v1",)
        limits = replace(limits, max_work_bytes=limits.max_work_bytes-inputs.labels.nbytes)
    elif binding.request.measurement_id:
        from .measurement import measurement_inputs
        inputs, coverage, warnings = measurement_inputs(binding, cancel, limits)
        # The raster/projection buffers remain live during kernel computation.
        # Reserve their conservative footprint in the same job budget.
        plane_bytes = math.prod(binding.region.item.plane.shape) * 24 + 65536
        if limits.max_work_bytes <= plane_bytes:
            raise CalculationError("resource_limit")
        limits = replace(limits, max_work_bytes=limits.max_work_bytes-plane_bytes)
    else:
        inputs, warnings = native_inputs(binding), ()
    spec = binding.request.volume
    plane = scope.kind in ("native_slice", "measurement_plane", "measurement_slab", "oblique_plane")
    # Area is geometry-only. Reuse all established finite/moment/quantile code;
    # never present the temporary plane grid's determinant as anatomical volume.
    dimension_requests = tuple(m for m in spec.metrics if m.metric_id in DIMENSION_METRICS)
    geometry_requests = tuple(m for m in spec.metrics if m.metric_id in GEOMETRY_METRICS)
    metrics = tuple(m for m in spec.metrics if m.metric_id not in CLINICAL_METRICS and m.metric_id != "area_mm2" and m.metric_id not in DIMENSION_METRICS and m.metric_id not in HISTOGRAM_METRICS and m.metric_id not in GEOMETRY_METRICS)
    if not any(m.metric_id == "region_count" for m in metrics):
        metrics += (MetricRequest("region_count"),)
    core_spec = replace(spec, metrics=metrics)
    clinical_keys = tuple(m.metric_id for m in spec.metrics if m.metric_id in CLINICAL_METRICS)
    weights = (1, bool(dimension_requests), bool(geometry_requests), bool(binding.request.histogram), 4 if clinical_keys else 0)
    total_weight = sum(weights)
    def stage(index, value):
        if progress:
            progress((sum(weights[:index]) + weights[index]*value)/total_weight)
    core_progress = lambda value: stage(0, value)
    value = compute(core_spec, inputs, cancel, core_progress, limits=limits)
    stage(0, 1.)
    rows = {m.metric_id: m for m in value.metrics}
    count = rows["region_count"].value
    dimensions, dimension_reason = {}, None
    if dimension_requests and scope.kind == "volume" and not binding.request.measurement_id:
        max_plane = max(inputs.labels.size // size for size in inputs.labels.shape)
        dimension_bytes = min(inputs.labels.size, limits.chunk_positions)*96 + max_plane*2 + 1024**2
        if dimension_bytes > limits.max_work_bytes:
            dimension_reason = "resource_limit"
        else:
            from .dimensions import calculate_dimensions
            dimension_progress = lambda value: stage(1, value)
            try:
                dimensions = calculate_dimensions(inputs.labels, spec.label_value, inputs.region_grid.matrix,
                                                  limits.chunk_positions, cancel, dimension_progress,
                                                  requested=tuple(m.metric_id for m in dimension_requests))
            except MemoryError:
                dimension_reason = "resource_limit"
            except (FloatingPointError, OverflowError, np.linalg.LinAlgError):
                dimension_reason = "numeric_overflow"
    stage(1, 1.)
    geometry, geometry_reasons = {}, {}
    if geometry_requests and scope.kind == "volume" and not binding.request.measurement_id:
        from .geometry import calculate_geometry
        try:
            geometry, geometry_reasons = calculate_geometry(inputs.labels, spec.label_value, inputs.region_grid.matrix,
                (m.metric_id for m in geometry_requests), limits, cancel)
        except MemoryError:
            geometry_reasons = {m.metric_id:"resource_limit" for m in geometry_requests}
        except (FloatingPointError, OverflowError, np.linalg.LinAlgError):
            geometry_reasons = {m.metric_id:"numeric_overflow" for m in geometry_requests}
    stage(2, 1.)
    histogram = None
    if binding.request.histogram:
        histogram = calculate_histogram(core_spec, binding.request.histogram, inputs, cancel, limits=limits)
        if coverage is not None and coverage[1]:
            histogram = replace(histogram, status="unavailable", reason="incomplete_coverage")
    from .clinical import calculate_clinical
    stage(3, 1.)
    clinical_values, clinical_reasons = calculate_clinical(binding, inputs, scope, limits, cancel, clinical_keys, progress=lambda value: stage(4, value)) if clinical_keys else ({}, {})
    output = []
    for request in spec.metrics:
        key = request.metric_id
        if key in CLINICAL_METRICS:
            reason = clinical_reasons.get(key)
            unit = resolve(key).unit_rule
            if unit == "filtered_source":
                bounds = binding.request.clinical.source_range
                unit = "SUVbw" if bounds and bounds[2] == "SUVbw" else spec.semantics.unit_code
            if plane and unit == "voxel":
                unit = "pixel"
            row = MetricResult(spec.source_key, spec.region_key, spec.scope_id, key, request.method_version,
                clinical_values.get(key), unit, "unavailable" if reason else "ok", reason)
        elif key == "area_mm2":
            area = math.hypot(*np.cross(scope.row_step_mm, scope.column_step_mm)) if plane else 0.
            overflow = plane and not math.isfinite(count * area)
            row = MetricResult(spec.source_key, spec.region_key, spec.scope_id, key,
                               request.method_version, count * area if plane and not overflow else None, "mm2",
                               "error" if overflow else "ok" if plane else "unavailable",
                               "numeric_overflow" if overflow else None if plane else "not_applicable_to_scope")
        elif key in GEOMETRY_METRICS:
            reason = geometry_reasons.get(key, "not_applicable_to_scope") if key not in geometry else None
            row = MetricResult(spec.source_key, spec.region_key, spec.scope_id, key, request.method_version,
                geometry.get(key), resolve(key).unit_rule, "unavailable" if reason else "ok", reason)
        elif key in HISTOGRAM_METRICS:
            reason = histogram.reason if histogram is not None and histogram.status != "ok" else ("no_source" if inputs.source is None else "histogram_required") if histogram is None else None
            value = None
            if reason is None:
                probabilities = [n/histogram.finite_count for n in (*histogram.counts, histogram.underflow_count, histogram.overflow_count) if n]
                value = (-math.fsum(p*math.log2(p) for p in probabilities) if key == "histogram_entropy"
                         else math.fsum(p*p for p in probabilities))
            row = MetricResult(spec.source_key, spec.region_key, spec.scope_id, key, request.method_version,
                               value, "bit" if key == "histogram_entropy" else "1",
                               "unavailable" if reason else "ok", reason)
        elif key in DIMENSION_METRICS:
            value = dimensions.get(key)
            reason = (dimension_reason if dimension_reason else
                      "empty_region" if scope.kind == "volume" and not count else
                      "not_applicable_to_scope" if scope.kind != "volume" or binding.request.measurement_id else
                      "numeric_overflow")
            row = MetricResult(spec.source_key, spec.region_key, spec.scope_id, key,
                               request.method_version, value if value is not None and math.isfinite(value) else None,
                               "index_0" if key.endswith("_slice_index") else "mm",
                               "ok" if value is not None and math.isfinite(value) else
                               "error" if reason == "numeric_overflow" else "unavailable",
                               None if value is not None and math.isfinite(value) else reason)
        else:
            row = rows[key]
            if plane and row.unit_code == "voxel":
                row = replace(row, unit_code="pixel")
            if plane and key == "volume_mm3":
                row = replace(row, value=None, status="unavailable", reason="not_applicable_to_scope")
        if coverage is not None and inputs.source is not None:
            covered, outside, finite = coverage
            counts = {"sample_count": covered, "out_of_coverage_count": outside,
                      "finite_count": finite, "excluded_count": covered - finite}
            if key in counts:
                row = replace(row, value=counts[key], status="ok", reason=None)
            elif outside and key not in ("region_count", "area_mm2", "volume_mm3"):
                row = replace(row, value=None, status="unavailable", reason="incomplete_coverage")
        output.append(row)
    result = VolumeResult(spec, inputs.region_grid, inputs.source_grid, tuple(output), warnings)
    stage(4, 1.)
    return result, histogram
