from __future__ import annotations

from dataclasses import FrozenInstanceError
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from piriview.ai.contracts import (
    ArtifactSpec, ContractError, DatasetSnapshot, EvaluationRecord, ModelComponent,
    Initialization, InitializationMode, MigrationRequiredError, ModelPackage,
    PackageDraft, RunRequest, RunResult, RunStatus, RuntimeAdapter,
    SplitAssignment, TargetRecord, WorkflowRevision, decode_record,
    TrainingExperiment, encode_record, record_digest, strict_json_loads,
    validate_workflow,
)


ROOT = Path(__file__).parents[1]
EXAMPLES = ROOT / "docs" / "ai" / "examples"
SHA_A = "a" * 64
SHA_B = "b" * 64
NOW = "2026-09-12T01:02:03Z"
USER = {"user_id": "user-1", "username": "Researcher", "recorded_at": NOW, "origin": "local"}


def load_example(name: str):
    return decode_record((EXAMPLES / name).read_bytes())


def resolved_package() -> ModelPackage:
    payload = json.loads((EXAMPLES / "l3.package-draft.json").read_text(encoding="utf-8"))
    payload["kind"] = "package"
    payload.pop("unresolved")
    for component in payload["components"]:
        component["adapter"]["qualified_runtime_profile"] = "nnunet-v2-cpu-verified"
        for index, artifact in enumerate(component["artifacts"]):
            fixture_bytes = f"{component['component_id']}:{index}".encode()
            artifact["path"] = f"components/{component['component_id']}/{index}.bin"
            artifact["size_bytes"] = len(fixture_bytes)
            artifact["sha256"] = hashlib.sha256(fixture_bytes).hexdigest()
    return ModelPackage.from_dict(payload)


def run_payload() -> dict:
    return {
        "format": "piriview.ai", "schema_version": "2.0", "kind": "run_request",
        "required_features": [], "extensions": {},
        "run_id": "12345678-1234-4234-8234-123456789abc", "submitted_at": NOW,
        "initiated_by": dict(USER),
        "session": {
            "session_id": "22345678-1234-4234-8234-123456789abc",
            "workspace_id": "32345678-1234-4234-8234-123456789abc",
            "project_id": "project:one", "owner_revisions": {"segmentation": 3},
        },
        "workflow": {"workflow_id": "lumbar_body_composition", "revision": 1, "sha256": SHA_A},
        "package_digests": {"l3_body_composition": SHA_B},
        "runtime": {
            "adapter_id": "nnunet.v2", "adapter_version": "1.0", "framework": "nnunetv2",
            "framework_version": "2.6", "device": "cpu", "profile_id": "verified-cpu",
            "fingerprint_sha256": SHA_A, "probed_at": NOW,
        },
        "inputs": [{
            "port": "image", "source_id": "owner:image", "content_sha256": SHA_A,
            "geometry_sha256": SHA_B, "quantity": "ct_attenuation", "unit": "HU",
            "coverage": "whole_input",
        }],
        "parameters": {"target_label": "L3"},
    }


def dataset_payload() -> dict:
    target = {
        "reference_id": "target-a", "annotation_revision": 1, "role": "reference",
        "completeness": "complete_positive", "coverage": "whole_declared_task_input",
    }
    return {
        "format": "piriview.ai", "schema_version": "2.0", "kind": "dataset_snapshot",
        "required_features": [], "extensions": {}, "dataset_id": "training-set",
        "revision": 1, "created_at": NOW, "created_by": dict(USER), "content_sha256": SHA_A,
        "metadata": {"task": "segmentation"},
        "cases": [
            {"case_id": "case-a", "patient_group_id": "group-a", "inputs": {"image": {"reference_id": "image-a", "sha256": SHA_A}}, "targets": {"labels": target}},
            {"case_id": "case-b", "patient_group_id": "group-b", "inputs": {"image": {"reference_id": "image-b", "sha256": SHA_B}}, "targets": {"labels": {**target, "reference_id": "target-b"}}},
        ],
        "split": {"train_groups": ["group-a"], "validation_groups": ["group-b"], "test_groups": []},
    }


def evaluation_payload() -> dict:
    return {
        "format": "piriview.ai", "schema_version": "2.0", "kind": "evaluation",
        "required_features": [], "extensions": {},
        "evaluation_id": "42345678-1234-4234-8234-123456789abc", "evaluated_at": NOW,
        "experiment_sha256": SHA_A, "package_sha256": SHA_B, "dataset_sha256": SHA_A,
        "cases": [
            {"case_id": "case-a", "status": "succeeded", "metrics": {"dice": 0.91}, "reason": None},
            {"case_id": "case-b", "status": "failed", "metrics": {}, "reason": "adapter_error"},
        ],
        "aggregate_metrics": {"dice_mean": 0.91},
    }


