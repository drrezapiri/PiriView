"""Immutable TRAIN structure; local coherence checks, never execution planning."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any, TYPE_CHECKING

from .common import (
    ContractError, MAX_JSON_BYTES, canonical_json, issue, record_identifier, require_keys,
    require_object, required_text, strict_json_loads,
)
from .pipeline_io import PipelinePortSpec, validate_pipeline_port_compatibility
from .stage import PipelineStageSpec

if TYPE_CHECKING:
    from .pipeline_validation import PipelineValidationResult


@dataclass(frozen=True)
class PipelineConnectionSpec:
    """Output-to-input relation, identified by its four endpoint IDs.

    Separate fields avoid parsing ambiguity when identifiers contain dots. Exact
    parallel connections have no distinct meaning here; retargeting replaces the
    relation. A separate connection ID is deferred until editing requires one.
    """

    source_stage_id: str
    source_port_id: str
    target_stage_id: str
    target_port_id: str

    def __post_init__(self) -> None:
        for name, value in self.to_dict().items():
            record_identifier(value, f"/{name}")

    def to_dict(self) -> dict[str, str]:
        return {
            "source_stage_id": self.source_stage_id, "source_port_id": self.source_port_id,
            "target_stage_id": self.target_stage_id, "target_port_id": self.target_port_id,
        }

    @classmethod
    def from_dict(cls, payload: Any, *, pointer: str = "") -> "PipelineConnectionSpec":
        payload = require_object(payload, pointer)
        require_keys(payload, required={
            "source_stage_id", "source_port_id", "target_stage_id", "target_port_id",
        }, pointer=pointer)
        for name in ("source_stage_id", "source_port_id", "target_stage_id", "target_port_id"):
            record_identifier(payload[name], f"{pointer}/{name}")
        return cls(**payload)


def _port(stage: PipelineStageSpec, port_id: str, direction: str, pointer: str) -> PipelinePortSpec:
    for port in getattr(stage, direction):
        if port.port_id == port_id:
            return port
    other = "inputs" if direction == "outputs" else "outputs"
    if any(port.port_id == port_id for port in getattr(stage, other)):
        raise issue("wrong_port_direction", pointer, f"Expected a stage {direction} endpoint.")
    raise issue("unknown_port", pointer, f"Stage {stage.stage_id} has no {direction} endpoint {port_id}.")


@dataclass(frozen=True)
class PipelineSpec:
    """An immutable draft; validate explicitly to check DAG structure.

    Stage/connection tuples have deterministic declaration order, not runtime order.
    Local checks reject duplicate IDs/relations, missing/wrong-direction endpoints,
    incompatible pairs and a second producer for a single-artifact input. Collection
    fan-in is representable but no aggregation semantics are implied. validate()
    reports cycles as errors and incomplete inputs as warnings. No runtime
    readiness or scheduling is inferred; invalid cyclic drafts remain repairable.
    """

    pipeline_id: str
    display_name: str
    stages: tuple[PipelineStageSpec, ...] = ()
    connections: tuple[PipelineConnectionSpec, ...] = ()

    def __post_init__(self) -> None:
        record_identifier(self.pipeline_id, "/pipeline_id")
        required_text(self.display_name, "/display_name", maximum=256)
        if self.display_name != self.display_name.strip() or not self.display_name.strip():
            raise issue("invalid_text", "/display_name", "Pipeline name must not have surrounding whitespace.")
        for name in ("stages", "connections"):
            if type(getattr(self, name)) is not tuple:
                raise issue("invalid_type", f"/{name}", "Expected an immutable tuple.")
        stages = {}
        for index, stage in enumerate(self.stages):
            if type(stage) is not PipelineStageSpec:
                raise issue("invalid_type", f"/stages/{index}", "Expected a typed PipelineStageSpec.")
            if stage.stage_id in stages:
                raise issue("duplicate_stage_id", f"/stages/{index}/stage_id", "Stage IDs must be unique within a pipeline.")
            stages[stage.stage_id] = stage
        connections: set[PipelineConnectionSpec] = set()
        targets: set[tuple[str, str]] = set()
        for index, connection in enumerate(self.connections):
            pointer = f"/connections/{index}"
            if type(connection) is not PipelineConnectionSpec:
                raise issue("invalid_type", pointer, "Expected a typed PipelineConnectionSpec.")
            if connection in connections:
                raise issue("duplicate_connection", pointer, "An exact endpoint connection already exists.")
            for name in ("source_stage_id", "target_stage_id"):
                if getattr(connection, name) not in stages:
                    raise issue("unknown_stage", f"{pointer}/{name}", "Connection references an unknown stage.")
            output = _port(stages[connection.source_stage_id], connection.source_port_id,
                           "outputs", f"{pointer}/source_port_id")
            input = _port(stages[connection.target_stage_id], connection.target_port_id,
                          "inputs", f"{pointer}/target_port_id")
            try:
                validate_pipeline_port_compatibility(output, input)
            except ContractError as error:
                raise ContractError(*(replace(problem, pointer=f"{pointer}/target_port_id")
                                      for problem in error.issues)) from error
            target = (connection.target_stage_id, connection.target_port_id)
            if target in targets and not input.multiple:
                raise issue("multiple_sources", f"{pointer}/target_port_id", "A single-artifact input cannot have multiple producers.")
            connections.add(connection)
            targets.add(target)

    def get_stage(self, stage_id: str) -> PipelineStageSpec:
        record_identifier(stage_id, "/stage_id")
        for stage in self.stages:
            if stage.stage_id == stage_id:
                return stage
        raise issue("unknown_stage", "/stage_id", "Pipeline has no stage with this ID.")

    def add_stage(self, stage: PipelineStageSpec) -> "PipelineSpec":
        return replace(self, stages=(*self.stages, stage))

    def remove_stage(self, stage_id: str) -> "PipelineSpec":
        """Return a new draft without this stage or any incident connections."""
        self.get_stage(stage_id)
        return replace(self,
            stages=tuple(stage for stage in self.stages if stage.stage_id != stage_id),
            connections=tuple(c for c in self.connections
                              if c.source_stage_id != stage_id and c.target_stage_id != stage_id))

    def connect(self, connection: PipelineConnectionSpec) -> "PipelineSpec":
        return replace(self, connections=(*self.connections, connection))

    def disconnect(self, connection: PipelineConnectionSpec) -> "PipelineSpec":
        if type(connection) is not PipelineConnectionSpec:
            raise issue("invalid_type", "/connection", "Expected a typed PipelineConnectionSpec.")
        if connection not in self.connections:
            raise issue("unknown_connection", "/connection", "Pipeline has no such endpoint connection.")
        return replace(self, connections=tuple(c for c in self.connections if c != connection))

    def to_dict(self) -> dict[str, Any]:
        """Internal nested schema 1, not an AI Pipeline Package/project format."""
        return {
            "schema_version": 1, "pipeline_id": self.pipeline_id, "display_name": self.display_name,
            "stages": [stage.to_dict() for stage in self.stages],
            "connections": [connection.to_dict() for connection in self.connections],
        }

    def validate(self) -> "PipelineValidationResult":
        """Return domain diagnostics, without certifying execution readiness."""
        return self._structural_validation

    @cached_property
    def _structural_validation(self) -> "PipelineValidationResult":
        # All nested contracts are immutable. Replacement/decoding creates a new
        # object and validates anew; runtime/file readiness is never cached here.
        from .pipeline_validation import validate_pipeline
        return validate_pipeline(self)

    def to_json(self) -> bytes:
        """Canonical UTF-8 schema-1 bytes; declaration order is not execution order."""
        data = canonical_json(self)
        if len(data) > MAX_JSON_BYTES:
            raise issue("json_too_large", "", f"JSON exceeds {MAX_JSON_BYTES} bytes.")
        return data

    @classmethod
    def from_json(cls, data: str | bytes) -> "PipelineSpec":
        """Strict JSON loading (duplicate keys/size/depth/finite values included)."""
        return cls.from_dict(strict_json_loads(data))

    @classmethod
    def from_dict(cls, payload: Any) -> "PipelineSpec":
        payload = require_object(payload)
        require_keys(payload, required={"schema_version", "pipeline_id", "display_name", "stages", "connections"})
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise issue("unsupported_schema", "/schema_version", "Expected TRAIN pipeline schema 1.")
        for name in ("stages", "connections"):
            if type(payload[name]) is not list:
                raise issue("invalid_type", f"/{name}", "Expected a JSON array.")
        stages = []
        for index, stage in enumerate(payload["stages"]):
            try:
                stages.append(PipelineStageSpec.from_dict(stage))
            except ContractError as error:
                raise ContractError(*(replace(problem, pointer=f"/stages/{index}{problem.pointer}")
                                      for problem in error.issues)) from error
        return cls(payload["pipeline_id"], payload["display_name"], tuple(stages),
            tuple(PipelineConnectionSpec.from_dict(c, pointer=f"/connections/{i}")
                  for i, c in enumerate(payload["connections"])))
