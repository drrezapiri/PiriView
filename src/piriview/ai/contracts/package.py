"""Portable model package, component, port and capability contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping, TYPE_CHECKING

if TYPE_CHECKING:
    from piriview.ai.postprocessing import PostprocessingRecipe

from .common import (
    MAX_ARTIFACTS, artifact_path,
    base_record, digest, envelope, freeze_json,
    issue, nonnegative_integer, optional_text, positive_integer, record_identifier,
    require_keys, require_object, required_text, string_tuple, thaw_json, token,
)


class PortKind(str, Enum):
    IMAGE = "image"
    LABELMAP = "labelmap"
    PLANE = "plane"
    POINTS = "points"
    CATEGORY = "category"
    SCALAR = "scalar"
    TABLE = "table"


class CapabilityStatus(str, Enum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNDOCUMENTED = "undocumented"


CAPABILITY_NAMES = (
    "infer", "train_from_scratch", "initialize_pretrained", "resume_checkpoint",
)

MODEL_REGISTRY_NAMESPACE = "org.piriview.model"


@dataclass(frozen=True)
class ModelRegistryMetadata:
    """Common optional registry extension for authored or future external models.

    Typed I/O and artifacts stay in ModelPackage components. This extension adds
    a portable logical engine requirement and engine-neutral provenance/deployment.
    It is not an alternate TRAIN package or a runtime qualification grant.
    """
    source_type: str
    engine_id: str
    backend_id: str
    engine_version: str | None
    details: Mapping[str, Any]

    @classmethod
    def from_dict(cls, value):
        value = require_object(value, "/extensions/" + MODEL_REGISTRY_NAMESPACE)
        if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
            raise issue("unsupported_registry_schema", "/extensions", "Model registry metadata requires schema 1.")
        source = required_text(value.get("source_type"), "/source_type", maximum=128)
        engine = require_object(value.get("engine"), "/engine")
        engine_id = record_identifier(engine.get("engine_id"), "/engine/engine_id")
        backend_id = record_identifier(engine.get("backend_id"), "/engine/backend_id")
        version = optional_text(engine.get("version"), "/engine/version")
        deployment = require_object(value.get("deployment"), "/deployment")
        if "strategy" in deployment:
            record_identifier(deployment["strategy"], "/deployment/strategy")
        if "engine_id" in deployment and deployment["engine_id"] != engine_id:
            raise issue("invalid_deployment", "/deployment/engine_id", "Deployment engine must match the registry engine.")
        if "method" in deployment:
            method = require_object(deployment["method"], "/deployment/method")
            record_identifier(method.get("id"), "/deployment/method/id")
            required_text(method.get("name"), "/deployment/method/name")
            if method.get("output_policy") != "final_per_declared_output":
                raise issue("invalid_deployment", "/deployment/method/output_policy", "Deployment returns one final prediction per declared output.")
            if "metadata" in method:
                require_object(method["metadata"], "/deployment/method/metadata")
        if "folds" in deployment:
            folds = deployment["folds"]
            if (not isinstance(folds, (list, tuple)) or not folds or len(folds) > 20
                    or any(type(i) is not int or i < 0 for i in folds) or len(set(folds)) != len(folds)):
                raise issue("invalid_deployment", "/deployment/folds", "Deployment folds must be explicit unique nonnegative IDs.")
        for section in ("identity", "dataset", "training_population", "preprocessing", "training", "validation", "postprocessing", "artifacts", "software"):
            if section in value:
                require_object(value[section], "/" + section)
        if value.get("task") is not None:
            from .task import TaskSignature
            TaskSignature.from_dict(thaw_json(value["task"]))
        if "registry_inclusion" in value:
            from piriview.ai.experiments.registry_sections import validate_inclusion
            validate_inclusion(value["registry_inclusion"])
        return cls(source, engine_id, backend_id, version, freeze_json(value))

    def to_dict(self):
        return thaw_json(self.details)


def _enum(enum_type, value: Any, pointer: str):
    try:
        return enum_type(value)
    except (ValueError, TypeError) as error:
        raise issue("invalid_enum", pointer, f"Expected one of: {', '.join(item.value for item in enum_type)}.") from error


@dataclass(frozen=True)
class CapabilityDeclaration:
    status: CapabilityStatus
    reason: str
    requirements: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "CapabilityDeclaration":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"status", "reason"}, optional={"requirements"}, pointer=pointer)
        return cls(
            _enum(CapabilityStatus, payload["status"], pointer + "/status"),
            required_text(payload["reason"], pointer + "/reason", maximum=2048),
            string_tuple(payload.get("requirements", []), pointer + "/requirements"),
        )

    def to_dict(self) -> dict[str, Any]:
        result = {"status": self.status.value, "reason": self.reason}
        if self.requirements:
            result["requirements"] = list(self.requirements)
        return result


@dataclass(frozen=True)
class ChannelSpec:
    name: str
    quantity: str
    unit: str

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "ChannelSpec":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"name", "quantity", "unit"}, pointer=pointer)
        return cls(
            token(payload["name"], pointer + "/name"),
            required_text(payload["quantity"], pointer + "/quantity"),
            required_text(payload["unit"], pointer + "/unit"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "quantity": self.quantity, "unit": self.unit}


@dataclass(frozen=True)
class LabelSpec:
    value: int
    name: str

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "LabelSpec":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"value", "name"}, pointer=pointer)
        return cls(
            nonnegative_integer(payload["value"], pointer + "/value"),
            required_text(payload["name"], pointer + "/name"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"value": self.value, "name": self.name}


@dataclass(frozen=True)
class PortSpec:
    name: str
    kind: PortKind
    required: bool
    spatial_dimensions: int | None
    channels: tuple[ChannelSpec, ...] = ()
    labels: tuple[LabelSpec, ...] = ()
    quantity: str | None = None
    unit: str | None = None
    geometry: str | None = None
    coverage: str | None = None
    classes: tuple[str, ...] = ()
    target_definition: str | None = None

    def __post_init__(self) -> None:
        if self.spatial_dimensions not in (None, 2, 3):
            raise issue("invalid_dimensions", "/spatial_dimensions", "Spatial dimensions must be 2, 3 or null.")
        if self.kind in (PortKind.IMAGE, PortKind.LABELMAP, PortKind.PLANE, PortKind.POINTS):
            if self.spatial_dimensions not in (2, 3):
                raise issue("missing_dimensions", "/spatial_dimensions", "Spatial ports require 2 or 3 dimensions.")
        elif self.spatial_dimensions is not None:
            raise issue("unexpected_dimensions", "/spatial_dimensions", "Nonspatial ports require null dimensions.")
        if self.kind is PortKind.IMAGE and not self.channels:
            raise issue("missing_channels", "/channels", "Image ports require ordered channels.")
        if self.kind is PortKind.LABELMAP and not self.labels:
            raise issue("missing_labels", "/labels", "Labelmap ports require declared labels.")
        if self.kind is PortKind.CATEGORY and not self.classes:
            raise issue("missing_classes", "/classes", "Category ports require classes.")
        if self.kind is PortKind.SCALAR and (self.quantity is None or self.unit is None):
            raise issue("missing_quantity", "", "Scalar ports require quantity and unit.")
        if len({item.name for item in self.channels}) != len(self.channels):
            raise issue("duplicate_channel", "/channels", "Channel names must be unique.")
        values = [item.value for item in self.labels]
        if len(set(values)) != len(values):
            raise issue("duplicate_label", "/labels", "Label values must be unique.")

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "PortSpec":
        payload = require_object(payload, pointer)
        optional = {"channels", "labels", "quantity", "unit", "geometry", "coverage", "classes", "target_definition"}
        require_keys(payload, required={"name", "kind", "required", "spatial_dimensions"}, optional=optional, pointer=pointer)
        if not isinstance(payload["required"], bool):
            raise issue("invalid_boolean", pointer + "/required", "Expected true or false.")
        dimensions = payload["spatial_dimensions"]
        if dimensions is not None:
            dimensions = positive_integer(dimensions, pointer + "/spatial_dimensions", maximum=3)
        channels = _tuple_models(payload.get("channels", []), ChannelSpec, pointer + "/channels")
        labels = _tuple_models(payload.get("labels", []), LabelSpec, pointer + "/labels")
        return cls(
            token(payload["name"], pointer + "/name"),
            _enum(PortKind, payload["kind"], pointer + "/kind"),
            payload["required"],
            dimensions,
            channels,
            labels,
            optional_text(payload.get("quantity"), pointer + "/quantity"),
            optional_text(payload.get("unit"), pointer + "/unit"),
            optional_text(payload.get("geometry"), pointer + "/geometry"),
            optional_text(payload.get("coverage"), pointer + "/coverage"),
            string_tuple(payload.get("classes", []), pointer + "/classes"),
            optional_text(payload.get("target_definition"), pointer + "/target_definition"),
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "name": self.name, "kind": self.kind.value, "required": self.required,
            "spatial_dimensions": self.spatial_dimensions,
        }
        for key, value in (
            ("channels", [item.to_dict() for item in self.channels]),
            ("labels", [item.to_dict() for item in self.labels]),
            ("quantity", self.quantity), ("unit", self.unit), ("geometry", self.geometry),
            ("coverage", self.coverage), ("classes", list(self.classes)),
            ("target_definition", self.target_definition),
        ):
            if value not in (None, [], ""):
                result[key] = value
        return result


@dataclass(frozen=True)
class ArtifactSpec:
    artifact_id: str
    role: str
    path: str | None
    size_bytes: int | None
    sha256: str | None

    @property
    def resolved(self) -> bool:
        return self.path is not None and self.size_bytes is not None and self.sha256 is not None

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "ArtifactSpec":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"artifact_id", "role", "path", "size_bytes", "sha256"}, pointer=pointer)
        return cls(
            record_identifier(payload["artifact_id"], pointer + "/artifact_id"),
            token(payload["role"], pointer + "/role"),
            None if payload["path"] is None else artifact_path(payload["path"], pointer + "/path"),
            None if payload["size_bytes"] is None else nonnegative_integer(payload["size_bytes"], pointer + "/size_bytes"),
            digest(payload["sha256"], pointer + "/sha256", optional=True),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id, "role": self.role, "path": self.path,
            "size_bytes": self.size_bytes, "sha256": self.sha256,
        }


@dataclass(frozen=True)
class AdapterSpec:
    adapter_id: str
    api_version: int
    framework: str | None
    qualified_runtime_profile: str | None
    settings: Mapping[str, Any]

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "AdapterSpec":
        payload = require_object(payload, pointer)
        required = {"id", "api_version"}
        optional = {
            "framework", "qualified_runtime_profile", "dataset_id", "configuration",
            "folds", "checkpoint_name", "checkpoint_names", "trainer", "test_time_augmentation", "preprocessing_owner",
            "representation_mode", "slice_metadata_schema",
            "settings",
        }
        require_keys(payload, required=required, optional=optional, pointer=pointer)
        settings = dict(payload.get("settings", {}))
        for key in optional - {"framework", "qualified_runtime_profile", "settings"}:
            if key in payload:
                settings[key] = payload[key]
        return cls(
            record_identifier(payload["id"], pointer + "/id"),
            positive_integer(payload["api_version"], pointer + "/api_version"),
            optional_text(payload.get("framework"), pointer + "/framework"),
            optional_text(payload.get("qualified_runtime_profile"), pointer + "/qualified_runtime_profile"),
            freeze_json(settings, pointer + "/settings"),
        )

    def to_dict(self) -> dict[str, Any]:
        result = {"id": self.adapter_id, "api_version": self.api_version}
        if self.framework is not None:
            result["framework"] = self.framework
        result["qualified_runtime_profile"] = self.qualified_runtime_profile
        result.update(thaw_json(self.settings))
        return result


@dataclass(frozen=True)
class PublisherCard:
    authors: tuple[str, ...]
    organization: str | None
    license: str | None
    references: tuple[str, ...]
    status: str
    intended_use: str
    details: Mapping[str, Any]

    @classmethod
    def from_dict(cls, payload: Any, pointer: str = "/publisher_card") -> "PublisherCard":
        payload = require_object(payload, pointer)
        required = {"authors", "organization", "license", "references", "status", "intended_use"}
        missing = required - set(payload)
        if missing:
            raise issue("missing_field", pointer, "Missing publisher-card field(s): " + ", ".join(sorted(missing)) + ".")
        details = {key: value for key, value in payload.items() if key not in required}
        return cls(
            string_tuple(payload["authors"], pointer + "/authors", allow_empty=False),
            optional_text(payload["organization"], pointer + "/organization"),
            optional_text(payload["license"], pointer + "/license"),
            string_tuple(payload["references"], pointer + "/references"),
            required_text(payload["status"], pointer + "/status"),
            required_text(payload["intended_use"], pointer + "/intended_use", maximum=4096),
            freeze_json(details, pointer),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "authors": list(self.authors), "organization": self.organization,
            "license": self.license, "references": list(self.references),
            "status": self.status, "intended_use": self.intended_use,
            **thaw_json(self.details),
        }


@dataclass(frozen=True)
class ModelComponent:
    component_id: str
    task: str
    inputs: tuple[PortSpec, ...]
    outputs: tuple[PortSpec, ...]
    adapter: AdapterSpec
    artifacts: tuple[ArtifactSpec, ...]
    capabilities: Mapping[str, CapabilityDeclaration]
    empty_prediction_policy: str | None = None
    postprocessing: PostprocessingRecipe | None = None

    def __post_init__(self) -> None:
        _unique_names(self.inputs, "name", "/inputs", "port")
        _unique_names(self.outputs, "name", "/outputs", "port")
        _unique_names(self.artifacts, "artifact_id", "/artifacts", "artifact")
        missing = set(CAPABILITY_NAMES) - set(self.capabilities)
        unknown = set(self.capabilities) - set(CAPABILITY_NAMES)
        if missing or unknown:
            raise issue("invalid_capabilities", "/capabilities", "Capabilities must declare exactly: " + ", ".join(CAPABILITY_NAMES) + ".")
        if self.postprocessing is not None:
            from piriview.ai.postprocessing import PostprocessingRecipe
            if type(self.postprocessing) is not PostprocessingRecipe:
                raise ValueError("Choose a typed postprocessing recipe")
            self.postprocessing.validate_outputs(self.outputs)

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "ModelComponent":
        payload = require_object(payload, pointer)
        require_keys(
            payload,
            required={"component_id", "task", "inputs", "outputs", "adapter", "capabilities"},
            optional={"artifacts", "empty_prediction_policy", "postprocessing"}, pointer=pointer,
        )
        caps_payload = require_object(payload["capabilities"], pointer + "/capabilities")
        capabilities = MappingProxyType({
            key: CapabilityDeclaration.from_dict(value, f"{pointer}/capabilities/{key}")
            for key, value in caps_payload.items()
        })
        from piriview.ai.postprocessing import PostprocessingRecipe
        return cls(
            record_identifier(payload["component_id"], pointer + "/component_id"),
            token(payload["task"], pointer + "/task"),
            _tuple_models(payload["inputs"], PortSpec, pointer + "/inputs", allow_empty=False),
            _tuple_models(payload["outputs"], PortSpec, pointer + "/outputs", allow_empty=False),
            AdapterSpec.from_dict(payload["adapter"], pointer + "/adapter"),
            _tuple_models(payload.get("artifacts", []), ArtifactSpec, pointer + "/artifacts"),
            capabilities,
            optional_text(payload.get("empty_prediction_policy"), pointer + "/empty_prediction_policy"),
            None if "postprocessing" not in payload else PostprocessingRecipe.from_dict(payload["postprocessing"]),
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "component_id": self.component_id, "task": self.task,
            "inputs": [item.to_dict() for item in self.inputs],
            "outputs": [item.to_dict() for item in self.outputs],
            "adapter": self.adapter.to_dict(),
            "artifacts": [item.to_dict() for item in self.artifacts],
            "capabilities": {key: self.capabilities[key].to_dict() for key in CAPABILITY_NAMES},
        }
        if self.empty_prediction_policy is not None:
            result["empty_prediction_policy"] = self.empty_prediction_policy
        if self.postprocessing is not None:
            result["postprocessing"] = self.postprocessing.to_dict()
        return result


def _tuple_models(value: Any, model, pointer: str, *, allow_empty: bool = True):
    if not isinstance(value, (list, tuple)):
        raise issue("invalid_type", pointer, "Expected a JSON array.")
    result = tuple(model.from_dict(item, f"{pointer}/{index}") for index, item in enumerate(value))
    if not allow_empty and not result:
        raise issue("empty_collection", pointer, "At least one item is required.")
    return result


def _unique_names(items, attribute: str, pointer: str, label: str) -> None:
    values = [getattr(item, attribute).casefold() for item in items]
    if len(set(values)) != len(values):
        raise issue(f"duplicate_{label}", pointer, f"{label.title()} identifiers must be unique after case folding.")


@dataclass(frozen=True)
class PackageDraft:
    package_id: str
    model_version: str
    display_name: str
    publisher_card: PublisherCard
    components: tuple[ModelComponent, ...]
    lineage: Mapping[str, Any]
    unresolved: tuple[str, ...]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "package_draft"

    def __post_init__(self) -> None:
        _unique_names(self.components, "component_id", "/components", "component")
        all_artifacts = [item for component in self.components for item in component.artifacts]
        if len(all_artifacts) > MAX_ARTIFACTS:
            raise issue("limit_exceeded", "/components", f"Package exceeds {MAX_ARTIFACTS} artifacts.")
        _unique_names(all_artifacts, "artifact_id", "/components", "artifact")
        if not self.unresolved:
            raise issue("missing_unresolved_reason", "/unresolved", "A package draft requires unresolved reasons.")

    @classmethod
    def from_dict(cls, payload: Any) -> "PackageDraft":
        payload = require_object(payload)
        from piriview.ai.postprocessing import FEATURE
        features, ext = envelope(
            payload, cls.KIND,
            required={"package_id", "model_version", "display_name", "publisher_card", "components", "lineage", "unresolved"},
            supported_features={FEATURE},
        )
        return cls(
            record_identifier(payload["package_id"], "/package_id"),
            required_text(payload["model_version"], "/model_version", maximum=128),
            required_text(payload["display_name"], "/display_name"),
            PublisherCard.from_dict(payload["publisher_card"]),
            _tuple_models(payload["components"], ModelComponent, "/components", allow_empty=False),
            freeze_json(require_object(payload["lineage"], "/lineage"), "/lineage"),
            string_tuple(payload["unresolved"], "/unresolved", allow_empty=False),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "package_id": self.package_id,
            "model_version": self.model_version, "display_name": self.display_name,
            "publisher_card": self.publisher_card.to_dict(),
            "components": [item.to_dict() for item in self.components],
            "lineage": thaw_json(self.lineage), "unresolved": list(self.unresolved),
        }


@dataclass(frozen=True)
class ModelPackage:
    package_id: str
    model_version: str
    display_name: str
    publisher_card: PublisherCard
    components: tuple[ModelComponent, ...]
    lineage: Mapping[str, Any]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "package"

    @property
    def registry_metadata(self):
        value = self.extensions.get(MODEL_REGISTRY_NAMESPACE)
        return None if value is None else ModelRegistryMetadata.from_dict(value)

    def __post_init__(self) -> None:
        from piriview.ai.postprocessing import FEATURE
        if any(c.postprocessing is not None for c in self.components) and FEATURE not in self.required_features:
            raise issue("missing_required_feature", "/required_features", "Postprocessing must be explicitly required by the package.")
        metadata = self.registry_metadata
        if metadata is not None and "postprocessing" in metadata.details:
            from piriview.ai.postprocessing import PostprocessingRecipe
            processing = metadata.details["postprocessing"]
            recipe = PostprocessingRecipe.from_dict(processing.get("recipe"))
            if len(self.components) != 1 or recipe != (self.components[0].postprocessing or PostprocessingRecipe()):
                raise issue("registry_postprocessing_mismatch", "/extensions", "Registry recipe must match the component deployment recipe.")
            if processing.get("recipe_sha256") != recipe.fingerprint:
                raise issue("registry_postprocessing_mismatch", "/extensions", "Registry postprocessing fingerprint is inconsistent.")
            deployed = metadata.details["deployment"].get("postprocessing")
            if deployed is not None:
                deployed = require_object(deployed, "/extensions/deployment/postprocessing")
            if deployed is not None and (PostprocessingRecipe.from_dict(deployed.get("recipe")) != recipe
                    or deployed.get("recipe_sha256") != recipe.fingerprint
                    or deployed.get("position") != "after_engine_logical_output"):
                raise issue("registry_postprocessing_mismatch", "/extensions", "Deployment recipe or execution order is inconsistent.")
        if metadata is not None and any(c.adapter.adapter_id != metadata.backend_id for c in self.components):
            raise issue("registry_backend_mismatch", "/extensions", "Registry engine backend must match the model components.")
        if metadata is not None and "typed_io" in metadata.details:
            expected = [dict(task=c.task, inputs=[p.to_dict() for p in c.inputs],
                             outputs=[p.to_dict() for p in c.outputs]) for c in self.components]
            if thaw_json(metadata.details["typed_io"]) != expected:
                raise issue("registry_io_mismatch", "/extensions", "Registry typed I/O must match the logical component signatures.")
        _unique_names(self.components, "component_id", "/components", "component")
        artifacts = [item for component in self.components for item in component.artifacts]
        if metadata is not None and "artifacts" in metadata.details:
            declared = metadata.details["artifacts"]
            if "files" in declared and thaw_json(declared["files"]) != [a.to_dict() for a in artifacts]:
                raise issue("registry_artifact_mismatch", "/extensions", "Registry artifact metadata must match the package components.")
            if "model_fingerprint" in declared:
                from .common import record_digest
                if declared["model_fingerprint"] != record_digest([a.to_dict() for a in artifacts]):
                    raise issue("registry_artifact_mismatch", "/extensions", "Registry model fingerprint differs from the declared artifacts.")
        if len(artifacts) > MAX_ARTIFACTS:
            raise issue("limit_exceeded", "/components", f"Package exceeds {MAX_ARTIFACTS} artifacts.")
        _unique_names(artifacts, "artifact_id", "/components", "artifact")
        if any(not artifact.resolved for artifact in artifacts):
            raise issue("unresolved_artifact", "/components", "Installed packages require resolved artifacts.")
        if any(component.adapter.qualified_runtime_profile is None for component in self.components):
            raise issue("unresolved_runtime", "/components", "Installed packages require qualified runtime profiles.")
        folded_paths = [
            artifact.path.casefold() for artifact in artifacts if artifact.path is not None
        ]
        if len(set(folded_paths)) != len(folded_paths):
            raise issue("duplicate_artifact_path", "/components", "Artifact paths collide after case folding.")

    @classmethod
    def from_dict(cls, payload: Any) -> "ModelPackage":
        payload = require_object(payload)
        from piriview.ai.postprocessing import FEATURE
        features, ext = envelope(
            payload, cls.KIND,
            required={"package_id", "model_version", "display_name", "publisher_card", "components", "lineage"},
            supported_features={FEATURE},
        )
        return cls(
            record_identifier(payload["package_id"], "/package_id"),
            required_text(payload["model_version"], "/model_version", maximum=128),
            required_text(payload["display_name"], "/display_name"),
            PublisherCard.from_dict(payload["publisher_card"]),
            _tuple_models(payload["components"], ModelComponent, "/components", allow_empty=False),
            freeze_json(require_object(payload["lineage"], "/lineage"), "/lineage"),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "package_id": self.package_id,
            "model_version": self.model_version, "display_name": self.display_name,
            "publisher_card": self.publisher_card.to_dict(),
            "components": [item.to_dict() for item in self.components],
            "lineage": thaw_json(self.lineage),
        }
