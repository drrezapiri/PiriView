"""AUG-07 serializable configuration and controlled operation registry (no UI)."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
import math
from types import MappingProxyType
from uuid import uuid4

from piriview.ai.contracts.common import canonical_json, freeze_json, thaw_json

MAPPING_VERSION = "piriview.aug07.scipy.v1"
MODES = {"engine_default": "Engine default", "none": "None", "custom": "Custom recipe"}


@dataclass(frozen=True)
class Parameter:
    key: str
    name: str
    default: tuple[float, float]
    minimum: float
    maximum: float
    unit: str = ""


@dataclass(frozen=True)
class OperationDefinition:
    operation_id: str
    name: str
    category: str
    affects: tuple[str, ...]
    parameters: tuple[Parameter, ...]
    probability: float
    supported_types: tuple[str, ...] = ("image", "segmentation")
    backend: str = MAPPING_VERSION


class OperationRegistry:
    """Explicit trusted built-ins; future providers register descriptors and executors."""

    def __init__(self, definitions):
        self._definitions = {}
        for definition in definitions:
            if definition.operation_id in self._definitions:
                raise ValueError("Duplicate augmentation operation ID")
            self._definitions[definition.operation_id] = definition

    def definitions(self):
        return tuple(self._definitions.values())

    def get(self, operation_id):
        if not isinstance(operation_id, str):
            raise ValueError("Operation ID must be text")
        try:
            return self._definitions[operation_id]
        except KeyError as error:
            raise ValueError(
                f"Unsupported augmentation operation: {operation_id}"
            ) from error


def _definition(key, name, category, parameter, default, bounds, probability, unit=""):
    return OperationDefinition(
        key,
        name,
        category,
        ("image", "segmentation") if category == "Geometric" else ("image",),
        (
            Parameter(
                parameter,
                parameter.replace("_", " ").capitalize(),
                default,
                *bounds,
                unit,
            ),
        ),
        probability,
    )


OPERATIONS = OperationRegistry(
    (
        _definition(
            "rotation",
            "Rotation",
            "Geometric",
            "degrees",
            (-15, 15),
            (-180, 180),
            0.2,
            "°",
        ),
        _definition(
            "scaling", "Scaling", "Geometric", "factor", (0.9, 1.1), (0.1, 3), 0.2
        ),
        _definition(
            "gaussian_noise",
            "Gaussian noise",
            "Intensity",
            "standard_deviation",
            (0, 0.1),
            (0, 10),
            0.1,
        ),
        _definition(
            "gaussian_blur",
            "Gaussian blur",
            "Intensity",
            "sigma",
            (0.5, 1),
            (0, 10),
            0.2,
            "voxels",
        ),
        _definition(
            "brightness",
            "Brightness adjustment",
            "Intensity",
            "multiplier",
            (0.75, 1.25),
            (0.01, 10),
            0.15,
        ),
        _definition(
            "contrast",
            "Contrast adjustment",
            "Intensity",
            "factor",
            (0.75, 1.25),
            (0.01, 10),
            0.15,
        ),
        _definition(
            "gamma",
            "Gamma adjustment",
            "Intensity",
            "gamma",
            (0.7, 1.5),
            (0.01, 10),
            0.3,
        ),
        _definition(
            "low_resolution",
            "Low-resolution simulation",
            "Intensity",
            "scale",
            (0.5, 1),
            (0.1, 1),
            0.25,
        ),
    )
)


@dataclass(frozen=True)
class Operation:
    operation_id: str
    probability: float
    parameters: object
    enabled: bool = True

    def __post_init__(self):
        definition = OPERATIONS.get(self.operation_id)
        if (
            type(self.enabled) is not bool
            or type(self.probability) not in (int, float)
            or not math.isfinite(self.probability)
            or not 0 <= self.probability <= 1
        ):
            raise ValueError(
                "Probability must be between 0 and 1; enabled must be boolean"
            )
        parameters = thaw_json(self.parameters)
        if not isinstance(parameters, dict) or set(parameters) != {
            p.key for p in definition.parameters
        }:
            raise ValueError(f"{definition.name}: unsupported or missing parameters")
        for p in definition.parameters:
            bounds = parameters[p.key]
            if (
                not isinstance(bounds, (tuple, list))
                or len(bounds) != 2
                or any(
                    type(v) not in (float, int) or not math.isfinite(v) for v in bounds
                )
                or not p.minimum <= bounds[0] <= bounds[1] <= p.maximum
            ):
                raise ValueError(
                    f"{definition.name}: {p.name} requires an ordered range within {p.minimum}–{p.maximum} {p.unit}"
                )
        object.__setattr__(self, "parameters", freeze_json(parameters))

    @classmethod
    def defaults(cls, operation_id):
        d = OPERATIONS.get(operation_id)
        return cls(
            operation_id, d.probability, {p.key: list(p.default) for p in d.parameters}
        )

    def to_dict(self):
        return dict(
            operation_id=self.operation_id,
            enabled=self.enabled,
            probability=self.probability,
            parameters=thaw_json(self.parameters),
        )

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict) or set(value) != {
            "operation_id",
            "enabled",
            "probability",
            "parameters",
        }:
            raise ValueError("Invalid augmentation operation fields")
        return cls(**value)


@dataclass(frozen=True)
class AugmentationConfiguration:
    mode: str = "engine_default"
    recipe_id: str = field(default_factory=lambda: str(uuid4()))
    name: str = "Experiment recipe"
    recipe_version: int = 1
    operations: tuple[Operation, ...] = ()
    seed_mode: str = "automatic"
    seed: int | None = None
    mapping_version: str = MAPPING_VERSION

    def __post_init__(self):
        if self.mode not in MODES or self.seed_mode not in {"automatic", "explicit"}:
            raise ValueError("Unsupported augmentation mode or seed policy")
        if (
            not isinstance(self.recipe_id, str)
            or not 1 <= len(self.recipe_id) <= 128
            or not isinstance(self.name, str)
            or not self.name.strip()
            or len(self.name) > 128
        ):
            raise ValueError("Recipe identity and name require 1–128 characters")
        if (
            type(self.recipe_version) is not int
            or self.recipe_version < 1
            or self.mapping_version != MAPPING_VERSION
        ):
            raise ValueError("Unsupported augmentation recipe/mapping version")
        if (self.seed_mode == "automatic" and self.seed is not None) or (
            self.seed_mode == "explicit"
            and (type(self.seed) is not int or not 0 <= self.seed <= 2147483647)
        ):
            raise ValueError(
                "Explicit seed requires an integer from 0 to 2147483647; Automatic has no requested seed"
            )
        if (
            not isinstance(self.operations, tuple)
            or len(self.operations) > 64
            or any(not isinstance(o, Operation) for o in self.operations)
        ):
            raise ValueError("Recipe requires at most 64 ordered validated operations")

    @property
    def effective_seed(self):
        return (
            self.seed
            if self.seed_mode == "explicit"
            else int(
                sha256(("aug07:auto:" + self.recipe_id).encode()).hexdigest()[:8], 16
            )
            % 2147483648
        )

    def fold_seed(self, fold):
        if type(fold) is not int or not 0 <= fold <= 19:
            raise ValueError("Invalid augmentation fold index")
        return int(
            sha256(
                f"{self.mapping_version}:{self.effective_seed}:{fold}".encode()
            ).hexdigest()[:8],
            16,
        )

    @property
    def fingerprint(self):
        return sha256(canonical_json(self.to_dict())).hexdigest()

    def to_dict(self):
        return dict(
            mode=self.mode,
            recipe_id=self.recipe_id,
            name=self.name,
            recipe_version=self.recipe_version,
            operations=[o.to_dict() for o in self.operations],
            seed_mode=self.seed_mode,
            seed=self.seed,
            mapping_version=self.mapping_version,
        )

    @classmethod
    def from_dict(cls, value):
        if (
            not isinstance(value, dict)
            or set(value)
            != {
                "mode",
                "recipe_id",
                "name",
                "recipe_version",
                "operations",
                "seed_mode",
                "seed",
                "mapping_version",
            }
            or not isinstance(value["operations"], list)
        ):
            raise ValueError("Invalid augmentation recipe fields")
        return cls(
            **{
                **value,
                "operations": tuple(
                    Operation.from_dict(o) for o in value["operations"]
                ),
            }
        )


def operation_summary(operation):
    d = OPERATIONS.get(operation.operation_id)
    params = ", ".join(
        f"{p.name}: {operation.parameters[p.key][0]:g}–{operation.parameters[p.key][1]:g} {p.unit}".strip()
        for p in d.parameters
    )
    return f"{d.name} · p={operation.probability:g} · {params}" + (
        " · Disabled" if not operation.enabled else ""
    )


def summary(configuration):
    if configuration is None:
        return "Engine default (legacy configuration; augmentation provenance not recorded)"
    lines = [
        f"Mode: {MODES[configuration.mode]}",
        f"Recipe: {configuration.name}",
        f"Seed: {configuration.effective_seed} ({configuration.seed_mode})",
    ]
    if configuration.mode == "none":
        lines.append("No stochastic training-time augmentation")
    elif configuration.mode == "custom":
        lines.extend(
            f"{i + 1}. {operation_summary(o)}"
            for i, o in enumerate(configuration.operations)
        )
        if not configuration.operations:
            lines.append(
                "Empty custom recipe: no stochastic training-time augmentation"
            )
    else:
        lines.append(
            "Use the selected engine’s native recommended augmentation; inspect its effective configuration in Details and startup logs."
        )
    return "\n".join(lines)


def provenance(configuration):
    if configuration is None:
        return dict(status="Legacy / not recorded")
    return dict(
        configuration=configuration.to_dict(),
        fingerprint=configuration.fingerprint,
        effective_seed=configuration.effective_seed,
        summary=summary(configuration),
        determinism="Reproducible configuration and seed inputs; not universal bitwise GPU determinism. Worker scheduling/prefetch and stock checkpoint behavior can alter exact sample streams on resume.",
    )


class PresetStore:
    """Configuration-only reusable user presets; snapshots never share mutable state."""

    BUILTINS = MappingProxyType(
        {
            "builtin.engine_default": AugmentationConfiguration(
                recipe_id="builtin.engine_default", name="Engine default"
            ),
            "builtin.none": AugmentationConfiguration(
                mode="none", recipe_id="builtin.none", name="None"
            ),
            "builtin.custom": AugmentationConfiguration(
                mode="custom",
                recipe_id="builtin.custom",
                name="Custom experiment recipe",
            ),
        }
    )

    def __init__(self, path):
        from pathlib import Path

        self.path = Path(path)

    def users(self):
        from piriview.ai.contracts.common import strict_json_loads
        from .folds import safe_path

        path = safe_path(self.path)
        if not path.exists():
            return {}
        if path.stat().st_size > 2 * 1024**2:
            raise ValueError("Augmentation presets exceed the supported size")
        value = strict_json_loads(path.read_bytes())
        if set(value) != {"schema_version", "presets"} or value["schema_version"] != 1:
            raise ValueError("Unsupported augmentation presets")
        return {
            k: AugmentationConfiguration.from_dict(v)
            for k, v in value["presets"].items()
        }

    def all(self):
        return {**self.BUILTINS, **self.users()}

    def save(self, configuration, preset_id=None):
        from .folds import atomic_json
        from piriview.ai.registry.locking import RegistryMutationLock

        if preset_id in self.BUILTINS:
            raise ValueError("Built-in presets are read-only")
        if not isinstance(configuration, AugmentationConfiguration):
            raise ValueError("Choose a validated augmentation preset")
        if preset_id is not None and (
            not isinstance(preset_id, str) or not preset_id.startswith("user.")
        ):
            raise ValueError("Invalid user preset ID")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with RegistryMutationLock(self.path.with_suffix(".lock"), timeout_seconds=0):
            values = self.users()
            if preset_id is None and len(values) >= 100:
                raise ValueError("At most 100 user augmentation presets")
            identity = preset_id or "user." + str(uuid4())
            values[identity] = configuration
            atomic_json(
                self.path,
                dict(
                    schema_version=1,
                    presets={k: v.to_dict() for k, v in values.items()},
                ),
            )
        return identity

    def load(self, preset_id):
        configuration = self.all()[preset_id]
        # The seed stays the same while snapshot identity is experiment-owned.
        return AugmentationConfiguration.from_dict(configuration.to_dict())

    def rename(self, preset_id, name):
        if preset_id in self.BUILTINS:
            raise ValueError("Built-in presets are read-only")
        self.save(replace(self.users()[preset_id], name=name), preset_id)

    def duplicate(self, preset_id, name):
        return self.save(
            replace(self.all()[preset_id], name=name, recipe_id=str(uuid4()))
        )

    def delete(self, preset_id):
        from .folds import atomic_json
        from piriview.ai.registry.locking import RegistryMutationLock

        if preset_id in self.BUILTINS:
            raise ValueError("Built-in presets are read-only")
        with RegistryMutationLock(self.path.with_suffix(".lock"), timeout_seconds=0):
            values = self.users()
            del values[preset_id]
            atomic_json(
                self.path,
                dict(
                    schema_version=1,
                    presets={k: v.to_dict() for k, v in values.items()},
                ),
            )
