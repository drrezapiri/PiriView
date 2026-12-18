"""Bounded synchronous native-volume calculations from caller-stable buffers.

No UI, owner lookups, resampling, calibration, jobs, exports or persisted runs.
Input validation failures raise CalculationError; unavailable individual metrics
retain their identity/unit and an explicit reason. All output values are finite.
"""
from itertools import product
import math
from collections.abc import Callable
import numpy as np
from .models import (
    CalculationCancelled, CalculationError, Grid, Limits, MetricResult,
    ValidationReport, VolumeInputs, VolumeResult, VolumeSpec,
)
from .registry import DIMENSION_METRICS, QUANTILE_METRICS, HISTOGRAM_METRICS, resolve

_MOMENTS = frozenset(("mean", "variance_population", "sd_population", "skewness", "kurtosis_excess"))
_COUNTS = frozenset(("region_count", "sample_count", "finite_count", "excluded_count", "out_of_coverage_count"))
_QUANTILES = {"median": .5, "p05": .05, "p25": .25, "p75": .75, "p95": .95, "p01": .01, "p10": .1, "p90": .9, "p99": .99}
_OVERHEAD = 1024**2


def _array_valid(array, grid, label=False):
    return (type(array) is np.ndarray and type(grid) is Grid
            and array.shape == grid.shape_zyx and array.dtype.itemsize <= 8
            and array.dtype.kind in ("iu" if label else "iuf"))


def same_grid(left, right):
    if left.shape_zyx != right.shape_zyx:
        return False
    delta = left.matrix - right.matrix
    xyz = tuple(reversed(left.shape_zyx))
    corners = np.array([(*p, 1.) for p in product(*[(0, n-1) for n in xyz])])
    with np.errstate(over="ignore", invalid="ignore"):
        offsets = (delta @ corners.T)[:3].T
        # Include steps even for singleton axes.
        steps = delta[:3, :3].T
        return bool(np.all(np.linalg.norm(offsets, axis=1) <= 1e-4)
                    and np.all(np.linalg.norm(steps, axis=1) <= 1e-4))


def validate(spec: VolumeSpec, inputs: VolumeInputs, limits: Limits = Limits()) -> ValidationReport:
    if type(spec) is not VolumeSpec or type(inputs) is not VolumeInputs or type(limits) is not Limits:
        return ValidationReport(("invalid_contract",))
    if not _array_valid(inputs.labels, inputs.region_grid, label=True):
        return ValidationReport(("invalid_label_array",))
    if spec.label_value > np.iinfo(inputs.labels.dtype).max:
        return ValidationReport(("label_out_of_dtype_range",))
    if spec.source_key is None:
        if any(v is not None for v in (inputs.source, inputs.source_grid, inputs.reviewed_source_key)):
            return ValidationReport(("unexpected_source",))
    else:
        if inputs.source is None:
            return ValidationReport(("missing_bound_source",))
        if not _array_valid(inputs.source, inputs.source_grid):
            return ValidationReport(("invalid_source_array",))
        if inputs.reviewed_source_key != spec.source_key:
            return ValidationReport(("unreviewed_coordinate_anchor",))
        if inputs.sampler is not None:
            from .spatial import ScalarSampler
            if (type(inputs.sampler) is not ScalarSampler or spec.sampling_policy != "mapped_linear_v1"
                    or inputs.sampler.region_grid != inputs.region_grid
                    or inputs.sampler.source_grid != inputs.source_grid or inputs.sampler.source is not inputs.source):
                return ValidationReport(("invalid_spatial_sampler",))
        elif spec.sampling_policy == "mapped_linear_v1":
            return ValidationReport(("missing_spatial_sampler",))
        elif not same_grid(inputs.region_grid, inputs.source_grid):
            return ValidationReport(("grid_mismatch",))
    source_bytes = 0 if inputs.source is None else inputs.source.nbytes
    if inputs.labels.nbytes + source_bytes > limits.max_input_bytes:
        return ValidationReport(("resource_limit",))
    # Includes copied flat chunks for noncontiguous input, selection/finite masks,
    # selected float64 values and moment temporaries. No full-volume conversion.
    if min(inputs.labels.size, limits.chunk_positions)*(320 if inputs.sampler else 64) + _OVERHEAD > limits.max_work_bytes:
        return ValidationReport(("resource_limit",))
    return ValidationReport()


def _check(cancel):
    if cancel is not None and cancel():
        raise CalculationCancelled("Statistics calculation cancelled")


def _chunks(inputs, limits, cancel):
    for start in range(0, inputs.labels.size, limits.chunk_positions):
        _check(cancel)
        stop = min(start + limits.chunk_positions, inputs.labels.size)
        # flat slicing copies only this bounded chunk, also for F-order/strided arrays.
        yield start, stop, inputs.labels.flat[start:stop]
        _check(cancel)


def sampled(inputs, start, stop, selected):
    if inputs.sampler is not None:
        return inputs.sampler.sample(start, stop, selected)
    raw = inputs.source.flat[start:stop][selected]
    return raw, np.ones(raw.shape, dtype=bool), False


