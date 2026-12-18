"""Donor settings stay declarative, reviewed and independent of runtime trust."""
import json
import shutil
from pathlib import Path

import pytest

from piriview.ai.builder import ModelPackageBuilder
from piriview.ai.contracts import PackageDraft, record_digest
from piriview.ai.registry import LocalModelRegistry, RegistryError
from piriview.ai.registry import legacy


def imported_legacy(tmp_path, monkeypatch, *, old=False):
    source = tmp_path / "source"
    shutil.copytree(Path(__file__).parent / "fixtures/ai/legacy_l3_duplicate", source)
    payload = json.loads((source / "model.json").read_text())
    for stage in payload["pipeline"]["stages"]:
        stage["test_time_augmentation"] = "Disabled (--disable_tta)"
    payload["scientific_registry"]["definition"]["outputs"] = {
        "empty_prediction_policy": "No L3 or empty Stage 2 result is failure"}
    (source / "model.json").write_text(json.dumps(payload))
    registry = LocalModelRegistry(tmp_path / "app")
    with monkeypatch.context() as patch:
        if old:
            patch.setattr(legacy, "documented_execution_settings", lambda *_: {})
        entry = registry.install(source)
    return registry, entry


def test_new_import_preserves_documented_settings_but_stays_disabled(tmp_path, monkeypatch):
    service, entry = imported_legacy(tmp_path, monkeypatch)
    record = service.load_record(entry.install_id)
    assert isinstance(record, PackageDraft) and not entry.enabled
    for component in record.components:
        assert component.adapter.settings["test_time_augmentation"] is False
        assert component.empty_prediction_policy == "failure"
        assert component.adapter.qualified_runtime_profile is None


@pytest.mark.parametrize("tta", [None, "maybe", "false", 0, [False]])
def test_unknown_tta_is_never_guessed(tta):
    assert "test_time_augmentation" not in legacy.documented_execution_settings(
        {}, {"test_time_augmentation": tta})


@pytest.mark.parametrize("policy", [None, "usually empty", "not a failure", ""])
def test_unknown_empty_policy_is_never_guessed(policy):
    assert "empty_prediction_policy" not in legacy.documented_execution_settings(
        {}, {"empty_prediction_policy": policy})


def test_stage_policy_and_explicit_tta_are_preserved():
    assert legacy.documented_execution_settings({}, {
        "test_time_augmentation": True, "empty_prediction_policy": "valid_empty"}) == {
            "test_time_augmentation": True, "empty_prediction_policy": "valid_empty"}


def test_recovery_is_new_draft_preserves_artifacts_and_roundtrips(tmp_path, monkeypatch):
    service, entry = imported_legacy(tmp_path, monkeypatch, old=True)
    original = service.load_record(entry.install_id)
    before = {p.relative_to(entry.managed_path): p.read_bytes()
              for p in entry.managed_path.rglob("*") if p.is_file()}
    builder = ModelPackageBuilder(service)
    recovered = builder.recover_imported_settings(entry.install_id, original)
    assert isinstance(recovered, PackageDraft)
    assert recovered.model_version == "1.0.metadata1"
    assert recovered.unresolved == original.unresolved
    assert recovered.lineage["parent_package"]["sha256"] == record_digest(original)
    assert service.load_record(entry.install_id) == original
    for old, new in zip(original.components, recovered.components):
        assert old.artifacts == new.artifacts
        assert new.adapter.settings["test_time_augmentation"] is False
        assert new.empty_prediction_policy == "failure"
        assert new.adapter.qualified_runtime_profile is None
    assert before == {p.relative_to(entry.managed_path): p.read_bytes()
                      for p in entry.managed_path.rglob("*") if p.is_file()}
    assert builder.recover_imported_settings(entry.install_id, recovered) == recovered
    output = builder.export_folder(recovered, entry.managed_path, tmp_path / "export",
                                   privacy_license_reviewed=True)
    child = service.install(output)
    assert not child.enabled and service.load_record(child.install_id) == recovered
    assert service.load_record(entry.install_id) == original


@pytest.mark.parametrize("problem", ["bytes", "identity", "stage", "conflict"])
def test_recovery_rejects_changed_evidence_or_conflicting_metadata(tmp_path, monkeypatch, problem):
    service, entry = imported_legacy(tmp_path, monkeypatch, old=True)
    original = service.load_record(entry.install_id)
    candidate = original
    if problem == "bytes":
        (entry.managed_path / "_import/source-model.json").write_bytes(b"{}")
    else:
        data = original.to_dict()
        if problem == "identity":
            data["package_id"] = "different"
        elif problem == "stage":
            data["components"][0]["adapter"]["folds"] = ["4"]
        else:
            data["components"][0]["adapter"]["test_time_augmentation"] = True
        candidate = PackageDraft.from_dict(data)
    with pytest.raises((RegistryError, ValueError)):
        ModelPackageBuilder(service).recover_imported_settings(entry.install_id, candidate)
    assert service.load_record(entry.install_id) == original


def test_builder_recovery_button_updates_preview_only(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from piriview.ui.ai_builder import ModelPackageBuilderDialog
    app = QApplication.instance() or QApplication([])
    service, entry = imported_legacy(tmp_path, monkeypatch, old=True)
    original = service.load_record(entry.install_id)
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    dialog = ModelPackageBuilderDialog(service, install_id=entry.install_id)
    dialog.recover_button.click()
    app.processEvents()
    assert dialog.fields["model_version"].text() == "1.0.metadata1"
    assert '"test_time_augmentation":false' in dialog.preview.toPlainText()
    assert service.load_record(entry.install_id) == original
    assert dialog.source.text() == str(entry.managed_path)
    dialog.close()
