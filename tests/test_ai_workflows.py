"""Durable typed workflow configuration for AI-04."""

from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from piriview.ai.contracts import ContractError, PortKind, WorkflowRevision, decode_record
from piriview.ai.workflows import LocalWorkflowRegistry, SelectedInput, WorkflowError

from test_ai_registry import ROOT, registry


def installed_l3(tmp_path):
    source = tmp_path / "legacy-l3"
    shutil.copytree(ROOT / "tests" / "fixtures" / "ai" / "legacy_l3_duplicate", source)
    models = registry(tmp_path)
    models.install(source)
    return models


def workflow_registry(tmp_path, models=None):
    models = models or installed_l3(tmp_path)
    return LocalWorkflowRegistry(models.root.parent, models)


def test_import_pins_packages_and_immutable_revision_persists_after_restart(tmp_path):
    models = installed_l3(tmp_path)
    workflows = workflow_registry(tmp_path, models)

    entry = workflows.import_file(ROOT / "docs" / "ai" / "examples" / "l3.workflow.json")
    stored = workflows.load(entry.workflow_id, entry.revision)

    assert entry.revision == 1
    assert entry.package_versions == ("l3_body_composition@1.0",)
    assert all(
        node.component.package_sha256 is not None
        for node in stored.nodes
        if node.component is not None
    )
    reopened_models = registry(tmp_path)
    reopened = LocalWorkflowRegistry(reopened_models.root.parent, reopened_models)
    assert reopened.list_entries() == (entry,)
    assert reopened.load(entry.workflow_id, 1).to_dict() == stored.to_dict()


def test_duplicate_configure_creates_l4_child_without_mutating_l3(tmp_path):
    workflows = workflow_registry(tmp_path)
    first = workflows.import_file(ROOT / "docs" / "ai" / "examples" / "l3.workflow.json")

    second = workflows.duplicate(
        first.workflow_id,
        first.revision,
        display_name="L4 body composition (research variant)",
        parameter_values={
            "target_label": "L4",
            "slice_rule": "extent_midpoint_nearest_even",
        },
    )

    assert second.revision == 2
    assert second.parent_revision == 1
    assert workflows.load(first.workflow_id, 1).parameters["target_label"].value == "L3"
    configured = workflows.load(second.workflow_id, 2)
    assert configured.parameters["target_label"].value == "L4"
    assert configured.parameters["slice_rule"].value == "extent_midpoint_nearest_even"
    assert all(
        node.component.package_sha256 is not None
        for node in configured.nodes
        if node.component is not None
    )


def test_same_revision_is_idempotent_but_different_content_conflicts(tmp_path):
    workflows = workflow_registry(tmp_path)
    path = ROOT / "docs" / "ai" / "examples" / "l3.workflow.json"
    first = workflows.import_file(path)
    assert workflows.import_file(path) == first
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["display_name"] = "Conflicting title"
    changed = WorkflowRevision.from_dict(payload)
    with pytest.raises(WorkflowError) as caught:
        workflows.register(changed)
    assert caught.value.code == "workflow_revision_conflict"


def test_export_round_trips_canonical_pinned_workflow(tmp_path):
    workflows = workflow_registry(tmp_path)
    entry = workflows.import_file(ROOT / "docs" / "ai" / "examples" / "l3.workflow.json")
    exported = workflows.export_file(entry.workflow_id, entry.revision, tmp_path / "export.json")
    assert decode_record(exported.read_bytes()).to_dict() == workflows.load(
        entry.workflow_id, entry.revision
    ).to_dict()
    with pytest.raises(WorkflowError) as caught:
        workflows.export_file(entry.workflow_id, entry.revision, exported)
    assert caught.value.code == "workflow_export_exists"


def test_selected_input_compatibility_is_typed_and_nonexecuting(tmp_path):
    workflows = workflow_registry(tmp_path)
    entry = workflows.import_file(ROOT / "docs" / "ai" / "examples" / "l3.workflow.json")

    compatible = workflows.compatibility(
        entry.workflow_id,
        entry.revision,
        SelectedInput(
            "View 1: abdominal CT",
            PortKind.IMAGE,
            3,
            "ct_attenuation",
            "HU",
            True,
        ),
    )
    wrong_kind = workflows.compatibility(
        entry.workflow_id,
        entry.revision,
        SelectedInput("View 1: segmentation", PortKind.LABELMAP, 3, geometry_reviewed=True),
    )

    assert compatible.compatible
    assert "Compatible" in compatible.message
    assert not wrong_kind.compatible
    assert "expects image 3D" in wrong_kind.message


def test_invalid_parameter_bounds_and_unsupported_slice_rule_are_rejected():
    payload = json.loads(
        (ROOT / "docs" / "ai" / "examples" / "l3.workflow.json").read_text(encoding="utf-8")
    )
    payload["parameters"]["target_label"] = {
        "type": "integer",
        "value": 5,
        "minimum": 0,
        "maximum": 4,
    }
    with pytest.raises(ContractError, match="above its maximum"):
        WorkflowRevision.from_dict(payload)

    payload = json.loads(
        (ROOT / "docs" / "ai" / "examples" / "l3.workflow.json").read_text(encoding="utf-8")
    )
    payload["parameters"]["slice_rule"]["choices"].append("publisher_python")
    payload["parameters"]["slice_rule"]["value"] = "publisher_python"
    with pytest.raises(ContractError, match="not supported"):
        WorkflowRevision.from_dict(payload)


def test_missing_exact_package_and_invalid_port_connection_are_rejected(tmp_path):
    models = installed_l3(tmp_path)
    workflows = workflow_registry(tmp_path, models)
    payload = json.loads(
        (ROOT / "docs" / "ai" / "examples" / "l3.workflow.json").read_text(encoding="utf-8")
    )
    payload["nodes"][0]["component"]["model_version"] = "9.9"
    with pytest.raises(WorkflowError) as caught:
        workflows.register(WorkflowRevision.from_dict(payload))
    assert caught.value.code == "workflow_package_missing"

    payload = json.loads(
        (ROOT / "docs" / "ai" / "examples" / "l3.workflow.json").read_text(encoding="utf-8")
    )
    payload["edges"][3]["from"] = "localize.labels"
    with pytest.raises(WorkflowError, match="incompatible"):
        workflows.register(WorkflowRevision.from_dict(payload))


def test_storage_api_rejects_path_like_workflow_ids(tmp_path):
    workflows = workflow_registry(tmp_path)

    for workflow_id in (".", "..", "nested/workflow", "-leading"):
        with pytest.raises(WorkflowError) as caught:
            workflows.load(workflow_id, 1)
        assert caught.value.code == "workflow_id_invalid"
