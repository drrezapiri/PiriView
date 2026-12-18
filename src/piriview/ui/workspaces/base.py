"""Small trusted-workspace UI contract; medical state stays with the Viewer."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from PySide6.QtWidgets import QWidget


@dataclass(frozen=True)
class WorkspaceContext:
    """Existing Viewer intentions, never another image or navigation authority."""

    show_palette: Callable[[str], None]
    fit_view: Callable[[], None]
    controller: object | None = None
    viewports: tuple = ()
    save_case: Callable[[], bool] | None = None
    activate_annotation_tool: Callable[[], None] | None = None
    measurement_ui: Callable[[], object] | None = None
    lung_presentation: Callable[[bool], None] | None = None
    load_lung_fusion: Callable[[str], None] | None = None
    review_fusion_pair: Callable[[str, str], object] | None = None
    validate_transition: Callable[[str, str], None] | None = None
    current_lung_fusion: Callable[[], str | None] | None = None
    mask_lung_volumes: Callable[[], None] | None = None


class ViewerWorkspace(Protocol):
    """Instances retain only their own UI state for this window's lifetime.

    Tool creation must parent widgets to the supplied parent. Lifecycle hooks
    compose UI and may cancel unfinished gestures through the annotation owner;
    they must not load or replace medical/case state.
    """

    def create_tools(self, context: WorkspaceContext, parent: QWidget) -> QWidget | None: ...
    def activate(self) -> None: ...
    def deactivate(self) -> None: ...


@dataclass(frozen=True)
class WorkspaceDefinition:
    workspace_id: str
    display_name: str
    factory: Callable[[], ViewerWorkspace]


class WorkspaceRegistry:
    """Explicit, ordered built-ins. No filesystem scanning or external loading."""

    def __init__(self):
        self._definitions: dict[str, WorkspaceDefinition] = {}

    def register(self, definition: WorkspaceDefinition) -> None:
        if not definition.workspace_id or not definition.display_name or not callable(definition.factory):
            raise ValueError("Workspace identity, display name and factory are required")
        if definition.workspace_id in self._definitions:
            raise ValueError(f"Workspace already registered: {definition.workspace_id}")
        self._definitions[definition.workspace_id] = definition

    def definitions(self) -> tuple[WorkspaceDefinition, ...]:
        return tuple(self._definitions.values())

    def get(self, workspace_id: str) -> WorkspaceDefinition:
        return self._definitions[workspace_id]
