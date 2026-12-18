from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4

import pytest

from piriview.ai.registry import (
    InstallationState,
    IntegrityState,
    LocalModelRegistry,
    RegistryError,
    RuntimeState,
)


ROOT = Path(__file__).parents[1]
NOW = datetime(2026, 9, 12, 3, 4, 5, tzinfo=timezone.utc)


def package_payload(
    artifact_bytes: bytes,
    *,
    package_id: str = "generic_segmentation",
    version: str = "1.0",
    adapter_id: str = "nnunet.v2",
) -> dict:
    digest = hashlib.sha256(artifact_bytes).hexdigest()
    unsupported = {"status": "unsupported", "reason": "Not supplied by this package."}
    return {
        "format": "piriview.ai",
        "schema_version": "2.0",
        "kind": "package",
        "required_features": [],
        "extensions": {},
        "package_id": package_id,
        "model_version": version,
        "display_name": "Generic Research Segmentation",
        "publisher_card": {
            "authors": ["Example Researcher"],
            "organization": "Example Lab",
            "license": "Research-only example",
            "references": [],
            "status": "experimental",
            "intended_use": "Synthetic contract test only.",
        },
        "components": [{
            "component_id": "segment",
            "task": "segmentation",
            "inputs": [{
                "name": "image",
                "kind": "image",
                "required": True,
                "spatial_dimensions": 3,
                "channels": [{"name": "CT", "quantity": "ct_attenuation", "unit": "HU"}],
                "geometry": "original_reviewed_grid",
            }],
            "outputs": [{
                "name": "labels",
                "kind": "labelmap",
                "required": True,
                "spatial_dimensions": 3,
                "labels": [
                    {"value": 0, "name": "background"},
                    {"value": 1, "name": "target"},
                ],
                "geometry": "same_as:image",
                "coverage": "whole_input",
            }],
            "adapter": {
                "id": adapter_id,
                "api_version": 1,
                "framework": "nnunetv2" if adapter_id == "nnunet.v2" else "example",
                "qualified_runtime_profile": "publisher-declared-profile",
                "configuration": "3d_fullres",
                "folds": ["0"],
                "checkpoint_name": "checkpoint_best.pth",
            },
            "artifacts": [{
                "artifact_id": "segment.checkpoint",
                "role": "checkpoint",
                "path": "components/segment/checkpoint.bin",
                "size_bytes": len(artifact_bytes),
                "sha256": digest,
            }],
            "capabilities": {
                "infer": {"status": "supported", "reason": "Publisher declaration."},
                "train_from_scratch": dict(unsupported),
                "initialize_pretrained": dict(unsupported),
                "resume_checkpoint": dict(unsupported),
            },
            "empty_prediction_policy": "failure",
        }],
        "lineage": {"parent_packages": [], "experiment_ref": None},
    }


def write_package(
    root: Path,
    artifact_bytes: bytes = b"synthetic model weights",
    **identity,
) -> Path:
    artifact = root / "components" / "segment" / "checkpoint.bin"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(artifact_bytes)
    payload = package_payload(artifact_bytes, **identity)
    (root / "model.json").write_text(json.dumps(payload), encoding="utf-8")
    return root


def registry(tmp_path: Path, **kwargs) -> LocalModelRegistry:
    return LocalModelRegistry(tmp_path / "app-data", clock=lambda: NOW, **kwargs)


def test_inspect_native_package_reports_exact_selected_artifacts_and_ignored_trees(tmp_path):
    source = write_package(tmp_path / "source")
    (source / "nnUNet_raw").mkdir()
    (source / "nnUNet_preprocessed").mkdir()
    (source / "notes.txt").write_text("not selected", encoding="utf-8")

    inspection = registry(tmp_path).inspect_import(source)

    assert inspection.installable
    assert inspection.package_id == "generic_segmentation"
    assert inspection.model_version == "1.0"
    assert inspection.required_bytes == len(b"synthetic model weights")
    assert [item.relative_path for item in inspection.artifacts] == [
        "components/segment/checkpoint.bin"
    ]
    assert inspection.ignored_top_level_entries == (
        "nnUNet_preprocessed", "nnUNet_raw", "notes.txt"
    )


