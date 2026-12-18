"""Compact Reviewer controls over the one active AssignmentWorkspaceDialog session."""
from dataclasses import asdict
from math import isfinite

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QVBoxLayout, QWidget)

from piriview.batch.models import CaseFieldValue
from piriview.core.provenance import Attribution
from piriview.ui.icons import set_button_icon


class AssignmentPalette(QWidget):
    """Presentation only: the dialog owns case navigation, dirty state and Save."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        layout = QVBoxLayout(self)
        self.heading = QLabel('Assignment')
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        self.position = QLabel('Open an assigned case')
        self.position.setTextFormat(Qt.TextFormat.PlainText)
        self.position.setWordWrap(True)
        layout.addWidget(self.position)
        self.state = QLabel('')
        layout.addWidget(self.state)
        row = QHBoxLayout()
        self.previous = self._button(row, 'Previous', 'left', lambda: self.move(-1))
        self.next = self._button(row, 'Next', 'right', lambda: self.move(1))
        layout.addLayout(row)
        row = QHBoxLayout()
        self.save_button = self._button(row, 'Save', 'save', self.save)
        self.ready_button = self._button(row, 'Mark Ready', 'check', self.mark_ready)
        layout.addLayout(row)
        self.field_group = QGroupBox('Case Fields')
        self.field_form = QFormLayout(self.field_group)
        layout.addWidget(self.field_group)
        self.cases = QListWidget()
        self.cases.setAccessibleName('Assignment case list')
        self.cases.itemClicked.connect(self.choose)
        layout.addWidget(self.cases, 1)
        row = QHBoxLayout()
        self.prepare_button = self._button(row, 'Prepare Return', 'assignment', self.prepare_return)
        layout.addLayout(row)
        self.workspace_button = QPushButton('Return to Assignment Workspace')
        set_button_icon(self.workspace_button, 'open')
        self.workspace_button.clicked.connect(self.return_to_workspace)
        layout.addWidget(self.workspace_button)
        self.refresh()

    @staticmethod
    def _button(row, title, icon, callback):
        button = QPushButton(title)
        set_button_icon(button, icon)
        button.clicked.connect(callback)
        row.addWidget(button)
        return button

    @property
    def session(self):
        return self.window.assignment_dialog

    def refresh(self, *, rebuild_fields=True):
        session = self.session
        if session is None:
            return
        _, manifest = session.workspace._layer()
        read_only = session.workspace.read_only
        role = 'Administrator inspection' if read_only else 'Reviewer'
        self.heading.setText(f'{manifest["definition"]["name"]}\n'
            f'{role}: {session.workspace.user.username} · Handout revision {session.workspace.revision}')
        selected = session.case_id
        self.cases.blockSignals(True)
        self.cases.clear()
        for index, case in enumerate(manifest['cases']):
            item = QListWidgetItem(f'{case["name"]}    {session.case_state(case["case_id"]).title()}')
            item.setData(Qt.ItemDataRole.UserRole, case['case_id'])
            self.cases.addItem(item)
            if case['case_id'] == selected:
                self.cases.setCurrentRow(index)
                self.position.setText(f'{index + 1} / {len(manifest["cases"])} · {case["name"]}')
        self.cases.blockSignals(False)
        if selected is None:
            self.position.setText('Open an assigned case')
        self.state.setText('' if selected is None else
            'Assignment status: ' + session.case_state(selected).title())
        index = session.workspace.case_ids.index(selected) if selected is not None else -1
        self.previous.setEnabled(index > 0)
        self.next.setEnabled(0 <= index < len(session.workspace.case_ids) - 1)
        self.save_button.setEnabled(not read_only and selected is not None)
        self.ready_button.setEnabled(not read_only and selected is not None and
            session.workspace.case_state(selected) != 'ready')
        self.prepare_button.setEnabled(not read_only and bool(session.workspace.ready_case_ids()))
        if rebuild_fields:
            self._fields(manifest, session)

    def _fields(self, manifest, session):
        while self.field_form.rowCount():
            self.field_form.removeRow(0)
        if session.case_id is None:
            self.field_group.hide(); return
        entry = next(c for c in manifest['cases'] if c['case_id'] == session.case_id)
        definitions = [f for f in manifest['definition']['case_fields']
                       if f['field_id'] in entry['field_ids']]
        self.field_group.setVisible(bool(definitions))
        current = {f['field_id']: f['value'] for f in session.fields}
        for definition in definitions:
            fid = definition['field_id']
            if definition['kind'] == 'category':
                widget = QComboBox()
                widget.addItem('Unset', None)
                for category in definition['categories']:
                    widget.addItem(category, category)
                widget.setCurrentIndex(max(0, widget.findData(current.get(fid))))
                widget.currentIndexChanged.connect(lambda _=None, key=fid, control=widget:
                    self._set_field(key, control.currentData()))
            elif definition['kind'] == 'scalar':
                widget = QLineEdit('' if fid not in current else str(current[fid]))
                widget.setPlaceholderText('Unset')
                widget.editingFinished.connect(lambda key=fid, control=widget:
                    self._scalar(key, control))
            else:
                holder = QWidget(self)
                row = QHBoxLayout(holder); row.setContentsMargins(0, 0, 0, 0)
                widget = QLineEdit('' if fid not in current else current[fid])
                widget.setMaxLength(262144)
                widget.setPlaceholderText('Text (empty string is valid)')
                widget.editingFinished.connect(lambda key=fid, control=widget:
                    self._set_field(key, control.text()))
                unset = QPushButton('Unset', holder)
                unset.clicked.connect(lambda _=None, key=fid: self._set_field(key, None))
                unset.setEnabled(not session.workspace.read_only)
                row.addWidget(widget); row.addWidget(unset)
            widget.setAccessibleName('Assignment field ' + definition['name'])
            widget.setEnabled(not session.workspace.read_only)
            label = definition['name'] + (f' ({definition["unit"]})' if definition['unit'] else '')
            self.field_form.addRow(label, holder if definition['kind'] == 'text' else widget)

    def _scalar(self, field_id, control):
        value = control.text().strip()
        try:
            parsed = None if not value else float(value)
            if parsed is not None and not isfinite(parsed):
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, 'Invalid case value', 'Enter a finite numeric value or leave it blank.')
            current = next((item['value'] for item in self.session.fields
                            if item['field_id'] == field_id), None)
            control.setText('' if current is None else str(current))
            return
        self._set_field(field_id, parsed)

    def _set_field(self, field_id, value):
        session = self.session
        if session is None or session.workspace.read_only or session.case_id is None:
            return
        previous = {item['field_id']: item for item in session.fields}
        if previous.get(field_id, {}).get('value') == value:
            return
        previous.pop(field_id, None)
        if value is not None:
            previous[field_id] = asdict(CaseFieldValue(field_id, value,
                Attribution.capture(session.workspace.user)))
        session.fields = list(previous.values())
        session.workspace.mark_saved(session.case_id)
        session.refresh()
        # editingFinished/currentIndexChanged may still be on this field widget's
        # stack. Rebuilding the form here deletes that widget during its own event.
        self.refresh(rebuild_fields=False)

    def _open(self, case_id):
        session = self.session
        if session is None or case_id not in session.workspace.case_ids:
            return
        if case_id == session.case_id:
            return
        session.cases.selectRow(session.workspace.case_ids.index(case_id))
        session.open_case()
        self.refresh()

    def choose(self, item):
        self._open(item.data(Qt.ItemDataRole.UserRole))

    def move(self, offset):
        session = self.session
        if session is None or session.case_id is None:
            return
        index = session.workspace.case_ids.index(session.case_id) + offset
        if 0 <= index < len(session.workspace.case_ids):
            self._open(session.workspace.case_ids[index])

    def save(self):
        return bool(self.session and self.session.save())

    def mark_ready(self):
        return bool(self.session and self.session.mark_ready())

    def prepare_return(self):
        if self.session is not None:
            self.session.prepare_return()

    def return_to_workspace(self):
        session = self.session
        if session is None or not session._leave():
            return
        self.window.tool_palettes.show_regular_palette()
        session.refresh()
        session.show(); session.raise_(); session.activateWindow()
