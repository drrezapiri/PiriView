"""Bounded version-1 histograms over original native source samples."""
import math
import numpy as np

from piriview.quantification.engine import validate, sampled
from piriview.quantification.models import CalculationCancelled, CalculationError, Limits
from piriview.quantification.runs import HistogramResult, HistogramSpec


def _check(cancel):
    if cancel is not None and cancel():
        raise CalculationCancelled("Statistics histogram cancelled")


def _selected_chunks(spec, inputs, limits, cancel):
    for start in range(0, inputs.labels.size, limits.chunk_positions):
        _check(cancel)
        stop = min(start + limits.chunk_positions, inputs.labels.size)
        labels = inputs.labels.flat[start:stop]
        selected = labels == spec.label_value
        raw, covered, precision_error = sampled(inputs, start, stop, selected)
        if precision_error:
            raise CalculationError("numeric_precision_unsupported")
        yield stop, raw[covered & np.isfinite(raw)]
        _check(cancel)


def _missing(spec, reason, histogram=None, finite_count=0):
    edges = () if histogram is None or histogram.edges is None else tuple(float(v) for v in histogram.edges)
    bins = max(0, len(edges) - 1)
    return HistogramResult(spec.source_key, spec.region_key, spec.scope_id, "1", edges,
                           (0,) * bins, (None,) * bins, (None,) * bins,
                           finite_count, 0, 0, "unavailable", reason)


def calculate_histogram(spec, histogram, inputs, cancel=None, progress=None, *, limits=Limits()):
    """Calculate fixed/automatic bins without retaining raw samples."""
    if not isinstance(histogram, HistogramSpec):
        raise CalculationError("invalid_histogram_spec")
    report = validate(spec, inputs, limits)
    if not report.ok:
        raise CalculationError(report.errors[0])
    if inputs.source is None:
        return _missing(spec, "no_source", histogram)
    if inputs.sampler is not None:
        for start in range(0, inputs.labels.size, limits.chunk_positions):
            _check(cancel)
            stop = min(start + limits.chunk_positions, inputs.labels.size)
            _, covered, precision_error = sampled(inputs, start, stop, inputs.labels.flat[start:stop] == spec.label_value)
            if precision_error:
                return _missing(spec, "numeric_precision_unsupported", histogram)
            if not covered.all():
                return _missing(spec, "incomplete_coverage", histogram)
    finite_count = 0
    minimum, maximum = math.inf, -math.inf
    precision_error = False
    if progress:
        progress(0.)
    for stop, values in _selected_chunks(spec, inputs, limits, cancel):
        if values.size:
            finite_count += int(values.size)
            minimum = min(minimum, float(values.min()))
            maximum = max(maximum, float(values.max()))
            if values.dtype.kind in "iu" and (int(values.min()) < -(2**53) or int(values.max()) > 2**53):
                precision_error = True
        if progress:
            progress(.5 * stop / inputs.labels.size)
    if not finite_count:
        return _missing(spec, "no_finite_samples", histogram)
    if precision_error:
        return _missing(spec, "numeric_precision_unsupported", histogram, finite_count)
    if histogram.mode == "fixed_edges":
        edges = np.asarray(histogram.edges, dtype=np.float64)
    else:
        if minimum == maximum:
            delta = max(.5, abs(minimum) * 1e-6)
            minimum, maximum = minimum - delta, maximum + delta
        if not math.isfinite(minimum) or not math.isfinite(maximum) or minimum >= maximum:
            return _missing(spec, "numeric_range_unsupported", histogram, finite_count)
        with np.errstate(over="ignore", invalid="ignore"):
            edges = np.linspace(minimum, maximum, histogram.bin_count + 1, dtype=np.float64)
        if not np.isfinite(edges).all() or np.any(np.diff(edges) <= 0):
            return _missing(spec, "numeric_range_unsupported", histogram, finite_count)
    widths = np.diff(edges)
    if not np.isfinite(widths).all() or np.any(widths <= 0):
        return _missing(spec, "numeric_range_unsupported", histogram, finite_count)
    counts = np.zeros(histogram.bin_count, dtype=np.int64)
    underflow = overflow = 0
    for stop, values in _selected_chunks(spec, inputs, limits, cancel):
        if values.size:
            underflow += int(np.count_nonzero(values < edges[0]))
            overflow += int(np.count_nonzero(values > edges[-1]))
            inside = values[(values >= edges[0]) & (values <= edges[-1])]
            _check(cancel)
            if inside.size:
                partial, _ = np.histogram(inside, bins=edges)
                counts += partial
            _check(cancel)
        if progress:
            progress(.5 + .5 * stop / inputs.labels.size)
    fractions = counts.astype(np.float64) / finite_count
    densities = fractions / widths
    if not np.isfinite(densities).all():
        return _missing(spec, "numeric_range_unsupported", histogram, finite_count)
    _check(cancel)
    return HistogramResult(spec.source_key, spec.region_key, spec.scope_id, "1",
                           tuple(float(v) for v in edges), tuple(int(v) for v in counts),
                           tuple(float(v) for v in fractions), tuple(float(v) for v in densities),
                           finite_count, underflow, overflow)


def shared_histogram_spec(captured, histogram, limits, cancel):
    """Resolve common edges using each region's existing sampler."""
    from dataclasses import replace
    from .scopes import native_inputs
    low, high = math.inf, -math.inf
    for binding in captured:
        work_limits = limits
        if binding.request.measurement_id:
            from .measurement import measurement_inputs
            inputs, _, _ = measurement_inputs(binding, cancel, limits)
            plane_bytes = math.prod(binding.region.item.plane.shape) * 24 + 65536
            if limits.max_work_bytes <= plane_bytes:
                raise CalculationError('resource_limit')
            work_limits = replace(limits, max_work_bytes=limits.max_work_bytes-plane_bytes)
        elif binding.request.resolved_scope.kind == "oblique_plane":
            from .spatial import plane_inputs
            inputs = plane_inputs(binding, cancel, limits)
        else:
            inputs = native_inputs(binding)
        if inputs.source is None:
            continue
        for _, values in _selected_chunks(binding.request.volume, inputs, work_limits, cancel):
            if values.size:
                low, high = min(low, float(values.min())), max(high, float(values.max()))
        del inputs
    if low == math.inf:
        low, high = 0., 1.
    if low == high:
        delta = max(.5, abs(low)*1e-6)
        low, high = low-delta, high+delta
    with np.errstate(over="ignore", invalid="ignore"):
        edges = tuple(float(x) for x in np.linspace(low, high, histogram.bin_count+1))
    try:
        return replace(histogram, mode="fixed_edges", edges=edges)
    except ValueError as error:
        raise CalculationError("numeric_range_unsupported") from error
