"""Shared slice control presenting one explicitly addressed Nav2 cell."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSlider


class SliceSlider(QSlider):
    slice_requested = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Vertical, parent)
        self._cell_id: int | None = None
        self._binding = None
        self._pressed = False
        self._cancelled = False
        self._presented_value = 0  # last UI readout, never a navigation authority
        self.setInvertedAppearance(True)  # first slice at the top, as in the donor
        self.setInvertedControls(True)
        self.setSingleStep(1)
        self.setPageStep(10)
        self.setMinimumWidth(24)
        self.setAccessibleName("Selected viewport slice")
        self.valueChanged.connect(self._request_slice)
        self.set_state(None, 0, 0, None)

    def set_state(self, cell_id: int | None, index: int, count: int, binding, tooltip=None) -> None:
        target = (cell_id, binding)
        if self._pressed and target != self._binding:
            self._cancelled = True
        self._binding = target
        self.setAccessibleName(f"View {cell_id + 1} navigation" if cell_id is not None else "Image navigation")
        self._cell_id = cell_id if count > 0 else None
        blocked = self.blockSignals(True)
        try:
            self.setRange(0, max(0, count - 1))
            self.setValue(index if count > 0 else 0)
            self._presented_value = self.value()
            self.setEnabled(self._cell_id is not None and count > 1)
            self.setToolTip(tooltip or (
                f"View {cell_id + 1}: slice {self.value() + 1}/{count}. Drag to browse; wheel matches image scrolling."
                if self._cell_id is not None else "Select a loaded viewport to browse slices."
            ))
        finally:
            self.blockSignals(blocked)

    def cancel_gesture(self):
        if self._pressed:self._cancelled=True

    def _request_slice(self, value: int) -> None:
        if self._cancelled or self._cell_id is None:
            blocked = self.blockSignals(True)
            self.setValue(self._presented_value)
            self.blockSignals(blocked)
        else:
            self.slice_requested.emit(self._cell_id, value)

    def mousePressEvent(self, event):
        self._pressed = True
        self._cancelled = False
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._pressed = self._cancelled = False

    def wheelEvent(self, event):
        delta = int(event.angleDelta().y())
        if not self.isEnabled() or not delta or self._cancelled:
            event.ignore()
            return
        steps = int(delta / 120) or (1 if delta > 0 else -1)
        self.setValue(self.value() + steps)
        event.accept()
