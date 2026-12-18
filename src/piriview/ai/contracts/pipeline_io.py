"""Static TRAIN endpoint types; no artifact contents, bindings or connections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import issue, record_identifier, require_keys, require_object, required_text


@dataclass(frozen=True)
class PipelineArtifactType:
    """Semantic kind, optionally constrained by an explicit representation schema.

    Identifiers are declarations, not class/plugin lookups or registered formats.
    For example, dataset and dataset.preprocessed are distinct kinds. schema_id can
    pin a versioned representation contract; None imposes no schema constraint on
    an input and makes no schema guarantee on an output. Contents, identity and
    provenance belong to later artifact bindings, not this type descriptor.
    """

    kind: str
    schema_id: str | None = None

    def __post_init__(self) -> None:
        record_identifier(self.kind, "/kind")
        if self.schema_id is not None:
            record_identifier(self.schema_id, "/schema_id")

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "schema_id": self.schema_id}

    @classmethod
    def from_dict(cls, payload: Any, *, pointer: str = "") -> "PipelineArtifactType":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"kind", "schema_id"}, pointer=pointer)
        record_identifier(payload["kind"], f"{pointer}/kind")
        if payload["schema_id"] is not None:
            record_identifier(payload["schema_id"], f"{pointer}/schema_id")
        return cls(payload["kind"], payload["schema_id"])


@dataclass(frozen=True)
class PipelinePortSpec:
    """A named endpoint; direction is determined by its stage's inputs/outputs.

    required means at least one artifact on input, or guaranteed presence on output.
    multiple means a collection of logical artifacts, not cases within one dataset,
    files within one model package or samples within one stream. Execution must
    later enforce these promises. Display labels never determine compatibility.
    """

    port_id: str
    display_name: str
    artifact_type: PipelineArtifactType
    required: bool = True
    multiple: bool = False

    def __post_init__(self) -> None:
        record_identifier(self.port_id, "/port_id")
        required_text(self.display_name, "/display_name", maximum=256)
        if self.display_name != self.display_name.strip() or not self.display_name.strip():
            raise issue("invalid_text", "/display_name", "Port name must not have surrounding whitespace.")
        if type(self.artifact_type) is not PipelineArtifactType:
            raise issue("invalid_type", "/artifact_type", "Expected a typed PipelineArtifactType.")
        for field in ("required", "multiple"):
            if type(getattr(self, field)) is not bool:
                raise issue("invalid_type", f"/{field}", "Expected a boolean.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "port_id": self.port_id, "display_name": self.display_name,
            "artifact_type": self.artifact_type.to_dict(),
            "required": self.required, "multiple": self.multiple,
        }

    @classmethod
    def from_dict(cls, payload: Any, *, pointer: str = "") -> "PipelinePortSpec":
        payload = require_object(payload, pointer)
        require_keys(payload, required={
            "port_id", "display_name", "artifact_type", "required", "multiple",
        }, pointer=pointer)
        # Validate here too so nested JSON errors identify the specific endpoint.
        record_identifier(payload["port_id"], f"{pointer}/port_id")
        name = required_text(payload["display_name"], f"{pointer}/display_name", maximum=256)
        if name != name.strip() or not name.strip():
            raise issue("invalid_text", f"{pointer}/display_name", "Port name must not have surrounding whitespace.")
        for field in ("required", "multiple"):
            if type(payload[field]) is not bool:
                raise issue("invalid_type", f"{pointer}/{field}", "Expected a boolean.")
        return cls(
            payload["port_id"], name,
            PipelineArtifactType.from_dict(payload["artifact_type"], pointer=f"{pointer}/artifact_type"),
            payload["required"], payload["multiple"],
        )


def validate_pipeline_port_compatibility(output: PipelinePortSpec, input: PipelinePortSpec) -> None:
    """Check one producer/consumer declaration pair, without creating a connection.

    Semantic kinds and collection shape must match exactly. A consumer's schema
    constraint must be guaranteed by its producer. Optional production cannot
    satisfy required consumption. No implicit conversion, wrapping or selection.
    Stage membership, direction and graph validity are later container concerns.
    """
    for name, value in (("output", output), ("input", input)):
        if type(value) is not PipelinePortSpec:
            raise issue("invalid_type", f"/{name}", "Expected a typed PipelinePortSpec.")
    if output.artifact_type.kind != input.artifact_type.kind:
        raise issue("incompatible_artifact_kind", "/input/artifact_type/kind", "Output and input artifact kinds differ.")
    if input.artifact_type.schema_id is not None and output.artifact_type.schema_id != input.artifact_type.schema_id:
        raise issue("incompatible_artifact_schema", "/input/artifact_type/schema_id", "Output does not guarantee the input representation schema.")
    if output.multiple != input.multiple:
        raise issue("incompatible_cardinality", "/input/multiple", "Output and input collection cardinality differ.")
    if input.required and not output.required:
        raise issue("optional_output", "/input/required", "An optional output cannot satisfy a required input.")