def test_package_draft_is_visible_but_not_installable(tmp_path):
    source = tmp_path / "draft"
    source.mkdir()
    shutil.copy2(
        ROOT / "docs" / "ai" / "examples" / "trachea.package-draft.json",
        source / "model.json",
    )
    inspection = registry(tmp_path).inspect_import(source)
    assert inspection.package_id == "trachea"
    assert not inspection.installable
    assert not inspection.cataloguable
    assert {problem.code for problem in inspection.problems} == {"artifact_unresolved"}
    assert "package_unresolved" in {warning.code for warning in inspection.warnings}


def test_donor_schema_11_nnunet_folder_is_catalogued_as_a_safe_disabled_draft(tmp_path):
    source = tmp_path / "legacy"
    trainer = (
        source / "nnUNet_results" / "Dataset001_Trachea"
        / "nnUNetTrainer__nnUNetPlans__3d_fullres"
    )
    fold = trainer / "fold_0"
    fold.mkdir(parents=True)
    (fold / "checkpoint_best.pth").write_bytes(b"legacy checkpoint")
    (trainer / "plans.json").write_text('{"plans_name":"nnUNetPlans"}', encoding="utf-8")
    (trainer / "dataset.json").write_text(json.dumps({
        "channel_names": {"0": "CT"},
        "labels": {"background": 0, "Trachea": 1},
    }), encoding="utf-8")
    (source / "nnUNet_raw").mkdir()
    (source / "nnUNet_raw" / "patient.nii.gz").write_bytes(b"do not copy")
    legacy_manifest = {
        "schema_version": "1.1",
        "model_id": "trachea",
        "display_name": "Trachea Segmentation",
        "version": "1.0",
        "task": "Trachea segmentation",
        "scientific_registry": {
            "developer": "Example Researcher",
            "intended_purpose": "Research segmentation only.",
        },
        "pipeline": {"stages": [{
            "stage_id": "trachea_segmentation",
            "dataset": "1",
            "configuration": "3d_fullres",
            "fold": "0",
            "checkpoint": "checkpoint_best.pth",
        }]},
    }
    (source / "model.json").write_text(json.dumps(legacy_manifest), encoding="utf-8")
    service = registry(tmp_path)

    inspection = service.inspect_import(source)

    assert inspection.cataloguable
    assert not inspection.installable
    assert inspection.package_id == "trachea"
    assert {item.role for item in inspection.artifacts} == {
        "checkpoint", "plans", "dataset_metadata"
    }
    assert inspection.ignored_top_level_entries == ("nnUNet_raw",)
    assert "legacy_manifest_migrated" in {warning.code for warning in inspection.warnings}
    entry = service.install(source)
    assert entry.state is InstallationState.DRAFT
    assert entry.integrity is IntegrityState.VERIFIED
    assert not entry.enabled
    assert not (entry.managed_path / "nnUNet_raw").exists()
    managed = json.loads((entry.managed_path / "model.json").read_text(encoding="utf-8"))
    assert managed["kind"] == "package_draft"
    assert managed["schema_version"] == "2.0"
    preserved = json.loads(
        (entry.managed_path / "_import" / "source-model.json").read_text(encoding="utf-8")
    )
    assert preserved["schema_version"] == "1.1"
    with pytest.raises(RegistryError):
        service.set_enabled(entry.install_id, True)


