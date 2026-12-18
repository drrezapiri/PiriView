"""Routine inference UX uses the existing reviewed runtime and adoption contracts."""
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from test_ai_adoption import environment, controller_input, USER
from test_ai_runtime import wait
from piriview.ui import ai_prediction as ui
from piriview.ui.ai_choices import segmentation_choices


def until(predicate):
    app = QApplication.instance()
    deadline = time.monotonic() + 8
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    assert predicate()


@pytest.fixture
def guided(environment, monkeypatch):
    app = QApplication.instance() or QApplication([])
    service, models, entry, workflows = environment
    controller, source = controller_input(service)
    monkeypatch.setattr(ui, 'run_import_task', lambda parent, message, action, **kwargs: action())
    dialogs = []
    def create(**kwargs):
        dialog = ui.AIPredictionDialog(service, models, entry.install_id, controller.imaging,
            controller=controller, workflow_registry=workflows, workflow_reference=('generic', 1),
            guided=True, **kwargs)
        dialogs.append(dialog)
        dialog.show()
        return dialog
    yield create, controller, source
    for dialog in dialogs:
        dialog.close()
        until(lambda: dialog._check_task is None)
        dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def test_guided_checks_then_runs_complete_workflow_and_accepts(environment, guided):
    create, controller, _ = guided
    service, *_ = environment
    dialog = create()
    until(lambda: dialog.review is not None)
    assert dialog.windowTitle() == 'AI Segmentation'
    assert 'all 2 model stages' in dialog.workflow_summary.text()
    assert dialog.report.isHidden() or dialog.advanced.isHidden()
    assert dialog.review_button.isHidden() and dialog.slice.isHidden()
    assert not dialog.start_button.isEnabled() and not service.jobs()
    assert not dialog.accept_button.isVisible()
    dialog.consent.setChecked(True)
    assert dialog.start_button.isEnabled()
    dialog.start_button.click()
    job = wait(service, dialog.job_id)
    assert job.operation == 'workflow.predict' and job.state == 'succeeded'
    dialog.refresh()
    assert dialog.output.count() == 2
    assert not dialog.start_button.isEnabled() and not dialog.accept_button.isEnabled()
    for i in range(2):
        dialog.output.setCurrentIndex(i)
        dialog.output_reviewed.setChecked(True)
    assert dialog.accept_button.isEnabled()
    dialog.accept_outputs()
    assert 'accepted' in dialog.readiness.text()
    assert len(controller.segmentation.maps()) == 3
    assert not dialog.auto_check.isActive()


def test_guided_choice_change_clears_confirmation_and_freshly_checks(guided):
    create, _, _ = guided
    dialog = create()
    until(lambda: dialog.review is not None)
    dialog.consent.setChecked(True)
    first_serial = dialog._check_serial
    dialog.device.setCurrentIndex(1)
    assert dialog.review is None and not dialog.consent.isChecked()
    assert not dialog.start_button.isEnabled()
    until(lambda: dialog.review is not None)
    assert dialog._check_serial > first_serial
    assert not dialog.consent.isChecked()
    dialog.advanced_toggle.click()
    assert dialog.report.isVisible()


