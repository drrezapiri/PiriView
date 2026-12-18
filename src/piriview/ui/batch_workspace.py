"""Manual-only Batch Workspace presentation. No runtime, array or serializer owner."""
from dataclasses import replace
from pathlib import Path
import re
from uuid import UUID, uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHeaderView, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from piriview.app.batch import (DirectCaseSpec, suggested_case_identity,
                                suggested_descriptor_identity, associated_case_groups)
from piriview.app.importing import ImportRole
from piriview.ai.contracts import TargetCompleteness, TargetRole
from piriview.batch.dataset import (DatasetCaseSelection, SNAPSHOT_SUFFIX,
    load_dataset_snapshot, suggested_dataset_id)
from piriview.batch.package import PACKAGE_SUFFIX, read_paired_training_manifest
from piriview.batch.models import (CaseFieldDefinition, Definition, Member,
    PendingInvitation, normalized_invitation_email)
from piriview.core.provenance import Attribution, UserIdentity
from piriview.imaging.file_loader import OPEN_FILTER
from piriview.ui.background import run_batch_task, run_import_task
from piriview.ui.batch_assignments import AssignmentManagementWindow, assignee_tooltip
from piriview.ui.batch_transfer import PortableProjectUsersDialog
from piriview.ui.icons import set_button_icon, symbol_icon
from piriview.ui.import_dialog import ImportReviewDialog, ImportPreviewDialog
from piriview.ui.project_actions import SourceRecoveryDialog

BATCH_FILTER = 'PiriView Batch Workspace (*.piribatch)'
NODE_ROLE = Qt.ItemDataRole.UserRole + 1
OBJECT_ROLE = Qt.ItemDataRole.UserRole + 2
SEARCH_ROLE = Qt.ItemDataRole.UserRole + 3
TYPE_ROLE = Qt.ItemDataRole.UserRole + 4
STATE_ROLE = Qt.ItemDataRole.UserRole + 5
REVIEWER_ROLE = Qt.ItemDataRole.UserRole + 6
SORT_ROLE = Qt.ItemDataRole.UserRole + 7
GEOMETRY_FILTER_ROLE = Qt.ItemDataRole.UserRole + 8
REVIEW_TITLES = {'ready': 'Ready', 'finalized': 'Finalized', 'return_saved': 'Returned to Saved',
                 'legacy_ready': 'Legacy ready', 'legacy_approved': 'Legacy approved',
                 'legacy_changes_requested': 'Legacy changes requested'}


def button(text, icon, callback, layout, tip=None):
    result = QPushButton(text)
    set_button_icon(result, icon)
    result.setToolTip(tip or text)
    result.clicked.connect(lambda checked=False: callback())
    layout.addWidget(result)
    return result


class BatchManagerItem(QTreeWidgetItem):
    def __lt__(self, other):
        column = self.treeWidget().sortColumn()
        left, right = self.data(column, SORT_ROLE), other.data(column, SORT_ROLE)
        if left is not None and right is not None:
            return left < right
        return self.text(column).casefold() < other.text(column).casefold()


class BatchManagerTree(QTreeWidget):
    """Tree manager with a small table compatibility surface for older UI callers."""
    def rowCount(self):
        return self.topLevelItemCount()

    def item(self, row, column=0):
        return self.topLevelItem(row)

    def currentRow(self):
        item = self.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        return -1 if item is None else self.indexOfTopLevelItem(item)

    def selectRow(self, row):
        item = self.topLevelItem(row)
        if item is not None:
            self.setCurrentItem(item)

    def setRowHidden(self, row, hidden):
        self.topLevelItem(row).setHidden(hidden)

    def isRowHidden(self, row):
        return self.topLevelItem(row).isHidden()


class Form(QDialog):
    def __init__(self, title, parent):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(620, 420)
        self.layout = QVBoxLayout(self)
        self.form = QFormLayout()
        self.layout.addLayout(self.form)

    def field(self, title, value='', *, multiline=False):
        field = QPlainTextEdit(value) if multiline else QLineEdit(value)
        field.setAccessibleName(title)
        self.form.addRow(title, field)
        return field

    def buttons(self):
        row = QHBoxLayout()
        button('Continue', 'check', self.accept, row)
        button('Cancel', 'close', self.reject, row)
        self.layout.addLayout(row)


class CaseFieldSchemaDialog(QDialog):
    """Administrator schema editor; BatchStore validates the final atomic change."""
    def __init__(self, fields, parent):
        super().__init__(parent)
        self.setWindowTitle('Define fields for selected cases')
        self.resize(520, 410)
        self.fields = list(fields)
        layout = QVBoxLayout(self)
        hint = QLabel('Names and types form the project vocabulary. New fields appear only under the selected cases; '
                      'enter each patient’s value separately in the manager. Used types, units and values are fixed.')
        hint.setWordWrap(True); layout.addWidget(hint)
        self.list = QListWidget(); self.list.setAccessibleName('Project case field schema')
        layout.addWidget(self.list)
        row = QHBoxLayout()
        button('Add field…', 'add', self.add, row)
        button('Edit selected…', 'edit', self.edit, row)
        button('Delete selected', 'remove', self.delete, row)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def refresh(self):
        self.list.clear()
        for field in self.fields:
            self.list.addItem(f'{field.name} · {field.kind.title()}' +
                (f' ({field.unit})' if field.unit else ''))

    def _form(self, field=None):
        dialog = Form('Edit case field' if field else 'Add case field', self)
        name = dialog.field('Field name', field.name if field else '')
        kind = QComboBox(); kind.addItem('Category', 'category'); kind.addItem('Scalar', 'scalar'); kind.addItem('Text', 'text')
        if field: kind.setCurrentIndex(kind.findData(field.kind))
        dialog.form.addRow('Type', kind)
        unit = dialog.field('Scalar unit (optional)', field.unit if field else '')
        categories = dialog.field('Category values (one per line)',
            '\n'.join(field.categories) if field else '', multiline=True)
        dialog.buttons()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                updated = CaseFieldDefinition(field.field_id if field else uuid4().hex,
                    name.text().strip(), kind.currentData(), unit.text().strip(),
                    tuple(v.strip() for v in categories.toPlainText().splitlines() if v.strip()))
            except ValueError as error:
                QMessageBox.warning(self, 'Case fields', str(error)); return None
            return updated
        return None

    def add(self):
        field = self._form()
        if field:
            self.fields.append(field); self.refresh()

    def edit(self):
        index = self.list.currentRow()
        if index >= 0:
            field = self._form(self.fields[index])
            if field:
                self.fields[index] = field; self.refresh(); self.list.setCurrentRow(index)

    def delete(self):
        index = self.list.currentRow()
        if index >= 0:
            self.fields.pop(index); self.refresh()


class BatchCaseNavigator(QWidget):
    """Compact Review palette view of the catalogue; BatchStore remains authoritative."""
    def __init__(self, actions):
        super().__init__(actions.window)
        self.actions = actions
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(3)
        header = QHBoxLayout()
        self.title = QLabel('Cases')
        self.title.setStyleSheet('font-weight: 650;')
        header.addWidget(self.title, 1)
        layout.addLayout(header)
        self.list = QListWidget()
        self.list.setAccessibleName('Batch cases and status')
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.itemActivated.connect(self._activate)
        layout.addWidget(self.list, 1)
        self.setMinimumHeight(220)
        self.refresh()

    def _activate(self, item):
        case_id = item.data(Qt.ItemDataRole.UserRole)
        if case_id:
            self.actions.start(case_id)

    def refresh(self):
        store = self.actions.batch.store
        self.list.blockSignals(True)
        self.list.clear()
        if store is not None:
            self.title.setText(f'Cases — {store.catalogue.definition.name}')
            preferred = self.actions.batch.active_case_id or store.catalogue.resume_case_id
            for row, case in enumerate(store.visible_cases()):
                marker = '▶ ' if case.case_id == self.actions.batch.active_case_id else ''
                item = QListWidgetItem(f'{marker}{case.name}  ·  {case.status}')
                item.setData(Qt.ItemDataRole.UserRole, case.case_id)
                item.setToolTip(f'{case.name}\nStatus: {case.status}\nPatient / group: {case.patient_id or "Not specified"}')
                if case.case_id == self.actions.batch.active_case_id:
                    font = item.font(); font.setBold(True); item.setFont(font)
                self.list.addItem(item)
                if case.case_id == preferred:
                    self.list.setCurrentRow(row)
            if not store.visible_cases():
                empty = QListWidgetItem('No cases added yet')
                empty.setFlags(Qt.ItemFlag.NoItemFlags)
                self.list.addItem(empty)
        else:
            self.title.setText('Cases')
        self.list.blockSignals(False)


