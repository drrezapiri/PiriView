"""TRAIN-00C shared ownership, coherent references and runtime-free conversion."""
from dataclasses import FrozenInstanceError, replace
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from piriview.ai.experiments import (DatasetVerification, ExperimentConfiguration,
                                   ExperimentState, import_portable_dataset)
from piriview.ai.contracts import PipelineSpec
from piriview.batch.package import export_dataset_package
from test_batch_experiment import dataset
from test_ai_pipeline import branching


def test_optional_pipeline_uses_existing_owner_and_preserves_legacy_bytes():
    state = ExperimentState()
    assert state.pipeline is None
    assert state.configuration.to_dict() == {'dataset': None, 'preparation': None}
    pipeline = PipelineSpec('research', 'Research')
    old = state.configuration
    state.set_pipeline(pipeline)
    assert state.configuration.pipeline is state.pipeline is pipeline
    assert old.pipeline is None
    restored = ExperimentConfiguration.from_dict(json.loads(json.dumps(state.configuration.to_dict())))
    assert restored == state.configuration and restored.pipeline == pipeline
    state.set_pipeline(None)
    assert state.configuration == old
    explicit_none = {**old.to_dict(), 'pipeline': None}
    assert ExperimentConfiguration.from_dict(explicit_none).to_dict() == old.to_dict()


def test_pipeline_commits_preserve_dataset_preparation_and_verification(input_and_options):
    imported, options = input_and_options
    state = ExperimentState(ExperimentConfiguration(imported, options))
    assert state.record_verification(imported, succeeded=True)
    pipeline = branching()
    state.set_pipeline(pipeline)
    assert state.dataset is imported and state.configuration.preparation is options
    assert state.verification is DatasetVerification.VERIFIED
    captured = state.configuration
    with pytest.raises(ValueError, match='typed PipelineSpec'):
        state.set_pipeline({})
    assert state.configuration is captured and state.pipeline is pipeline
    assert state.verification is DatasetVerification.VERIFIED
    restored = ExperimentConfiguration.from_dict(state.configuration.to_dict(), dataset=imported)
    assert restored.dataset is imported and restored.pipeline == pipeline
    assert len(restored.pipeline.connections) == 3
    with pytest.raises(ValueError, match='same explicitly imported'):
        ExperimentConfiguration.from_dict(state.configuration.to_dict())
    state.set_preparation(replace(options, seed=23))
    assert state.pipeline is pipeline and state.configuration.preparation.seed == 23
    assert captured.preparation is options
    state.set_pipeline(None)
    assert state.dataset is imported and state.configuration.preparation.seed == 23


def test_input_changes_retain_unbound_structure_and_clear_input_bound_preparation(input_and_options):
    imported, options = input_and_options
    pipeline = PipelineSpec('research', 'Research')
    state = ExperimentState(ExperimentConfiguration(imported, options, pipeline))
    state.set_dataset(import_portable_dataset(imported.path))
    assert state.pipeline is pipeline and state.configuration.preparation is options
    from shutil import copytree
    different_path = imported.path.with_name('other-portable')
    copytree(imported.path, different_path)
    different_input = import_portable_dataset(different_path)
    state.set_dataset(different_input)
    assert state.dataset is different_input and state.pipeline is pipeline
    assert state.configuration.preparation is None
    state.set_dataset(None)
    assert state.pipeline is pipeline and state.dataset is None
    assert state.configuration.preparation is None and state.verification is DatasetVerification.NOT_CHECKED
    state.set_dataset(imported)
    assert state.pipeline is pipeline and state.configuration.preparation is None


@pytest.mark.parametrize('value', ({}, [], 'pipeline', {'schema_version': 2}))
def test_invalid_pipeline_payloads_fail_without_replacing_root_configuration(value):
    state = ExperimentState()
    captured = state.configuration
    with pytest.raises(ValueError):
        ExperimentConfiguration.from_dict({**captured.to_dict(), 'pipeline': value})
    assert state.configuration is captured and state.pipeline is None


def test_direct_pipeline_configuration_requires_immutable_typed_spec():
    with pytest.raises(ValueError, match='typed PipelineSpec'):
        ExperimentConfiguration(pipeline={})


