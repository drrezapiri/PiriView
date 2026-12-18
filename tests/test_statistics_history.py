"""STAT-07 exact history, provenance, project transactions and preset boundaries."""
from copy import deepcopy
from dataclasses import replace
import json

import pytest

from piriview.core.provenance import UserIdentity, Attribution
from piriview.preferences.storage import JsonPreferencesStore
from piriview.project.codec import to_manifest
from piriview.project.migrations import migrate_project_dict
from piriview.project.model import ProjectDocument
from piriview.project.statistics import encode_archive, decode_archive
from piriview.quantification.history import AnalysisArchive, RetainedAnalysis, verify_archive
from piriview.quantification.runs import HistogramSpec, Scope
from test_statistics_service import service, request, drain, USER


def completed(service, bindings=None):
    run = service.submit(bindings or request(), USER)
    drain(service)
    assert service.status(run).state == "succeeded", service.status(run)
    return service.result(run)


@pytest.mark.parametrize("scope", [None, Scope("slice", "native_slice", "z", (1,))])
def test_history_roundtrip_exact_result_histogram_spec_and_distinct_identities(service, tmp_path, scope):
    from piriview.quantification.exporting import export_csv_package
    from piriview.quantification.models import MetricRequest
    base = request()[0]
    service.inputs.segmentation.set_current_user(UserIdentity("region-editor", "Mask editor"))
    service.inputs.segmentation.update_label(("seg", 1), name="Edited region")
    if scope:
        base = replace(base, scope=scope, volume=replace(base.volume, scope_id=scope.scope_id,
            metrics=(*base.volume.metrics, MetricRequest("area_mm2"))))
    result = completed(service, (replace(base, histogram=HistogramSpec()),))
    retainer, exporter, editor = UserIdentity("retainer", "Keeper"), UserIdentity("exporter", "Writer"), UserIdentity("editor", "Renamer")
    service.retain(result, retainer, "Reference result")
    event = export_csv_package(result, tmp_path / "statistics.zip", exporter)
    service.retain(result, exporter, export=event)
    service.rename_retained(result.run_id, "Renamed result", editor)
    restored = decode_archive(json.loads(json.dumps(encode_archive(service.archive))))
    entry = restored.records[0]
    assert entry.result == result
    assert entry.result.result_digest == result.result_digest
    assert entry.retained_by.user_id == "u"  # automatically collected at calculation
    assert entry.last_edited_by.user_id == "editor"
    assert entry.result.analysis_user.user_id == "u"
    assert entry.result.spec.regions[0].last_edited_by.user_id == "region-editor"
    assert entry.exports[0].exported_by_user_id == "exporter"
    assert verify_archive(restored, service.inputs) == ((result.run_id, "current"),)
    service.restore_archive(restored, verify_archive(restored, service.inputs))
    assert service.freshness(result.run_id) == "current"
    service.inputs.segmentation.update_label(("seg", 1), name="New label")
    assert service.freshness(result.run_id) == "current"  # rename does not change numerical content
    assert service.result(result.run_id) == result  # history never relabels itself


def test_unverified_and_changed_content_never_trust_saved_revision_numbers(service):
    result = completed(service)
    service.retain(result, USER)
    archive = service.archive
    service.restore_archive(archive)  # no evidence = no current claim
    assert service.freshness(result.run_id) == "unverified"
    old = service.inputs.segmentation.get("seg")
    values = old.values.copy()
    values[0, 0, 0] = 0
    service.inputs.segmentation.commit((replace(old, values=values),), replace_workspace=True)
    checked = verify_archive(archive, service.inputs)
    assert checked == ((result.run_id, "stale"),)
    service.restore_archive(archive, checked)
    assert service.freshness(result.run_id) == "stale"
    service.inputs.segmentation.commit((), replace_workspace=True)
    assert verify_archive(archive, service.inputs) == ((result.run_id, "unverified"),)


@pytest.mark.parametrize("damage", ["digest", "spec_digest", "metric", "binding", "schema", "unknown", "nonfinite", "duplicate", "token", "owner"])
def test_malformed_history_fails_closed(service, damage):
    service.retain(completed(service), USER)
    payload = json.loads(json.dumps(encode_archive(service.archive)))
    result = payload["records"][0]["result"]
    if damage == "digest": result["result_digest"] = "0"*64
    elif damage == "spec_digest": result["spec"]["spec_digest"] = "0"*64
    elif damage == "metric": result["metrics"][0]["value"] += 1
    elif damage == "binding": result["spec"]["bindings"][0][1] = "missing"
    elif damage == "schema": payload["schema_version"] = "99.0"
    elif damage == "unknown": result["execute"] = "anything"
    elif damage == "nonfinite": result["metrics"][0]["value"] = float("nan")
    elif damage == "duplicate": payload["records"].append(deepcopy(payload["records"][0]))
    elif damage == "token": result["input_token"]["spec_digest"] = "0"*64
    elif damage == "owner": result["spec"]["regions"][0]["owner_kind"] = "python"
    with pytest.raises(ValueError):
        decode_archive(payload)


