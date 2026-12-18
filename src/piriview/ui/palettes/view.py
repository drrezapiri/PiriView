"""Compact display settings used by the toolbar's attached panel."""
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget
from piriview.ui.icons import set_button_icon
from piriview.ui.pet_controls import PetControls

VISIBLE_CT_PRESETS = ("Soft Tissue", "Lung", "Bone", "Liver", "Brain", "Stroke")


class ViewDisplayControls(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        ct_tools = QWidget()
        ct_layout = QVBoxLayout(ct_tools)
        ct_layout.setContentsMargins(0, 0, 0, 0)
        ct_layout.addWidget(QLabel("CT display preset"))
        self.wl_preset_combo = QComboBox()
        self.wl_preset_combo.addItems(["Default", *VISIBLE_CT_PRESETS, "Custom"])
        self.wl_preset_combo.setToolTip("Display values for the selected scalar image; source modality, values and units are unchanged")
        ct_layout.addWidget(self.wl_preset_combo)
        self.wl_reset_button = QPushButton("Reset W/L")
        set_button_icon(self.wl_reset_button, "reset")
        ct_layout.addWidget(self.wl_reset_button)
        ct_layout.addStretch(1)
        self.pet_controls = PetControls()
        self.display_controls = QStackedWidget()
        self.display_controls.addWidget(ct_tools)
        self.display_controls.addWidget(self.pet_controls)
        layout.addWidget(self.display_controls)