def experiment_payload() -> dict:
    return {
        "format": "piriview.ai", "schema_version": "2.0", "kind": "training_experiment",
        "required_features": [], "extensions": {},
        "experiment_id": "52345678-1234-4234-8234-123456789abc",
        "created_at": NOW, "created_by": dict(USER),
        "dataset_sha256": SHA_A, "split_sha256": SHA_B,
        "recipe_sha256": SHA_A, "runtime_sha256": SHA_B,
        "initialization": {"mode": "pretrained", "parent_package_sha256": SHA_A, "checkpoint_sha256": None},
        "parameters": {"epochs": 100, "learning_rate": 0.001},
    }


def test_ai00_examples_are_accepted_by_ai01_and_round_trip_canonically():
    for name, expected in [
        ("l3.package-draft.json", PackageDraft), ("trachea.package-draft.json", PackageDraft),
        ("l3.workflow.json", WorkflowRevision), ("l4.workflow.json", WorkflowRevision),
    ]:
        record = load_example(name)
        assert isinstance(record, expected)
        assert decode_record(encode_record(record)) == record


def test_multi_input_category_and_scalar_component_has_no_model_specific_branch():
    payload = json.loads((EXAMPLES / "multi-output.example.json").read_text(encoding="utf-8"))["component"]
    component = ModelComponent.from_dict(payload, "/component")
    assert [port.kind.value for port in component.inputs] == ["image", "labelmap"]
    assert [port.kind.value for port in component.outputs] == ["category", "scalar"]
    assert component.artifacts == ()


def test_l4_variant_changes_revision_and_parameter_without_changing_model_refs():
    l3 = load_example("l3.workflow.json")
    l4 = load_example("l4.workflow.json")
    assert (l3.revision, l4.revision, l4.parent_revision) == (1, 2, 1)
    assert l3.parameters["target_label"].value == "L3"
    assert l4.parameters["target_label"].value == "L4"
    assert [node.component for node in l3.nodes if node.component] == [node.component for node in l4.nodes if node.component]


@pytest.mark.parametrize("text,code", [
    ('{"a":1,"a":2}', "duplicate_key"),
    ('{"a":NaN}', "invalid_number"),
    ('{"a":Infinity}', "invalid_number"),
])
def test_strict_json_rejects_ambiguous_numbers_and_duplicate_keys(text, code):
    with pytest.raises(ContractError) as caught:
        strict_json_loads(text)
    assert caught.value.issues[0].code == code


def test_strict_json_enforces_depth_size_and_utf8_limits():
    deep = "{}"
    for _ in range(40):
        deep = '{"a":' + deep + "}"
    with pytest.raises(ContractError, match="nesting"):
        strict_json_loads(deep)
    with pytest.raises(ContractError, match="exceeds"):
        strict_json_loads('{"a":"' + "x" * (2 * 1024 * 1024) + '"}')
    with pytest.raises(ContractError, match="UTF-8"):
        strict_json_loads(b'{"a":"\xff"}')
    with pytest.raises(ContractError, match="Malformed"):
        strict_json_loads('{"a":')


@pytest.mark.parametrize("change", ["schema", "feature", "kind"])
def test_unknown_schema_required_feature_and_kind_fail_without_rewriting(change):
    payload = json.loads((EXAMPLES / "l3.workflow.json").read_text(encoding="utf-8"))
    if change == "schema":
        payload["schema_version"] = "3.0"
    elif change == "feature":
        payload["required_features"] = ["org.future.executor"]
    else:
        payload["kind"] = "future_record"
    with pytest.raises(ContractError):
        decode_record(json.dumps(payload))


def test_namespaced_extension_is_preserved_but_unknown_top_level_field_is_rejected():
    payload = json.loads((EXAMPLES / "l3.workflow.json").read_text(encoding="utf-8"))
    payload["extensions"] = {"org.example.note": {"enabled": True}}
    record = decode_record(json.dumps(payload))
    assert decode_record(encode_record(record)).extensions["org.example.note"]["enabled"] is True
    payload["mystery"] = 1
    with pytest.raises(ContractError, match="Unknown field"):
        decode_record(json.dumps(payload))


@pytest.mark.parametrize("path", ["../weights.bin", "/weights.bin", "C:/weights.bin", "a\\weights.bin", "a//weights.bin", "NUL/file.bin", "a./file.bin"])
def test_artifact_paths_are_portable_and_safe(path):
    with pytest.raises(ContractError):
        ArtifactSpec.from_dict({"artifact_id": "weights", "role": "checkpoint", "path": path, "size_bytes": 1, "sha256": SHA_A}, "/artifact")


