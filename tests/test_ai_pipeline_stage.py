"""TRAIN-01A stage values, isolated from graph, dataset and runtime ownership."""

from dataclasses import FrozenInstanceError, replace
import os
from pathlib import Path
import subprocess
import sys

import pytest

from piriview.ai.contracts import (
    ContractError, PipelineStageSpec, canonical_json, encode_record, record_digest,
    strict_json_loads,
)
from piriview.ai.contracts.preparation import SegmentationRecipe


def recipe():
    return SegmentationRecipe(("CT",), ("Aorta",), normalization="training_zscore")


@pytest.mark.parametrize("kind", (
    "dataset", "preprocessing", "augmentation", "training", "validation",
    "model.output", "org.example.processing",
))
def test_unconfigured_stage_roles_and_stable_identity_round_trip(kind):
    stage = PipelineStageSpec("stage-123", kind, "Research stage")
    restored = PipelineStageSpec.from_dict(strict_json_loads(canonical_json(stage)))
    assert restored == stage and restored.stage_id == "stage-123"
    assert restored.kind == kind and restored.configuration is None
    renamed = replace(stage, display_name="Renamed stage")
    assert renamed.stage_id == stage.stage_id and renamed.kind == stage.kind
    assert record_digest(renamed) != record_digest(stage)
    with pytest.raises(FrozenInstanceError):
        stage.stage_id = "another-id"


def test_typed_configuration_reference_and_detached_canonical_serialization():
    configuration = recipe()
    stage = PipelineStageSpec("prep-1", "preprocessing", "Préparation", configuration)
    assert stage.configuration is configuration
    encoded = canonical_json(stage)
    payload = strict_json_loads(encoded)
    assert payload["configuration"]["type"] == "segmentation_recipe"
    assert payload["configuration"]["value"]["channels"] == ["CT"]
    restored = PipelineStageSpec.from_dict(payload)
    assert restored == stage and restored.configuration == configuration
    assert canonical_json(restored) == encoded
    assert record_digest(restored) == record_digest(stage)
    reordered = dict(reversed(tuple(payload.items())))
    assert canonical_json(PipelineStageSpec.from_dict(reordered)) == encoded
    payload["configuration"]["value"]["labels"].append("Other")
    assert stage.configuration.labels == ("Aorta",)
    assert restored.configuration.labels == ("Aorta",)
    with pytest.raises(FrozenInstanceError):
        stage.configuration.normalization = "none"
    with pytest.raises(TypeError, match="Unsupported AI contract record"):
        encode_record(stage)  # Internal stage values do not change existing AI formats.


@pytest.mark.parametrize("field,value", (
    ("stage_id", ""), ("stage_id", None), ("stage_id", "list position 0"),
    ("stage_id", "../outside"), ("stage_id", "con"), ("stage_id", "A"),
    ("stage_id", "s" * 129), ("kind", ""), ("kind", 1),
    ("kind", "unknown role"), ("kind", "../plugin"),
    ("display_name", ""), ("display_name", " "), ("display_name", " padded"),
    ("display_name", "line\nbreak"), ("display_name", None),
    ("display_name", "n" * 257),
))
def test_invalid_core_fields_fail_direct_and_serialized_construction(field, value):
    fields = dict(stage_id="prep-1", kind="preprocessing", display_name="Preparation")
    with pytest.raises(ContractError):
        PipelineStageSpec(**{**fields, field: value})
    payload = PipelineStageSpec(**fields).to_dict()
    payload[field] = value
    with pytest.raises(ContractError):
        PipelineStageSpec.from_dict(payload)


@pytest.mark.parametrize("configuration", ({}, {"normalization": "none"}, object(), lambda: None))
def test_configuration_cannot_be_widget_dictionary_or_runtime_object(configuration):
    with pytest.raises(ContractError, match="typed SegmentationRecipe"):
        PipelineStageSpec("prep-1", "preprocessing", "Preparation", configuration)


