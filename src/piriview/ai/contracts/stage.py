"""Immutable TRAIN stage definitions; no graph, widget or execution ownership."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import (
    issue,
    record_identifier,
    require_keys,
    require_object,
    required_text,
    thaw_json,
)
from .pipeline_io import PipelinePortSpec
from .preparation import SegmentationRecipe
from .stage_configuration import DatasetInputConfiguration, TrainingStageConfiguration


@dataclass(frozen=True)
class PipelineStageSpec:
    """An isolated stage declaration, not a runnable or validated pipeline.

    Callers supply stable IDs; kind is an extensible identifier, not a Python class
    or an executor lookup. None means no configuration has been supplied. Explicit
    codecs support the published Dataset binding, existing preprocessing recipe and
    backend-neutral training configuration. Future types require codec support here.
    Artifact contents and enabled/bypass semantics are deliberately absent.
    """

    stage_id: str
    kind: str
    display_name: str
    configuration: SegmentationRecipe | DatasetInputConfiguration | TrainingStageConfiguration | None = None
    inputs: tuple[PipelinePortSpec, ...] = ()
    outputs: tuple[PipelinePortSpec, ...] = ()

    def __post_init__(self) -> None:
        record_identifier(self.stage_id, "/stage_id")
        record_identifier(self.kind, "/kind")
        required_text(self.display_name, "/display_name", maximum=256)
        if self.display_name != self.display_name.strip() or not self.display_name.strip():
            raise issue("invalid_text", "/display_name", "Stage name must not have surrounding whitespace.")
        supported = {
            SegmentationRecipe: "preprocessing",
            DatasetInputConfiguration: "dataset",
            TrainingStageConfiguration: "training",
        }
        if self.configuration is not None:
            expected_kind = supported.get(type(self.configuration))
            if expected_kind is None:
                raise issue("invalid_configuration", "/configuration",
                            "Expected a typed SegmentationRecipe or another supported typed stage configuration, or None.")
            if self.kind != expected_kind:
                raise issue("incompatible_configuration", "/configuration",
                            f"{type(self.configuration).__name__} configures only a {expected_kind} stage.")
        port_ids: set[str] = set()
        for direction in ("inputs", "outputs"):
            ports = getattr(self, direction)
            if type(ports) is not tuple:
                raise issue("invalid_type", f"/{direction}", "Expected an immutable tuple of PipelinePortSpec values.")
            for index, port in enumerate(ports):
                pointer = f"/{direction}/{index}"
                if type(port) is not PipelinePortSpec:
                    raise issue("invalid_type", pointer, "Expected a typed PipelinePortSpec.")
                if port.port_id in port_ids:
                    raise issue("duplicate_port_id", f"{pointer}/port_id", "Port IDs must be unique across stage inputs and outputs.")
                port_ids.add(port.port_id)

    def to_dict(self) -> dict[str, Any]:
        """Internal schema-1 value, using the existing canonical JSON helpers.

        This is not a new project/package or a schema-2.0 AI record. Returned values
        are detached JSON data; no Dataset snapshot or runtime handle is included.
        """
        configuration = None
        if self.configuration is not None:
            configuration_types = {
                SegmentationRecipe: "segmentation_recipe",
                DatasetInputConfiguration: "dataset_input",
                TrainingStageConfiguration: "training_configuration",
            }
            configuration = {"type": configuration_types[type(self.configuration)],
                             "value": thaw_json(self.configuration.to_dict())}
        payload = {
            "schema_version": 1,
            "stage_id": self.stage_id,
            "kind": self.kind,
            "display_name": self.display_name,
            "configuration": configuration,
        }
        # Omit empty declarations to preserve TRAIN-01A canonical bytes exactly.
        for direction in ("inputs", "outputs"):
            ports = getattr(self, direction)
            if ports:
                payload[direction] = [port.to_dict() for port in ports]
        return payload

    @classmethod
    def from_dict(cls, payload: Any) -> PipelineStageSpec:
        payload = require_object(payload)
        require_keys(payload, required={
            "schema_version", "stage_id", "kind", "display_name", "configuration",
        }, optional={"inputs", "outputs"})
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise issue("unsupported_schema", "/schema_version", "Expected TRAIN stage schema 1.")
        configuration = None
        if payload["configuration"] is not None:
            value = require_object(payload["configuration"], "/configuration")
            require_keys(value, required={"type", "value"}, pointer="/configuration")
            decoders = {
                "segmentation_recipe": SegmentationRecipe.from_dict,
                "dataset_input": DatasetInputConfiguration.from_dict,
                "training_configuration": TrainingStageConfiguration.from_dict,
            }
            if value["type"] not in decoders:
                raise issue("unsupported_configuration", "/configuration/type", "Unsupported TRAIN stage configuration type.")
            try:
                configuration = decoders[value["type"]](thaw_json(value["value"]))
            except ValueError as error:
                # The reused AI-09 recipe predates ContractError. Adapt its error
                # at this boundary; keep all recipe rules in their existing owner.
                raise issue("invalid_configuration", "/configuration/value", str(error)) from error
        declarations = {}
        for direction in ("inputs", "outputs"):
            values = payload.get(direction, [])
            if type(values) is not list:
                raise issue("invalid_type", f"/{direction}", "Expected a JSON array.")
            declarations[direction] = tuple(
                PipelinePortSpec.from_dict(value, pointer=f"/{direction}/{index}")
                for index, value in enumerate(values)
            )
        return cls(payload["stage_id"], payload["kind"], payload["display_name"], configuration, **declarations)
