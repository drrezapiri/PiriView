"""Review image memberships and optional label subsets without owning masks."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from piriview.segmentation.models import SegmentAssociation


class LabelSelectionDialog(QDialog):
    def __init__(self, labels, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose labels for this image")
        self.resize(420, 450)
        layout = QVBoxLayout(self)
        self.list = QListWidget()
        for label in labels:
            item = QListWidgetItem(f"{label.value}: {label.name}", self.list)
            item.setData(Qt.ItemDataRole.UserRole, label.value)
            item.setCheckState(Qt.CheckState.Checked if selected is None or label.value in selected else Qt.CheckState.Unchecked)
        layout.addWidget(self.list)
        row = QHBoxLayout()
        for title, state in (("Select all", Qt.CheckState.Checked), ("Select none", Qt.CheckState.Unchecked)):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, value=state: self._set_all(value))
            row.addWidget(button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _set_all(self, state):
        for index in range(self.list.count()):
            self.list.item(index).setCheckState(state)

    def selected(self):
        values = tuple(self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                       if self.list.item(i).checkState() == Qt.CheckState.Checked)
        return None if len(values) == self.list.count() else values


class AssociationDialog(QDialog):
    def __init__(self, reference_name, labels, options, associations, parent=None, *, extra_options=(), preview=None):
        super().__init__(parent)
        self.setWindowTitle("Associated series")
        self.resize(860, 510)
        self.labels = labels
        self.selection = None
        self._preview = preview
        self._initial = {a.target_dataset_id: a.label_values for a in associations}
        self.rows = {}
        layout = QVBoxLayout(self)
        reference = QLabel("Reference image: " + reference_name)
        reference.setTextFormat(Qt.TextFormat.PlainText)
        reference.setWordWrap(True)
        layout.addWidget(reference)
        hint = QLabel("Choose where this shared segmentation appears and which labels each image shows. "
            "Fusion views inherit their CT reference's selection. Pending associations remain hidden until a valid alignment is available.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Show", "Image", "Labels", "Alignment"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 45)
        self.table.setColumnWidth(2, 110)
        layout.addWidget(self.table, 1)
        self.reviewed = QCheckBox("I reviewed the selected images and labels, including any pending associations.")
        self.add_existing_button = QPushButton("Add already-open images…")
        self.add_existing_button.setVisible(bool(extra_options))
        self.add_existing_button.clicked.connect(lambda: self._add_existing(extra_options))
        layout.addWidget(self.add_existing_button)
        layout.addWidget(self.reviewed)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        if preview is not None:
            self.preview_button = self.buttons.addButton("Preview…", QDialogButtonBox.ButtonRole.ActionRole)
            self.preview_button.clicked.connect(self._show_preview)
        layout.addWidget(self.buttons)
        for option in options:
            self.add_option(option)
        # Retain removed selections visibly until the user explicitly clears them.
        from piriview.app.segment_associations import AssociationOption
        known_extra = {o.dataset_id: o for o in extra_options}
        for identity in self._initial:
            if identity not in self.rows:
                self.add_option(known_extra.get(identity, AssociationOption(identity, "Unavailable image", "Remove this selection or restore the image")))

    def add_option(self, option):
        if option.dataset_id in self.rows:
            return
        index = self.table.rowCount()
        self.table.insertRow(index)
        check = QCheckBox()
        check.setChecked(option.dataset_id in self._initial)
        labels_button = QPushButton()
        self.rows[option.dataset_id] = [check, labels_button, self._initial.get(option.dataset_id)]
        labels_button.clicked.connect(lambda checked=False: self._choose_labels(option.dataset_id))
        check.toggled.connect(lambda _: self._changed(option.dataset_id))
        self.table.setCellWidget(index, 0, check)
        self.table.setCellWidget(index, 2, labels_button)
        for column, text in ((1, option.title), (3, option.status)):
            item = QTableWidgetItem(text)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(text)
            self.table.setItem(index, column, item)
        self._changed(option.dataset_id)
        self.table.resizeRowsToContents()

    def _add_existing(self, options):
        for option in options:
            self.add_option(option)
        self.add_existing_button.setEnabled(False)

    def _changed(self, identity):
        check, button, values = self.rows[identity]
        button.setText("All labels…" if values is None else f"{len(values)} label(s)…")
        button.setEnabled(check.isChecked())
        self.reviewed.setChecked(False)

    def _choose_labels(self, identity):
        row = self.rows[identity]
        dialog = LabelSelectionDialog(self.labels, row[2], self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            values = dialog.selected()
            row[2] = values or None
            if values == ():
                row[0].setChecked(False)
            self._changed(identity)
        dialog.deleteLater()

    def choices(self):
        return tuple(SegmentAssociation(identity, values) for identity, (check, _, values) in self.rows.items() if check.isChecked())

    def _accept(self):
        if not self.reviewed.isChecked():
            QMessageBox.information(self, "Review associations", "Review the image and label selections, then tick the confirmation box.")
            return
        self.selection = self.choices()
        self.accept()

    def _show_preview(self):
        try:
            self._preview(self.choices())
        except (ValueError, KeyError) as error:
            QMessageBox.warning(self, "Could not preview associations", str(error))
