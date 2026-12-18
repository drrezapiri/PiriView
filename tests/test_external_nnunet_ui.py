import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from external_nnunet_fixture import folder
from piriview.ai.registry import LocalModelRegistry
from piriview.ui.ai_choices import segmentation_choices
from piriview.ui.ai_models import AIModelManagerDialog
from piriview.ui.external_nnunet import ExternalModelDialog, ExternalRegistryDialog


@pytest.mark.parametrize('accept', [True, False])
def test_model_manager_imports_only_reviewed_external_checkpoint(tmp_path, monkeypatch, accept):
    app = QApplication.instance() or QApplication([])
    root = folder(tmp_path)
    service = LocalModelRegistry(tmp_path/'app')
    manager = AIModelManagerDialog(service, 'research')
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *args: str(root.parent))
    errors = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda _, title, message: errors.append((title, message)))

    def review(dialog):
        assert dialog.selection() == {'0': 'checkpoint_best.pth'}
        assert 'no final checkpoint' in dialog.status.text()
        combo = dialog.choices['0']
        combo.setCurrentIndex(combo.findData(None))
        assert not dialog.import_button.isEnabled()
        combo.setCurrentIndex(combo.findData('checkpoint_latest.pth'))
        assert dialog.import_button.isEnabled()
        QTimer.singleShot(0, dialog.import_button.click if accept else dialog.reject)
        return QDialog.exec(dialog)

    def complete(dialog):
        assert dialog.fields["name"].text() == "Dataset101_SyntheticLungs"
        assert not dialog.add.isEnabled()
        assert dialog.technical_fields["artifacts"].isReadOnly()
        assert "checkpoint_latest.pth" in dialog.details.toPlainText()
        dialog.fields["authors"].setText("Synthetic author")
        dialog.fields["intended_use"].setText("Lung research")
        dialog.fields["name"].setText("My external lung model")
        assert dialog.add.isEnabled()
        QTimer.singleShot(0, dialog.add.click)
        return QDialog.exec(dialog)

    monkeypatch.setattr(ExternalRegistryDialog, 'exec', complete)
    monkeypatch.setattr(ExternalModelDialog, 'exec', review)
    try:
        manager.import_folder()
        app.processEvents()
        assert not errors
        assert manager.table.rowCount() == int(accept)
        if accept:
            entry, = service.list_entries()
            assert manager._selected_id() == entry.install_id
            assert service.load_record(entry.install_id).components[0].adapter.settings['checkpoint_name'] == 'checkpoint_latest.pth'
            assert not segmentation_choices(service, None)[0].two_d
    finally:
        manager.close()

def test_choose_candidate_save_and_reopen_shared_form(tmp_path):
    import shutil
    from piriview.ai.external_nnunet import candidate_paths, prepare_external
    from piriview.ui.ai_experiment_results import ModelCandidateView
    app = QApplication.instance() or QApplication([])
    root = folder(tmp_path)
    other = root.parent/'nnUNetTrainer__nnUNetPlans_4GB__2d'
    shutil.copytree(root, other)
    invalid = root.parent/'Unsupported__plans__2d'
    invalid.mkdir()
    dlg = ExternalModelDialog(candidate_paths(root.parent))
    assert not dlg.import_button.isEnabled()
    dlg.models.setCurrentIndex(dlg.models.findData(str(invalid)))
    assert not dlg.import_button.isEnabled() and dlg.status.text()
    dlg.models.setCurrentIndex(dlg.models.findData(str(other)))
    assert dlg.result.trainer == 'nnUNetTrainer' and dlg.import_button.isEnabled()
    registry = LocalModelRegistry(tmp_path/'app')
    c = prepare_external(registry, dlg.result, dlg.selection())
    dlg.close()
    form = ExternalRegistryDialog(registry, c, c.technical_metadata())
    assert type(form).build_registry_form is ModelCandidateView.build_registry_form
    form.fields["authors"].setText("Draft author")
    form.fields["license"].setText("Unknown")
    form.sections["License / source"].setChecked(False)
    form.save.click()
    assert not registry.list_entries()
    reopened = ExternalRegistryDialog(registry, c, c.technical_metadata())
    assert reopened.fields["authors"].text() == "Draft author"
    assert not reopened.sections["License / source"].isChecked()
    assert not reopened.add.isEnabled() and "Intended use" in reopened.readiness.text()
    reopened.fields["intended_use"].setText("Research")
    reopened.details_button.click()
    reopened.details_panel.setCurrentWidget(reopened.raw_registry)
    assert "org.piriview.model" in reopened.raw_registry.toPlainText()
    reopened.close()
