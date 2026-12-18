"""Strict, digest-checked STAT-07 project codec. No dynamic classes or code."""
from dataclasses import asdict, fields
from datetime import datetime
import re

from piriview.core.provenance import attribution_from_dict
from piriview.core.quantities import ValueSemantics
from piriview.project.measurements import decode_view
from piriview.quantification.exporting import ExportRecord
from piriview.quantification.history import AnalysisArchive, AnalysisPreset, RetainedAnalysis, requests_for
from piriview.quantification.models import Grid, MetricRequest, MetricResult
from piriview.quantification.runs import (
    AnalysisResult, AnalysisSpec, HistogramResult, HistogramSpec, RegionBinding,
    RevisionToken, Scope, SourceBinding, canonical_bytes,
)


def _record(value, cls, extra=()):
    if type(value) is not dict or set(value) != {f.name for f in fields(cls)} | set(extra):
        raise ValueError("Incomplete or unsupported statistics " + cls.__name__)
    return {key: value[key] for key in value if key not in extra}


def _tuples(value):
    if isinstance(value, (list, tuple)):
        return tuple(_tuples(v) for v in value)
    return value


def _text(value, limit=128):
    if type(value) is not str or not value or len(value) > limit:
        raise ValueError("Invalid statistics text")


def _hash(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Invalid statistics fingerprint")


def _timestamp(value):
    if type(value) is not str or len(value) > 64 or datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None:
        raise ValueError("Invalid statistics timestamp")


def _semantics(value):
    values = _record(value, ValueSemantics)
    values["evidence"] = _tuples(values["evidence"])
    return ValueSemantics(**values)


def decode_result(payload):
    values = _record(payload, AnalysisResult, ("result_digest",))
    spec_payload = values["spec"]
    spec = _record(spec_payload, AnalysisSpec, ("spec_digest",))
    if (spec["schema_version"] != "1.0" or values["schema_version"] != "1.0"
            or spec["sampling_policy"] not in ("native_exact", "per_scope")
            or spec["coverage_policy"] != "require_complete"):
        raise ValueError("Unsupported statistics schema/policy/extensions")
    for name in ("sources", "regions", "scopes", "bindings"):
        if type(spec[name]) not in (list, tuple) or len(spec[name]) > 256:
            raise ValueError("Statistics binding limit exceeded")
    if not spec["bindings"] or not spec["metrics"] or len(spec["metrics"]) > 128:
        raise ValueError("Invalid statistics metrics/bindings")
    sources = []
    for source in spec["sources"]:
        source = _record(source, SourceBinding)
        source["grid"] = Grid(**{k: _tuples(v) for k, v in _record(source["grid"], Grid).items()})
        source["semantics"] = _semantics(source["semantics"])
        _hash(source["content_fingerprint"])
        _text(source["source_key"])
        _text(source["dataset_id"])
        if type(source["revision"]) is not int or source["revision"] < 0 or source["component_id"] is not None:
            raise ValueError("Invalid statistics source revision/component")
        sources.append(SourceBinding(**source))
    regions = []
    for region in spec["regions"]:
        region = _record(region, RegionBinding)
        region["creator"] = attribution_from_dict(region["creator"])
        region["last_edited_by"] = (None if region["last_edited_by"] is None else attribution_from_dict(region["last_edited_by"]))
        _hash(region["geometry_fingerprint"])
        _text(region["region_key"])
        _text(region["owner_id"])
        if type(region["revision"]) is not int or region["revision"] < 0:
            raise ValueError("Invalid statistics region revision")
        if region["owner_kind"] == "segmentation":
            if type(region["label_value"]) is not int or not 0 <= region["label_value"] <= 2**64-1 or region["measurement_id"] is not None:
                raise ValueError("Invalid statistics label")
        elif region["owner_kind"] != "measurement" or region["label_value"] is not None or region["measurement_id"] != region["owner_id"]:
            raise ValueError("Invalid statistics region owner")
        regions.append(RegionBinding(**region))
    scopes = []
    for scope in spec["scopes"]:
        scope = {k: _tuples(v) for k, v in _record(scope, Scope).items()}
        scope["measurement_view"] = decode_view(scope["measurement_view"])
        scopes.append(Scope(**scope))
    spec.update(sources=tuple(sources), regions=tuple(regions), scopes=tuple(scopes),
                bindings=_tuples(spec["bindings"]), metrics=tuple(MetricRequest(**_record(m, MetricRequest)) for m in spec["metrics"]),
                extensions=_tuples(spec["extensions"]), histogram=None if spec["histogram"] is None else
                HistogramSpec(**{k: _tuples(v) for k, v in _record(spec["histogram"], HistogramSpec).items()}))
    _text(spec["spec_id"])
    if (spec["preset_id"] is None) != (spec["preset_version"] is None):
        raise ValueError("Invalid statistics preset reference")
    if spec["preset_id"] is not None:
        _text(spec["preset_id"])
        _text(spec["preset_version"])
    extensions = spec["extensions"]
    if (len(extensions) > 5 or any(len(e) != 2 or e[0] not in ("region_names_v1", "spatial_sampling_v1", "clinical_sampling_v1", "binding_metrics_v1", "source_modalities_v1") for e in extensions)
            or len(dict(extensions)) != len(extensions)):
        raise ValueError("Unsupported statistics extension")
    if "region_names_v1" in dict(extensions):
        names = dict(extensions)["region_names_v1"]
        expected_names = {r.region_key for r in regions if r.owner_kind == "segmentation"}
        if len(names) != len(expected_names) or {n[0] for n in names} != expected_names:
            raise ValueError("Invalid statistics region names")
        for item in names:
            if len(item) != 3:
                raise ValueError("Invalid statistics region names")
            for name in item:
                _text(name, 1024)
    spec = AnalysisSpec(**spec)
    from piriview.quantification.presentation import recorded_modalities
    recorded_modalities(spec)
    from piriview.quantification.spatial import recorded_sampling
    sampling = recorded_sampling(spec)
    from piriview.quantification.clinical import recorded_clinical
    clinical = recorded_clinical(spec)
    from piriview.quantification.registry import CLINICAL_METRICS
    from piriview.quantification.selection import recorded_metrics
    selected_metrics = recorded_metrics(spec)
    required_clinical = {key for key, metrics in selected_metrics.items() if any(m.metric_id in CLINICAL_METRICS for m in metrics)}
    if not required_clinical <= set(clinical):
        raise ValueError("Missing clinical calibration/settings provenance")
    if sampling and spec.sampling_policy != "per_scope":
        raise ValueError("Invalid spatial sampling policy")
    scopes_by_id = {s.scope_id: s for s in spec.scopes}
    for key in spec.bindings:
        scope = scopes_by_id[key[2]]
        spatial = sampling.get(key)
        if (scope.sampling_method == "mapped_linear_v1") != (spatial is not None):
            raise ValueError("Missing spatial sampling provenance")
        if spatial and (bool(spatial.plane_shape) != (scope.kind == "oblique_plane")):
            raise ValueError("Invalid spatial plane provenance")
    if spec.spec_digest != spec_payload["spec_digest"]:
        raise ValueError("Statistics specification digest mismatch")
    for sequence, key in ((spec.sources, "source_key"), (spec.regions, "region_key"), (spec.scopes, "scope_id")):
        if len({getattr(v, key) for v in sequence}) != len(sequence):
            raise ValueError("Duplicate statistics binding identity")
    source_keys, region_keys, scope_keys = ({s.source_key for s in spec.sources},
        {r.region_key for r in spec.regions}, {s.scope_id for s in spec.scopes})
    if (len(set(spec.bindings)) != len(spec.bindings) or len(set(spec.metrics)) != len(spec.metrics)
            or any(len(b) != 3 or b[0] is not None and b[0] not in source_keys
                   or b[1] not in region_keys or b[2] not in scope_keys for b in spec.bindings)
            or {b[0] for b in spec.bindings if b[0] is not None} != source_keys
            or {b[1] for b in spec.bindings} != region_keys or {b[2] for b in spec.bindings} != scope_keys):
        raise ValueError("Invalid statistics binding references")
    token = {k: _tuples(v) for k, v in _record(values["input_token"], RevisionToken).items()}
    token["semantics"] = tuple(_semantics(v) for v in token["semantics"])
    for key in ("workspace_epoch", "catalog_revision", "alignment_revision", "identity_session_epoch"):
        if type(token[key]) is not int or token[key] < 0:
            raise ValueError("Invalid statistics revision token")
    token = RevisionToken(**token)
    if (token.spec_digest != spec.spec_digest
            or token.source_revisions != tuple((s.source_key, s.revision, s.content_fingerprint) for s in spec.sources)
            or token.region_revisions != tuple((r.region_key, r.revision, r.geometry_fingerprint) for r in spec.regions)
            or token.semantics != tuple(s.semantics for s in spec.sources)):
        raise ValueError("Statistics revision token mismatch")
    if len(values["metrics"]) != len(spec.bindings) * len(spec.metrics) or len(values["histograms"]) > 256:
        raise ValueError("Incomplete statistics results")
    metrics = tuple(MetricResult(**_record(m, MetricResult)) for m in values["metrics"])
    expected = {(*b, m.metric_id, m.method_version) for b in spec.bindings for m in spec.metrics}
    if {(m.source_key, m.region_key, m.scope_id, m.metric_id, m.method_version) for m in metrics} != expected:
        raise ValueError("Statistics metric references mismatch")
    for metric in metrics:
        selected = MetricRequest(metric.metric_id, metric.method_version) in selected_metrics[(metric.source_key, metric.region_key, metric.scope_id)]
        if (metric.reason == 'not_selected') == selected:
            raise ValueError('Metric result does not match its binding selection')
    histograms = tuple(HistogramResult(**{k: _tuples(v) for k, v in _record(h, HistogramResult).items()}) for h in values["histograms"])
    if any((h.source_key, h.region_key, h.scope_id) not in spec.bindings for h in histograms):
        raise ValueError("Statistics histogram references mismatch")
    for key, expected_keys in (("source_metadata", source_keys), ("region_metadata", region_keys)):
        values[key] = _tuples(values[key])
        if len(values[key]) != len(expected_keys) or {v[0] for v in values[key]} != expected_keys:
            raise ValueError("Statistics metadata mismatch")
        for pair in values[key]:
            if len(pair) != 2:
                raise ValueError("Invalid statistics metadata")
            _text(pair[1], 32767)
    _text(values["run_id"])
    _text(values["software_version"])
    for key in ("started_at", "finished_at"):
        _timestamp(values[key])
    if len(values["warnings"]) > 256:
        raise ValueError("Statistics warning limit exceeded")
    for warning in values["warnings"]:
        _text(warning)
    result = AnalysisResult(**{**values, "spec": spec, "input_token": token,
        "analysis_user": attribution_from_dict(values["analysis_user"]), "metrics": metrics,
        "histograms": histograms, "warnings": _tuples(values["warnings"])})
    if result.result_digest != payload["result_digest"]:
        raise ValueError("Statistics result digest mismatch")
    requests_for(result)
    return result


def encode_archive(archive):
    payload = dict(schema_version=archive.schema_version, keep_previous_versions=archive.keep_previous_versions, presets=[asdict(p) for p in archive.presets],
        records=[dict(name=r.name, result=r.result.to_dict(), retained_by=asdict(r.retained_by),
            last_edited_by=asdict(r.last_edited_by), exports=[asdict(e) for e in r.exports],
            region_dtypes=r.region_dtypes, collection_key=r.collection_key) for r in archive.records])
    decode_archive(payload)  # The writer obeys exactly the reader's bounded contract.
    return payload


def decode_archive(payload):
    try:
        values = _record(payload, AnalysisArchive)
        if len(values["records"]) > 128 or len(values["presets"]) > 32 or len(canonical_bytes(payload)) > 64 * 1024**2:
            raise ValueError("Statistics archive limit exceeded")
        presets = []
        for p in values["presets"]:
            p = _record(p, AnalysisPreset)
            p["metric_ids"] = _tuples(p["metric_ids"])
            if p['clinical_options'] is not None:
                p['clinical_options'] = _tuples(p['clinical_options'])
            presets.append(AnalysisPreset(**{**p, "created_by": attribution_from_dict(p["created_by"])}))
        records = []
        for r in values["records"]:
            # Initial format-26 saves preserved native dtype. Their absent hint
            # remains unknown; fingerprints still must actually match.
            if isinstance(r, dict) and "region_dtypes" not in r:
                r = dict(r, region_dtypes=())
            r = _record(r, RetainedAnalysis)
            exports = []
            if len(r["exports"]) > 256:
                raise ValueError("Statistics export history limit exceeded")
            for e in r["exports"]:
                e = _record(e, ExportRecord)
                for key in ("sha256", "result_digest"):
                    _hash(e[key])
                for key in ("export_id", "profile_id", "profile_version", "exported_by_user_id"):
                    _text(e[key])
                _text(e["path"], 32767)
                _timestamp(e["exported_at"])
                if (e["format"] not in ("xlsx", "csv_zip") or type(e["byte_count"]) is not int or e["byte_count"] < 0
                        or e["freshness_at_export"] not in ("current", "stale", "unverified")):
                    raise ValueError("Invalid statistics export event")
                exports.append(ExportRecord(**e))
            records.append(RetainedAnalysis(r["name"], decode_result(r["result"]),
                attribution_from_dict(r["retained_by"]), attribution_from_dict(r["last_edited_by"]), tuple(exports),
                _tuples(r["region_dtypes"]), r["collection_key"]))
        return AnalysisArchive(tuple(records), tuple(presets), values["schema_version"], values["keep_previous_versions"])
    except (TypeError, KeyError, AttributeError, IndexError, OverflowError, RecursionError) as error:
        raise ValueError("Malformed statistics archive") from error
