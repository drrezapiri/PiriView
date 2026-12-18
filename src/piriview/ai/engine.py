"""Small PiriView-owned boundary between domain requests and AI engines."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from piriview.ai.contracts.common import record_identifier, required_text

LOCAL_NNUNET_ENGINE_ID = "local_nnunet"


@dataclass(frozen=True)
class AIEngineDescriptor:
    """Stable logical engine identity; contains no machine-specific paths."""

    engine_id: str
    display_name: str
    backend_ids: tuple[str, ...]
    lifecycle_actions: tuple[str, ...] = ("setup", "diagnose")
    description: str = ""
    supported_devices: tuple[str, ...] = ("cpu", "cuda")
    training: bool = True
    inference: bool = True
    cancellation: bool = True
    checkpoint_resume: bool = False
    source_url: str | None = None
    documentation_url: str | None = None

    def __post_init__(self):
        record_identifier(self.engine_id, "/engine_id")
        required_text(self.display_name, "/display_name", maximum=128)
        if type(self.backend_ids) is not tuple or not self.backend_ids or any(
                record_identifier(value, "/backend_ids") != value for value in self.backend_ids):
            raise ValueError("An AI engine must declare at least one valid backend identity")
        if (type(self.lifecycle_actions) is not tuple or
                set(self.lifecycle_actions) - {"setup", "diagnose", "install", "register", "remove"} or
                len(set(self.lifecycle_actions)) != len(self.lifecycle_actions)):
            raise ValueError("Declare only implemented engine lifecycle actions")
        if len(set(self.backend_ids)) != len(self.backend_ids):
            raise ValueError("AI engine backend identities must be unique")
        if not self.supported_devices or len(set(self.supported_devices)) != len(self.supported_devices):
            raise ValueError("Declare distinct supported compute device types")
        for kind in self.supported_devices:
            record_identifier(kind, "/supported_devices")


@dataclass(frozen=True)
class AIEngineStatus:
    """Transient local readiness summary; never part of a TRAIN pipeline."""

    engine_id: str
    display_name: str
    ready: bool
    environment: str | None
    message: str
    state: str = "needs_setup"
    version: str | None = None
    details: str | None = None
    installation: str | None = None
    last_diagnostic_at: str | None = None
    busy: bool = False


@runtime_checkable
class AIEngine(Protocol):
    """Minimum common surface needed by the current local engine registry."""

    @property
    def descriptor(self) -> AIEngineDescriptor: ...

    def status(self) -> AIEngineStatus: ...

    def capabilities(self) -> AIEngineCapabilities: ...

    def diagnose(self) -> str: ...


class AIEngineRegistry:
    """Explicit implemented-engine lookup; not a dynamic plugin framework."""

    def __init__(self, engines, *, default_engine_id):
        entries = {}
        for engine in engines:
            if not isinstance(engine, AIEngine):
                raise TypeError("Choose PiriView AIEngine implementations")
            engine_id = engine.descriptor.engine_id
            if engine_id in entries:
                raise ValueError(f"Duplicate AI engine identity: {engine_id}")
            entries[engine_id] = engine
        record_identifier(default_engine_id, "/default_engine_id")
        if default_engine_id not in entries:
            raise ValueError("The default AI engine must be registered")
        self._engines = entries
        self.default_engine_id = default_engine_id

    def resolve(self, engine_id, backend_id):
        engine = self._engines.get(engine_id)
        if engine is None:
            raise ValueError(f"PiriView AI engine is not available: {engine_id}")
        if backend_id not in engine.descriptor.backend_ids:
            raise ValueError(
                f"AI engine {engine_id} does not support backend {backend_id}")
        return engine

    def enumerate(self):
        return tuple(self._engines.values())

    def get(self, engine_id):
        try:
            return self._engines[engine_id]
        except KeyError as error:
            raise ValueError(f"Unknown AI engine: {engine_id}") from error

    def capabilities(self, engine_id):
        return self.get(engine_id).capabilities()

    def training_models(self, task=None, *, installed_only=False, dataset=None, pipeline=None):
        models = []
        for engine in self.enumerate():
            if installed_only and engine.status().state == "not_installed":
                continue
            catalog = getattr(engine, "configuration_catalog", None)
            choices = catalog(dataset, pipeline) if catalog and dataset is not None and pipeline is not None else getattr(engine, "training_models", lambda: ())()
            for model in choices:
                if model.engine_id != engine.descriptor.engine_id:
                    raise ValueError("Training model belongs to another engine")
                if model.backend_id not in engine.descriptor.backend_ids or any(m.engine_id == model.engine_id and m.model_id == model.model_id for m in models):
                    raise ValueError("Declare unique training models for supported engine backends")
                if task is None or model.capability.matches(task):
                    models.append(model)
        return tuple(models)

    def resolve_training_model(self, engine_id, model_id):
        self.get(engine_id)
        for model in self.training_models():
            if model.engine_id == engine_id and model.model_id == model_id:
                return model
        raise ValueError("Selected training model is not registered")

    def default_for(self, backend_id):
        return self.resolve(self.default_engine_id, backend_id)

    def inference_adapter(self, component, *, engine_id=None):
        return self.resolve_inference(component, engine_id=engine_id).inference_adapter()

    def resolve_inference(self, component, *, engine_id=None):
        """Existing model adapters imply a logical provider, never a Python path."""
        backend = component["adapter"]["id"]
        matches = [e for e in self.enumerate() if e.descriptor.inference
                   and backend in e.descriptor.backend_ids
                   and (engine_id is None or e.descriptor.engine_id == engine_id)]
        if len(matches) != 1:
            raise ValueError("Required AI inference engine is unavailable or ambiguous. Open AI → AI Engines.")
        return matches[0]


@dataclass(frozen=True)
class AIComputeDevice:
    device_id: str
    name: str
    memory_bytes: int | None = None


@dataclass(frozen=True)
class AIEngineCapabilities:
    """Session-only qualified hardware; a boundary for future recommendations."""
    cpu_available: bool = False
    cuda_devices: tuple[AIComputeDevice, ...] = ()
    checked: bool = False
    message: str = "Device qualification has not run in this session."
    supported_devices: tuple[str, ...] = ("cpu", "cuda")
    other_devices: tuple[AIComputeDevice, ...] = ()

    @property
    def available_devices(self):
        devices = ((AIComputeDevice("cpu", "CPU"),) if self.cpu_available else ()) + self.cuda_devices + self.other_devices
        return tuple(d for d in devices if d.device_id.split(":")[0] in self.supported_devices)

    def resolve(self, preference):
        if preference == "automatic":
            devices = self.available_devices
            if devices:
                return next((d for d in devices if d.device_id != "cpu"), devices[0])
        for device in self.available_devices:
            if device.device_id == preference:
                return device
        raise ValueError("Requested compute device is not qualified. Configure it in AI → AI Engines.")


def create_engine_registry(runtime_service):
    """Share exactly one registry per runtime/profile across management and TRAIN."""
    existing = getattr(runtime_service, "ai_engines", None)
    if existing is not None:
        return existing
    from piriview.ai.training.local_engine import LocalNNUNetEngine
    registry = AIEngineRegistry((LocalNNUNetEngine(runtime_service),),
                               default_engine_id=LOCAL_NNUNET_ENGINE_ID)
    if runtime_service is not None:
        runtime_service.ai_engines = registry
    return registry


@runtime_checkable
class AITrainingEngine(AIEngine, Protocol):
    """Backend-neutral live execution surface; launch records belong to providers."""

    def validate(self, dataset, pipeline): ...
    def prepare(self, operation, dataset, pipeline, cancel=None, **options): ...
    def start(self, launch, process_factory): ...
    def request_cancel(self, launch): ...
    def complete(self, launch, returncode): ...
    def read_output(self, launch, offset=0, *, limit=65536): ...


@runtime_checkable
class AIEngineProvider(AIEngine, Protocol):
    """Controlled built-ins supply lifecycle plus their own execution adapter.

    Future providers register explicitly with AIEngineRegistry. This contract
    performs no folder discovery or dynamic Python/plugin loading.
    """

    def installation_info(self) -> dict: ...
    def install(self, *, directory=None, variant="cpu", cancel=None, progress=None): ...
    def register_existing(self, location, *, trusted=False): ...
    def remove(self, *, confirmed=False): ...

    def training_adapter(self) -> AITrainingEngine | None: ...
    def inference_adapter(self): ...

    def read_output(self, launch, offset=0, *, limit=65536): ...

    def deployment_strategies(self): ...
    def recommended_deployment(self, folds): ...
    def inspect_fold_result(self, dataset, pipeline, ownership): ...
    def deployment_bundle(self, dataset, folds, strategy, selected): ...
