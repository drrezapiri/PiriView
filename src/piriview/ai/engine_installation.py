"""Per-machine engine registration and owned, cancellable installation.

Uses the existing runtime owner/process tree; never writes experiment configuration.
Only built-in provider metadata supplies install commands. External roots are never
deleted. Persisted diagnostics describe last checks, not current execution grants.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import sys
import threading
import time
from uuid import uuid4

from piriview.ai.runtime.owned import OwnedProcess
from piriview.ai.runtime.service import _diagnostic_environment

MARKER = ".piriview-engine.json"
NNUNET_VERSION = "2.8.1"
TORCH_VERSION = "2.11.0"


def interpreter_at(location):
    path = Path(location).expanduser()
    if not path.is_absolute() or path.is_symlink():
        raise ValueError(
            "Choose an absolute installed Python environment or executable."
        )
    if path.is_dir():
        candidates = (
            path / "python.exe",
            path / "Scripts" / "python.exe",
            path / "bin" / "python",
        )
        path = next((p for p in candidates if p.is_file()), path / "python.exe")
    if not path.is_file():
        raise ValueError("The installation does not contain a Python executable.")
    # venv's POSIX Python may intentionally be a symlink; runtime.configure owns
    # its existing strict executable trust policy. Windows links are rejected.
    return path


def command_paths(interpreter):
    root = Path(interpreter).parent
    windows = root / "Scripts"
    if windows.is_dir():
        return tuple(
            windows / (name + ".exe")
            for name in ("nnUNetv2_plan_and_preprocess", "nnUNetv2_train")
        )
    if root.name in {"Scripts", "bin"}:
        return tuple(
            root / (name + (".exe" if os.name == "nt" else ""))
            for name in ("nnUNetv2_plan_and_preprocess", "nnUNetv2_train")
        )
    return tuple(
        windows / (name + ".exe")
        for name in ("nnUNetv2_plan_and_preprocess", "nnUNetv2_train")
    )


def linked(path):
    """Reject both symbolic links and Windows junction/reparse roots."""
    return path.is_symlink() or (
        path.exists()
        and bool(
            getattr(path.stat(), "st_file_attributes", 0)
            & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
    )


class LocalNNUNetInstallation:
    def __init__(self, runtime, engine_id, *, process_factory=OwnedProcess):
        self.runtime = runtime
        self.engine_id = engine_id
        self.process_factory = process_factory
        self._lock = threading.RLock()
        self.root = (
            None
            if runtime is None or not hasattr(runtime, "root")
            else runtime.root.parent / "engines"
        )
        self.path = None if self.root is None else self.root / "registrations.json"

    @property
    def default_directory(self):
        if self.root is None:
            raise ValueError("The runtime service is unavailable; restart PiriView.")
        return self.root / self.engine_id

    def read(self):
        with self._lock:
            if self.path is None or not self.path.exists():
                return None
            if self.path.is_symlink() or self.path.stat().st_size > 256 * 1024:
                raise ValueError("Unsafe engine registration file")
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("schema_version") != 1:
                raise ValueError("Unsupported local engine registry version")
            return data["engines"].get(self.engine_id)

    def write(self, record):
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            if self.path.is_symlink():
                raise ValueError("Unsafe engine registration file")
            data = (
                {"schema_version": 1, "engines": {}}
                if not self.path.exists()
                else json.loads(self.path.read_text(encoding="utf-8"))
            )
            if record is None:
                data["engines"].pop(self.engine_id, None)
            else:
                data["engines"][self.engine_id] = record
            temp = self.root / (str(uuid4()) + ".tmp")
            try:
                with temp.open("x", encoding="utf-8") as stream:
                    json.dump(data, stream, sort_keys=True, allow_nan=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)

    def require_idle(self):
        if (
            self.runtime is None
            or getattr(self.runtime, "engine_busy", lambda: False)()
        ):
            raise ValueError(
                "Wait for active AI jobs and process-tree cleanup before managing engines."
            )

    def adopt(self):
        """Restore prior explicit machine registration; migrate old trusted setup."""
        record = self.read()
        configuration = None if self.runtime is None else self.runtime.configuration()
        if record is None and configuration is not None and self.root is not None:
            record = {
                "engine_id": self.engine_id,
                "ownership": "external",
                "interpreter": configuration["interpreter"],
                "location": str(Path(configuration["interpreter"]).parent),
                "executable_sha": configuration["executable_sha"],
                "state": "registered",
                "last_diagnostic": None,
            }
            self.write(record)
        elif (
            record is not None
            and (
                configuration is None
                or configuration["interpreter"] != record["interpreter"]
            )
            and Path(record["interpreter"]).is_file()
        ):
            from piriview.ai.runtime.service import _hash

            if _hash(Path(record["interpreter"])) == record[
                "executable_sha"
            ] and record["state"] not in {"installing", "failed", "cancelled"}:
                self.runtime.configure(Path(record["interpreter"]), trusted=True)

    def register(self, location, *, trusted, engine):
        self.require_idle()
        if trusted is not True:
            raise ValueError(
                "Confirm trust of the existing Python runtime and its installed packages."
            )
        interpreter = interpreter_at(location)
        previous = self.read()
        if (
            previous
            and previous["ownership"] == "managed"
            and Path(previous["interpreter"]) != interpreter
        ):
            raise ValueError(
                "Remove the managed installation before registering a replacement."
            )
        commands = command_paths(interpreter)
        if any(not p.is_file() or p.is_symlink() for p in commands):
            raise ValueError(
                "This Python environment does not provide the required nnU-Net commands."
            )
        engine._check_launchers(interpreter, commands)
        reservation = self.runtime.begin_engine_management()
        try:
            self.runtime.configure(
                interpreter, trusted=True, maintenance_token=reservation
            )
            config = self.runtime.configuration()
            same_managed = (
                previous
                and previous["ownership"] == "managed"
                and previous["interpreter"] == config["interpreter"]
            )
            record = (
                dict(previous)
                if same_managed
                else {
                    "engine_id": self.engine_id,
                    "ownership": "external",
                    "location": str(
                        Path(location)
                        if Path(location).is_dir()
                        else interpreter.parent
                    ),
                }
            )
            record.update(
                interpreter=config["interpreter"],
                executable_sha=config["executable_sha"],
                state="registered",
                last_diagnostic=None,
            )
            self.write(record)
        finally:
            self.runtime.end_engine_management(reservation)
        return engine.diagnose()

    def metadata(self):
        return {
            "required_python": "CPython 3.11–3.13 with venv/pip",
            "torch": TORCH_VERSION,
            "nnunetv2": NNUNET_VERSION,
            "package_source": "https://pypi.org/simple",
            "torch_sources": {
                "cpu": "https://download.pytorch.org/whl/cpu",
                "cuda": "https://download.pytorch.org/whl/cu128",
            },
            "estimated_download_bytes": None,
            "estimated_installed_bytes": None,
            "install_variants": [
                {
                    "id": "cpu",
                    "name": "CPU (works without NVIDIA)",
                    "device_type": "cpu",
                },
                {"id": "cuda", "name": "CUDA 12.8 (NVIDIA)", "device_type": "cuda"},
            ],
            "manual_setup": [
                "python -m venv <dedicated-engine-directory>",
                f"<engine-python> -m pip install --index-url <selected-torch-source> torch=={TORCH_VERSION}",
                f"<engine-python> -m pip install --index-url https://pypi.org/simple nnunetv2=={NNUNET_VERSION}",
                "Add existing installation and Diagnose / Test in AI → AI Engines",
            ],
            "repair": "Remove a confirmed managed installation and Install again; external environments are never repaired automatically.",
        }

    def install(
        self, engine, *, directory=None, variant="cpu", cancel=None, progress=None
    ):
        self.require_idle()
        if self.read() is not None or self.runtime.configuration() is not None:
            raise ValueError(
                "An engine is already registered. Remove/unregister it before installing a replacement."
            )
        if variant not in {"cpu", "cuda"}:
            raise ValueError("Choose the built-in CPU or CUDA installation variant")
        if getattr(sys, "frozen", False) or not (3, 11) <= sys.version_info[:2] <= (
            3,
            13,
        ):
            raise ValueError(
                "Managed setup currently requires PiriView launched with CPython 3.11–3.13."
            )
        target = (
            self.default_directory
            if directory is None
            else Path(directory).expanduser()
        )
        if not target.is_absolute() or any(
            linked(p) for p in (target, *target.parents)
        ):
            raise ValueError(
                "Choose an absolute empty installation directory without linked ancestors"
            )
        target = target.resolve()
        if (
            target == target.parent
            or target == Path.home()
            or target in self.root.parents
        ):
            raise ValueError("Choose a dedicated empty engine directory")
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            raise ValueError(
                "Installation directory must be empty; existing files will not be overwritten."
            )
        token = str(uuid4())
        interpreter = target / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        record = {
            "engine_id": self.engine_id,
            "ownership": "managed",
            "location": str(target),
            "interpreter": str(interpreter),
            "executable_sha": "",
            "state": "installing",
            "token": token,
            "variant": variant,
            "last_diagnostic": None,
        }
        cancel = cancel or threading.Event()
        progress = progress or (lambda value, message: None)
        reservation = self.runtime.begin_engine_management()
        release = True
        try:
            target.mkdir(parents=True, exist_ok=True)
            (target / MARKER).write_text(
                json.dumps({"engine_id": self.engine_id, "token": token}),
                encoding="utf-8",
            )
            self.write(record)
            env = _diagnostic_environment(target)
            env.update(
                PATH=os.environ.get("PATH", ""),
                PYTHONUNBUFFERED="1",
                PIP_CONFIG_FILE=os.devnull,
                PIP_NO_INPUT="1",
            )
            if os.name != "nt":
                env["HOME"] = str(target)
            request = target / "install.request.json"
            request.write_text(
                json.dumps({"target": str(target), "variant": variant}),
                encoding="utf-8",
            )
            launch_directory = next(
                (p for p in (target, *target.parents) if len(str(p)) <= 240),
                target.parent,
            )
            argv = [
                sys.executable,
                "-I",
                "-u",
                str(Path(__file__).with_name("engine_install_worker.py")),
                str(request),
            ]
            message = "Installing engine"
            if cancel.is_set():
                raise InterruptedError(
                    "Installation cancelled; partial managed files remain removable."
                )
            progress(0, message)
            process = self.process_factory(
                argv,
                launch_directory,
                env,
                active_process_limit=32,
                memory_bytes=8 * 1024**3,
            )
            deadline = time.monotonic() + 1800
            try:
                while process.poll() is None:
                    state_path = target / "install.progress.json"
                    if (
                        state_path.is_file()
                        and not state_path.is_symlink()
                        and state_path.stat().st_size < 4096
                    ):
                        try:
                            state = json.loads(state_path.read_text())
                            progress(state["progress"], state["message"])
                        except (ValueError, KeyError, OSError):
                            pass  # an atomic progress update may race polling
                    if cancel.wait(0.1) or time.monotonic() > deadline:
                        raise InterruptedError(
                            "Installation cancelled or timed out; partial files preserved."
                        )
                code = process.poll()
            finally:
                try:
                    process.stop()
                    process.close()
                except Exception:
                    release = False
                    self._unconfirmed_process = process
                    raise
            if code != 0:
                raise ValueError(
                    f"{message} failed ({code}). See Details / installation log."
                )
            if cancel.is_set():
                raise InterruptedError(
                    "Installation cancelled; partial files preserved."
                )
            record["state"] = "registered"
            from piriview.ai.runtime.service import _hash

            record["executable_sha"] = _hash(interpreter)
            self.write(record)
            self.runtime.configure(
                interpreter, trusted=True, maintenance_token=reservation
            )
        except Exception as error:
            record.update(
                state="cancelled" if isinstance(error, InterruptedError) else "failed",
                error=str(error),
            )
            self.write(record)
            raise
        finally:
            if release:
                self.runtime.end_engine_management(reservation)
        progress(1, "Qualifying installed engine")
        return engine.diagnose()

    def record_diagnostic(self, job):
        record = self.read()
        if record is None:
            return
        config = self.runtime.configuration()
        if (
            config is None
            or record["interpreter"] != config["interpreter"]
            or record["executable_sha"] != config["executable_sha"]
        ):
            return
        record.update(
            state="registered",
            last_diagnostic={
                "job_id": job.job_id,
                "state": job.state,
                "message": job.message,
                "at": job.updated_at,
                "result": job.result,
            },
        )
        self.write(record)

    def remove(self, *, confirmed=False):
        self.require_idle()
        if confirmed is not True:
            raise ValueError("Confirm engine removal/unregistration first.")
        record = self.read()
        if record is None:
            raise ValueError("No engine installation is registered")
        reservation = self.runtime.begin_engine_management()
        try:
            if record["ownership"] == "managed":
                target = Path(record["location"])
                if target.exists():
                    if (
                        not target.is_absolute()
                        or any(linked(p) for p in (target, *target.parents))
                        or target == target.parent
                        or target == Path.home()
                    ):
                        raise ValueError("Unsafe managed installation root")
                    marker = target / MARKER
                    if (
                        marker.is_symlink()
                        or not marker.is_file()
                        or json.loads(marker.read_text())
                        != {"engine_id": self.engine_id, "token": record.get("token")}
                    ):
                        raise ValueError(
                            "Managed ownership marker does not match; files were not deleted."
                        )
                    shutil.rmtree(target)
            self.runtime.clear_configuration(maintenance_token=reservation)
            self.write(None)
        finally:
            self.runtime.end_engine_management(reservation)
