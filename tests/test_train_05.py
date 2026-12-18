"""Plan-driven configurations, case identities, packages and whole-case outputs."""
from copy import deepcopy
from dataclasses import replace
import json
from unittest.mock import Mock

import numpy as np
import pytest

from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.nnunet_catalog import resolve_configuration
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.results import ExperimentResultsService
from piriview.ai.experiments.state import ExperimentState
from piriview.ai.contracts import decode_record
from piriview.ai.execution.preflight import component_problems
from piriview.ai.registry_presentation import registry_text
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime.qualification import review_model
from piriview.ai.postprocessing import PostprocessingOperation, PostprocessingRecipe
from piriview.ai.training.augmentation import AugmentationConfiguration, Operation
from piriview.ai.training.array_augmentation import apply_recipe
from piriview.ui.ai_experiment import AIExperimentDialog
from test_train_02a import _runtime
from test_train_02c import configured
from test_train_02h import completed, ready_draft
from test_train_02e import wait
from test_train_04 import app, dispose, install_processing  # noqa: F401
from test_ai_execution_preflight import fixture_payload
from test_ai_prediction import prediction_service, PredictionProcess, source  # noqa: F401
from test_ai_runtime import wait as wait_prediction


def plans(names=("3d_fullres", "2d", "3d_lowres")):
    record = fixture_payload()[1]
    base = record["configurations"]["3d_fullres"]
    record.update(plans_name="nnUNetPlans", transpose_forward=[0, 1, 2], transpose_backward=[0, 1, 2])
    record["configurations"] = {}
    for name in names:
        item = deepcopy(base)
        dimensions = 2 if name == "2d" else 3
        item.update(patch_size=[8] * dimensions, spacing=[2.] * dimensions,
                    batch_size=7 if name == "2d" else 3 if name == "3d_lowres" else 2,
                    data_identifier="nnUNetPlans_" + name)
        record["configurations"][name] = item
    return record


def representation(state, record=None, version="2.8.1"):
    backend = NNUNetBackendAdapter()
    workspace = backend.materialize(state.dataset, state.pipeline, backend_version=version)
    settings = read_single_model_pipeline(state.pipeline)[2]
    root = workspace.preprocessed / workspace.dataset_folder
    root.mkdir(exist_ok=True)
    (root / "nnUNetPlans.json").write_text(json.dumps(record or plans()), encoding="utf-8")
    (root / "dataset.json").write_text("{}")
    images = root / (record or plans())["configurations"][settings.configuration]["data_identifier"]
    images.mkdir(exist_ok=True)
    for case in (*workspace.train_cases, *workspace.validation_cases):
        (images / (case + ".npz")).write_bytes(b"native-image-fixture")
    backend.mark_preprocessed(workspace, settings)
    return workspace, settings


@pytest.mark.parametrize("names", [("3d_fullres",), ("2d", "3d_fullres"), ("3d_fullres", "3d_lowres")])
def test_catalog_only_generated_configurations_and_selected_values(tmp_path, names):
    state = configured(tmp_path)
    record = plans(names)
    workspace, _ = representation(state, record)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    catalog = engine.configuration_catalog(state.dataset, state.pipeline)
    assert {m.configuration for m in catalog} == set(names)
    assert next(m for m in catalog if m.configuration == '3d_fullres').state == 'Ready'
    for item in catalog:
        assert dict(item.plan)['batch_size'] == record['configurations'][item.configuration]['batch_size']
        if item.configuration != '3d_fullres':
            assert item.state == 'Preprocessing required'
    assert workspace.root.exists()