def test_l3_donor_ignores_imported_source_mirrors_and_persists_two_stages(tmp_path):
    source = tmp_path / "legacy-l3"
    shutil.copytree(ROOT / "tests" / "fixtures" / "ai" / "legacy_l3_duplicate", source)
    service = registry(tmp_path)

    inspection = service.inspect_import(source)

    assert inspection.cataloguable
    assert not inspection.installable
    assert len(inspection.artifacts) == 6
    assert [component.component_id for component in inspection.record.components] == [
        "lumbar_localization",
        "body_composition",
    ]
    assert [component.inputs[0].spatial_dimensions for component in inspection.record.components] == [3, 2]
    ignored = next(
        warning for warning in inspection.warnings
        if warning.code == "legacy_imported_source_ignored"
    )
    assert "ImportedSource" in ignored.message
    assert not inspection.problems

    entry = service.install(source)
    reopened = registry(tmp_path)
    persisted = reopened.load_record(entry.install_id)
    assert entry.state is InstallationState.DRAFT
    assert len(reopened.list_entries()) == 1
    assert [item.component_id for item in persisted.components] == [
        "lumbar_localization",
        "body_composition",
    ]


def test_genuine_legacy_ambiguity_lists_competing_checkpoint_paths(tmp_path):
    source = tmp_path / "legacy-l3"
    shutil.copytree(ROOT / "tests" / "fixtures" / "ai" / "legacy_l3_duplicate", source)
    original = source / "nnUNet_results" / "Dataset002_LumbarVertebrae"
    competing = source / "nnUNet_results" / "alternate" / "Dataset002_LumbarVertebrae"
    shutil.copytree(original, competing)

    inspection = registry(tmp_path).inspect_import(source)

    problem = next(item for item in inspection.problems if item.code == "legacy_stage_ambiguous")
    assert "Competing paths:" in problem.message
    assert "Dataset002_LumbarVertebrae" in problem.message
    assert "alternate" in problem.message


def test_donor_migration_does_not_substitute_another_checkpoint(tmp_path):
    source = tmp_path / "legacy"
    trainer = (
        source / "nnUNet_results" / "Dataset001_Trachea"
        / "nnUNetTrainer__nnUNetPlans__3d_fullres"
    )
    fold = trainer / "fold_0"
    fold.mkdir(parents=True)
    (fold / "checkpoint_final.pth").write_bytes(b"different checkpoint")
    (trainer / "plans.json").write_text("{}", encoding="utf-8")
    (trainer / "dataset.json").write_text(json.dumps({
        "channel_names": {"0": "CT"}, "labels": {"background": 0, "target": 1}
    }), encoding="utf-8")
    (source / "model.json").write_text(json.dumps({
        "schema_version": "1.1", "model_id": "trachea", "version": "1.0",
        "pipeline": {"stages": [{
            "stage_id": "segment", "dataset": "1", "configuration": "3d_fullres",
            "fold": "0", "checkpoint": "checkpoint_best.pth",
        }]},
    }), encoding="utf-8")
    inspection = registry(tmp_path).inspect_import(source)
    assert not inspection.cataloguable
    assert "legacy_stage_missing" in {problem.code for problem in inspection.problems}


def test_invalid_manifest_is_reported_without_creating_an_installation(tmp_path):
    source = tmp_path / "bad"
    source.mkdir()
    (source / "model.json").write_text('{"kind":"package"}', encoding="utf-8")
    service = registry(tmp_path)
    inspection = service.inspect_import(source)
    assert not inspection.installable
    assert inspection.problems
    with pytest.raises(RegistryError):
        service.install(source)
    assert service.list_entries() == ()


def test_inspection_rejects_digest_size_limits_and_missing_files(tmp_path):
    source = write_package(tmp_path / "source", b"12345")
    service = registry(tmp_path, max_artifact_bytes=4)
    inspection = service.inspect_import(source)
    assert "artifact_too_large" in {problem.code for problem in inspection.problems}

    payload = json.loads((source / "model.json").read_text(encoding="utf-8"))
    payload["components"][0]["artifacts"][0]["size_bytes"] = 99
    (source / "model.json").write_text(json.dumps(payload), encoding="utf-8")
    inspection = registry(tmp_path / "second").inspect_import(source)
    assert "artifact_size_mismatch" in {problem.code for problem in inspection.problems}

    (source / "components" / "segment" / "checkpoint.bin").unlink()
    inspection = registry(tmp_path / "third").inspect_import(source)
    assert "artifact_missing" in {problem.code for problem in inspection.problems}


