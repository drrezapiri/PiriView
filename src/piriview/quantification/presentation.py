"""Pure views of recorded results, shared by Results and wide-table exports.

No live owners, image sampling, rounding of stored values or alternate history.
"""
from dataclasses import dataclass, replace
import math
from .clinical import recorded_clinical
from .registry import resolve
from .exporting import region_names, scope_name, _unit_label
from .units import metric_unit_label
from piriview.core.quantities import value_unit_label


def recorded_modalities(spec):
    rows = dict(spec.extensions).get('source_modalities_v1')
    if rows is None:
        return {}  # Legacy identity is unknown; never infer it from calibration.
    if (type(rows) is not tuple or any(type(r) is not tuple or len(r) != 2 for r in rows)
            or len(rows) != len(spec.sources) or {r[0] for r in rows} != {s.source_key for s in spec.sources}
            or any(type(r[1]) is not str or len(r[1]) > 64 or any(ord(c) < 32 for c in r[1]) for r in rows)):
        raise ValueError('Invalid recorded source modalities')
    return dict(rows)


def component_name(result, key):
    name = dict(result.source_metadata).get(key, 'Geometry only')
    source = next((s for s in result.spec.sources if s.source_key == key), None)
    if source is None:
        return name
    if source.semantics.legacy_unvalidated:
        return f'{name} · Unvalidated legacy values'
    kind = recorded_modalities(result.spec).get(key)
    kind = 'PET' if kind == 'PT' else kind
    return f'{kind} · {name}' if kind else name


def tab_name(result):
    if len(result.spec.sources) > 1:
        source = 'Source comparison' if len(result.spec.sources) > 2 or any(
            s.semantics.legacy_unvalidated for s in result.spec.sources) else 'Fusion'
    else:
        source = component_name(result, result.spec.bindings[0][0]).split(' · ')[0]
    regions = result.spec.regions
    region = region_names(result, regions[0].region_key)[1]
    if len(regions) > 1:
        region = f'{len(regions)} ROIs' if all(r.owner_kind == 'measurement' for r in regions) else f'{region[:24]} +{len(regions)-1}'
    return f'{source[:24]} · {region[:32]}'


@dataclass(frozen=True)
class ResultTable:
    headers: tuple
    keys: tuple
    rows: tuple
    reasons: tuple

    def records(self, order=None):
        order = tuple(range(len(self.headers))) if order is None else tuple(order)
        if sorted(order) != list(range(len(self.headers))):
            raise ValueError('Invalid result column order')
        return [{self.headers[i]: row[i] for i in order} for row in self.rows]


def result_table(result):
    """Region-first rows; units split columns when source scales differ."""
    regions = {r.region_key: i for i, r in enumerate(result.spec.regions)}
    sources = {s.source_key: i for i, s in enumerate(result.spec.sources)}
    scopes = {s.scope_id: s for s in result.spec.scopes}
    keys = tuple(sorted(result.spec.bindings, key=lambda k: (regions[k[1]], k[2], sources.get(k[0], 0))))
    columns = tuple(dict.fromkeys((m.metric_id, m.method_version, m.unit_code, metric_unit_label(result, m))
                    for request in result.spec.metrics for m in result.metrics
                    if m.metric_id == request.metric_id and m.reason != 'not_selected'))
    headers = ['Region', 'Component']
    if len(scopes) > 1:
        headers.append('Extent')
    for metric, version, unit, unit_label in columns:
        label = resolve(metric, version).label
        show_unit = unit and unit != '1' and not (metric.startswith('suvbw_') and unit == 'SUVbw')
        headers.append(label + (f' [{unit_label}]' if show_unit else ''))
    lookup = {(m.source_key, m.region_key, m.scope_id, m.metric_id, m.method_version, m.unit_code, metric_unit_label(result, m)): m
              for m in result.metrics}
    rows, reasons = [], []
    for source, region, scope in keys:
        identity = [region_names(result, region)[1], component_name(result, source)]
        if len(scopes) > 1:
            identity.append(scope_name(scopes[scope]))
        values, notes = list(identity), [''] * len(identity)
        for column in columns:
            metric = lookup.get((source, region, scope, *column))
            values.append(metric.value if metric and metric.status == 'ok' else None)
            notes.append((metric.reason or '') if metric else 'Not applicable to this component')
        rows.append(tuple(values))
        reasons.append(tuple(notes))
    return ResultTable(tuple(headers), keys, tuple(rows), tuple(reasons))


def row_histogram(result, key):
    """Rescale recorded edges/densities with the recorded SUV factor, never pixels."""
    histogram = next((h for h in result.histograms if (h.source_key, h.region_key, h.scope_id) == key), None)
    source = next((s for s in result.spec.sources if s.source_key == key[0]), None)
    unit = value_unit_label(source.semantics) if source else 'Image value'
    clinical = recorded_clinical(result.spec).get(key)
    calibration = clinical.calibration if clinical else None
    if histogram and calibration and calibration.kind == 'pet_suvbw':
        factor = calibration.factor
        edges = tuple(v * factor for v in histogram.edges)
        densities = tuple(v / factor if v is not None else None for v in histogram.densities)
        if all(math.isfinite(v) for v in (*edges, *densities) if v is not None):
            histogram = replace(histogram, edges=edges, densities=densities)
            unit = 'SUVbw'
    return histogram, unit


def display_value(value, decimals=2):
    if value is None:
        return '—'
    if type(value) is float:
        return f'{value:.{decimals}f}'
    if type(value) is int:
        return str(value) + ('.' + '0' * decimals if decimals else '')
    return str(value)