def test_history_bound_rejects_without_evicting_deliberately_retained_results(service):
    result = completed(service)
    service.remove_retained(result.run_id)
    for i in range(128):
        service.retain(replace(result, run_id=f"run:{i}"), USER)
    before = service.archive
    with pytest.raises(ValueError, match="128"):
        service.retain(replace(result, run_id="run:overflow"), USER)
    assert service.archive is before
    service.remove_retained("run:0")
    service.retain(replace(result, run_id="run:next"), USER)
    assert len(service.archive.records) == 128


def test_project_preset_is_immutable_and_records_resolved_settings(service):
    from piriview.app.statistics import apply_preset
    preset = service.save_preset("Fast volume", "volume", "z", 0, 0, False, USER)
    bindings = apply_preset(request(), preset.include_dimensions, preset)
    result = completed(service, bindings)
    assert result.spec.preset_id == preset.preset_id and result.spec.preset_version == "1"
    service.retain(result, USER)
    restored = decode_archive(json.loads(json.dumps(encode_archive(service.archive))))
    assert restored == service.archive
    service.remove_preset(preset.preset_id)
    assert service.result(result.run_id).spec.preset_id == preset.preset_id
    with pytest.raises(ValueError):
        service.save_preset("bad range", "native_stack", "z", 4, 1, True, USER)


def test_format25_migrates_empty_history_and_never_changes_pixels_or_navigation():
    payload = json.loads(json.dumps(to_manifest(ProjectDocument())))
    payload["project_format_version"] = 25
    payload.pop("analyses")
    payload["ui_state"].pop("palette_width")
    migrated = migrate_project_dict(payload)
    assert migrated["project_format_version"] == 46
    assert decode_archive(migrated["analyses"]) == AnalysisArchive()
    assert migrated["ui_state"]["palette_width"] == 300
    assert migrated["navigation"] == payload["navigation"]
    assert "analyses" not in payload
    payload["analyses"] = {"schema_version": "1.0", "records": ["injected"], "presets": []}
    with pytest.raises(ValueError, match="legacy"):
        migrate_project_dict(payload)


def test_preferences7_migrate_format_only_and_preserve_other_defaults(tmp_path):
    path = tmp_path / "preferences.json"
    path.write_text(json.dumps({"schema_version": 7, "theme": "dark", "segment_brush_diameter_mm": 17}))
    store = JsonPreferencesStore(path)
    defaults = store.load()
    assert defaults.statistics_export_format == "xlsx" and defaults.theme == "dark"
    store.save(replace(defaults, statistics_export_format="csv_zip"))
    assert store.load().statistics_export_format == "csv_zip"
    assert store.load().segment_brush_diameter_mm == 17


def test_saved_result_is_independent_of_transient_cache_eviction(service):
    result = completed(service)
    service.retain(result, USER)
    service.release(result.run_id)
    assert service.result(result.run_id) is result
    assert service.freshness(result.run_id) == "current"


def test_legacy_history_without_dtype_hint_still_requires_matching_content(service):
    result = completed(service)
    service.retain(result, USER)
    payload = json.loads(json.dumps(encode_archive(service.archive)))
    payload["records"][0].pop("region_dtypes")
    restored = decode_archive(payload)
    assert restored.records[0].result == result
    assert verify_archive(restored, service.inputs) == ((result.run_id, "current"),)
    # An incorrect encoding hint is not evidence; it cannot bypass the digest.
    tampered = replace(restored, records=(replace(restored.records[0], region_dtypes=(("r", "<i8"),)),))
    assert verify_archive(tampered, service.inputs) == ((result.run_id, "stale"),)
    with pytest.raises(ValueError, match="encodings"):
        replace(restored.records[0], region_dtypes=(("r", "object"),))


def test_export_requires_explicit_historical_intent(service, tmp_path):
    from piriview.app.controller import ViewerController
    from piriview.navigation.service import NavigationService
    c = ViewerController(NavigationService(), service.inputs.imaging, segmentation=service.inputs.segmentation)
    try:
        result = completed(service)
        c.statistics.restore_archive(AnalysisArchive((RetainedAnalysis("Old", result, Attribution.capture(USER), Attribution.capture(USER)),)))
        with pytest.raises(ValueError, match="historical"):
            c.statistics_export_operation(result, tmp_path / "old.zip", "csv_zip")
        exported = c.export_statistics(result, tmp_path / "old.zip", "csv_zip", historical=True)
        assert exported.freshness_at_export == "unverified"
        assert c.statistics.archive.records[0].exports == (exported,)
    finally:
        c.statistics.close()
