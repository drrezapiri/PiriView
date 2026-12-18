"""TRAIN-01B static IO declarations, compatibility and ownership boundaries."""

from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import subprocess
import sys

import pytest

from piriview.ai.contracts import (
    ContractError, PipelineArtifactType, PipelinePortSpec, PipelineStageSpec,
    canonical_json, record_digest, strict_json_loads,
    validate_pipeline_port_compatibility,
)
from piriview.ai.contracts.preparation import SegmentationRecipe


def port(port_id="data", kind="dataset", **kwargs):
    return PipelinePortSpec(port_id, "Data", PipelineArtifactType(kind), **kwargs)


@pytest.mark.parametrize("kind", (
    "dataset", "dataset.preprocessed", "training.representation", "training.stream",
    "split", "model", "metrics", "prediction", "org.example.result",
))
def test_extensible_artifact_and_port_types_round_trip(kind):
    artifact_type = PipelineArtifactType(kind, "org.example.representation.v1")
    declaration = PipelinePortSpec("result", "Research result", artifact_type, False, True)
    for value in (artifact_type, declaration):
        assert type(value).from_dict(strict_json_loads(canonical_json(value))) == value
        with pytest.raises(FrozenInstanceError):
            value.kind = "mutated"
    assert declaration.artifact_type is artifact_type
    assert record_digest(declaration) == record_digest(PipelinePortSpec.from_dict(declaration.to_dict()))


@pytest.mark.parametrize("field,value", (
    ("kind", ""), ("kind", None), ("kind", "Dataset"), ("kind", "../data"),
    ("kind", "con"), ("kind", "x" * 129), ("schema_id", ""),
    ("schema_id", {}), ("schema_id", "schema v1"), ("schema_id", "../format"),
))
def test_invalid_artifact_types_fail_direct_and_serialized_construction(field, value):
    values = {"kind": "dataset", "schema_id": None, field: value}
    with pytest.raises(ContractError):
        PipelineArtifactType(**values)
    with pytest.raises(ContractError):
        PipelineArtifactType.from_dict(values)


@pytest.mark.parametrize("field,value", (
    ("port_id", ""), ("port_id", "Input"), ("port_id", "../data"),
    ("display_name", ""), ("display_name", " "), ("display_name", " padded"),
    ("display_name", "line\nbreak"), ("display_name", "x" * 257),
    ("required", 1), ("required", "true"), ("required", None),
    ("multiple", 0), ("multiple", "false"), ("multiple", []),
))
def test_invalid_port_fields_fail_direct_and_serialized_construction(field, value):
    original = port()
    values = dict(port_id=original.port_id, display_name=original.display_name,
                  artifact_type=original.artifact_type, required=True, multiple=False)
    with pytest.raises(ContractError):
        PipelinePortSpec(**{**values, field: value})
    with pytest.raises(ContractError):
        PipelinePortSpec.from_dict({**original.to_dict(), field: value})


@pytest.mark.parametrize("value", ({"kind": "dataset"}, object(), lambda: None))
def test_port_requires_typed_artifact_descriptor(value):
    with pytest.raises(ContractError, match="PipelineArtifactType"):
        PipelinePortSpec("input", "Input", value)


@pytest.mark.parametrize("descriptor,field", (
    (PipelineArtifactType("dataset"), "path"),
    (PipelineArtifactType("dataset"), "contents"),
    (PipelineArtifactType("dataset"), "metadata"),
    (port(), "worker"), (port(), "source_stage"), (port(), "direction"),
))
def test_unknown_fields_cannot_smuggle_runtime_data_or_connections(descriptor, field):
    with pytest.raises(ContractError, match="Unknown field"):
        type(descriptor).from_dict({**descriptor.to_dict(), field: {}})


