"""Owned diagnostics, model tests and transient single-component reference predictions."""

from __future__ import annotations

from dataclasses import dataclass, replace
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import threading
import time
from uuid import UUID, uuid4

from piriview.ai.contracts import strict_json_loads
from piriview.ai.registry.locking import RegistryMutationLock
from .owned import OwnedProcess

OPERATIONS = frozenset({"runtime.probe", "runtime.qualify_cpu", "runtime.qualify_devices", "diagnostic.echo"})
ACTIVE = frozenset({"queued", "preparing", "running", "validating", "cancelling"})
WORKER = Path(__file__).with_name("worker.py").resolve()
MODEL_WORKER = Path(__file__).with_name("model_worker.py").resolve()
MAX_RESULT = 32768


class RuntimeError(Exception):
    """Actionable owned-runtime failure."""


@dataclass(frozen=True)
class JobSnapshot:
    job_id: str
    profile_id: str
    session_id: str
    operation: str
    state: str
    message: str
    submitted_at: str
    updated_at: str
    result: dict | None


def _now():
    return datetime.now(timezone.utc).isoformat()


def _hash(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class RuntimeJobService:
    """One session owns the diagnostic queue and all child process trees.

    Lifetime lock prevents another viewer from recovering a live owner's jobs.
    Prediction snapshots/results are transient; history never stores source pixels or names.
    """

    def __init__(self, application_data_root: Path, profile_id: str, *, session_id: str | None = None):
        if not isinstance(profile_id, str) or not profile_id or len(profile_id) > 256:
            raise ValueError("A bounded initiating profile ID is required.")
        self.profile_id = profile_id
        self.session_id = str(UUID(session_id)) if session_id else str(uuid4())
        self.root = Path(application_data_root).resolve() / "ai" / "runtime"
        self.jobs_root = self.root / "jobs"
        self.jobs_root.mkdir(parents=True, exist_ok=True)
        self._owner = RegistryMutationLock(self.root / "owner.lock", timeout_seconds=0)
        self._owner.__enter__()
        self._lock = threading.RLock()
        self._database_lock = threading.RLock()
        self._thread = None
        self._cancel = threading.Event()
        self._accepting = True
        self._closed = False
        self._active_id = None
        self._queue = []
        self._shutdown_error = None
        self._prediction_epoch = 0
        self._pending_predictions = ()
        self._workspace_barrier = False
        self._batch_epoch = None
        self._batch_setup = {}
        self._batch_configuration = None
        self._training_active = False
        self._engine_management_token = None
        self.device_check_job_id = None
        try:
            with self._db() as db:
                db.execute("""CREATE TABLE IF NOT EXISTS profiles (
                    profile_id TEXT PRIMARY KEY, interpreter TEXT NOT NULL,
                    executable_sha TEXT NOT NULL, consent_at TEXT NOT NULL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, session_id TEXT NOT NULL,
                    operation TEXT NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL,
                    submitted_at TEXT NOT NULL, updated_at TEXT NOT NULL, result TEXT)""")
                db.execute("""CREATE TABLE IF NOT EXISTS events (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL,
                    at TEXT NOT NULL, state TEXT NOT NULL, message TEXT NOT NULL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS model_consents (
                    job_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, session_id TEXT NOT NULL,
                    review_sha256 TEXT NOT NULL, description TEXT NOT NULL,
                    executable_sha256 TEXT NOT NULL, device TEXT NOT NULL, consent_at TEXT NOT NULL)""")
                db.execute("""UPDATE jobs SET state='interrupted',
                    message='Previous owner ended before a durable terminal outcome.', updated_at=?
                    WHERE state IN ('queued','preparing','running','validating','cancelling')""", (_now(),))
            # This lifetime owner lock excludes a live worker from another viewer.
            # Recover every generated job directory, including a crash between terminal
            # history publication and cleanup; reference pixels must not linger.
            for directory in self.jobs_root.iterdir():
                try:
                    if str(UUID(directory.name)) != directory.name:
                        continue
                except ValueError:
                    continue
                if directory.is_dir() and not directory.is_symlink():
                    shutil.rmtree(directory)
        except Exception:
            self._owner.__exit__(None, None, None)
            raise

    @contextmanager
    def _db(self):
        # The lifetime owner excludes other services, not our polling/worker threads.
        # Serialize the complete transaction, including commit/close, before another
        # owned connection opens. Never hold this lock during worker execution.
        with self._database_lock:
            db = sqlite3.connect(self.root / "runtime.sqlite3", timeout=5)
            db.row_factory = sqlite3.Row
            with _Database(db) as transaction:
                yield transaction

    def begin_training(self):
        with self._lock:
            if not self._accepting or self._training_active or self._active_id or self._queue or self._batch_epoch is not None:
                raise RuntimeError("Wait for current AI execution and cleanup before starting TRAIN.")
            self._training_active = True

    def end_training(self):
        with self._lock:
            if self._engine_management_token is not None:
                raise RuntimeError("Engine lifecycle cleanup owns the runtime reservation.")
            self._training_active = False

    def begin_engine_management(self):
        """Use the existing execution fence throughout installation/removal."""
        with self._lock:
            if self._pending_predictions:
                raise RuntimeError("Apply or discard pending predictions before managing engines.")
            self.begin_training()
            token = object()
            self._engine_management_token = token
            return token

    def end_engine_management(self, token):
        with self._lock:
            if token is not self._engine_management_token:
                raise RuntimeError("The engine lifecycle reservation changed.")
            self._engine_management_token = None
            self._training_active = False

    def engine_busy(self):
        with self._lock:
            return (self._training_active or self._active_id is not None or bool(self._queue)
                    or self._batch_epoch is not None or bool(self._pending_predictions))

    def _require_idle_engine(self, maintenance_token=None):
        with self._lock:
            owns_maintenance = maintenance_token is not None and maintenance_token is self._engine_management_token
            if maintenance_token is not None and not owns_maintenance:
                raise RuntimeError("The engine lifecycle reservation changed.")
            if self._training_active and not owns_maintenance:
                raise RuntimeError("Wait for TRAIN execution and process-tree cleanup before changing or testing the engine.")

    def device_qualification(self):
        """Current-session evidence only; old history cannot qualify this runtime."""
        config = self.configuration()
        if config is None:
            return None
        for job in self.jobs():
            if (job.job_id != self.device_check_job_id or
                    job.operation != "runtime.qualify_devices" or job.session_id != self.session_id):
                continue
            result = job.result
            if (job.state == "succeeded" and result and
                    result.get("executable_sha256") == config["executable_sha"] and
                    result.get("runtime_consent_at") == config["consent_at"] and
                    result.get("worker_sha256") == _hash(WORKER) and
                    result.get("executable") == config["interpreter"]):
                return result
            return None
        return None

    def configure(self, interpreter: Path, *, trusted: bool = False, maintenance_token=None) -> None:
        self._require_idle_engine(maintenance_token)
        if not trusted:
            raise RuntimeError("Explicit interpreter trust is required; this is not a security sandbox.")
        path = Path(interpreter).expanduser()
        if not path.is_absolute() or not path.is_file() or path.is_symlink():
            raise RuntimeError("Select an existing absolute interpreter executable, not a command or link.")
        path = path.resolve(strict=True)
        if os.name == "nt" and path.suffix.casefold() != ".exe":
            raise RuntimeError("Select a Python .exe, not a batch file or command.")
        fingerprint = _hash(path)
        with self._lock:
            self._require_idle_engine(maintenance_token)
            if not self._accepting or self._active_id or self._queue or self._batch_epoch is not None or self._pending_predictions:
                raise RuntimeError("Wait for diagnostic jobs to stop before changing the runtime.")
            with self._db() as db:
                db.execute("INSERT OR REPLACE INTO profiles VALUES (?,?,?,?)",
                           (self.profile_id, str(path), fingerprint, _now()))
            self.device_check_job_id = None

    def configuration(self) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM profiles WHERE profile_id=?", (self.profile_id,)).fetchone()
        return None if row is None else dict(row)

    def clear_configuration(self, *, maintenance_token=None):
        """Clear machine configuration while the removal reservation is held."""
        with self._lock:
            self._require_idle_engine(maintenance_token)
            if not self._accepting or self._active_id or self._queue or self._batch_epoch is not None or self._pending_predictions:
                raise RuntimeError("Finish active AI jobs and discard pending predictions before unregistering the engine.")
            configured = self.configuration()
            with self._db() as db:
                if configured is not None:
                    db.execute("DELETE FROM profiles WHERE interpreter=?", (configured["interpreter"],))
            self.device_check_job_id = None

    def _inference_engine(self, component, engine_id=None):
        from piriview.ai.engine import create_engine_registry
        # The reviewed model's adapter resolves through the same central registry
        # as TRAIN. Existing model packages need no path/schema migration.
        return create_engine_registry(self).inference_adapter(component, engine_id=engine_id)

    def submit(self, operation: str, *, timeout_seconds: float = 30.0) -> str:
        if operation not in OPERATIONS:
            raise RuntimeError("Only application-owned probe/CPU qualification/echo diagnostics are allowed. Run inference through the model workflow.")
        if not 0.1 <= timeout_seconds <= 60:
            raise ValueError("Diagnostic timeout must be between 0.1 and 60 seconds.")
        self._require_idle_engine()
        job_id = self._enqueue(operation, timeout_seconds)
        if operation == "runtime.qualify_devices":
            self.device_check_job_id = job_id
        return job_id

    def submit_model(self, registry, review, *, device="cpu", trusted=False, timeout_seconds=600, expected_config=None):
        """Explicit consent applies only to this exact review, engine and device job."""
        from .qualification import ModelReview, check_review
        if trusted is not True or not isinstance(review, ModelReview):
            raise RuntimeError("Explicit trust of the reviewed checkpoint bytes is required.")
        if device not in {"cpu", *(f"cuda:{i}" for i in range(16))}:
            raise ValueError("Select CPU or one explicit CUDA device index (0–15).")
        if isinstance(timeout_seconds, bool) or not 0.1 <= timeout_seconds <= 600:
            raise ValueError("Model-test timeout must be between 0.1 and 600 seconds.")
        check_review(registry, review)
        adapter = self._inference_engine(review.description["component"], review.description.get("engine_id"))
        if adapter is not self:
            return adapter.submit_model(registry, review, device=device, trusted=trusted,
                timeout_seconds=timeout_seconds, expected_config=expected_config)
        return self._enqueue("model.qualify", timeout_seconds, (registry, review, device), expected_config)

    @property
    def prediction_epoch(self):
        with self._lock:
            return self._prediction_epoch

    def _valid_epoch(self, epoch):
        return type(epoch) is int and (epoch == self._prediction_epoch or epoch == self._batch_epoch)

    @contextmanager
    def batch_session(self, expected_config):
        """Reserve the existing serial owner; viewer navigation owns no batch input.

        Qualification reuse is private to this invocation, never durable trust.
        Shutdown still cancels the same owned process tree.
        """
        with self._lock:
            if (not self._accepting or self._training_active or self._batch_epoch is not None or self._active_id
                    or self._queue or self._pending_predictions):
                raise RuntimeError('Finish or discard the current AI job before batch inference.')
            if expected_config is None or expected_config != self.configuration():
                raise RuntimeError('The reviewed runtime changed; review batch setup again.')
            self._batch_epoch = -uuid4().int
            epoch = self._batch_epoch
            self._batch_setup.clear()
            self._batch_configuration = None
        try:
            yield epoch
        finally:
            with self._lock:
                if self._active_id:
                    self.cancel(self._active_id)
                thread = self._thread
            if thread:
                thread.join(8)
            with self._lock:
                self._batch_setup.clear()
                self._batch_configuration = None
                if (thread and thread.is_alive()) or self._shutdown_error:
                    raise RuntimeError('Batch worker stop is unconfirmed; session remains reserved.')
                self._pending_predictions = ()
                self._batch_epoch = None

    def submit_prediction(self, registry, review, source, *, device="cpu", trusted=False,
                          expected_config=None, timeout_seconds=1800, initiated_by=None, project_id=None):
        from .prediction import PredictionInput
        from .qualification import ModelReview, check_review
        if trusted is not True or not isinstance(review, ModelReview):
            raise RuntimeError("Explicit trust of the reviewed checkpoint bytes is required.")
        if not isinstance(source, PredictionInput):
            raise ValueError("An owner-issued immutable prediction input is required.")
        source.validate(review.description['component'])
        if device not in {"cpu", *(f"cuda:{i}" for i in range(16))}:
            raise ValueError("Select CPU or one explicit CUDA device index.")
        if isinstance(timeout_seconds, bool) or not 0.1 <= timeout_seconds <= 1800:
            raise ValueError("Reference prediction timeout must be 0.1–1800 seconds.")
        check_review(registry, review)
        adapter = self._inference_engine(review.description["component"], review.description.get("engine_id"))
        if adapter is not self:
            return adapter.submit_prediction(registry, review, source, device=device, trusted=trusted,
                expected_config=expected_config, timeout_seconds=timeout_seconds, initiated_by=initiated_by, project_id=project_id)
        return self._enqueue("model.predict", timeout_seconds, (registry, review, device), expected_config, source, initiated_by, project_id=project_id)

    def pending_predictions(self, job_id):
        with self._lock:
            return tuple(p for p in self._pending_predictions
                         if p.job_id == job_id and self._valid_epoch(p.epoch))

    def pending_prediction(self, job_id):
        return next(iter(self.pending_predictions(job_id)), None)

    def discard_prediction(self, job_id):
        with self._lock:
            self._pending_predictions = tuple(p for p in self._pending_predictions if p.job_id != job_id)
            self.cancel(job_id)

    def accept_predictions(self, job_id, expected, publish):
        """Serialize final owner adoption against cancel/session/source invalidation.

        Caller is the GUI/controller owner. Preparation is done off-thread; publish
        validates owner stamps and performs only one atomic segmentation insertion.
        """
        with self._lock:
            pending = self.pending_predictions(job_id)
            if (not self._accepting or self._workspace_barrier or not pending
                    or len(pending) != len(expected) or any(a is not b for a, b in zip(pending, expected))):
                raise RuntimeError('Prediction is stale, discarded or already accepted.')
            result = publish()
            self._pending_predictions = ()
            return result

    def submit_workflow(self, registry, review, source, *, device='cpu', trusted=False,
                        expected_config=None, timeout_seconds=1800, initiated_by=None, scientific_acknowledged=False, project_id=None):
        from .workflow import WorkflowReview, check_workflow_review
        from .prediction import PredictionInput
        if trusted is not True or not isinstance(review, WorkflowReview):
            raise RuntimeError('Review and trust every exact workflow model before execution.')
        if not isinstance(source, PredictionInput) or source.slice_index is not None or not source.hu_confirmed:
            raise ValueError('A reviewed original full CT source is required.')
        if device not in {'cpu', *(f'cuda:{i}' for i in range(16))}:
            raise ValueError('Select CPU or one explicit CUDA device index.')
        if isinstance(timeout_seconds, bool) or not 0.1 <= timeout_seconds <= 1800:
            raise ValueError('Each workflow model stage is limited to 0.1–1800 seconds.')
        check_workflow_review(registry, review)
        if review.description['workflow']['policies'].get('scientific_warning') and scientific_acknowledged is not True:
            raise ValueError('Acknowledge the declared workflow scientific warning before running.')
        # Validate physical input semantics before enqueue, including workflows
        # whose first stored node happens to be a downstream 2D model.
        adapters = []
        for _, model in review.models:
            component = model.description['component']
            adapters.append(self._inference_engine(component, model.description.get("engine_id")))
            replace(source, slice_index=0 if component['inputs'][0]['spatial_dimensions'] == 2 else None).validate(component)
        if any(adapter is not adapters[0] for adapter in adapters):
            raise RuntimeError("Mixed-engine workflow execution is not implemented.")
        if adapters[0] is not self:
            return adapters[0].submit_workflow(registry, review, source, device=device, trusted=trusted,
                expected_config=expected_config, timeout_seconds=timeout_seconds, initiated_by=initiated_by,
                scientific_acknowledged=scientific_acknowledged, project_id=project_id)
        return self._enqueue('workflow.predict', timeout_seconds, (registry, review, device),
                             expected_config, source, initiated_by, scientific_acknowledged, project_id)

    def invalidate_predictions(self, timeout_seconds=8.0):
        """Before catalog mutation: invalidate results and confirm data-worker stop.

        Failure keeps the mutation barrier closed; callers must leave owners intact.
        """
        with self._lock:
            if self._batch_epoch is not None:
                # The batch lease is bound to isolated checkpoint owners, not this
                # viewer. A real session shutdown uses shutdown(), not this barrier.
                self._prediction_epoch += 1
                return
            self._workspace_barrier = True
            self._prediction_epoch += 1
            self._pending_predictions = ()
            # Quiesce the same serial queue, including jobs ahead of a data-bearing job.
            for item in tuple(self._queue):
                self.cancel(item[0])
            if self._active_id:
                self.cancel(self._active_id)
            thread = self._thread
        if thread:
            thread.join(timeout_seconds)
        with self._lock:
            if (thread and thread.is_alive()) or self._shutdown_error:
                raise RuntimeError("AI worker-tree stop is not confirmed; workspace change blocked.")
            self._workspace_barrier = False

    def _enqueue(self, operation, timeout_seconds, model=None, expected_config=None, source=None, initiated_by=None,
                 scientific_acknowledged=False, project_id=None):
        with self._lock:
            self._require_idle_engine()
            if not self._accepting or self._workspace_barrier:
                raise RuntimeError("The initiating session is closing.")
            if self._batch_epoch is not None and (source is None or source.epoch != self._batch_epoch):
                raise RuntimeError('The AI runtime is reserved by Batch Workspace.')
            if len(self._queue) >= 8:
                raise RuntimeError("The diagnostic queue is full (8 waiting jobs).")
            config = self.configuration()
            if config is None:
                raise RuntimeError("Configure and explicitly trust a local Python interpreter first.")
            if model and (expected_config is None or config != expected_config):
                raise RuntimeError("The reviewed AI engine changed; review and trust the model again.")
            if source is not None:
                if not self._valid_epoch(source.epoch):
                    raise RuntimeError("The reviewed source workspace changed; review the prediction again.")
                if self._active_id or self._queue:
                    raise RuntimeError("Wait for the current AI job before starting a reference prediction.")
                from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION
                if initiated_by is not None and (not isinstance(initiated_by, Attribution)
                        or initiated_by.origin != 'local' or initiated_by.user_id != self.profile_id):
                    raise ValueError('Prediction initiator must match the active runtime profile.')
                config['source'] = source
                config['initiated_by'] = initiated_by or LEGACY_ATTRIBUTION
                config['scientific_acknowledged'] = scientific_acknowledged is True
            job_id, now = str(uuid4()), _now()
            config['submitted_at'] = now
            config['project_id'] = project_id
            if model:
                config["model"] = model
                if source is not None and source.epoch == self._batch_epoch:
                    config['batch_review_sha256'] = model[1].sha256
                    configuration = (model[1].sha256, model[2], config['interpreter'], config['executable_sha'])
                    if configuration != self._batch_configuration:
                        self._batch_setup.clear()
                        self._batch_configuration = configuration
            with self._db() as db:
                db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,NULL)",
                           (job_id, self.profile_id, self.session_id, operation, "queued",
                            "Queued; no model execution.", now, now))
                if model:
                    _, review, device = model
                    db.execute("INSERT INTO model_consents VALUES (?,?,?,?,?,?,?,?)",
                               (job_id, self.profile_id, self.session_id, review.sha256,
                                review.description_json, config["executable_sha"], device, now))
            if source is not None:
                self._pending_predictions = ()
            self._queue.append((job_id, operation, timeout_seconds, config))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._drain, name="AI-owned-diagnostics", daemon=True)
                self._thread.start()
            return job_id

    def jobs(self) -> tuple[JobSnapshot, ...]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM jobs WHERE profile_id=? ORDER BY submitted_at DESC LIMIT 100",
                              (self.profile_id,)).fetchall()
        return tuple(JobSnapshot(**{**dict(row), "result": None if row["result"] is None
                                    else strict_json_loads(row["result"])}) for row in rows)

    def require_confirmed_owner(self):
        """Polling coordinators must not wait forever on an unconfirmed tree stop."""
        with self._lock:
            if self._shutdown_error:
                raise RuntimeError('AI process-tree stop is unconfirmed; execution and session changes are blocked.')

    def cancel(self, job_id: str) -> None:
        with self._lock:
            for item in tuple(self._queue):
                if item[0] == job_id:
                    self._queue.remove(item)
                    self._state(job_id, "cancelled", "Cancelled before launch.")
                    return
            if job_id == self._active_id:
                with self._db() as db:
                    row = db.execute("SELECT state FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                if row is None or row['state'] not in ACTIVE:
                    return
                self._state(job_id, "cancelling", "Stopping the owned diagnostic process tree.")
                self._cancel.set()

    def events(self, job_id: str) -> tuple[dict, ...]:
        with self._db() as db:
            rows = db.execute("""SELECT e.at,e.state,e.message FROM events e
                JOIN jobs j ON e.job_id=j.job_id WHERE e.job_id=? AND j.profile_id=?
                ORDER BY e.sequence""", (job_id, self.profile_id)).fetchall()
        return tuple(dict(row) for row in rows)

    def shutdown(self, timeout_seconds: float = 8.0) -> None:
        """Barrier: on failure retain ownership and block logout/session release."""
        with self._lock:
            if self._closed:
                return
            if self._training_active:
                raise RuntimeError("Stop TRAIN process-tree execution before releasing the runtime session.")
            self._accepting = False
            self._prediction_epoch += 1
            self._pending_predictions = ()
            self._batch_setup.clear()
            for item in tuple(self._queue):
                self.cancel(item[0])
            if self._active_id:
                self.cancel(self._active_id)
            thread = self._thread
        if thread:
            thread.join(timeout_seconds)
        if (thread and thread.is_alive()) or self._shutdown_error:
            raise RuntimeError("Worker-tree shutdown is not confirmed; session switch blocked.")
        self._owner.__exit__(None, None, None)
        self._closed = True

    def _state(self, job_id, state, message, result=None):
        with self._db() as db:
            db.execute("UPDATE jobs SET state=?,message=?,updated_at=?,result=? WHERE job_id=?",
                       (state, message[:2048], _now(), None if result is None else _json(result), job_id))
            db.execute("INSERT INTO events(job_id,at,state,message) VALUES (?,?,?,?)",
                       (job_id, _now(), state, message[:2048]))
            db.execute("""DELETE FROM events WHERE job_id=? AND sequence NOT IN
                (SELECT sequence FROM events WHERE job_id=? ORDER BY sequence DESC LIMIT 32)""", (job_id, job_id))

    def _drain(self):
        while True:
            with self._lock:
                if not self._queue:
                    self._thread = None
                    return
                item = self._queue.pop(0)
                self._active_id = item[0]
                self._cancel.clear()
            try:
                if item[1] == 'workflow.predict':
                    self._execute_workflow(*item)
                else:
                    self._execute(*item)
            except Exception:
                # Infrastructure failure is not a successful/confirmed cancellation.
                with self._lock:
                    self._shutdown_error = True
                    self._accepting = False
                    for queued in tuple(self._queue):
                        self.cancel(queued[0])
                return
            finally:
                with self._lock:
                    self._active_id = None

    def _execute(self, job_id, operation, timeout_seconds, config, *, stage_sink=None):
        process = None
        terminal = None
        pending_candidate = None

        def state(*args):
            nonlocal terminal
            if args[1] in {"succeeded", "failed", "cancelled"}:
                terminal = args
            else:
                self._state(*args)
        directory = self.jobs_root / job_id
        try:
            state(job_id, "preparing", "Checking interpreter fingerprint and diagnostic resources.")
            interpreter = Path(config["interpreter"])
            if _hash(interpreter) != config["executable_sha"]:
                raise RuntimeError("Interpreter changed; select it again and renew trust.")
            if shutil.disk_usage(self.jobs_root).free < 16 * 1024**2:
                raise RuntimeError("Insufficient disk space for diagnostic job.")
            worker = MODEL_WORKER if operation in {"model.qualify", "model.predict"} else WORKER
            worker_sha = _hash(worker)
            directory.mkdir()
            request = {"protocol": 1, "operation": operation, "job_id": job_id}
            if operation in {"model.qualify", "model.predict"}:
                from .qualification import stage_model
                registry, review, device = config["model"]
                required = sum(a["size_bytes"] for a in review.description["component"]["artifacts"])
                if operation == "model.predict":
                    required += config['source'].snapshot.values.nbytes * 3
                free = shutil.disk_usage(self.jobs_root).free
                required += 256 * 1024**2
                if free < required:
                    raise RuntimeError(f"Insufficient disk space for staging: {required / 1024**2:.0f} MiB "
                                       f"required including headroom, {free / 1024**2:.0f} MiB available.")
                stage_model(registry, review, directory, self._cancel)
                request.update(protocol=2, model=review.description, review_sha256=review.sha256, device=device)
                if operation == "model.predict":
                    from .prediction import stage_input
                    state(job_id, "preparing", "Staging immutable original input; no display transforms.")
                    request.update(protocol=3, source=stage_input(config['source'], directory, self._cancel))
                    if config['source'].epoch == self._batch_epoch:
                        setup_key = (config['batch_review_sha256'], review.sha256, device, config['executable_sha'], worker_sha)
                        request.update(protocol=4, setup=self._batch_setup.get(setup_key))
            (directory / "request.json").write_text(_json(request), encoding="utf-8")
            if self._cancel.is_set():
                state(job_id, "cancelled", "Cancelled before launch.")
                return
            env = _diagnostic_environment(directory)
            process = OwnedProcess([str(interpreter), "-I", str(worker)], directory, env,
                                   memory_bytes=(16 * 1024**3 if operation in {"model.qualify", "model.predict"} else
                                                 2 * 1024**3 if operation in {"runtime.qualify_cpu", "runtime.qualify_devices"} else 512 * 1024**2))
            state(job_id, "running", "Reference prediction running on original values; result remains pending." if operation == "model.predict" else "Trusted model loading and synthetic forward running; no patient input." if operation in {"model.qualify", "model.predict"} else "Application-owned diagnostic running; models are not loaded.")
            deadline = time.monotonic() + timeout_seconds
            while process.poll() is None:
                if self._cancel.wait(0.02):
                    process.stop()
                    state(job_id, "cancelled", "Owned diagnostic process tree stopped.")
                    return
                if time.monotonic() >= deadline:
                    raise RuntimeError("Owned check timed out; process tree will be stopped.")
            if process.poll() != 0:
                raise RuntimeError("Owned worker failed (startup, crash or memory limit). No qualification was granted.")
            # Successful direct child exit alone does not prove descendants stopped.
            process.stop()
            state(job_id, "validating", "Validating bounded diagnostic protocol response.")
            result_path = directory / "result.json"
            if result_path.is_symlink() or result_path.stat().st_size > MAX_RESULT:
                raise RuntimeError("Diagnostic response is unsafe or exceeds its size limit.")
            result = strict_json_loads(result_path.read_bytes())
            if operation in {"model.qualify", "model.predict"}:
                from .qualification import validate_model_result, check_review
                if operation == "model.predict":
                    from .prediction import validate_prediction
                    labels = validate_prediction(result, request, interpreter, directory, config['source'])
                else:
                    validate_model_result(result, request, interpreter, directory)
                check_review(registry, review)
            else:
                _validate_result(result, request, interpreter)
            if _hash(interpreter) != config["executable_sha"] or _hash(worker) != worker_sha:
                raise RuntimeError("Runtime or owned worker changed during the probe; evidence invalidated.")
            if request.get('protocol') == 4 and labels is not None:
                from .setup import qualification_record
                self._batch_setup[setup_key] = qualification_record(result)
            if operation == "model.predict":
                from .prediction import PendingPrediction
                result.update(executable_sha256=config['executable_sha'], worker_sha256=worker_sha,
                              model=review.description, install_id=review.install_id,
                              adapter_id="nnunet.v2", adapter_api=1, qualification="pending_reference_prediction",
                              model_execution=labels is not None,
                              input_review={"ct_hu_confirmed": True,
                                            "declared_quantity": config['source'].snapshot.semantics.quantity,
                                            "declared_unit": config['source'].snapshot.semantics.unit_code,
                                            "coverage": "single_slice" if config['source'].slice_index is not None else "full_volume",
                                            "slice_index": config['source'].slice_index,
                                            **({"slice_metadata_field_id": config['source'].slice_field_id,
                                                "slice_metadata_sha256": hashlib.sha256(config['source'].slice_metadata.encode('utf-8')).hexdigest(),
                                                "source_case_id": config['source'].slice_case_id,
                                                "source_image_id": config['source'].slice_image_id}
                                               if config['source'].slice_metadata is not None else {})})
                result['fingerprint_sha256'] = hashlib.sha256(_json(result).encode()).hexdigest()
                source = config['source']
                if labels is not None:
                    from piriview.ai.postprocessing import apply_prediction
                    # The engine worker has already combined its folds and the
                    # raw native-grid transport is validated. Only now process
                    # the one logical output, before binding final run digests.
                    labels, processing = apply_prediction(labels, review.description['component'], self._cancel)
                    if processing is not None:
                        result['postprocessing'] = processing
                        result['fingerprint_sha256'] = hashlib.sha256(_json({k: v for k, v in result.items()
                            if k != 'fingerprint_sha256'}).encode()).hexdigest()
                    pending_candidate = PendingPrediction(job_id, source.epoch, source, labels, _json(result),
                                                          output_id=review.description['component']['outputs'][0]['name'],
                                                          initiated_by=config['initiated_by'])
                    if stage_sink is None:
                        pending_candidate = self._bind_source(pending_candidate)
                        from .records import bind_run_records, single_workflow
                        pending_candidate = bind_run_records((pending_candidate,), result, single_workflow(registry, review),
                            config, self.session_id, self.profile_id, _now())[0]
                with self._lock:
                    if self._cancel.is_set() or not self._valid_epoch(source.epoch):
                        state(job_id, "cancelled", "Prediction discarded after cancellation or workspace change.")
                    elif labels is None:
                        state(job_id, "failed", result['message'], result)
                    else:
                        state(job_id, "succeeded", "Native-grid prediction validated. Review before accepting into Segmentation.", result)
                return
            if operation in {"model.qualify", "model.predict"}:
                result.update(executable_sha256=config["executable_sha"], worker_sha256=worker_sha,
                              model=review.description, install_id=review.install_id,
                              adapter_id="nnunet.v2", adapter_api=1,
                              qualification="historical_model_smoke_only",
                              model_execution=True if result["check"] == "model_smoke_passed" else None)
                result["fingerprint_sha256"] = hashlib.sha256(_json(result).encode()).hexdigest()
                with self._lock:
                    if self._cancel.is_set():
                        state(job_id, "cancelled", "Cancelled; model-test evidence not adopted.")
                    elif result["check"] == "model_smoke_passed":
                        state(job_id, "succeeded", "Model loaded and synthetic forward passed on " + device +
                                    ". Historical test only; reference prediction and adoption remain pending.", result)
                    else:
                        state(job_id, "failed", result["message"], result)
                return
            result.update({"executable_sha256": config["executable_sha"], "worker_sha256": worker_sha,
                           "adapter_id": "nnunet.v2", "adapter_api": 1,
                           "qualification": ("cpu_framework_smoke_only" if result["framework_check"] == "cpu_smoke_passed"
                                             else "diagnostic_protocol_only"), "inference_ready": False})
            result["runtime_consent_at"] = config["consent_at"]
            result["fingerprint_sha256"] = hashlib.sha256(_json(result).encode()).hexdigest()
            with self._lock:
                if self._cancel.is_set():
                    state(job_id, "cancelled", "Cancelled; diagnostic evidence not adopted.")
                else:
                    if result["framework_check"] == "unavailable":
                        state(job_id, "failed", result["framework_message"], result)
                    elif result["framework_check"] == "cpu_smoke_passed":
                        state(job_id, "succeeded", "CPU framework imports/API/arithmetic verified. GPU and model qualification are separate checks.", result)
                    else:
                        state(job_id, "succeeded", "Protocol verified. Use CPU qualification for framework checks; check the model separately.", result)
        except Exception as error:
            if process:
                # If this fails, propagate: do not label the job terminal or release session.
                process.stop()
            message = "Insufficient memory for diagnostic worker." if isinstance(error, MemoryError) else str(error)
            state(job_id, "cancelled" if self._cancel.is_set() else "failed", message)
        finally:
            if process:
                process.close()
            # Exact generated job folder only; keep bounded history in SQLite.
            if directory.exists() and not directory.is_symlink():
                shutil.rmtree(directory)

            # All operations complete only after their private files are removed.
            # Cancellation during cleanup must still suppress result evidence.
            if terminal is not None:
                with self._lock:
                    source = config.get('source')
                    if self._cancel.is_set() or (source is not None and not self._valid_epoch(source.epoch)):
                        terminal = (job_id, "cancelled", "Result discarded; owned files removed.")
                    if terminal[1] != 'succeeded':
                        self._batch_setup.clear()
                    if stage_sink is not None:
                        stage_sink.append((terminal, pending_candidate))
                    else:
                        self._state(*terminal)
                        if terminal[1] == "succeeded" and pending_candidate is not None:
                            self._pending_predictions = (pending_candidate,)

    @staticmethod
    def _bind_source(pending):
        from piriview.ai.execution.geometry import content_digest, geometry_digest
        import numpy as np
        snapshot = pending.source.snapshot
        return replace(pending, source_content_sha256=content_digest(snapshot.values),
                       source_geometry_sha256=geometry_digest(snapshot.values.shape, np.asarray(snapshot.affine).reshape(4, 4)))

    def _execute_workflow(self, job_id, operation, timeout_seconds, config):
        from .workflow import check_workflow_review, execute_workflow
        registry, review, device = config['model']
        source = config['source']
        def cancelled():
            return self._cancel.is_set() or not self._valid_epoch(source.epoch)
        def infer(node_id, model, image):
            if cancelled():
                raise ValueError('Workflow cancelled before model stage.')
            self._state(job_id, 'preparing', 'Workflow stage: ' + node_id)
            stage = []
            self._execute(job_id, 'model.predict', timeout_seconds,
                          {**config, 'model': (registry.model_registry, model, device), 'source': image}, stage_sink=stage)
            if not stage or stage[0][0][1] != 'succeeded' or stage[0][1] is None:
                raise ValueError(stage[0][0][2] if stage else 'Workflow model stage did not complete.')
            return stage[0][1]
        try:
            check_workflow_review(registry, review)
            outputs, evidence = execute_workflow(review, source, infer, cancelled)
            check_workflow_review(registry, review)
            bound = self._bind_source(outputs[0])
            evidence.update(job_id=job_id, operation=operation, device=device, check='workflow_prediction_passed',
                            review_sha256=review.sha256, completed_at=_now(),
                            scientific_warning_acknowledged=config['scientific_acknowledged'])
            run_json = _json(evidence)
            outputs = tuple(replace(p, source_content_sha256=bound.source_content_sha256,
                                    source_geometry_sha256=bound.source_geometry_sha256,
                                    run_evidence_json=run_json) for p in outputs)
            from .records import bind_run_records
            outputs = bind_run_records(outputs, evidence, evidence['workflow'], config, self.session_id, self.profile_id, _now())
            with self._lock:
                if cancelled():
                    self._state(job_id, 'cancelled', 'Workflow discarded; owned files removed.')
                else:
                    # All stage workers have stopped and removed their private files.
                    # The bounded summary retains no source identity or pixel values.
                    self._state(job_id, 'succeeded', 'Workflow predictions validated. Review each output before accepting.',
                                {'check': 'workflow_prediction_passed', 'review_sha256': review.sha256,
                                 'workflow_sha256': review.description['workflow_sha256'], 'device': device,
                                 'output_count': len(outputs)})
                    self._pending_predictions = outputs
        except Exception as error:
            # An unconfirmed worker close/cleanup propagates to the lifetime owner.
            self._batch_setup.clear()
            if (self.jobs_root / job_id).exists():
                raise
            self._state(job_id, 'cancelled' if cancelled() else 'failed', str(error))


def _diagnostic_environment(directory: Path) -> dict[str, str]:
    """Return the fixed job-local environment for an owned diagnostic worker."""
    # Do not inherit PYTHONPATH, virtualenv/conda, credentials, username, custom
    # CUDA options or arbitrary package launch settings. PyTorch otherwise asks
    # for a username to choose its inductor cache, which fails in this minimal
    # Windows environment because Python's Unix-only ``pwd`` module is absent.
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"SYSTEMROOT", "WINDIR"}}
    env.update({"TEMP": str(directory), "TMP": str(directory),
                "TORCHINDUCTOR_CACHE_DIR": str(directory / "torchinductor"),
                "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"})
    return env


