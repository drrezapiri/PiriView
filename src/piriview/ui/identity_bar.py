"""Readable active-cell identity, elided without changing image layout on selection."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget, QSizePolicy
from piriview.ui.flow_layout import FlowLayout


class ElidedIdentity(QLabel):
    def __init__(self):
        super().__init__("—")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter,
            self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width()))


class IdentityBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("idBar")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout = FlowLayout(self, margin=6, spacing=14)
        self.values = {}
        for key, title, width in (("patient_id", "Patient ID", 118), ("patient_name", "Patient name", 150),
                                  ("study_date", "Study date", 118), ("modality", "Modality", 82),
                                  ("series", "Series", 230), ("cell_id", "Selected cell", 100)):
            field = QWidget()
            field.setFixedWidth(width)
            column = QVBoxLayout(field)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            caption = QLabel(title)
            caption.setProperty("muted", True)
            value = ElidedIdentity()
            value.setMinimumHeight(value.fontMetrics().lineSpacing() + 2)
            column.addWidget(caption)
            column.addWidget(value)
            self.values[key] = value
            layout.addWidget(field)

    def set_identity(self, identity):
        for key, label in self.values.items():
            value = getattr(identity, key)
            if key == "cell_id":
                value = f"View {value + 1}" if value is not None else "—"
            label.setText(value)
            label.setToolTip(value)
