"""Addressed slab form; settings live only in Nav2."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QFormLayout, QWidget

from piriview.core.slab import SlabMode, SlabSettings


class SlabControls(QWidget):
    changed = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cell_id: int | None = None
        layout = QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.mode_combo = QComboBox()
        for mode in SlabMode:
            self.mode_combo.addItem(mode.value, mode)
        self.mode_combo.setToolTip("Slab for this cell only. Sync, crosshair and locators follow its centre plane.")
        self.thickness_spin = QDoubleSpinBox()
        self.thickness_spin.setRange(0.1, 1000.0)
        self.thickness_spin.setDecimals(1)
        self.thickness_spin.setSingleStep(1.0)
        self.thickness_spin.setSuffix(" mm")
        self.thickness_spin.setKeyboardTracking(False)
        self.thickness_spin.setToolTip(
            "Include source sample centres within half this thickness on either side. "
            "Edges use available samples. A projected feature may be away from the centre plane."
        )
        layout.addRow("Slab", self.mode_combo)
        layout.addRow("Thickness", self.thickness_spin)
        self.mode_combo.currentIndexChanged.connect(self._changed)
        self.thickness_spin.valueChanged.connect(self._changed)
        self.set_state(None, SlabSettings(), False)

    def set_state(self, cell_id: int | None, settings: SlabSettings, available: bool) -> None:
        self._cell_id = cell_id if available else None
        self.setEnabled(self._cell_id is not None)
        self.mode_combo.blockSignals(True)
        self.thickness_spin.blockSignals(True)
        try:
            self.mode_combo.setCurrentIndex(self.mode_combo.findData(settings.mode))
            self.thickness_spin.setValue(settings.thickness_mm)
            self.thickness_spin.setEnabled(available and settings.mode != SlabMode.OFF)
        finally:
            self.mode_combo.blockSignals(False)
            self.thickness_spin.blockSignals(False)

    def _changed(self, _value) -> None:
        if self._cell_id is not None:
            self.changed.emit(self._cell_id, SlabSettings(self.mode_combo.currentData(), self.thickness_spin.value()))
