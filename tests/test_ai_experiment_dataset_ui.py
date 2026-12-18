"""Thin independent entry point; dataset correctness is tested below Qt."""
from PySide6.QtWidgets import QMessageBox

from piriview.batch.package import export_dataset_package
from piriview.ai.experiments import DatasetVerification, ExperimentState
from piriview.ui import ai_experiment as ui
from test_batch_experiment import dataset
from test_import_ui import app, viewer  # noqa: F401 -- pytest fixtures


def test_independent_entry_import_and_failed_replacement(viewer, tmp_path, monkeypatch):  # noqa: F811
    c, path, snapshot, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    assert viewer.controller.batch.store is None
    stamp = viewer.controller.project_stamp()
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    def inspect(dialog):
        assert dialog.parent() is viewer
        assert dialog.dataset is None
        dialog.load_dataset(package.root)
        owned = dialog.dataset
        assert dialog.state.dataset is owned
        assert owned.snapshot == snapshot
        assert dialog.table.rowCount() == 1
        assert dialog.table.item(0, 1).text() == '1'
        assert 'Lesion' in dialog.table.item(0, 2).text()
        dialog.dataset_view.details_button.setChecked(True)
        assert 'portable_sources' in dialog.details.toPlainText()
        assert 'recorded_by' in dialog.details.toPlainText()
        dialog.verify_dataset()
        assert 'Dataset verified' in dialog.status.text()
        assert dialog.state.verification is DatasetVerification.VERIFIED
        dialog.load_dataset(tmp_path / 'missing')
        assert warnings and dialog.dataset is owned
        owned.locations[0][1][0][1].write_bytes(b'corrupt')
        dialog.verify_dataset()
        assert len(warnings) == 2 and 'not currently verified' in dialog.status.text()
        assert dialog.state.verification is DatasetVerification.FAILED
        assert viewer.controller.batch.store is None
        assert viewer.controller.project_stamp() == stamp
        return 0
    monkeypatch.setattr(ui.AIExperimentDialog, 'exec', inspect)
    assert viewer.ai_experiment_action.text() == 'AI Experiment…'
    viewer.ai_experiment_action.trigger()


def test_dataset_views_project_one_injected_state(app, tmp_path, monkeypatch):  # noqa: F811
    c, path, _, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    state = ExperimentState()
    first = ui.AIExperimentDialog(state=state)
    second = ui.AIExperimentDialog(state=state)
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    try:
        first.load_dataset(package.root)
        second.refresh_from_state()
        assert first.state is second.state is state
        assert first.dataset is second.dataset is state.configuration.dataset
        assert second.table.rowCount() == 1
        assert second.identity.text() == first.identity.text()
        first.close()
        assert second.dataset is state.dataset  # Presentation lifetime cannot clear an externally owned state.
        state.set_dataset(None)
        second.refresh_from_state()
        assert second.table.rowCount() == 0 and not second.verify_button.isEnabled()
    finally:
        first.deleteLater(); second.deleteLater(); app.processEvents()


def test_late_verification_error_cannot_invalidate_replaced_input(app, tmp_path, monkeypatch):  # noqa: F811
    c, path, _, _ = dataset(tmp_path, count=1)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'portable', c.current_user)
    dialog = ui.AIExperimentDialog()
    monkeypatch.setattr(ui, 'run_batch_task', lambda parent, message, operation, **kw: operation(None))
    dialog.load_dataset(package.root)
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    def replaced_during_worker(*args, **kwargs):
        dialog.state.set_dataset(None)
        raise ValueError('Old input verification failed')
    monkeypatch.setattr(ui, 'run_batch_task', replaced_during_worker)
    try:
        dialog.verify_dataset()
        assert not warnings and dialog.dataset is None
        assert dialog.table.rowCount() == 0
        assert dialog.state.verification is DatasetVerification.NOT_CHECKED
    finally:
        dialog.deleteLater(); app.processEvents()
