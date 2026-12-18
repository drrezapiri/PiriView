"""Project menu and review/recovery UI; persistence runs through the controller."""
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon, symbol_icon

PROJECT_FILTER = 'PiriView workspace (*.piriview)'


class SourceRecoveryDialog(QDialog):
    def __init__(self, resolver, parent=None):
        super().__init__(parent)
        self.resolver = resolver
        self.setWindowTitle('Locate project images')
        self.resize(780, 420)
        layout = QVBoxLayout(self)
        text = QLabel('Some original image files are missing or changed. Locate an exact original file, or search a folder '
                      'and its subfolders. Candidates must match the saved file contents. Keep companion files beside their headers.')
        text.setWordWrap(True)
        layout.addWidget(text)
        self.items = QListWidget()
        layout.addWidget(self.items)
        buttons = QHBoxLayout()
        self.locate_button = QPushButton('Locate file…')
        self.search_button = QPushButton('Search folder…')
        self.continue_button = QPushButton('Continue')
        cancel = QPushButton('Cancel')
        for button, icon in ((self.locate_button, 'open'), (self.search_button, 'open'),
                             (self.continue_button, 'check'), (cancel, 'close')):
            set_button_icon(button, icon)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.locate_button.clicked.connect(self.locate)
        self.search_button.clicked.connect(self.search)
        self.continue_button.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self.refresh()

    def refresh(self):
        self.items.clear()
        missing = self.resolver.unresolved()
        for source in missing:
            item = QListWidgetItem(source.path)
            item.setData(Qt.ItemDataRole.UserRole, source.key)
            item.setToolTip(self.resolver.errors.get(source.key, 'Missing or changed'))
            self.items.addItem(item)
        if missing:
            self.items.setCurrentRow(0)
        self.continue_button.setEnabled(not missing)
        self.locate_button.setEnabled(bool(missing))

    def locate(self):
        item = self.items.currentItem()
        if item is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Locate original image file')
        if not path:
            return
        try:
            run_import_task(self, 'Verifying original file…', lambda: self.resolver.locate(item.data(Qt.ItemDataRole.UserRole), path), title='Project')
            self.refresh()
        except Exception as error:
            QMessageBox.warning(self, 'Source does not match', str(error))

    def search(self):
        folder = QFileDialog.getExistingDirectory(self, 'Search for original images')
        if folder:
            try:
                run_import_task(self, 'Searching and verifying original images…', lambda: self.resolver.search_folder(folder), title='Project')
                self.refresh()
            except Exception as error:
                QMessageBox.warning(self, 'Could not search folder', str(error))