@pytest.fixture
def input_and_options(tmp_path):
    c, path, _, options = dataset(tmp_path, count=2)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    imported = import_portable_dataset(package.root)
    options = replace(options, seed=17, device='cuda:0', recipe=replace(options.recipe,
        normalization='training_zscore', augmentation='training_mirror'))
    return imported, options


def test_empty_experiment_has_no_dataset_or_execution_resources():
    state = ExperimentState()
    assert state.dataset is None and state.configuration.preparation is None
    assert state.verification is DatasetVerification.NOT_CHECKED
    encoded = json.loads(json.dumps(state.configuration.to_dict()))
    assert ExperimentConfiguration.from_dict(encoded) == state.configuration
    with pytest.raises(ValueError, match='validated ExperimentConfiguration'):
        ExperimentState(object())


def test_shared_input_and_configuration_are_authoritative(input_and_options):
    imported, options = input_and_options
    state = ExperimentState()
    dataset_view, setup_view = state, state
    dataset_view.set_dataset(imported)
    setup_view.set_preparation(options)
    assert state.configuration.dataset is imported
    assert state.dataset.snapshot is imported.snapshot
    assert state.dataset.locations is imported.locations
    assert dataset_view.configuration.preparation is options
    assert options.recipe.augmentation == 'training_mirror'
    assert options.recipe.normalization == 'training_zscore'
    assert options.seed == 17 and options.device == 'cuda:0'
    assert options.cases == setup_view.configuration.preparation.cases
    with pytest.raises(AttributeError):
        state.dataset = None
    with pytest.raises(FrozenInstanceError):
        state.configuration.preparation = None
    replacement = replace(options, seed=23)
    setup_view.set_preparation(replacement)
    assert dataset_view.configuration.preparation is replacement
    assert options.seed == 17  # A captured configuration stays stable for later workers.


def test_runtime_verification_is_not_restored_or_serialized(input_and_options):
    imported, options = input_and_options
    config = ExperimentConfiguration(imported, options)
    state = ExperimentState(config)
    before = config.to_dict()
    assert ExperimentConfiguration.from_dict(before, dataset=imported) == config
    assert state.record_verification(imported, succeeded=True)
    assert state.verification is DatasetVerification.VERIFIED
    assert state.record_verification(imported, succeeded=False)
    assert state.verification is DatasetVerification.FAILED
    assert state.configuration is config and config.to_dict() == before
    encoded = json.loads(json.dumps(before))
    restored = ExperimentConfiguration.from_dict(encoded, dataset=imported)
    assert restored == config and restored.dataset is imported
    assert restored.preparation == options
    assert ExperimentState(restored).verification is DatasetVerification.NOT_CHECKED
    assert 'snapshot' not in encoded['dataset']
    assert imported.snapshot.metadata == restored.dataset.snapshot.metadata
    encoded['preparation']['seed'] = 99
    assert config.preparation.seed == 17


@pytest.mark.parametrize('field,value', (
    ('path', '/a/different/input'), ('dataset_id', 'different'), ('revision', True),
    ('content_sha256', '0' * 64), ('manifest_sha256', '0' * 64),
    ('package_schema_version', 4),
))
def test_restoration_rejects_changed_input_identity(input_and_options, field, value):
    imported, options = input_and_options
    encoded = ExperimentConfiguration(imported, options).to_dict()
    encoded['dataset'][field] = value
    with pytest.raises(ValueError, match='same explicitly imported Dataset'):
        ExperimentConfiguration.from_dict(encoded, dataset=imported)


def test_restoration_cannot_resolve_or_trust_input_without_import(input_and_options):
    imported, options = input_and_options
    encoded = ExperimentConfiguration(imported, options).to_dict()
    with pytest.raises(ValueError, match='same explicitly imported Dataset'):
        ExperimentConfiguration.from_dict(encoded)
    with pytest.raises(ValueError, match='independently imported portable'):
        ExperimentConfiguration.from_dict(encoded, dataset=object())
    encoded['runtime'] = object()
    with pytest.raises(ValueError, match='Unsupported experiment configuration fields'):
        ExperimentConfiguration.from_dict(encoded, dataset=imported)
    with pytest.raises(ValueError, match='independently imported portable'):
        ExperimentConfiguration(replace(imported, manifest_sha256=None))


