"""Addressed movement actions displayed as one compact toolbar group."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QToolButton
from piriview.ui.icons import set_button_icon


class ViewControls(QFrame):
    requested = Signal(int, str, float, float, float)
    pan_toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("toolbarGroup")
        self.cell_id = None
        row = QHBoxLayout(self)
        row.setContentsMargins(1, 1, 1, 1)
        row.setSpacing(0)
        for name, text, icon in (("pan_button", "Pan / move image", "pan"),
                ("minus", "Zoom out", "zoom_out"), ("plus", "Zoom in", "zoom_in"), ("fit", "Fit image", "fit")):
            button = QToolButton()
            button.setText(text)
            set_button_icon(button, icon, icon_only=True)
            button.setMinimumSize(30, 30)
            row.addWidget(button)
            setattr(self, name, button)
        self.pan_button.setCheckable(True)
        self.pan_button.toggled.connect(self.pan_toggled)
        self.minus.clicked.connect(lambda: self._emit("zoom", -1))
        self.plus.clicked.connect(lambda: self._emit("zoom", 1))
        self.fit.clicked.connect(lambda: self._emit("fit"))

    def _emit(self, action, steps=0):
        if self.cell_id is not None:
            self.requested.emit(self.cell_id, action, 0., 0., float(steps))

    def set_state(self, cell_id, transform):
        self.cell_id = cell_id
        self.setEnabled(cell_id is not None)
        self.fit.setToolTip(f"Fit and centre View {cell_id + 1}; zoom {transform.zoom:.0%}" if transform else "Fit selected image")