def test_guided_close_waits_for_read_worker_without_starting_model(guided, environment, monkeypatch):
    create, _, _ = guided
    entered, release = threading.Event(), threading.Event()
    original = ui.review_workflow
    def held(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(ui, 'review_workflow', held)
    dialog = create()
    try:
        until(entered.is_set)
        dialog.close()
        assert dialog._closing is not None and dialog.isVisible()
        assert not environment[0].jobs()
    finally:
        release.set()
    until(lambda: dialog._check_task is None and not dialog.isVisible())
    assert dialog.source is None and not dialog.timer.isActive()


def test_guided_stale_review_cannot_enable_run(guided, environment, monkeypatch):
    create, _, _ = guided
    entered, release = threading.Event(), threading.Event()
    original = ui.review_workflow
    def held(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(ui, 'review_workflow', held)
    dialog = create()
    try:
        until(entered.is_set)
        environment[0].invalidate_predictions()
    finally:
        release.set()
    until(lambda: dialog._check_task is None)
    assert dialog.review is None and 'changed' in dialog.readiness.text()
    assert not dialog.start_button.isEnabled()


def test_guided_error_is_inline_and_does_not_execute(guided, environment, monkeypatch):
    create, _, _ = guided
    def fail(*args):
        raise ValueError('Model metadata needs repair. Select a repaired workflow revision.')
    monkeypatch.setattr(ui, 'review_workflow', fail)
    dialog = create()
    until(lambda: dialog._failure is not None)
    assert 'metadata needs repair' in dialog.readiness.text()
    assert dialog.fix_button.isVisible()
    assert not dialog.start_button.isEnabled() and not environment[0].jobs()


def test_routine_choices_never_silently_select_one_stage_of_multistage_package(environment):
    _, models, _, workflows = environment
    choices = segmentation_choices(models, workflows)
    assert len(choices) == 1 and choices[0].workflow_reference == ('generic', 1)
    assert not segmentation_choices(models, None)


def test_palette_has_one_routine_action_and_remembers_choice_device(environment, monkeypatch):
    from piriview.ui.ai_models import AIModelPalette
    app = QApplication.instance() or QApplication([])
    service, models, _, workflows = environment
    controller, _ = controller_input(service)
    palette = AIModelPalette(models, USER.user_id, runtime_service=service,
        imaging=controller.imaging, controller=controller, workflow_registry=workflows)
    palette.show()
    seen = []
    def inspect(dialog):
        seen.append(dialog.device.currentData())
        assert dialog.guided and dialog.workflow_reference == ('generic', 1)
        dialog.device.setCurrentIndex(1)
        dialog.done(0)
        return 0
    monkeypatch.setattr(ui.AIPredictionDialog, 'exec', inspect)
    assert palette.run_button.isVisible() and palette.advanced.isHidden()
    assert not palette.predict_button.isVisible()
    palette.run_button.click()
    palette.run_button.click()
    assert seen == ['cpu', 'cuda:0']
    palette.advanced_toggle.click()
    assert palette.predict_button.isVisible()
    palette.close(); palette.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def test_guided_missing_engine_provides_setup_action(guided, environment, monkeypatch):
    create, _, _ = guided
    monkeypatch.setattr(environment[0], 'configuration', lambda: None)
    dialog = create()
    until(lambda: dialog._failure is not None)
    assert 'Set up the AI engine' in dialog.readiness.text()
    assert dialog.fix_button.text() == 'AI engine setup…'
    assert not dialog.consent.isEnabled() and not environment[0].jobs()


def test_guided_missing_original_ct_never_selects_another_silently(guided):
    create, _, _ = guided
    dialog = create(initial_source_id='no-longer-open')
    until(lambda: dialog._failure is not None)
    assert dialog.input.currentIndex() == -1 and not dialog.start_button.isEnabled()


def test_guided_single_model_route_uses_same_owned_prediction(tmp_path, monkeypatch):
    from test_ai_prediction import prediction_service, install, PredictionProcess
    from test_statistics_service import owners
    from piriview.ai.runtime import RuntimeJobService
    from piriview.ai.runtime import service as runtime
    app = QApplication.instance() or QApplication([])
    models, entry = install(tmp_path)
    engine = tmp_path / 'python.exe'; engine.write_bytes(b'fixture')
    service = RuntimeJobService(tmp_path / 'runtime', USER.user_id)
    monkeypatch.setattr(runtime, 'OwnedProcess', PredictionProcess)
    imaging, *_ = owners()
    service.configure(engine, trusted=True)
    monkeypatch.setattr(ui, 'run_import_task', lambda parent, message, action, **kwargs: action())
    dialog = ui.AIPredictionDialog(service, models, entry.install_id, imaging, guided=True)
    try:
        dialog.show()
        until(lambda: dialog.review is not None)
        assert dialog.workflow_reference is None
        assert dialog.selected_choice().install_id == entry.install_id
        dialog.consent.setChecked(True)
        dialog.start()
        job = wait(service, dialog.job_id)
        assert job.operation == 'model.predict' and job.state == 'succeeded'
    finally:
        dialog.close()
        until(lambda: dialog._check_task is None)
        service.shutdown()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