def test_catalog_inheritance_cascade_unknown_invalid_and_cache(tmp_path, monkeypatch):
    state = configured(tmp_path)
    record = plans()
    record['configurations']['3d_cascade_fullres'] = dict(inherits_from='3d_fullres', previous_stage='3d_lowres')
    record['configurations']['future_configuration'] = dict(inherits_from='3d_fullres')
    workspace, _ = representation(state, record)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    original = engine.backend._read_plans
    reader = Mock(wraps=original)
    monkeypatch.setattr(engine.backend, '_read_plans', reader)
    rows = engine.configuration_catalog(state.dataset, state.pipeline)
    count = reader.call_count
    assert engine.configuration_catalog(state.dataset, state.pipeline) is rows
    assert reader.call_count == count
    images = workspace.preprocessed / workspace.dataset_folder / 'nnUNetPlans_3d_fullres'
    next(images.glob('*.npz')).unlink()
    changed = engine.configuration_catalog(state.dataset, state.pipeline)
    assert next(m for m in changed if m.configuration == '3d_fullres').state == 'Preprocessing required'
    cascade = next(m for m in rows if m.configuration == '3d_cascade_fullres')
    assert not cascade.supported and 'previous stage 3d_lowres' in cascade.reason
    assert not next(m for m in rows if m.configuration == 'future_configuration').supported
    record['configurations']['2d']['spacing'] = [0, 1]
    path = workspace.preprocessed / workspace.dataset_folder / 'nnUNetPlans.json'
    path.write_text(json.dumps(record))
    newer = engine.configuration_catalog(state.dataset, state.pipeline)
    assert next(m for m in newer if m.configuration == '2d').state == 'Invalid / broken'
    with pytest.raises(ValueError, match='Circular'):
        resolve_configuration({'configurations': {'a': {'inherits_from': 'b'}, 'b': {'inherits_from': 'a'}}}, 'a')


@pytest.mark.parametrize('configuration', ['2d', '3d_lowres'])
def test_configuration_specific_cache_case_partition_identity_and_reopen(tmp_path, configuration):
    state = configured(tmp_path)
    first, original = representation(state)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    execution = TrainingExecutionService(engine.runtime_service, engine=engine)
    try:
        old_identity = execution.results_context(state).identity
        partition = state.configuration.fold_plan
        task = state.configuration.task
        augmentation = original.augmentation
        state.set_training_settings(replace(original, configuration=configuration, model_id='nnunet_' + configuration))
        current = read_single_model_pipeline(state.pipeline)[2]
        assert state.configuration.fold_plan is partition and state.configuration.task is task
        assert current.augmentation == augmentation and state.configuration.preparation.recipe.dimensionality == '3d'
        assert execution.results_context(state).identity != old_identity
        assert not engine.preprocessing_status(state.dataset, state.pipeline)[0]
        second, _ = representation(state)
        assert first.root != second.root and first.root.exists()
        assert engine.preprocessing_status(state.dataset, state.pipeline)[0]
        assert engine.planned_batch_size(state.pipeline) == (7 if configuration == '2d' else 3)
        call = engine.prepare('train', state.dataset, state.pipeline)
        assert call.argv[2] == configuration and call.settings.device == 'cpu'
        assert len(engine.output_signature(state.dataset, state.pipeline)) == 1
        assert engine.output_signature(state.dataset, state.pipeline)[0].spatial_dimensions == 3
        document, _, _ = DatasetExperimentsDocument.load(state.dataset)
        document.save(state)
        _, entries, identity = DatasetExperimentsDocument.load(state.dataset)
        restored = ExperimentState(); restored.restore_experiments(state.dataset, entries, identity)
        assert read_single_model_pipeline(restored.pipeline)[2].configuration == configuration
        clone = state.clone_experiment('Configuration comparison')
        assert clone.configuration.fold_plan == partition
        assert execution.results_context(state).identity != old_identity
        assert all(r['state'] == 'pending' for r in execution.fold_records(state))
    finally:
        execution.shutdown()


def test_planning_action_uses_no_pp_and_has_no_training_history_effect(tmp_path):
    state = configured(tmp_path)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    before = engine.configuration_catalog(state.dataset, state.pipeline)
    assert len(before) == 1 and before[0].state == 'Planning required'
    launch = engine.prepare('plan', state.dataset, state.pipeline)
    assert '--no_pp' in launch.argv and launch.argv[0].endswith('nnUNetv2_plan_and_preprocess.exe')
    root = launch.workspace.preprocessed / launch.workspace.dataset_folder
    root.mkdir()
    (root / 'nnUNetPlans.json').write_text(json.dumps(plans()))
    (launch.workspace.root / 'result.json').write_text(json.dumps(dict(operation='plan', protocol=1, returncode=0)))
    assert 'no preprocessing or training' in engine.complete(launch, 0)
    assert not (launch.workspace.root / 'piriview_preprocessed.json').exists()
    assert {m.configuration for m in engine.configuration_catalog(state.dataset, state.pipeline)} == {'2d', '3d_fullres', '3d_lowres'}


