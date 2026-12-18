"""TRAIN-01C structure, immutable edits and headless endpoint relationships."""

from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import subprocess
import sys

import pytest

from piriview.ai.contracts import (
    ContractError, PipelineArtifactType, PipelineConnectionSpec, PipelinePortSpec,
    PipelineSpec, PipelineStageSpec, canonical_json, record_digest, strict_json_loads,
)
from piriview.ai.contracts.preparation import SegmentationRecipe


def port(port_id, kind="dataset", **kwargs):
    return PipelinePortSpec(port_id, "Data", PipelineArtifactType(kind), **kwargs)


def stage(stage_id, *, multiple=False):
    return PipelineStageSpec(stage_id, "processing", "Stage",
        inputs=(port("in", multiple=multiple),), outputs=(port("out", multiple=multiple),))


def connection(source="a", target="b"):
    return PipelineConnectionSpec(source, "out", target, "in")


def branching():
    source = PipelineStageSpec("dataset.source", "dataset", "Input",
        outputs=(port("dataset.out"),))
    prep = PipelineStageSpec("prep.main", "preprocessing", "Prepare",
        SegmentationRecipe(("CT",), ("Aorta",)),
        inputs=(port("dataset.in"),), outputs=(port("training.out", "training.representation"),))
    def training(stage_id):
        return PipelineStageSpec(stage_id, "training", "Train",
            inputs=(port("training.in", "training.representation"),),
            outputs=(port("model.out", "model"),))
    edges = (
        PipelineConnectionSpec("dataset.source", "dataset.out", "prep.main", "dataset.in"),
        PipelineConnectionSpec("prep.main", "training.out", "train.a", "training.in"),
        PipelineConnectionSpec("prep.main", "training.out", "train.b", "training.in"),
    )
    # Deliberately store stages outside data-flow order: declaration order is not execution order.
    return PipelineSpec("research", "Research", (training("train.b"), source, training("train.a"), prep), edges)


def test_empty_pipeline_and_immutable_stage_editing():
    empty = PipelineSpec("pipeline", "Pipeline")
    assert empty.stages == empty.connections == ()
    a, b = stage("a"), stage("b")
    populated = empty.add_stage(a).add_stage(b)
    assert empty.stages == () and populated.get_stage("a") is a
    assert populated.stages == (a, b)
    assert populated.get_stage("b").display_name == "Stage"  # Duplicate labels are harmless.
    with pytest.raises(FrozenInstanceError):
        populated.stages = ()
    with pytest.raises(ContractError, match="unique"):
        populated.add_stage(replace(a, display_name="Renamed"))
    with pytest.raises(ContractError, match="no stage"):
        populated.get_stage("missing")
    assert replace(populated, display_name="Renamed").pipeline_id == populated.pipeline_id


@pytest.mark.parametrize("field,value", (
    ("pipeline_id", ""), ("pipeline_id", None), ("pipeline_id", "Pipeline"),
    ("pipeline_id", "../outside"), ("pipeline_id", "con"),
    ("display_name", ""), ("display_name", " padded"), ("display_name", "line\nbreak"),
    ("display_name", "n" * 257),
))
def test_pipeline_core_fields_are_validated(field, value):
    values = dict(pipeline_id="pipeline", display_name="Pipeline")
    with pytest.raises(ContractError):
        PipelineSpec(**{**values, field: value})
    with pytest.raises(ContractError):
        PipelineSpec.from_dict({**PipelineSpec(**values).to_dict(), field: value})


@pytest.mark.parametrize("field", ("source_stage_id", "source_port_id", "target_stage_id", "target_port_id"))
@pytest.mark.parametrize("value", ("", None, "../outside", "Port"))
def test_connection_has_valid_stable_endpoint_ids(field, value):
    payload = {**connection().to_dict(), field: value}
    with pytest.raises(ContractError):
        PipelineConnectionSpec(**payload)
    with pytest.raises(ContractError):
        PipelineConnectionSpec.from_dict(payload)


@pytest.mark.parametrize("name,value", (
    ("stages", []), ("stages", (object(),)), ("stages", (stage("a"), stage("a"))),
    ("connections", []), ("connections", (object(),)),
))
def test_container_requires_unique_immutable_typed_values(name, value):
    with pytest.raises(ContractError):
        PipelineSpec("pipeline", "Pipeline", **{name: value})


