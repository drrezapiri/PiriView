"""Immutable records exposed by the local AI registry service."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from piriview.ai.contracts import ModelPackage, PackageDraft


class InstallationState(str, Enum):
    """Filesystem/database lifecycle of one managed installation."""

    DRAFT = "draft"
    INSTALLING = "installing"
    INSTALLED = "installed"
    MISSING = "missing"
    REMOVING = "removing"
    RECOVERY_REQUIRED = "recovery_required"


class IntegrityState(str, Enum):
    """Last verified relationship between a manifest and managed artifacts."""

    UNCHECKED = "unchecked"
    VERIFIED = "verified"
    CHANGED = "changed"
    MISSING_ARTIFACT = "missing_artifact"


class RuntimeState(str, Enum):
    """Runtime readiness is intentionally independent of importability."""

    UNCONFIGURED = "unconfigured"
    UNSUPPORTED = "unsupported"
    UNVERIFIED = "unverified"
    READY = "ready"


@dataclass(frozen=True)
class RegistryProblem:
    code: str
    message: str
    path: str | None = None


@dataclass(frozen=True)
class ArtifactInspection:
    artifact_id: str
    relative_path: str
    role: str
    size_bytes: int
    sha256: str
    source_relative_path: str | None = None


@dataclass(frozen=True)
class ImportInspection:
    """Read-only preview returned before an installation is committed."""

    source_root: Path
    manifest_path: Path
    record: ModelPackage | PackageDraft | None
    package_sha256: str | None
    source_manifest_sha256: str | None
    artifacts: tuple[ArtifactInspection, ...]
    required_bytes: int
    problems: tuple[RegistryProblem, ...]
    warnings: tuple[RegistryProblem, ...]
    ignored_top_level_entries: tuple[str, ...]

    @property
    def installable(self) -> bool:
        return isinstance(self.record, ModelPackage) and not self.problems

    @property
    def cataloguable(self) -> bool:
        return self.record is not None and not self.problems

    @property
    def package_id(self) -> str | None:
        return None if self.record is None else self.record.package_id

    @property
    def model_version(self) -> str | None:
        return None if self.record is None else self.record.model_version


@dataclass(frozen=True)
class RegistryEntry:
    install_id: str
    package_id: str
    model_version: str
    package_sha256: str
    display_name: str
    managed_path: Path
    source_path: str | None
    state: InstallationState
    integrity: IntegrityState
    runtime: RuntimeState
    enabled: bool
    installed_at: str
    updated_at: str
    total_bytes: int

    @property
    def usable_by_runtime(self) -> bool:
        return (
            self.enabled
            and self.state is InstallationState.INSTALLED
            and self.integrity is IntegrityState.VERIFIED
            and self.runtime is RuntimeState.READY
        )


@dataclass(frozen=True)
class RegistryChange:
    kind: str
    install_id: str | None


@dataclass(frozen=True)
class RecoveryAction:
    operation_id: str
    action: str
    detail: str


class RegistryError(RuntimeError):
    """Stable failure raised by local-registry operations."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
