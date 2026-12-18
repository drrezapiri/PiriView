"""PET controls display Nav2 state and emit intentions for the presented cell."""

from piriview.ui.icons import set_button_icon
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from piriview.core.display import PetColormap, PetDisplay


class PetControls(QWidget):
    range_changed = Signal(int, float, float)
    colormap_changed = Signal(int, object)
    reset_requested = Signal(int)

    def __init__(self, parent=None, *, title="PET display", empty_text="Select a PET viewport.", target_name="PET"):
        super().__init__(parent)
        self._cell_id: int | None = None  # address of the form being displayed
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._empty_text = empty_text
        self._target_name = target_name
        layout.addWidget(QLabel(title))
        self.units_label = QLabel()
        self.units_label.setTextFormat(Qt.TextFormat.PlainText)
        self.units_label.setWordWrap(True)
        self.units_label.setMaximumWidth(220)
        layout.addWidget(self.units_label)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.minimum_edit, self.maximum_edit = QLineEdit(), QLineEdit()
        for edit in (self.minimum_edit, self.maximum_edit):
            edit.setPlaceholderText("Source value")
            edit.setToolTip("Enter a number using a decimal point; scientific notation is supported.")
            edit.returnPressed.connect(self._apply_range)
        form.addRow("Min", self.minimum_edit)
        form.addRow("Max", self.maximum_edit)
        layout.addLayout(form)
        buttons = QVBoxLayout()
        self.apply_button = QPushButton("Apply")
        self.apply_button.setToolTip(f"Apply this cell's {target_name} display range")
        set_button_icon(self.apply_button, "check")
        self.apply_button.clicked.connect(self._apply_range)
        self.reset_button = QPushButton("Reset")
        set_button_icon(self.reset_button, "reset")
        self.reset_button.setToolTip("Restore the automatic range for this volume; keep its colormap.")
        self.reset_button.clicked.connect(self._reset)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.reset_button)
        layout.addLayout(buttons)
        self.colormap_combo = QComboBox()
        self.colormap_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.colormap_combo.setMinimumContentsLength(6)
        for colormap in PetColormap:
            self.colormap_combo.addItem(colormap.value, colormap)
        self.colormap_combo.currentIndexChanged.connect(self._colormap_changed)
        layout.addWidget(QLabel("Colormap"))
        layout.addWidget(self.colormap_combo)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setMaximumWidth(220)
        layout.addWidget(self.error_label)
        layout.addStretch(1)
        self.set_state(None, None, "")

    def set_state(self, cell_id: int | None, display: PetDisplay | None, units: str) -> None:
        self._cell_id = cell_id if display is not None else None
        self.setEnabled(self._cell_id is not None)
        self.minimum_edit.setText(str(display.minimum) if display else "")
        self.maximum_edit.setText(str(display.maximum) if display else "")
        self.units_label.setText(f"Source units: {units}" if display else self._empty_text)
        self.colormap_combo.blockSignals(True)
        self.colormap_combo.setCurrentIndex(self.colormap_combo.findData(display.colormap) if display else 0)
        self.colormap_combo.blockSignals(False)
        self.error_label.clear()
        self.error_label.hide()

    def _apply_range(self) -> None:
        if self._cell_id is None:
            return
        try:
            display = PetDisplay(float(self.minimum_edit.text()), float(self.maximum_edit.text()))
        except (TypeError, ValueError, OverflowError):
            self.error_label.setText("Enter finite numbers with Max greater than Min.")
            self.error_label.show()
            return
        self.error_label.clear()
        self.range_changed.emit(self._cell_id, display.minimum, display.maximum)

    def _colormap_changed(self, index: int) -> None:
        if self._cell_id is not None and index >= 0:
            self.colormap_changed.emit(self._cell_id, self.colormap_combo.itemData(index))

    def _reset(self) -> None:
        if self._cell_id is not None:
            self.reset_requested.emit(self._cell_id)
