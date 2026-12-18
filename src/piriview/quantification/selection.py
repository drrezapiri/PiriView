"""Exact per-binding metric selections inside the existing run envelope.

The union remains the table/export column set. Unselected cells have an explicit
null result; no calculation is dispatched for them.
"""
from .models import MetricRequest


def recorded_metrics(spec):
    rows = dict(spec.extensions).get('binding_metrics_v1')
    if rows is None:
        return {key: spec.metrics for key in spec.bindings}
    if type(rows) is not tuple or len(rows) != len(spec.bindings):
        raise ValueError('Incomplete binding metric selections')
    result = {}
    for row in rows:
        if type(row) is not tuple or len(row) != 4:
            raise ValueError('Invalid binding metric selection')
        key, metrics = row[:3], row[3]
        if key not in spec.bindings or key in result or type(metrics) is not tuple or not metrics:
            raise ValueError('Invalid binding metric selection')
        selected = tuple(MetricRequest(*m) for m in metrics)
        if len(set(selected)) != len(selected) or not set(selected) <= set(spec.metrics):
            raise ValueError('Invalid binding metric references')
        result[key] = selected
    if set(m for selected in result.values() for m in selected) != set(spec.metrics):
        raise ValueError('Metric union does not match binding selections')
    return result
