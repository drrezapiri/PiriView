"""Dependency-inversion ports for future AI runtimes and persistence."""

from __future__ import annotations

from typing import Iterable, Protocol, runtime_checkable

from .run import RunRequest, RunResult, RuntimeDescriptor


@runtime_checkable
class RuntimeAdapter(Protocol):
    """An execution backend; AI-01 defines the boundary but runs no models."""

    @property
    def adapter_id(self) -> str: ...

    def probe(self) -> RuntimeDescriptor: ...

    def validate(self, request: RunRequest) -> tuple[str, ...]: ...

    def run(self, request: RunRequest) -> RunResult: ...


@runtime_checkable
class RecordRepository(Protocol):
    """Future storage boundary; concrete stores remain out of scope."""

    def put(self, kind: str, record_id: str, canonical_bytes: bytes) -> None: ...

    def get(self, kind: str, record_id: str) -> bytes | None: ...

    def list_ids(self, kind: str) -> Iterable[str]: ...