def _finite(inputs, start, stop, selected):
    raw, covered, invalid_precision = sampled(inputs, start, stop, selected)
    raw = raw[covered]
    raw = raw[np.isfinite(raw)]
    precision_error = invalid_precision or raw.dtype.kind in "iu" and raw.size and (
        int(raw.min()) < -(2**53) or int(raw.max()) > 2**53)
    return raw.astype(np.float64), bool(precision_error)


def _mean(inputs, spec, limits, cancel, count, minimum, maximum):
    # Shift by a finite sample to retain small differences on high-offset inputs.
    # Use scaled convex sums when the full range would overflow subtraction.
    anchor = minimum
    span = maximum - minimum
    scale = max(abs(minimum), abs(maximum)) if not math.isfinite(span) else None
    def partials():
        for start, stop, labels in _chunks(inputs, limits, cancel):
            values, _ = _finite(inputs, start, stop, labels == spec.label_value)
            if not values.size:
                continue
            with np.errstate(over="raise", invalid="raise", under="ignore"):
                normalized = values/scale if scale else values-anchor
                # Divide before summing to avoid overflowing a representable mean.
                yield float(np.sum(normalized/count, dtype=np.float64))
    total = math.fsum(partials())
    return total*scale if scale else anchor+total


def _variance(inputs, spec, limits, cancel, count, mean):
    def partials():
        for start, stop, labels in _chunks(inputs, limits, cancel):
            values, _ = _finite(inputs, start, stop, labels == spec.label_value)
            with np.errstate(over="raise", invalid="raise", under="ignore"):
                delta = (values-mean)/math.sqrt(count)
                yield float(np.dot(delta, delta))
    return math.fsum(partials())


def _shape_moments(inputs, spec, limits, cancel, count, mean, sd):
    # Standardize before powers; bounded chunks and no full-volume work arrays.
    third, fourth = [], []
    for start, stop, labels in _chunks(inputs, limits, cancel):
        values, _ = _finite(inputs, start, stop, labels == spec.label_value)
        with np.errstate(over="raise", invalid="raise", under="ignore"):
            z = (values-mean)/sd
            z2 = z*z
            third.append(float(np.sum(z2*z)/count))
            fourth.append(float(np.dot(z2, z2)/count))
    return math.fsum(third), math.fsum(fourth)-3.0


def _quantiles(values, cancel):
    positions = {k: (len(values)-1)*p for k, p in _QUANTILES.items()}
    kth = sorted({j for h in positions.values() for j in (int(h), min(int(h)+1, len(values)-1))})
    _check(cancel)
    values.partition(kth)  # Private contiguous 1D buffer, never the source array.
    _check(cancel)
    output = {}
    for key, h in positions.items():
        j, weight = int(h), h-int(h)
        left, right = float(values[j]), float(values[min(j+1, len(values)-1)])
        # Convex interpolation avoids overflow of (right-left) across zero.
        output[key] = (left*(1-weight)+right*weight if left < 0 < right
                       else left+(right-left)*weight)
    output["iqr"] = output["p75"]-output["p25"]
    return output


def calculate(
    spec: VolumeSpec, inputs: VolumeInputs,
    cancel: Callable[[], bool] | None = None,
    progress: Callable[[float], None] | None = None, *, limits: Limits = Limits(),
) -> VolumeResult:
    """Return requested scalar metrics in request order; input buffers stay untouched.

    No GUI should call this on its event thread. The future job layer is responsible
    for snapshot acquisition, 10-Hz progress throttling, run identity and adoption.
    """
    _check(cancel)
    report = validate(spec, inputs, limits)
    if not report.ok:
        raise CalculationError(report.errors[0])
    try:
        result = _calculate(spec, inputs, cancel, progress, limits)
    except MemoryError as error:
        raise CalculationError("resource_limit") from error
    _check(cancel)
    return result


