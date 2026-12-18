"""Model-bound deterministic output processing; no training, workspace or Qt state.

Recipes address component-local logical outputs, never fold predictions. The
built-in operation registry is deliberately not an arbitrary plugin executor.
"""
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Callable
import math

from piriview.ai.contracts.common import freeze_json, record_digest, require_keys, require_object, thaw_json

FEATURE = "model_postprocessing_v1"
IMPLEMENTATION = "piriview.postprocessing.v1"
SPECIAL_LABEL_NAMES = frozenset({"background", "ignore", "ignored", "void"})


def _validate_lcc(parameters):
    if dict(parameters) != {"connectivity": "face", "tie_break": "first_raster"}:
        raise ValueError("LCC requires face connectivity and deterministic first-raster ties")


def _keep_largest(mask, parameters, event, spacing):
    from piriview.segmentation.postprocessing import process_binary
    return process_binary(mask, (1.,) * mask.ndim, "keep_largest", 1., 0., event)


@dataclass(frozen=True)
class OperationParameter:
    key: str
    name: str
    kind: str
    minimum: float
    maximum: float
    unit: str = ""


def _validate_parameters(parameters, defaults, editable):
    if set(parameters) != set(defaults):
        raise ValueError("Postprocessing parameters are missing or unsupported")
    for key, value in parameters.items():
        spec = next((p for p in editable if p.key == key), None)
        if spec is None:
            if value != defaults[key]:
                raise ValueError("Unsupported postprocessing policy: " + key)
        elif (type(value) is not int if spec.kind == "integer" else type(value) not in (int, float)):
            raise ValueError(spec.name + " requires a " + spec.kind + " value")
        elif not math.isfinite(value) or not spec.minimum <= value <= spec.maximum:
            raise ValueError(spec.name + " is outside its supported range")


def _shared(operation, *, size_key=None, size_scale=1., radius_key=None):
    def execute(mask, parameters, event, spacing):
        from piriview.segmentation.postprocessing import process_binary
        size = 0. if size_key is None else parameters[size_key] * size_scale
        radius = 1. if radius_key is None else parameters[radius_key]
        return process_binary(mask, spacing or (1.,) * mask.ndim, operation, radius, size, event)
    return execute


@dataclass(frozen=True)
class OperationDefinition:
    operation_id: str
    name: str
    version: int
    output_kinds: tuple[str, ...]
    dimensions: tuple[int, ...]
    default_parameters: Mapping
    validate_parameters: Callable
    execute_mask: Callable
    editable_parameters: tuple[OperationParameter, ...] = ()
    advanced: bool = False
    requires_spacing: bool = False


def _definition(operation_id, name, defaults, parameters, executor, *, dimensions=(2, 3), advanced=False, physical=False):
    return OperationDefinition(operation_id, name, 1, ("labelmap",), dimensions, MappingProxyType(defaults),
        lambda values: _validate_parameters(values, defaults, parameters), executor, parameters, advanced, physical)


DEFINITIONS = (OperationDefinition("keep_largest_component", "Keep largest connected component",
    1, ("labelmap",), (2, 3), MappingProxyType({"connectivity": "face", "tie_break": "first_raster"}),
    _validate_lcc, _keep_largest),
    _definition("keep_largest_components", "Keep largest N connected components",
        {"connectivity": "face", "tie_break": "first_raster", "number": 2},
        (OperationParameter("number", "Number to retain", "integer", 1, 128),), _shared("keep_largest_n", size_key="number")),
    _definition("remove_small_components", "Remove small components",
        {"connectivity": "face", "threshold": .2, "unit": "mL"},
        (OperationParameter("threshold", "Minimum component volume", "number", .000001, 1000., "mL"),),
        _shared("remove_small", size_key="threshold", size_scale=1000.), dimensions=(3,), physical=True),
    _definition("fill_holes", "Fill holes", {"connectivity": "face", "extent": "whole_output"}, (), _shared("fill_holes")),
    *(_definition(operation_id, name, {"radius_mm": 1., "unit": "mm", "distance": "euclidean", "outside": "background"},
        (OperationParameter("radius_mm", "Radius", "number", .001, 100., "mm"),),
        _shared(backend, radius_key="radius_mm"), advanced=advanced, physical=True)
      for operation_id, name, backend, advanced in (
          ("binary_opening", "Binary opening", "open", False),
          ("binary_closing", "Binary closing", "close", False),
          ("binary_erosion", "Erosion", "erode", True),
          ("binary_dilation", "Dilation", "dilate", True))),
    _definition("remove_small_components_voxels", "Remove small components (voxel count)",
        {"connectivity": "face", "threshold": 10, "unit": "voxels"},
        (OperationParameter("threshold", "Minimum component size", "integer", 1, 128 * 1024**2, "voxels"),),
        _shared("remove_small", size_key="threshold"), advanced=True),
)


