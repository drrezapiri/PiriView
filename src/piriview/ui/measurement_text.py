"""Edit descriptive text; computed values remain read-only."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QPlainTextEdit
from piriview.ui.icons import set_button_icon
from piriview.measurements.projection import summary


class MeasurementTextDialog(QDialog):
    def __init__(self, annotation, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Annotation text" if annotation.kind in ("text", "arrow") else "Measurement label")
        self.setMinimumWidth(340)
        form = QFormLayout(self)
        self.name = QLineEdit(annotation.name)
        self.name.setMaxLength(160)
        self.note = QPlainTextEdit(annotation.note)
        self.note.setMaximumHeight(110)
        self.note.setToolTip("Optional note, up to 500 characters")
        form.addRow("Name", self.name)
        form.addRow("Text" if annotation.kind in ("text", "arrow") else "Note", self.note)
        form.addRow("Measurement", QLabel(summary(annotation)))
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(self.message)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        for standard, icon in ((QDialogButtonBox.StandardButton.Ok, "check"), (QDialogButtonBox.StandardButton.Cancel, "close")):
            set_button_icon(self.buttons.button(standard), icon)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)

    def _accept(self):
        if not self.name.text().strip():
            self.message.setText("Enter a measurement name.")
        elif len(self.note.toPlainText().strip()) > 500:
            self.message.setText("The note is limited to 500 characters.")
        else:
            self.accept()