@pytest.mark.parametrize("path", ["model.json", "_import/evidence.json"])
def test_registry_internal_paths_are_reserved_for_managed_metadata(tmp_path, path):
    source = write_package(tmp_path / "source")
    payload = json.loads((source / "model.json").read_text(encoding="utf-8"))
    payload["components"][0]["artifacts"][0]["path"] = path
    (source / "model.json").write_text(json.dumps(payload), encoding="utf-8")
    inspection = registry(tmp_path).inspect_import(source)
    assert "reserved_artifact_path" in {problem.code for problem in inspection.problems}


def test_missing_license_is_a_warning_not_a_silent_trust_grant(tmp_path):
    source = write_package(tmp_path / "source")
    payload = json.loads((source / "model.json").read_text(encoding="utf-8"))
    payload["publisher_card"]["license"] = None
    (source / "model.json").write_text(json.dumps(payload), encoding="utf-8")
    inspection = registry(tmp_path).inspect_import(source)
    assert inspection.installable
    assert {warning.code for warning in inspection.warnings} == {"license_undocumented"}


def test_unknown_adapter_is_cataloguable_but_runtime_remains_unconfigured(tmp_path):
    source = write_package(tmp_path / "source", adapter_id="org.example.backend")
    service = registry(tmp_path)
    inspection = service.inspect_import(source)
    assert inspection.installable
    assert {warning.code for warning in inspection.warnings} == {
        "runtime_adapter_unavailable"
    }
    entry = service.install(source)
    assert entry.runtime is RuntimeState.UNCONFIGURED
    assert not entry.usable_by_runtime


def test_install_copies_only_declared_files_and_persists_after_restart(tmp_path):
    source = write_package(tmp_path / "source")
    (source / "nnUNet_raw").mkdir()
    (source / "nnUNet_raw" / "patient.nii.gz").write_bytes(b"must not copy")
    events = []
    service = registry(tmp_path)
    service.subscribe(events.append)

    entry = service.install(source)

    assert entry.enabled
    assert entry.integrity is IntegrityState.VERIFIED
    assert entry.state is InstallationState.INSTALLED
    assert (entry.managed_path / "model.json").is_file()
    assert (entry.managed_path / "components" / "segment" / "checkpoint.bin").is_file()
    assert (entry.managed_path / "_import" / "evidence.json").is_file()
    assert (entry.managed_path / "_import" / "source-model.json").read_bytes() == (
        source / "model.json"
    ).read_bytes()
    assert not (entry.managed_path / "nnUNet_raw").exists()
    assert events[-1].kind == "installed"

    reopened = registry(tmp_path)
    assert reopened.list_entries() == (entry,)
    summary = reopened.diagnostic_summary()
    assert summary["installation_count"] == 1
    assert summary["installations"][0]["package_id"] == "generic_segmentation"


def test_load_record_reads_only_managed_metadata_and_records_manifest_tampering(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    loaded = service.load_record(entry.install_id)
    assert loaded.package_id == entry.package_id
    assert loaded.components[0].adapter.adapter_id == "nnunet.v2"

    events = []
    service.subscribe(events.append)
    (entry.managed_path / "model.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RegistryError) as caught:
        service.load_record(entry.install_id)
    assert caught.value.code == "manifest_changed"
    changed = service.get_entry(entry.install_id)
    assert changed.integrity is IntegrityState.CHANGED
    assert not changed.enabled
    assert [event.kind for event in events] == ["integrity_changed"]

    with pytest.raises(RegistryError):
        service.load_record(entry.install_id)
    assert [event.kind for event in events] == ["integrity_changed"]


def test_same_identity_and_digest_is_idempotent_but_changed_bytes_conflict(tmp_path):
    service = registry(tmp_path)
    first_source = write_package(tmp_path / "first", b"one")
    first = service.install(first_source)
    assert service.install(first_source).install_id == first.install_id

    second_source = write_package(tmp_path / "second", b"two")
    with pytest.raises(RegistryError) as caught:
        service.install(second_source)
    assert caught.value.code == "package_version_conflict"
    assert service.list_entries() == (first,)


def test_same_package_with_distinct_version_installs_side_by_side(tmp_path):
    service = registry(tmp_path)
    first = service.install(write_package(tmp_path / "v1", b"one", version="1.0"))
    second = service.install(write_package(tmp_path / "v2", b"two", version="2.0"))
    assert first.install_id != second.install_id
    assert {entry.model_version for entry in service.list_entries()} == {"1.0", "2.0"}


def test_enable_disable_and_profile_default_are_explicit(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    service.set_default("profile-one", entry.install_id)
    assert service.default_install_id("profile-one", entry.package_id) == entry.install_id

    disabled = service.set_enabled(entry.install_id, False)
    assert not disabled.enabled
    assert service.default_install_id("profile-one", entry.package_id) is None
    with pytest.raises(RegistryError, match="disabled"):
        service.set_default("profile-one", entry.install_id)
    assert service.set_enabled(entry.install_id, True).enabled


def test_integrity_change_disables_entry_clears_default_and_blocks_resolution(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    service.set_default("profile-one", entry.install_id)
    managed_artifact = service.resolve_artifact(entry.install_id, "segment.checkpoint")
    managed_artifact.write_bytes(b"changed")

    checked = service.verify_integrity(entry.install_id)
    assert checked.integrity is IntegrityState.CHANGED
    assert not checked.enabled
    assert service.default_install_id("profile-one", entry.package_id) is None
    with pytest.raises(RegistryError) as caught:
        service.resolve_artifact(entry.install_id, "segment.checkpoint")
    assert caught.value.code == "artifact_changed"


def test_missing_managed_directory_is_recorded_and_disabled(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    shutil.rmtree(entry.managed_path)
    checked = service.verify_integrity(entry.install_id)
    assert checked.state is InstallationState.MISSING
    assert checked.integrity is IntegrityState.MISSING_ARTIFACT
    assert not checked.enabled

    second = service.install(write_package(tmp_path / "source-v2", version="2.0"))
    service.set_default("profile-one", second.install_id)
    service.resolve_artifact(second.install_id, "segment.checkpoint").unlink()
    with pytest.raises(RegistryError) as caught:
        service.resolve_artifact(second.install_id, "segment.checkpoint")
    assert caught.value.code == "artifact_missing"
    missing = service.get_entry(second.install_id)
    assert missing.state is InstallationState.MISSING
    assert missing.integrity is IntegrityState.MISSING_ARTIFACT
    assert not missing.enabled
    assert service.default_install_id("profile-one", second.package_id) is None


def test_remove_moves_only_managed_package_to_recoverable_trash(tmp_path):
    source = write_package(tmp_path / "source")
    service = registry(tmp_path)
    entry = service.install(source)
    trash_path = service.remove(entry.install_id)
    assert source.exists()
    assert (source / "model.json").exists()
    assert not entry.managed_path.exists()
    assert (trash_path / "model.json").exists()
    assert service.list_entries() == ()


def test_remove_refuses_defaults_and_active_job_pins(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    service.set_default("profile-one", entry.install_id)
    with pytest.raises(RegistryError) as caught:
        service.remove(entry.install_id)
    assert caught.value.code == "installation_is_default"

    pinned = registry(tmp_path / "pinned", active_pin_checker=lambda _install_id: True)
    pinned_entry = pinned.install(write_package(tmp_path / "pinned-source"))
    with pytest.raises(RegistryError) as caught:
        pinned.remove(pinned_entry.install_id)
    assert caught.value.code == "installation_pinned"


def test_cancelled_import_quarantines_partial_staging_and_registers_nothing(tmp_path):
    service = registry(tmp_path)
    source = write_package(tmp_path / "source")
    with pytest.raises(RegistryError) as caught:
        service.install(source, cancel_requested=lambda: True)
    assert caught.value.code == "import_cancelled"
    assert service.list_entries() == ()
    assert list(service.staging_root.iterdir()) == []
    assert len(list(service.trash_root.iterdir())) == 1


def test_recovery_registers_verified_final_directory_left_before_db_commit(tmp_path):
    service = registry(tmp_path)
    source = write_package(tmp_path / "source")
    inspection = service.inspect_import(source)
    operation_id = str(uuid4())
    install_id = str(uuid4())
    final_relpath = f"packages/{install_id}"
    trash_relpath = f"trash/{operation_id}"
    service.store.reserve_operation(
        operation_id=operation_id,
        operation_kind="install",
        install_id=install_id,
        package_id=inspection.package_id,
        model_version=inspection.model_version,
        package_sha256=inspection.package_sha256,
        stage_relpath=f"staging/{operation_id}",
        final_relpath=final_relpath,
        trash_relpath=trash_relpath,
        timestamp="2026-09-12T03:04:05Z",
    )
    shutil.copytree(source, service.root / final_relpath)

    actions = service.recover()

    assert actions[0].action == "registered"
    recovered = service.get_entry(install_id)
    assert recovered.integrity is IntegrityState.VERIFIED


def test_recovery_never_registers_partial_staging(tmp_path):
    service = registry(tmp_path)
    operation_id = str(uuid4())
    install_id = str(uuid4())
    stage_relpath = f"staging/{operation_id}"
    trash_relpath = f"trash/{operation_id}"
    service.store.reserve_operation(
        operation_id=operation_id,
        operation_kind="install",
        install_id=install_id,
        package_id="incomplete",
        model_version="1.0",
        package_sha256="a" * 64,
        stage_relpath=stage_relpath,
        final_relpath=f"packages/{install_id}",
        trash_relpath=trash_relpath,
        timestamp="2026-09-12T03:04:05Z",
    )
    partial = service.root / stage_relpath
    partial.mkdir()
    (partial / "partial.bin").write_bytes(b"partial")

    actions = service.recover()

    assert actions[0].action == "quarantined"
    assert not partial.exists()
    assert (service.root / trash_relpath / "partial.bin").exists()
    assert service.list_entries() == ()


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="symlink unavailable")
def test_selected_symlink_artifact_is_rejected(tmp_path):
    source = write_package(tmp_path / "source")
    artifact = source / "components" / "segment" / "checkpoint.bin"
    target = tmp_path / "outside.bin"
    target.write_bytes(artifact.read_bytes())
    artifact.unlink()
    try:
        artifact.symlink_to(target)
    except OSError as error:
        pytest.skip(f"symlink creation unavailable: {error}")
    inspection = registry(tmp_path).inspect_import(source)
    assert "unsafe_source_link" in {problem.code for problem in inspection.problems}


def test_registry_database_stores_references_not_model_bytes(tmp_path):
    marker = b"UNIQUE_MODEL_BYTES_4932"
    service = registry(tmp_path)
    service.install(write_package(tmp_path / "source", marker))
    database_bytes = (service.root / "registry.sqlite3").read_bytes()
    assert marker not in database_bytes
    with sqlite3.connect(service.root / "registry.sqlite3") as connection:
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {
        "installations", "artifact_references", "operation_journal",
        "profile_defaults", "trust_decisions",
    } <= tables


def test_registry_import_boundary_loads_no_qt_or_ml_frameworks(tmp_path):
    code = (
        "import sys; from pathlib import Path; "
        "from piriview.ai.registry import LocalModelRegistry; "
        f"LocalModelRegistry(Path({str(tmp_path)!r})); "
        "print(','.join(sorted(set(sys.modules) & "
        "{'PySide6','vtk','torch','monai','nnunetv2'})))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code], check=True, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert completed.stdout.strip() == ""