def operation_definition(operation_id, version):
    for definition in DEFINITIONS:
        if definition.operation_id == operation_id and definition.version == version:
            return definition
    raise ValueError("Postprocessing operation or version is unavailable: " + str(operation_id))


@dataclass(frozen=True)
class PostprocessingOperation:
    output: str
    labels: tuple[int, ...]
    operation_id: str = "keep_largest_component"
    version: int = 1
    enabled: bool = True
    parameters: Mapping = field(default_factory=lambda: MappingProxyType(
        {"connectivity": "face", "tie_break": "first_raster"}))

    def __post_init__(self):
        if (not isinstance(self.output, str) or not self.output.strip() or len(self.output) > 128
                or type(self.version) is not int or type(self.enabled) is not bool
                or type(self.labels) is not tuple or not 1 <= len(self.labels) <= 64
                or any(type(v) is not int or not 1 <= v <= 65535 for v in self.labels)
                or len(set(self.labels)) != len(self.labels)):
            raise ValueError("Choose a declared output and distinct foreground labels")
        operation_definition(self.operation_id, self.version).validate_parameters(self.parameters)
        object.__setattr__(self, "parameters", freeze_json(self.parameters))

    def to_dict(self):
        return dict(operation_id=self.operation_id, version=self.version, enabled=self.enabled,
                    output=self.output, labels=list(self.labels), parameters=thaw_json(self.parameters))

    @classmethod
    def from_dict(cls, value):
        value = require_object(value)
        require_keys(value, required={"operation_id", "version", "enabled", "output", "labels", "parameters"})
        if not isinstance(value["labels"], (list, tuple)):
            raise ValueError("Postprocessing labels must be an array")
        return cls(value["output"], tuple(value["labels"]), value["operation_id"],
                   value["version"], value["enabled"], require_object(value["parameters"]))


@dataclass(frozen=True)
class PostprocessingRecipe:
    operations: tuple[PostprocessingOperation, ...] = ()
    recipe_version: int = 1
    implementation: str = IMPLEMENTATION

    def __post_init__(self):
        if (type(self.recipe_version) is not int or self.recipe_version != 1
                or self.implementation != IMPLEMENTATION
                or type(self.operations) is not tuple or len(self.operations) > 32
                or any(type(o) is not PostprocessingOperation for o in self.operations)):
            raise ValueError("Unsupported postprocessing recipe/version")

    @property
    def active(self):
        return any(o.enabled for o in self.operations)

    @property
    def fingerprint(self):
        return record_digest(self.to_dict())

    def to_dict(self):
        return dict(schema_version=1, recipe_version=self.recipe_version,
                    implementation=self.implementation, operations=[o.to_dict() for o in self.operations])

    @classmethod
    def from_dict(cls, value):
        if value is None:
            return cls()
        value = require_object(value)
        require_keys(value, required={"schema_version", "recipe_version", "implementation", "operations"})
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError("Unsupported postprocessing schema")
        if not isinstance(value["operations"], (tuple, list)):
            raise ValueError("Postprocessing operations must be an ordered array")
        return cls(tuple(PostprocessingOperation.from_dict(o) for o in value["operations"]),
                   value["recipe_version"], value["implementation"])

    def validate_outputs(self, outputs):
        declared = {p.name: p for p in outputs}
        for operation in self.operations:
            port = declared.get(operation.output)
            definition = operation_definition(operation.operation_id, operation.version)
            if (port is None or port.kind.value not in definition.output_kinds
                    or port.spatial_dimensions not in definition.dimensions):
                raise ValueError("Postprocessing target output is missing or incompatible")
            allowed = {label.value for label in port.labels
                       if label.value != 0 and label.name.strip().casefold() not in SPECIAL_LABEL_NAMES}
            if not set(operation.labels) <= allowed:
                raise ValueError("Postprocessing target label is missing, background or protected")


def recipe_summary(recipe, outputs=(), *, concise=False):
    if not recipe.active:
        return "None" if not recipe.operations else "None (operations disabled)"
    names = {p.name: {v.value: v.name for v in p.labels} for p in outputs}
    rows = []
    for operation in recipe.operations:
        if not operation.enabled:
            continue
        definition = operation_definition(operation.operation_id, operation.version)
        values = [f"{p.name}: {operation.parameters[p.key]:g}" + (" " + p.unit if p.unit else "") for p in definition.editable_parameters]
        rows.append(definition.name + (" (" + ", ".join(values) + ")" if values else "") + " — "
                    + operation.output + ": " + ", ".join(names.get(operation.output, {}).get(v, str(v)) for v in operation.labels))
    if concise and len(rows) > 3:
        rows = rows[:3] + [f"… {len(rows) - 3} more; Review shows the complete ordered recipe"]
    return (f"{len([o for o in recipe.operations if o.enabled])} operations\n" if len(rows) > 1 else "") + "\n".join(rows)


