"""Source-aware labels for immutable results; no numerical conversions."""
from piriview.core.quantities import value_unit_label


def metric_unit_label(result, metric):
    from .exporting import _unit_label
    source = next((s for s in result.spec.sources if s.source_key == metric.source_key), None)
    label = value_unit_label(source.semantics, metric.unit_code) if source else None
    return label if label is not None else _unit_label(metric.unit_code)


def quantitative_status(semantics):
    if semantics.legacy_unvalidated:
        return "Research only; material concentration units unvalidated; no absolute calibration"
    return "Original source units" if semantics.unit_code != "source_value" else "Source units unspecified"
