"""TRAIN-01D diagnostics, DAG checks and lossless deterministic draft codecs."""

from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import subprocess
import sys

import pytest

from piriview.ai.contracts import (
    ContractError, PipelineSpec, PipelineStageSpec,
    canonical_json, record_digest, validate_pipeline,
)
from piriview.ai.contracts.common import Severity
from piriview.ai.experiments import ExperimentConfiguration, ExperimentState
from test_ai_pipeline import branching, connection, port, stage


def linear():
    graph = branching()
    return graph.remove_stage("train.b")


def test_valid_linear_and_branching_are_structural_not_runtime_readiness():
    for pipeline in (linear(), branching()):
        result = pipeline.validate()
        assert result.is_structurally_valid and result.issues == ()
        assert validate_pipeline(pipeline.to_dict()) == result
        # Missing training implementation/configuration does not falsify structure.
        assert pipeline.get_stage("train.a").configuration is None
        assert not hasattr(result, "is_ready") and not hasattr(result, "execution_order")
        assert PipelineSpec.from_json(pipeline.to_json()) == pipeline


def test_incomplete_required_inputs_warn_but_round_trip_and_root_commit_work():
    pipeline = PipelineSpec("draft", "Draft", (stage("a"), stage("b")))
    result = pipeline.validate()
    assert result.is_structurally_valid and not result.errors
    assert [i.code for i in result.warnings] == [
        "missing_required_input", "disconnected_stage",
        "missing_required_input", "disconnected_stage",
    ]
    assert result.warnings[0].pointer == "/stages/0/inputs/0"
    assert "a/in" in result.warnings[0].message
    state = ExperimentState()
    state.set_pipeline(pipeline)
    old = state.configuration
    assert ExperimentConfiguration.from_dict(state.configuration.to_dict()) == old
    assert PipelineSpec.from_json(pipeline.to_json()).validate() == result
    assert state.configuration is old and state.dataset is None


def test_optional_unconnected_input_and_source_stage_are_not_required_input_errors():
    source = PipelineStageSpec("source", "dataset", "Source", outputs=(port("out"),))
    optional = replace(stage("target"), inputs=(port("in", required=False),))
    pipeline = PipelineSpec("draft", "Draft", (source, optional))
    assert all(i.code != "missing_required_input" for i in pipeline.validate().issues)
    assert PipelineSpec("source-only", "Source", (source,)).validate().issues == ()


def test_empty_pipeline_is_incomplete_and_saveable():
    pipeline = PipelineSpec("empty", "Empty")
    result = pipeline.validate()
    assert result.is_structurally_valid and result.warnings[0].code == "empty_pipeline"
    assert PipelineSpec.from_json(pipeline.to_json()) == pipeline
    with pytest.raises(FrozenInstanceError):
        result.issues = ()


@pytest.mark.parametrize("multiple", (False, True))
def test_required_single_or_collection_input_needs_at_least_one_declared_producer(multiple):
    pipeline = PipelineSpec("draft", "Draft", (stage("a", multiple=multiple),))
    assert [i.code for i in pipeline.validate().warnings] == ["missing_required_input"]


def test_collection_fanin_and_single_output_fanout_keep_existing_cardinality():
    sources = tuple(PipelineStageSpec(s, "dataset", "Source", outputs=(port("out", multiple=True),))
                    for s in ("a", "b"))
    target = stage("c", multiple=True)
    pipeline = PipelineSpec("collection", "Collection", (*sources, target),
        (connection("a", "c"), connection("b", "c")))
    assert pipeline.validate().issues == ()
    assert branching().validate().issues == ()


@pytest.mark.parametrize("edges,witness", (
    ((connection("a", "a"),), "a → a"),
    ((connection("a", "b"), connection("b", "a")), "a → b → a"),
    ((connection("a", "b"), connection("b", "c"), connection("c", "a")), "a → b → c → a"),
))
def test_cycles_are_errors_with_connection_and_stable_id_witness(edges, witness):
    pipeline = PipelineSpec("cycle", "Cycle", tuple(stage(s) for s in ("a", "b", "c")), edges)
    result = pipeline.validate()
    assert not result.is_structurally_valid
    assert len(result.errors) == 1 and result.errors[0].code == "pipeline_cycle"
    assert result.errors[0].severity == Severity.ERROR
    assert result.errors[0].pointer == f"/connections/{len(edges) - 1}"
    assert witness in result.errors[0].message
    assert result == validate_pipeline(pipeline.to_dict())
    # Encoding is not a certificate of structural validity. Repair preserves IDs.
    restored = PipelineSpec.from_json(pipeline.to_json())
    assert restored == pipeline and restored.validate() == result
    assert restored.disconnect(edges[-1]).validate().is_structurally_valid