def test_typed_configuration_and_multiple_named_endpoints_round_trip_detached():
    recipe = SegmentationRecipe(("CT",), ("Aorta",))
    stage = PipelineStageSpec("prep", "preprocessing", "Prepare", recipe,
        inputs=(port("dataset"), port("split", "split")),
        outputs=(port("prepared", "dataset.preprocessed"), port("report", "metrics", required=False)))
    restored = PipelineStageSpec.from_dict(strict_json_loads(canonical_json(stage)))
    assert restored == stage and stage.configuration is recipe
    assert [p.port_id for p in restored.inputs] == ["dataset", "split"]
    assert [p.port_id for p in restored.outputs] == ["prepared", "report"]
    payload = stage.to_dict()
    payload["inputs"][0]["artifact_type"]["kind"] = "model"
    payload["outputs"].clear()
    assert stage.inputs[0].artifact_type.kind == "dataset" and len(stage.outputs) == 2
    with pytest.raises(FrozenInstanceError):
        stage.inputs = ()
    renamed = replace(stage.inputs[0], display_name="Renamed")
    assert renamed.port_id == stage.inputs[0].port_id
    # Labels are editable; order remains serialized presentation order, not execution order.
    assert record_digest(replace(stage, inputs=tuple(reversed(stage.inputs)))) != record_digest(stage)


def test_old_train01a_payload_bytes_and_defaults_are_preserved():
    old = b'{"configuration":null,"display_name":"Training","kind":"training","schema_version":1,"stage_id":"train"}'
    stage = PipelineStageSpec.from_dict(strict_json_loads(old))
    assert stage.inputs == stage.outputs == ()
    assert canonical_json(stage) == old
    explicit_empty = {**stage.to_dict(), "inputs": [], "outputs": []}
    assert canonical_json(PipelineStageSpec.from_dict(explicit_empty)) == old


@pytest.mark.parametrize("inputs,outputs", (
    ((port(), port()), ()), ((), (port(), port())), ((port(),), (port(),)),
))
def test_duplicate_ids_across_stage_directions_fail(inputs, outputs):
    with pytest.raises(ContractError) as caught:
        PipelineStageSpec("stage", "training", "Stage", inputs=inputs, outputs=outputs)
    assert caught.value.issues[0].code == "duplicate_port_id"
    payload = PipelineStageSpec("stage", "training", "Stage").to_dict()
    payload.update(inputs=[p.to_dict() for p in inputs], outputs=[p.to_dict() for p in outputs])
    with pytest.raises(ContractError, match="unique across"):
        PipelineStageSpec.from_dict(payload)


@pytest.mark.parametrize("direction", ("inputs", "outputs"))
@pytest.mark.parametrize("value", ([], None, (object(),), ({"port_id": "data"},)))
def test_stage_requires_immutable_typed_declarations(direction, value):
    with pytest.raises(ContractError):
        PipelineStageSpec("stage", "training", "Stage", **{direction: value})


@pytest.mark.parametrize("direction", ("inputs", "outputs"))
@pytest.mark.parametrize("value", (None, {}, (), [None], [{}]))
def test_malformed_serialized_endpoint_declarations_fail(direction, value):
    payload = PipelineStageSpec("stage", "training", "Stage").to_dict()
    with pytest.raises(ContractError):
        PipelineStageSpec.from_dict({**payload, direction: value})


def test_nested_errors_identify_endpoint_and_field():
    payload = PipelineStageSpec("stage", "training", "Stage", inputs=(port(),)).to_dict()
    payload["inputs"][0]["artifact_type"]["schema_id"] = "schema v1"
    with pytest.raises(ContractError) as caught:
        PipelineStageSpec.from_dict(payload)
    assert caught.value.issues[0].pointer == "/inputs/0/artifact_type/schema_id"


@pytest.mark.parametrize("producer_required", (False, True))
@pytest.mark.parametrize("consumer_required", (False, True))
@pytest.mark.parametrize("producer_multiple", (False, True))
@pytest.mark.parametrize("consumer_multiple", (False, True))
def test_presence_and_cardinality_compatibility_matrix(
        producer_required, consumer_required, producer_multiple, consumer_multiple):
    output = port("out", required=producer_required, multiple=producer_multiple)
    input = port("in", required=consumer_required, multiple=consumer_multiple)
    if producer_multiple != consumer_multiple or (consumer_required and not producer_required):
        with pytest.raises(ContractError):
            validate_pipeline_port_compatibility(output, input)
    else:
        assert validate_pipeline_port_compatibility(output, input) is None