def spatial_spacing(affine):
    """Physical z/y/x spacing; shared morphology requires an orthogonal mm grid."""
    import numpy as np
    from piriview.ai.execution.geometry import validated_affine
    matrix = validated_affine(affine)
    axes = matrix[:3, :3][:, ::-1]
    spacing = np.linalg.norm(axes, axis=0)
    if not np.allclose((axes / spacing).T @ (axes / spacing), np.eye(3), atol=1e-6, rtol=0):
        raise ValueError("Physical postprocessing requires an orthogonal mask grid; sheared geometry is unsupported")
    return tuple(float(v) for v in spacing)


def apply_array(values, recipe, output, cancel=None, *, spacing=None):
    """Return a new integer mask for active operations; never change the raw input.

    Labels are processed independently. Unrelated, negative/ignore and special
    values are untouched. Shared processing owns 4/6 connectivity and raster ties.
    """
    import numpy as np
    from threading import Event
    from piriview.segmentation.effects import check_cancel
    from piriview.segmentation.processing_memory import require_memory

    event = cancel if cancel is not None else Event()
    check_cancel(event)
    source = np.asarray(values)
    if (source.ndim not in (2, 3) or source.dtype.kind not in "iu"
            or not all(n > 0 for n in source.shape)):
        raise ValueError("Postprocessing requires a bounded 2D/3D integer segmentation")
    selected = tuple(o for o in recipe.operations if o.enabled and o.output == output)
    if not selected:
        return source
    # This API returns one private mutable worker result. Immutable publication
    # belongs to its caller; no second integer volume is allocated here.
    require_memory(source.nbytes + 2*source.size + min(source.size,65536)*3,
                   "Model post-processing output and label selections")
    result = source.copy()
    for operation in selected:
        definition = operation_definition(operation.operation_id, operation.version)
        if source.ndim not in definition.dimensions:
            raise ValueError("Postprocessing dimensionality is unsupported")
        if definition.requires_spacing and (spacing is None or len(spacing) != source.ndim
                or any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in spacing)):
            raise ValueError("Physical postprocessing requires finite positive mask spacing in millimetres")
        for value in operation.labels:
            mask = result == value
            kept = definition.execute_mask(mask, operation.parameters, event, spacing if definition.requires_spacing else None)
            if kept.dtype.kind != "b" or kept.shape != source.shape:
                raise ValueError("Postprocessing operation changed the output shape/type")
            for start in range(0,result.size,65536):
                check_cancel(event)
                end=min(start+65536,result.size)
                block=result.reshape(-1)[start:end]
                before=mask.reshape(-1)[start:end]
                after=kept.reshape(-1)[start:end]
                allowed=(block==0)|before
                block[before & ~after]=0
                block[after & allowed]=value
            del block,before,after,allowed,mask,kept
    check_cancel(event)
    return result


def apply_prediction(raw, component, cancel=None):
    """One adapter-combined logical prediction -> one final prediction + evidence."""
    from piriview.ai.contracts.package import ModelComponent
    from piriview.ai.execution.geometry import content_digest
    typed = ModelComponent.from_dict(component, "/component")
    recipe = typed.postprocessing or PostprocessingRecipe()
    if not recipe.active:
        return raw, None
    # Current execution adapters declare one output. Recipe contracts themselves
    # validate multiple named outputs and never introduce additional public ports.
    if len(typed.outputs) != 1:
        raise ValueError("This inference adapter does not support multiple output transports")
    port = typed.outputs[0]
    needs_spacing = any(o.enabled and operation_definition(o.operation_id, o.version).requires_spacing for o in recipe.operations)
    if port.spatial_dimensions == 2:
        if raw.values.shape[0] != 1:
            raise ValueError("Selected-slice output must contain exactly one source plane")
        plane_spacing = spatial_spacing(raw.affine)[1:] if needs_spacing else None
        values = apply_array(raw.values[0], recipe, port.name, cancel,
                             spacing=plane_spacing)[None]
    else:
        spacing = spatial_spacing(raw.affine) if needs_spacing else None
        values = apply_array(raw.values, recipe, port.name, cancel, spacing=spacing)
    final = raw.with_labels(values, [v.value for v in port.labels],
                            require_foreground=typed.empty_prediction_policy == "failure")
    evidence = dict(recipe=recipe.to_dict(), recipe_sha256=recipe.fingerprint,
                    implementation=IMPLEMENTATION, position="after_engine_logical_output",
                    raw_content_sha256=content_digest(raw.values), final_content_sha256=content_digest(final.values))
    return final, evidence