def test_shared_descendant_is_not_cycle_and_independent_cycles_are_reported():
    pipeline = PipelineSpec("diamond", "Diamond", tuple(stage(s, multiple=True) for s in ("a", "b", "c", "d")),
        (connection("a", "b"), connection("a", "c"), connection("b", "d"), connection("c", "d")))
    assert pipeline.validate().is_structurally_valid
    cyclic = PipelineSpec("cycles", "Cycles", tuple(stage(s) for s in ("a", "b", "c", "d")),
        (connection("a", "b"), connection("b", "a"), connection("c", "d"), connection("d", "c")))
    assert [i.pointer for i in cyclic.validate().errors] == ["/connections/1", "/connections/3"]


def test_long_pipeline_cycle_detection_is_iterative_and_exports_no_schedule():
    count = 1200
    stages = tuple(stage(f"s{i}") for i in range(count))
    edges = tuple(connection(f"s{i}", f"s{i+1}") for i in range(count - 1))
    pipeline = PipelineSpec("long", "Long", stages, edges)
    assert pipeline.validate().is_structurally_valid
    closed = pipeline.connect(connection(f"s{count - 1}", "s0"))
    assert [i.code for i in closed.validate().errors] == ["pipeline_cycle"]


@pytest.mark.parametrize("field,value,code", (
    ("source_stage_id", "missing", "unknown_stage"),
    ("target_stage_id", "missing", "unknown_stage"),
    ("source_port_id", "missing", "unknown_port"),
    ("target_port_id", "missing", "unknown_port"),
    ("source_port_id", "dataset.in", "wrong_port_direction"),
    ("target_port_id", "training.out", "wrong_port_direction"),
    ("source_stage_id", "Bad", "invalid_identifier"),
))
def test_raw_connection_errors_use_same_diagnostics_as_strict_load(field, value, code):
    payload = branching().to_dict()
    payload["connections"][0][field] = value
    # For direction cases, deliberately point to the opposite endpoint of prep.
    if field == "source_port_id" and code == "wrong_port_direction":
        payload["connections"][0]["source_stage_id"] = "prep.main"
    result = validate_pipeline(payload)
    assert not result.is_structurally_valid
    assert result.errors[0].code == code
    assert result.errors[0].pointer == f"/connections/0/{field}"
    with pytest.raises(ContractError) as caught:
        PipelineSpec.from_dict(payload)
    assert caught.value.issues == result.issues


@pytest.mark.parametrize("field,value,code,pointer", (
    ("stage_id", "Bad", "invalid_identifier", "/stage_id"),
    ("stage_id", "", "invalid_text", "/stage_id"),
    ("stage_id", None, "invalid_text", "/stage_id"),
    ("kind", "Bad", "invalid_identifier", "/kind"),
    ("inputs", {}, "invalid_type", "/inputs"),
    ("schema_version", True, "unsupported_schema", "/schema_version"),
    ("configuration", {}, "missing_field", "/configuration"),
))
def test_nested_stage_malformed_fields_are_located(field, value, code, pointer):
    payload = branching().to_dict()
    payload["stages"][0][field] = value
    error = validate_pipeline(payload).errors[0]
    assert error.code == code and error.pointer == "/stages/0" + pointer


def test_duplicate_stage_and_port_ids_are_located_without_rewriting_identity():
    payload = branching().to_dict()
    payload["stages"].append(payload["stages"][0])
    assert validate_pipeline(payload).errors[0].code == "duplicate_stage_id"
    assert validate_pipeline(payload).errors[0].pointer == "/stages/4/stage_id"
    payload = branching().to_dict()
    payload["stages"][0]["outputs"][0]["port_id"] = "training.in"
    error = validate_pipeline(payload).errors[0]
    assert error.code == "duplicate_port_id"
    assert error.pointer == "/stages/0/outputs/0/port_id"


