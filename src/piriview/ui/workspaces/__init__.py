"""Trusted Viewer workspace composition root. Optional UI imports stay lazy."""
from .base import WorkspaceDefinition, WorkspaceRegistry
from .standard import StandardWorkspace


def _vascular_workspace():
    from piriview.ui.vascular.workspace import VascularWorkspace
    return VascularWorkspace()


def _lung_workspace():
    from .lung import LungPerfusionWorkspace
    return LungPerfusionWorkspace()


def builtin_workspaces() -> WorkspaceRegistry:
    registry = WorkspaceRegistry()
    registry.register(WorkspaceDefinition("standard", "Standard Viewer", StandardWorkspace))
    registry.register(WorkspaceDefinition("vascular", "Vascular", _vascular_workspace))
    registry.register(WorkspaceDefinition("lung", "Lung Perfusion", _lung_workspace))
    return registry