def _calculate(spec, inputs, cancel, progress, limits):
    requested = {m.metric_id for m in spec.metrics}
    region_count = finite_count = sample_count = 0
    minimum, maximum = math.inf, -math.inf
    precision_error = False
    if progress:
        progress(0.)
    for start, stop, labels in _chunks(inputs, limits, cancel):
        if labels.dtype.kind == "i" and labels.min() < 0:
            raise CalculationError("invalid_label_array")
        selected = labels == spec.label_value
        region_count += int(np.count_nonzero(selected))
        if inputs.source is not None:
            if inputs.sampler is not None:
                raw, covered, invalid_precision = sampled(inputs, start, stop, selected)
                sample_count += int(covered.sum())
                values = raw[covered & np.isfinite(raw)]
                del raw, covered
            else:
                values, invalid_precision = _finite(inputs, start, stop, selected)
                sample_count += int(selected.sum())
            precision_error |= invalid_precision
            finite_count += values.size
            if values.size:
                minimum = min(minimum, float(values.min()))
                maximum = max(maximum, float(values.max()))
        if progress:
            progress(.25*stop/inputs.labels.size)
    # Do not retain the first-pass chunk while allocating moment/quantile buffers.
    del labels, selected
    if inputs.source is not None:
        del values
    _check(cancel)
    data = {"region_count": region_count}
    failures = {}
    voxel_volume = abs(float(np.linalg.det(inputs.region_grid.matrix[:3, :3])))
    data["volume_mm3"] = region_count*voxel_volume
    if inputs.source is None:
        missing = "no_source"
    else:
        data.update(sample_count=sample_count, finite_count=int(finite_count),
                    excluded_count=sample_count-int(finite_count), out_of_coverage_count=region_count-sample_count)
        missing = "empty_region" if not region_count else "no_finite_samples" if not finite_count else None
    for metric in requested - data.keys():
        if missing:
            failures[metric] = ("unavailable", missing)
    if not missing:
        data.update(minimum=minimum, maximum=maximum)
        if precision_error:
            for key in requested-_COUNTS-{"volume_mm3"}:
                failures[key] = ("error", "numeric_precision_unsupported")
        else:
            if requested & _MOMENTS:
                try:
                    mean = _mean(inputs, spec, limits, cancel, finite_count, minimum, maximum)
                    data["mean"] = mean
                    if not math.isfinite(mean):
                        raise FloatingPointError()
                except (FloatingPointError, OverflowError):
                    for key in _MOMENTS:
                        failures[key] = ("error", "numeric_overflow")
                if "mean" not in failures and requested & {"variance_population", "sd_population", "skewness", "kurtosis_excess"}:
                    try:
                        variance = _variance(inputs, spec, limits, cancel, finite_count, mean)
                        if not math.isfinite(variance):
                            raise FloatingPointError()
                        data.update(variance_population=variance, sd_population=math.sqrt(variance))
                        if requested & {"skewness", "kurtosis_excess"}:
                            if variance == 0:
                                for key in ("skewness", "kurtosis_excess"):
                                    failures[key] = ("unavailable", "constant_distribution")
                            else:
                                skew, kurt = _shape_moments(inputs, spec, limits, cancel, finite_count, mean, math.sqrt(variance))
                                data.update(skewness=skew, kurtosis_excess=kurt)
                    except (FloatingPointError, OverflowError):
                        for key in ("variance_population", "sd_population", "skewness", "kurtosis_excess"):
                            failures[key] = ("error", "numeric_overflow")
            if progress:
                progress(.75)
            if requested & QUANTILE_METRICS:
                work_bytes = finite_count*8 + min(inputs.labels.size, limits.chunk_positions)*(320 if inputs.sampler else 64) + _OVERHEAD
                if finite_count > limits.max_quantile_samples or work_bytes > limits.max_work_bytes:
                    for key in QUANTILE_METRICS:
                        failures[key] = ("unavailable", "resource_limit")
                else:
                    try:
                        samples = np.empty(finite_count, dtype=np.float64)
                        offset = 0
                        for start, stop, labels in _chunks(inputs, limits, cancel):
                            values, _ = _finite(inputs, start, stop, labels == spec.label_value)
                            samples[offset:offset+values.size] = values
                            offset += values.size
                        if offset != finite_count:
                            raise CalculationError("input_changed")
                        data.update(_quantiles(samples, cancel))
                        if "mad" in requested:
                            with np.errstate(over="ignore", invalid="ignore"):
                                np.subtract(samples, data["median"], out=samples)
                                np.abs(samples, out=samples)
                            if np.isfinite(samples).all():
                                data["mad"] = _quantiles(samples, cancel)["median"]
                            else:
                                failures["mad"] = ("error", "numeric_overflow")
                        del samples
                    except MemoryError:
                        for key in QUANTILE_METRICS:
                            failures[key] = ("unavailable", "resource_limit")
    if inputs.source is not None and sample_count < region_count:
        for key in requested - _COUNTS - {"volume_mm3", "area_mm2"}:
            failures[key] = ("unavailable", "incomplete_coverage")
    results = []
    for request in spec.metrics:
        key = request.metric_id
        unit = resolve(key, request.method_version).unit_rule
        unit = spec.semantics.unit_code if unit == "source" else (
            spec.semantics.unit_code+"^2" if unit == "source_squared" else unit)
        value = data.get(key)
        status, reason = failures.get(key, ("ok", None))
        if key == "area_mm2":
            status, reason = "unavailable", "not_applicable_to_scope"
        if key in DIMENSION_METRICS:
            status, reason = "unavailable", "not_applicable_to_scope"
        if key in HISTOGRAM_METRICS:
            status, reason = "unavailable", "histogram_required"
        if status == "ok" and (value is None or not math.isfinite(value)):
            status, reason = "error", "numeric_overflow"
        if status != "ok":
            value = None
        results.append(MetricResult(spec.source_key, spec.region_key, spec.scope_id,
                                    key, request.method_version, value, unit, status, reason))
    _check(cancel)
    if progress:
        progress(1.)
    return VolumeResult(spec, inputs.region_grid, inputs.source_grid, tuple(results))
