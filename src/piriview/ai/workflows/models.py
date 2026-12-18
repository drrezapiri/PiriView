"""Immutable read models for configured AI workflows."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from piriview.ai.contracts import PortKind


@dataclass(frozen=True)
class SelectedInput:
    """Typed description of the selected viewer data; never owns its pixels."""

    description: str
    kind: PortKind | None
    spatial_dimensions: int | None
    quantity: str | None = None
    unit: str | None = None
    geometry_reviewed: bool = False


@dataclass(frozen=True)
class WorkflowCompatibility:
    status: str
    message: str

    @property
    def compatible(self) -> bool:
        return self.status == "compatible"


@dataclass(frozen=True)
class WorkflowEntry:
    workflow_id: str
    revision: int
    parent_revision: int | None
    display_name: str
    sha256: str
    path: Path
    package_versions: tuple[str, ...]


@dataclass(frozen=True)
class WorkflowChange:
    kind: str
    workflow_id: str
    revision: int


class WorkflowError(RuntimeError):
    """Stable failure raised by local workflow operations."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
