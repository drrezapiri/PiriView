from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QInputDialog, QMessageBox
from PySide6.QtCore import Qt, QItemSelectionModel, QTimer
import numpy as np
import pytest

from piriview.ui.batch_structure import item_action
from piriview.ui.batch_items import BatchItemsDialog
from piriview.app.importing import ImportRole
from piriview.ui.fusion_window import FusionWindow
from piriview.ui.import_dialog import ImportPreviewDialog
from test_import_ui import app, viewer
from test_batch import setup_batch, register
from test_batch_d_structure import independent
from test_file_import import write_nifti
from sync_fixtures import write_sync_pair


@pytest.mark.parametrize('accept', (False, True))
def test_add_image_preview_cancel_or_new_revision(viewer, app, tmp_path, monkeypatch, accept):
    c = setup_batch(tmp_path, labels=())
    case = independent(c, tmp_path)
    viewer.controller.batch.attach(c.batch.store)
    batch = viewer.controller.batch
    before = batch.store.path.read_bytes()
    stamp = viewer.controller.project_stamp()
    image = write_nifti(tmp_path / 'image.nii')
    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *args: ([str(image)], ''))
    def preview(dialog):
        assert dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).text() == 'Save new revision'
        assert len(dialog.session.sources) == 2  # retained native view plus the new image
        return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
    monkeypatch.setattr(ImportPreviewDialog, 'exec', preview)
    item_action(viewer, batch, case.case_id, 'add_image')
    assert viewer.controller.project_stamp() == stamp
    if accept:
        updated = batch.store.catalogue.case(case.case_id)
        assert len(updated.checkpoints) == 2 and len(updated.bindings) == 1
    else:
        assert batch.store.path.read_bytes() == before


def test_item_actions_follow_highlight_not_bulk_checks(viewer, app, tmp_path):
    c = setup_batch(tmp_path, labels=())
    image = register(c, tmp_path, 0)
    standalone = independent(c, tmp_path)
    viewer.controller.batch.attach(c.batch.store)
    viewer.batch_actions.show()
    manager = viewer.batch_actions.dialog
    def select(case):
        node = next(manager.table.topLevelItem(index) for index in range(manager.table.topLevelItemCount())
            if manager.table.topLevelItem(index).data(0, Qt.ItemDataRole.UserRole) == case.case_id)
        manager.table.setCurrentItem(node)
    select(image)
    app.processEvents()
    assert manager.item_actions_button.isEnabled()
    assert manager.structure_actions['add_segmentations'].isEnabled()
    assert manager.structure_actions['add_fusion'].isEnabled()
    assert not manager.structure_actions['add_image'].isEnabled()
    select(standalone)
    app.processEvents()
    assert manager.structure_actions['add_image'].isEnabled()
    assert not manager.structure_actions['add_fusion'].isEnabled()
    assert manager.selected_case().case_id == standalone.case_id


