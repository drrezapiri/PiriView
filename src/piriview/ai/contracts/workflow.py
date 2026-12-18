"""Immutable typed workflow revisions and graph validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Mapping

from .common import (
    MAX_GRAPH_EDGES, MAX_GRAPH_NODES, base_record, digest, envelope, freeze_json,
    issue, positive_integer, record_digest, record_identifier, require_keys,
    require_object, required_text, thaw_json, token,
)
from .package import ModelPackage, PackageDraft, PortKind, PortSpec


@dataclass(frozen=True)
class ComponentReference:
    package_id: str
    model_version: str
    component_id: str
    package_sha256: str | None

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "ComponentReference":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"package_id", "model_version", "component_id", "package_sha256"}, pointer=pointer)
        return cls(
            record_identifier(payload["package_id"], pointer + "/package_id"),
            required_text(payload["model_version"], pointer + "/model_version", maximum=128),
            record_identifier(payload["component_id"], pointer + "/component_id"),
            digest(payload["package_sha256"], pointer + "/package_sha256", optional=True),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id, "model_version": self.model_version,
            "component_id": self.component_id, "package_sha256": self.package_sha256,
        }


@dataclass(frozen=True)
class ParameterSpec:
    parameter_type: str
    choices: tuple[Any, ...]
    value: Any
    minimum: int | float | None = None
    maximum: int | float | None = None

    def __post_init__(self) -> None:
        if self.parameter_type == "enum":
            if not self.choices:
                raise issue("missing_choices", "/choices", "Enum parameters require choices.")
            if thaw_json(self.value) not in [thaw_json(item) for item in self.choices]:
                raise issue("invalid_parameter_value", "/value", "Parameter value is not one of its declared choices.")
        elif self.parameter_type not in {"integer", "number", "boolean", "text"}:
            raise issue("invalid_parameter_type", "/type", "Unsupported parameter type.")
        value = thaw_json(self.value)
        _validate_value_type(self.parameter_type, value, "/value")
        if self.minimum is not None or self.maximum is not None:
            if self.parameter_type not in {"integer", "number"}:
                raise issue(
                    "unexpected_parameter_bound",
                    "/minimum",
                    "Only integer and number parameters accept bounds.",
                )
            if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
                raise issue(
                    "invalid_parameter_bounds", "/minimum", "Minimum must not exceed maximum."
                )
            if self.minimum is not None and value < self.minimum:
                raise issue(
                    "parameter_below_minimum", "/value", "Parameter value is below its minimum."
                )
            if self.maximum is not None and value > self.maximum:
                raise issue(
                    "parameter_above_maximum", "/value", "Parameter value is above its maximum."
                )

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "ParameterSpec":
        payload = require_object(payload, pointer)
        require_keys(
            payload,
            required={"type", "value"},
            optional={"choices", "minimum", "maximum"},
            pointer=pointer,
        )
        kind = token(payload["type"], pointer + "/type")
        raw_choices = payload.get("choices", [])
        if not isinstance(raw_choices, list):
            raise issue("invalid_type", pointer + "/choices", "Expected a JSON array.")
        minimum = payload.get("minimum")
        maximum = payload.get("maximum")
        for name, bound in (("minimum", minimum), ("maximum", maximum)):
            if bound is not None and (
                not isinstance(bound, (int, float))
                or isinstance(bound, bool)
            ):
                raise issue(
                    "invalid_parameter_bound",
                    f"{pointer}/{name}",
                    "Parameter bounds must be finite numbers.",
                )
        return cls(
            kind,
            tuple(freeze_json(value, f"{pointer}/choices/{index}") for index, value in enumerate(raw_choices)),
            freeze_json(payload["value"], pointer + "/value"),
            minimum,
            maximum,
        )

    def to_dict(self) -> dict[str, Any]:
        result = {"type": self.parameter_type, "value": thaw_json(self.value)}
        if self.choices:
            result["choices"] = [thaw_json(item) for item in self.choices]
        if self.minimum is not None:
            result["minimum"] = self.minimum
        if self.maximum is not None:
            result["maximum"] = self.maximum
        return result


def _validate_value_type(kind: str, value: Any, pointer: str) -> None:
    valid = {
        "enum": lambda item: True,
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
        "boolean": lambda item: isinstance(item, bool),
        "text": lambda item: isinstance(item, str),
    }[kind](value)
    if not valid:
        raise issue("invalid_parameter_value", pointer, f"Value does not match parameter type {kind}.")


@dataclass(frozen=True)
class WorkflowNode:
    node_id: str
    operation: str
    operation_version: int
    component: ComponentReference | None
    parameters: Mapping[str, Any]

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "WorkflowNode":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"node_id", "operation", "operation_version", "parameters"}, optional={"component"}, pointer=pointer)
        operation = record_identifier(payload["operation"], pointer + "/operation")
        component = ComponentReference.from_dict(payload["component"], pointer + "/component") if "component" in payload else None
        if operation == "model.infer" and component is None:
            raise issue("missing_component", pointer + "/component", "model.infer requires a component reference.")
        if operation != "model.infer" and component is not None:
            raise issue("unexpected_component", pointer + "/component", "Only model.infer accepts a component reference.")
        return cls(
            token(payload["node_id"], pointer + "/node_id"),
            operation,
            positive_integer(payload["operation_version"], pointer + "/operation_version"),
            component,
            freeze_json(require_object(payload["parameters"], pointer + "/parameters"), pointer + "/parameters"),
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "node_id": self.node_id, "operation": self.operation,
            "operation_version": self.operation_version, "parameters": thaw_json(self.parameters),
        }
        if self.component is not None:
            result["component"] = self.component.to_dict()
        return result


@dataclass(frozen=True)
class WorkflowEdge:
    source: str
    target: str

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "WorkflowEdge":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"from", "to"}, pointer=pointer)
        return cls(_endpoint(payload["from"], pointer + "/from"), _endpoint(payload["to"], pointer + "/to"))

    def to_dict(self) -> dict[str, str]:
        return {"from": self.source, "to": self.target}


@dataclass(frozen=True)
class WorkflowOutput:
    name: str
    kind: PortKind
    required: bool
    spatial_dimensions: int | None
    source: str

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "WorkflowOutput":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"name", "kind", "required", "spatial_dimensions", "from"}, pointer=pointer)
        if not isinstance(payload["required"], bool):
            raise issue("invalid_boolean", pointer + "/required", "Expected true or false.")
        dimensions = payload["spatial_dimensions"]
        if dimensions is not None:
            dimensions = positive_integer(dimensions, pointer + "/spatial_dimensions", maximum=3)
        try:
            kind = PortKind(payload["kind"])
        except (TypeError, ValueError) as error:
            raise issue("invalid_enum", pointer + "/kind", "Expected a supported output kind.") from error
        if kind in {PortKind.IMAGE, PortKind.LABELMAP, PortKind.PLANE, PortKind.POINTS}:
            if dimensions not in {2, 3}:
                raise issue("missing_dimensions", pointer + "/spatial_dimensions", "Spatial outputs require 2 or 3 dimensions.")
        elif dimensions is not None:
            raise issue("unexpected_dimensions", pointer + "/spatial_dimensions", "Nonspatial outputs require null dimensions.")
        return cls(token(payload["name"], pointer + "/name"), kind, payload["required"], dimensions, _endpoint(payload["from"], pointer + "/from"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "kind": self.kind.value, "required": self.required,
            "spatial_dimensions": self.spatial_dimensions, "from": self.source,
        }


def _endpoint(value: Any, pointer: str) -> str:
    value = required_text(value, pointer, maximum=257)
    parts = value.split(".")
    if len(parts) != 2:
        raise issue("invalid_endpoint", pointer, "Endpoint must be owner.port.")
    token(parts[0], pointer)
    token(parts[1], pointer)
    return value


@dataclass(frozen=True)
class WorkflowRevision:
    workflow_id: str
    revision: int
    parent_revision: int | None
    display_name: str
    inputs: tuple[PortSpec, ...]
    outputs: tuple[WorkflowOutput, ...]
    nodes: tuple[WorkflowNode, ...]
    edges: tuple[WorkflowEdge, ...]
    parameters: Mapping[str, ParameterSpec]
    policies: Mapping[str, Any]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "workflow"

    def __post_init__(self) -> None:
        _unique((item.name for item in self.inputs), "/inputs", "input port")
        _unique((item.name for item in self.outputs), "/outputs", "output port")
        _unique((item.node_id for item in self.nodes), "/nodes", "node")
        if len(self.nodes) > MAX_GRAPH_NODES:
            raise issue("limit_exceeded", "/nodes", f"Workflow exceeds {MAX_GRAPH_NODES} nodes.")
        if len(self.edges) > MAX_GRAPH_EDGES:
            raise issue("limit_exceeded", "/edges", f"Workflow exceeds {MAX_GRAPH_EDGES} edges.")
        if self.parent_revision is not None and self.parent_revision >= self.revision:
            raise issue("invalid_parent_revision", "/parent_revision", "Parent revision must precede this revision.")
        validate_workflow(self)

    @classmethod
    def from_dict(cls, payload: Any) -> "WorkflowRevision":
        payload = require_object(payload)
        features, ext = envelope(
            payload, cls.KIND,
            required={"workflow_id", "revision", "parent_revision", "display_name", "inputs", "outputs", "nodes", "edges", "parameters", "policies"},
        )
        parent = None if payload["parent_revision"] is None else positive_integer(payload["parent_revision"], "/parent_revision")
        parameters_payload = require_object(payload["parameters"], "/parameters")
        parameters = MappingProxyType({
            token(key, f"/parameters/{key}"): ParameterSpec.from_dict(value, f"/parameters/{key}")
            for key, value in parameters_payload.items()
        })
        return cls(
            record_identifier(payload["workflow_id"], "/workflow_id"),
            positive_integer(payload["revision"], "/revision"), parent,
            required_text(payload["display_name"], "/display_name"),
            _model_tuple(payload["inputs"], PortSpec, "/inputs", allow_empty=False),
            _model_tuple(payload["outputs"], WorkflowOutput, "/outputs", allow_empty=False),
            _model_tuple(payload["nodes"], WorkflowNode, "/nodes", allow_empty=False),
            _model_tuple(payload["edges"], WorkflowEdge, "/edges", allow_empty=False),
            parameters,
            freeze_json(require_object(payload["policies"], "/policies"), "/policies"),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "workflow_id": self.workflow_id,
            "revision": self.revision, "parent_revision": self.parent_revision,
            "display_name": self.display_name,
            "inputs": [item.to_dict() for item in self.inputs],
            "outputs": [item.to_dict() for item in self.outputs],
            "nodes": [item.to_dict() for item in self.nodes],
            "edges": [item.to_dict() for item in self.edges],
            "parameters": {key: value.to_dict() for key, value in self.parameters.items()},
            "policies": thaw_json(self.policies),
        }


def _model_tuple(value: Any, model, pointer: str, *, allow_empty: bool = True):
    if not isinstance(value, list):
        raise issue("invalid_type", pointer, "Expected a JSON array.")
    result = tuple(model.from_dict(item, f"{pointer}/{index}") for index, item in enumerate(value))
    if not allow_empty and not result:
        raise issue("empty_collection", pointer, "At least one item is required.")
    return result


def _unique(values, pointer: str, label: str) -> None:
    values = [value.casefold() for value in values]
    if len(set(values)) != len(values):
        raise issue("duplicate_" + label.replace(" ", "_"), pointer, f"{label.title()} identifiers must be unique.")


def _parameter_references(value: Any):
    if isinstance(value, str) and value.startswith("$"):
        yield value[1:]
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _parameter_references(item)
    elif isinstance(value, tuple):
        for item in value:
            yield from _parameter_references(item)


def validate_workflow(
    workflow: WorkflowRevision,
    packages: Mapping[tuple[str, str], ModelPackage | PackageDraft] | None = None,
) -> None:
    node_ids = {item.node_id for item in workflow.nodes}
    targets = set()
    dependencies = {item.node_id: set() for item in workflow.nodes}
    for index, edge in enumerate(workflow.edges):
        source_owner, _ = edge.source.split(".")
        target_owner, _ = edge.target.split(".")
        if source_owner != "input" and source_owner not in node_ids:
            raise issue("missing_source_node", f"/edges/{index}/from", "Edge references an unknown source node.")
        if target_owner not in node_ids:
            raise issue("missing_target_node", f"/edges/{index}/to", "Edge references an unknown target node.")
        if edge.target in targets:
            raise issue("duplicate_edge_target", f"/edges/{index}/to", "A node input may have only one source.")
        targets.add(edge.target)
        if source_owner != "input":
            dependencies[target_owner].add(source_owner)
    visited = set()
    while len(visited) < len(node_ids):
        ready = {node for node, deps in dependencies.items() if node not in visited and deps <= visited}
        if not ready:
            raise issue("workflow_cycle", "/edges", "Workflow graph contains a cycle.")
        visited.update(ready)
    for index, node in enumerate(workflow.nodes):
        for name in _parameter_references(node.parameters):
            if name not in workflow.parameters:
                raise issue("missing_parameter", f"/nodes/{index}/parameters", f"Unknown workflow parameter: {name}.")
    _validate_operation_parameters(workflow)
    if packages is not None:
        _validate_typed_connections(workflow, packages, targets)


SUPPORTED_SLICE_RULES = {
    "voxel_centroid_nearest_even",
    "extent_midpoint_nearest_even",
}


def _resolved_parameter(workflow: WorkflowRevision, value: Any, pointer: str) -> tuple[Any, ParameterSpec | None]:
    if isinstance(value, str) and value.startswith("$"):
        name = value[1:]
        parameter = workflow.parameters.get(name)
        if parameter is None:
            raise issue("missing_parameter", pointer, f"Unknown workflow parameter: {name}.")
        return thaw_json(parameter.value), parameter
    return thaw_json(value), None


def _validate_operation_parameters(workflow: WorkflowRevision) -> None:
    """Validate the allowlisted operation data without executing it."""

    for index, node in enumerate(workflow.nodes):
        pointer = f"/nodes/{index}/parameters"
        parameters = thaw_json(node.parameters)
        if node.operation == "model.infer":
            if parameters:
                raise issue(
                    "unsupported_operation_parameter",
                    pointer,
                    "model.infer version 1 does not accept workflow parameters.",
                )
            continue
        if node.operation != "geometry.select_label_slice" or node.operation_version != 1:
            raise issue(
                "unsupported_operation",
                f"/nodes/{index}/operation",
                "Workflow operation or version is unsupported.",
            )
        allowed = {"target_label", "slice_rule", "manual_slice_override"}
        missing = {"target_label", "slice_rule"} - set(parameters)
        extra = set(parameters) - allowed
        if missing:
            raise issue(
                "missing_operation_parameter",
                pointer,
                "Slice selection requires: " + ", ".join(sorted(missing)) + ".",
            )
        if extra:
            raise issue(
                "unsupported_operation_parameter",
                pointer,
                "Unsupported slice-selection parameters: " + ", ".join(sorted(extra)) + ".",
            )
        target, target_spec = _resolved_parameter(
            workflow, parameters["target_label"], pointer + "/target_label"
        )
        if not isinstance(target, str) or not target.strip():
            raise issue(
                "invalid_target_label", pointer + "/target_label", "Target label must be non-empty text."
            )
        if target_spec is not None and target_spec.parameter_type not in {"enum", "text"}:
            raise issue(
                "invalid_target_parameter",
                pointer + "/target_label",
                "Target label must reference an enum or text parameter.",
            )
        rule, rule_spec = _resolved_parameter(
            workflow, parameters["slice_rule"], pointer + "/slice_rule"
        )
        if rule not in SUPPORTED_SLICE_RULES:
            raise issue(
                "unsupported_slice_rule",
                pointer + "/slice_rule",
                "Slice rule is not supported by operation version 1.",
            )
        if rule_spec is not None and rule_spec.parameter_type != "enum":
            raise issue(
                "invalid_slice_rule_parameter",
                pointer + "/slice_rule",
                "Slice rule must reference an enum parameter.",
            )
        override = parameters.get("manual_slice_override")
        if override is not None:
            value, spec = _resolved_parameter(
                workflow, override, pointer + "/manual_slice_override"
            )
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise issue(
                    "invalid_manual_slice_override",
                    pointer + "/manual_slice_override",
                    "Manual slice override must be a non-negative integer or null.",
                )
            if spec is not None and spec.parameter_type != "integer":
                raise issue(
                    "invalid_manual_slice_parameter",
                    pointer + "/manual_slice_override",
                    "Manual slice override must reference an integer parameter.",
                )


def _signature(port: PortSpec) -> tuple:
    return (
        port.kind.value, port.spatial_dimensions,
        tuple((channel.name, channel.quantity, channel.unit) for channel in port.channels),
        port.quantity, port.unit,
    )


def _validate_typed_connections(workflow, packages, targets) -> None:
    outputs = {f"input.{port.name}": port for port in workflow.inputs}
    inputs = {}
    for node in sorted(workflow.nodes, key=lambda n: n.operation != 'model.infer'):
        if node.operation == "model.infer":
            reference = node.component
            package = packages.get((reference.package_id, reference.model_version))
            if package is None:
                raise issue("missing_package", f"/nodes/{node.node_id}/component", "Exact package version is unavailable.")
            if reference.package_sha256 is not None and record_digest(package) != reference.package_sha256:
                raise issue("package_digest_mismatch", f"/nodes/{node.node_id}/component", "Package digest does not match.")
            component = next((item for item in package.components if item.component_id == reference.component_id), None)
            if component is None:
                raise issue("missing_component", f"/nodes/{node.node_id}/component", "Package component is unavailable.")
            for port in component.inputs:
                inputs[f"{node.node_id}.{port.name}"] = port
            for port in component.outputs:
                outputs[f"{node.node_id}.{port.name}"] = port
        elif node.operation == "geometry.select_label_slice" and node.operation_version == 1:
            image_source = next((port for port in outputs.values() if port.kind is PortKind.IMAGE and port.spatial_dimensions == 3), None)
            label_source = next((port for port in outputs.values() if port.kind is PortKind.LABELMAP and port.spatial_dimensions == 3), None)
            if image_source is None or label_source is None:
                raise issue("operation_context_missing", f"/nodes/{node.node_id}", "Slice selection requires 3D image and label ports.")
            inputs[f"{node.node_id}.image"] = image_source
            inputs[f"{node.node_id}.labels"] = label_source
            outputs[f"{node.node_id}.image"] = PortSpec(
                "image", PortKind.IMAGE, True, 2, channels=image_source.channels,
                quantity=image_source.quantity, unit=image_source.unit,
                geometry=image_source.geometry, coverage="selected_plane",
            )
            outputs[f"{node.node_id}.plane"] = PortSpec(
                "plane", PortKind.PLANE, True, 2,
                geometry=image_source.geometry, coverage="selected_plane",
            )
        else:
            raise issue("unsupported_operation", f"/nodes/{node.node_id}/operation", "Workflow operation is unsupported.")
    for index, edge in enumerate(workflow.edges):
        if edge.source not in outputs:
            raise issue("missing_source_port", f"/edges/{index}/from", "Edge references an unknown source port.")
        if edge.target not in inputs:
            raise issue("missing_target_port", f"/edges/{index}/to", "Edge references an unknown target port.")
        if _signature(outputs[edge.source]) != _signature(inputs[edge.target]):
            raise issue("port_mismatch", f"/edges/{index}", "Connected ports have incompatible kinds, dimensions, channels, quantities or units.")
    missing = sorted(key for key, port in inputs.items() if port.required and key not in targets)
    if missing:
        raise issue("unbound_input", "/edges", "Required node inputs are unbound: " + ", ".join(missing) + ".")
    for index, output in enumerate(workflow.outputs):
        source = outputs.get(output.source)
        if source is None:
            raise issue("missing_output_source", f"/outputs/{index}/from", "Workflow output references an unknown port.")
        if (output.kind, output.spatial_dimensions) != (source.kind, source.spatial_dimensions):
            raise issue("output_port_mismatch", f"/outputs/{index}", "Workflow output type does not match its source.")