@pytest.mark.parametrize("kind", ("dataset", "augmentation", "training", "validation"))
def test_existing_recipe_is_not_reinterpreted_as_another_stage_configuration(kind):
    with pytest.raises(ContractError, match="only a preprocessing"):
        PipelineStageSpec("stage-1", kind, "Stage", recipe())
    payload = PipelineStageSpec("prep-1", "preprocessing", "Preparation", recipe()).to_dict()
    payload["kind"] = kind
    with pytest.raises(ContractError, match="only a preprocessing"):
        PipelineStageSpec.from_dict(payload)


@pytest.mark.parametrize("version", (True, 1.0, "1", 0, 2, None))
def test_unknown_or_ambiguous_stage_schema_is_rejected(version):
    payload = PipelineStageSpec("stage-1", "training", "Training").to_dict()
    payload["schema_version"] = version
    with pytest.raises(ContractError, match="schema 1"):
        PipelineStageSpec.from_dict(payload)


@pytest.mark.parametrize("field", ("stage_id", "kind", "display_name", "configuration", "schema_version"))
def test_serialized_core_fields_are_required(field):
    payload = PipelineStageSpec("stage-1", "training", "Training").to_dict()
    del payload[field]
    with pytest.raises(ContractError, match="Missing required"):
        PipelineStageSpec.from_dict(payload)


@pytest.mark.parametrize("field", ("worker", "progress", "dataset", "previous", "ports", "enabled"))
def test_runtime_payload_dataset_copies_and_premature_connections_are_not_fields(field):
    payload = PipelineStageSpec("stage-1", "augmentation", "Training augmentation").to_dict()
    payload[field] = {}
    with pytest.raises(ContractError, match="Unknown field"):
        PipelineStageSpec.from_dict(payload)


@pytest.mark.parametrize("configuration", (
    [], {}, {"type": "nnunet", "value": {}},
    {"type": "segmentation_recipe", "value": {}, "callback": "run"},
    {"type": "segmentation_recipe", "value": None},
))
def test_invalid_configuration_envelopes_fail_closed(configuration):
    payload = PipelineStageSpec("prep-1", "preprocessing", "Preparation").to_dict()
    payload["configuration"] = configuration
    with pytest.raises(ValueError):
        PipelineStageSpec.from_dict(payload)


def test_existing_typed_configuration_validation_is_preserved():
    payload = PipelineStageSpec("prep-1", "preprocessing", "Preparation", recipe()).to_dict()
    payload["configuration"]["value"]["normalization"] = "unimplemented-plugin"
    with pytest.raises(ValueError, match="Unsupported preprocessing"):
        PipelineStageSpec.from_dict(payload)
    payload["configuration"]["value"] = recipe().to_dict()
    payload["configuration"]["value"]["schema_version"] = True
    with pytest.raises(ValueError, match="recipe version"):
        PipelineStageSpec.from_dict(payload)


def test_fresh_process_stage_construction_is_headless_and_starts_no_workers():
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
            raise AssertionError('Forbidden stage dependency: ' + fullname)
sys.meta_path.insert(0, Guard())
def forbidden(*args, **kwargs):
    raise AssertionError('Stage construction must not start workers')
subprocess.Popen = forbidden
threading.Thread.start = forbidden
from piriview.ai.contracts import PipelineStageSpec, canonical_json, strict_json_loads
from piriview.ai.contracts.preparation import SegmentationRecipe
for kind in ('dataset', 'augmentation', 'training', 'org.example.processing'):
    stage = PipelineStageSpec('stage-1', kind, 'Stage')
    assert PipelineStageSpec.from_dict(strict_json_loads(canonical_json(stage))) == stage
prep = PipelineStageSpec('prep-1', 'preprocessing', 'Preparation',
                         SegmentationRecipe(('CT',), ('Aorta',)))
assert PipelineStageSpec.from_dict(strict_json_loads(canonical_json(prep))) == prep
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src") + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run([sys.executable, "-c", script], env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