@pytest.mark.parametrize("field,value,code", (
    ("source_stage_id", "missing", "unknown_stage"),
    ("target_stage_id", "missing", "unknown_stage"),
    ("source_port_id", "missing", "unknown_port"),
    ("target_port_id", "missing", "unknown_port"),
    ("source_port_id", "in", "wrong_port_direction"),
    ("target_port_id", "out", "wrong_port_direction"),
))
def test_invalid_endpoint_references_fail_atomically_and_on_load(field, value, code):
    pipeline = PipelineSpec("pipeline", "Pipeline", (stage("a"), stage("b")))
    bad = replace(connection(), **{field: value})
    with pytest.raises(ContractError) as caught:
        pipeline.connect(bad)
    assert caught.value.issues[0].code == code
    assert caught.value.issues[0].pointer == f"/connections/0/{field}"
    assert pipeline.connections == ()
    with pytest.raises(ContractError):
        PipelineSpec.from_dict({**pipeline.to_dict(), "connections": [bad.to_dict()]})


@pytest.mark.parametrize("input,code", (
    (port("in", "model"), "incompatible_artifact_kind"),
    (port("in", multiple=True), "incompatible_cardinality"),
    (PipelinePortSpec("in", "Data", PipelineArtifactType("dataset", "format.v1")), "incompatible_artifact_schema"),
))
def test_connections_reuse_train01b_compatibility(input, code):
    target = replace(stage("b"), inputs=(input,))
    pipeline = PipelineSpec("pipeline", "Pipeline", (stage("a"), target))
    with pytest.raises(ContractError) as caught:
        pipeline.connect(connection())
    assert caught.value.issues[0].code == code
    assert caught.value.issues[0].pointer == "/connections/0/target_port_id"


def test_optional_production_cannot_feed_required_consumption():
    source = replace(stage("a"), outputs=(port("out", required=False),))
    pipeline = PipelineSpec("pipeline", "Pipeline", (source, stage("b")))
    with pytest.raises(ContractError) as caught:
        pipeline.connect(connection())
    assert caught.value.issues[0].code == "optional_output"
    optional_target = replace(stage("b"), inputs=(port("in", required=False),))
    assert replace(pipeline, stages=(source, optional_target)).connect(connection()).connections == (connection(),)


def test_connection_identity_is_endpoint_value_and_duplicate_relations_fail():
    pipeline = PipelineSpec("pipeline", "Pipeline", (stage("a"), stage("b")))
    connected = pipeline.connect(connection())
    assert connected.connections == (connection(),) and pipeline.connections == ()
    reconstructed = PipelineConnectionSpec.from_dict(connection().to_dict())
    with pytest.raises(ContractError) as caught:
        connected.connect(reconstructed)
    assert caught.value.issues[0].code == "duplicate_connection"
    assert connected.disconnect(reconstructed) == pipeline
    with pytest.raises(ContractError, match="no such"):
        pipeline.disconnect(connection())
    with pytest.raises(ContractError, match="PipelineConnectionSpec"):
        connected.disconnect({})


def test_branching_multiple_ports_and_collection_fan_in_are_representable():
    pipeline = branching()
    assert len(pipeline.stages) == 4 and len(pipeline.connections) == 3
    assert pipeline.get_stage("prep.main").configuration.channels == ("CT",)
    stages = (stage("a", multiple=True), stage("b", multiple=True), stage("c", multiple=True))
    collection_draft = PipelineSpec("collection", "Collection", stages,
        (connection("a", "c"), connection("b", "c")))
    assert len(collection_draft.connections) == 2  # No runtime aggregation is implied.
    with pytest.raises(ContractError) as caught:
        PipelineSpec("single", "Single", tuple(stage(s) for s in ("a", "b", "c")),
            (connection("a", "c"), connection("b", "c")))
    assert caught.value.issues[0].code == "multiple_sources"
    target = replace(stage("c"), inputs=(port("in"), port("split.in", "split")))
    split = PipelineStageSpec("split", "split", "Split", outputs=(port("out", "split"),))
    separate_inputs = PipelineSpec("two-inputs", "Two inputs", (stage("a"), split, target),
        (connection("a", "c"), PipelineConnectionSpec("split", "out", "c", "split.in")))
    assert len(separate_inputs.get_stage("c").inputs) == 2


def test_stage_removal_drops_only_incident_connections_and_preserves_captured_draft():
    pipeline = branching().add_stage(stage("other")).add_stage(stage("consumer"))
    unrelated = connection("other", "consumer")
    pipeline = pipeline.connect(unrelated)
    changed = pipeline.remove_stage("prep.main")
    assert changed.connections == (unrelated,)
    assert [s.stage_id for s in changed.stages] == ["train.b", "dataset.source", "train.a", "other", "consumer"]
    assert len(pipeline.connections) == 4 and pipeline.get_stage("prep.main") is not None
    with pytest.raises(ContractError, match="no stage"):
        pipeline.remove_stage("missing")