class BatchActions:
    def __init__(self, window, menu):
        self.window = window
        self.controller = window.controller
        self.batch = self.controller.batch
        self.dialog = None
        self._session_snapshot_taken = False
        self._prior_capture = None
        self._prior_project_path = None
        self._prior_project_provenance = None
        self.action = QAction(symbol_icon('open'), 'Batch Workspace…', window)
        self.action.setToolTip('Set up cases and resume sequential manual annotation; no AI engine needed')
        self.action.triggered.connect(self.show)
        menu.addAction(self.action)
        self.review_palette = QWidget(window)
        row = QVBoxLayout(self.review_palette)
        row.setContentsMargins(8, 8, 8, 8)
        row.setSpacing(6)
        title = QLabel('Batch Review')
        title.setStyleSheet('font-weight: 650;')
        row.addWidget(title)
        self.position = QLabel()
        self.position.setTextFormat(Qt.TextFormat.PlainText)
        self.position.setWordWrap(True)
        row.addWidget(self.position)
        self.save_state = QLabel()
        self.save_state.setAccessibleName('Active case save state')
        row.addWidget(self.save_state)
        self.previous = button('Previous', 'left', lambda: self.move(-1), row)
        self.next = button('Next', 'right', lambda: self.move(1), row)
        self.save_button = button('Save', 'save', self.save, row,
            'Save the current case only')
        self.finalize_button = button('Mark Ready…', 'check', self.finalize, row,
            'Save committed work and approve this exact checkpoint')
        self.case_values_button = button('Enter case value…', 'edit', self.case_values, row,
            'Enter a value for this case; Save includes it in the current case checkpoint')
        button('Notes / completeness…', 'edit', self.notes, row)
        self.return_saved_button = button('Return to Saved…', 'edit', self.return_saved, row,
            'Administrator: remove approval from this exact saved checkpoint')
        button('Batch Workspace', 'open', self.return_to_manager, row)
        self.case_navigator = BatchCaseNavigator(self)
        row.addWidget(self.case_navigator, 1)
        self.refresh()
        self.controller.subscribe(self._viewer_event)

    def refresh_case_navigator(self):
        self.case_navigator.refresh()

    def warn(self, error):
        QMessageBox.warning(self.window, 'Batch Workspace', str(error))

    def _refresh_review_controls(self, case, dirty):
        can_edit = self.batch.store.permits('edit', case_id=case.case_id)
        self.case_values_button.setEnabled(bool(can_edit and self.batch.store.catalogue.definition.case_fields
            and (self.batch.store.permits('admin') or case.case_field_ids)))
        can_return = (self.batch.store.permits('admin') and not dirty
                      and case.workflow_state in ('ready', 'finalized'))
        self.finalize_button.setVisible(not can_return)
        self.finalize_button.setEnabled(can_edit and (dirty or case.workflow_state == 'saved'))
        self.return_saved_button.setVisible(can_return)
        self.return_saved_button.setEnabled(can_return)
        if not can_edit:
            self.position.setText(self.position.text() + ' — inspection copy (no batch editing permission)')

    def refresh(self):
        if hasattr(self.window, 'tool_palettes'):
            self.window.tool_palettes.set_batch_review_active(self.batch.active)
        if self.batch.active:
            cases = self.batch.store.visible_cases()
            case = self.batch.store.catalogue.case(self.batch.active_case_id)
            self.position.setText(f'{cases.index(case) + 1}/{len(cases)} — {case.name}')
            self.position.setToolTip('Saving records progress only; completion and approval are not implied')
            dirty = self.batch.content_dirty()
            dirty_state = ('Unsaved changes → Saved when saved' if case.workflow_state in ('ready', 'finalized')
                           else 'Unsaved changes')
            self.save_state.setText(dirty_state if dirty else 'Saved')
            self.save_state.setStyleSheet('color: #d97706; font-weight: 600;' if dirty else 'color: #16803a; font-weight: 600;')
            self._refresh_review_controls(case, dirty)
            self.previous.setEnabled(self.batch.neighbour(-1) is not None)
            self.next.setEnabled(True)
            self.next.setText('Return to Batch Workspace' if self.batch.neighbour(1) is None else 'Next')
        self.refresh_case_navigator()
        if self.dialog is not None:
            self.dialog.refresh()

    def _viewer_event(self, event):
        if self.batch.active and hasattr(self.window, 'workspace'):
            try:
                self.refresh_bar()
            except AssertionError:
                # Main-window construction/teardown can temporarily have no
                # collage mode; the next normal viewer event refreshes the bar.
                return

    def refresh_bar(self):
        if not self.batch.active:
            return
        cases = self.batch.store.visible_cases()
        case = self.batch.store.catalogue.case(self.batch.active_case_id)
        self.position.setText(f'{cases.index(case) + 1}/{len(cases)} — {case.name}')
        dirty = self.batch.content_dirty()
        dirty_state = ('Unsaved changes → Saved when saved' if case.workflow_state in ('ready', 'finalized')
                       else 'Unsaved changes')
        self.save_state.setText(dirty_state if dirty else 'Saved')
        self.save_state.setStyleSheet('color: #d97706; font-weight: 600;' if dirty else 'color: #16803a; font-weight: 600;')
        self._refresh_review_controls(case, dirty)
        self.previous.setEnabled(self.batch.neighbour(-1) is not None)
        self.next.setEnabled(True)
        self.next.setText('Return to Batch Workspace' if self.batch.neighbour(1) is None else 'Next')

    def _show_review_palette(self):
        self.window.viewer_toolbar.palettes_button.setChecked(True)
        self.window.tool_palettes.select('batch')

    def show(self):
        if self.window.assignment_dialog is not None:
            QMessageBox.information(self.window, 'Assignment active',
                'Close the Assignment Workspace before opening Batch Workspace.')
            return
        if self.dialog is None:
            self.dialog = BatchWorkspace(self)
        self.dialog.refresh()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def save(self, *, notes=None, coverage=None, force=False):
        if not self.batch.active:
            return False
        try:
            old = self.batch.store.catalogue.case(self.batch.active_case_id).current
            presentation = self.window.project_presentation()
            if not self.batch.store.permits('edit', case_id=self.batch.active_case_id):
                self.batch.store.verify_current()
                self.batch.save_capture(presentation)  # reject unfinished tools
                if not self.batch.content_dirty() and notes is None and coverage is None:
                    return True  # inspection navigation is intentionally not persisted
            if (not force and notes is None and coverage is None and not self.batch.content_dirty()
                    and self.batch.store.legacy_schema is None):
                self.window.statusBar().showMessage('Case is already saved.')
                return True
            self.batch.store.verify_current()
            self.batch.store.require('edit', case_id=self.batch.active_case_id)
            self.save_state.setText('Saving…')
            capture = self.batch.save_capture(presentation)
            run_batch_task(self.window, 'Saving the case and verifying original images…',
                lambda cancel: self.batch.save(capture, notes=old.notes if notes is None else notes,
                    coverage=old.coverage if coverage is None else coverage, cancel=cancel))
            self.controller.projects.provenance = capture.project_provenance
            self.batch.mark_saved(presentation)
            self.controller.notify_vascular_changed()
            self.window.statusBar().showMessage('Case saved; approval refers only to its exact saved revision.')
            self.refresh()
            return True
        except Exception as error:
            self.warn(error)
            return False

    def _capture_prior_workspace(self):
        if self._session_snapshot_taken:
            return True
        has_workspace = bool(self.controller.series_catalog() or self.controller.segmentation.maps()
                             or self.controller.measurements.records())
        if has_workspace:
            decision = QMessageBox.question(self.window, 'Start Batch Review',
                'Batch Review temporarily replaces the current viewer workspace. Save it first?',
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
            if decision == QMessageBox.StandardButton.Cancel:
                return False
            if decision == QMessageBox.StandardButton.Save and not self.window.project_actions.save():
                return False
        try:
            self._prior_capture = (self.controller.capture_project(self.window.project_presentation())
                                   if has_workspace else None)
        except Exception as error:
            self.warn(error)
            return False
        self._prior_project_path = self.controller.projects.path
        self._prior_project_provenance = self.controller.projects.provenance
        self._session_snapshot_taken = True
        return True

    def _restore_prior_workspace(self):
        if not self._session_snapshot_taken:
            return
        capture = self._prior_capture
        if capture is None:
            self.controller.clear_workspace(reason='Batch Review session closed', reviewed=True)
        else:
            from piriview.imaging.service import ImagingService
            from piriview.segmentation.service import SegmentationService
            from piriview.measurements import MeasurementService
            from piriview.three_d.service import ThreeDService
            from piriview.project.service import PreparedWorkspace, prepare_navigation
            from piriview.quantification.adapters import OwnerInputs
            from piriview.quantification.history import verify_archive
            imaging = ImagingService.from_workspace(capture.imaging)
            segmentation = SegmentationService(self.controller.current_user)
            segmentation.commit(capture.masks, replace_workspace=True)
            segmentation.select(capture.segment_selection)
            navigation, presentation, workspace_state = prepare_navigation(imaging, segmentation,
                capture.navigation, capture.presentation, capture.workspace_state, strict=True)
            measurements = MeasurementService(self.controller.current_user)
            measurements.restore(capture.measurements)
            three_d = ThreeDService.restored(capture.three_d_scene, imaging, segmentation)
            from piriview.vascular.service import VascularService
            vascular = VascularService()
            vascular.restore(capture.vascular_annotations, saved=capture.vascular_saved)
            verified = verify_archive(capture.analyses, OwnerInputs(imaging, segmentation, measurements))
            prepared = PreparedWorkspace(imaging, segmentation, navigation, presentation,
                measurements, three_d, capture.project_provenance, capture.analyses, verified, vascular, workspace_state)
            stamp = self.controller.project_stamp()
            self.controller.commit_project(prepared, self._prior_project_path or '', stamp, _batch=True)
            self.controller.projects.path = self._prior_project_path
            self.controller.projects.provenance = self._prior_project_provenance
        self._session_snapshot_taken = False
        self._prior_capture = None
        self._prior_project_path = None
        self._prior_project_provenance = None

    def _dirty_navigation_choice(self, destination):
        if not self.batch.active or not self.batch.content_dirty():
            return 'saved'
        choice = QMessageBox.question(self.window, 'Unsaved Batch Review edits',
            f'The current case has unsaved scientific edits. Save before {destination}?',
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
            QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if choice == QMessageBox.StandardButton.Cancel:
            return 'cancel'
        if choice == QMessageBox.StandardButton.Discard:
            return 'discard'
        while not self.save():
            retry = QMessageBox.question(self.window, 'Batch save failed',
                'Retry saving, continue without saving, or stay on this case?',
                QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Discard |
                QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
            if retry == QMessageBox.StandardButton.Retry:
                continue
            return 'discard' if retry == QMessageBox.StandardButton.Discard else 'cancel'
        return 'saved'

    def _restore_active_saved_revision(self):
        case_id = self.batch.active_case_id
        if case_id is None:
            return True
        stamp, digest = self.controller.project_stamp(), self.batch.store.digest
        try:
            document, resolver = run_batch_task(self.window, 'Restoring the saved case revision…',
                lambda cancel: self.batch.read_case(case_id, cancel))
            if resolver.unresolved():
                raise ValueError('Locate the original sources before discarding the live edits')
            prepared = run_batch_task(self.window, 'Restoring the saved case revision…',
                lambda cancel: self.batch.prepare(case_id, document, resolver, cancel))
            self.batch.activate(case_id, prepared, stamp, digest)
            return True
        except Exception as error:
            self.warn(error)
            return False

    def start(self, case_id):
        if not case_id:
            return False
        if self.batch.active_case_id == case_id:
            if self.dialog is not None:
                self.dialog.hide()
            self.refresh()
            self._show_review_palette()
            return True
        if self.batch.active:
            choice = self._dirty_navigation_choice('opening another case')
            if choice == 'cancel':
                return False
            if choice == 'discard' and not self._restore_active_saved_revision():
                return False
        elif not self._capture_prior_workspace():
            return False
        stamp = self.controller.project_stamp()
        digest = self.batch.store.digest
        try:
            document, resolver = run_batch_task(self.window, 'Verifying the saved case and original sources…',
                lambda cancel: self.batch.read_case(case_id, cancel))
            if resolver.unresolved():
                recovery = SourceRecoveryDialog(resolver, self.window)
                accepted = recovery.exec() == QDialog.DialogCode.Accepted
                recovery.deleteLater()
                if not accepted:
                    return False
            prepared = run_batch_task(self.window, 'Preparing the saved case…',
                lambda cancel: self.batch.prepare(case_id, document, resolver, cancel))
            self.batch.activate(case_id, prepared, stamp, digest)
            if self.dialog is not None:
                self.dialog.hide()
            self.refresh()
            self._show_review_palette()
            return True
        except Exception as error:
            self.warn(error)
            return False

    def move(self, delta):
        target = self.batch.neighbour(delta)
        if target is None and delta > 0:
            return self.return_to_manager()
        return self.start(target)

    def finalize(self):
        if not self.batch.active:
            return False
        if self.dialog is None:
            self.dialog = BatchWorkspace(self)
        return self.dialog.review('ready', (self.batch.active_case_id,))

    def case_values(self):
        if not self.batch.active or not self.case_values_button.isEnabled():
            return
        if self.dialog is None:
            self.dialog = BatchWorkspace(self)
        self.dialog.edit_fields(case_ids=(self.batch.active_case_id,))

    def return_to_manager(self):
        if self.batch.active:
            if self._dirty_navigation_choice('returning to Batch Workspace') == 'cancel':
                return False
            self.controller.clear_workspace(reason='Returned to Batch Workspace manager', reviewed=True)
            self.batch.end()
        self.refresh()
        self.show()
        return True

    def end(self, *, reopen=True):
        if reopen:
            return self.return_to_manager()
        return self.close_session()

    def close_session(self):
        if self.batch.store is None:
            return True
        if self.batch.active and self._dirty_navigation_choice('closing the Batch session') == 'cancel':
            return False
        try:
            if self.batch.active:
                self.controller.clear_workspace(reason='Batch Review session closing', reviewed=True)
                self.batch.end()
            if self.batch._legacy_user is not None:
                if not self.window.switch_account_runtime(self.batch._online_user.user_id):
                    return False
            self._restore_prior_workspace()
            self.batch.detach()
            self.window.viewer_status.user_label.setText(
                self.controller.current_user.session_label)
            if self.dialog is not None:
                self.dialog.hide()
            self.refresh()
            self.window.statusBar().showMessage('Batch Workspace session closed')
            return True
        except Exception as error:
            self.warn(error)
            return False

    def terminate(self):
        """Compatibility alias for explicitly closing the Batch session."""
        return self.close_session()

    def return_saved(self):
        if not self.batch.active or self.batch.content_dirty():
            return False
        if self.dialog is None:
            self.dialog = BatchWorkspace(self)
        return self.dialog.review('return_saved', (self.batch.active_case_id,))

    def notes(self):
        old = self.batch.store.catalogue.case(self.batch.active_case_id).current
        dialog = Form('Case notes and annotation completeness — not approval', self.window)
        requirement = QLabel(self.batch.store.catalogue.definition.coverage_requirement or
                             'No annotation completeness requirement specified')
        requirement.setTextFormat(Qt.TextFormat.PlainText)
        requirement.setWordWrap(True)
        dialog.layout.insertWidget(0, requirement)
        notes = dialog.field('Case notes', old.notes, multiline=True)
        coverage = dialog.field('Annotation completeness / limitations', old.coverage, multiline=True)
        dialog.buttons()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Failed saves leave these user-entered values available for retry.
            while not self.save(notes=notes.toPlainText(), coverage=coverage.toPlainText(), force=True):
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    break
        dialog.deleteLater()

    def discard_active(self):
        if not self.batch.active:
            return
        answer = QMessageBox.question(self.window, 'Discard active working copy?',
            'Discard unsaved edits and end this active case? Saved checkpoints will not be changed. '
            'Use Save As outside the batch folder first if you need to retain a separate recovery copy. '
            'The project catalogue will be reloaded to pick up assignments and other local changes.',
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Discard:
            return
        path = self.batch.store.path
        try:
            self.controller.clear_workspace(reason='Batch working copy explicitly discarded', reviewed=True)
            self.batch.end()
            self.batch.detach()
            self.batch.attach(self.batch.open(path))
        except Exception as error:
            self.warn(error)
        self.refresh()


class DirectCaseDialog(QDialog):
    """Review discovered sources and name independent one-channel cases."""
    def __init__(self, scan, parent=None, *, associated=False):
        super().__init__(parent)
        self.scan = scan
        self.setWindowTitle('Add image cases')
        self.resize(880, 560)
        layout = QVBoxLayout(self)
        hint = QLabel('Each included image or DICOM series becomes one case. Edit every case name separately. ' +
                      ('Each case keeps only its reviewed associated segmentations; previews follow one at a time.'
                       if associated else 'Use “Add image + segmentation” for paired cases, or “Add current workspace” for multi-image cases.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(len(scan.candidates), 4)
        self.table.setHorizontalHeaderLabels(('Include', 'Case name', 'Patient / group', 'Source'))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 2, 3):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.checks, self.names, self.patients = [], [], []
        used = {}
        for row, candidate in enumerate(scan.candidates):
            checked = QCheckBox()
            checked.setChecked(True)
            checked.setAccessibleName(f'Include {candidate.name}')
            self.table.setCellWidget(row, 0, checked)
            base, suggested_patient = suggested_case_identity(candidate)
            base = base.strip() or f'Case {row + 1}'
            used[base.casefold()] = used.get(base.casefold(), 0) + 1
            suggested = base if used[base.casefold()] == 1 else f'{base} ({used[base.casefold()]})'
            name, patient = QLineEdit(suggested), QLineEdit(suggested_patient)
            name.setAccessibleName(f'Case name for {candidate.name}')
            patient.setAccessibleName(f'Patient or group for {candidate.name}')
            self.table.setCellWidget(row, 1, name)
            self.table.setCellWidget(row, 2, patient)
            source = QTableWidgetItem(candidate.name)
            source.setToolTip(candidate.summary)
            self.table.setItem(row, 3, source)
            self.checks.append(checked); self.names.append(name); self.patients.append(patient)
        layout.addWidget(self.table, 1)
        issues = QPlainTextEdit('\n'.join(scan.issues))
        issues.setReadOnly(True)
        issues.setVisible(bool(scan.issues))
        issues.setMaximumHeight(90)
        issues.setAccessibleName('Files not added and discovery issues')
        layout.addWidget(issues)
        self.reviewed = QCheckBox('I reviewed the listed sources and case names.')
        layout.addWidget(self.reviewed)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Add selected cases')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def specs(self):
        if not self.reviewed.isChecked():
            raise ValueError('Review the sources and case names before adding them')
        specs = tuple(DirectCaseSpec(candidate.key, self.names[row].text().strip(), self.patients[row].text().strip())
                      for row, candidate in enumerate(self.scan.candidates) if self.checks[row].isChecked())
        if not specs:
            raise ValueError('Select at least one case')
        if any(not spec.name for spec in specs):
            raise ValueError('Every included source needs a case name')
        if len({spec.name.casefold() for spec in specs}) != len(specs):
            raise ValueError('Every included case needs a different name')
        return specs

    def accept(self):
        try:
            self._specs = self.specs()
        except ValueError as error:
            QMessageBox.warning(self, 'Review cases', str(error))
            return
        super().accept()


class AssociatedCaseDialog(ImportReviewDialog):
    """Normal Open associations, reviewed and registered one image case at a time."""
    def __init__(self, controller, parent=None):
        super().__init__(controller, parent=parent)
        self.setWindowTitle('Add image and segmentation cases')
        self._case_specs = None
        self.resize(1120, 650)
        self.mode.setCurrentIndex(self.mode.findData(True))
        self.mode.setEnabled(False)
        self.mode.hide()
        for label in self.findChildren(QLabel):
            if label.text() == 'Open mode':
                label.hide()
            elif label.text().startswith('Build a batch with files and folders'):
                label.setText('Each Image becomes one case, with its referenced segmentation files. Images can be added alone. '
                              'Choose Segmentation only for masks and review each reference and overlay. '
                              'For multiple images, the next step reviews each case name separately.')
        self.details.hide()
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        case_box = QGroupBox('Single-case identity (multiple case names are reviewed in the next step)')
        case_form = QFormLayout(case_box)
        self.case_name = QLineEdit()
        self.case_name.setAccessibleName('Associated case name')
        self.patient_id = QLineEdit()
        self.patient_id.setAccessibleName('Associated patient or group ID')
        self._name_edited = self._patient_edited = False
        self.case_name.textEdited.connect(lambda _text: setattr(self, '_name_edited', True))
        self.patient_id.textEdited.connect(lambda _text: setattr(self, '_patient_edited', True))
        case_form.addRow('Case name', self.case_name)
        case_form.addRow('Patient / group ID (recommended)', self.patient_id)
        self.layout().insertWidget(0, case_box)

    def add_paths(self, paths):
        super().add_paths(paths)
        if self.scan.candidates and not (self._name_edited and self._patient_edited):
            def priority(candidate):
                path = getattr(candidate.descriptor, 'source_path', '')
                filename = Path(path).name
                if re.search(r'_0000(?:\.[^.]+)*(?:\.gz)?$', filename, re.IGNORECASE):
                    return 0
                if (getattr(candidate.descriptor, 'modality', '') in ('SEG', 'RTSTRUCT')
                        or re.search(r'(?:^|[_ .-])(mask|seg|label)(?:$|[_ .-])',
                                     filename, re.IGNORECASE)):
                    return 2
                return 1
            candidate = min(self.scan.candidates, key=priority)
            name, patient = suggested_case_identity(candidate)
            if not self._name_edited:
                self.case_name.setText(name)
            if not self._patient_edited:
                self.patient_id.setText(patient)

    def _refresh_choices(self):
        super()._refresh_choices()
        for control in self.associate_buttons:
            control.setVisible(False)
        self.table.resizeRowsToContents()

    def _prepare(self):
        try:
            if not self.reviewed.isChecked():
                raise ValueError('Review the image and every segmentation association before adding cases')
            choices = self.choices()
            groups = associated_case_groups(self.scan, choices)
            if len(groups) == 1:
                name, patient, _ = self.case_data()
                specs = (DirectCaseSpec(next(iter(groups)), name, patient),)
            else:
                from piriview.imaging.imports import ImportScan
                images = ImportScan(tuple(c for c in self.scan.candidates if c.key in groups), self.scan.issues, len(groups))
                review = DirectCaseDialog(images, self, associated=True)
                review.setWindowTitle('Review paired case names')
                try:
                    if review.exec() != QDialog.DialogCode.Accepted:
                        return
                    specs = review.specs()
                finally:
                    review.deleteLater()
            for spec in specs:
                if not self._preview_case(spec.name, *groups[spec.candidate_id]):
                    return
            self._case_specs = specs
            self.accept()
        except Exception as error:
            QMessageBox.warning(self, 'Review associated case', str(error))

    def _preview_case(self, name, scan, choices):
        prepared = run_import_task(self, f'Preparing case: {name}',
            lambda: self.controller.prepare_import(scan, choices, replace_workspace=True))
        preview = ImportPreviewDialog(self.controller, prepared, self)
        preview.setWindowTitle(f'Review case: {name}')
        for label in preview.findChildren(QLabel):
            if label.text().startswith('Replace:'):
                label.setText('Preview only: the current workspace is unchanged.\n'
                              'Check the image and every mask overlay before confirming this case.')
        preview.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Confirm case preview')
        try:
            return preview.exec() == QDialog.DialogCode.Accepted
        finally:
            # The dialog is deleted on a later Qt event; do not pin this case's
            # decoded masks while preparing the next one or writing checkpoints.
            preview.session = None
            preview.deleteLater()

    def case_specs(self):
        if self._case_specs is not None:
            return self._case_specs
        name, patient, choices = self.case_data()
        image = next(choice for choice in choices if choice.role == ImportRole.IMAGE)
        return (DirectCaseSpec(image.candidate_id, name, patient),)

    def case_data(self):
        name = self.case_name.text().strip()
        if not name:
            raise ValueError('Enter a case name')
        choices = self.choices()
        images = tuple(choice for choice in choices if choice.role == ImportRole.IMAGE)
        masks = tuple(choice for choice in choices if choice.role == ImportRole.SEGMENTATION)
        if len(images) != 1:
            raise ValueError('Choose exactly one item as Image for this case')
        if any(choice.target_id != images[0].candidate_id for choice in masks):
            raise ValueError('Every included segmentation must use the case image as its reference')
        if not self.reviewed.isChecked():
            raise ValueError('Review the image and every segmentation association before adding this case')
        return name, self.patient_id.text().strip(), choices


class DatasetSnapshotDialog(QDialog):
    """Publish data without mandatory anatomical-completeness declarations."""
    ROLES = (
        ('Reference annotation', TargetRole.REFERENCE),
        ('Reviewed correction', TargetRole.REVIEWED_CORRECTION),
        ('Prediction only', TargetRole.PREDICTION),
    )

    def __init__(self, definition, cases, parent=None, *, selectable=False, selected_fields=None, unified=False):
        super().__init__(parent)
        self.cases = tuple(cases)
        self.selected_fields = selected_fields or {}
        self.setWindowTitle('Create immutable dataset snapshot')
        self.resize(940, 520)
        layout = QVBoxLayout(self)
        hint = QLabel('This freezes the exact selected checkpoints and their image–segmentation associations. '
                      'Original image files remain referenced and are verified when the snapshot is used. '
                      'Later case edits create new checkpoints and do not change this snapshot.')
        if unified:
            hint.setText('Portable Dataset: exact saved content and provenance are copied. Original medical-image metadata may contain patient identifiers; this is not anonymization.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        self.dataset_name = QLineEdit(definition.name + ' dataset')
        self.dataset_id = QLineEdit(suggested_dataset_id(definition.name, definition.project_id))
        self.dataset_id.setAccessibleName('Dataset snapshot identity')
        form.addRow('Dataset name', self.dataset_name)
        form.addRow('Dataset ID', self.dataset_id)
        layout.addLayout(form)
        self.table = QTableWidget(len(self.cases), 3)
        self.table.setHorizontalHeaderLabels(('Case', 'Review status', 'Target role'))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.roles = []
        self.included = []
        if selectable:
            self.table.setColumnCount(4)
            self.table.setHorizontalHeaderLabels(('Case', 'Review status', 'Target role', 'Include'))
        for row, case in enumerate(self.cases):
            for column, value in enumerate((case.name, case.status)):
                item = QTableWidgetItem(value)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, column, item)
            role = QComboBox()
            for title, value in self.ROLES:
                role.addItem(title, value)
            self.table.setCellWidget(row, 2, role)
            self.roles.append(role)
            if selectable:
                included = QCheckBox('Include case'); included.setChecked(True)
                included.setAccessibleName('Include ' + case.name)
                self.table.setCellWidget(row, 3, included)
                self.included.append(included)
        layout.addWidget(self.table, 1)
        self.confirmed = QCheckBox('I reviewed the selected content and target roles.')
        layout.addWidget(self.confirmed)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Continue…' if unified else 'Choose snapshot file…')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self):
        dataset_id = self.dataset_id.text().strip()
        if not dataset_id:
            raise ValueError('Enter a dataset ID')
        if not self.confirmed.isChecked():
            raise ValueError('Confirm the selected content and target roles')
        selections = []
        for row, case in enumerate(self.cases):
            if self.included and not self.included[row].isChecked():
                continue
            selections.append(DatasetCaseSelection(case.case_id, TargetCompleteness.UNSPECIFIED,
                TargetRole(self.roles[row].currentData()), self.selected_fields.get(case.case_id, ())))
        if not selections:
            raise ValueError('Select at least one case')
        return dataset_id, self.dataset_name.text().strip(), tuple(selections)

    def accept(self):
        try:
            self._values = self.values()
        except ValueError as error:
            QMessageBox.warning(self, 'Dataset snapshot', str(error))
            return
        super().accept()


class ProjectTeamDialog(QDialog):
    ROLES = ('administrator', 'reviewer')

    def __init__(self, catalogue, profiles, parent=None, *, resolve_account=None, current_user=None):
        super().__init__(parent)
        self.resolve_account = resolve_account
        self.owner_id = catalogue.definition.owner.user_id
        self.owner_user = UserIdentity(self.owner_id, catalogue.definition.owner.username)
        self.admin_identity = current_user or UserIdentity(self.owner_id, catalogue.definition.owner.username)
        self.setWindowTitle('Project team — PiriView accounts')
        layout = QVBoxLayout(self)
        notice = QLabel('Owner: ' + catalogue.definition.owner.display_name + ' (permanent administrator).\n'
                        'Add a registered account by username or email, without its password. '
                        'For an unregistered email, create a pending invitation; access begins only after '
                        'that person verifies their email, signs in and accepts it.\n'
                        'Local application permissions only; not network or file-system access control.\n'
                        'Removing a member or pending invitation leaves their cases unassigned. '
                        'The creator cannot be removed.')
        notice.setWordWrap(True)
        notice.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(notice)
        if catalogue.identity_migrations:
            recent = catalogue.identity_migrations[-5:]
            audit = QLabel('Verified project migrations (' + str(len(catalogue.identity_migrations)) + '):\n'
                + '\n'.join(item.source.username + ' → ' + item.target.username + ' · '
                            + item.performed_by.recorded_at for item in recent))
            audit.setTextFormat(Qt.TextFormat.PlainText)
            audit.setWordWrap(True)
            layout.addWidget(audit)
        verified = {p.user_id: p for p in profiles}
        self.unresolved_members = tuple(m for m in catalogue.members
            if m.user.user_id.startswith('local:') and m.user.user_id not in verified)
        unresolved_ids = {m.user.user_id for m in self.unresolved_members}
        if self.unresolved_members:
            notice.setText(notice.text() + '\n' + str(len(self.unresolved_members))
                           + ' legacy project member(s) are not verified on this computer; '
                           + 'their existing roles can be removed, but not changed here.')
        users = {}
        for member in catalogue.members:
            try:
                if (not member.user.user_id.startswith('local:')
                        and str(UUID(member.user.user_id)) != member.user.user_id):
                    raise ValueError('Invalid project member identity')
            except (TypeError, ValueError) as error:
                raise ValueError('Project contains an unresolved member identity') from error
            users[member.user.user_id] = verified.get(member.user.user_id, member.user)
        self.users = (self.owner_user, *sorted(users.values(), key=lambda u: u.username.casefold()))
        roles = {m.user.user_id: m.roles for m in catalogue.members}
        self.assigned_case_counts = {user.user_id: len(
            catalogue.assignment_for('account', user.user_id).case_ids)
            if catalogue.assignment_for('account', user.user_id) else 0 for user in self.users}
        self.table = QTableWidget(len(self.users), 2)
        self.table.setHorizontalHeaderLabels(('PiriView account', 'Role'))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.choices = []
        for row, user in enumerate(self.users):
            owner = user.user_id == self.owner_id
            item = QTableWidgetItem(user.username + (' (Project creator)' if owner else ''))
            unresolved = user.user_id in unresolved_ids
            item.setToolTip('Permanent project Administrator' if owner else
                'Legacy account not verified on this computer' if unresolved else 'Project member')
            self.table.setItem(row, 0, item)
            choice = QComboBox()
            for label, value in (('Unassigned', None), ('Administrator', 'administrator'),
                                 ('Reviewer', 'reviewer')):
                choice.addItem(label, value)
            current = ('administrator',) if owner else roles.get(user.user_id, ())
            choice.setCurrentIndex(choice.findData(current[0] if current else None))
            choice.setEnabled(not (owner or unresolved))
            self.table.setCellWidget(row, 1, choice)
            self.choices.append(choice)
        layout.addWidget(self.table)
        self.empty_hint = QLabel('No other project members yet.')
        self.empty_hint.setVisible(len(self.users) == 1)
        layout.addWidget(self.empty_hint)
        self.accepted_invitations = tuple(i for i in catalogue.invitations if i.accepted_by is not None)
        self.pending_invitations = [i for i in catalogue.invitations if i.accepted_by is None]
        self.pending_assigned_counts = {item.invitation_id: len(
            catalogue.assignment_for('pending', item.invitation_id).case_ids)
            if catalogue.assignment_for('pending', item.invitation_id) else 0
            for item in self.pending_invitations}
        self.pending_table = QTableWidget(len(self.pending_invitations), 2)
        self.pending_table.setHorizontalHeaderLabels(('Invitation awaiting acceptance', 'Role after acceptance'))
        self.pending_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.pending_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.pending_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for row, invitation in enumerate(self.pending_invitations):
            self._show_pending_row(row, invitation)
        layout.addWidget(self.pending_table)
        controls = QHBoxLayout()
        self.add_button = QPushButton('Add by email or username…')
        self.add_button.setEnabled(resolve_account is not None)
        self.add_button.clicked.connect(self.add_team_account)
        controls.addWidget(self.add_button)
        self.remove_member_button = QPushButton('Remove selected member')
        set_button_icon(self.remove_member_button, 'remove')
        self.remove_member_button.setToolTip('Revoke this member’s project role when you save the team')
        self.remove_member_button.setAccessibleName('Remove selected project member')
        self.remove_member_button.setEnabled(False)
        self.table.itemSelectionChanged.connect(lambda:
            self.remove_member_button.setEnabled(self.table.currentRow() > 0))
        self.remove_member_button.clicked.connect(self.remove_member)
        controls.addWidget(self.remove_member_button)
        self.remove_pending_button = QPushButton('Remove pending')
        self.remove_pending_button.clicked.connect(self.remove_pending)
        controls.addWidget(self.remove_pending_button)
        layout.addLayout(controls)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(720, 500)

    def _show_pending_row(self, row, invitation):
        self.pending_table.setItem(row, 0, QTableWidgetItem(
            (invitation.name + ' · ' if invitation.name else '') + invitation.email))
        self.pending_table.setItem(row, 1, QTableWidgetItem(invitation.role.title()))

    def remove_member(self):
        row = self.table.currentRow()
        if row <= 0:
            return
        user = self.users[row]
        assigned = self.assigned_case_counts.get(user.user_id, 0)
        message = (f'Remove {user.username} from this project team when you save? '
                   'Their account will still exist, and earlier work remains attributed to them.')
        if assigned:
            message += f' Their {assigned} assigned case(s) will become unassigned.'
        if QMessageBox.question(self, 'Remove project member?', message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.users = self.users[:row] + self.users[row + 1:]
        self.choices.pop(row)
        self.table.removeRow(row)
        self.empty_hint.setVisible(len(self.users) == 1)
        self.remove_member_button.setEnabled(self.table.currentRow() > 0)

    def remove_pending(self):
        row = self.pending_table.currentRow()
        if row >= 0:
            invitation = self.pending_invitations[row]
            assigned = self.pending_assigned_counts.get(invitation.invitation_id, 0)
            if assigned and QMessageBox.question(self, 'Remove pending invitation?',
                    f'Remove {invitation.email} and leave their {assigned} assigned case(s) unassigned when you save?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            self.pending_invitations.pop(row)
            self.pending_table.removeRow(row)

    def add_team_account(self):
        if self.resolve_account is None:
            return
        handle, accepted = QInputDialog.getText(self, 'Add a PiriView account',
            'Enter the account username or email (no password):')
        if not accepted:
            return
        try:
            user = run_import_task(self, 'Looking up the exact account…',
                lambda: self.resolve_account(handle), title='Project team')
            if user is None:
                if '@' not in handle:
                    raise ValueError('That username is not registered. Use an email for a pending invitation.')
                email = normalized_invitation_email(handle.strip())
                if any(i.email == email for i in self.pending_invitations):
                    raise ValueError('This email already has a pending invitation.')
                if QMessageBox.question(self, 'Add pending invitation?',
                        'No verified PiriView account was found for this email. '
                        'Add a pending invitation? It grants no access until that email is verified '
                        'and the signed-in recipient accepts it.',
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                    return
                name, accepted = QInputDialog.getText(self, 'Pending Reviewer name',
                    'Recipient name:')
                if not accepted:
                    return
                if not name.strip():
                    raise ValueError('Enter a pending recipient name')
                invitation = PendingInvitation(uuid4().hex, email, 'reviewer',
                    Attribution.capture(self.admin_identity), name=name.strip())
                self.pending_invitations.append(invitation)
                row = self.pending_table.rowCount()
                self.pending_table.insertRow(row)
                self._show_pending_row(row, invitation)
                self.pending_table.selectRow(row)
                return
            if not isinstance(user, UserIdentity) or user.user_id == self.owner_id:
                raise ValueError('Another registered PiriView account is required.')
            if any(existing.user_id == user.user_id for existing in self.users):
                QMessageBox.information(self, 'Project team', 'This account is already in the list.')
                return
            selected_role, accepted = QInputDialog.getItem(self, 'Registered team role',
                'Assign a role to this account:', ('Reviewer', 'Administrator'), 0, False)
            if not accepted:
                return
            self.users = (*self.users, user)
            row = self.table.rowCount()
            self.table.insertRow(row)
            item = QTableWidgetItem(user.username)
            item.setToolTip('Verified PiriView account')
            self.table.setItem(row, 0, item)
            choice = QComboBox()
            for label, role in (('Unassigned', None), ('Administrator', 'administrator'),
                                ('Reviewer', 'reviewer')):
                choice.addItem(label, role)
            choice.setCurrentIndex(choice.findData(selected_role.lower()))
            self.table.setCellWidget(row, 1, choice)
            self.choices.append(choice)
            self.empty_hint.hide()
            self.table.selectRow(row)
        except Exception as error:
            QMessageBox.warning(self, 'Account not added', str(error))

    def members(self):
        result = []
        for user, choice in zip(self.users, self.choices):
            if user.user_id != self.owner_id and choice.currentData() is not None:
                result.append(Member(user, (choice.currentData(),)))
        return tuple(result)

    def invitations(self):
        return (*self.accepted_invitations, *self.pending_invitations)


class CaseAssignmentDialog(QDialog):
    def __init__(self, catalogue, cases, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f'Assign {len(cases)} selected case(s)')
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Assign the selected cases to a project account or pending email. '
                                'A pending recipient gains access only after accepting the invitation.'))
        self.choice = QComboBox()
        self.choice.addItem('Unassigned', None)
        owner = catalogue.definition.owner
        self.choice.addItem(f'{owner.username} (Project creator)', owner.user_id)
        for member in catalogue.members:
            self.choice.addItem(f'{member.user.username} ({member.roles[0].title()})', member.user.user_id)
        for invitation in catalogue.invitations:
            if invitation.accepted_by is None:
                self.choice.addItem(f'{invitation.email} (Pending {invitation.role.title()})',
                                    'invitation:' + invitation.invitation_id)
        common = {'invitation:' + case.pending_assignee_invitation_id
                  if case.pending_assignee_invitation_id else case.reviewer_id for case in cases}
        if len(common) == 1:
            self.choice.setCurrentIndex(max(0, self.choice.findData(next(iter(common)))))
        layout.addWidget(self.choice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def assignments(self):
        selected = self.choice.currentData()
        return ({'pending_invitation_id': selected.removeprefix('invitation:')}
                if isinstance(selected, str) and selected.startswith('invitation:')
                else {'reviewer_id': selected})


class BatchWorkspace(QDialog):
    def __init__(self, actions):
        super().__init__(actions.window)
        self.actions, self.batch = actions, actions.batch
        self._selection_hint = None
        self._selection_hints = ()
        self._check_states = {}
        self._outline_cache = {}
        self._changing_checks = False
        self._draft_order = None
        self.setWindowTitle('Batch Workspace — cases and review')
        self.setModal(False)
        self.setSizeGripEnabled(True)
        self.resize(1280, 760)
        layout = QVBoxLayout(self)

        header = QHBoxLayout()
        self.project_title = QLabel('No batch project open')
        self.project_title.setStyleSheet('font-size: 17px; font-weight: 650;')
        self.project_title.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.project_title, 1)
        self.new_button = button('New…', 'add', self.new, header)
        self.open_button = button('Open…', 'open', self.open, header)
        self.project_portable_button = QPushButton('Portable…')
        set_button_icon(self.project_portable_button, 'save')
        self.project_portable_button.setToolTip('Export or import an offline copy of a complete Batch project')
        self.project_portable_button.setAccessibleName('Portable Batch project')
        portable_menu = QMenu(self.project_portable_button)
        self.export_project_action = portable_menu.addAction(symbol_icon('save'), 'Export current project…')
        self.import_project_action = portable_menu.addAction(symbol_icon('open'), 'Import portable project…')
        self.export_project_action.triggered.connect(self.export_portable_project)
        self.import_project_action.triggered.connect(self.import_portable_project)
        self.project_portable_button.setMenu(portable_menu)
        header.addWidget(self.project_portable_button)
        self.settings_button = button('Project details…', 'edit', self.settings, header)
        self.continue_button = button('Continue editing', 'right', self.continue_editing, header,
            'Return to the active case without ending or detaching this Batch Workspace')
        self.close_session_button = button('Close Batch Session…', 'close', self.actions.close_session, header,
            'Safely close Batch Review and restore the previous normal viewer workspace')
        button('Hide', 'close', self.close, header,
               'Hide this manager without ending the Batch session')
        layout.addLayout(header)
        collaboration_row = QHBoxLayout()
        self.assign_button = button('Assignments…', 'assignment', self.assign, collaboration_row)
        self.discard_button = button('Discard edits / reload…', 'close', self.actions.discard_active, collaboration_row)
        self.statistics_button=button('Statistics…','stats',self.statistics,collaboration_row)
        statistics_menu=QMenu(self.statistics_button)
        statistics_menu.addAction('Statistics…',self.statistics)
        statistics_menu.addAction('Statistics on accepted predictions…',lambda:self.statistics(accepted_predictions=True))
        self.statistics_button.clicked.disconnect()
        self.statistics_button.setMenu(statistics_menu)
        self.inference_button=button('AI inference…','ai',self.inference,collaboration_row)
        collaboration_row.addStretch()
        layout.addLayout(collaboration_row)
        self.project_path = QLabel('Create or open a project. No AI engine is needed.')
        self.project_path.setTextFormat(Qt.TextFormat.PlainText)
        self.project_path.setWordWrap(True)
        layout.addWidget(self.project_path)

        left_layout = layout
        tool_container = QWidget()
        right_layout = QHBoxLayout(tool_container)
        filter_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search cases, segmentations, labels, ROIs, fields or category values')
        self.search.setAccessibleName('Search Batch Workspace')
        self.state_filter = QComboBox(); self.state_filter.setAccessibleName('Filter by state')
        self.type_filter = QComboBox(); self.type_filter.setAccessibleName('Filter by type')
        self.reviewer_filter = QComboBox(); self.reviewer_filter.setAccessibleName('Filter by assignee')
        self.scalar_filter = QLineEdit(); self.scalar_filter.setAccessibleName('Scalar case field filter')
        self.scalar_filter.setPlaceholderText('Scalar: e.g. Score >= 2.5')
        self.scalar_filter.setMaximumWidth(200)
        for combo, title, values in (
                (self.state_filter, 'All states', ('Unsaved', 'Saved', 'Ready', 'Finalized')),
                (self.type_filter, 'All types', ('Image', 'Image + segmentation', 'Fusion', 'Fusion + segmentation', 'Segmentation only'))):
            combo.addItem(title, '')
            for value in values:
                combo.addItem(value, value)
        self.reviewer_filter.addItem('All assignees', '')
        filter_row.addWidget(self.search, 1); filter_row.addWidget(self.state_filter)
        filter_row.addWidget(self.type_filter); filter_row.addWidget(self.reviewer_filter)
        filter_row.addWidget(self.scalar_filter)
        self.select_filtered_button = button('Select all filtered', 'check', self.select_all_filtered, filter_row,
            'Check every currently visible case and all of its scientific children')
        self.select_entire_button = button('Select entire batch', 'check', self.select_entire_batch, filter_row,
            'Check every visible-to-you case, including cases hidden by filters')
        left_layout.addLayout(filter_row)

        self.table = BatchManagerTree()
        self.table.setColumnCount(6)
        self.table.setHeaderLabels(('Item name', 'Type', 'Segmentations', 'ROIs', 'State', 'Assigned to'))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAccessibleName('Batch cases and scientific objects')
        self.table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(5, 240)
        self.table.header().setSectionsClickable(True)
        self.table.setSortingEnabled(False)
        self.table.itemSelectionChanged.connect(self._case_selection_changed)
        self.table.currentItemChanged.connect(lambda *_: self._selection_controls())
        self.table.itemChanged.connect(self._check_changed)
        self.table.itemDoubleClicked.connect(self._activate_item)
        self.table.header().sectionClicked.connect(self._sort_clicked)
        self.search.textChanged.connect(self._apply_filters)
        self.state_filter.currentIndexChanged.connect(self._apply_filters)
        self.type_filter.currentIndexChanged.connect(self._apply_filters)
        self.reviewer_filter.currentIndexChanged.connect(self._apply_filters)
        self.scalar_filter.textChanged.connect(self._apply_filters)
        left_layout.addWidget(self.table, 1)

        associated_row = QHBoxLayout()
        self.add_associated_button = QPushButton('Add items…')
        set_button_icon(self.add_associated_button, 'add')
        self.add_associated_button.setToolTip('Propose new Batch items from logical sources; review roles, grouping, geometry and fusion before adding')
        self.add_associated_button.setAccessibleName('Add items')
        self.add_cases_menu = QMenu(self.add_associated_button)
        self.add_files_action = self.add_cases_menu.addAction(symbol_icon('open'), 'Add files…')
        self.add_folder_action = self.add_cases_menu.addAction(symbol_icon('open'), 'Add folder…')
        self.add_associated_action = self.add_cases_menu.addAction(symbol_icon('add'), 'Add image + segmentation…')
        self.add_files_action.triggered.connect(lambda checked=False: self.add_files())
        self.add_folder_action.triggered.connect(lambda checked=False: self.add_folder())
        self.add_associated_action.triggered.connect(lambda checked=False: self.add_associated())
        self.add_associated_button.setMenu(self.add_cases_menu)
        associated_row.addWidget(self.add_associated_button)
        self.item_actions_button = QPushButton('Item actions…')
        self.item_actions_button.setAccessibleName('Item actions')
        self.item_actions_button.setToolTip('Structural actions on the highlighted saved item; each action creates a new revision')
        set_button_icon(self.item_actions_button, 'edit')
        self.item_actions_menu = QMenu(self.item_actions_button)
        self.structure_actions = {}
        for key, title in (('add_segmentations', 'Add segmentation(s)…'),
                ('add_image', 'Add image…'), ('add_fusion', 'Add fusion image…'),
                ('break_fusion', 'Break fusion'), ('replace_segmentation', 'Replace segmentation…')):
            entry = self.item_actions_menu.addAction(symbol_icon('edit'), title)
            entry.triggered.connect(lambda checked=False, operation=key: self.structure(operation))
            self.structure_actions[key] = entry
        self.item_actions_button.setMenu(self.item_actions_menu)
        self.patient_groups_action = self.item_actions_menu.addAction(
            symbol_icon('edit'), 'Suggest missing patient/group IDs…')
        self.patient_groups_action.setToolTip('Review primary-image suggestions for checked cases with empty patient/group IDs')
        self.patient_groups_action.triggered.connect(self.suggest_patient_groups)
        associated_row.addWidget(self.item_actions_button)
        self.label_actions_button = QPushButton('Labels…')
        set_button_icon(self.label_actions_button, 'edit')
        self.label_actions_menu = QMenu(self.label_actions_button)
        for action, title in (('add', 'Add blank label…'), ('rename', 'Rename label…'),
                              ('delete', 'Delete label…'), ('color', 'Set label color…'),
                              ('lock', 'Toggle label lock')):
            entry = self.label_actions_menu.addAction(symbol_icon('edit'), title)
            if action == 'add': self.add_label_entry = entry
            entry.triggered.connect(lambda checked=False, action=action: self.label_action(action))
        self.label_actions_button.setMenu(self.label_actions_menu)
        associated_row.addWidget(self.label_actions_button)
        self.add_button = button('Add current workspace…', 'add', self.add, associated_row,
            'Register the current reviewed multi-image workspace, imported masks and measurements')
        left_layout.addLayout(associated_row)
        edit_row = QHBoxLayout()
        self.rename_button = button('Rename…', 'edit', self.rename, edit_row)
        self.remove_button = button('Remove selected', 'remove', self.remove, edit_row,
            'Remove selected cases from this catalogue; original images and saved checkpoint files are retained')
        self.up_button = button('Move up', 'up', lambda: self.reorder(-1), edit_row)
        self.down_button = button('Move down', 'down', lambda: self.reorder(1), edit_row)
        self.save_order_button = button('Save order', 'save', self.save_order, edit_row,
            'Commit the draft review order used by later Review navigation')
        self.schema_button = button('Define fields…', 'edit', self.edit_schema, edit_row,
            'Define shared field names and types for checked cases, or the highlighted case')
        self.fields_button = button('Enter case value…', 'edit', self.edit_fields, edit_row,
            'Enter a value for the checked cases, or the highlighted patient case')
        self.comment_button = button('Add comment…', 'edit', self.add_comment, edit_row)
        left_layout.addLayout(edit_row)
        start_row = QHBoxLayout()
        self.start_button = button('Start Review', 'check', self.start, start_row,
            'Start at the first case in the saved review order')
        self.resume_button = button('Resume', 'right', self.resume, start_row)
        self.history_button = button('Review history…', 'info', self.show_review_history, start_row,
            'Read the review actions and notes for the highlighted case')
        left_layout.addLayout(start_row)

        case_group = QGroupBox('Selected case', self)
        case_layout = QVBoxLayout(case_group)
        self.case_title, self.case_meta = QLabel(), QLabel()
        self.case_title.setStyleSheet('font-size: 15px; font-weight: 650;')
        for label in (self.case_title, self.case_meta):
            label.setTextFormat(Qt.TextFormat.PlainText); label.setWordWrap(True)
            case_layout.addWidget(label)
        self.sources = QTableWidget(0, 2)
        self.sources.setHorizontalHeaderLabels(('Channel', 'Saved source'))
        self.sources.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.sources.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sources.setMaximumHeight(150)
        case_layout.addWidget(self.sources)
        self.case_notes = QPlainTextEdit()
        self.case_notes.setReadOnly(True)
        self.case_notes.setAccessibleName('Saved case notes, coverage and review history')
        case_layout.addWidget(self.case_notes, 1)
        case_group.hide()  # compatibility-only widgets; object detail is represented in the tree

        review_row = QHBoxLayout()
        self.ready_button = button('Mark Ready…', 'check', lambda: self.review('ready'), review_row)
        self.approve_button = button('Finalize…', 'check', lambda: self.review('finalized'), review_row)
        self.changes_button = button('Return to Saved…', 'edit', lambda: self.review('return_saved'), review_row)
        right_layout.addLayout(review_row)
        right_layout.addWidget(QLabel('Dataset'))
        package_row = QHBoxLayout()
        self.portable_button = button('Create Dataset…', 'save', self.create_portable, package_row,
            'Create a portable Dataset from the checked scientific content and its required dependencies')
        self.open_package_button = button('Open Dataset…', 'open', self.open_package, package_row)
        self.versions_button = button('Dataset versions…', 'info', self.dataset_versions, package_row)
        right_layout.addLayout(package_row)
        self.dataset_status = QLabel('No Dataset selected')
        self.dataset_status.setTextFormat(Qt.TextFormat.PlainText)
        self.dataset_status.setWordWrap(True)
        right_layout.addWidget(self.dataset_status)
        self._dataset = None
        self.advanced_dialog = QDialog(self)
        self.advanced_dialog.setWindowTitle('Advanced Batch tools')
        advanced_layout = QVBoxLayout(self.advanced_dialog)
        advanced_layout.addWidget(QLabel('Geometry / QC'))
        self.geometry_summary = QLabel()
        self.geometry_summary.setWordWrap(True)
        advanced_layout.addWidget(self.geometry_summary)
        self.geometry_audit_button = button('Audit selected / all', 'check', self.audit_geometry,
            advanced_layout, 'Audit checked cases, or all cases when none are checked')
        self.geometry_repair_button = button('Apply safe automatic repairs…', 'edit', self.repair_geometry, advanced_layout)
        self.geometry_export_button = button('Export QC report…', 'save', self.export_geometry, advanced_layout)
        self.geometry_problems_only = QCheckBox('Show geometry review queue only')
        self.geometry_problems_only.toggled.connect(self.refresh)
        advanced_layout.addWidget(self.geometry_problems_only)
        advanced_layout.addWidget(QLabel('Data export tools'))
        self.export_files_button = button('Export images and segmentations…', 'save', self.export_files, advanced_layout)
        advanced_layout.addWidget(QLabel('Legacy Dataset tools'))
        self.snapshot_button = button('Create reference snapshot only…', 'save', self.snapshot, advanced_layout)
        self.package_button = button('Package existing snapshot…', 'save', self.export_package, advanced_layout)
        self.open_snapshot_button = button('Open reference snapshot…', 'open', self.open_snapshot, advanced_layout)
        button('Close', 'close', self.advanced_dialog.close, advanced_layout)
        self.advanced_button = button('Advanced…', 'edit', self.advanced_dialog.show, right_layout)
        tool_scroll = QScrollArea()
        tool_scroll.setWidgetResizable(True)
        tool_scroll.setWidget(tool_container)
        tool_scroll.setMaximumHeight(270)
        tool_scroll.setAccessibleName('Batch project and workflow tools')
        left_layout.addWidget(tool_scroll)
        self.refresh()

    def selected(self):
        item = self.table.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def selected_ids(self):
        if self.batch.store is None:
            return ()
        checked = {self.table.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole)
                   for row in range(self.table.topLevelItemCount())
                   if self.table.topLevelItem(row).checkState(0) == Qt.CheckState.Checked}
        return tuple(case.case_id for case in self.batch.store.visible_cases() if case.case_id in checked)

    def selected_objects(self):
        """Return fully checked scientific nodes without promoting partial parents."""
        selected = []
        def visit(item):
            node_type = item.data(0, NODE_ROLE)
            if (node_type in {'case', 'image', 'segmentation', 'label', 'roi'}
                    and item.checkState(0) == Qt.CheckState.Checked):
                selected.append(self._item_key(item))
            for index in range(item.childCount()):
                visit(item.child(index))
        for row in range(self.table.topLevelItemCount()):
            visit(self.table.topLevelItem(row))
        return tuple(selected)

    def selected_case_fields(self):
        """The optional group checkbox chooses typed metadata to freeze per case."""
        selected = {}
        for index in range(self.table.topLevelItemCount()):
            root = self.table.topLevelItem(index)
            for child_index in range(root.childCount()):
                child = root.child(child_index)
                if (child.data(0, NODE_ROLE) == 'case_fields'
                        and child.flags() & Qt.ItemFlag.ItemIsUserCheckable
                        and child.checkState(0) == Qt.CheckState.Checked):
                    case_id = root.data(0, Qt.ItemDataRole.UserRole)
                    selected[case_id] = self.batch.store.catalogue.case(case_id).case_field_ids
        return selected

    def selected_cases(self):
        if self.batch.store is None:
            return ()
        return tuple(self.batch.store.catalogue.case(case_id) for case_id in self.selected_ids())

    def selected_case(self):
        if self.batch.store is None or self.selected() is None:
            return None
        return self.batch.store.catalogue.case(self.selected())

    @staticmethod
    def _item_key(item):
        return (item.data(0, Qt.ItemDataRole.UserRole), item.data(0, NODE_ROLE), item.data(0, OBJECT_ROLE))

    def _remember_checks(self):
        def visit(item):
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                self._check_states[self._item_key(item)] = item.checkState(0)
            for index in range(item.childCount()):
                visit(item.child(index))
        for row in range(self.table.topLevelItemCount()):
            visit(self.table.topLevelItem(row))

    def _node(self, case_id, node_type, object_id, texts, *, parent=None, parent_key=None,
              checkable=True, sort_values=None):
        item = BatchManagerItem(parent if parent is not None else self.table, list(texts))
        item.setData(0, Qt.ItemDataRole.UserRole, case_id)
        item.setData(0, NODE_ROLE, node_type)
        item.setData(0, OBJECT_ROLE, object_id)
        if checkable:
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            key = (case_id, node_type, object_id)
            state = self._check_states.get(key)
            if state is None and parent_key is not None and self._check_states.get(parent_key) == Qt.CheckState.Checked:
                state = Qt.CheckState.Checked
            item.setCheckState(0, state if state is not None else Qt.CheckState.Unchecked)
        else:
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
        if sort_values:
            for column, value in sort_values.items():
                item.setData(column, SORT_ROLE, value)
        return item

    @staticmethod
    def _case_type(case, segmentation_count):
        if not case.bindings:
            return 'Segmentation only'
        base = 'Fusion' if case.fusion_pair is not None else 'Image'
        return base + (' + segmentation' if segmentation_count else '')

    @staticmethod
    def _color_icon(color):
        pixmap = QPixmap(12, 12)
        pixmap.fill(QColor(*color))
        return QIcon(pixmap)

    def _outline(self, store, case):
        key = (case.case_id, case.current.file_id, case.current.sha256)
        if key not in self._outline_cache:
            self._outline_cache[key] = store.case_outline(case.case_id)
        return self._outline_cache[key]

    def _append_case(self, store, case, outline, geometry, state):
        case_type = self._case_type(case, len(outline.segmentations))
        reviewer_keys = tuple(('invitation:' + a.recipient_id if a.recipient_kind == 'pending'
                               else a.recipient_id) for a in store.catalogue.assignments_for_case(case.case_id))
        reviewer = store.catalogue.assignee_summary(case.case_id)
        state_rank = {'Unsaved': 0, 'Saved': 1, 'Ready': 2, 'Finalized': 3}.get(state, 99)
        values = [case.name, case_type, str(len(outline.segmentations)), str(len(outline.rois)), state]
        if self.table.columnCount() == 6:
            values.append(reviewer)
        root = self._node(case.case_id, 'case', case.case_id, values,
            sort_values={2: len(outline.segmentations), 3: len(outline.rois), 4: state_rank})
        if self.table.columnCount() == 6:
            root.setToolTip(5, assignee_tooltip(store.catalogue.assignee_labels(case.case_id)))
        root_key = self._item_key(root)
        if geometry is not None and geometry.readiness.value != 'Geometry ready':
            root.setIcon(0, symbol_icon('info', '#d97706'))
            root.setToolTip(0, geometry.status.value)
        child_names = []
        source_type = 'Fusion source' if case.fusion_pair is not None else 'Image'
        for binding in case.bindings:
            name = f'{binding.channel_id} — {binding.series_id or binding.dataset_id}'
            child_names.append(name)
            self._node(case.case_id, 'image', binding.dataset_id,
                (name, source_type), parent=root, parent_key=root_key)
        for segmentation in outline.segmentations:
            child_names.append(segmentation.name)
            segment = self._node(case.case_id, 'segmentation', segmentation.segmentation_id,
                (segmentation.name, 'Segmentation'), parent=root, parent_key=root_key)
            segment_key = self._item_key(segment)
            for label in segmentation.labels:
                child_names.append(label.name)
                lock = ' · Locked' if label.locked else ''
                label_item = self._node(case.case_id, 'label', f'{segmentation.segmentation_id}:{label.value}',
                    (f'{label.value} — {label.name}', 'Label' + lock), parent=segment, parent_key=segment_key,
                    sort_values={0: label.value})
                label_item.setIcon(0, self._color_icon(label.color))
                label_item.setToolTip(0, f'Value {label.value}; RGB {label.color}; ' + ('locked' if label.locked else 'unlocked'))
            self._update_parent_state(segment)
        for roi in outline.rois:
            child_names.append(roi.name)
            self._node(case.case_id, 'roi', roi.annotation_id,
                (roi.name, f'ROI · {roi.kind.title()}'), parent=root, parent_key=root_key)
        field_values = {value.field_id: value for value in case.current.fields}
        assigned = tuple(field for field in store.catalogue.definition.case_fields
                         if field.field_id in case.case_field_ids)
        field_group = (self._node(case.case_id, 'case_fields', 'case-fields',
            ('Case Fields', 'Dataset fields'), parent=root, parent_key=root_key)
            if assigned else None)
        for field in assigned:
            value = field_values.get(field.field_id)
            rendered = ('Unset' if value is None else
                str(value.value) + (f' {field.unit}' if field.unit else ''))
            child_names.extend((field.name, rendered[:256] if field.kind in ('category', 'text') else ''))
            author = '' if value is None else f' · by {value.recorded_by.display_name}'
            if field.kind == 'text' and value is not None:
                rendered = str(value.value).replace('\n', ' ⏎ ')
                rendered = rendered[:120] + ('…' if len(rendered) > 120 else '')
            field_item = self._node(case.case_id, 'case_field', field.field_id,
                (f'{field.name}: {rendered}{author}', f'{field.kind.title()}' +
                 (f' · {field.unit}' if field.unit else '')),
                parent=field_group, checkable=False)
            if value is not None:
                field_item.setToolTip(0, f'Recorded by {value.recorded_by.display_name} '
                    f'at {value.recorded_by.recorded_at}')
        if case.comments:
            comments = self._node(case.case_id, 'comments', 'shared-comments',
                ('Comments', f'{len(case.comments)} shared note(s)'), parent=root, checkable=False)
            for comment in case.comments:
                self._node(case.case_id, 'comment', comment.comment_id,
                    (comment.body, f'{comment.recorded_by.display_name} · {comment.recorded_by.recorded_at}'),
                    parent=comments, checkable=False)
        self._update_parent_state(root)
        root.setData(0, SEARCH_ROLE, ' '.join((case.name, case.patient_id, *child_names)).casefold())
        root.setData(0, TYPE_ROLE, case_type)
        root.setData(0, STATE_ROLE, state)
        root.setData(0, REVIEWER_ROLE, reviewer_keys or ('__unassigned__',))
        root.setExpanded(False)
        return root

    def _update_parent_state(self, item):
        children = [item.child(index) for index in range(item.childCount())
                    if (item.child(index).flags() & Qt.ItemFlag.ItemIsUserCheckable)
                    and not (item.data(0, NODE_ROLE) == 'case' and
                             item.child(index).data(0, NODE_ROLE) == 'case_fields')]
        if not children:
            return
        states = {child.checkState(0) for child in children}
        state = (Qt.CheckState.Checked if states == {Qt.CheckState.Checked} else
                 Qt.CheckState.Unchecked if states == {Qt.CheckState.Unchecked} else
                 Qt.CheckState.PartiallyChecked)
        item.setCheckState(0, state)

    def _set_subtree_state(self, item, state):
        if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            item.setCheckState(0, state)
        for index in range(item.childCount()):
            self._set_subtree_state(item.child(index), state)

    def _check_changed(self, item, column):
        if column != 0 or self._changing_checks or not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return
        self._changing_checks = True
        try:
            state = item.checkState(0)
            if state in (Qt.CheckState.Checked, Qt.CheckState.Unchecked):
                for index in range(item.childCount()):
                    self._set_subtree_state(item.child(index), state)
            parent = item.parent()
            while parent is not None:
                self._update_parent_state(parent)
                parent = parent.parent()
            self._remember_checks()
        finally:
            self._changing_checks = False
        self._show_case()
        self._refresh_dataset_controls()
        self._selection_controls()

    def _sort_clicked(self, column):
        if not self.table.isSortingEnabled():
            self.table.setSortingEnabled(True)
        self.table.sortItems(column, self.table.header().sortIndicatorOrder())

    def _apply_filters(self, *args):
        search = self.search.text().strip().casefold()
        scalar_text = self.scalar_filter.text().strip()
        scalar_match = re.fullmatch(r'\s*(.*?)\s*(>=|<=|>|<|=)\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*', scalar_text)
        definition = self.batch.store.catalogue.definition if self.batch.store else None
        fields_by_name = {f.name.casefold(): f.field_id for f in definition.case_fields if f.kind == 'scalar'} if definition else {}
        by_id = {case.case_id: case for case in self.batch.store.catalogue.cases} if self.batch.store else {}
        state, item_type, reviewer = (self.state_filter.currentData(), self.type_filter.currentData(),
                                      self.reviewer_filter.currentData())
        for row in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(row)
            matches_scalar = not scalar_text
            if scalar_match and scalar_match.group(1).strip().casefold() in fields_by_name:
                case = by_id[item.data(0, Qt.ItemDataRole.UserRole)]
                field_id = fields_by_name[scalar_match.group(1).strip().casefold()]
                actual = next((v.value for v in case.current.fields if v.field_id == field_id), None)
                op, target = scalar_match.group(2), float(scalar_match.group(3))
                if actual is not None:
                    matches_scalar = {'>': actual > target, '<': actual < target,
                        '>=': actual >= target, '<=': actual <= target, '=': actual == target}[op]
            visible = ((not search or search in (item.data(0, SEARCH_ROLE) or ''))
                       and matches_scalar
                       and (not state or item.data(0, STATE_ROLE) == state)
                       and (not item_type or item.data(0, TYPE_ROLE) == item_type)
                       and (not reviewer or reviewer in item.data(0, REVIEWER_ROLE))
                       and not bool(item.data(0, GEOMETRY_FILTER_ROLE)))
            item.setHidden(not visible)

    def _set_case_checks(self, items):
        self._changing_checks = True
        try:
            for item in items:
                self._set_subtree_state(item, Qt.CheckState.Checked)
            self._remember_checks()
        finally:
            self._changing_checks = False
        self._show_case()
        self._refresh_dataset_controls()
        self._selection_controls()

    def select_all_filtered(self):
        self._set_case_checks([self.table.topLevelItem(row) for row in range(self.table.topLevelItemCount())
                               if not self.table.topLevelItem(row).isHidden()])

    def select_entire_batch(self):
        self._set_case_checks([self.table.topLevelItem(row) for row in range(self.table.topLevelItemCount())])

    def _activate_item(self, item, column=0):
        if item.data(0, NODE_ROLE) == 'case_field':
            self.edit_fields(field_id=item.data(0, OBJECT_ROLE))
            return
        case_id = item.data(0, Qt.ItemDataRole.UserRole)
        if case_id:
            self.actions.start(case_id)

    def _selection_controls(self):
        store = self.batch.store
        checked, highlighted = len(self.selected_ids()), self.selected_case()
        active = self.batch.active
        self.rename_button.setEnabled(highlighted is not None and not active)
        self.patient_groups_action.setEnabled(bool(store and store.permits('admin')
            and (checked or highlighted) and not active))
        self.up_button.setEnabled(highlighted is not None and not active)
        self.down_button.setEnabled(highlighted is not None and not active)
        self.save_order_button.setEnabled(self._order_changed() and not active)
        self.start_button.setEnabled(store is not None and bool(store.visible_cases()))
        self.history_button.setEnabled(highlighted is not None and bool(highlighted.reviews))
        self.remove_button.setEnabled(bool(checked) and not active)
        editable = bool(store and store.permits('admin') and highlighted and not active)
        self.item_actions_button.setEnabled(editable)
        self.label_actions_button.setEnabled(bool(store and store.permits('admin') and not active
                                              and (self.selected_objects() or highlighted)))
        marked = tuple(dict.fromkeys(case_id for case_id, kind, _ in self.selected_objects()
                                      if kind == 'segmentation'))
        label_case_ids = self.selected_ids() or marked or ((highlighted.case_id,) if highlighted else ())
        self.add_label_entry.setEnabled(bool(store and store.permits('admin') and not active
            and label_case_ids and all(store.catalogue.case(case_id).bindings for case_id in label_case_ids)))
        for operation, entry in self.structure_actions.items():
            enabled = editable
            if highlighted:
                if operation in {'add_image', 'add_fusion', 'break_fusion'}:
                    enabled = enabled and not highlighted.structure_compatibility
                if operation == 'add_image': enabled = enabled and not highlighted.bindings
                if operation == 'add_fusion': enabled = enabled and len(highlighted.bindings) == 1
                if operation == 'break_fusion': enabled = enabled and highlighted.fusion_pair is not None
                if operation == 'replace_segmentation': enabled = enabled and bool(highlighted.segmentation_ids)
                entry.setToolTip('Legacy structure is preserved; normalization is deferred.' if highlighted.structure_compatibility
                    and operation in {'add_image', 'add_fusion', 'break_fusion'} else entry.text())
            entry.setEnabled(bool(enabled))
        if store is not None:
            self._permissions()

    def _saved_order(self):
        return (() if self.batch.store is None else
                tuple(case.case_id for case in self.batch.store.catalogue.cases))

    def _ensure_draft_order(self):
        saved = self._saved_order()
        if self._draft_order is None or set(self._draft_order) != set(saved):
            self._draft_order = saved

    def _order_changed(self):
        return self._draft_order is not None and self._draft_order != self._saved_order()

    def refresh(self):
        selected, store = self.selected(), self.batch.store
        self._remember_checks()
        hinted = set(self._selection_hints)
        if self._selection_hints and store is not None:
            self._check_states = {key: value for key, value in self._check_states.items()
                                  if key[0] not in {case.case_id for case in store.visible_cases()}}
            for case_id in hinted:
                self._check_states[(case_id, 'case', case_id)] = Qt.CheckState.Checked
        self.table.blockSignals(True)
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.clear()
        self.sources.setRowCount(0); self.case_notes.clear()
        self.case_title.setText('Select a case'); self.case_meta.clear()
        self.project_title.setText('No batch project open')
        self.project_path.setText('Create or open a project. No AI engine is needed.')
        preferred = self._selection_hint or selected
        audit = self.batch.geometry_audit
        if audit is not None and (store is None or audit.catalogue_sha256 != store.digest):
            self.batch.geometry_audit = audit = None
        audited_cases = {} if audit is None else {item.case_id: item for item in audit.cases}
        if store is not None:
            self._ensure_draft_order()
            definition = store.catalogue.definition
            self.project_title.setText(definition.name)
            self.project_path.setText(str(store.path))
            visible_by_id = {case.case_id: case for case in store.visible_cases()}
            visible = tuple(visible_by_id[case_id] for case_id in self._draft_order
                            if case_id in visible_by_id)
            fallback = self.batch.active_case_id or store.catalogue.resume_case_id
            valid = {case.case_id for case in visible}
            preferred = preferred if preferred in valid else fallback
            admin = store.permits('admin')
            headers = ('Item name', 'Type', 'Segmentations', 'ROIs', 'State', 'Assigned to') if admin else (
                       'Item name', 'Type', 'Segmentations', 'ROIs', 'State')
            self.table.setColumnCount(len(headers)); self.table.setHeaderLabels(headers)
            self.reviewer_filter.setVisible(admin)
            self.reviewer_filter.blockSignals(True)
            current_reviewer = self.reviewer_filter.currentData()
            self.reviewer_filter.clear(); self.reviewer_filter.addItem('All assignees', '')
            self.reviewer_filter.addItem('Unassigned', '__unassigned__')
            reviewer_names = {member.user.user_id: member.user.username for member in store.catalogue.members}
            reviewer_names[store.catalogue.definition.owner.user_id] = store.catalogue.definition.owner.username
            self.reviewer_filter.addItem(store.catalogue.definition.owner.username + ' (Project creator)',
                                         store.catalogue.definition.owner.user_id)
            for member in store.catalogue.members:
                self.reviewer_filter.addItem(member.user.username, member.user.user_id)
            for invitation in store.catalogue.invitations:
                if invitation.accepted_by is None:
                    key = 'invitation:' + invitation.invitation_id
                    reviewer_names[key] = (invitation.name or invitation.email) + ' (pending)'
                    self.reviewer_filter.addItem(reviewer_names[key], key)
            reviewer_index = self.reviewer_filter.findData(current_reviewer)
            self.reviewer_filter.setCurrentIndex(max(0, reviewer_index)); self.reviewer_filter.blockSignals(False)
            rows = {}
            for row, case in enumerate(visible):
                geometry = audited_cases.get(case.case_id)
                try:
                    outline = self._outline(store, case)
                    state = ('Unsaved' if case.case_id == self.batch.active_case_id and
                             self.batch.content_dirty() else case.status)
                    item = self._append_case(store, case, outline, geometry, state)
                except Exception as error:
                    from piriview.batch.storage import BatchCaseOutline
                    item = self._append_case(store, case, BatchCaseOutline((), ()), geometry, case.status)
                    item.setIcon(0, symbol_icon('info', '#d97706')); item.setToolTip(0, str(error))
                rows[case.case_id] = item
                item.setData(0, GEOMETRY_FILTER_ROLE, bool(self.geometry_problems_only.isChecked()
                    and geometry is not None and geometry.readiness.value == 'Geometry ready'))
            if preferred in rows:
                self.table.setCurrentItem(rows[preferred])
            if hinted:
                self._changing_checks = True
                try:
                    for item in rows.values():
                        state = (Qt.CheckState.Checked if item.data(0, Qt.ItemDataRole.UserRole) in hinted
                                 else Qt.CheckState.Unchecked)
                        self._set_subtree_state(item, state)
                    self._remember_checks()
                finally:
                    self._changing_checks = False
            for column in range(1, self.table.columnCount()):
                self.table.resizeColumnToContents(column)
        if self.table.topLevelItemCount() and self.table.currentItem() is None:
            self.table.setCurrentItem(self.table.topLevelItem(0))
        self.table.setSortingEnabled(sorting)
        self.table.blockSignals(False)
        self._selection_hint = None
        self._selection_hints = ()
        self._show_case()
        self._apply_filters()
        self.actions.refresh_case_navigator()
        selected_count = len(self.selected_ids())
        active, has_store, has_case = self.batch.active, store is not None, selected_count > 0
        self.export_project_action.setEnabled(bool(store and store.permits('admin')))
        self.import_project_action.setEnabled(isinstance(self.actions.controller.current_user, UserIdentity))
        self.continue_button.setEnabled(active)
        for control in (self.new_button, self.open_button):
            control.setEnabled(not active)
        self.settings_button.setEnabled(has_store and not active)
        for control in (self.add_associated_button, self.add_button):
            control.setEnabled(has_store and not active)
        self.rename_button.setEnabled(self.selected_case() is not None and not active)
        self.remove_button.setEnabled(has_case and not active)
        self.up_button.setEnabled(self.selected_case() is not None and not active)
        self.down_button.setEnabled(self.selected_case() is not None and not active)
        self.save_order_button.setEnabled(self._order_changed() and not active)
        self.start_button.setEnabled(has_store and bool(store.visible_cases()))
        self.close_session_button.setEnabled(has_store)
        self.snapshot_button.setEnabled(has_store and has_case)
        self.portable_button.setEnabled(has_store and has_case)
        self.package_button.setEnabled(has_store)
        self.open_package_button.setEnabled(True)
        self._refresh_dataset_controls()
        if audit is None:
            self.geometry_summary.setText('Not audited. Geometry readiness is separate from annotation validity.')
            self.geometry_repair_button.setEnabled(False)
            self.geometry_export_button.setEnabled(False)
        else:
            summary = audit.summary
            self.geometry_summary.setText(
                f'{audit.readiness.value} — {summary.cases_audited} case(s), '
                f'{summary.associations_audited} association(s): {summary.exact} exact, '
                f'{summary.valid_different_grid} valid different-grid, '
                f'{summary.automatically_repaired} auto-repaired, '
                f'{summary.manually_repaired} manually repaired, '
                f'{summary.unresolved} unresolved, '
                f'{summary.incompatible_missing} incompatible/missing, '
                f'{summary.unsupported} unsupported, '
                f'{summary.normalized_resampled} normalized/resampled.')
            self.geometry_repair_button.setEnabled(any(
                item.status.value == 'Automatic repair available' for item in audit.associations))
            self.geometry_export_button.setEnabled(True)
        self.geometry_audit_button.setEnabled(has_store and not active)
        resume = store.catalogue.resume_case_id if has_store else None
        if resume is not None and not store.permits('read', case_id=resume):
            resume = None
        self.resume_button.setEnabled(resume is not None)
        self.resume_button.setText('Resume — ' + store.catalogue.case(resume).name if resume else 'Resume')
        self._selection_controls()

    def _permissions(self):
        store = self.batch.store
        admin = store is not None and store.permits('admin')
        for control in (self.settings_button, self.add_associated_button, self.add_button,
                        self.rename_button, self.remove_button, self.up_button, self.down_button,
                        self.save_order_button):
            control.setEnabled(control.isEnabled() and admin)
            control.setVisible(store is None or admin)
        self.discard_button.setEnabled(self.batch.active)
        self.assign_button.setEnabled(admin and not self.batch.active)
        self.assign_button.setVisible(store is None or admin)
        self.assign_button.setToolTip(
            'End the active case before changing assignments.' if self.batch.active else
            'Manage recipients and allocate cases; checked cases are preselected.')
        self.changes_button.setVisible(admin)
        self.schema_button.setEnabled(admin and not self.batch.active)
        self.schema_button.setVisible(store is None or admin)
        target_ids = self.selected_ids() or ((self.batch.active_case_id,) if self.batch.active else
                                              (self.selected(),) if self.selected() else ())
        can_edit_fields = bool(store and store.catalogue.definition.case_fields and target_ids and
            all(store.permits('edit' if self.batch.active else 'admin', case_id=case_id)
                for case_id in target_ids))
        self.fields_button.setEnabled(can_edit_fields)
        self.comment_button.setEnabled(bool(store and target_ids and all(
            store.permits('admin') or store.catalogue.case(case_id).workflow_state != 'finalized'
            and store.permits('edit', case_id=case_id) for case_id in target_ids)))
        self.label_actions_button.setEnabled(self.label_actions_button.isEnabled() and admin and not self.batch.active)
        self.label_actions_button.setVisible(store is None or admin)
        self.export_files_button.setEnabled(store is not None and not self.batch.active and any(
            store.permits('export', case_id=case.case_id) for case in store.visible_cases()))
        cases = self.selected_cases()
        statistics_cases, _ = self.statistics_selection()
        self.statistics_button.setEnabled(bool(statistics_cases) and all(
            store.permits('edit',case_id=case_id) or store.permits('export',case_id=case_id)
            for case_id in statistics_cases))
        for control, action in ((self.ready_button, 'ready'), (self.approve_button, 'finalized'),
                                (self.changes_button, 'return_saved'), (self.snapshot_button, 'export')):
            control.setEnabled(control.isEnabled() and bool(cases)
                               and all(store.permits(action, case_id=c.case_id) for c in cases))

    def team(self):
        if self.actions.controller.current_user.device_local:
            self.actions.warn("Team management requires a signed-in account and a collaborative project.")
            return
        try:
            self.batch.store.require('admin')
            dialog = ProjectTeamDialog(self.batch.store.catalogue,
                                       self.actions.window.local_profiles(), self,
                                       resolve_account=self.actions.window.resolve_team_account,
                                       current_user=self.actions.controller.current_user)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                upgrade = self._confirm_permission_upgrade()
                if upgrade is not None:
                    self.batch.store.update_members(dialog.members(), invitations=dialog.invitations(),
                                                    upgrade_legacy=upgrade)
                    self.refresh()
            dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def assign(self):
        if self.actions.controller.current_user.device_local:
            self.actions.warn("This Batch project is local. Sign in to manage collaborative projects.")
            return
        try:
            self.batch.store.require('admin')
            dialog = AssignmentManagementWindow(self.batch.store, self,
                manage_team=self.team, initial_case_ids=self.selected_ids(),
                confirm_upgrade=self._confirm_permission_upgrade,
                resolve_account=self.actions.window.resolve_team_account,
                reload_store=lambda: self.batch.reload_catalogue(permission='admin'))
            dialog.exec()
            self.refresh()
            dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def _confirm_permission_upgrade(self):
        if self.batch.store.legacy_schema is None:
            return False
        answer = QMessageBox.question(self, 'Upgrade and apply permissions?',
            'This legacy project must be backed up and upgraded before its access permissions change. '
            'The original catalogue will be preserved beside the project. Apply the change now?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        return True if answer == QMessageBox.StandardButton.Yes else None

    def _case_selection_changed(self):
        self._show_case()
        self._refresh_dataset_controls()
        self._selection_controls()

    def export_files(self):
        from .project_export import ProjectExportDialog
        try:
            self.batch.require_inactive()
            if self.batch.store is None:
                raise ValueError('Open a Batch Workspace first')
            selected = self.selected_ids()
            dialog = ProjectExportDialog(self, selected_count=len(selected), total_count=len(self.batch.store.catalogue.cases))
            try:
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                destination, options = dialog.options()
                case_ids = selected if dialog.scope.currentData() == 'selected' else tuple(c.case_id for c in self.batch.store.catalogue.cases)
                result = run_batch_task(self, 'Exporting saved cases and verifying native image/mask files…',
                    lambda cancel: self.batch.export_case_files(case_ids, destination, cancel=cancel, **options))
                QMessageBox.information(self, 'Export complete', str(result))
            finally:
                dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def inference(self):
        try:
            if self.batch.store is None: raise ValueError('Open a Batch Workspace first')
            self.batch.require_inactive()
            case_ids = self.selected_ids()
            if not case_ids: raise ValueError('Select explicit cases for inference')
            from .batch_inference import BatchInferenceDialog
            dialog = BatchInferenceDialog(self.actions, case_ids, self)
            dialog.exec(); dialog.deleteLater(); self.refresh()
        except Exception as error:
            self.actions.warn(error)

    def statistics_selection(self):
        """Use checked cases plus explicitly checked segmentation children."""
        if self.batch.store is None:return (),{}
        whole=set(self.selected_ids())
        marked={}
        for case_id,kind,object_id in self.selected_objects():
            if kind=='segmentation':marked.setdefault(case_id,[]).append(object_id)
        case_ids=tuple(case.case_id for case in self.batch.store.visible_cases()
                       if case.case_id in whole or case.case_id in marked)
        explicit={case_id:ids[0] for case_id,ids in marked.items()
                  if case_id in case_ids and len(ids)==1}
        return case_ids,explicit

    def statistics(self,*,accepted_predictions=False):
        try:
            if self.batch.store is None:raise ValueError('Open a Batch Workspace first')
            case_ids,explicit=self.statistics_selection()
            if not case_ids:raise ValueError('Select cases or their segmentation objects for Statistics')
            from .batch_statistics import BatchStatisticsDialog
            dialog=BatchStatisticsDialog(self.actions,case_ids,self,selected_segmentations=explicit,
                                         accepted_predictions=accepted_predictions)
            try:dialog.exec()
            finally:dialog.deleteLater()
        except (ValueError,OSError) as error:self.actions.warn(error)

    def audit_geometry(self):
        case_ids = self.selected_ids() or None
        try:
            audit = run_batch_task(self, 'Auditing saved image–segmentation geometry…',
                lambda cancel: self.batch.audit_geometry(case_ids, cancel))
            self._selection_hints = audit.problem_case_ids
            self._selection_hint = (audit.problem_case_ids[0] if audit.problem_case_ids
                                    else audit.cases[0].case_id if audit.cases else None)
            self.refresh()
        except Exception as error:
            self.actions.warn(error)

    def repair_geometry(self):
        audit = self.batch.geometry_audit
        if audit is None:
            return
        count = sum(item.status.value == 'Automatic repair available'
                    for item in audit.associations)
        if not count:
            return
        answer = QMessageBox.question(self, 'Apply automatic geometry repairs',
            f'Create new immutable checkpoints for {count} high-confidence association(s)?\n\n'
            'Ambiguous cases remain unchanged. Historical checkpoints are retained.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        case_ids = tuple(case.case_id for case in audit.cases)
        try:
            result = run_batch_task(self, 'Creating repaired case checkpoints…',
                lambda cancel: self.batch.apply_geometry_repairs(audit, cancel))
            refreshed = run_batch_task(self, 'Re-auditing repaired checkpoints…',
                lambda cancel: self.batch.audit_geometry(case_ids, cancel))
            self._selection_hints = refreshed.problem_case_ids or result.repaired_case_ids
            if result.failures:
                self.actions.warn('\n'.join(f'{case_id}: {reason}'
                    for case_id, reason in result.failures))
            self.refresh()
        except Exception as error:
            self.actions.warn(error)

    def export_geometry(self):
        if self.batch.geometry_audit is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export geometry QC report',
                                              'geometry-audit.json', 'JSON (*.json)')
        if not path:
            return
        if not path.lower().endswith('.json'):
            path += '.json'
        try:
            destination = self.batch.export_geometry_audit(path)
            self.actions.window.statusBar().showMessage(f'Geometry QC report created: {destination}')
        except Exception as error:
            self.actions.warn(error)

    def _refresh_dataset_controls(self):
        store = self.batch.store
        case_ids = {item[0] for item in self.selected_objects()}
        enabled = store is not None and all(store.permits('export', case_id=cid) for cid in case_ids)
        self.portable_button.setEnabled(enabled and bool(case_ids))
        whole = self.selected_cases()
        self.snapshot_button.setEnabled(bool(store and whole) and all(
            store.permits('export', case_id=c.case_id) and c.workflow_state in ('ready', 'finalized')
            for c in whole))
        self.portable_button.setToolTip('Choose scientific content using its checkbox' if not case_ids
            else 'Create a portable Dataset; unsaved edits must be saved before continuing')
        self.versions_button.setEnabled(store is not None)
        if store is None:
            self.dataset_status.setText('Open a Batch Workspace first')
        elif self._dataset is None:
            self.dataset_status.setText('No Dataset selected')
        else:
            try:
                state = self._dataset.read()
                suffix = 'Draft' if self._dataset.draft() else (
                    f"v{max(v['revision'] for v in state['versions'])} · Published" if state['versions'] else 'No published versions')
                self.dataset_status.setText(f"{state['name']} · {suffix}")
            except (ValueError, OSError) as error:
                self.dataset_status.setText(str(error))

    def _show_case(self):
        cases = self.selected_cases()
        self.sources.setRowCount(0); self.case_notes.clear()
        if not cases:
            self.case_title.setText('Select a case'); self.case_meta.clear()
            for control in (self.ready_button, self.approve_button, self.changes_button):
                control.setEnabled(False)
            return
        if len(cases) > 1:
            counts = {}
            for case in cases:
                counts[case.status] = counts.get(case.status, 0) + 1
            self.case_title.setText(f'{len(cases)} cases selected')
            self.case_meta.setText(' · '.join(f'{status}: {count}' for status, count in counts.items()))
            self.case_notes.setPlainText('\n'.join(f'{case.name} — {case.status}' for case in cases))
            self.ready_button.setEnabled(True)
            self.approve_button.setEnabled(True)
            self.changes_button.setEnabled(True)
            return
        case = cases[0]
        self.case_title.setText(case.name)
        current = case.current
        self.case_meta.setText(f'{case.status} · {len(case.checkpoints)} checkpoint(s) · '
                               f'last saved by {current.saved_by.display_name}')
        self.sources.setRowCount(len(case.bindings))
        for row, binding in enumerate(case.bindings):
            self.sources.setItem(row, 0, QTableWidgetItem(binding.channel_id))
            source = QTableWidgetItem(binding.series_id or binding.dataset_id)
            source.setToolTip(f'Content SHA-256 identity: {binding.content_id}')
            self.sources.setItem(row, 1, source)
        reviews = '\n'.join(f'{REVIEW_TITLES[review.action]} — {review.recorded_by.display_name}'
                            + (f': {review.note}' if review.note else '') for review in case.reviews)
        assignee = self.batch.store.catalogue.assignee_summary(case.case_id)
        self.case_notes.setPlainText(f'Assigned to: {assignee}\n'
            f'Patient / group: {case.patient_id or "Not specified"}\n'
            f'Annotation completeness / limitations: {current.coverage or "Not specified"}\n'
            f'Notes: {current.notes or "None"}\n\nReview history:\n{reviews or "No review actions"}'
            + '\n\nCase field history (current checkpoint):\n' +
            ('\n'.join(f'{next((field.name for field in self.batch.store.catalogue.definition.case_fields if field.field_id == value.field_id), value.field_id)}: '
                       f'{value.value} — {value.recorded_by.display_name} · {value.recorded_by.recorded_at}'
                       for value in current.fields) or 'All Unset')
            + '\n\nShared comments:\n' +
            ('\n'.join(f'{comment.recorded_by.display_name} · {comment.recorded_by.recorded_at}: {comment.body}'
                       for comment in case.comments) or 'No comments'))
        state = case.workflow_state
        dirty = (case.case_id == self.batch.active_case_id and self._review_dirty())
        self.ready_button.setEnabled(dirty or state == 'saved')
        self.approve_button.setEnabled(state in ('saved', 'ready') and not dirty)
        self.changes_button.setEnabled(state in ('ready', 'finalized') and not dirty)

    def _review_dirty(self):
        if self.batch.pending_case_fields:
            return True
        if not self.batch.store.permits('edit', case_id=self.batch.active_case_id):
            return self.batch.content_dirty()
        return self.batch.dirty(self.actions.window.project_presentation())

    def _definition_form(self, definition=None):
        dialog = Form('Project details' if definition else 'New manual Batch Workspace', self)
        definition = definition or Definition(uuid4().hex, 'New project', Attribution.capture(self.actions.controller.current_user))
        name = dialog.field('Project name', definition.name)
        instructions = dialog.field('Instructions', definition.instructions, multiline=True)
        channels = dialog.field('Required channels (comma separated)', ', '.join(definition.required_channels))
        labels = dialog.field('Target labels (one per line; optional)', '\n'.join(definition.labels), multiline=True)
        coverage = dialog.field('Annotation completeness requirement', definition.coverage_requirement)
        completion = dialog.field('Completion requirement', definition.completion_requirement)
        if self.batch.store is not None and self.batch.store.catalogue.cases:
            for field in (channels, labels):
                field.setReadOnly(True)
                field.setToolTip('Fixed after the first case is registered')
        dialog.buttons()
        return dialog, lambda: replace(definition, name=name.text().strip(), instructions=instructions.toPlainText(),
            labels=tuple(s.strip() for s in labels.toPlainText().splitlines() if s.strip()),
            required_channels=tuple(s.strip() for s in channels.text().split(',')),
            coverage_requirement=coverage.text(), completion_requirement=completion.text())

    def new(self):
        dialog, value = self._definition_form()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                definition = value()
                path, _ = QFileDialog.getSaveFileName(self, 'Create Batch Workspace', 'Project.piribatch', BATCH_FILTER)
                if path:
                    if not path.lower().endswith('.piribatch'):
                        path += '.piribatch'
                    store = run_import_task(self, 'Creating project…', lambda: self.batch.create(path, definition), title='Batch Workspace')
                    self.batch.attach(store); self.refresh()
            except Exception as error:
                self.actions.warn(error)
        dialog.deleteLater()

    def open(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open Batch Workspace', '', BATCH_FILTER)
        if not path:
            return
        try:
            try:
                store = run_import_task(self, 'Reading project catalogue…',
                    lambda: self.batch.open(path), title='Batch Workspace')
            except ValueError as error:
                if 'Project permission denied' not in str(error):
                    raise
                from piriview.batch.storage import BatchStore
                unresolved = BatchStore.open(path)
                claimant = self.actions.window.invitation_claim
                outcome = (claimant(path, unresolved.digest, unresolved.catalogue)
                           if claimant is not None else 'none')
                if outcome == 'cancel':
                    return
                if outcome == 'none':
                    candidates = {unresolved.catalogue.definition.owner.user_id}
                    candidates.update(member.user.user_id for member in unresolved.catalogue.members)
                    if (self.actions.window.legacy_migrate is None
                            or not any(value.startswith('local:') for value in candidates)):
                        raise error
                    if not self.actions.window.legacy_migrate(path, unresolved.digest, unresolved.catalogue):
                        return
                store = run_import_task(self, 'Reading authorized project…',
                    lambda: self.batch.open(path), title='Batch Workspace')
            self.batch.attach(store)
            self.actions.window.viewer_status.user_label.setText(
                self.actions.controller.current_user.session_label)
            self._selection_hint = store.catalogue.resume_case_id
            self.refresh()
        except Exception as error:
            self.actions.warn(error)

    def settings(self):
        definition = self.batch.store.catalogue.definition
        dialog, value = self._definition_form(definition)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.batch.store.update_definition(value()); self.refresh()
            except Exception as error:
                self.actions.warn(error)
        dialog.deleteLater()

    def export_portable_project(self):
        from piriview.batch.portable_project import SUFFIX, PRIVACY_NOTICE, COPY_NOTICE
        try:
            if self.batch.store is None:
                raise ValueError('Open a Batch Workspace first')
            self.batch.store.require('admin')
            if not self.prepare_dataset_session('portable project export'):
                return
            if QMessageBox.question(self, 'Export portable Batch project', PRIVACY_NOTICE + '\n\n' + COPY_NOTICE,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            destination, _ = QFileDialog.getSaveFileName(self, 'Export current project',
                self.batch.store.path.stem + SUFFIX, 'PiriView Portable Batch Project (*.piribatchproject)')
            if not destination:
                return
            if not destination.lower().endswith(SUFFIX):
                destination += SUFFIX
            run_batch_task(self, 'Copying saved project and original images…',
                lambda cancel: self.batch.export_portable_project(destination, cancel))
            self.actions.window.statusBar().showMessage(f'Portable project exported: {Path(destination).name}')
        except Exception as error:
            self.actions.warn(error)

    def import_portable_project(self):
        from piriview.batch.portable_project import PRIVACY_NOTICE, COPY_NOTICE, open_portable_project
        try:
            source = QFileDialog.getExistingDirectory(self, 'Import PiriView Portable Batch Project (*.piribatchproject)')
            if not source:
                return
            message = (PRIVACY_NOTICE + '\n\n' + COPY_NOTICE + '\n\n'
                'You will own the imported offline copy. Match exported team members to known PiriView accounts '
                'to restore their roles and case assignments. Historical authorship will be retained.')
            if QMessageBox.question(self, 'Import portable Batch project', message,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            package = run_batch_task(self, 'Validating portable project…',
                lambda cancel: open_portable_project(source, cancel))
            from piriview.batch.portable_project import check_copy_access
            check_copy_access(package.catalogue, self.batch.viewer.current_user)
            mapping = {}
            if package.catalogue.members:
                dialog = PortableProjectUsersDialog(package.catalogue, self.batch.viewer.current_user,
                    self.actions.window.local_profiles(), self)
                try:
                    if dialog.exec() != QDialog.DialogCode.Accepted:
                        return
                    mapping = dialog.user_mapping()
                finally:
                    dialog.deleteLater()
            destination, _ = QFileDialog.getSaveFileName(self, 'Save imported Batch Workspace',
                Path(source).stem + '.piribatch', BATCH_FILTER)
            if not destination:
                return
            if not destination.lower().endswith('.piribatch'):
                destination += '.piribatch'
            profiles = tuple(self.actions.window.local_profiles())
            if not self.actions.close_session():
                return
            store = run_batch_task(self, 'Validating and importing portable project…',
                lambda cancel: self.batch.import_portable_project(source, destination, cancel,
                    user_mapping=mapping, local_profiles=profiles,
                    expected_catalogue_sha256=package.manifest['source_catalogue_sha256']))
            self.batch.attach(store)
            self._selection_hint = store.catalogue.resume_case_id
            self.refresh(); self.show()
            self.actions.window.statusBar().showMessage(
                'Imported copy opened. You are its Administrator; selected user matches and assignments were applied.')
        except Exception as error:
            self.actions.warn(error)

    def edit_schema(self):
        try:
            store = self.batch.store
            store.require('admin')
            if self.batch.active:
                raise ValueError('End the active Review before changing project fields')
            ids = self.selected_ids() or ((self.selected(),) if self.selected() else ())
            dialog = CaseFieldSchemaDialog(store.catalogue.definition.case_fields, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                added = {field.field_id for field in dialog.fields} - {
                    field.field_id for field in store.catalogue.definition.case_fields}
                if added and store.catalogue.cases and not ids:
                    raise ValueError('Check the cases that need this field, or highlight one patient case')
                store.update_definition(replace(store.catalogue.definition,
                    case_fields=tuple(dialog.fields)), new_field_case_ids=ids)
                if ids: self._selection_hint = ids[0]
                self.refresh()
                if added: self._expand_group(ids, 'case_fields')
            dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def _target_case_ids(self):
        return self.selected_ids() or ((self.batch.active_case_id,) if self.batch.active else
                                       (self.selected(),) if self.selected() else ())

    def _expand_group(self, case_ids, kind):
        for row in range(self.table.topLevelItemCount()):
            root = self.table.topLevelItem(row)
            if root.data(0, Qt.ItemDataRole.UserRole) in case_ids:
                root.setExpanded(True)
                for index in range(root.childCount()):
                    group = root.child(index)
                    if group.data(0, NODE_ROLE) == kind:
                        group.setExpanded(True)

    def edit_fields(self, field_id=None, *, case_ids=None):
        try:
            store = self.batch.store
            ids = tuple(case_ids) if case_ids is not None else self._target_case_ids()
            if not ids:
                raise ValueError('Highlight one patient case or check cases to enter their values')
            if self.batch.active and ids != (self.batch.active_case_id,):
                raise ValueError('Finish the active Review before bulk editing other cases')
            for case_id in ids:
                store.require('edit' if self.batch.active else 'admin', case_id=case_id)
            if not store.catalogue.definition.case_fields:
                raise ValueError('Add project case fields first')
            dialog = Form('Enter value for ' + (store.catalogue.case(ids[0]).name if len(ids) == 1
                else f'{len(ids)} selected cases'), self)
            selection = QComboBox(); selection.setAccessibleName('Case field')
            for field in store.catalogue.definition.case_fields:
                if not self.batch.active or all(field.field_id in store.catalogue.case(case_id).case_field_ids
                                                for case_id in ids):
                    selection.addItem(field.name + ' · ' + field.kind.title(), field.field_id)
            if not selection.count():
                raise ValueError('Ask an Administrator to assign a project field to this patient case')
            if field_id is not None:
                index = selection.findData(field_id)
                if index >= 0: selection.setCurrentIndex(index)
            dialog.form.addRow('Field', selection)
            category = QComboBox(); category.setAccessibleName('Category field value')
            scalar = dialog.field('Scalar value (blank = Unset)')
            dialog.form.addRow('Category value', category)
            free_text = dialog.field('Text value (exact, including newlines)', multiline=True)
            text_unset = QCheckBox('Unset Text value (clear the field)')
            dialog.form.addRow('', text_unset)
            def select_field():
                field = next(f for f in store.catalogue.definition.case_fields if f.field_id == selection.currentData())
                category.clear(); category.addItem('Unset', None)
                for value in field.categories: category.addItem(value, value)
                category.setVisible(field.kind == 'category'); scalar.setVisible(field.kind == 'scalar')
                free_text.setVisible(field.kind == 'text'); text_unset.setVisible(field.kind == 'text')
                if len(ids) == 1:
                    existing = (self.batch.pending_case_fields[field.field_id]
                        if self.batch.active and field.field_id in self.batch.pending_case_fields else
                        next((v.value for v in store.catalogue.case(ids[0]).current.fields
                            if v.field_id == field.field_id), None))
                    if field.kind == 'category':
                        category.setCurrentIndex(max(0, category.findData(existing)))
                    elif field.kind == 'scalar':
                        scalar.setText('' if existing is None else str(existing))
                    else:
                        free_text.setPlainText('' if existing is None else existing)
                        text_unset.setChecked(existing is None)
                else:
                    scalar.clear()
                    free_text.clear(); text_unset.setChecked(False)
                free_text.setEnabled(not text_unset.isChecked())
            text_unset.toggled.connect(lambda checked: free_text.setEnabled(not checked))
            selection.currentIndexChanged.connect(select_field); select_field()
            dialog.buttons()
            if dialog.exec() == QDialog.DialogCode.Accepted:
                field = next(f for f in store.catalogue.definition.case_fields if f.field_id == selection.currentData())
                value = (category.currentData() if field.kind == 'category' else
                    (float(scalar.text()) if scalar.text().strip() else None) if field.kind == 'scalar'
                    else None if text_unset.isChecked() else free_text.toPlainText())
                changes = {field.field_id: value}
                if self.batch.active:
                    self.batch.pending_case_fields.update(changes)
                    self.actions.refresh()
                else:
                    errors = []
                    for case_id in ids:
                        try:
                            case = store.catalogue.case(case_id)
                            store.set_case_fields(case_id, changes, user=self.actions.controller.current_user,
                                expected_checkpoint=case.current.file_id)
                        except Exception as error:
                            errors.append(f'{case.name}: {error}')
                    self._outline_cache.clear(); self.refresh()
                    self._expand_group(ids, 'case_fields')
                    if errors: self.actions.warn('\n'.join(errors))
            dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def add_comment(self):
        try:
            ids = self._target_case_ids()
            if not ids:
                raise ValueError('Highlight one patient case or check cases to comment on')
            dialog = Form('Add a shared case comment', self)
            body = dialog.field('Comment', multiline=True); dialog.buttons()
            if dialog.exec() == QDialog.DialogCode.Accepted:
                errors, added = [], []
                for case_id in ids:
                    try:
                        self.batch.store.add_comment(case_id, body.toPlainText().strip(),
                            user=self.actions.controller.current_user)
                        added.append(case_id)
                    except Exception as error:
                        errors.append(f'{self.batch.store.catalogue.case(case_id).name}: {error}')
                self.refresh()
                self._expand_group(added, 'comments')
                if errors: self.actions.warn('\n'.join(errors))
            dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def show_review_history(self):
        case = self.selected_case()
        if case is None or not case.reviews:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f'Review history — {case.name}')
        dialog.resize(650, 430)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit(dialog)
        details.setAccessibleName('Review actions and notes')
        details.setReadOnly(True)
        details.setPlainText('\n\n'.join(
            f'{REVIEW_TITLES[review.action]} — {review.recorded_by.display_name} · '
            f'{review.recorded_by.recorded_at}\n'
            f'Checkpoint: {review.checkpoint_file_id}\n'
            f'Note: {review.note or "None"}' for review in case.reviews))
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def label_action(self, action):
        try:
            store = self.batch.store
            store.require('admin')
            if self.batch.active:
                raise ValueError('End the active Review before changing saved labels')
            selected = self.selected_objects()
            targets = []
            name = ''
            for case_id, kind, object_id in selected:
                if action != 'add' and kind == 'label':
                    segmentation_id, value = object_id.rsplit(':', 1)
                    targets.append((case_id, segmentation_id, int(value), None))
            if action == 'add':
                checked = self.selected_ids()
                highlighted = self.selected()
                marked = tuple(dict.fromkeys(case_id for case_id, kind, _ in selected
                                              if kind == 'segmentation'))
                case_ids = checked or marked or ((highlighted,) if highlighted else ())
                if not case_ids:
                    raise ValueError('Highlight an image case or check image cases to add a label')
                current = self.table.currentItem()
                current_image = (current.data(0, OBJECT_ROLE) if current is not None and
                    current.data(0, NODE_ROLE) == 'image' else None)
                cases = [store.catalogue.case(case_id) for case_id in case_ids]
                if any(not case.bindings for case in cases):
                    raise ValueError('Add an image to every selected case before adding labels')
                dialog = Form('Add blank label', self)
                field = dialog.field('Label name')
                choices = []
                for case in cases:
                    segmentations = self._outline(store, case).segmentations
                    destination = None
                    if segmentations:
                        destination = QComboBox()
                        destination.setAccessibleName(f'Label destination for {case.name}')
                        destination.addItem('Choose a segmentation or create a new one…', None)
                        for segmentation in segmentations:
                            destination.addItem(f'Existing: {segmentation.name}',
                                                ('existing', segmentation.segmentation_id))
                        destination.addItem('Create a new segmentation', ('new', None))
                        dialog.form.addRow(f'{case.name} · destination', destination)
                    reference = None
                    if len(case.bindings) > 1:
                        reference = QComboBox()
                        reference.setAccessibleName(f'New segmentation image for {case.name}')
                        reference.addItem('Choose a reference image…', None)
                        for binding in case.bindings:
                            reference.addItem(f'{binding.channel_id} — {binding.series_id or binding.dataset_id}',
                                              binding.dataset_id)
                        if highlighted == case.case_id and current_image:
                            index = reference.findData(current_image)
                            if index >= 0: reference.setCurrentIndex(index)
                        dialog.form.addRow(f'{case.name} · new segmentation image', reference)
                        if destination is not None:
                            destination.currentIndexChanged.connect(
                                lambda _, dest=destination, ref=reference:
                                    ref.setEnabled(bool(dest.currentData() and
                                        dest.currentData()[0] == 'new')))
                            reference.setEnabled(False)
                    choices.append((case, destination, reference))
                dialog.buttons()
                try:
                    if dialog.exec() != QDialog.DialogCode.Accepted:
                        return
                    name = field.text().strip()
                    if not name:
                        raise ValueError('Enter a label name')
                    for case, destination, reference in choices:
                        choice = destination.currentData() if destination is not None else ('new', None)
                        if choice is None:
                            raise ValueError(f'Choose where to add the label for {case.name}')
                        if choice[0] == 'existing':
                            targets.append((case.case_id, choice[1], None, None))
                        else:
                            image_id = reference.currentData() if reference is not None else case.bindings[0].dataset_id
                            if image_id is None:
                                raise ValueError(f'Choose a reference image for {case.name}')
                            targets.append((case.case_id, None, None, image_id))
                finally:
                    dialog.deleteLater()
            if not targets:
                raise ValueError('Check label rows to edit labels')
            if len({target[0] for target in targets}) != len(targets):
                raise ValueError('Select one segmentation or label per case for this action')
            color = None
            if action == 'rename':
                dialog = Form('Rename labels', self)
                field = dialog.field('Label name'); dialog.buttons()
                if dialog.exec() != QDialog.DialogCode.Accepted: return
                name = field.text().strip(); dialog.deleteLater()
            if action in ('add', 'color'):
                from PySide6.QtWidgets import QColorDialog
                selected_color = QColorDialog.getColor(QColor(220, 20, 60), self, 'Label color')
                if not selected_color.isValid(): return
                color = (selected_color.red(), selected_color.green(), selected_color.blue())
            if action == 'delete' and QMessageBox.question(self, 'Delete labels',
                    f'Delete {len(targets)} label(s), including their voxels? Each successful case gets a new Saved revision.',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            errors, skipped = [], []
            for case_id, segmentation_id, value, reference in targets:
                case = store.catalogue.case(case_id)
                try:
                    result = store.edit_label(case_id, segmentation_id, action,
                        user=self.actions.controller.current_user, expected_checkpoint=case.current.file_id,
                        value=value, name=name, color=color, reference_dataset_id=reference)
                    if result is None: skipped.append(case.name)
                except Exception as error:
                    errors.append(f'{case.name}: {error}')
            self._outline_cache.clear(); self.refresh()
            if skipped or errors:
                QMessageBox.information(self, 'Label action results',
                    ('Skipped duplicate names: ' + ', '.join(skipped) + '\n' if skipped else '') + '\n'.join(errors))
        except Exception as error:
            self.actions.warn(error)

    def add_paths(self, paths):
        if not paths:
            return
        try:
            from piriview.batch.package import discover_paired_imports
            pairs, ordinary = run_batch_task(self, 'Checking image files and paired manifests…',
                lambda cancel: discover_paired_imports(paths, cancel))
            for pair in pairs:
                self.import_pair(str(pair.manifest_path))
            if not ordinary:
                return
            from piriview.ui.batch_items import BatchItemsDialog
            scan = run_import_task(self, 'Scanning logical sources…', lambda: self.actions.controller.scan_import(ordinary))
            dialog = BatchItemsDialog(self.batch, scan, self)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
                self.refresh()
        except Exception as error:
            self.actions.warn(error)

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Add image cases or paired manifests', '',
            OPEN_FILTER + ';;PiriView paired manifest (*_manifest.json)')
        self.add_paths(paths)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'Add image folder — scan recursively')
        self.add_paths([folder] if folder else [])

    def add_associated(self):
        self.add_files()

    def structure(self, operation):
        case = self.selected_case()
        if case is None: return
        try:
            from piriview.ui.batch_structure import item_action
            item_action(self, self.batch, case.case_id, operation)
        except Exception as error:
            self.actions.warn(error)
        finally:
            self.refresh()

    def add(self):
        originals = self.batch.originals()
        if not originals:
            self.actions.warn('The current viewer has no reviewed original images to register.')
            return
        dialog = Form('Register current workspace as one case', self)
        suggested_name, suggested_patient = suggested_descriptor_identity(originals[0])
        loaded = self.actions.controller.imaging.loaded_dataset(originals[0].dataset_id)
        loaded_patient = getattr(getattr(loaded, 'identity', None), 'patient_id', '').strip()
        if loaded_patient and not suggested_patient:
            suggested_patient = loaded_patient
            suggested_name = f'{loaded_patient} — {suggested_name}'
        name = dialog.field('Case name', suggested_name)
        patient = dialog.field('Patient / group ID (optional)', suggested_patient)
        primary = QComboBox(); primary.setAccessibleName('Template reference image')
        bindings, required = {}, self.batch.store.catalogue.definition.required_channels
        for index, descriptor in enumerate(originals):
            primary.addItem(descriptor.description, descriptor.dataset_id)
            default = required[index] if index < len(required) else f'channel-{index + 1}'
            bindings[descriptor.dataset_id] = dialog.field(f'Channel — {descriptor.description}', default)
        dialog.form.addRow('Template reference image', primary); dialog.buttons()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                capture, target = self.batch.registration_capture(self.actions.window.project_presentation(), primary.currentData())
                metadata = dict(name=name.text().strip(), patient_id=patient.text().strip(),
                    channels={key: field.text().strip() for key, field in bindings.items()}, target_map_id=target)
                run_batch_task(self, 'Registering case and verifying original images…',
                    lambda cancel: self.batch.add_case(capture, **metadata, cancel=cancel))
                self.refresh()
            except Exception as error:
                self.actions.warn(error)
        dialog.deleteLater()

    def suggest_patient_groups(self):
        try:
            case = self.selected_case()
            ids = self.selected_ids() or ((case.case_id,) if case else ())
            suggestions = run_batch_task(self, 'Reading primary-image patient/group suggestions…',
                lambda cancel: self.batch.missing_patient_group_suggestions(ids, cancel))
            if not suggestions:
                self.actions.warn('No selected image cases have missing patient/group IDs.')
                return
            dialog = Form('Review missing patient/group IDs', self)
            notice = QLabel('These are source-based suggestions. Give scans of the same patient '
                'the same group ID. Existing IDs and case names remain unchanged.')
            notice.setWordWrap(True); dialog.form.addRow(notice)
            fields = [(case_id, dialog.field(name, suggestion)) for case_id, name, suggestion in suggestions]
            dialog.buttons()
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.batch.store.fill_missing_patient_groups({key: field.text() for key, field in fields})
                self.refresh()
            dialog.deleteLater()
        except Exception as error:
            self.actions.warn(error)

    def rename(self):
        case = self.selected_case()
        if case is None:
            return
        dialog = Form('Edit case details', self)
        name = dialog.field('Case name', case.name)
        patient = dialog.field('Patient / group ID', case.patient_id)
        dialog.buttons()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.batch.store.update_case(case.case_id, name=name.text().strip(), patient_id=patient.text().strip())
                self._selection_hint = case.case_id; self.refresh()
            except Exception as error:
                self.actions.warn(error)
        dialog.deleteLater()

    def remove(self):
        cases = self.selected_cases()
        if not cases:
            return
        names = ', '.join(case.name for case in cases[:3]) + ('…' if len(cases) > 3 else '')
        subject = f'{len(cases)} selected cases' if len(cases) > 1 else f'“{cases[0].name}”'
        result = QMessageBox.question(self, 'Remove case',
            f'Remove {subject} from this catalogue? Original images and immutable checkpoint files are retained.\n\n{names}',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if result == QMessageBox.StandardButton.Yes:
            try:
                self.batch.store.remove_cases(tuple(case.case_id for case in cases)); self.refresh()
            except Exception as error:
                self.actions.warn(error)

    def reorder(self, delta):
        case_id = self.selected()
        if case_id:
            self._ensure_draft_order()
            order = list(self._draft_order)
            index = order.index(case_id)
            target = index + delta
            if delta in (-1, 1) and 0 <= target < len(order):
                order[index], order[target] = order[target], order[index]
                self._draft_order = tuple(order)
                self.table.setSortingEnabled(False)
                self._selection_hint = case_id
                self.refresh()

    def save_order(self):
        if not self._order_changed():
            return
        try:
            self.batch.store.set_order(self._draft_order)
            self._draft_order = self._saved_order()
            self.refresh()
        except Exception as error:
            self.actions.warn(error)

    def review(self, action, case_ids=None):
        case_ids = tuple(case_ids or self.selected_ids())
        if not case_ids:
            return False
        cases = tuple(self.batch.store.catalogue.case(case_id) for case_id in case_ids)
        allowed = {'ready': {'saved', 'ready'},
                   'finalized': {'saved', 'ready', 'finalized'},
                   'return_saved': {'ready', 'finalized'}}[action]
        invalid = tuple(case for case in cases if case.workflow_state not in allowed)
        if invalid:
            self.actions.warn(f'Cannot mark as {action.replace("_", " ")}: ' +
                              ', '.join(f'{case.name} ({case.status})' for case in invalid))
            return False
        if all(case.workflow_state == action for case in cases):
            self.actions.warn(f'Every selected case is already {action.replace("_", " ")}.')
            return False
        presentation = self.actions.window.project_presentation()
        if self.batch.active_case_id in case_ids:
            try:
                self.batch.save_capture(presentation)  # validates unfinished brush/measurement drafts
            except Exception as error:
                self.actions.warn(error)
                return False
            if self._review_dirty():
                if action == 'return_saved':
                    self.actions.warn('Save or discard the active edits before returning to Saved.')
                    return False
                if not self.actions.save():
                    return False
        titles = {'ready': 'Mark Ready', 'finalized': 'Finalize exact checkpoint',
                  'return_saved': 'Return to Saved'}
        dialog = Form(titles[action], self)
        note = dialog.field('Review note (optional)', multiline=True)
        definition = self.batch.store.catalogue.definition
        requirements = '\n'.join(value for value in (definition.coverage_requirement, definition.completion_requirement) if value)
        confirmation_required = (action == 'ready' or action == 'finalized' and any(
            case.workflow_state == 'saved' for case in cases))
        confirmed = QCheckBox('I checked the project coverage and completion requirements for every selected checkpoint.')
        confirmed.setVisible(confirmation_required and bool(requirements))
        if confirmation_required and requirements:
            requirement_label = QLabel(requirements)
            requirement_label.setTextFormat(Qt.TextFormat.PlainText)
            requirement_label.setWordWrap(True)
            dialog.layout.insertWidget(1, requirement_label)
        dialog.layout.insertWidget(1, confirmed)
        dialog.buttons()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if confirmed.isVisible() and not confirmed.isChecked():
                self.actions.warn('Confirm the project completion requirement before submitting for review.')
            else:
                try:
                    self.batch.store.review_cases(case_ids, action, self.actions.controller.current_user, note.toPlainText(),
                                                  requirements_confirmed=confirmed.isChecked())
                    self._selection_hint = case_ids[0]
                    self._selection_hints = case_ids
                    self.actions.refresh()
                    dialog.deleteLater()
                    return True
                except Exception as error:
                    self.actions.warn(error)
        dialog.deleteLater()
        return False

    def continue_editing(self):
        if self.batch.active:
            self.hide()

    def _dataset_cases(self):
        cases = self.selected_cases()
        if not cases:
            self.actions.warn('Select one or more cases for the dataset.')
            return ()
        blocked = tuple(case for case in cases if case.workflow_state not in ('ready', 'finalized'))
        if blocked:
            details = ', '.join(f'{case.name} ({case.status})' for case in blocked)
            self.actions.warn('Finalize every selected case before creating a dataset: ' + details)
            return ()
        if self.batch.active:
            presentation = self.actions.window.project_presentation()
            try:
                self.batch.save_capture(presentation)
            except Exception as error:
                self.actions.warn(error)
                return ()
            if self.batch.content_dirty():
                self.actions.warn('The active case has unsaved changes. Finalize it before creating the dataset.')
                return ()
            if not self.actions.end(reopen=False):
                return ()
        return cases

    def snapshot(self):
        cases = self._dataset_cases()
        if not cases:
            return
        dialog = DatasetSnapshotDialog(self.batch.store.catalogue.definition, cases, self,
                                       selected_fields=self.selected_case_fields())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                dataset_id, name, selections = dialog._values
                default = suggested_dataset_id(name or dataset_id, self.batch.store.catalogue.definition.project_id)
                path, _ = QFileDialog.getSaveFileName(self, 'Create immutable dataset snapshot',
                    default + SNAPSHOT_SUFFIX, 'PiriView Dataset Snapshot (*.piridataset.json)')
                if path:
                    if not path.lower().endswith(SNAPSHOT_SUFFIX):
                        path += SNAPSHOT_SUFFIX
                    destination, _snapshot = run_batch_task(self, 'Verifying finalized cases and freezing snapshot…',
                        lambda cancel: self.batch.create_dataset_snapshot(selections, path, dataset_id, name, cancel))
                    self.actions.window.statusBar().showMessage(f'Dataset snapshot created: {destination}')
            except Exception as error:
                self.actions.warn(error)
        dialog.deleteLater()

    def prepare_dataset_session(self, purpose='Dataset editing'):
        if not self.batch.active:
            return True
        if self.batch.content_dirty():
            case = self.batch.store.catalogue.case(self.batch.active_case_id)
            answer = QMessageBox.question(self, 'Unsaved case',
                f'{case.name} has unsaved changes. Save it and end Review before {purpose}?',
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Save or not self.actions.save():
                return False
        return self.actions.return_to_manager()

    def collect_dataset_selection(self):
        objects = self.selected_objects()
        fields = self.selected_case_fields()
        if not objects:
            raise ValueError('Check one or more cases, images or segmentations')
        grouped = {}
        for case_id, kind, object_id in objects:
            grouped.setdefault(case_id, []).append((kind, object_id))
        if not self.prepare_dataset_session():
            return None
        cases = tuple(self.batch.store.catalogue.case(cid) for cid in grouped)
        selected_fields = {c.case_id: c.case_field_ids if any(k == 'case' for k, _ in grouped[c.case_id])
                           else fields.get(c.case_id, ()) for c in cases}
        selections = {}
        for case in cases:
            items = grouped[case.case_id]
            whole = any(k == 'case' for k, _ in items)
            masks = tuple(obj for k, obj in items if k == 'segmentation')
            if not whole and any(k == 'roi' or k == 'label' and obj.rsplit(':', 1)[0] not in masks for k, obj in items):
                raise ValueError('Select the whole segmentation for label subsets, or the whole case for ROI content')
            selections[case.case_id] = (None, None) if whole else (
                tuple(obj for k, obj in items if k == 'image'), masks)
        dialog = DatasetSnapshotDialog(self.batch.store.catalogue.definition, cases, self,
                                       selected_fields=selected_fields, unified=True)
        dialog.setWindowTitle('Create Dataset — Portable')
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return None
            dataset_id, name, chosen = dialog._values
            return dataset_id, name, tuple(replace(s, image_ids=selections[s.case_id][0],
                segmentation_ids=selections[s.case_id][1]) for s in chosen)
        finally:
            dialog.deleteLater()

    def create_portable(self):
        try:
            values = self.collect_dataset_selection()
            if values is None:
                return
            dataset_id, name, selections = values
            destination, _ = QFileDialog.getSaveFileName(self, 'Create Dataset', dataset_id + PACKAGE_SUFFIX,
                'PiriView Dataset (*.piridataset)')
            if not destination:
                return
            if not destination.lower().endswith(PACKAGE_SUFFIX):
                destination += PACKAGE_SUFFIX
            self._dataset = self.batch.create_dataset(selections, destination, dataset_id, name)
            self.dataset_versions()
        except Exception as error:
            self.actions.warn(error)
        self._refresh_dataset_controls()

    def dataset_versions(self):
        from .batch_datasets import DatasetVersionsDialog
        if self._dataset is None:
            self.open_package()
            return
        dialog = DatasetVersionsDialog(self, self._dataset)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
            self._refresh_dataset_controls()

    def export_package(self):
        snapshot_path, _ = QFileDialog.getOpenFileName(self, 'Choose a verified dataset snapshot', '',
            'PiriView Dataset Snapshot (*.piridataset.json)')
        if not snapshot_path:
            return
        try:
            snapshot = load_dataset_snapshot(snapshot_path)
            parent = QFileDialog.getExistingDirectory(self, 'Choose parent folder for the portable dataset')
            if not parent:
                return
            safe_id = suggested_dataset_id(snapshot.dataset_id,
                self.batch.store.catalogue.definition.project_id)
            destination = str((Path(parent) / (safe_id + PACKAGE_SUFFIX)).resolve())
            package = run_batch_task(self, 'Copying and verifying the portable dataset…',
                lambda cancel: self.batch.export_dataset_package(snapshot_path, destination, cancel))
            self.actions.window.statusBar().showMessage(
                f'Portable dataset created: {package.root} ({len(package.cases)} cases)')
        except Exception as error:
            self.actions.warn(error)

    def open_package(self):
        from piriview.batch.dataset_versions import DatasetVersions, FORMAT
        from piriview.batch.package import _read_json, MAX_PACKAGE_MANIFEST
        from .batch_datasets import inspect_package
        folder = QFileDialog.getExistingDirectory(self, 'Open PiriView Dataset')
        if not folder:
            return
        try:
            manifest = _read_json(Path(folder) / 'manifest.json', MAX_PACKAGE_MANIFEST, 'Dataset manifest') if (Path(folder) / 'manifest.json').is_file() else {}
            if manifest.get('format') == FORMAT:
                self._dataset = DatasetVersions(folder)
                self.dataset_versions()
            else:
                package = run_batch_task(self, 'Verifying Dataset…', lambda cancel: self.batch.open_dataset_package(folder, cancel))
                inspect_package(package, self)
        except Exception as error:
            self.actions.warn(error)

    def open_snapshot(self):
        from .batch_datasets import inspect_snapshot
        path, _ = QFileDialog.getOpenFileName(self, 'Open legacy reference Dataset', '',
            'PiriView Dataset Snapshot (*.piridataset.json)')
        if path:
            try:
                inspect_snapshot(load_dataset_snapshot(path), self)
            except Exception as error:
                self.actions.warn(error)

    def import_pair(self, path=None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, 'Import paired image + segmentation', '',
                'PiriView paired manifest (*_manifest.json)')
        if not path:
            return
        try:
            pair = run_import_task(self, 'Validating paired image and segmentation…',
                                   lambda: read_paired_training_manifest(path), title='Batch Workspace')
        except Exception as error:
            self.actions.warn(error)
            return
        dialog = Form('Import paired image and segmentation', self)
        proposed = pair.case_id
        name = dialog.field('Case name', proposed)
        patient = dialog.field('Patient / group ID', proposed)
        dialog.buttons()
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                run_batch_task(self, 'Validating and importing the paired case…',
                    lambda cancel: self.batch.import_training_pair(path, name=name.text().strip(),
                                                                   patient_id=patient.text().strip(), cancel=cancel))
                self.refresh()
            except Exception as error:
                self.actions.warn(error)
        dialog.deleteLater()

    def start(self):
        visible = self.batch.store.visible_cases() if self.batch.store is not None else ()
        self.actions.start(visible[0].case_id if visible else None)

    def resume(self):
        case_id = self.batch.store.catalogue.resume_case_id
        self._selection_hint = case_id
        self.actions.start(case_id)

    def closeEvent(self, event):
        self._draft_order = self._saved_order()
        self.hide()
        event.accept()