def _validate_result(result, request, interpreter):
    keys = {"protocol", "job_id", "operation", "python", "executable", "platform", "machine",
            "versions", "device", "model_execution", "framework_check", "framework_message", "inventory_sha256"}
    if request["operation"] == "runtime.qualify_devices":
        keys.add("hardware")
    if not isinstance(result, dict) or set(result) != keys:
        raise RuntimeError("Invalid diagnostic response schema.")
    if type(result["protocol"]) is not int or any(result[k] != request[k] for k in request) or result["model_execution"] is not False:
        raise RuntimeError("Diagnostic response identity or operation mismatch.")
    qualifying = request["operation"] in {"runtime.qualify_cpu", "runtime.qualify_devices"}
    expected_checks = {"cpu_smoke_passed", "unavailable"} if qualifying else {"not_requested"}
    if result["framework_check"] not in expected_checks:
        raise RuntimeError("Unexpected framework qualification claim.")
    expected_device = "cpu" if result["framework_check"] == "cpu_smoke_passed" else "not_probed"
    if result["device"] != expected_device or not isinstance(result["versions"], dict):
        raise RuntimeError("Unsupported diagnostic response capabilities.")
    message = result["framework_message"]
    if result["framework_check"] == "unavailable":
        if not isinstance(message, str) or not message or len(message) > 2048:
            raise RuntimeError("Missing bounded framework failure reason.")
    elif message is not None:
        raise RuntimeError("Unexpected framework failure reason.")
    inventory = result["inventory_sha256"]
    if request["operation"] == "diagnostic.echo":
        if inventory is not None:
            raise RuntimeError("Unexpected inventory in echo result.")
    elif not isinstance(inventory, str) or len(inventory) != 64 or any(ch not in "0123456789abcdef" for ch in inventory):
        raise RuntimeError("Invalid dependency inventory fingerprint.")
    for key in ("python", "platform", "machine", "executable"):
        if not isinstance(result[key], str) or not result[key] or len(result[key]) > 4096:
            raise RuntimeError(f"Invalid diagnostic identity field: {key}.")
    if Path(result["executable"]).resolve() != interpreter.resolve():
        raise RuntimeError("Selected interpreter identity does not match its response.")
    expected = {"nnunetv2", "torch", "numpy", "scipy", "SimpleITK"} if request["operation"] != "diagnostic.echo" else set()
    if set(result["versions"]) != expected or any(
        value is not None and (not isinstance(value, str) or not value or len(value) > 128)
        for value in result["versions"].values()
    ):
        raise RuntimeError("Invalid diagnostic version inventory.")
    if result["framework_check"] == "cpu_smoke_passed" and any(value is None for value in result["versions"].values()):
        raise RuntimeError("CPU qualification cannot pass with missing required distributions.")

    if request["operation"] == "runtime.qualify_devices":
        hardware = result["hardware"]
        if result["framework_check"] == "unavailable":
            if hardware is not None:
                raise RuntimeError("Failed framework check cannot qualify devices")
        else:
            if (not isinstance(hardware, dict) or set(hardware) != {"cpu_available", "cuda_devices", "errors"}
                    or hardware["cpu_available"] is not True
                    or not isinstance(hardware["cuda_devices"], list) or len(hardware["cuda_devices"]) > 16
                    or not isinstance(hardware["errors"], list) or len(hardware["errors"]) > 17
                    or any(not isinstance(e, str) or len(e) > 1024 for e in hardware["errors"])):
                raise RuntimeError("Invalid device qualification")
            seen = set()
            for device in hardware["cuda_devices"]:
                if (not isinstance(device, dict) or set(device) != {"device_id", "name", "memory_bytes"}
                        or device["device_id"] not in {f"cuda:{i}" for i in range(16)}
                        or device["device_id"] in seen or not isinstance(device["name"], str)
                        or not device["name"] or len(device["name"]) > 256
                        or type(device["memory_bytes"]) is not int or device["memory_bytes"] <= 0):
                    raise RuntimeError("Invalid qualified CUDA device")
                seen.add(device["device_id"])


class _Database:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self.connection

    def __exit__(self, kind, value, traceback):
        try:
            if kind is None:
                self.connection.commit()
            else:
                self.connection.rollback()
        finally:
            self.connection.close()