def test_foreign_dataset_plans_do_not_advertise_configurations(tmp_path):
    state = configured(tmp_path)
    workspace, _ = representation(state)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    assert len(engine.configuration_catalog(state.dataset, state.pipeline)) == 3
    manifest = workspace.root / 'piriview_train_input.json'
    record = json.loads(manifest.read_text())
    record['dataset_content_sha256'] = '0' * 64
    manifest.write_text(json.dumps(record))
    catalog = engine.configuration_catalog(state.dataset, state.pipeline)
    assert len(catalog) == 1 and not catalog[0].supported
    assert 'different dataset' in catalog[0].reason


def test_training_configuration_ui_saved_selection_units_and_batch_reset(app, tmp_path, monkeypatch):  # noqa: F811
    state = configured(tmp_path); representation(state)
    engine = LocalNNUNetEngine(_runtime(tmp_path)); execution = TrainingExecutionService(engine.runtime_service, engine=engine)
    state.set_training_settings(replace(read_single_model_pipeline(state.pipeline)[2], batch_size=2))
    dialog = AIExperimentDialog(state=state, execution_service=execution)
    dialog._execution_timer.stop()
    try:
        view = dialog.training_setup_view
        from PySide6.QtWidgets import QMessageBox
        monkeypatch.setattr(QMessageBox, 'warning', lambda _parent, _title, message: pytest.fail(message))
        index = next(i for i in range(view.model.count()) if view.model.itemData(i)[1] == 'nnunet_2d')
        view.model.setCurrentIndex(index)
        assert view.batch_size.value() == 0 and view.dirty
        assert 'whole 3D cases' in view.configuration_summary.text()
        assert '7' in view.planned_batch.text()
        view.batch_size.setValue(1)  # A fresh explicit override is allowed.
        assert view.save_settings()
        settings = read_single_model_pipeline(state.pipeline)[2]
        assert settings.configuration == '2d' and settings.batch_size == 1
        assert view.configuration.text() == '2d'
    finally:
        dialog.training_setup_view.dirty = False
        dispose(dialog, app)


@pytest.mark.parametrize('configuration', ['2d', '3d_lowres'])
def test_configuration_candidate_package_and_semantic_drafts_are_preserved(tmp_path, configuration):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        original = read_single_model_pipeline(state.pipeline)[2]
        old_records = execution.fold_records(state)
        state.set_training_settings(replace(original, configuration=configuration, model_id='nnunet_' + configuration))
        newer, report = results.inspect(state)
        assert report['completed'] == 0 and report['aggregate'] == {}
        assert results.draft(newer)['fields'] == draft['fields']
        assert ExperimentResultsService(execution, registry).draft(newer)['fields'] == draft['fields']
        assert context.root.exists() and all(r['state'] == 'completed' for r in old_records)
        # Use owned lightweight fold fixtures for the selected configuration; no GPU training.
        representation(state)
        execution.start_folds(state, mode='all'); wait(execution)
        assert execution.snapshot().state == 'succeeded', execution.snapshot()
        new_context = execution.results_context(state)
        for binding in new_context.folds:
            _, _, model = engine._training_locations(state.dataset, binding.pipeline)
            model.parent.mkdir(parents=True, exist_ok=True)
            record = plans()
            (model.parent / 'plans.json').write_text(json.dumps(record))
            metadata = fixture_payload()[2]
            recipe = state.configuration.preparation.recipe
            metadata['labels'] = {'background': 0, **{name: i for i, name in enumerate(recipe.labels, 1)}}
            metadata['channel_names'] = {str(i): 'PiriViewZScore_' + name for i, name in enumerate(recipe.channels)}
            (model.parent / 'dataset.json').write_text(json.dumps(metadata))
        new_context, report = results.inspect(state)
        draft = ready_draft(results, new_context)
        configured_recipe = PostprocessingRecipe((PostprocessingOperation('segmentation', (1,)),))
        draft = results.save_postprocessing(state, new_context, draft, configured_recipe)
        target = results.save_model(state, draft, tmp_path / 'configuration-model')
        record = decode_record((target / 'model.json').read_bytes())
        entry = results.register(state, results.draft(new_context))
        assert registry.load_record(entry.install_id) == record
        component = record.components[0]
        assert component.adapter.settings['configuration'] == configuration
        assert component.inputs[0].spatial_dimensions == component.outputs[0].spatial_dimensions == 3
        assert len(component.outputs) == 1 and component.postprocessing == configured_recipe
        assert not component_problems(component)
        assert 'Configuration:' in registry_text(record.registry_metadata.details)
        state.clone_experiment('Semantic comparison')
        cloned_context, cloned_report = results.inspect(state)
        assert cloned_report['completed'] == 0
        assert results.draft(cloned_context)['fields'] == draft['fields']
    finally:
        execution.shutdown()