@pytest.mark.parametrize("producer_schema,consumer_schema,compatible", (
    (None, None, True), ("repr.v1", None, True), (None, "repr.v1", False),
    ("repr.v1", "repr.v1", True), ("repr.v1", "repr.v2", False),
))
def test_representation_constraint_is_directional_and_never_converts(producer_schema, consumer_schema, compatible):
    output = PipelinePortSpec("out", "Result", PipelineArtifactType("training.representation", producer_schema))
    input = PipelinePortSpec("in", "Data", PipelineArtifactType("training.representation", consumer_schema))
    if compatible:
        validate_pipeline_port_compatibility(output, input)
    else:
        with pytest.raises(ContractError) as caught:
            validate_pipeline_port_compatibility(output, input)
        assert caught.value.issues[0].code == "incompatible_artifact_schema"


def test_compatibility_uses_types_not_names_or_artifact_storage():
    validate_pipeline_port_compatibility(port("out"), replace(port("in"), display_name="Different name"))
    for kind in ("dataset.preprocessed", "training.representation", "model"):
        with pytest.raises(ContractError) as caught:
            validate_pipeline_port_compatibility(port("out", kind), port("in"))
        assert caught.value.issues[0].code == "incompatible_artifact_kind"
    for output, input in ((object(), port()), (port(), {})):
        with pytest.raises(ContractError, match="PipelinePortSpec"):
            validate_pipeline_port_compatibility(output, input)


def test_future_augmentation_training_and_results_are_logical_declarations_only():
    augmentation = PipelineStageSpec("augment", "augmentation", "Augmentation",
        inputs=(port("prepared", "training.representation"),),
        outputs=(port("stream", "training.stream"),))
    training = PipelineStageSpec("train", "training", "Train",
        inputs=(port("samples", "training.stream"), port("split", "split")),
        outputs=(port("model", "model"), port("metrics", "metrics")))
    validate_pipeline_port_compatibility(augmentation.outputs[0], training.inputs[0])
    assert augmentation.configuration is training.configuration is None
    assert not training.outputs[0].multiple  # One logical model may contain many files/components.
    for stage in (augmentation, training):
        assert PipelineStageSpec.from_dict(strict_json_loads(canonical_json(stage))) == stage
        assert b"path" not in canonical_json(stage)
        assert b"nnunet" not in canonical_json(stage)


def test_fresh_process_dataset_and_contracts_are_headless_and_start_no_workers():
    script = '''
import importlib.abc
import subprocess
import sys
import threading
from pathlib import Path
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = ('PySide6', 'piriview.ui', 'piriview.app', 'piriview.batch',
                     'piriview.ai.runtime', 'torch', 'nnunetv2', 'vtk', 'SimpleITK')
        if any(fullname == name or fullname.startswith(name + '.') for name in forbidden):
            raise AssertionError('Forbidden IO dependency: ' + fullname)
sys.meta_path.insert(0, Guard())
def forbidden(*args, **kwargs):
    raise AssertionError('Contracts must not start workers')
subprocess.Popen = forbidden
threading.Thread.start = forbidden
from piriview.ai.contracts import (DatasetSnapshot, PipelineArtifactType,
    PipelinePortSpec, PipelineStageSpec, canonical_json, strict_json_loads)
from piriview.ai.experiments import ExperimentDataset, ExperimentConfiguration, ExperimentState
from test_ai_contracts import dataset_payload
snapshot = DatasetSnapshot.from_dict(dataset_payload())
dataset = ExperimentDataset(Path('pinned/version'), snapshot, (), 'copied_originals', 4, 'a' * 64)
state = ExperimentState(ExperimentConfiguration(dataset))
stage = PipelineStageSpec('source', 'dataset', 'Published dataset',
    outputs=(PipelinePortSpec('dataset', 'Dataset', PipelineArtifactType('dataset')),))
assert state.dataset is dataset and state.dataset.snapshot is snapshot
assert PipelineStageSpec.from_dict(strict_json_loads(canonical_json(stage))) == stage
assert b'content_sha256' not in canonical_json(stage) and b'pinned' not in canonical_json(stage)
# IO types describe the existing input; they do not replace or duplicate its identity/provenance.
assert state.configuration.to_dict()['dataset']['content_sha256'] == snapshot.content_sha256
'''
    env = dict(os.environ)
    root = Path(__file__).resolve().parents[1]
    env["PYTHONPATH"] = os.pathsep.join((str(root / "src"), str(root / "tests"), env.get("PYTHONPATH", "")))
    result = subprocess.run([sys.executable, "-c", script], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
