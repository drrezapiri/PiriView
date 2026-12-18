"""Reusable typed ROI-default controls; no image algorithms."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget, QFormLayout, QComboBox, QDoubleSpinBox
from piriview.core.roi import RoiAssistance


class AreaSpinBox(QDoubleSpinBox):
    def textFromValue(self, value):
        return super().textFromValue(value).rstrip("0").rstrip(self.locale().decimalPoint())


class RoiOptions(QWidget):
    changed = Signal()

    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.form = QFormLayout(self)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.controls = {}
        self.guidance = QComboBox()
        self.guidance.addItem("Source values", "source")
        self.guidance.addItem("Current window", "window")
        self.guidance.setToolTip("Magnetic only: freeze the source W/L or fused-overlay range at the first anchor. Colormap does not affect guidance.")
        self.form.addRow("Magnetic guidance", self.guidance)
        self.guidance.currentIndexChanged.connect(self.changed)
        for key, title, low, high, decimals, tip in (
            ("edge_attraction", "Edge attraction", 0, 100, 1, "Higher values follow stronger edges; anchors still need review"),
            ("smoothing_mm", "Smoothing (mm)", 0, 10, 2, "Magnetic guide smoothing in physical space; original intensities remain unchanged"),
            ("search_margin_mm", "Search margin (mm)", 1, 100, 1, "Magnetic search beyond the anchor pair; closer anchors reduce unwanted detours"),
            ("seed_radius_mm", "Seed radius (mm)", 0, 20, 2, "Each Smart seed samples a fresh local range within this radius; 0 uses the clicked pixel"),
            ("sensitivity_sd", "Tolerance × SD", 0, 10, 2, "Smart tolerance is the larger of this multiple of local SD and minimum tolerance"),
            ("minimum_tolerance", "Min. tolerance", 0, 1e9, 4, "Smart minimum tolerance in original source units, independent of W/L"),
            ("maximum_area_mm2", "Max. area (cm²)", .000001, 1e6, 6, "Maximum combined area in square centimetres. Growth stops at the limit for review; the existing ROI is preserved. Whole pixels and filled holes can leave the result below the limit.")):
            control = AreaSpinBox() if key == "maximum_area_mm2" else QDoubleSpinBox()
            control.setRange(low, high)
            control.setDecimals(decimals)
            control.setKeyboardTracking(False)
            control.setToolTip(tip)
            control.setMinimumWidth(85)
            self.controls[key] = control
            self.form.addRow(title, control)
            control.valueChanged.connect(self.changed)
        self.set_value(value)

    def value(self):
        return RoiAssistance(magnetic_guidance=self.guidance.currentData(), **{key: c.value() * (100 if key == "maximum_area_mm2" else 1) for key, c in self.controls.items()})

    def set_value(self, value):
        self.guidance.blockSignals(True)
        self.guidance.setCurrentIndex(self.guidance.findData(value.magnetic_guidance))
        self.guidance.blockSignals(False)
        for key, control in self.controls.items():
            control.blockSignals(True)
            control.setValue(getattr(value, key) / (100 if key == "maximum_area_mm2" else 1))
            control.blockSignals(False)

    def set_mode(self, kind):
        self.form.setRowVisible(self.guidance, kind in ("all", "magnetic"))
        for key, control in self.controls.items():
            magnetic = key in ("edge_attraction", "smoothing_mm", "search_margin_mm")
            self.form.setRowVisible(control, kind == "all" or magnetic == (kind == "magnetic"))