class ProjectActions:
    def __init__(self, window, menu):
        self.window = window
        self.controller = window.controller
        self.controller.workspace_leave_guard = self.confirm_annotations_leave
        menu.addSeparator()
        self.open_action = self._action(menu, 'Open Project…', 'Ctrl+Shift+O', 'open', self.open)
        self.save_action = self._action(menu, 'Save Project', 'Ctrl+S', 'save', self.save)
        self.save_as_action = self._action(menu, 'Save Project As…', 'Ctrl+Shift+S', 'save', lambda: self.save(save_as=True))
        self.export_action = self._action(menu, 'Export images and segmentations…', '', 'save', self.export_files)

    def confirm_annotations_leave(self):
        answer = QMessageBox.question(self.window, 'Unsaved vascular changes',
            'This project has unsaved vascular changes. Save before leaving?',
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
            QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def export_files(self):
        from .project_export import ProjectExportDialog
        from .background import run_batch_task
        from piriview.project.exporting import available_image_ids, export_project_files
        dialog = None
        try:
            if self.controller.batch.active:
                raise ValueError('Save and End Batch, then export selected checkpoints from Batch Workspace')
            capture = self.controller.capture_project(self.window.project_presentation())
            available = run_batch_task(self.window, 'Checking exportable series…',
                lambda cancel: available_image_ids(capture.imaging, cancel), title='Export images and segmentations')
            dialog = ProjectExportDialog(self.window, capture=capture, available=available)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            destination, options = dialog.options()
            result = run_batch_task(self.window, 'Exporting original images and separate segmentations…',
                lambda cancel: export_project_files(capture, destination, cancel=cancel, **options),
                title='Export images and segmentations')
            QMessageBox.information(self.window, 'Export complete', str(result))
        except Exception as error:
            QMessageBox.warning(self.window, 'Project export', str(error))
        finally:
            if dialog is not None:
                dialog.deleteLater()

    def _action(self, menu, text, shortcut, icon, callback):
        action = QAction(symbol_icon(icon), text, self.window)
        action.setShortcut(shortcut)
        action.setToolTip(text.replace('…', '') + (f' ({shortcut})' if shortcut else ''))
        action.triggered.connect(lambda checked=False: callback())
        menu.addAction(action)
        return action

    def save(self, *, save_as=False):
        if self.window.assignment_dialog is not None:
            if save_as:
                QMessageBox.warning(self.window, 'Assignment active',
                    'Save As is unavailable while working on a reviewer assignment.')
                return False
            return self.window.assignment_dialog.save()
        if self.controller.batch.active:
            if save_as:
                QMessageBox.warning(self.window, 'Active batch case', 'Save and End Batch before saving a separate project copy.')
                return False
            return self.window.batch_actions.save()
        path = self.controller.projects.path
        if save_as or path is None:
            path, _ = QFileDialog.getSaveFileName(self.window, 'Save PiriView workspace', path or 'Workspace.piriview', PROJECT_FILTER)
            if not path:
                return False
            added_suffix = not path.lower().endswith('.piriview')
            if added_suffix:
                path += '.piriview'
            # QFileDialog only confirms the name it showed, before suffix addition.
            if added_suffix and Path(path).exists():
                answer = QMessageBox.question(self.window, 'Replace saved project?', f'Replace {Path(path).name}?',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Yes:
                    return False
        try:
            capture = self.controller.capture_project(self.window.project_presentation())
            saved = run_import_task(self.window, 'Saving workspace and embedded segmentations…',
                lambda: self.controller.save_project(capture, path), title='Save Project')
            self.controller.projects.path = str(saved)
            self.controller.notify_vascular_changed()
            self.window.statusBar().showMessage(f'Project saved: {saved.name}')
            return True
        except Exception as error:
            QMessageBox.warning(self.window, 'Could not save project', str(error))
            return False

    def _review(self, document):
        summary = (f'{len(document.series)} series, {len(document.masks)} segmentation maps and {len(document.links)} explicit alignments.\n\n'
                   f'Created by: {document.project_provenance.created_by.display_name}\n'
                   f'Last saved by: {document.project_provenance.last_saved_by.display_name}\n\n'
                   'Image files remain external. Embedded masks, cell views and saved pair alignments will be restored. '
                   'Application preferences stay as currently configured.')
        box = QMessageBox(self.window)
        box.setWindowTitle('Open project workspace')
        box.setText(summary)
        details = '\n'.join(record.descriptor.description for record in document.series)
        if document.links:
            details += '\n\nSaved pair alignments (exact source pairs only):\n' + '\n'.join(
                f'{link.first_dataset_id} → {link.second_dataset_id}: ' +
                ('user-declared aligned coordinates' if link.transform.is_identity else 'manual rigid alignment')
                for link in document.links)
        box.setDetailedText(details or 'Empty workspace')
        if self.controller.series_catalog() or self.controller.segmentation.maps():
            box.setInformativeText('This replaces the current workspace. Save it first, replace it, or cancel.')
            box.setStandardButtons(QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
            box.button(QMessageBox.StandardButton.Discard).setText('Replace workspace')
            set_button_icon(box.button(QMessageBox.StandardButton.Save), 'save')
            set_button_icon(box.button(QMessageBox.StandardButton.Discard), 'open')
        else:
            box.setStandardButtons(QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Cancel)
            set_button_icon(box.button(QMessageBox.StandardButton.Open), 'open')
        set_button_icon(box.button(QMessageBox.StandardButton.Cancel), 'close')
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        result = box.exec()
        box.deleteLater()
        return result

    def open(self):
        if self.controller.batch.active:
            QMessageBox.warning(self.window, 'Active batch case', 'Save and End Batch before opening another project.')
            return
        path, _ = QFileDialog.getOpenFileName(self.window, 'Open PiriView workspace', '', PROJECT_FILTER)
        if not path:
            return
        stamp = self.controller.project_stamp()
        try:
            document, resolver = run_import_task(self.window, 'Reading project and verifying image files…',
                lambda: self.controller.read_project(path), title='Open Project')
            if resolver.unresolved():
                recovery = SourceRecoveryDialog(resolver, self.window)
                accepted = recovery.exec() == QDialog.DialogCode.Accepted
                recovery.deleteLater()
                if not accepted:
                    return
            prepared = run_import_task(self.window, 'Preparing and validating the saved workspace…',
                lambda: self.controller.prepare_project(document, resolver), title='Open Project')
            if self.window.assignment_dialog is not None:
                if not self.window.assignment_dialog.close():
                    return
                stamp = self.controller.project_stamp()
                self.controller.commit_project(prepared, path, stamp, _reviewed=True)
                return
            decision = self._review(document)
            if decision == QMessageBox.StandardButton.Cancel:
                return
            if decision == QMessageBox.StandardButton.Save and not self.save():
                return
            if decision not in (QMessageBox.StandardButton.Open, QMessageBox.StandardButton.Discard, QMessageBox.StandardButton.Save):
                return
            self.controller.commit_project(prepared, path, stamp, _reviewed=True)
        except Exception as error:
            from piriview.core.events import WorkspaceChangeCancelled
            if not isinstance(error, WorkspaceChangeCancelled):
                QMessageBox.warning(self.window, 'Could not open project', str(error))