def test_canonical_round_trip_preserves_ids_configuration_and_declaration_order():
    pipeline = branching()
    data = canonical_json(pipeline)
    restored = PipelineSpec.from_dict(strict_json_loads(data))
    assert restored == pipeline and canonical_json(restored) == data
    assert record_digest(restored) == record_digest(pipeline)
    assert PipelineConnectionSpec.from_dict(pipeline.connections[0].to_dict()) == pipeline.connections[0]
    payload = pipeline.to_dict()
    payload["stages"][0]["inputs"][0]["artifact_type"]["kind"] = "mutated"
    payload["connections"].clear()
    assert pipeline.get_stage("train.b").inputs[0].artifact_type.kind == "training.representation"
    assert len(pipeline.connections) == 3
    reordered = replace(pipeline, stages=tuple(reversed(pipeline.stages)))
    assert record_digest(reordered) != record_digest(pipeline)


@pytest.mark.parametrize("version", (True, 1.0, "1", 0, 2, None))
def test_unknown_or_ambiguous_pipeline_schema_fails(version):
    with pytest.raises(ContractError, match="schema 1"):
        PipelineSpec.from_dict({**branching().to_dict(), "schema_version": version})


@pytest.mark.parametrize("name,value", (
    ("stages", {}), ("stages", ()), ("stages", [None]),
    ("connections", {}), ("connections", ()), ("connections", [None]),
    ("worker", {}), ("execution_order", []), ("dataset", {}),
))
def test_malformed_or_runtime_serialized_fields_fail(name, value):
    with pytest.raises(ContractError):
        PipelineSpec.from_dict({**PipelineSpec("pipeline", "Pipeline").to_dict(), name: value})
    with pytest.raises(ContractError):
        PipelineConnectionSpec.from_dict({**connection().to_dict(), "callback": "run"})


def test_cycles_missing_required_inputs_and_disconnected_stages_are_structural_drafts():
    pipeline = PipelineSpec("draft", "Draft", (stage("a"), stage("b"), stage("unconnected")),
        (connection("a", "b"), connection("b", "a")))
    assert PipelineSpec.from_dict(pipeline.to_dict()) == pipeline
    assert len(pipeline.get_stage("unconnected").inputs) == 1
    assert PipelineSpec("self", "Self", (stage("a"),), (connection("a", "a"),)).connections


def test_augmentation_can_be_inserted_as_structure_without_persisted_data():
    prep = PipelineStageSpec("prep", "preprocessing", "Prepare",
        outputs=(port("out", "training.representation"),))
    augment = PipelineStageSpec("aug", "augmentation", "Augment",
        inputs=(port("in", "training.representation"),), outputs=(port("out", "training.stream"),))
    train = PipelineStageSpec("train", "training", "Train",
        inputs=(port("in", "training.stream"),), outputs=(port("model", "model"),))
    pipeline = PipelineSpec("future", "Future", (prep, augment, train),
        (connection("prep", "aug"), connection("aug", "train")))
    assert pipeline.get_stage("aug").configuration is None
    assert b"path" not in canonical_json(pipeline)


def test_fresh_process_pipeline_edits_and_root_round_trip_start_no_runtime():
    script = '''
import importlib.abc
import subprocess
import sys
import threading
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        forbidden = ('PySide6', 'piriview.ui', 'piriview.app', 'piriview.batch',
                     'piriview.ai.runtime', 'torch', 'nnunetv2', 'vtk', 'SimpleITK')
        if any(fullname == name or fullname.startswith(name + '.') for name in forbidden):
            raise AssertionError('Forbidden pipeline dependency: ' + fullname)
sys.meta_path.insert(0, Guard())
def forbidden(*args, **kwargs):
    raise AssertionError('Structure must not start workers')
subprocess.Popen = forbidden
threading.Thread.start = forbidden
from piriview.ai.contracts import (PipelineArtifactType, PipelinePortSpec,
    PipelineStageSpec, PipelineConnectionSpec, PipelineSpec, canonical_json, strict_json_loads)
from piriview.ai.experiments import ExperimentState, ExperimentConfiguration
kind = PipelineArtifactType('training.stream')
source = PipelineStageSpec('aug', 'augmentation', 'Augment',
    outputs=(PipelinePortSpec('out', 'Stream', kind),))
target = PipelineStageSpec('train', 'training', 'Train',
    inputs=(PipelinePortSpec('in', 'Samples', kind),))
pipeline = PipelineSpec('pipeline', 'Pipeline').add_stage(source).add_stage(target)
relation = PipelineConnectionSpec('aug', 'out', 'train', 'in')
pipeline = pipeline.connect(relation)
state = ExperimentState()
assert state.pipeline is None
state.set_pipeline(pipeline)
assert state.pipeline is pipeline and state.dataset is None
assert ExperimentConfiguration.from_dict(strict_json_loads(canonical_json(state.configuration))) == state.configuration
assert pipeline.disconnect(relation).remove_stage('aug').stages == (target,)
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src") + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run([sys.executable, "-c", script], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