def test_draft_and_installed_package_states_are_distinct():
    draft = load_example("l3.package-draft.json")
    assert draft.unresolved and not draft.components[0].artifacts[0].resolved
    installed = resolved_package()
    assert all(artifact.resolved for component in installed.components for artifact in component.artifacts)
    payload = installed.to_dict()
    payload["components"][0]["artifacts"][0]["sha256"] = None
    with pytest.raises(ContractError, match="resolved"):
        ModelPackage.from_dict(payload)


def test_installed_package_rejects_case_folded_path_collision_and_digest_tracks_edits():
    package = resolved_package()
    payload = package.to_dict()
    first, second = payload["components"][0]["artifacts"][:2]
    second["path"] = first["path"].upper()
    with pytest.raises(ContractError, match="collide"):
        ModelPackage.from_dict(payload)
    changed = package.to_dict()
    changed["display_name"] += " revised"
    assert record_digest(package) != record_digest(ModelPackage.from_dict(changed))


def test_float_and_boolean_label_or_size_fields_are_rejected():
    with pytest.raises(ContractError):
        ModelComponent.from_dict({
            "component_id": "bad", "task": "segmentation",
            "inputs": [{"name": "image", "kind": "image", "required": True, "spatial_dimensions": 3, "channels": [{"name": "CT", "quantity": "ct_attenuation", "unit": "HU"}]}],
            "outputs": [{"name": "labels", "kind": "labelmap", "required": True, "spatial_dimensions": 3, "labels": [{"value": 1.5, "name": "target"}]}],
            "adapter": {"id": "example.fake", "api_version": 1},
            "capabilities": {name: {"status": "unsupported", "reason": "test"} for name in ("infer", "train_from_scratch", "initialize_pretrained", "resume_checkpoint")},
        }, "/component")
    with pytest.raises(ContractError):
        ArtifactSpec.from_dict({"artifact_id": "weights", "role": "checkpoint", "path": "weights.bin", "size_bytes": True, "sha256": SHA_A}, "/artifact")


def test_typed_workflow_accepts_examples_and_rejects_cycles_and_port_mismatches():
    package = resolved_package()
    l3 = load_example("l3.workflow.json")
    validate_workflow(l3, {(package.package_id, package.model_version): package})
    payload = l3.to_dict()
    payload["edges"][0]["from"] = "segment.labels"
    with pytest.raises(ContractError, match="cycle"):
        WorkflowRevision.from_dict(payload)
    payload = l3.to_dict()
    payload["inputs"][0]["channels"][0]["unit"] = "unknown"
    incompatible = WorkflowRevision.from_dict(payload)
    with pytest.raises(ContractError, match="incompatible"):
        validate_workflow(incompatible, {(package.package_id, package.model_version): package})
    with pytest.raises(ContractError, match="unavailable"):
        validate_workflow(l3, {(package.package_id, "2.0"): package})


def test_run_request_pins_session_initiator_runtime_and_exact_inputs():
    request = RunRequest.from_dict(run_payload())
    assert request.initiated_by.username == "Researcher"
    assert request.session.owner_revisions["segmentation"] == 3
    assert request.runtime.fingerprint_sha256 == SHA_A
    for missing in ("initiated_by", "session", "runtime"):
        payload = run_payload()
        payload.pop(missing)
        with pytest.raises(ContractError):
            RunRequest.from_dict(payload)
    payload = run_payload()
    payload["initiated_by"]["recorded_at"] = "2026-09-12T03:02:03+02:00"
    with pytest.raises(ContractError, match="UTC"):
        RunRequest.from_dict(payload)


@pytest.mark.parametrize('profile_id', ['local:12345678123442348234123456789abc', 'local:MixedCase', 'verified-cpu', 'p' * 256])
def test_run_runtime_preserves_opaque_profile_identity(profile_id):
    payload = run_payload()
    payload['runtime']['profile_id'] = profile_id
    request = RunRequest.from_dict(payload)
    assert request.runtime.profile_id == profile_id
    assert RunRequest.from_dict(request.to_dict()).runtime.profile_id == profile_id
    payload['runtime']['adapter_id'] = 'nnunet:v2'
    with pytest.raises(ContractError):
        RunRequest.from_dict(payload)


@pytest.mark.parametrize('profile_id', [None, '', 'p' * 257, 'local:\x00user', 'local:\nuser', 'local:\tuser', 'local:\ruser'])
def test_run_runtime_rejects_malformed_profile_identity(profile_id):
    payload = run_payload()
    payload['runtime']['profile_id'] = profile_id
    with pytest.raises(ContractError) as caught:
        RunRequest.from_dict(payload)
    assert caught.value.issues[0].pointer == '/runtime/profile_id'