@pytest.mark.parametrize("field,value,code", (
    ("kind", "model", "incompatible_artifact_kind"),
    ("schema_id", "different.v1", "incompatible_artifact_schema"),
))
def test_incompatible_artifact_declarations_reuse_existing_pair_rules(field, value, code):
    payload = branching().to_dict()
    payload["stages"][3]["inputs"][0]["artifact_type"][field] = value
    error = validate_pipeline(payload).errors[0]
    assert error.code == code and error.pointer == "/connections/0/target_port_id"


def test_optional_output_cardinality_and_duplicate_relations_remain_errors():
    payload = branching().to_dict()
    payload["stages"][1]["outputs"][0]["required"] = False
    assert validate_pipeline(payload).errors[0].code == "optional_output"
    payload = branching().to_dict()
    payload["stages"][3]["inputs"][0]["multiple"] = True
    assert validate_pipeline(payload).errors[0].code == "incompatible_cardinality"
    payload = branching().to_dict()
    payload["connections"].append(payload["connections"][0])
    error = validate_pipeline(payload).errors[0]
    assert error.code == "duplicate_connection" and error.pointer == "/connections/3"
    payload = PipelineSpec("fan-in", "Fan in", tuple(stage(s) for s in ("a", "b", "c"))).to_dict()
    payload["connections"] = [connection("a", "c").to_dict(), connection("b", "c").to_dict()]
    assert validate_pipeline(payload).errors[0].code == "multiple_sources"


@pytest.mark.parametrize("value", (None, {}, {"type": "unknown", "value": {}},
    {"type": "segmentation_recipe", "value": None},
    {"type": "segmentation_recipe", "value": {"schema_version": 1}}))
def test_configuration_dispatch_or_recipe_failures_are_domain_diagnostics(value):
    payload = branching().to_dict()
    payload["stages"][3]["configuration"] = value
    result = validate_pipeline(payload)
    if value is None:
        assert result.is_structurally_valid
    else:
        assert result.errors[0].pointer.startswith("/stages/3/configuration")
        with pytest.raises(ContractError):
            PipelineSpec.from_json(canonical_json(payload))


@pytest.mark.parametrize("field,value", (("channels", []), ("labels", []), ("task", "unknown"),
    ("dimensionality", "unknown"), ("normalization", "unknown"), ("augmentation", "unknown"),
    ("schema_version", 2)))
def test_recipe_validation_is_delegated_without_changing_legacy_owner(field, value):
    payload = branching().to_dict()
    payload["stages"][3]["configuration"]["value"][field] = value
    result = validate_pipeline(payload)
    error = result.errors[0]
    assert error.code == "invalid_configuration"
    assert error.pointer == "/stages/3/configuration/value"
    assert error.message


@pytest.mark.parametrize("field,value", (("required", 1), ("multiple", "yes"),
    ("artifact_type", None), ("port_id", "Bad")))
def test_nested_port_diagnostics_retain_full_pipeline_location(field, value):
    payload = branching().to_dict()
    payload["stages"][0]["inputs"][0][field] = value
    error = validate_pipeline(payload).errors[0]
    assert error.pointer == f"/stages/0/inputs/0/{field}"


def test_canonical_bytes_ignore_object_key_order_but_retain_declaration_order():
    pipeline = replace(branching(), display_name="Étude α")
    data = pipeline.to_json()
    reordered_keys = dict(reversed(list(pipeline.to_dict().items())))
    assert PipelineSpec.from_dict(reordered_keys).to_json() == data
    for _ in range(4):
        pipeline = PipelineSpec.from_json(data)
        assert pipeline.to_json() == data
    assert pipeline.get_stage("prep.main").configuration.channels == ("CT",)
    assert [s.stage_id for s in pipeline.stages] == ["train.b", "dataset.source", "train.a", "prep.main"]
    assert pipeline.connections == branching().connections
    assert pipeline.to_json() == canonical_json(pipeline)
    assert record_digest(pipeline) == record_digest(PipelineSpec.from_json(data))
    assert replace(pipeline, stages=tuple(reversed(pipeline.stages))).to_json() != data


