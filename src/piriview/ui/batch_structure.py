"""Item-scoped review surfaces using the existing preview and fusion editors."""
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QInputDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from piriview.app.batch_structure import BatchStructureDraft
from piriview.app.importing import ImportChoice, ImportRole, PreparedImport
from piriview.app.import_session import ImportSession
from piriview.imaging.file_loader import OPEN_FILTER
from piriview.ui.background import run_import_task, run_batch_task
from piriview.ui.fusion_window import FusionWindow
from piriview.ui.import_dialog import ImportPreviewDialog, GeometryReviewDialog
from piriview.ui.icons import set_button_icon


def item_action(parent, batch, case_id, operation):
    prepared = run_import_task(parent, 'Reading the selected case into a private draft…',
                               lambda: BatchStructureDraft.prepare(batch, case_id))
    draft = BatchStructureDraft(batch, case_id, prepared=prepared)
    try:
        if operation == 'break_fusion':
            draft.break_fusion()
            if QMessageBox.question(parent, 'Break fusion',
                    'Create separate Saved Base and Overlay items? Each annotation follows its primary reference once. '
                    'The original fusion remains in checkpoint history.') != QMessageBox.StandardButton.Yes:
                return
        else:
            paths, _ = QFileDialog.getOpenFileNames(parent, 'Choose sources for ' + operation.replace('_', ' '), '', OPEN_FILTER)
            if not paths: return
            scan = run_import_task(parent, 'Scanning logical sources…', lambda: batch.viewer.scan_import(paths))
            if not scan.candidates:
                raise ValueError('No supported sources found: ' + '\n'.join(scan.issues))
            if operation in {'add_segmentations', 'replace_segmentation'}:
                replacement = None
                if operation == 'replace_segmentation':
                    masks = draft.controller.segmentation.maps()
                    names = [m.name + ' [' + m.segmentation_id + ']' for m in masks]
                    selected, ok = QInputDialog.getItem(parent, 'Replace segmentation',
                        'Stable segmentation identity to replace', names, editable=False)
                    if not ok: return
                    replacement = masks[names.index(selected)].segmentation_id
                dialog = QDialog(parent); dialog.setWindowTitle('Review segmentation primary references')
                layout = QVBoxLayout(dialog)
                layout.addWidget(QLabel('Each file remains a separate segmentation. Nothing is merged.'))
                session = ImportSession(draft.controller.imaging, scan)
                session.set_mode(False)
                for candidate in scan.candidates:
                    session.set_role(candidate.key, ImportRole.SEGMENTATION)
                def geometry(identity):
                    try:
                        review = GeometryReviewDialog(draft.controller, session, identity, dialog)
                        if review.exec() == QDialog.DialogCode.Accepted:
                            session.set_geometry_decision(identity, review.decision)
                        review.deleteLater()
                    except Exception as error:
                        QMessageBox.warning(dialog, 'Geometry review', str(error))
                form = QFormLayout(); choices = []
                for candidate in scan.candidates:
                    box = QComboBox(); box.setAccessibleName('Primary reference: ' + candidate.name)
                    if draft.case.fusion_pair:
                        box.addItem('Choose Base or Overlay…', None)
                    if not draft.case.bindings:
                        box.addItem('Native grid / no image', '')
                    for index, binding in enumerate(draft.case.bindings):
                        label = ('Base' if index == 0 else 'Overlay') if draft.case.fusion_pair else binding.channel_id
                        box.addItem(label + ' — ' + binding.dataset_id, binding.dataset_id)
                    session.set_target(candidate.key, box.currentData())
                    box.currentIndexChanged.connect(lambda index, widget=box, key=candidate.key:
                        session.set_target(key, widget.itemData(index)))
                    row = QWidget(); row_layout = QHBoxLayout(row); row_layout.setContentsMargins(0, 0, 0, 0)
                    row_layout.addWidget(box)
                    review = QPushButton('Review geometry…'); set_button_icon(review, 'edit')
                    review.setAccessibleName('Review geometry: ' + candidate.name)
                    review.setToolTip('Compare bounded GEOM options against the selected primary reference')
                    review.clicked.connect(lambda checked=False, key=candidate.key: geometry(key))
                    row_layout.addWidget(review)
                    form.addRow(candidate.name, row); choices.append((candidate.key, box))
                layout.addLayout(form)
                buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
                buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
                layout.addWidget(buttons)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    dialog.deleteLater(); return
                requests = session.choices(reviewed=True)
                dialog.deleteLater()
                draft.add_segmentations(scan, requests, replace_id=replacement,
                    prepare_task=lambda work: run_import_task(parent, 'Validating segmentation references and geometry…', work))
            else:
                requests = tuple(ImportChoice(c.key, ImportRole.IMAGE, reviewed=True) for c in scan.candidates)
                if operation == 'add_image':
                    draft.add_image(scan, requests,
                        prepare_task=lambda work: run_import_task(parent, 'Validating the image against every segmentation…', work))
                else:
                    base, overlay = draft.prepare_fusion_image(scan, requests,
                        prepare_task=lambda work: run_import_task(parent, 'Preparing Overlay…', work))
                    dialog = FusionWindow(draft.controller, parent)
                    dialog.ct_combo.setCurrentIndex(dialog.ct_combo.findData(base))
                    dialog.pet_combo.setCurrentIndex(dialog.pet_combo.findData(overlay))
                    dialog.ct_combo.setEnabled(False); dialog.pet_combo.setEnabled(False)
                    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_descriptor:
                        dialog.deleteLater(); return
                    draft.confirm_fusion(dialog.result_descriptor)
                    dialog.deleteLater()
            if operation != 'add_fusion':
                c = draft.controller
                snapshot = c.imaging.workspace_snapshot()
                prepared = PreparedImport(c.imaging.catalog_revision, True, snapshot.descriptors,
                    snapshot.datasets, c.segmentation.maps(), ('Private draft: save one new revision; the original checkpoint is retained.',))
                preview = ImportPreviewDialog(c, prepared, parent)
                preview.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Save new revision')
                accepted = preview.exec() == QDialog.DialogCode.Accepted
                preview.deleteLater()
                if not accepted: return
        revision = draft.capture_revision()
        return run_batch_task(parent, 'Saving the reviewed structural revision…', lambda cancel: draft.commit(cancel=cancel, revision=revision))
    finally:
        draft.close()
