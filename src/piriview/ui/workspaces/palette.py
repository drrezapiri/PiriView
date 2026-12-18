"""Bridge trusted workspace content into the existing exclusive palette stack."""
from PySide6.QtCore import QObject


class WorkspaceToolsPalette(QObject):
    """Remember window-local palette choices without owning case/project state."""

    key = "workspace"

    def __init__(self, manager, palettes, visibility_toggle, parent=None):
        super().__init__(parent)
        self.manager = manager
        self.palettes = palettes
        self.visibility_toggle = visibility_toggle
        self._previous_id = None
        self._previous_has_tools = False
        self._selected_on_return: dict[str, bool] = {}
        palettes.add_contextual_palette(self.key, "Workspace Tools", manager.context_area)
        manager.changed.connect(self._activate)
        palettes.stack.currentChanged.connect(self._palette_changed)
        self._activate(manager.active_id)

    def _palette_changed(self):
        self.manager.palette_changed(self.palettes.current_key())

    def _activate(self, workspace_id):
        if self._previous_has_tools:
            self._selected_on_return[self._previous_id] = self.palettes.current_key() == self.key
        # Restore the palette that was visible before opening contextual tools.
        # The same container then receives the newly active workspace's page.
        self.palettes.set_contextual_palette_available(self.key, False)
        available = self.manager.tools_available
        self.manager.context_area.setVisible(available)
        self.palettes.set_contextual_palette_available(self.key, available)
        first_visit = workspace_id not in self._selected_on_return
        if (available and self._selected_on_return.get(workspace_id, True)
                and self.palettes.current_key() not in ("batch", "assignment")):
            self.palettes.select(self.key)
            if first_visit:
                self.visibility_toggle.setChecked(True)
        self._previous_id = workspace_id
        self._previous_has_tools = available
        self._palette_changed()
