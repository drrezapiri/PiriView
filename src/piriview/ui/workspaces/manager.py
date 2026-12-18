"""Window-local activation and contextual UI, independent of case ownership."""
import logging

from PySide6.QtCore import QObject, QSignalBlocker, Signal
from PySide6.QtWidgets import QStackedWidget, QWidget

from .base import ViewerWorkspace, WorkspaceContext, WorkspaceRegistry


_LOG = logging.getLogger(__name__)


class WorkspaceManager(QObject):
    changed = Signal(str)
    failed = Signal(str)

    def __init__(self, registry: WorkspaceRegistry, selector, context: WorkspaceContext, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.selector = selector
        self.context = context
        self.context_area = QStackedWidget()
        self.context_area.setObjectName("workspaceContext")
        self._empty = QWidget()
        self.context_area.addWidget(self._empty)
        self._instances: dict[str, tuple[ViewerWorkspace, QWidget | None]] = {}
        self.active_id = ""
        self._switching = False
        for definition in registry.definitions():
            selector.addItem(definition.display_name, definition.workspace_id)
        self.switch("standard")
        selector.currentIndexChanged.connect(self._selected)

    def shutdown(self):
        for workspace,_ in self._instances.values():
            close=getattr(workspace,'shutdown',None)
            if close is not None:close()

    def palette_changed(self,key):
        current=self._instances.get(self.active_id)
        callback=getattr(current[0],'palette_changed',None) if current else None
        if callback is not None:callback(key)

    @property
    def tools_available(self) -> bool:
        """Whether the active workspace supplied meaningful contextual content."""
        return self.active_id in self._instances and self._instances[self.active_id][1] is not None

    def _selected(self, index):
        self.switch(self.selector.itemData(index))

    def _sync_selector(self):
        with QSignalBlocker(self.selector):
            self.selector.setCurrentIndex(self.selector.findData(self.active_id))

    def switch(self, workspace_id: str, *, refresh=False) -> bool:
        if self._switching:
            return False
        self._switching = True
        try:
            return self._switch(workspace_id, refresh=refresh)
        finally:
            self._switching = False

    def _switch(self, workspace_id: str, *, refresh=False) -> bool:
        if workspace_id == self.active_id and not refresh:
            self._sync_selector()
            return True
        target = None
        tools = None
        created = workspace_id not in self._instances
        previous = self._instances.get(self.active_id)
        previous_deactivated = False
        try:
            definition = self.registry.get(workspace_id)
            if self.context.validate_transition is not None:
                self.context.validate_transition(self.active_id, workspace_id)
            if created:
                target = definition.factory()
                # Dispose even partially constructed controls when optional UI fails.
                staging = QWidget(self.context_area)
                try:
                    tools = target.create_tools(self.context, staging)
                    if tools is not None:
                        self.context_area.addWidget(tools)
                finally:
                    staging.deleteLater()
            else:
                target, tools = self._instances[workspace_id]
            if previous is not None:
                previous[0].deactivate()
                previous_deactivated = True
            target.activate()
        except Exception as error:
            _LOG.exception("Workspace activation failed: %s", workspace_id)
            if target is not None:
                try:
                    target.deactivate()
                except Exception:
                    _LOG.exception("Workspace cleanup failed: %s", workspace_id)
            if created and tools is not None:
                self.context_area.removeWidget(tools)
                tools.deleteLater()
            if previous_deactivated:
                try:
                    previous[0].activate()
                except Exception:
                    _LOG.exception("Could not reactivate previous workspace")
            self._sync_selector()
            self.failed.emit(f"Could not activate workspace {workspace_id}: {error}")
            return False
        self._instances[workspace_id] = (target, tools)
        self.active_id = workspace_id
        self.context_area.setCurrentWidget(tools if tools is not None else self._empty)
        self.context_area.setVisible(tools is not None)
        self._sync_selector()
        self.changed.emit(workspace_id)
        return True