def test_add_items_can_extend_dicom_draft_and_pair_selected_image_rows(viewer, app, tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path / 'dicom')
    viewer.controller.batch.attach(c.batch.store)
    dialog = BatchItemsDialog(viewer.controller.batch,
        viewer.controller.scan_import([tmp_path / 'dicom']), viewer)
    try:
        mask = write_nifti(tmp_path / 'labels.nii', np.ones((3, 4, 5), np.uint8))
        monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *args: ([str(mask)], ''))
        dialog.add_files()
        assert dialog.sources.rowCount() == 3
        assert not c.batch.store.catalogue.cases
        pair, = [p for p in dialog.session.proposals() if len(p.images) == 2]
        sources = {item.key: item for item in dialog.session.imports.scan.candidates}
        base = next(key for key, item in sources.items() if item.descriptor.modality == 'CT')
        overlay = next(key for key, item in sources.items() if item.descriptor.modality == 'PT')
        identity = next(key for key, item in sources.items() if item.file_volume is not None)
        dialog.session.set_role(identity, ImportRole.SEGMENTATION)
        dialog.session.set_reference(identity, base)
        dialog.refresh()
        assert 'Configure fusion' in dialog.explanation.text()
        assert 'Preview and confirm' in dialog.explanation.text()
        assert any('[CT]' in dialog.sources.item(row, 0).text() for row in range(3))
        dialog.session.separate(pair)
        dialog.refresh()
        rows = {dialog.sources.item(row, 0).data(Qt.ItemDataRole.UserRole): row for row in range(3)}
        selection = dialog.sources.selectionModel()
        for key in (base, overlay):
            selection.select(dialog.sources.model().index(rows[key], 0),
                QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        monkeypatch.setattr(QInputDialog, 'getItem', lambda *args: (args[3][0], True))
        monkeypatch.setattr(FusionWindow, 'exec', lambda self: QDialog.DialogCode.Rejected)
        dialog.fusion()
        proposal = next(p for p in dialog.session.proposals() if p.key == base)
        assert proposal.images == (base, overlay)
        assert proposal.status == 'Error' and 'Configure fusion' in proposal.detail
        assert not c.batch.store.catalogue.cases
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_ready_items_enable_add_button_and_click_saves_cases(viewer, app, tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path / 'dicom')
    viewer.controller.batch.attach(c.batch.store)
    dialog = BatchItemsDialog(viewer.controller.batch,
        viewer.controller.scan_import([tmp_path / 'dicom']), viewer)
    try:
        dialog.show()
        app.processEvents()
        assert not dialog.add_button.isEnabled()
        dialog.separate()
        assert dialog.summary.text().startswith('2 Ready')
        assert dialog.add_button.isEnabled()
        assert dialog.add_button.text() == 'Add ready (2)'
        clicks = []
        dialog.add_button.clicked.connect(lambda: clicks.append(True))
        dialog.add_button.click()
        assert clicks, (dialog.add_button.isVisible(), dialog.summary.text())
        assert len(viewer.controller.batch.store.catalogue.cases) == 2, (
            dialog.session.errors, dialog.summary.text())
        assert all(item.status == 'Saved' for item in viewer.controller.batch.store.catalogue.cases)
        assert '0 Ready' in dialog.summary.text() and '2 added' in dialog.summary.text()
        assert not dialog.add_button.isEnabled()
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_add_ready_returns_to_refreshed_batch_workspace(viewer, app, tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    viewer.controller.batch.attach(c.batch.store)
    viewer.batch_actions.show()
    manager = viewer.batch_actions.dialog
    image = write_nifti(tmp_path / 'image.nii')
    original_exec = BatchItemsDialog.exec
    results = []
    def submit(dialog):
        timeout = QTimer(dialog)
        timeout.setSingleShot(True)
        timeout.timeout.connect(dialog.reject)
        timeout.start(1500)
        QTimer.singleShot(0, dialog.add_button.click)
        result = original_exec(dialog)
        timeout.stop()
        results.append(result)
        return result
    monkeypatch.setattr(BatchItemsDialog, 'exec', submit)
    manager.add_paths([image])
    assert results == [QDialog.DialogCode.Accepted]
    assert [case.status for case in viewer.controller.batch.store.catalogue.cases] == ['Saved']
    assert manager.table.topLevelItemCount() == 1
    assert manager.table.topLevelItem(0).text(4) == 'Saved'


def test_partial_add_stays_open_to_resolve_pending_mask(viewer, app, tmp_path):
    c = setup_batch(tmp_path, labels=())
    image = write_nifti(tmp_path / 'image.nii')
    mask = write_nifti(tmp_path / 'unresolved.nii', np.ones((3, 4, 5), np.uint8))
    viewer.controller.batch.attach(c.batch.store)
    dialog = BatchItemsDialog(viewer.controller.batch, viewer.controller.scan_import([image, mask]), viewer)
    try:
        dialog.show()
        app.processEvents()
        assert '1 Ready · 1 Error' in dialog.summary.text()
        dialog.add_button.click()
        assert dialog.isVisible()
        assert '0 Ready · 1 Error · 1 added' in dialog.summary.text()
        assert len(viewer.controller.batch.store.catalogue.cases) == 1
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_add_ready_reports_write_failure_without_claiming_case_was_added(viewer, app, tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    image = write_nifti(tmp_path / 'image.nii')
    viewer.controller.batch.attach(c.batch.store)
    dialog = BatchItemsDialog(viewer.controller.batch, viewer.controller.scan_import([image]), viewer)
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    def fail(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(viewer.controller.batch.store, 'write_case', fail)
    try:
        dialog.show()
        app.processEvents()
        assert dialog.add_button.isEnabled()
        assert dialog.add_button.text() == 'Add ready (1)'
        dialog.add_button.click()
        assert len(warnings) == 1 and 'disk full' in warnings[0]
        assert '0 Ready · 1 Error · 0 added' in dialog.summary.text()
        assert not dialog.add_button.isEnabled()
        assert 'disk full' in dialog.explanation.text()
        assert not viewer.controller.batch.store.catalogue.cases
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_manual_mask_reference_explains_preview_and_shows_confirmation(viewer, app, tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    image = write_nifti(tmp_path / 'image.nii')
    mask = write_nifti(tmp_path / 'labels.nii', np.ones((3, 4, 5), np.uint8))
    viewer.controller.batch.attach(c.batch.store)
    scan = viewer.controller.scan_import([image, mask])
    dialog = BatchItemsDialog(viewer.controller.batch, scan, viewer)
    try:
        source = next(item for item in scan.candidates if item.descriptor.source_path == str(mask))
        target = next(item for item in scan.candidates if item.descriptor.source_path == str(image))
        dialog.session.set_role(source.key, ImportRole.SEGMENTATION)
        dialog.session.set_reference(source.key, target.key)
        dialog.refresh()
        dialog.show()
        app.processEvents()
        assert '0 Ready' in dialog.summary.text()
        assert not dialog.add_button.isEnabled()
        assert 'click Preview and confirm' in dialog.tree.topLevelItem(0).child(1).text(2)
        monkeypatch.setattr(ImportPreviewDialog, 'exec', lambda self: QDialog.DialogCode.Accepted)
        dialog.preview()
        assert '1 Ready' in dialog.summary.text()
        assert dialog.add_button.isEnabled()
        assert 'confirmed in proposal preview' in dialog.tree.topLevelItem(0).child(1).text(2)
    finally:
        dialog.reject()
        dialog.deleteLater()
