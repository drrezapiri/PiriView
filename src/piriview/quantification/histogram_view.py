"""Exact, bounded histogram views derived only from immutable recorded bins.

Adjacent recorded bins may be combined, never split or redistributed by assuming
an unknown within-bin distribution. Custom range is a viewport, not a new sample.
"""
from dataclasses import dataclass, replace
import math
from .presentation import row_histogram
from .clinical import recorded_clinical


@dataclass(frozen=True)
class HistogramViewSettings:
    bins: int = 0  # Auto: original recorded bins.
    range: tuple | None = None
    normalization: str = 'count'
    cumulative: bool = False
    markers: bool = False

    def __post_init__(self):
        if type(self.bins) is not int or not 0 <= self.bins <= 4096:
            raise ValueError('Choose Auto or 1–4096 bins')
        if self.normalization not in ('count', 'percent', 'fraction', 'density'):
            raise ValueError('Invalid histogram normalization')
        if type(self.cumulative) is not bool or type(self.markers) is not bool:
            raise ValueError('Invalid histogram view')
        if self.cumulative and self.normalization == 'density':
            raise ValueError('Cumulative display uses count, fraction or percent')
        if self.range is not None and (type(self.range) is not tuple or len(self.range) != 2 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in self.range) or
                self.range[0] >= self.range[1] or not math.isfinite(self.range[1]-self.range[0])):
            raise ValueError('Use finite range bounds with minimum < maximum')


def default_settings(result):
    mode = result.spec.histogram.normalization if result.spec.histogram else 'count'
    return HistogramViewSettings(normalization='fraction' if mode == 'cumulative' else mode,
                                 cumulative=mode == 'cumulative')


@dataclass(frozen=True)
class HistogramPresentation:
    histogram: object
    unit: str
    settings: HistogramViewSettings
    values: tuple
    y_label: str
    markers: tuple = ()


def summary_markers(result, key, unit):
    source = next((s for s in result.spec.sources if s.source_key == key[0]), None)
    clinical = recorded_clinical(result.spec).get(key)
    calibration = clinical.calibration if clinical else None
    factor = calibration.factor if calibration and unit == 'SUVbw' else 1.
    indexed = {m.metric_id: m for m in result.metrics
               if (m.source_key, m.region_key, m.scope_id) == key and m.status == 'ok'}
    markers = []
    for metric, label in (('mean', 'Mean'), ('median', 'Median'), ('p05', 'P05'), ('p25', 'P25'), ('p75', 'P75'), ('p95', 'P95')):
        value = indexed.get(metric)
        if metric == 'mean' and unit == 'SUVbw' and 'suvbw_mean' in indexed:
            number = indexed['suvbw_mean'].value
        elif value and source and value.unit_code == source.semantics.unit_code:
            number = value.value * factor
        else:
            continue
        if math.isfinite(number):
            markers.append((label, number))
    return tuple(markers)


def present_histogram(result, key, settings=None):
    settings = settings or default_settings(result)
    if type(settings) is not HistogramViewSettings or key not in result.spec.bindings:
        raise ValueError('Invalid recorded histogram context')
    histogram, unit = row_histogram(result, key)
    y = {'count': 'Count', 'percent': 'Percent', 'fraction': 'Fraction', 'density': f'Density [1/{unit}]'}[settings.normalization]
    if settings.cumulative:
        y = 'Cumulative ' + y.lower()
    if histogram is None or histogram.status != 'ok':
        return HistogramPresentation(histogram, unit, settings, (), y)
    n = len(histogram.counts)
    bins = settings.bins or n
    if bins > n:
        raise ValueError(f'This run supports 1–{n} exact bins. Finer bins require a new calculation.')
    if bins != n:
        boundaries = tuple(i*n//bins for i in range(bins+1))
        edges = tuple(histogram.edges[i] for i in boundaries)
        counts = tuple(sum(histogram.counts[a:b]) for a, b in zip(boundaries, boundaries[1:]))
        finite = histogram.finite_count
        fractions = tuple(c/finite if finite else None for c in counts)
        densities = tuple(f/(b-a) if f is not None else None for f, a, b in zip(fractions, edges, edges[1:]))
        histogram = replace(histogram, edges=edges, counts=counts, fractions=fractions, densities=densities)
    if settings.cumulative:
        values = histogram.cumulative_counts if settings.normalization == 'count' else histogram.cumulative_fractions
    else:
        values = {'count': histogram.counts, 'percent': histogram.fractions,
                  'fraction': histogram.fractions, 'density': histogram.densities}[settings.normalization]
    if settings.normalization == 'percent':
        values = tuple(v*100 if v is not None else None for v in values)
    markers = summary_markers(result, key, unit) if settings.markers else ()
    return HistogramPresentation(histogram, unit, settings, tuple(values), y, markers)
