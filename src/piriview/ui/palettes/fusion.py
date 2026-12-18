"""Fusion palette presentation using the existing addressed display controls."""

from piriview.ui.icons import set_button_icon
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from piriview.ui.fusion_controls import FusionControls
from piriview.ui.pet_controls import PetControls


class FusionPalette(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.create_button = QPushButton("Create fused image…")
        set_button_icon(self.create_button, "fusion")
        layout.addWidget(self.create_button)
        self.empty_label = QLabel("No fused image selected")
        self.empty_label.setToolTip("Create a fused image or select one in a cell to adjust its layers")
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        self.controls_panel = QWidget()
        controls_layout = QVBoxLayout(self.controls_panel)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        self.pet_controls = PetControls(title="Overlay display",
            empty_text="Select a fused image.", target_name="overlay")
        controls_layout.addWidget(self.pet_controls)
        self.fusion_controls = FusionControls()
        controls_layout.addWidget(self.fusion_controls)
        self.ct_button = QPushButton("CT window / level…")
        set_button_icon(self.ct_button, "window")
        controls_layout.addWidget(self.ct_button)
        self.edit_alignment_button = QPushButton("Edit pair alignment…")
        set_button_icon(self.edit_alignment_button, "link")
        controls_layout.addWidget(self.edit_alignment_button)
        layout.addWidget(self.controls_panel)
        layout.addStretch(1)
        self.set_available(False)

    def set_available(self, available):
        self.controls_panel.setVisible(available)
        self.empty_label.setVisible(not available)
