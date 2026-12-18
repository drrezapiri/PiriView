from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class ViewerEvent:
    """Small UI-independent notification emitted by application controllers."""

    topic: str
    cell_id: Optional[int] = None
    payload: Mapping[str, Any] | None = None


class WorkspaceChangeCancelled(ValueError):
    """A reviewed navigation/import was cancelled without changing live owners."""
