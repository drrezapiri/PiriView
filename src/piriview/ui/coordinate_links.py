"""Explicit series-pair selection; all eligibility and mutations use the controller."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QLabel, QMessageBox, QPushButton, QVBoxLayout)

from piriview.app.coordinate_links import CoordinateLinkOption


class CoordinateLinksDialog(QDialog):
    link_requested = Signal(object, bool)

    def __init__(self, options: tuple[CoordinateLinkOption, ...], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Series coordinate link")
        layout = QVBoxLayout(self)
        self.source_label = QLabel()
        self.source_label.setTextFormat(Qt.TextFormat.PlainText)
        self.source_label.setWordWrap(True)
        layout.addWidget(self.source_label)
        layout.addWidget(QLabel("Link with:"))
        self.target_combo = QComboBox()
        self.target_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target_combo.setMinimumContentsLength(28)
        self.target_combo.currentIndexChanged.connect(self._selection_changed)
        layout.addWidget(self.target_combo)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        explanation = QLabel(
            "This uses the two series' existing patient coordinates for scrolling, crosshair and locator planes. "
            "It does not register images or correct misalignment. The link applies "
            "only to this pair until another folder is opened or PiriView closes."
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.confirm_box = QCheckBox("These series are already aligned\nin patient coordinates")
        self.confirm_box.toggled.connect(self._update_buttons)
        layout.addWidget(self.confirm_box)
        hint = QLabel("For scrolling, include both views in Sync. Crosshair and Locator planes use linked visible views independently.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.link_button = QPushButton("Link coordinates")
        self.remove_button = QPushButton("Remove link")
        buttons.addButton(self.link_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.remove_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.link_button.clicked.connect(lambda: self.link_requested.emit(self.target_combo.currentData(), True))
        self.remove_button.clicked.connect(lambda: self.link_requested.emit(self.target_combo.currentData(), False))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.set_options(options)
        available = self.screen().availableGeometry()
        self.resize(min(570, int(available.width() * .9)), self.sizeHint().height())

    def set_options(self, options: tuple[CoordinateLinkOption, ...]):
        previous = self.target_combo.currentData()
        self.target_combo.blockSignals(True)
        self.target_combo.clear()
        for option in options:
            self.target_combo.addItem(option.target_label, option)
        if previous is not None:
            for index, option in enumerate(options):
                if option.target_cell_id == previous.target_cell_id:
                    self.target_combo.setCurrentIndex(index)
                    break
        self.target_combo.blockSignals(False)
        self.source_label.setText(options[0].source_label if options else "Select two different series in visible views.")
        self._selection_changed()

    def _selection_changed(self):
        option = self.target_combo.currentData()
        self.status_label.setText(option.status.description if option else "No pair available.")
        self.confirm_box.setChecked(False)
        self._update_buttons()

    def _update_buttons(self):
        option = self.target_combo.currentData()
        available = option is not None and option.status.available and not option.status.linked
        self.confirm_box.setEnabled(available)
        self.link_button.setEnabled(available and self.confirm_box.isChecked())
        self.remove_button.setEnabled(option is not None and option.status.linked)


def show_coordinate_links(controller, source_cell_id: int, parent):
    dialog = CoordinateLinksDialog(controller.coordinate_link_options(source_cell_id), parent)

    def apply(option, enabled):
        if option is None:
            return
        try:
            controller.set_series_coordinate_link(option, enabled)
        except ValueError as error:
            QMessageBox.warning(dialog, "Series coordinate link", str(error))
        dialog.set_options(controller.coordinate_link_options(source_cell_id))

    dialog.link_requested.connect(apply)
    dialog.exec()
    dialog.deleteLater()
