"""TRAIN-PERF-01: lifecycle/call-count assertions, never timing thresholds."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtTest import QTest, QSignalSpy

from piriview.ai.contracts.pipeline import PipelineSpec
from piriview.ai.training import nnunet
from piriview.ai.training.augmentation import AugmentationConfiguration
from piriview.ai.training.pipeline import build_single_model_pipeline, read_single_model_pipeline
from piriview.ai.training.service import TrainingJobSnapshot
from piriview.ui.ai_experiment import AIExperimentDialog
from test_import_ui import app  # noqa: F401
from test_train_02e import fixture
from test_train_02h import completed, ready_draft


@pytest.fixture
def workspace(app, tmp_path):  # noqa: F811
    state, service, engine, _, _ = fixture(tmp_path)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    dialog._execution_timer.stop()
    try:
        yield dialog, state, service, engine
    finally:
        dialog._execution_timer.stop()
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_idle_ticks_tabs_hover_and_advanced_do_no_discovery(workspace, monkeypatch, app):  # noqa: F811
    dialog, state, service, engine = workspace
    calls = []
    def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Idle presentation attempted discovery")
    for owner, name in ((service, 'engine_status'), (service, 'fold_records'),
                        (service, 'preprocessing_status'), (service, 'ensure_engine_diagnostics'),
                        (dialog.results_service, 'inspect'), (dialog.dataset_view, 'save_changes'),
                        (engine, 'deployment_bundle')):
        monkeypatch.setattr(owner, name, forbidden)
    monkeypatch.setattr('piriview.ai.contracts.task.discover_variables', forbidden)
    dialog.show()
    for _ in range(3):
        for index in range(dialog.tabs.count()):
            dialog.tabs.setCurrentIndex(index)
            dialog.poll_execution()
            QTest.mouseMove(dialog.engines_button, QPoint(5, 5))
            app.processEvents()
    # Expanding presentation-only controls must not commit or rediscover state.
    advanced = dialog.augmentation_view.advanced
    if advanced.isCheckable():
        advanced.setChecked(not advanced.isChecked())
    assert not calls


def test_lifecycle_tokens_refresh_once_and_include_diagnostics(workspace, monkeypatch):
    dialog, state, service, _ = workspace
    refresh = Mock(wraps=dialog.refresh_from_state)
    monkeypatch.setattr(dialog, 'refresh_from_state', refresh)
    for _ in range(5):
        dialog.poll_execution()
    assert refresh.call_count == 0
    state.set_training_settings(replace(read_single_model_pipeline(state.pipeline)[2], epochs=4))
    dialog.poll_execution()
    dialog.poll_execution()
    assert refresh.call_count == 1
    service._snapshot = TrainingJobSnapshot('train', 'failed', 'test transition')
    dialog.poll_execution()
    dialog.poll_execution()
    assert refresh.call_count == 2
    monkeypatch.setattr(service.runtime_service, 'device_check_job_id', 'diagnostic-2', raising=False)
    dialog.poll_execution()
    assert refresh.call_count == 3
    monkeypatch.setattr(service.runtime_service, 'engine_busy', lambda: True, raising=False)
    dialog.poll_execution()
    monkeypatch.setattr(service.runtime_service, 'engine_busy', lambda: False)
    dialog.poll_execution()
    assert refresh.call_count == 5


def test_case_table_and_variables_survive_unrelated_settings(workspace, monkeypatch):
    dialog, state, _, _ = workspace
    view = dialog.dataset_view
    original_item = view.table.item(0, 0)
    changed = QSignalSpy(view.table.itemChanged)
    discover = Mock(wraps=__import__('piriview.ai.contracts.task', fromlist=['discover_variables']).discover_variables)
    monkeypatch.setattr('piriview.ai.contracts.task.discover_variables', discover)
    state.set_training_settings(replace(read_single_model_pipeline(state.pipeline)[2],
                                       augmentation=AugmentationConfiguration(mode='none')))
    discover.reset_mock()  # Configuration validation is a legitimate boundary.
    for _ in range(3):
        view.refresh_from_state()
    assert discover.call_count == 0
    assert view.table.item(0, 0) is original_item
    # Reimported object, even with identical content, replaces presentation metadata.
    state.restore_experiments(replace(state.dataset), (), None)
    discover.reset_mock()
    view.refresh_from_state()
    assert discover.call_count == 1
    assert view.table.item(0, 0) is not original_item
    assert changed.count() == 0


def test_structural_validation_cached_per_immutable_pipeline(workspace, monkeypatch):
    _, state, _, _ = workspace
    from piriview.ai.contracts import pipeline_validation
    validate = Mock(wraps=pipeline_validation.validate_pipeline)
    monkeypatch.setattr(pipeline_validation, 'validate_pipeline', validate)
    pipeline = replace(state.pipeline)
    first = pipeline.validate()
    for _ in range(10):
        assert pipeline.validate() is first
        read_single_model_pipeline(pipeline)
    assert validate.call_count == 1
    restored = PipelineSpec.from_dict(pipeline.to_dict())
    assert restored.validate() == first
    assert validate.call_count == 2
    empty = replace(pipeline, stages=(), connections=())
    assert empty.validate().warnings
    assert validate.call_count == 3


def test_preprocessing_digest_narrow_dependencies(workspace):
    _, state, _, engine = workspace
    nnunet._preprocessing_digest.cache_clear()
    fingerprint = engine.backend.preprocessing_fingerprint
    base = fingerprint(state.dataset, state.pipeline, '2.8.1')
    for _ in range(5):
        assert fingerprint(state.dataset, state.pipeline, '2.8.1') == base
    settings = read_single_model_pipeline(state.pipeline)[2]
    changed = build_single_model_pipeline(state.dataset, state.configuration.preparation,
                                         replace(settings, epochs=7, batch_size=3,
                                                 augmentation=AugmentationConfiguration(mode='none')))
    assert fingerprint(state.dataset, changed, '2.8.1') == base
    assert nnunet._preprocessing_digest.cache_info().misses == 1
    assert fingerprint(state.dataset, changed, '2.8.2') != base
    changed = build_single_model_pipeline(state.dataset, state.configuration.preparation,
                                         replace(settings, preprocessing_revision=1))
    assert fingerprint(state.dataset, changed, '2.8.1') != base
    assert nnunet._preprocessing_digest.cache_info().misses == 3
    assert nnunet._preprocessing_digest.cache_info().maxsize == 64


def test_live_progress_uses_memory_and_incremental_log(workspace, tmp_path, monkeypatch):
    dialog, _, service, _ = workspace
    run = dialog.run_view
    dialog.tabs.setCurrentWidget(run)
    log = tmp_path / 'live.log'
    log.write_text('Epoch 1\n')
    run.current_log_path = str(log)
    records = [dict(epoch=2)]
    service._fold_store = SimpleNamespace(records=records)
    service._queue_active = True
    service._snapshot = TrainingJobSnapshot('train', 'running', 'Training', log_path=str(log))
    dialog._observed_state = dialog.presentation_state()
    forbidden = Mock(side_effect=AssertionError('Progress performed discovery'))
    monkeypatch.setattr(service, '_history', forbidden)
    monkeypatch.setattr(service, 'engine_status', forbidden)
    try:
        dialog.poll_execution()
        assert run.fold_table.item(0, 2).text() == '2 / 3'
        assert 'Epoch 1' in run.live_log.toPlainText()
        with log.open('a') as stream:
            stream.write('Epoch 2\n')
        dialog.poll_execution()
        assert run.live_log.toPlainText().count('Epoch 1') == 1
        assert 'Epoch 2' in run.live_log.toPlainText()
        assert forbidden.call_count == 0
        dialog.tabs.setCurrentWidget(dialog.dataset_view)
        with log.open('a') as stream:
            stream.write('Output while Run hidden\n')
        dialog.poll_execution()
        assert 'Output while Run hidden' not in run.live_log.toPlainText()
        dialog.tabs.setCurrentWidget(run)
        assert 'Output while Run hidden' in run.live_log.toPlainText()
        copy = service.live_fold_records()
        copy[0]['epoch'] = 99
        assert records[0]['epoch'] == 2
    finally:
        service._queue_active = False
        service._fold_store = None


def test_shared_result_inspection_and_registry_edits_reuse_artifacts(app, tmp_path, monkeypatch):  # noqa: F811
    state, execution, engine, results, registry = completed(tmp_path)
    dialog = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
    dialog._execution_timer.stop()
    try:
        inspect = Mock(wraps=dialog.results_service.inspect)
        monkeypatch.setattr(dialog.results_service, 'inspect', inspect)
        dialog.refresh_from_state()
        assert inspect.call_count == 1  # Results and Models consume one report.
        bundle = Mock(wraps=engine.deployment_bundle)
        monkeypatch.setattr(engine, 'deployment_bundle', bundle)
        dialog.candidate_view.fields['description'].setText('Updated description')
        dialog.candidate_view.fields['contact'].setText('Research contact')
        dialog.candidate_view.fields['authors'].setText('Research author')
        dialog.candidate_view.fields['intended_use'].setText('Research testing')
        assert inspect.call_count == 1
        assert bundle.call_count == 0
        view = dialog.candidate_view
        assert not view.raw_registry.toPlainText()
        view.details_button.setChecked(True)
        view.details_panel.setCurrentWidget(view.raw_registry)
        assert 'Updated description' in view.raw_registry.toPlainText()
        # Explicit refresh rechecks artifacts, and finalization always checks fresh.
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        sources = results.candidate(state, context, report, draft).sources
        next(p for name, p in sources.items() if 'checkpoint' in name).write_bytes(b'changed')
        dialog.refresh_from_state()
        assert inspect.call_count == 2
        assert not dialog.candidate_view.save.isEnabled()
        with pytest.raises((ValueError, OSError)):
            results.save_model(state, draft, tmp_path / 'must-not-save')
    finally:
        dialog.deleteLater()
        execution.shutdown()
        app.processEvents()


def test_refresh_does_not_save_or_duplicate_configuration_signals(workspace, monkeypatch):
    dialog, _, _, _ = workspace
    save = Mock(wraps=dialog.dataset_view.save_changes)
    monkeypatch.setattr(dialog.dataset_view, 'save_changes', save)
    for _ in range(4):
        dialog.refresh_from_state()
    assert save.call_count == 0
    dialog.augmentation_view.state_changed.emit()
    assert save.call_count == 1