@pytest.mark.parametrize("data,code", (
    (b'{', "malformed_json"), (b'[]', "invalid_type"), (b'\xff', "invalid_utf8"),
    (b'{"schema_version":1,"schema_version":1}', "duplicate_key"),
    (b'{"value":NaN}', "invalid_number"),
    (b'{"nested":' + b'[' * 34 + b'0' + b']' * 34 + b'}', "json_too_deep"),
    (b' ' * (2 * 1024 * 1024 + 1), "json_too_large"),
), ids=("malformed", "array-root", "invalid-utf8", "duplicate-key", "nonfinite", "too-deep", "too-large"))
def test_strict_json_guards_are_reused(data, code):
    with pytest.raises(ContractError) as caught:
        PipelineSpec.from_json(data)
    assert caught.value.issues[0].code == code


def test_invalid_root_payload_returns_diagnostics_and_root_restore_is_atomic():
    assert validate_pipeline(None).errors[0].code == "invalid_type"
    state = ExperimentState(ExperimentConfiguration(pipeline=branching()))
    before = state.configuration
    payload = before.to_dict()
    payload["pipeline"]["stages"][0]["stage_id"] = "Bad"
    with pytest.raises(ContractError):
        ExperimentConfiguration.from_dict(payload)
    assert state.configuration is before
    assert ExperimentConfiguration.from_dict({"dataset": None, "preparation": None}).pipeline is None


def test_encoding_rejects_unloadable_oversized_json_instead_of_emitting_it():
    pipeline = PipelineSpec("large", "Large", tuple(
        PipelineStageSpec(f"s{i}", "dataset", "x" * 256) for i in range(6000)))
    with pytest.raises(ContractError) as caught:
        pipeline.to_json()
    assert caught.value.issues[0].code == "json_too_large"


def test_future_augmentation_uses_generic_validation_without_special_cases():
    source = PipelineStageSpec("prep", "preprocessing", "Prep", outputs=(port("out", "representation"),))
    augment = PipelineStageSpec("aug", "augmentation", "Augment",
        inputs=(port("in", "representation"),), outputs=(port("out", "training.stream"),))
    train = PipelineStageSpec("train", "training", "Train", inputs=(port("in", "training.stream"),))
    pipeline = PipelineSpec("future", "Future", (source, augment, train),
        (connection("prep", "aug"), connection("aug", "train")))
    assert pipeline.validate().issues == ()
    assert augment.configuration is None
    assert PipelineSpec.from_json(pipeline.to_json()) == pipeline


def test_fresh_process_validation_serialization_and_root_have_no_runtime_or_ui_dependencies():
    script = '''
import importlib.abc, subprocess, sys, threading
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        roots = ('PySide6', 'piriview.ui', 'piriview.app', 'piriview.batch',
                 'piriview.ai.runtime', 'nnunetv2', 'torch', 'vtk', 'SimpleITK')
        if any(fullname == n or fullname.startswith(n + '.') for n in roots):
            raise AssertionError(fullname)
sys.meta_path.insert(0, Guard())
def forbidden(*args, **kwargs):
    raise AssertionError('Validation must not execute')
subprocess.Popen = forbidden
threading.Thread.start = forbidden
from piriview.ai.contracts import PipelineSpec, PipelineStageSpec, validate_pipeline
from piriview.ai.experiments import ExperimentConfiguration, ExperimentState
pipeline = PipelineSpec('p', 'Pipeline', (PipelineStageSpec('s', 'future.plugin', 'Stage'),))
assert validate_pipeline(pipeline).is_structurally_valid
assert PipelineSpec.from_json(pipeline.to_json()) == pipeline
state = ExperimentState(ExperimentConfiguration(pipeline=pipeline))
assert ExperimentConfiguration.from_dict(state.configuration.to_dict()) == state.configuration
print(pipeline.to_json().hex())
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src") + os.pathsep + env.get("PYTHONPATH", "")
    outputs = []
    for seed in ("1", "917"):
        result = subprocess.run([sys.executable, "-c", script], env={**env, "PYTHONHASHSEED": seed},
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        outputs.append(result.stdout)
    assert outputs[0] == outputs[1]