@pytest.mark.parametrize('change,match', (
    ({'case_id': 'foreign-case'}, 'case outside'),
    ({'segmentation_id': 'foreign-mask'}, 'segmentation outside'),
))
def test_invalid_preparation_leaves_committed_state_unchanged(input_and_options, change, match):
    imported, options = input_and_options
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.record_verification(imported, succeeded=True)
    previous = state.configuration
    invalid = replace(options, cases=(replace(options.cases[0], **change), *options.cases[1:]))
    with pytest.raises(ValueError, match=match):
        state.set_preparation(invalid)
    assert state.configuration is previous
    assert state.verification is DatasetVerification.VERIFIED
    with pytest.raises(ValueError, match='validated ExperimentOptions'):
        state.set_preparation(object())
    assert state.configuration is previous


def test_changing_input_clears_bound_configuration_and_ignores_late_status(input_and_options):
    imported, options = input_and_options
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.record_verification(imported, succeeded=True)
    previous = state.configuration
    with pytest.raises(ValueError, match='independently imported portable'):
        state.set_dataset(object())
    assert state.configuration is previous and state.verification is DatasetVerification.VERIFIED
    reimported = import_portable_dataset(imported.path)
    state.set_dataset(reimported)
    assert state.configuration.preparation is options
    assert state.verification is DatasetVerification.NOT_CHECKED
    assert not state.record_verification(imported, succeeded=False)
    state.set_dataset(None)
    assert state.dataset is None and state.configuration.preparation is None
    assert not state.record_verification(reimported, succeeded=True)
    assert state.verification is DatasetVerification.NOT_CHECKED
    with pytest.raises(ValueError, match='Preparation requires a Dataset'):
        state.set_preparation(options)


def test_distinct_portable_location_resets_preparation(input_and_options):
    imported, options = input_and_options
    state = ExperimentState(ExperimentConfiguration(imported, options))
    # A separately imported location is a distinct input, even for identical bytes.
    from shutil import copytree
    new_path = imported.path.with_name('second-portable')
    copytree(imported.path, new_path)
    state.set_dataset(import_portable_dataset(new_path))
    assert state.configuration.preparation is None
    assert state.dataset.path == new_path


def test_preparation_conversion_keeps_existing_validation(input_and_options):
    imported, options = input_and_options
    encoded = ExperimentConfiguration(imported, options).to_dict()
    encoded['preparation']['seed'] = -1
    with pytest.raises(ValueError, match='Seed must be an integer'):
        ExperimentConfiguration.from_dict(encoded, dataset=imported)
    excluded = replace(options, cases=(replace(options.cases[0], segmentation_id='',
        partition='excluded', exclusion_reason='Not suitable'), options.cases[1]))
    assert ExperimentConfiguration(imported, excluded).preparation is excluded


def test_headless_state_and_conversion_without_workspace_or_ui(input_and_options):
    imported, options = input_and_options
    script = '''
import importlib.abc, json, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if any(fullname == p or fullname.startswith(p + '.') for p in
               ('PySide6', 'piriview.ui', 'piriview.app', 'torch', 'nnunetv2')):
            raise AssertionError('Forbidden dependency: ' + fullname)
sys.meta_path.insert(0, Block())
from piriview.ai.experiments import ExperimentState, ExperimentConfiguration, import_portable_dataset
from piriview.ai.contracts.preparation import ExperimentOptions
from piriview.batch.storage import BatchStore
def forbidden(*args, **kwargs):
    raise AssertionError('Batch Workspace constructed')
BatchStore.__init__ = forbidden
state = ExperimentState()
data = import_portable_dataset(sys.argv[1])
state.set_dataset(data)
state.set_preparation(ExperimentOptions.from_dict(json.loads(sys.argv[2])))
state.record_verification(data, succeeded=True)
encoded = json.loads(json.dumps(state.configuration.to_dict()))
assert ExperimentConfiguration.from_dict(encoded, dataset=data) == state.configuration
assert state.configuration.preparation.recipe.augmentation == 'training_mirror'
'''
    env = dict(os.environ)
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1] / 'src') + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run([sys.executable, '-c', script, str(imported.path), json.dumps(options.to_dict())],
                            env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr
