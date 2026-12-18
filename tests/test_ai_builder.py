"""AI-04A portable authoring, immutable versions and generic workflow tests."""

import json
from pathlib import Path

import pytest

from piriview.ai.builder import ModelPackageBuilder, derive_package, single_component_workflow, validate_package
from piriview.ai.contracts import ContractError, decode_record, record_digest
from piriview.ai.registry import RegistryError
from piriview.ai.workflows import LocalWorkflowRegistry
from test_ai_registry import registry, write_package


def test_roundtrip_exports_only_declared_artifacts_and_preserves_source(tmp_path):
    service = registry(tmp_path)
    source = write_package(tmp_path / "source")
    (source / "private.txt").write_text("private import evidence")
    (source / "nnUNet_raw").mkdir()
    (source / "nnUNet_raw" / "patient.txt").write_text("not portable")
    record = validate_package((source / "model.json").read_bytes())
    destination = ModelPackageBuilder(service).export_folder(
        record, source, tmp_path / "portable", privacy_license_reviewed=True,
    )
    assert not (destination / "private.txt").exists()
    assert not (destination / "nnUNet_raw").exists()
    assert (source / "private.txt").exists()
    entry = service.install(destination)
    assert record_digest(service.load_record(entry.install_id)) == record_digest(record)


def test_derived_metadata_requires_new_version_and_preserves_workflow_pin(tmp_path):
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    original = service.load_record(entry.install_id)
    workflows = LocalWorkflowRegistry(service.root.parent, service)
    workflow = single_component_workflow(original, workflow_id="generic", display_name="Generic")
    workflows.register(workflow)
    payload = original.to_dict()
    payload["publisher_card"]["limitations"] = "New documented limitation"
    with pytest.raises(RegistryError, match="new model version"):
        derive_package(original, payload)
    payload["model_version"] = "1.1"
    child = derive_package(original, payload)
    assert child.lineage["parent_package"]["sha256"] == record_digest(original)
    assert service.load_record(entry.install_id) == original
    assert workflows.load("generic", 1).nodes[0].component.package_sha256 == record_digest(original)


@pytest.mark.parametrize("key", ["runner", "command", "shell", "argv", "script"])
def test_builder_rejects_executable_settings(tmp_path, key):
    payload = json.loads((write_package(tmp_path / "source") / "model.json").read_text())
    payload["components"][0]["adapter"]["settings"] = {key: "never execute"}
    with pytest.raises(RegistryError, match="commands"):
        validate_package(payload)


def test_multistage_workflow_requires_explicit_graph(tmp_path):
    service = registry(tmp_path)
    source = Path(__file__).parent / "fixtures/ai/legacy_l3_duplicate"
    entry = service.install(source)
    with pytest.raises(RegistryError, match="Multistage"):
        single_component_workflow(service.load_record(entry.install_id), workflow_id="not_guessed", display_name="No guessing")


@pytest.mark.parametrize("failure", ["review", "exists", "hash", "cancel", "inside"])
def test_export_failures_preserve_existing_data_and_remove_stage(tmp_path, failure):
    service = registry(tmp_path)
    source = write_package(tmp_path / "source")
    record = validate_package((source / "model.json").read_bytes())
    target = tmp_path / "portable"
    if failure == "exists":
        target.mkdir()
        (target / "keep.txt").write_text("keep")
    if failure == "hash":
        (source / record.components[0].artifacts[0].path).write_bytes(b"changed")
    if failure == "inside":
        target = source / "portable"
    with pytest.raises((RegistryError, OSError)):
        ModelPackageBuilder(service).export_folder(
            record, source, target, privacy_license_reviewed=failure != "review",
            cancel_requested=lambda: failure == "cancel",
        )
    assert not list(tmp_path.glob(".piriview-package-*"))
    if failure == "exists":
        assert (target / "keep.txt").read_text() == "keep"
    else:
        assert not target.exists()


def test_single_stage_non_anatomy_classification_is_generic(tmp_path):
    payload = json.loads((write_package(tmp_path / "source") / "model.json").read_text())
    payload["components"][0]["task"] = "classification"
    payload["components"][0]["outputs"] = [{"name": "category", "kind": "category", "required": True,
                                            "spatial_dimensions": None, "classes": ["one", "two"]}]
    workflow = single_component_workflow(validate_package(payload), workflow_id="categories", display_name="Categories")
    assert workflow.outputs[0].source == "model.category"
    assert workflow.outputs[0].spatial_dimensions is None


def test_builder_form_roundtrip_preserves_structured_scientific_claims(tmp_path):
    from PySide6.QtWidgets import QApplication
    from piriview.ui.ai_builder import ModelPackageBuilderDialog
    app = QApplication.instance() or QApplication([])
    service = registry(tmp_path)
    entry = service.install(write_package(tmp_path / "source"))
    original = service.load_record(entry.install_id)
    dialog = ModelPackageBuilderDialog(service, install_id=entry.install_id)
    assert record_digest(dialog.record()) == record_digest(original)
    dialog.fields["model_version"].setText("2.0")
    dialog.fields["limitations"].setPlainText("Research only")
    assert dialog.record().publisher_card.details["limitations"] == "Research only"
    assert dialog.record().lineage["parent_package"]["model_version"] == "1.0"
    dialog.close()


def test_explicit_artifact_hashing_does_not_guess_metadata(tmp_path):
    service = registry(tmp_path)
    source = write_package(tmp_path / "source")
    payload = json.loads((source / "model.json").read_text())
    payload["kind"] = "package_draft"
    payload["unresolved"] = ["Qualification remains required."]
    artifact = payload["components"][0]["artifacts"][0]
    artifact["sha256"] = artifact["size_bytes"] = None
    record = ModelPackageBuilder(service).fingerprint_declared_files(validate_package(payload), source)
    assert record.components[0].artifacts[0].resolved
    assert record.unresolved == ("Qualification remains required.",)
