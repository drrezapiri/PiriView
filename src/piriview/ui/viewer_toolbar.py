"""Grouped view intentions and anchored settings; no medical or navigation state."""
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QPushButton, QToolButton, QVBoxLayout, QWidget
from piriview.core.workspace import CollageLayout
from piriview.ui.attached_panel import AttachedPanel
from piriview.ui.choice_buttons import ChoiceButtons
from piriview.ui.flow_layout import FlowLayout
from piriview.ui.icons import set_button_icon
from piriview.ui.palettes import ViewDisplayControls, FusionPalette
from piriview.ui.slab_controls import SlabControls
from piriview.ui.sync_controls import SyncControls
from piriview.ui.view_controls import ViewControls


class ViewerToolbar(QWidget):
    def __init__(self, cell_count, parent=None):
        super().__init__(parent)
        self.flow = FlowLayout(self, margin=5, spacing=6)
        self.workspace_selector = QComboBox()
        self.workspace_selector.setObjectName("activeWorkspace")
        self.workspace_selector.setAccessibleName("Active workspace")
        self.workspace_selector.setToolTip("Choose the active Viewer workspace without reloading images")
        self.workspace_selector.setMinimumHeight(30)
        self.flow.addWidget(self.workspace_selector)
        self.view_controls = ViewControls()
        self.flow.addWidget(self.view_controls)
        self.wl_tool_button = self.button("Window / Level", "window", True)
        self.display_button = self.button("Display settings", "preferences")
        self.group(self.wl_tool_button, self.display_button)
        self.layout_buttons = ChoiceButtons([(m.value, m, icon, None) for m, icon in zip(CollageLayout,
                             ("layout_single", "layout_pair", "layout_three", "view", "layout_four"))])
        self.layout_buttons.setCurrentIndex(self.layout_buttons.findData(CollageLayout.GRID))
        self.group(self.layout_buttons)
        self.orientation_buttons = ChoiceButtons([(title, key, key, short) for title, key, short in
            (("Axial", "axial", "Ax"), ("Coronal", "coronal", "Cor"), ("Sagittal", "sagittal", "Sag"))])
        self.slab_button = self.button("Slab settings", "slab")
        self.group(self.orientation_buttons, self.slab_button)
        self.scroll_sync_controls = SyncControls(cell_count)
        self.sync_settings_button = self.button("Sync settings", "down")
        self.crosshair_tool_button = self.button("Crosshair", "crosshair", True)
        self.crosshair_settings_button = self.button("Crosshair settings", "down")
        self.locator_button = self.button("Locator planes", "locator", True)
        self.oblique_button = self.button("Oblique MPR…", "oblique", True)
        self.group(self.scroll_sync_controls.toggle, self.sync_settings_button, self.crosshair_tool_button,
                   self.crosshair_settings_button, self.locator_button, self.oblique_button)
        self.fusion_button = self.button("Fusion settings", "fusion")
        self.fusion_button.setProperty("fusion", True)
        self.mask_volume_button = self.button('Mask Volume', 'segment')
        self.mask_volume_button.setToolTip('Create or export a masked volume using selected segmentation labels.')
        self.mask_volume_button.setAccessibleName('Mask Volume')
        self.group(self.fusion_button, self.mask_volume_button)
        self.palettes_button = self.button("Show / hide tool palettes", "panel", True)
        self.palettes_button.setChecked(True)
        self.group(self.palettes_button)
        self.display = ViewDisplayControls()
        self.slab_controls = SlabControls()
        self.fusion = FusionPalette()
        crosshair = QWidget()
        crosshair_layout = QVBoxLayout(crosshair)
        self.crosshair_clear_button = QPushButton("Clear crosshair")
        set_button_icon(self.crosshair_clear_button, "clear")
        crosshair_layout.addWidget(self.crosshair_clear_button)
        self.panels = {key: AttachedPanel(title, content, anchor, self) for key, title, content, anchor in (
            ("display", "Display", self.display, self.display_button),
            ("slab", "Slab", self.slab_controls, self.slab_button),
            ("sync", "Sync", self.scroll_sync_controls, self.sync_settings_button),
            ("crosshair", "Crosshair", crosshair, self.crosshair_settings_button),
            ("fusion", "Fusion", self.fusion, self.fusion_button))}
        for panel in self.panels.values():
            panel.opening.connect(lambda current=panel: self.close_panels_except(current))

    def close_panels_except(self, current):
        for panel in self.panels.values():
            if panel is not current:
                panel.hide()

    @staticmethod
    def button(title, icon, checkable=False):
        button = QToolButton()
        button.setText(title)
        button.setCheckable(checkable)
        button.setMinimumSize(30, 30)
        set_button_icon(button, icon, icon_only=True)
        return button

    def group(self, *widgets):
        group = QFrame()
        group.setObjectName("toolbarGroup")
        row = QHBoxLayout(group)
        row.setContentsMargins(1, 1, 1, 1)
        row.setSpacing(0)
        for widget in widgets:
            row.addWidget(widget)
        self.flow.addWidget(group)

    def close_panels(self):
        for panel in self.panels.values():
            panel.hide()

    def set_target(self, cell_id):
        for panel in self.panels.values():
            panel.set_target(cell_id)

    def open_panel(self, key):
        self.close_panels()
        self.panels[key].open()
