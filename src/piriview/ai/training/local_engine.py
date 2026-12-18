"""PiriView Local nnU-Net Engine over one configured local Python environment."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from piriview.ai.engine import (
    LOCAL_NNUNET_ENGINE_ID,
    AIComputeDevice,
    AIEngineCapabilities,
    AIEngineDescriptor,
    AIEngineStatus,
)

from .nnunet import NNUNetBackendAdapter, NNUNetWorkspace, worker_request
from .pipeline import BACKEND_ID

ENGINE_ID = LOCAL_NNUNET_ENGINE_ID
DISPLAY_NAME = "Local nnU-Net"
WORKER = Path(__file__).with_name("worker.py").resolve()
EPOCH_LINE = re.compile(
    r"(?m)^(?:\d{4}-\d\d-\d\d[^\n]*?: )?Epoch[ \t]+(\d+)[ \t]*\r?\n"
)


def _file_sha256(path):
    digest = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class LocalNNUNetEnvironment:
    """Resolved machine-local environment; deliberately absent from TRAIN JSON."""

    interpreter: Path
    executable_sha256: str
    preprocess_executable: Path
    train_executable: Path
    profile_id: str | None = None


@dataclass(frozen=True)
class LocalNNUNetLaunch:
    operation: str
    workspace: NNUNetWorkspace
    settings: object
    interpreter: Path
    argv: tuple[str, ...]
    environment: dict[str, str]
    log_start_offset: int = 0
    resolved_device: str = "cpu"


class LocalNNUNetEngine:
    """First concrete PiriView AI engine; owns local nnU-Net execution details."""

    descriptor = AIEngineDescriptor(
        ENGINE_ID, DISPLAY_NAME, (BACKEND_ID,),
        ("install", "register", "diagnose", "remove"),
        description="Local image-segmentation training and inference using nnU-Net v2.",
        checkpoint_resume=True,
        source_url="https://github.com/MIC-DKFZ/nnUNet",
        documentation_url="https://github.com/MIC-DKFZ/nnUNet/blob/master/documentation/getting-started/installation-and-setup.md")

    def __init__(self, runtime_service, *, backend=None):
        self.runtime_service = runtime_service
        self.backend = backend or NNUNetBackendAdapter()
        self._fingerprint_cache = None
        self._results_cache = {}
        self._deployment_cache = {}
        self._catalog_cache = {}
        from piriview.ai.engine_installation import LocalNNUNetInstallation
        self.installation = LocalNNUNetInstallation(runtime_service, ENGINE_ID)
        self.installation.adopt()

    def installation_info(self):
        record = self.installation.read()
        jobs = getattr(self.runtime_service, "jobs", lambda: ())()
        return {**self.installation.metadata(), "registration": record,
                "default_directory": None if self.installation.root is None else str(self.installation.default_directory),
                "installation_log": str(Path(record["location"]) / "installation.log") if record and record["ownership"] == "managed" else None,
                "diagnostic_jobs": [{"operation": j.operation, "state": j.state, "message": j.message, "result": j.result} for j in jobs[:5]]}

    def install(self, **options):
        return self.installation.install(self, **options)

    def register_existing(self, location, *, trusted=False):
        return self.installation.register(location, trusted=trusted, engine=self)

    def remove(self, *, confirmed=False):
        return self.installation.remove(confirmed=confirmed)

    def training_models(self):
        from .nnunet_catalog import descriptor, SUPPORTED
        return tuple(descriptor(ENGINE_ID, name) for name in SUPPORTED)

    def configuration_catalog(self, dataset, pipeline):
        from .nnunet_catalog import catalog
        return catalog(self, dataset, pipeline)

    def refresh_configuration_catalog(self, dataset, pipeline):
        self._catalog_cache.clear()
        return self.configuration_catalog(dataset, pipeline)

    def _configuration(self):
        return (
            None
            if self.runtime_service is None
            else self.runtime_service.configuration()
        )

    def _check_launchers(self, interpreter, commands):
        if os.name != "nt":
            return
        # pip's Windows entrypoints embed an interpreter locator. Relocation can
        # leave a working launcher executing an unrelated, unqualified Python.
        for command in commands:
            if command.stat().st_size > 2 * 1024**2:
                raise ValueError(
                    "nnU-Net launcher exceeds the supported entrypoint size"
                )
            directives = [
                line.decode("utf-8").removeprefix("#!").strip().strip('"')
                for line in re.findall(rb"#![^\r\n]+", command.read_bytes())
                if b"python" in line.lower()
            ]
            if (
                len(directives) != 1
                or Path(directives[0]).resolve() != interpreter.resolve()
            ):
                raise ValueError(
                    "nnU-Net launcher does not use the configured Python. "
                    "Reinstall nnunetv2 in this runtime and run Diagnose / Test."
                )

    def capabilities(self):
        reader = getattr(self.runtime_service, "device_qualification", None)
        result = reader() if reader is not None else None
        hardware = None if result is None else result.get("hardware")
        if hardware is None:
            return AIEngineCapabilities()
        return AIEngineCapabilities(
            hardware["cpu_available"],
            tuple(
                AIComputeDevice(item["device_id"], item["name"], item["memory_bytes"])
                for item in hardware["cuda_devices"]
            ),
            True,
            "; ".join(hardware["errors"])
            or "Framework device checks passed; model fit is separate.",
        )

    def status(self):
        return replace(self._status(), busy=getattr(self.runtime_service, "engine_busy", lambda: False)())

    def _status(self):
        record = self.installation.read()
        if record is not None:
            if record["state"] in {"installing", "failed", "cancelled"}:
                # After a crashed owner, Installing is recoverable setup, not Ready.
                busy = getattr(self.runtime_service, "engine_busy", lambda: False)()
                state = "installing" if record["state"] == "installing" and busy else "broken"
                return AIEngineStatus(ENGINE_ID, DISPLAY_NAME, False, record["interpreter"], record.get("error", "Incomplete managed installation; remove and install again."), state, installation=record["ownership"])
            if not Path(record["interpreter"]).is_file():
                return AIEngineStatus(ENGINE_ID, DISPLAY_NAME, False, record["interpreter"], "Registered installation is unavailable. Re-link it in AI → AI Engines.", "unavailable", installation=record["ownership"])
        status = self._runtime_status()
        if record is not None:
            jobs = getattr(self.runtime_service, "jobs", lambda: ())()
            job = next((j for j in jobs if j.job_id == getattr(self.runtime_service, "device_check_job_id", None)), None)
            prior = record.get("last_diagnostic")
            if job and job.state in {"succeeded", "failed", "cancelled"} and (not prior or prior["job_id"] != job.job_id):
                self.installation.record_diagnostic(job)
                prior = self.installation.read().get("last_diagnostic")
            if job and job.state in {"queued", "preparing", "running", "validating", "cancelling"}:
                status = replace(status, ready=False, state="qualifying", message="Checking runtime and supported devices…")
            status = replace(status, installation=record["ownership"], last_diagnostic_at=None if not prior else prior["at"], version=status.version or (None if not prior else (prior.get("result") or {}).get("versions", {}).get("nnunetv2")))
        return status

    def _runtime_status(self):
        configuration = self._configuration()
        help_text = (
            "Local nnU-Net engine is not ready. Configure it in AI → AI Engines."
        )
        if configuration is None:
            return AIEngineStatus(
                ENGINE_ID, DISPLAY_NAME, False, None, help_text, "not_installed"
            )
        interpreter = Path(configuration.get("interpreter", ""))
        from piriview.ai.engine_installation import command_paths
        commands = command_paths(interpreter)
        installed = (
            interpreter.is_absolute()
            and interpreter.is_file()
            and all(
                command.is_file() for command in commands
            )
        )
        failure = None
        if installed:
            info = interpreter.stat()
            signature = (
                str(interpreter),
                info.st_mtime_ns,
                info.st_size,
                configuration.get("executable_sha"),
            )
            if (
                self._fingerprint_cache is None
                or self._fingerprint_cache[0] != signature
            ):
                self._fingerprint_cache = (
                    signature,
                    _file_sha256(interpreter) == configuration.get("executable_sha"),
                )
            installed = self._fingerprint_cache[1]
            try:
                self._check_launchers(
                    interpreter,
                    commands,
                )
            except (ValueError, OSError) as error:
                failure = str(error)
                installed = False
        if not installed:
            return AIEngineStatus(
                ENGINE_ID,
                DISPLAY_NAME,
                False,
                str(interpreter),
                help_text,
                "broken",
                details=failure
                or "Interpreter fingerprint or required nnU-Net command files do not match.",
            )
        capabilities = self.capabilities()
        result = getattr(self.runtime_service, "device_qualification", lambda: None)()
        version = None if result is None else result.get("versions", {}).get("nnunetv2")
        state = ("warning" if result and result.get("hardware", {}).get("errors") else "ready") if capabilities.available_devices else "needs_setup"
        # Distinguish a current failed check from an untested installation.
        for job in getattr(self.runtime_service, "jobs", lambda: ())():
            if job.job_id == getattr(self.runtime_service, "device_check_job_id", None):
                if job.result:
                    version = job.result.get("versions", {}).get("nnunetv2")
                if job.state == "failed":
                    state = "broken"
                elif job.state == "succeeded" and job.result and job.result.get("framework_check") == "unavailable":
                    state = "broken"
                break
        return AIEngineStatus(
            ENGINE_ID,
            DISPLAY_NAME,
            bool(capabilities.available_devices),
            str(interpreter),
            "Ready" if capabilities.available_devices else help_text,
            state,
            version,
        )

    def diagnose(self):
        if self.runtime_service is None:
            raise ValueError("Configure Local nnU-Net in AI → AI Engines first.")
        return self.runtime_service.submit(
            "runtime.qualify_devices", timeout_seconds=60
        )

    def ensure_diagnostics(self):
        """Automatically inspect the already trusted runtime once in this session."""
        if self._configuration() is None or self.capabilities().checked:
            return
        if getattr(self.runtime_service, "device_check_job_id", None) is not None:
            return
        self.diagnose()

    def resolve_device(self, preference):
        return self.capabilities().resolve(preference)

    def training_adapter(self):
        return self

    def inference_adapter(self):
        """Inference reuses the same configured runtime/process owner as TRAIN."""
        return self.runtime_service

    @staticmethod
    def read_output(launch, offset=0, *, limit=65536):
        """Incremental stdout/stderr tail while execution is alive; no Qt dependency."""
        path = launch.workspace.log_path
        if path.is_symlink() or not path.is_file():
            return "", offset
        if type(offset) is not int or offset < 0 or not 1 <= limit <= 65536:
            raise ValueError("Invalid engine output cursor")
        with path.open("rb") as stream:
            size = path.stat().st_size
            stream.seek(0 if offset > size else offset)
            data = stream.read(limit)
            import codecs

            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            text = decoder.decode(data)
            pending, _ = decoder.getstate()
            return text, stream.tell() - len(pending)

    def request_cancel(self, launch):
        marker = launch.workspace.root / "cancel.request"
        if marker.is_symlink():
            raise ValueError("TRAIN cancellation marker cannot be a symbolic link")
        marker.write_text("cancel", encoding="ascii")

    def resolve_environment(self):
        configuration = self._configuration()
        if configuration is None:
            raise ValueError(
                "Local nnU-Net engine is not ready. Configure it in AI → AI Engines."
            )
        interpreter = Path(configuration.get("interpreter", ""))
        expected_sha = configuration.get("executable_sha")
        if (
            not interpreter.is_absolute()
            or not interpreter.is_file()
            or _file_sha256(interpreter) != expected_sha
        ):
            raise ValueError(
                "The configured AI Python environment changed; configure it again"
            )
        from piriview.ai.engine_installation import command_paths
        plan, train = command_paths(interpreter)
        if not plan.is_file() or not train.is_file():
            raise ValueError(
                "The PiriView Local nnU-Net environment does not provide preprocessing and training commands"
            )
        self._check_launchers(interpreter, (plan, train))
        return LocalNNUNetEnvironment(
            interpreter, expected_sha, plan, train, configuration.get("profile_id")
        )

    def validate(self, dataset, pipeline):
        environment = self.resolve_environment()
        binding, recipe, settings = self.backend.validate(dataset, pipeline)
        model = next(m for m in self.training_models() if m.configuration == settings.configuration)
        from piriview.ai.contracts.preparation import ExperimentOptions
        from piriview.ai.experiments.state import ExperimentConfiguration
        from piriview.ai.training_models import effective_task

        options = ExperimentOptions(
            recipe,
            binding.cases,
            binding.seed,
            binding.patient_groups_reviewed,
            settings.output_directory,
            settings.device,
            binding.undeclared_references_reviewed,
            binding.fold_plan,
        )
        task = effective_task(ExperimentConfiguration(dataset, options, pipeline))
        if not model.capability.matches(task) or settings.model_id not in (
            None,
            model.model_id,
        ):
            raise ValueError(
                "The selected task/model is not compatible with Local nnU-Net"
            )
        self.resolve_device(settings.device)
        return binding, recipe, settings, environment

    def training_identity(self, dataset, pipeline):
        """Runtime/backend representation identity for checkpoint compatibility."""
        settings = self.backend.validate(dataset, pipeline)[2]
        version = self.status().version
        qualification = (
            getattr(self.runtime_service, "device_qualification", lambda: None)() or {}
        )
        return dict(
            version=version,
            runtime_versions=qualification.get("versions", {}),
            representation=self.backend.preprocessing_fingerprint(
                dataset, pipeline, version
            ),
            revision=settings.preprocessing_revision,
        )

    @staticmethod
    def training_capabilities():
        return dict(checkpoint_discovery=True, resume=True)

    @staticmethod
    def deployment_strategies():
        from .nnunet_results import STRATEGIES
        return STRATEGIES

    @staticmethod
    def output_signature(dataset, pipeline):
        """Declared logical output, independent of artifacts or deployment folds."""
        from piriview.ai.contracts.package import PortSpec
        from .pipeline import read_single_model_pipeline
        _, recipe, settings = read_single_model_pipeline(pipeline)
        selected = settings.representation_mode == "selected_slices"
        return (PortSpec.from_dict(dict(name="segmentation", kind="labelmap", required=True,
                    spatial_dimensions=2 if selected else 3, labels=[dict(value=0, name="background"),
                    *[dict(value=i, name=name) for i, name in enumerate(recipe.labels, 1)]],
                    geometry="same_as:image", coverage="whole_input" if not selected else "single_slice"), "/outputs/0"),)

    def validation_prediction_pairs(self, dataset, folds):
        """Exact native validation files only; no folder guesses or summary paths."""
        from .nnunet import _safe_folder_name
        from .pipeline import read_single_model_pipeline
        from .folds import safe_path
        from piriview.ai.postprocessing_evaluation import ValidationPair
        pairs = []
        for fold in folds:
            if fold.record["state"] != "completed":
                continue
            binding, _, settings = read_single_model_pipeline(fold.pipeline)
            _, workspace, model = self._training_locations(dataset, fold.pipeline)
            reference_root = workspace / "nnUNet_preprocessed" / _safe_folder_name(settings) / "gt_segmentations"
            if not reference_root.is_dir():
                # Legacy non-shared TRAIN outputs retain native raw labels here.
                reference_root = workspace / "nnUNet_raw" / _safe_folder_name(settings) / "labelsTr"
            expected = {c.case_id for c in binding.cases if c.partition == "validation"}
            if settings.representation_mode == "selected_slices":
                from .nnunet import selected_manifest_path
                manifest = json.loads(selected_manifest_path(self, dataset, fold.pipeline).read_text(encoding="utf-8"))
                for case_id in expected:
                    for sample in manifest["case_mapping"]["case_samples"].get(case_id, ()):
                        name = sample["sample_id"] + ".nii.gz"
                        pairs.append(ValidationPair(fold.record["fold"], sample["sample_id"],
                            safe_path(model / "validation" / name), safe_path(reference_root / name)))
                continue
            for i, case in enumerate(dataset.snapshot.cases, 1):
                if case.case_id in expected:
                    name = f"pv_{i:04d}.nii.gz"
                    pairs.append(ValidationPair(fold.record["fold"], case.case_id,
                        safe_path(model / "validation" / name), safe_path(reference_root / name)))
        return tuple(pairs)

    @staticmethod
    def recommended_deployment(folds):
        """Incomplete plans require an explicit subset choice; never default Fold 0."""
        if folds and all(f.record["state"] == "completed" for f in folds):
            return "all_folds", sorted(f.record["fold"] for f in folds)
        return "all_folds", []

    def inspect_fold_result(self, dataset, pipeline, ownership):
        from copy import deepcopy
        from .nnunet_results import inspect, revision
        key = revision(self, dataset, pipeline, ownership)
        if key not in self._results_cache:
            if len(self._results_cache) >= 128:
                self._results_cache.clear()
            self._results_cache[key] = inspect(self, dataset, pipeline, ownership)
        return deepcopy(self._results_cache[key])

    def deployment_bundle(self, dataset, folds, strategy, selected):
        from .nnunet_results import bundle, revision
        if not selected:
            raise ValueError("Select a completed fold")
        bindings = [next(f for f in folds if f.record["fold"] == i) for i in sorted(selected)]
        key = (strategy, tuple(sorted(selected)), tuple((b.record["state"],
               revision(self, dataset, b.pipeline, b.ownership)) for b in bindings))
        if key not in self._deployment_cache:
            if len(self._deployment_cache) >= 128:
                self._deployment_cache.clear()
            self._deployment_cache[key] = bundle(self, dataset, folds, strategy, selected)
        return self._deployment_cache[key]

    def _training_locations(self, dataset, pipeline):
        from .nnunet import _safe_folder_name
        from .pipeline import read_single_model_pipeline

        settings = read_single_model_pipeline(pipeline)[2]
        root = Path(settings.output_directory)
        if settings.preprocessing_directory:
            source_name = self.backend.preprocessing_fingerprint(
                dataset, pipeline, self.status().version
            )
        elif settings.preprocessing_source:
            source_name = Path(settings.preprocessing_source).name
        else:
            source_name = None
        workspace = root / "representations" / source_name if source_name else root
        plans = settings.plans_identifier
        if settings.batch_size is not None or settings.epochs is not None:
            plans = (
                f"PiriViewBatch{settings.batch_size}"
                if settings.batch_size is not None
                else "PiriView"
            )
            if settings.epochs is not None:
                plans += f"Epochs{settings.epochs}"
        model = (
            workspace
            / "nnUNet_results"
            / _safe_folder_name(settings)
            / f"{settings.trainer}__{plans}__{settings.configuration}"
            / f"fold_{settings.fold}"
        )
        return root, workspace, model

    def inspect_training(self, dataset, pipeline, ownership):
        """Discover only safe engine-owned checkpoints; no torch/pickle imports in UI."""
        import zipfile

        from .folds import safe_path

        root, workspace, model = self._training_locations(dataset, pipeline)
        marker = safe_path(root / "fold-owner.json")
        info = dict(
            checkpoint=None,
            epoch=None,
            log_path=None,
            artifacts=[],
            completed_artifacts=[],
        )
        try:
            owned = (
                marker.is_file()
                and marker.stat().st_size <= 32768
                and json.loads(marker.read_text()) == ownership
            )
        except (OSError, ValueError):
            owned = False
        if not owned:
            return info
        log = safe_path(workspace / "nnunet.log")
        if log.is_file():
            info["log_path"] = str(log)
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 256 * 1024))
                matches = EPOCH_LINE.findall(stream.read().decode("utf-8", errors="replace"))
            if matches:
                info["epoch"] = int(matches[-1])
        for name in (
            "checkpoint_final.pth",
            "checkpoint_latest.pth",
            "checkpoint_best.pth",
        ):
            path = safe_path(model / name)
            if not path.is_file() or path.stat().st_size == 0:
                continue
            # PyTorch's normal checkpoint is a ZIP with a pickle metadata member.
            # Actual deserialization and trainer validation run only inside the owned
            # qualified worker. Refuse damaged/foreign files rather than falling back.
            try:
                with zipfile.ZipFile(path) as archive:
                    if not any(n.endswith("/data.pkl") for n in archive.namelist()):
                        continue
            except (OSError, zipfile.BadZipFile):
                continue
            sidecar = safe_path(path.with_suffix(".piriview.json"))
            if not sidecar.is_file() or sidecar.stat().st_size > 32768:
                continue
            try:
                evidence_record = json.loads(sidecar.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(evidence_record, dict):
                continue
            if (
                evidence_record.get("ownership") != ownership
                or evidence_record.get("filename") != path.name
                or evidence_record.get("size") != path.stat().st_size
                or evidence_record.get("sha256") != _file_sha256(path)
            ):
                continue
            evidence = dict(
                path=str(path),
                size=path.stat().st_size,
                sha256=evidence_record["sha256"],
                ownership=ownership,
            )
            if info["checkpoint"] is None:
                info["checkpoint"] = evidence
                if type(evidence_record.get("epoch")) is int:
                    info["epoch"] = max(info["epoch"] or 0, evidence_record["epoch"])
            info["artifacts"].append(str(path))
        if any(Path(p).name == "checkpoint_final.pth" for p in info["artifacts"]):
            info["completed_artifacts"] = [
                p for p in info["artifacts"] if Path(p).name != "checkpoint_latest.pth"
            ]
        return info

    def prepare(
        self, operation, dataset, pipeline, cancel=None, *, ownership=None, resume=None
    ):
        if operation not in {"plan", "preprocess", "train"}:
            raise ValueError("Unsupported TRAIN operation")
        binding, _, settings, resolved = self.validate(dataset, pipeline)
        if ownership is not None:
            from .folds import atomic_json, safe_path

            marker = safe_path(Path(settings.output_directory) / "fold-owner.json")
            if marker.exists() and json.loads(marker.read_text()) != ownership:
                raise ValueError(
                    "Fold output belongs to another experiment/configuration"
                )
            if resume is not None:
                actual = self.inspect_training(dataset, pipeline, ownership)[
                    "checkpoint"
                ]
                if actual != resume:
                    raise ValueError(
                        "Compatible checkpoint changed or is missing; resume refused"
                    )
            atomic_json(marker, ownership)
        resolved_device = self.resolve_device(settings.device).device_id
        version = self.status().version
        if settings.preprocessing_directory:
            workspace = self.backend.materialize(
                dataset, pipeline, cancel, backend_version=version
            )
        else:
            workspace = self.backend.materialize(dataset, pipeline, cancel)
        settings = replace(settings, device=resolved_device)
        if operation == "train":
            self.backend.require_preprocessed(workspace, settings)
            if workspace.shared_cache:
                workspace = self.backend.training_workspace(
                    workspace, settings, binding
                )
            self.backend.write_split(workspace, settings, binding)
            plans_identifier = self.backend.prepare_training_plan(workspace, settings)
        # Clear attempt-local request/results after resolving the private workspace,
        # never the shared cache. A cancelled attempt must be able to resume.
        for name in ("cancel.request", "result.json"):
            marker = workspace.root / name
            if marker.is_symlink():
                raise ValueError("TRAIN request/result cannot be a symbolic link")
            marker.unlink(missing_ok=True)
        executable = (
            resolved.preprocess_executable
            if operation in {"plan", "preprocess"}
            else resolved.train_executable
        )
        argv = (
            self.backend.preprocess_command(executable, settings)
            if operation in {"plan", "preprocess"}
            else self.backend.training_command(
                executable, settings, plans_identifier=plans_identifier
            )
        )
        if operation == "plan":
            argv.append("--no_pp")
        if resume is not None:
            argv.append("--c")
        from .nnunet_augmentation import snapshot as augmentation_snapshot
        augmentation = augmentation_snapshot(settings.augmentation, settings.fold) if operation == "train" else None
        representation = None
        if settings.representation_mode == "selected_slices":
            from .nnunet import selected_manifest_path
            manifest = json.loads(selected_manifest_path(self, dataset, pipeline).read_text(encoding="utf-8"))
            samples = manifest["case_mapping"]
            axis = {v["axis"] for values in samples["case_samples"].values() for v in values}
            if axis != {"axial"}:
                raise ValueError("Selected-slice training supports one axial source axis")
            representation = dict(mode="selected_slices", axis="axial",
                                  field_count=len(settings.slice_field_ids),
                                  training_samples=len(samples["train"]),
                                  validation_samples=len(samples["validation"]))
        worker_request(
            workspace.root / "request.json",
            operation,
            argv,
            epochs=settings.epochs if operation == "train" else None,
            resume_checkpoint=None if resume is None else resume["path"],
            ownership=ownership,
            augmentation=augmentation,
            representation=representation,
        )
        if operation == "train":
            from .folds import atomic_json, now
            if workspace.log_path.is_symlink():
                raise ValueError("TRAIN log cannot be a symbolic link")
            qualification = getattr(self.runtime_service, "device_qualification", lambda: None)() or {}
            atomic_json(workspace.root / "piriview_training_runtime.json", dict(
                ownership=ownership, engine_id=self.descriptor.engine_id,
                engine_version=self.status().version, runtime_versions=qualification.get("versions", {}),
                python_version=qualification.get("python"), resolved_device=resolved_device,
                recorded_at=now(), augmentation=augmentation))
        runtime_environment = self.backend.environment(
            workspace, settings, binding.seed
        )
        runtime_environment["PYTHONUNBUFFERED"] = "1"
        if workspace.log_path.is_symlink():
            raise ValueError("TRAIN log cannot be a symbolic link")
        log_start_offset = (
            workspace.log_path.stat().st_size if workspace.log_path.is_file() else 0
        )
        return LocalNNUNetLaunch(
            operation,
            workspace,
            settings,
            resolved.interpreter,
            tuple(argv),
            runtime_environment,
            log_start_offset,
            resolved_device,
        )

    def start(self, launch, process_factory):
        """Start only the PiriView-owned worker; it invokes the exact prepared CLI."""
        root = launch.workspace.root
        directory = root
        arguments = [str(launch.interpreter), "-I", str(WORKER)]
        # Win32 process creation retains a short-current-directory limitation,
        # even when Python file IO supports long paths. Keep durable outputs in
        # place and pass their explicit root to the owned worker instead.
        if os.name == "nt" and len(str(root)) > 240:
            directory = next((p for p in root.parents if len(str(p)) <= 240), None)
            if directory is None:
                raise ValueError("Cannot resolve a safe Windows launch directory")
            arguments.append(str(root))
        return process_factory(
            arguments,
            directory,
            launch.environment,
            memory_bytes=64 * 1024**3,
            active_process_limit=64,
        )

    def augmentation_summary(self, augmentation):
        from .nnunet_augmentation import effective_summary
        return effective_summary(augmentation)

    def augmentation_operations(self):
        from .augmentation import OPERATIONS
        return OPERATIONS.definitions()

    def validate_augmentation(self, configuration):
        from .nnunet_augmentation import validate_local
        from piriview.ai.training_models import effective_task
        from .pipeline import read_single_model_pipeline
        settings = read_single_model_pipeline(configuration.pipeline)[2]
        task = effective_task(configuration)
        validate_local(settings.augmentation, trainer=settings.trainer,
            dimensions=next(m.training_dimensions for m in self.training_models() if m.configuration == settings.configuration),
            input_types=tuple(v.kind for v in task.selected("input")),
            output_types=tuple(v.kind for v in task.selected("target")))

    @staticmethod
    def training_progress(launch):
        path = launch.workspace.log_path
        if path.is_symlink() or not path.is_file():
            return None
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 16384))
            matches = EPOCH_LINE.findall(stream.read().decode("utf-8", errors="replace"))
        return int(matches[-1]) if matches else None

    def preprocessing_status(self, dataset, pipeline):
        return self.backend.preprocessing_status(
            dataset, pipeline, self.status().version
        )

    def planned_batch_size(self, pipeline):
        from .pipeline import read_single_model_pipeline

        binding, recipe, settings = read_single_model_pipeline(pipeline)
        if settings.preprocessing_source:
            settings = replace(settings, output_directory=settings.preprocessing_source)
        if settings.preprocessing_directory:
            version = self.status().version
            if not version:
                return None
            # Dataset binding already carries exact identity; use the same pure helper.
            from types import SimpleNamespace

            dataset = SimpleNamespace(
                snapshot=SimpleNamespace(content_sha256=binding.content_sha256),
                manifest_sha256=binding.manifest_sha256,
            )
            fingerprint = self.backend.preprocessing_fingerprint(
                dataset, pipeline, version
            )
            settings = replace(
                settings,
                output_directory=str(
                    Path(settings.preprocessing_directory) / fingerprint
                ),
            )
        return self.backend.planned_batch_size(settings)

    def complete(self, launch, returncode):
        result_path = launch.workspace.root / "result.json"
        if (
            returncode != 0
            or result_path.is_symlink()
            or not result_path.is_file()
            or result_path.stat().st_size > 32768
        ):
            from .log import runtime_failure_message

            raise RuntimeError(
                runtime_failure_message(
                    launch.workspace.log_path,
                    launch.operation,
                    start_offset=launch.log_start_offset,
                )
            )
        result = json.loads(result_path.read_text(encoding="utf-8"))
        expected = {"operation": launch.operation, "protocol": 1, "returncode": 0}
        if result != expected:
            raise RuntimeError("nnU-Net worker returned an invalid result")
        if launch.operation == "preprocess":
            if not launch.workspace.shared_cache:
                self.backend.write_split(launch.workspace, launch.settings)
            self.backend.mark_preprocessed(launch.workspace, launch.settings)
            self._catalog_cache.clear()
            return "nnU-Net preprocessing completed; the reviewed split is ready for training."
        if launch.operation == "plan":
            from .nnunet import _safe_folder_name
            self.backend._read_plans(launch.workspace.preprocessed / _safe_folder_name(launch.settings) / (launch.settings.plans_identifier + ".json"))
            self._catalog_cache.clear()
            return "nnU-Net configuration plans discovered; no preprocessing or training was run."
        return "nnU-Net training and fold validation completed."
