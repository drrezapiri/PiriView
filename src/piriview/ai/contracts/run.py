"""Immutable execution requests, runtime identity and result descriptors."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from piriview.core.provenance import Attribution

from .common import (
    base_record, digest, envelope, freeze_json, issue, record_identifier,
    require_keys, require_object, required_text, thaw_json, token, utc_timestamp,
    uuid_text,
)
from .dataset import attribution_to_dict, parse_attribution


@dataclass(frozen=True)
class RuntimeDescriptor:
    adapter_id: str
    adapter_version: str
    framework: str
    framework_version: str
    device: str
    profile_id: str
    fingerprint_sha256: str
    probed_at: str

    @classmethod
    def from_dict(cls, payload: Any, pointer: str = "/runtime") -> "RuntimeDescriptor":
        payload = require_object(payload, pointer)
        required = {"adapter_id", "adapter_version", "framework", "framework_version", "device", "profile_id", "fingerprint_sha256", "probed_at"}
        require_keys(payload, required=required, pointer=pointer)
        return cls(
            record_identifier(payload["adapter_id"], pointer + "/adapter_id"),
            required_text(payload["adapter_version"], pointer + "/adapter_version"),
            required_text(payload["framework"], pointer + "/framework"),
            required_text(payload["framework_version"], pointer + "/framework_version"),
            required_text(payload["device"], pointer + "/device"),
            # Runtime profiles use the authentication owner's opaque ID (local:…).
            # Preserve it exactly; package/adapter identifier rules do not apply.
            required_text(payload["profile_id"], pointer + "/profile_id", maximum=256),
            digest(payload["fingerprint_sha256"], pointer + "/fingerprint_sha256"),
            utc_timestamp(payload["probed_at"], pointer + "/probed_at"),
        )

    def to_dict(self) -> dict[str, str]:
        return {
            "adapter_id": self.adapter_id, "adapter_version": self.adapter_version,
            "framework": self.framework, "framework_version": self.framework_version,
            "device": self.device, "profile_id": self.profile_id,
            "fingerprint_sha256": self.fingerprint_sha256, "probed_at": self.probed_at,
        }


@dataclass(frozen=True)
class SessionBinding:
    session_id: str
    workspace_id: str
    project_id: str | None
    owner_revisions: Mapping[str, int]

    @classmethod
    def from_dict(cls, payload: Any, pointer: str = "/session") -> "SessionBinding":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"session_id", "workspace_id", "project_id", "owner_revisions"}, pointer=pointer)
        revisions = require_object(payload["owner_revisions"], pointer + "/owner_revisions")
        parsed = {}
        for key, value in revisions.items():
            owner = record_identifier(key, pointer + "/owner_revisions")
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise issue("invalid_revision", f"{pointer}/owner_revisions/{key}", "Owner revisions must be non-negative integers.")
            parsed[owner] = value
        return cls(
            uuid_text(payload["session_id"], pointer + "/session_id"),
            uuid_text(payload["workspace_id"], pointer + "/workspace_id"),
            None if payload["project_id"] is None else required_text(payload["project_id"], pointer + "/project_id"),
            MappingProxyType(parsed),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id, "workspace_id": self.workspace_id,
            "project_id": self.project_id, "owner_revisions": dict(self.owner_revisions),
        }


@dataclass(frozen=True)
class InputBinding:
    port: str
    source_id: str
    content_sha256: str
    geometry_sha256: str | None
    quantity: str | None
    unit: str | None
    coverage: str | None

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "InputBinding":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"port", "source_id", "content_sha256", "geometry_sha256", "quantity", "unit", "coverage"}, pointer=pointer)
        optional = lambda name: None if payload[name] is None else required_text(payload[name], pointer + "/" + name)
        return cls(
            token(payload["port"], pointer + "/port"),
            required_text(payload["source_id"], pointer + "/source_id"),
            digest(payload["content_sha256"], pointer + "/content_sha256"),
            digest(payload["geometry_sha256"], pointer + "/geometry_sha256", optional=True),
            optional("quantity"), optional("unit"), optional("coverage"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "port": self.port, "source_id": self.source_id,
            "content_sha256": self.content_sha256, "geometry_sha256": self.geometry_sha256,
            "quantity": self.quantity, "unit": self.unit, "coverage": self.coverage,
        }


@dataclass(frozen=True)
class WorkflowReference:
    workflow_id: str
    revision: int
    sha256: str

    @classmethod
    def from_dict(cls, payload: Any, pointer: str = "/workflow") -> "WorkflowReference":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"workflow_id", "revision", "sha256"}, pointer=pointer)
        revision = payload["revision"]
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise issue("invalid_revision", pointer + "/revision", "Workflow revision must be positive.")
        return cls(record_identifier(payload["workflow_id"], pointer + "/workflow_id"), revision, digest(payload["sha256"], pointer + "/sha256"))

    def to_dict(self) -> dict[str, Any]:
        return {"workflow_id": self.workflow_id, "revision": self.revision, "sha256": self.sha256}


@dataclass(frozen=True)
class RunRequest:
    run_id: str
    submitted_at: str
    initiated_by: Attribution
    session: SessionBinding
    workflow: WorkflowReference
    package_digests: Mapping[str, str]
    runtime: RuntimeDescriptor
    inputs: tuple[InputBinding, ...]
    parameters: Mapping[str, Any]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "run_request"

    def __post_init__(self) -> None:
        ports = [item.port.casefold() for item in self.inputs]
        if not ports or len(ports) != len(set(ports)):
            raise issue("invalid_input_bindings", "/inputs", "Input bindings must be non-empty and unique by port.")
        if not self.package_digests:
            raise issue("missing_package_digests", "/package_digests", "Run requests require exact model package digests.")

    @classmethod
    def from_dict(cls, payload: Any) -> "RunRequest":
        payload = require_object(payload)
        features, ext = envelope(payload, cls.KIND, required={"run_id", "submitted_at", "initiated_by", "session", "workflow", "package_digests", "runtime", "inputs", "parameters"})
        packages = require_object(payload["package_digests"], "/package_digests")
        inputs = payload["inputs"]
        if not isinstance(inputs, list):
            raise issue("invalid_type", "/inputs", "Expected a JSON array.")
        return cls(
            uuid_text(payload["run_id"], "/run_id"), utc_timestamp(payload["submitted_at"], "/submitted_at"),
            parse_attribution(payload["initiated_by"], "/initiated_by"), SessionBinding.from_dict(payload["session"]),
            WorkflowReference.from_dict(payload["workflow"]),
            MappingProxyType({record_identifier(key, "/package_digests"): digest(value, f"/package_digests/{key}") for key, value in packages.items()}),
            RuntimeDescriptor.from_dict(payload["runtime"]),
            tuple(InputBinding.from_dict(item, f"/inputs/{index}") for index, item in enumerate(inputs)),
            freeze_json(require_object(payload["parameters"], "/parameters"), "/parameters"),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "run_id": self.run_id,
            "submitted_at": self.submitted_at, "initiated_by": attribution_to_dict(self.initiated_by),
            "session": self.session.to_dict(), "workflow": self.workflow.to_dict(),
            "package_digests": dict(self.package_digests), "runtime": self.runtime.to_dict(),
            "inputs": [item.to_dict() for item in self.inputs], "parameters": thaw_json(self.parameters),
        }


class RunStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class OutputDescriptor:
    port: str
    reference_id: str
    content_sha256: str
    geometry_sha256: str | None
    coverage: str | None
    transform_sha256: str | None

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "OutputDescriptor":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"port", "reference_id", "content_sha256", "geometry_sha256", "coverage", "transform_sha256"}, pointer=pointer)
        return cls(
            token(payload["port"], pointer + "/port"),
            required_text(payload["reference_id"], pointer + "/reference_id"),
            digest(payload["content_sha256"], pointer + "/content_sha256"),
            digest(payload["geometry_sha256"], pointer + "/geometry_sha256", optional=True),
            None if payload["coverage"] is None else required_text(payload["coverage"], pointer + "/coverage"),
            digest(payload["transform_sha256"], pointer + "/transform_sha256", optional=True),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "port": self.port, "reference_id": self.reference_id,
            "content_sha256": self.content_sha256, "geometry_sha256": self.geometry_sha256,
            "coverage": self.coverage, "transform_sha256": self.transform_sha256,
        }


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: RunStatus
    finished_at: str
    outputs: tuple[OutputDescriptor, ...]
    error_code: str | None
    message: str | None
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "run_result"

    def __post_init__(self) -> None:
        if self.status is RunStatus.SUCCEEDED and (not self.outputs or self.error_code is not None):
            raise issue("invalid_success_result", "", "Successful results require outputs and no error code.")
        if self.status is not RunStatus.SUCCEEDED and (self.outputs or self.error_code is None):
            raise issue("invalid_failure_result", "", "Failed or cancelled results require an error code and no outputs.")

    @classmethod
    def from_dict(cls, payload: Any) -> "RunResult":
        payload = require_object(payload)
        features, ext = envelope(payload, cls.KIND, required={"run_id", "status", "finished_at", "outputs", "error_code", "message"})
        outputs = payload["outputs"]
        if not isinstance(outputs, list):
            raise issue("invalid_type", "/outputs", "Expected a JSON array.")
        try:
            status = RunStatus(payload["status"])
        except (TypeError, ValueError) as error:
            raise issue("invalid_enum", "/status", "Expected succeeded, failed or cancelled.") from error
        return cls(
            uuid_text(payload["run_id"], "/run_id"), status,
            utc_timestamp(payload["finished_at"], "/finished_at"),
            tuple(OutputDescriptor.from_dict(item, f"/outputs/{index}") for index, item in enumerate(outputs)),
            None if payload["error_code"] is None else record_identifier(payload["error_code"], "/error_code"),
            None if payload["message"] is None else required_text(payload["message"], "/message", maximum=4096),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "run_id": self.run_id,
            "status": self.status.value, "finished_at": self.finished_at,
            "outputs": [item.to_dict() for item in self.outputs],
            "error_code": self.error_code, "message": self.message,
        }
