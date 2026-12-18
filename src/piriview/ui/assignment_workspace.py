"""Assignment handout UI over the existing viewer and project serializer."""
from pathlib import Path
import tempfile

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QCheckBox,
    QFormLayout, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
    QPushButton, QPlainTextEdit, QTreeWidgetItem, QVBoxLayout, QWidget)

from piriview.batch.assignment_handout import (MissingSegmentations,
    export_handout, inspect_handout, open_handout)
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import save_workspace
from piriview.ui.background import run_batch_task, run_import_task
from piriview.ui.icons import set_button_icon, symbol_icon
from piriview.ui.batch_workspace import BatchManagerTree


class HandoutOptionsDialog(QDialog):
    def __init__(self, store, case_ids, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Create full Assignment handout')
        layout = QVBoxLayout(self)
        notice = QLabel('Choose supplied segmentations. Each handout contains all currently '
                        'assigned cases and their original images. Medical images are not encrypted.')
        notice.setWordWrap(True); layout.addWidget(notice)
        names = set()
        for case_id in case_ids:
            document, _ = store.read_case(case_id)
            names.update(m.name for m in document.masks)
        self.choices = {}
        form = QFormLayout()
        for name in sorted(names):
            combo = QComboBox()
            combo.addItem('Not included', None)
            combo.addItem('Editable assignment', 'editable')
            combo.addItem('Reference only', 'reference')
            combo.setAccessibleName('Handout role for ' + name)
            form.addRow(name, combo)
            self.choices[name] = combo
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Create handout')
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(540, max(250, min(650, 180 + 42 * len(names))))

    def roles(self):
        return {name: combo.currentData() for name, combo in self.choices.items()
                if combo.currentData() is not None}


def create_handout(parent, store, recipient):
    assignment = store.catalogue.assignment_for(*recipient)
    if assignment is None or not assignment.case_ids:
        QMessageBox.information(parent, 'Assignment handout', 'Assign cases to this Reviewer first.')
        return None


    dialog = HandoutOptionsDialog(store, assignment.case_ids, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    destination, _ = QFileDialog.getSaveFileName(parent, 'Create Assignment handout',
        store.path.stem + '.piriassignment', 'PiriView Assignment (*.piriassignment)')
    if not destination:
        return None
    if not destination.lower().endswith('.piriassignment'):
        destination += '.piriassignment'
    choice = None
    try:
        while True:
            try:
                handout = run_batch_task(parent, 'Creating and verifying full Assignment handout…',
                    lambda cancel: export_handout(store, recipient, destination, dialog.roles(),
                                                   missing_choice=choice, cancel=cancel))
                QMessageBox.information(parent, 'Handout created',
                    f'Complete revision {handout.manifest["handout_revision"]} created. '
                    'Distribute this unencrypted file to the intended Reviewer yourself.')
                return handout
            except MissingSegmentations as missing:
                detail = '\n\n'.join(
                    ('Starting' if dialog.roles()[name] == 'editable' else 'Reference') +
                    f' segmentation "{name}" is missing for:\n  ' + '\n  '.join(cases)
                    for name, cases in missing.by_segmentation.items())
                warning = QMessageBox(QMessageBox.Icon.Warning,
                    'Missing supplied segmentations', detail, parent=parent)
                remove = warning.addButton('Remove missing cases', QMessageBox.ButtonRole.AcceptRole)
                proceed = warning.addButton('Proceed without missing segmentations for these cases',
                                            QMessageBox.ButtonRole.ActionRole)
                warning.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
                warning.exec()
                if warning.clickedButton() is remove:
                    choice = 'remove_cases'
                elif warning.clickedButton() is proceed:
                    choice = 'proceed'
                else:
                    return None
    except Exception as error:
        QMessageBox.warning(parent, 'Handout not created', str(error))
        return None


class ReturnSelectionDialog(QDialog):
    def __init__(self, workspace, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.setWindowTitle('Prepare Assignment return')
        layout = QVBoxLayout(self)
        hint = QLabel('Select whole Ready cases. Saved cases cannot be returned. '
                      'Each selected case includes all Reviewer segmentations, fields and comments.')
        hint.setWordWrap(True); layout.addWidget(hint)
        _, manifest = workspace._layer()
        self.checks = {}
        for case in manifest['cases']:
            cid = case['case_id']
            ready = cid in workspace.ready_case_ids()
            check = QCheckBox(f'{case["name"]}    {"Ready" if ready else "Saved — Not eligible"}')
            check.setEnabled(ready); check.setChecked(ready)
            layout.addWidget(check)
            self.checks[cid] = check
        row = QHBoxLayout()
        all_ready = QPushButton('Select all Ready')
        all_ready.clicked.connect(lambda: self._check(True))
        clear = QPushButton('Clear all')
        clear.clicked.connect(lambda: self._check(False))
        row.addWidget(all_ready); row.addWidget(clear)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Prepare return')
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _check(self, value):
        for check in self.checks.values():
            if check.isEnabled():
                check.setChecked(value)

    def selected(self):
        return tuple(cid for cid in self.workspace.case_ids if self.checks[cid].isEnabled()
                     and self.checks[cid].isChecked())


class AssignmentWorkspaceDialog(QDialog):
    """Assignment manager; compact review controls live in AssignmentPalette."""

    def __init__(self, window, workspace):
        super().__init__(window)
        self.window, self.workspace = window, workspace
        self.case_id = None
        self.fields = None
        self.new_comments = []
        self.opened_stamp = None
        self.setWindowTitle('Assignment Workspace — Administrator inspection'
                            if workspace.read_only else 'Assignment Workspace')
        self.setWindowIcon(symbol_icon('assignment'))
        self.setModal(False)
        self.setSizeGripEnabled(True)
        layout = QVBoxLayout(self)
        self.heading = QLabel()
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        self.context = QLabel()
        self.context.setTextFormat(Qt.TextFormat.PlainText)
        self.context.setWordWrap(True)
        self.context.setAccessibleName('Assignment instructions and source comments')
        layout.addWidget(self.context)
        self.cases = BatchManagerTree()
        self.cases.setColumnCount(2)
        self.cases.setHeaderLabels(('Case / Segmentation / Label / Field', 'State / Role'))
        self.cases.setColumnWidth(0, 350)
        self.cases.setAccessibleName('Assigned cases')
        self.cases.itemDoubleClicked.connect(lambda _: self.open_case())
        layout.addWidget(self.cases)
        row = QHBoxLayout()
        for title, icon, handler in (
                ('Open case', 'open', self.open_case),
                ('Save reviewer work', 'save', self.save),
                ('Case fields…', 'edit', self.edit_fields),
                ('Add comment…', 'add', self.add_comment)):
            button = QPushButton(title); set_button_icon(button, icon)
            button.setEnabled(not workspace.read_only or title == 'Open case')
            button.clicked.connect(handler); row.addWidget(button)
        layout.addLayout(row)
        self.ready_button = QPushButton('Mark Ready')
        set_button_icon(self.ready_button, 'check')
        self.ready_button.clicked.connect(self.mark_ready)
        layout.addWidget(self.ready_button)
        row = QHBoxLayout()
        self.update_button = QPushButton('Open newer handout…')
        set_button_icon(self.update_button, 'open')
        self.update_button.clicked.connect(self.update_handout)
        self.update_button.setEnabled(not workspace.read_only)
        row.addWidget(self.update_button)
        close = QPushButton('Close Assignment Workspace')
        close.clicked.connect(self.close)
        row.addWidget(close)
        layout.addLayout(row)
        self.resize(600, 490)
        self.window.controller.subscribe(self._on_viewer_event)
        self.refresh()

    def refresh(self):
        _, manifest = self.workspace._layer()
        role = 'Administrator inspection' if self.workspace.read_only else 'Reviewer'
        self.heading.setText(f'{manifest["definition"]["name"]} · '
            f'{role}: {self.workspace.user.username} · '
            f'Handout revision {self.workspace.revision}\n'
            + ('Read-only handout inspection. Reviewer work is separate.' if self.workspace.read_only else
               'Edit working copies and new segmentations in the PiriView viewer. Source comments are read-only.'))
        selected_id = self._selected_case_id()
        self.cases.clear()
        layer, _ = self.workspace._layer()
        for case in manifest['cases']:
            cid = case['case_id']
            case_item = QTreeWidgetItem(self.cases, (case['name'], self.case_state(cid).title()))
            case_item.setData(0, Qt.ItemDataRole.UserRole, cid)
            source = ProjectSerializer.load(layer / 'cases' / (cid + '.piriview'))
            original = {m.segmentation_id: m for m in source.masks}
            work = self.workspace.index['work'].get(cid, {})
            values = (self.fields if cid == self.case_id else work.get('fields', case['fields']))
            self._add_fields(case_item, manifest, case, values)
            if cid == self.case_id:
                provenance = dict(work.get('provenance', {}))
                provenance.update(getattr(self.workspace, '_open_provenance', {}))
                supplied_roles = {s['segmentation_id']: s['role'] for s in case['segmentations']}
                for mask in self.window.controller.segmentation.maps():
                    origin = provenance.get(mask.segmentation_id, {})
                    role = ('Reference only' if supplied_roles.get(mask.segmentation_id) == 'reference'
                            else 'Editable assignment' if origin.get('kind') == 'editable_copy'
                            else 'Reviewer-created')
                    self._add_mask(case_item, mask, role)
                case_item.setExpanded(True)
                if cid == selected_id:
                    self.cases.setCurrentItem(case_item)
                continue
            owned = ()
            if work.get('file'):
                owned = ProjectSerializer.load(self.workspace.root / work['file']).masks
            provenance = work.get('provenance', {})
            shown = set()
            for supplied in case['segmentations']:
                mask = original[supplied['segmentation_id']]
                role = 'Reference only' if supplied['role'] == 'reference' else 'Editable assignment'
                copy = next((m for m in owned if provenance.get(m.segmentation_id, {}).get(
                    'source_segmentation_id') == mask.segmentation_id), None)
                if copy is not None:
                    mask = copy; shown.add(copy.segmentation_id)
                self._add_mask(case_item, mask, role)
            for mask in owned:
                if mask.segmentation_id not in shown:
                    self._add_mask(case_item, mask, 'Reviewer-created')
            if cid == selected_id:
                self.cases.setCurrentItem(case_item)
            case_item.setExpanded(cid == self.case_id)
        if self.cases.currentItem() is None and self.cases.topLevelItemCount():
            self.cases.setCurrentItem(self.cases.topLevelItem(0))
        if self.case_id is None:
            self.context.setText('Open a case to read its instructions and comments.')
        self.ready_button.setEnabled(not self.workspace.read_only and self.case_id is not None and
                                     self.workspace.case_state(self.case_id) != 'ready')

    @staticmethod
    def _add_fields(parent, manifest, case, values):
        definitions = [field for field in manifest['definition']['case_fields']
                       if field['field_id'] in case['field_ids']]
        if not definitions:
            return
        group = QTreeWidgetItem(parent, ('Case Fields', ''))
        current = {field['field_id']: field for field in values or ()}
        for field in definitions:
            value = current.get(field['field_id'])
            rendered = ('Unset' if value is None else str(value['value']) +
                        (f' {field["unit"]}' if field['unit'] else ''))
            if field['kind'] == 'text' and value is not None:
                rendered = rendered[:120].replace('\n', ' ⏎ ') + ('…' if len(rendered) > 120 else '')
            author = (f' · by {value["recorded_by"]["username"]}' if value is not None else '')
            QTreeWidgetItem(group, (f'{field["name"]}: {rendered}{author}', field['kind'].title()))
        group.setExpanded(True)

    def case_state(self, case_id):
        if case_id == self.case_id and self._dirty():
            return 'unsaved'
        return self.workspace.case_state(case_id)

    @staticmethod
    def _add_mask(parent, mask, role):
        node = QTreeWidgetItem(parent, (mask.name, role))
        for label in mask.labels:
            QTreeWidgetItem(node, (label.name, ''))

    def _selected_case_id(self):
        item = self.cases.currentItem()
        while item is not None and item.parent() is not None:
            item = item.parent()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def _on_viewer_event(self, event):
        if self.case_id is not None and event.topic == 'segments_changed' and self._dirty():
            self.workspace.mark_saved(self.case_id)
            self.refresh()
            self.window.assignment_palette.refresh()

    def _dirty(self):
        return (not self.workspace.read_only and self.case_id is not None and (self.window.controller.segmentation.revision != self.opened_stamp
                or self.new_comments or self.fields != self._original_fields))

    def _leave(self):
        if not self._dirty():
            return True
        choice = QMessageBox.question(self, 'Unsaved assignment work',
            'Save the current case before leaving?', QMessageBox.StandardButton.Save |
            QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if choice == QMessageBox.StandardButton.Cancel:
            return False
        return choice != QMessageBox.StandardButton.Save or self.save()

    def open_case(self):
        case_id = self._selected_case_id()
        if case_id is None or not self._leave():
            return
        try:
            document, resolver = self.workspace.case_document(case_id)
            stamp = self.window.controller.project_stamp()
            prepared = run_import_task(self, 'Restoring assigned source images…',
                lambda: self.window.controller.prepare_project(document, resolver),
                title='Open Assignment case')
            self.window.controller.commit_project(prepared,
                self.workspace.root / f'revision-{self.workspace.revision}' /
                'cases' / (case_id + '.piriview'), stamp, _notify=False)
            # Each case document carries a saved window size. Navigation should
            # restore its viewer layout without resizing the live main window.
            self.window.controller.notify_project_loaded(prepared.presentation,
                preserve_window=True)
            _, _, entry = self.workspace._entry(case_id)
            reference_ids = {item['segmentation_id'] for item in entry['segmentations']
                             if self.workspace.read_only or item['role'] == 'reference'}
            self.window.controller.segmentation.set_read_only_masks(reference_ids)
            self.window.segment_controls.set_reference_masks(reference_ids)
            self.window.segment_controls.setEnabled(not self.workspace.read_only)
            self.case_id = case_id
            work = self.workspace.index['work'].get(case_id, {})
            self.fields = list(work.get('fields', entry['fields']))
            self._original_fields = list(self.fields)
            self.new_comments.clear()
            self.opened_stamp = self.window.controller.segmentation.revision
            definition = self.workspace._entry(case_id)[1]['definition']
            source_comments = '\n'.join(f'• {comment["recorded_by"]["username"]}: {comment["body"]}'
                                        for comment in entry['comments']) or 'None'
            reviewer_comments = '\n'.join(f'• {comment["body"]}'
                for comment in work.get('comments', ())) or 'None'
            self.context.setText('Instructions: ' + (definition['instructions'] or 'None') +
                '\nCoverage: ' + (definition['coverage_requirement'] or 'None') +
                '\nCompletion: ' + (definition['completion_requirement'] or 'None') +
                '\nLabels: ' + (', '.join(definition['labels']) or 'None') +
                '\nSource comments (read-only):\n' + source_comments +
                '\nReviewer comments:\n' + reviewer_comments)
            self.window.raise_()
            self.refresh()
            self.window.assignment_palette.refresh()
            if self.isVisible():
                self.hide()
            self.window.viewer_toolbar.palettes_button.setChecked(True)
            self.window.tool_palettes.select('assignment')
        except Exception as error:
            QMessageBox.warning(self, 'Assignment case not opened', str(error))

    def save(self):
        if self.workspace.read_only:
            QMessageBox.information(self, 'Handout inspection',
                'Administrator inspection is read-only. Reviewer work is saved by its assigned Reviewer.')
            return False
        if self.case_id is None:
            QMessageBox.information(self, 'Assignment', 'Open an assigned case first.')
            return False
        try:
            capture = self.window.controller.capture_project(self.window.project_presentation())
            with tempfile.TemporaryDirectory(prefix='.assignment-capture-', dir=self.workspace.root) as temp:
                snapshot = Path(temp) / 'capture.piriview'
                run_import_task(self, 'Saving reviewer-owned case…',
                    lambda: save_workspace(capture, snapshot), title='Save Assignment case')
                document = ProjectSerializer.load(snapshot)
                self.workspace.save_case(self.case_id, document,
                    fields=self.fields, new_comments=tuple(self.new_comments))
            self.new_comments.clear()
            self._original_fields = list(self.fields)
            self.opened_stamp = self.window.controller.segmentation.revision
            self.refresh()
            self.window.assignment_palette.refresh()
            return True
        except Exception as error:
            QMessageBox.warning(self, 'Reviewer work not saved', str(error))
            return False

    def mark_ready(self):
        if self.case_id is None or not self.save():
            return False
        try:
            self.workspace.mark_ready(self.case_id)
            self.refresh()
            self.window.assignment_palette.refresh()
            return True
        except Exception as error:
            QMessageBox.warning(self, 'Case not marked Ready', str(error))
            return False

    def prepare_return(self):
        if self.workspace.read_only:
            return None
        if not self._leave():
            return None
        selector = ReturnSelectionDialog(self.workspace, self)
        if selector.exec() != QDialog.DialogCode.Accepted:
            return None
        selected = selector.selected()
        if not selected:
            QMessageBox.information(self, 'Prepare Return', 'Select at least one Ready case.')
            return None
        destination, _ = QFileDialog.getSaveFileName(self, 'Save compact Assignment return',
            'Review-return.piriassignment', 'PiriView Assignment (*.piriassignment)')
        if not destination:
            return None
        if not destination.lower().endswith('.piriassignment'):
            destination += '.piriassignment'
        try:
            from piriview.batch.assignment_return import prepare_return
            result = run_batch_task(self, 'Preparing compact Reviewer return…',
                lambda cancel: prepare_return(self.workspace, selected, destination, cancel))
            self.window.assignment_palette.refresh()
            QMessageBox.information(self, 'Return prepared',
                f'Compact return with {len(selected)} Ready case(s) created. '
                'Distribute this unencrypted file to the Administrator yourself.')
            return result
        except Exception as error:
            QMessageBox.warning(self, 'Return not prepared', str(error))
            return None

    def edit_fields(self):
        if self.workspace.read_only or self.case_id is None:
            return
        _, manifest, entry = self.workspace._entry(self.case_id)
        from piriview.batch.models import CaseFieldValue
        from piriview.core.provenance import Attribution
        from dataclasses import asdict
        dialog = QDialog(self); dialog.setWindowTitle('Reviewer case fields')
        layout = QFormLayout(dialog)
        widgets = {}
        current = {f['field_id']: f['value'] for f in self.fields}
        for definition in manifest['definition']['case_fields']:
            if definition['field_id'] not in entry['field_ids']:
                continue
            kind = definition['kind']
            unset = None
            if kind == 'text':
                holder = QWidget(dialog); column = QVBoxLayout(holder)
                widget = QPlainTextEdit(holder)
                widget.setAccessibleName(definition['name'] + ' Text value')
                widget.setPlainText(current.get(definition['field_id'], ''))
                unset = QCheckBox('Unset Text value', holder)
                unset.setChecked(definition['field_id'] not in current)
                widget.setEnabled(not unset.isChecked())
                unset.toggled.connect(lambda checked, editor=widget: editor.setEnabled(not checked))
                column.addWidget(widget); column.addWidget(unset)
                control = holder
            else:
                widget = QComboBox()
                widget.addItem('Unset', None)
                control = widget
            if kind == 'category':
                for category in definition['categories']:
                    widget.addItem(category, category)
            elif kind == 'scalar':
                widget.setEditable(True)
                widget.addItem('')
                if definition['field_id'] in current:
                    widget.setEditText(str(current[definition['field_id']]))
            if kind == 'category' and definition['field_id'] in current:
                widget.setCurrentIndex(widget.findData(current[definition['field_id']]))
            layout.addRow(definition['name'], control)
            widgets[definition['field_id']] = (widget, definition, unset)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            values = []
            for fid, (widget, definition, unset) in widgets.items():
                value = (None if unset is not None and unset.isChecked() else
                         widget.toPlainText() if definition['kind'] == 'text' else
                         widget.currentData() if definition['kind'] == 'category'
                         else widget.currentText().strip())
                if value is None or value == '' and definition['kind'] != 'text':
                    continue
                if definition['kind'] == 'scalar':
                    value = float(value)
                values.append(asdict(CaseFieldValue(fid, value,
                    Attribution.capture(self.workspace.user))))
            self.fields = values
            if self.fields != self._original_fields:
                self.workspace.mark_saved(self.case_id); self.refresh()
                self.window.assignment_palette.refresh()
        except ValueError as error:
            QMessageBox.warning(self, 'Invalid case value', str(error))

    def add_comment(self):
        if self.workspace.read_only or self.case_id is None:
            return
        body, accepted = QInputDialog.getMultiLineText(self, 'Reviewer comment', 'New comment')
        if accepted and body.strip():
            self.new_comments.append(body.strip())
            self.workspace.mark_saved(self.case_id); self.refresh()
            self.window.assignment_palette.refresh()
            self.context.setText(self.context.text() + '\n• ' + body.strip() + ' (unsaved)')

    def update_handout(self):
        if self.workspace.read_only:
            return
        if not self._leave():
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Open newer full handout', '',
                                             'PiriView Assignment (*.piriassignment)')
        if not path:
            return
        try:
            incoming = inspect_handout(path).manifest
            _, old = self.workspace._layer()
            old_cases = {c['case_id']: c for c in old['cases']}
            new_cases = {c['case_id']: c for c in incoming['cases']}
            decisions = {}
            removed = set(old_cases) - set(new_cases)
            with_work = [cid for cid in removed if cid in self.workspace.index['work']]
            if with_work:
                names = ', '.join(old_cases[cid]['name'] for cid in with_work)
                box = QMessageBox(QMessageBox.Icon.Warning, 'Remove assignment cases',
                    f'Assignment update will remove: {names}.\nReviewer work exists for '
                    'these cases. Remove these cases and their Reviewer work?', parent=self)
                remove = box.addButton('Remove case and Reviewer work',
                                       QMessageBox.ButtonRole.DestructiveRole)
                box.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is not remove:
                    return
                decisions.update({cid: 'remove' for cid in with_work})
            for cid in set(old_cases) & set(new_cases) & set(self.workspace.index['work']):
                prior, current = old_cases[cid], new_cases[cid]
                if prior['sources'] != current['sources'] or prior['image_bindings'] != current['image_bindings']:
                    box = QMessageBox(QMessageBox.Icon.Warning, 'Source image changed',
                        f'{current["name"]}: Source image has changed. Existing Reviewer work was '
                        'created on the previous image.', parent=self)
                    replace_button = box.addButton('Replace image and delete reviewer work',
                                                   QMessageBox.ButtonRole.DestructiveRole)
                    keep = box.addButton('Keep current assignment version', QMessageBox.ButtonRole.RejectRole)
                    box.addButton('Cancel update', QMessageBox.ButtonRole.RejectRole)
                    box.exec()
                    if box.clickedButton() is not replace_button:
                        return
                    decisions[cid] = 'replace_image'
                elif ({m['segmentation_id']: m['sha256'] for m in prior['segmentations']
                        if m['role'] == 'editable'} !=
                      {m['segmentation_id']: m['sha256'] for m in current['segmentations']
                        if m['role'] == 'editable'}):
                    changed = [m['name'] for m in current['segmentations'] if m['role'] == 'editable'
                               and (m['segmentation_id'] not in {p['segmentation_id'] for p in prior['segmentations']}
                                    or m['sha256'] != next(p['sha256'] for p in prior['segmentations']
                                        if p['segmentation_id'] == m['segmentation_id']))]
                    box = QMessageBox(QMessageBox.Icon.Question, 'Starting segmentation changed',
                        f'{current["name"]}: Supplied starting segmentation(s) changed: '
                        f'{", ".join(changed)}.\n\nKeep my work retains the current Reviewer copy. '
                        'Replace creates a new copy of the updated starting segmentation and removes edits '
                        'and labels in the old Reviewer copy. Separate Reviewer-created segmentations, '
                        'case fields, and comments are preserved.', parent=self)
                    keep = box.addButton('Keep my work', QMessageBox.ButtonRole.AcceptRole)
                    box.setDefaultButton(keep)
                    replace_button = box.addButton('Replace with new starting segmentation',
                                                   QMessageBox.ButtonRole.DestructiveRole)
                    box.addButton('Cancel update', QMessageBox.ButtonRole.RejectRole)
                    box.exec()
                    if box.clickedButton() is replace_button:
                        decisions[cid] = 'replace_start'
                    elif box.clickedButton() is not keep:
                        return
            self.workspace = open_handout(path, self.workspace.user,
                workspace_path=self.workspace.root, choices=decisions)
            self.case_id = None; self.window.controller.clear_workspace(reason='assignment updated')
            self.window.segment_controls.set_reference_masks(())
            self.refresh()
        except Exception as error:
            QMessageBox.warning(self, 'Assignment update not applied', str(error))

    def closeEvent(self, event):
        if not self._leave():
            event.ignore(); return
        self.window.controller.unsubscribe(self._on_viewer_event)
        self.window.assignment_dialog = None
        self.window.controller.clear_workspace(reason='assignment closed')
        self.window.segment_controls.set_reference_masks(())
        self.window.segment_controls.setEnabled(True)
        self.window.tool_palettes.set_assignment_active(False)
        self.window.project_actions.save_as_action.setEnabled(True)
        self.workspace.close()
        super().closeEvent(event)
