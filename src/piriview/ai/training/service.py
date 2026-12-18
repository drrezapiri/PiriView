"""Execution owner for one process tree and a durable sequential fold queue."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from piriview.ai.engine import AIEngineRegistry, create_engine_registry
from piriview.ai.runtime.owned import OwnedProcess

from .local_engine import LocalNNUNetEngine
from .pipeline import BACKEND_ID, TRAINING_STAGE_ID, read_single_model_pipeline

TERMINAL = {"idle", "succeeded", "failed", "cancelled"}


@dataclass(frozen=True)
class TrainingJobSnapshot:
    operation: str | None = None
    state: str = "idle"
    message: str = "No TRAIN job has run in this session."
    output_directory: str | None = None
    log_path: str | None = None


class TrainingExecutionService:
    """Own live execution; fold history and experiment configuration stay separate."""

    def __init__(
        self,
        runtime_service,
        *,
        backend=None,
        engine=None,
        engine_registry=None,
        process_factory=OwnedProcess,
    ):
        if engine is not None and engine_registry is not None:
            raise ValueError("Choose either one engine or an explicit engine registry")
        self.runtime_service = runtime_service
        if engine_registry is not None:
            self.engines = engine_registry
        elif engine is not None or backend is not None:
            local_engine = engine or LocalNNUNetEngine(runtime_service, backend=backend)
            self.engines = AIEngineRegistry(
                (local_engine,), default_engine_id=local_engine.descriptor.engine_id
            )
        else:
            self.engines = create_engine_registry(runtime_service)
        self.process_factory = process_factory
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._thread = None
        self._process = None
        self._snapshot = TrainingJobSnapshot()
        self._closed = False
        self._shutdown_error = None
        self._cancel_logged = False
        self._log_owned = False
        self._queue_active = False
        self._fold_store = None
        self._active_fold = None
        self._fold_resume = None
        self._histories = {}
        self._queue_stop = threading.Event()

    def _history(self, state):
        from piriview.ai.registry.locking import RegistryMutationLock

        from .folds import FoldRunStore, experiment_lock_path

        entry = state.selected_experiment
        if entry is None or entry.configuration.pipeline is None:
            return None
        engine = self._engine(entry.configuration.pipeline)
        if not hasattr(engine, "training_identity"):
            return None
        with self._lock:
            # The writer owns these live records. Do not reload runs.json or attempt
            # recovery on a UI tick while that same owner is executing the queue.
            if (
                self._queue_active
                and self._fold_store is not None
                and (self._fold_store.entry == entry)
            ):
                return self._fold_store
        store = FoldRunStore(
            entry,
            state.experiment_output(),
            engine.training_identity(state.dataset, state.pipeline),
        )
        key = (str(store.path), store.identity)
        with self._lock:
            existing = self._histories.get(key)
            if existing is not None:
                return existing
            # An OS lock identifies a corresponding live PiriView execution owner.
            lock_path = experiment_lock_path(state)
            with RegistryMutationLock(lock_path, timeout_seconds=0):
                store.recover(engine)
            self._histories[key] = store
            return store

    def fold_records(self, state):
        store = self._history(state)
        with self._lock:
            from copy import deepcopy

            return () if store is None else tuple(deepcopy(r) for r in store.records)

    def live_fold_records(self):
        """Current queue progress only; never discover/recover a history on a tick."""
        from copy import deepcopy

        with self._lock:
            return (() if not self._queue_active or self._fold_store is None
                    else tuple(deepcopy(r) for r in self._fold_store.records))

    def runtime_activity(self):
        """Cheap lifecycle token, including completion of asynchronous diagnostics."""
        return (getattr(self.runtime_service, "device_check_job_id", None),
                getattr(self.runtime_service, "engine_busy", lambda: False)())

    def results_context(self, state):
        """Read-only captured fold bindings for engine-owned result discovery."""
        from copy import deepcopy
        from piriview.ai.model_candidate import FoldOutputContext, TrainingResultsContext
        store = self._history(state)
        if store is None:
            return None
        with self._lock:
            return TrainingResultsContext(
                store.identity, store.root, self._engine(state.pipeline), store.plan,
                tuple(FoldOutputContext(deepcopy(r), store.pipeline(i), store.ownership(i))
                      for i, r in enumerate(store.records)), state.selected_experiment.name)

    def start_folds(self, state, *, mode="pending", selected=(), action="continue"):
        from piriview.ai.registry.locking import RegistryMutationLock

        from .folds import experiment_lock_path

        with self._lock:
            if self._closed or self.busy():
                raise RuntimeError(
                    "Wait for the current AI job/queue to finish or stop it"
                )
            store = self._history(state)
            if store is None:
                raise ValueError("Selected engine does not support fold execution")
            engine = self._engine(state.pipeline)
            queue_lock = RegistryMutationLock(
                experiment_lock_path(state),
                timeout_seconds=0,
            )
            queue_lock.__enter__()
            reserved = False
            try:
                # Reload after acquiring exclusive ownership; other sessions may have advanced.
                from .folds import FoldRunStore

                store = FoldRunStore(
                    store.entry,
                    state.experiment_output(),
                    engine.training_identity(state.dataset, state.pipeline),
                )
                store.recover(engine)
                queue = store.select(mode, selected, action)
                if any(
                    resume for _, resume in queue
                ) and not engine.training_capabilities().get("resume", False):
                    raise ValueError(
                        "Selected engine does not support training continuation"
                    )
                self.validate_augmentation(store.entry.configuration)
                engine.validate(state.dataset, store.pipeline(queue[0][0]))
                if any(
                    job.state
                    in {"queued", "preparing", "running", "validating", "cancelling"}
                    for job in getattr(self.runtime_service, "jobs", lambda: ())()
                ):
                    raise RuntimeError(
                        "Wait for engine diagnostics/inference to finish"
                    )
                getattr(self.runtime_service, "begin_training", lambda: None)()
                reserved = True
                self._fold_store = store
                self._histories[(str(store.path), store.identity)] = store
                self._queue_active = True
                self._queue_stop.clear()
                self._cancel.clear()
                self._snapshot = TrainingJobSnapshot(
                    "train", "preparing", "Preparing sequential fold queue."
                )
                self._thread = threading.Thread(
                    target=self._run_queue,
                    args=(engine, state.dataset, store, queue, queue_lock),
                    name="TRAIN-folds",
                    daemon=True,
                )
                self._thread.start()
            except Exception:
                self._queue_active = False
                if reserved:
                    getattr(self.runtime_service, "end_training", lambda: None)()
                queue_lock.__exit__(None, None, None)
                raise
            return self._snapshot

    def _run_queue(self, engine, dataset, store, queue, queue_lock):
        from .folds import now

        try:
            for fold, resume in queue:
                with self._lock:
                    if self._queue_stop.is_set():
                        break
                    self._active_fold = fold
                    self._fold_resume = (
                        store.records[fold]["checkpoint"] if resume else None
                    )
                    # Explicit restart retains the entire earlier attempt (logs/checkpoints).
                    if not resume and store.records[fold]["state"] != "pending":
                        store.update(
                            fold,
                            attempt=store.records[fold]["attempt"] + 1,
                            checkpoint=None,
                            resumable=False,
                            log_path=None,
                            epoch=None,
                            artifacts=[],
                        )
                    store.update(
                        fold,
                        state="preparing",
                        started=now(),
                        ended=None,
                        artifacts=[],
                        message="Preparing fold",
                    )
                    self._cancel.clear()
                    self._cancel_logged = False
                    self._log_owned = False
                    pipeline = store.pipeline(fold)
                    self._snapshot = TrainingJobSnapshot(
                        "train",
                        "preparing",
                        f"Preparing Fold {fold}.",
                        str(store.fold_root(fold)),
                        store.records[fold]["log_path"],
                    )
                self._run(engine, "train", dataset, pipeline)
                with self._lock:
                    if self._snapshot.state != "succeeded" or self._queue_stop.is_set():
                        break
        except Exception as error:  # noqa: BLE001 -- preserve durable attention state
            with self._lock:
                if self._active_fold is not None and self._shutdown_error is None:
                    store.update(
                        self._active_fold,
                        state="failed",
                        ended=now(),
                        message=str(error),
                    )
                self._set("failed", str(error))
        finally:
            with self._lock:
                if self._shutdown_error is None:
                    getattr(self.runtime_service, "end_training", lambda: None)()
                    queue_lock.__exit__(None, None, None)
                else:
                    self._unconfirmed_queue_lock = queue_lock
                self._active_fold = None
                self._fold_resume = None
                self._queue_active = False
                self._thread = None
                if (
                    self._snapshot.state == "cancelling"
                    and self._shutdown_error is None
                ):
                    self._set(
                        "cancelled",
                        "Queue cancelled before starting another fold; untouched folds remain Pending.",
                    )
                elif self._queue_stop.is_set() and self._snapshot.state in {
                    "preparing",
                    "succeeded",
                }:
                    self._snapshot = TrainingJobSnapshot(
                        "train",
                        self._snapshot.state
                        if self._snapshot.state == "succeeded"
                        else "idle",
                        "Queue stopped; untouched folds remain Pending.",
                        self._snapshot.output_directory,
                        self._snapshot.log_path,
                    )

    def stop_queue(self):
        """Finish the current fold, then leave later folds Pending."""
        with self._lock:
            self._queue_stop.set()
            self._append_log(
                "Queue will stop after the current fold; untouched folds remain Pending."
            )
            return self._queue_active

    def _engine(self, pipeline):
        read_single_model_pipeline(pipeline)
        stage = pipeline.get_stage(TRAINING_STAGE_ID)
        configuration = stage.configuration
        engine_id = configuration.engine_id or self.engines.default_engine_id
        provider = self.engines.resolve(engine_id, configuration.backend_id)
        if not provider.descriptor.training:
            raise ValueError("Selected AI engine does not support training.")
        adapter = getattr(provider, "training_adapter", lambda: provider)()
        if adapter is None:
            raise ValueError("Selected AI engine has no training execution adapter.")
        return adapter

    def engine_status(self, pipeline=None):
        if pipeline is None:
            engine = self.engines.default_for(BACKEND_ID)
        else:
            engine = self._engine(pipeline)
        return engine.status()

    def snapshot(self):
        with self._lock:
            return self._snapshot

    def busy(self):
        with self._lock:
            return (
                self._queue_active
                or self._shutdown_error is not None
                or (self._thread is not None and self._thread.is_alive())
            )

    def capabilities(self, pipeline=None):
        engine = (
            self.engines.default_for(BACKEND_ID)
            if pipeline is None
            else self._engine(pipeline)
        )
        return engine.capabilities()

    def resolved_device(self, pipeline):
        return self._engine(pipeline).resolve_device(
            read_single_model_pipeline(pipeline)[2].device
        )

    def ensure_engine_diagnostics(self):
        for engine in self.engines.enumerate():
            getattr(engine, "ensure_diagnostics", lambda: None)()

    def augmentation_summary(self, pipeline, augmentation):
        from .augmentation import summary
        method = getattr(self._engine(pipeline), "augmentation_summary", None)
        return summary(augmentation) if method is None else method(augmentation)

    def augmentation_operations(self, pipeline):
        method = getattr(self._engine(pipeline), "augmentation_operations", None)
        return () if method is None else method()

    def validate_augmentation(self, configuration, augmentation=None):
        from dataclasses import replace
        from .pipeline import build_single_model_pipeline
        settings = read_single_model_pipeline(configuration.pipeline)[2]
        if augmentation is not None:
            settings = replace(settings, augmentation=augmentation)
            configuration = replace(configuration, pipeline=build_single_model_pipeline(configuration.dataset, configuration.preparation, settings))
        engine = self._engine(configuration.pipeline)
        method = getattr(engine, "validate_augmentation", None)
        if method is None:
            if settings.augmentation is not None:
                raise ValueError("Selected engine does not support augmentation")
        else:
            method(configuration)

    def planned_batch_size(self, pipeline):
        return self._engine(pipeline).planned_batch_size(pipeline)

    def compatible_training_models(self, task):
        return self.engines.training_models(task, installed_only=True)

    def preprocessing_status(self, dataset, pipeline):
        return self._engine(pipeline).preprocessing_status(dataset, pipeline)

    def reset_presentation(self):
        with self._lock:
            if self.busy():
                raise RuntimeError(
                    "Wait for the active AI job before switching experiments"
                )
            self._snapshot = TrainingJobSnapshot()

    def start_preprocessing(self, dataset, pipeline):
        if self.busy():
            raise RuntimeError("An AI job is still active")
        reader = getattr(self._engine(pipeline), "preprocessing_status", None)
        if reader is not None:
            ready, message, root = reader(dataset, pipeline)
            if ready:
                with self._lock:
                    if self._closed or self.busy():
                        raise RuntimeError("TRAIN execution is unavailable")
                    self._snapshot = TrainingJobSnapshot(
                        "preprocess", "succeeded", message, str(root), None
                    )
                return self.snapshot()
        return self._start("preprocess", dataset, pipeline)

    def start_training(self, dataset, pipeline):
        return self._start("train", dataset, pipeline)

    def discover_configurations(self, dataset, pipeline):
        engine = self._engine(pipeline)
        if self.busy():
            raise RuntimeError("Wait for the active AI job")
        catalog = getattr(engine, "configuration_catalog", None)
        if catalog is None:
            raise ValueError("The selected provider has no configuration-planning action")
        refresh = getattr(engine, "refresh_configuration_catalog", catalog)
        if any(m.plan for m in refresh(dataset, pipeline)):
            with self._lock:
                self._snapshot = TrainingJobSnapshot("plan", "succeeded", "Configuration catalog refreshed from existing plans; no preprocessing or training was run.")
            return self.snapshot()
        return self._start("plan", dataset, pipeline)

    def _start(self, operation, dataset, pipeline):
        if operation not in {"plan", "preprocess", "train"}:
            raise ValueError("Unsupported TRAIN operation")
        with self._lock:
            if self._closed:
                raise RuntimeError("TRAIN execution owner is closed")
            if self.busy():
                raise RuntimeError(
                    "Wait for the current TRAIN job to finish or cancel it"
                )
            # Validate synchronously so invalid graphs/config never become jobs.
            if any(
                job.state
                in {"queued", "preparing", "running", "validating", "cancelling"}
                for job in getattr(self.runtime_service, "jobs", lambda: ())()
            ):
                raise RuntimeError(
                    "Wait for engine diagnostics/inference to finish before TRAIN execution"
                )
            engine = self._engine(pipeline)
            begin = getattr(self.runtime_service, "begin_training", lambda: None)
            begin()
            try:
                engine.validate(dataset, pipeline)
            except Exception:
                getattr(self.runtime_service, "end_training", lambda: None)()
                raise
            captured_dataset, captured_pipeline = dataset, pipeline
            settings = read_single_model_pipeline(pipeline)[2]
            self._cancel.clear()
            self._cancel_logged = False
            self._log_owned = False
            self._snapshot = TrainingJobSnapshot(
                operation,
                "preparing",
                "Reverifying portable input and preparing the nnU-Net workspace.",
                settings.output_directory,
                str(Path(settings.output_directory) / "nnunet.log"),
            )
            self._thread = threading.Thread(
                target=self._run,
                args=(engine, operation, captured_dataset, captured_pipeline),
                name=f"TRAIN-{operation}",
                daemon=True,
            )
            try:
                self._thread.start()
            except Exception:
                getattr(self.runtime_service, "end_training", lambda: None)()
                self._thread = None
                self._set("failed", "TRAIN worker could not start")
                raise
            return self._snapshot

    def _set(self, state, message, workspace=None):
        with self._lock:
            old = self._snapshot
            self._snapshot = TrainingJobSnapshot(
                old.operation,
                state,
                message,
                old.output_directory if workspace is None else str(workspace.root),
                old.log_path if workspace is None else str(workspace.log_path),
            )
            if self._queue_active and self._active_fold is not None:
                from .folds import now

                stored_state = {"succeeded": "completed"}.get(state, state)
                if stored_state != "idle":
                    changes = dict(
                        state=stored_state,
                        message=message,
                        log_path=self._snapshot.log_path,
                    )
                    if stored_state in {"completed", "failed", "cancelled"}:
                        changes["ended"] = now()
                    self._fold_store.update(self._active_fold, **changes)

    def _append_log(self, message):
        path = self._snapshot.log_path
        if path is None or not self._log_owned:
            return False
        path = Path(path)
        try:
            if path.is_symlink() or not path.parent.is_dir():
                return False
            with path.open("a", encoding="utf-8") as stream:
                stream.write("\n[PiriView] " + message + "\n")
            return True
        except OSError:
            return False

    def _run(self, engine, operation, dataset, pipeline):
        process, launch = None, None
        outcome, message = "failed", "TRAIN execution failed."
        output_offset = 0

        def collect_output():
            nonlocal output_offset
            # Engine stdout/stderr already append to the canonical fold log. Consume
            # its bounded cursor here independently of the selected/paused Qt view;
            # do not bulk-copy it at completion or create a second persistent log.
            reader = getattr(engine, "read_output", None)
            if reader is not None:
                _, output_offset = reader(launch, output_offset)
            if self._queue_active and hasattr(engine, "training_progress"):
                epoch = engine.training_progress(launch)
                with self._lock:
                    if (
                        epoch is not None
                        and self._fold_store.records[self._active_fold]["epoch"]
                        != epoch
                    ):
                        self._fold_store.update(self._active_fold, epoch=epoch)

        try:
            if self._queue_active:
                launch = engine.prepare(
                    operation,
                    dataset,
                    pipeline,
                    self._cancel,
                    ownership=self._fold_store.ownership(self._active_fold),
                    resume=self._fold_resume,
                )
            else:
                launch = engine.prepare(operation, dataset, pipeline, self._cancel)
            output_offset = getattr(launch, "log_start_offset", 0)
            with self._lock:
                self._log_owned = True
                self._set(
                    "cancelling" if self._cancel.is_set() else "preparing",
                    "Workspace ready.",
                    launch.workspace,
                )
            if not self._cancel.is_set():
                process = engine.start(launch, self.process_factory)
                with self._lock:
                    self._process = process
                    if not self._cancel.is_set():
                        self._set(
                            "running",
                            (
                                f"nnU-Net training is running on {launch.resolved_device}."
                                if operation == "train"
                                else "nnU-Net preprocessing is running."
                            ),
                            launch.workspace,
                        )
                while process.poll() is None:
                    if self._cancel.wait(0.05):
                        break
                    if time.monotonic() >= getattr(self, "_next_output", 0):
                        self._next_output = time.monotonic() + 0.25
                        collect_output()
            if self._cancel.is_set():
                with self._lock:
                    self._set(
                        "cancelling",
                        "Cancellation requested; confirming process-tree termination.",
                    )
                    if not self._cancel_logged:
                        self._cancel_logged = self._append_log(
                            "Cancellation requested…"
                        )
                if process is not None:
                    engine.request_cancel(launch)
                    deadline = time.monotonic() + 0.5
                    while process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                outcome, message = (
                    "cancelled",
                    "Cancelled run with partial files preserved.",
                )
            else:
                outcome, message = "succeeded", "Completed"
        except Exception as error:  # noqa: BLE001 -- publish only after confirmed cleanup
            message = str(error)
            outcome = "cancelled" if self._cancel.is_set() else "failed"
        finally:
            try:
                if process is not None:
                    # A direct worker exit is insufficient: stop() confirms every
                    # descendant plus the root handle, even on success/failure.
                    process.stop()
                    collect_output()
                    if not self._cancel.is_set() and outcome == "succeeded":
                        message = engine.complete(launch, process.poll())
                    process.close()
                if self._cancel.is_set():
                    outcome, message = (
                        "cancelled",
                        "Cancelled run with partial files preserved.",
                    )
                    with self._lock:
                        if not self._cancel_logged:
                            self._cancel_logged = self._append_log(
                                "Cancellation requested…"
                            )
                        self._append_log(
                            "Training process terminated."
                            if operation == "train"
                            else "Preprocessing process terminated."
                        )
            except Exception as error:  # noqa: BLE001 -- retain ownership if stop is unconfirmed
                if process is not None:
                    # Completion validation can fail after a successful stop.
                    # Retry confirmation before deciding whether ownership is releasable.
                    try:
                        process.stop()
                        process.close()
                    except Exception as cleanup_error:  # noqa: BLE001
                        with self._lock:
                            self._shutdown_error = str(cleanup_error)
                            self._set(
                                "cancelling",
                                "Process-tree stop is unconfirmed: "
                                + str(cleanup_error),
                            )
                        return
                outcome, message = "failed", str(error)
            info = None
            if self._queue_active:
                info = engine.inspect_training(
                    dataset, pipeline, self._fold_store.ownership(self._active_fold)
                )
            with self._lock:
                if not self._queue_active:
                    getattr(self.runtime_service, "end_training", lambda: None)()
                self._process = None
                if not self._queue_active:
                    self._thread = None
                if self._cancel.is_set():
                    outcome = "cancelled"
                if self._queue_active:
                    if outcome == "succeeded" and not info.get("completed_artifacts"):
                        outcome, message = (
                            "failed",
                            "Backend exited successfully but no verified fold model checkpoint was produced.",
                        )
                    self._fold_store.update(
                        self._active_fold,
                        checkpoint=info.get("checkpoint"),
                        resumable=bool(info.get("checkpoint"))
                        and outcome != "succeeded",
                        epoch=info.get("epoch"),
                        artifacts=info.get("completed_artifacts", [])
                        if outcome == "succeeded"
                        else [],
                    )
                self._set(outcome, message)

    def cancel(self):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                return False
            if self._queue_active and self._snapshot.state in TERMINAL:
                self._queue_stop.set()
                self._append_log(
                    "Queue stopped after confirmed fold completion; untouched folds remain Pending."
                )
                return True
            if not self._cancel.is_set():
                self._queue_stop.set()
                self._cancel.set()
                self._set(
                    "cancelling",
                    "Cancellation requested; stopping the owned process tree…",
                )
                self._cancel_logged = self._append_log("Cancellation requested…")
            return True

    def stop_active(self, timeout_seconds=8.0):
        with self._lock:
            self._queue_stop.set()
            thread = self._thread
        if thread is not None and thread.is_alive():
            self.cancel()
            thread.join(timeout_seconds)
            if thread.is_alive():
                raise RuntimeError(
                    "TRAIN worker-tree stop is not confirmed; close blocked"
                )
        with self._lock:
            if self._shutdown_error:
                raise RuntimeError(
                    "TRAIN worker-tree stop is unconfirmed: " + self._shutdown_error
                )

    def shutdown(self, timeout_seconds=8.0):
        with self._lock:
            self._closed = True
        self.stop_active(timeout_seconds)
