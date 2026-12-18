"""Addressed fused-overlay visibility, opacity and curtain controls."""

from dataclasses import replace
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QSlider, QWidget
from piriview.core.fusion import FusionDisplay


class FusionControls(QWidget):
    changed = Signal(int, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cell_id = None
        self._display = FusionDisplay()
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self.show_pet = QCheckBox("Show fused overlay")
        self.curtain = QCheckBox("Curtain")
        self.curtain.setToolTip("Drag the divider on the image. The fused overlay is revealed to its left; CT remains visible throughout.")
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setToolTip("Maximum fused-overlay opacity. Values at the display minimum fade out, preserving CT anatomy.")
        self.position = QSlider(Qt.Orientation.Horizontal)
        self.position.setRange(0, 100)
        self.mode = QComboBox()
        for text, value in (("PET uptake", "pet"), ("Scalar / material · sequential", "scalar"),
                            ("Signed material · blue–orange", "diverging")):
            self.mode.addItem(text, value)
        self.mode.setToolTip("Display colors only. Iodine and material presets preserve source values and units.")
        self.mode.currentIndexChanged.connect(lambda _: self._change(overlay_mode=self.mode.currentData()))
        form.addRow("Overlay mapping", self.mode)
        form.addRow(self.show_pet)
        form.addRow("Overlay opacity", self.opacity)
        form.addRow(self.curtain)
        form.addRow("Reveal overlay", self.position)
        self.show_pet.toggled.connect(lambda value: self._change(overlay_visible=value))
        self.curtain.toggled.connect(lambda value: self._change(curtain_enabled=value))
        self.opacity.valueChanged.connect(lambda value: self._change(opacity=value / 100))
        self.position.valueChanged.connect(lambda value: self._change(curtain_position=value / 100))

    def set_state(self, cell_id, display):
        if cell_id != self._cell_id:
            self.opacity.setSliderDown(False)
            self.position.setSliderDown(False)
        self._cell_id = cell_id if display is not None else None
        self._display = display or FusionDisplay()
        self.setEnabled(display is not None)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(self.mode.findData(self._display.overlay_mode))
        self.mode.blockSignals(False)
        self.opacity.setToolTip("PET low uptake fades toward the display minimum." if self._display.overlay_mode == "pet"
                                else "Uniform opacity for finite material values, including zero.")
        for widget, value in ((self.show_pet, self._display.overlay_visible),
                              (self.curtain, self._display.curtain_enabled),
                              (self.opacity, round(self._display.opacity * 100)),
                              (self.position, round(self._display.curtain_position * 100))):
            widget.blockSignals(True)
            widget.setChecked(value) if isinstance(widget, QCheckBox) else widget.setValue(value)
            widget.blockSignals(False)
        self.position.setEnabled(self._display.curtain_enabled)

    def _change(self, **values):
        if self._cell_id is not None:
            self.changed.emit(self._cell_id, replace(self._display, **values))