def test_dataset_target_completeness_and_group_leakage_are_explicit():
    snapshot = DatasetSnapshot.from_dict(dataset_payload())
    assert snapshot.cases[0].targets["labels"].completeness.value == "complete_positive"
    with pytest.raises(ContractError, match="Missing targets"):
        TargetRecord.from_dict({"reference_id": "target", "annotation_revision": 1, "role": "reference", "completeness": "missing", "coverage": None}, "/target")
    with pytest.raises(ContractError, match="only one partition"):
        SplitAssignment(("group-a",), ("group-a",), ())


def test_initialization_modes_require_the_correct_lineage():
    assert Initialization(InitializationMode.SCRATCH, None, None).mode is InitializationMode.SCRATCH
    assert Initialization(InitializationMode.PRETRAINED, SHA_A, None).parent_package_sha256 == SHA_A
    assert Initialization(InitializationMode.RESUME, SHA_A, SHA_B).checkpoint_sha256 == SHA_B
    with pytest.raises(ContractError):
        Initialization(InitializationMode.SCRATCH, SHA_A, None)
    with pytest.raises(ContractError):
        Initialization(InitializationMode.PRETRAINED, None, None)
    with pytest.raises(ContractError):
        Initialization(InitializationMode.RESUME, None, None)


def test_training_experiment_pins_dataset_split_recipe_runtime_and_lineage():
    experiment = TrainingExperiment.from_dict(experiment_payload())
    assert experiment.initialization.mode is InitializationMode.PRETRAINED
    assert decode_record(encode_record(experiment)) == experiment
    assert record_digest(experiment) == record_digest(decode_record(encode_record(experiment)))


def test_evaluation_preserves_failures_and_exclusions_instead_of_dropping_them():
    record = EvaluationRecord.from_dict(evaluation_payload())
    assert [case.status.value for case in record.cases] == ["succeeded", "failed"]
    payload = evaluation_payload()
    payload["cases"].extend([
        {"case_id": "case-c", "status": "excluded", "metrics": {}, "reason": "protocol_exclusion"},
        {"case_id": "case-d", "status": "missing_target", "metrics": {}, "reason": "reference_unavailable"},
    ])
    record = EvaluationRecord.from_dict(payload)
    assert [case.status.value for case in record.cases[-2:]] == ["excluded", "missing_target"]
    assert record.status_counts[record.cases[-2].status] == 1
    payload = evaluation_payload()
    payload["cases"][1] = {"case_id": "case-b", "status": "failed", "metrics": {}, "reason": None}
    with pytest.raises(ContractError, match="explicit"):
        EvaluationRecord.from_dict(payload)


def test_contract_records_and_nested_json_are_immutable():
    workflow = load_example("l3.workflow.json")
    with pytest.raises(FrozenInstanceError):
        workflow.revision = 9
    with pytest.raises(TypeError):
        workflow.policies["missing_target"] = "continue"


def test_fake_runtime_adapter_can_satisfy_boundary_without_ml_dependencies():
    request = RunRequest.from_dict(run_payload())

    class FakeAdapter:
        adapter_id = "example.fake"

        def probe(self):
            return request.runtime

        def validate(self, candidate):
            return () if candidate == request else ("unexpected",)

        def run(self, candidate):
            payload = {
                "format": "piriview.ai", "schema_version": "2.0", "kind": "run_result",
                "required_features": [], "extensions": {}, "run_id": candidate.run_id,
                "status": "failed", "finished_at": NOW, "outputs": [],
                "error_code": "fake_no_runtime", "message": "Contract test only",
            }
            return RunResult.from_dict(payload)

    adapter = FakeAdapter()
    assert isinstance(adapter, RuntimeAdapter)
    assert adapter.validate(request) == ()
    assert adapter.run(request).status is RunStatus.FAILED
    success = RunResult.from_dict({
        "format": "piriview.ai", "schema_version": "2.0", "kind": "run_result",
        "required_features": [], "extensions": {}, "run_id": request.run_id,
        "status": "succeeded", "finished_at": NOW, "error_code": None, "message": None,
        "outputs": [{
            "port": "labels", "reference_id": "result:labels",
            "content_sha256": SHA_A, "geometry_sha256": SHA_B,
            "coverage": "whole_input", "transform_sha256": SHA_A,
        }],
    })
    assert decode_record(encode_record(success)) == success


def test_legacy_schema_reports_migration_required_without_guessing():
    with pytest.raises(MigrationRequiredError) as caught:
        decode_record(json.dumps({"schema_version": "1.1", "kind": "model"}))
    assert caught.value.issues[0].code == "legacy_manifest"


def test_import_boundary_loads_no_ui_or_ml_frameworks():
    code = "import sys; import piriview.ai.contracts; print(','.join(sorted(set(sys.modules) & {'PySide6','vtk','torch','monai','nnunetv2'})))"
    completed = subprocess.run(
        [sys.executable, "-c", code], check=True, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert completed.stdout.strip() == ""