@pytest.mark.parametrize('configuration', ['2d', '3d_lowres'])
def test_registered_configuration_automatic_multifold_then_one_volume_lcc(prediction_service, monkeypatch, configuration):  # noqa: F811
    service, registry, old = prediction_service
    entry = install_processing(registry, old, multifold=True)
    package = registry.load_record(entry.install_id)
    component = package.components[0]
    updated = component.to_dict(); updated['adapter']['configuration'] = configuration
    component = type(component).from_dict(updated, '/component')
    source_files = {a.artifact_id: entry.managed_path / a.path for a in component.artifacts}
    # Resolve a new immutable version/managed plans, preserving scalar CT review.
    manifest = package.to_dict(); manifest['model_version'] = 'config-' + configuration
    manifest['components'] = [component.to_dict()]
    # Rebuild metadata artifact hash so the exact plan remains self-describing.
    record = json.loads(source_files['segment.plans'].read_text()) if 'segment.plans' in source_files else json.loads(next(source_files[a.artifact_id].read_text() for a in component.artifacts if a.role == 'plans'))
    selected = deepcopy(record['configurations']['3d_fullres'])
    selected['patch_size'] = [8] * (2 if configuration == '2d' else 3)
    record['configurations'][configuration] = selected
    directory = registry.root / ('fixture-plan-' + configuration)
    directory.mkdir()
    plan_path = directory / 'plans.json'; plan_path.write_text(json.dumps(record))
    import hashlib
    for artifact in manifest['components'][0]['artifacts']:
        if artifact['role'] == 'plans':
            artifact.update(size_bytes=plan_path.stat().st_size, sha256=hashlib.sha256(plan_path.read_bytes()).hexdigest())
            source_files[artifact['artifact_id']] = plan_path
    entry = registry.register_package(type(package).from_dict(manifest), source_files)
    registry.set_enabled(entry.install_id, True)
    captured = []
    class Process(PredictionProcess):
        def __init__(self, argv, cwd, env, **options):
            captured.append(json.loads((cwd / 'request.json').read_text()))
            super().__init__(argv, cwd, env, **options)
    monkeypatch.setattr(runtime, 'OwnedProcess', Process)
    review = review_model(registry, entry.install_id, 'segment')
    job = wait_prediction(service, service.submit_prediction(registry, review, source(service.prediction_epoch),
        trusted=True, expected_config=service.configuration()))
    assert job.state == 'succeeded', job.message
    prediction_request = next(r for r in captured if r.get('source'))
    assert prediction_request['model']['component']['adapter']['configuration'] == configuration
    assert prediction_request['source']['shape'] == [3, 4, 5]
    pending = service.pending_predictions(job.job_id)
    assert len(pending) == 1 and pending[0].labels.values.shape == (3, 4, 5)
    assert job.result['postprocessing']['position'] == 'after_engine_logical_output'


@pytest.mark.parametrize('mode', ['engine_default', 'none', 'custom'])
def test_augmentation_modes_and_2d_alignment(mode):
    from piriview.ai.training.nnunet_augmentation import validate_local
    configuration = AugmentationConfiguration(mode=mode, operations=(Operation('rotation', 1., {'degrees': [0, 0]}),))
    validate_local(configuration, dimensions=2)
    if mode != 'engine_default':
        image = np.zeros((1, 12, 12), np.float32); image[:, 3:7, 3:7] = 1
        labels = image.astype(np.int16)
        out, seg = apply_recipe(configuration, image, labels, np.random.default_rng(12))
        assert np.array_equal(out, seg)
    with pytest.raises(ValueError, match='2D/3D'):
        validate_local(configuration, dimensions=4)
