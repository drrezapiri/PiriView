"""Saved batch override, isolated effective plans and bounded live TRAIN logs."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_import_ui import app  # noqa: F401
from test_train_02a import _prepared, _runtime, _wait_after

from piriview.ai.contracts import PipelineSpec, TrainingStageConfiguration
from piriview.ai.experiments import ExperimentState, ExperimentConfiguration
from piriview.ai.experiments.document import ExperimentDocument
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.log import TrainingLogReader, LOG_CHUNK_BYTES, LOG_TAIL_BYTES, runtime_failure_message
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.pipeline import NNUNetTrainingSettings, build_single_model_pipeline, read_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService, TrainingJobSnapshot
from piriview.ui.ai_experiment import AIExperimentDialog


def plans_output(workspace):
    folder = workspace.preprocessed / workspace.dataset_folder
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'nnUNetPlans.json'
    path.write_text(json.dumps({'plans_name': 'nnUNetPlans', 'dataset_name': workspace.dataset_folder,
        'configurations': {'3d_fullres': {'batch_size': 2, 'data_identifier': 'nnUNetPlans_3d_fullres',
            'patch_size': [96, 160, 160], 'spacing': [1., 1., 1.], 'normalization_schemes': ['ZScoreNormalization']},
            '2d': {'batch_size': 12}}}))
    (folder / 'dataset.json').write_text('{}')
    return path


@pytest.mark.parametrize('value', [0, -1, 129, True, 1.5, '1'])
def test_batch_size_invalid_values_fail_before_runtime(tmp_path, value):
    _, _, _, _, settings = _prepared(tmp_path)
    with pytest.raises(ValueError, match='Batch size'):
        replace(settings, batch_size=value)


def test_batch_size_pipeline_and_companion_round_trip_preserves_old_automatic(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    assert 'batch_size' not in settings.to_stage_configuration().parameters
    assert NNUNetTrainingSettings.from_stage_configuration(settings.to_stage_configuration()).batch_size is None
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.configure_single_model(replace(settings, batch_size=1))
    encoded = state.pipeline.to_json()
    assert read_single_model_pipeline(PipelineSpec.from_json(encoded))[2].batch_size == 1
    document, _ = ExperimentDocument.load(imported)
    document.save(state.configuration)
    _, restored = ExperimentDocument.load(imported)
    assert read_single_model_pipeline(restored.pipeline)[2].batch_size == 1
    state.set_preparation(replace(options, seed=19))
    assert read_single_model_pipeline(state.pipeline)[2].batch_size == 1
    parameters = dict(settings.to_stage_configuration().parameters, unexpected=1)
    with pytest.raises(ValueError, match='Unsupported'):
        NNUNetTrainingSettings.from_stage_configuration(TrainingStageConfiguration('nnunet.v2', parameters))


def test_batch_override_keeps_preprocessing_plan_and_data_and_has_separate_model_namespace(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    adapter = NNUNetBackendAdapter()
    workspace = adapter.materialize(imported, pipeline)
    source = plans_output(workspace)
    adapter.mark_preprocessed(workspace, settings)
    original = source.read_bytes()
    marker = (workspace.root / 'piriview_preprocessed.json').read_bytes()
    assert adapter.planned_batch_size(settings) == 2
    assert adapter.prepare_training_plan(workspace, settings) == 'nnUNetPlans'
    assert not list(source.parent.glob('PiriViewBatch*'))
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    overridden = replace(settings, batch_size=1)
    launch = engine.prepare('train', imported, build_single_model_pipeline(imported, options, overridden))
    assert launch.argv[launch.argv.index('-p') + 1] == 'PiriViewBatch1'
    assert launch.environment['PYTHONUNBUFFERED'] == '1'
    derived = source.with_name('PiriViewBatch1.json')
    value = json.loads(derived.read_bytes())
    expected = json.loads(original)
    expected['plans_name'] = 'PiriViewBatch1'
    expected['configurations']['3d_fullres']['batch_size'] = 1
    assert value == expected
    evidence = json.loads(derived.with_suffix('.piriview.json').read_bytes())
    assert evidence['batch_size'] == 1 and evidence['planned_batch_size'] == 2
    assert source.read_bytes() == original and (workspace.root / 'piriview_preprocessed.json').read_bytes() == marker
    adapter.require_preprocessed(workspace, overridden)
    assert adapter.prepare_training_plan(workspace, overridden) == 'PiriViewBatch1'
    value['configurations']['3d_fullres']['batch_size'] = 4
    derived.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='Derived batch-size plan changed'):
        adapter.prepare_training_plan(workspace, overridden)
    assert source.read_bytes() == original


def test_batch_override_handoff_reaches_owned_process_without_widget_configuration(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    settings = replace(settings, batch_size=1)
    pipeline = build_single_model_pipeline(imported, options, settings)
    adapter = NNUNetBackendAdapter()
    workspace = adapter.materialize(imported, pipeline)
    plans_output(workspace)
    adapter.mark_preprocessed(workspace, settings)
    calls = []
    class Process:
        def __init__(self, argv, cwd, env, **limits):
            request = json.loads((cwd / 'request.json').read_text())
            calls.append(request['argv'])
            (cwd / 'result.json').write_text(json.dumps({'protocol': 1, 'operation': 'train', 'returncode': 0}))
        def poll(self): return 0
        def stop(self): pass
        def close(self): pass
    service = TrainingExecutionService(_runtime(tmp_path), process_factory=Process)
    assert _wait_after(service, lambda: service.start_training(imported, pipeline)).state == 'succeeded'
    assert calls[0][calls[0].index('-p') + 1] == 'PiriViewBatch1'


def test_log_reader_follows_utf8_append_truncation_and_path_switch(tmp_path):
    path = tmp_path / 'nnunet.log'
    reader = TrainingLogReader()
    assert reader.read(path) == ('', True)
    path.write_bytes(b'Epoch 0\n' + '\u00e9'.encode()[:1])
    assert reader.read(path) == ('Epoch 0\n', True)
    with path.open('ab') as stream:
        stream.write('\u00e9'.encode()[1:] + b' finished\n')
    assert reader.read(path) == ('\u00e9 finished\n', False)
    assert reader.read(path) == ('', False)
    path.write_text('new')
    assert reader.read(path) == ('new', True)
    replacement = tmp_path / 'replacement.log'
    replacement.write_text('other attempt')
    replacement.replace(path)
    assert reader.read(path) == ('other attempt', True)
    assert reader.read(None) == ('', True)


def test_log_reader_bounds_reads_and_skips_old_output(tmp_path):
    path = tmp_path / 'large.log'
    path.write_bytes(b'x' * (LOG_TAIL_BYTES * 4))
    reader = TrainingLogReader()
    text, reset = reader.read(path)
    assert reset and text.startswith('[Earlier log output omitted')
    assert len(text) < LOG_CHUNK_BYTES + 100
    assert reader.offset == path.stat().st_size - LOG_TAIL_BYTES + LOG_CHUNK_BYTES


def test_failure_message_recognizes_current_cuda_error_without_reusing_old_error(tmp_path):
    path = tmp_path / 'nnunet.log'
    path.write_text('=== train ===\ntorch.OutOfMemoryError: CUDA out of memory\n')
    assert runtime_failure_message(path, 'train').startswith('CUDA out of memory:')
    assert runtime_failure_message(path, 'train', start_offset=path.stat().st_size).startswith('nnU-Net failed;')
    with path.open('a') as stream:
        stream.write('=== train ===\nRuntimeError: another failure\n')
    assert runtime_failure_message(path, 'train').startswith('nnU-Net failed;')
    assert runtime_failure_message(tmp_path / 'missing', 'train').startswith('nnU-Net failed;')


def test_failed_cuda_job_reports_cause_without_changing_authoritative_configuration(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    settings = replace(settings, batch_size=1)
    pipeline = build_single_model_pipeline(imported, options, settings)
    before = pipeline.to_json()
    adapter = NNUNetBackendAdapter()
    workspace = adapter.materialize(imported, pipeline)
    plans_output(workspace)
    adapter.mark_preprocessed(workspace, settings)
    class Process:
        def __init__(self, argv, cwd, env, **limits):
            (cwd / 'nnunet.log').write_text('=== train ===\ntorch.OutOfMemoryError: CUDA out of memory\n')
        def poll(self): return 1
        def stop(self): pass
        def close(self): pass
    service = TrainingExecutionService(_runtime(tmp_path), process_factory=Process)
    result = _wait_after(service, lambda: service.start_training(imported, pipeline))
    assert result.state == 'failed' and result.message.startswith('CUDA out of memory:')
    assert pipeline.to_json() == before


def test_ui_batch_binding_live_log_pause_copy_save_and_restore(app, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QApplication, QFileDialog
    _, _, imported, options, settings = _prepared(tmp_path)
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.record_verification(imported, succeeded=True)
    state.configure_single_model(settings)
    path = tmp_path / 'nnunet.log'; path.write_text('=== train ===\nEpoch 0\n')
    class Execution:
        def capabilities(self, pipeline):
            from piriview.ai.engine import AIEngineCapabilities, AIComputeDevice
            return AIEngineCapabilities(True, (AIComputeDevice("cuda:0", "Test GPU"),), True)
        def snapshot(self): return TrainingJobSnapshot('train', 'succeeded', 'Training', str(tmp_path), str(path))
        def engine_status(self, pipeline):
            return SimpleNamespace(environment='C:/Local/python.exe', ready=True,
                display_name='Local nnU-Net', engine_id='local_nnunet', message='Ready')
        def planned_batch_size(self, pipeline): return 2
    execution=Execution()
    from piriview.ai.engine import create_engine_registry
    execution.engines=create_engine_registry(_runtime(tmp_path))
    dialog = AIExperimentDialog(state=state, execution_service=execution)
    try:
        setup, run = dialog.training_setup_view, dialog.run_view
        assert setup.batch_size.value() == 0 and setup.planned_batch.text() == '2 · Model plan'
        setup.batch_size.setValue(1)
        assert read_single_model_pipeline(state.pipeline)[2].batch_size is None and setup.dirty
        assert setup.save_settings()
        assert read_single_model_pipeline(state.pipeline)[2].batch_size == 1
        for index in (1, 4, 2): dialog.tabs.setCurrentIndex(index)
        assert setup.batch_size.value() == 1
        assert 'Epoch 0' in run.live_log.toPlainText() and run.live_log.isReadOnly()
        run.pause_log.setChecked(True)
        with path.open('a') as stream: stream.write('train_loss 0.4\n')
        run.refresh_from_state()
        assert 'train_loss' not in run.live_log.toPlainText()
        run.pause_log.setChecked(False); run.refresh_from_state()
        assert 'train_loss 0.4' in run.live_log.toPlainText()
        run.copy_log_button.click()
        assert QApplication.clipboard().text() == run.live_log.toPlainText()
        saved = tmp_path / 'saved.log'
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(saved), ''))
        run.save_log_button.click()
        assert saved.read_bytes() == path.read_bytes()
        setup.batch_size.setValue(0)
        assert setup.save_settings()
        assert read_single_model_pipeline(state.pipeline)[2].batch_size is None
        with path.open('a') as stream: stream.write('x' * (LOG_TAIL_BYTES * 2))
        for _ in range(10): run.refresh_from_state()
        assert run.live_log.document().characterCount() <= LOG_TAIL_BYTES
    finally:
        dialog.deleteLater(); app.processEvents()
