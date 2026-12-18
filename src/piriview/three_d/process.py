"""Owned renderer-child lifetime, with polling and bounded shutdown; no VTK/Qt."""
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .communication import _retry, read_message


@dataclass(frozen=True)
class ProcessStatus:
    running: bool = False
    ready: bool = False
    message: str = "Ready to open a loaded or test 3D scene."
    state: dict | None = None


def _failure(message, stage, code=None):
    # Keep a bounded, non-patient failure record. Never copy a scene or raw child log.
    root = os.environ.get("LOCALAPPDATA")
    if root and (Path(sys.executable).parent / "piriview-runtime.json").is_file():
        try:
            from piriview import __version__
            path = Path(root) / "PiriView Community" / "Diagnostics" / "last-3d.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"stage": stage, "exit": code, "time": int(time.time()),
                                        "version": __version__}), encoding="utf-8")
            message += " Run PiriView Diagnostics from the Start menu."
        except OSError:
            pass
    return ProcessStatus(message=message)


class RendererProcess:
    def __init__(self, package_writer=None):
        self._package_writer = package_writer
        self._child = None
        self._temporary = None
        self._progress_stamp = None
        self._misses = {}
        self._report = None
        self._started = 0.
        self._status = ProcessStatus()

    @property
    def pid(self):
        return None if self._child is None else self._child.pid

    def start(self, scene=None):
        if self.poll().running:
            return self._status
        try:
            self._temporary = tempfile.TemporaryDirectory(prefix="piriview-3d-")
            output = Path(self._temporary.name)
            flags = ["-I", "-B", "-X", "utf8"] if (Path(sys.executable).parent / "piriview-runtime.json").is_file() else []
            command = [sys.executable, *flags, "-m", "piriview.three_d.diagnostic", "--interactive", "--output", str(output)]
            if scene is not None:
                from piriview.three_d.package import write_scene
                (self._package_writer or write_scene)(output, scene)
                command.extend(("--scene", str(output)))
            # No pipes to fill or block; the package is an immutable snapshot.
            with (output / "child.log").open("wb") as log:
                self._child = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, TypeError, ValueError, MemoryError) as error:
            self._cleanup()
            self._status = _failure(f"Could not start 3D: {error}", "start")
            return self._status
        self._progress_stamp = None
        self._misses.clear()
        self._report = None
        self._started = time.monotonic()
        self._status = ProcessStatus(True, False, "Opening 3D scene…")
        return self._status

    def _read(self, name, previous=None, *, final=False):
        path = Path(self._temporary.name) / (name + ".json")
        try:
            value, stamp = _retry(lambda: read_message(path)) if final else read_message(path)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError) as error:
            # Missing is normal before the first publication and for synthetic scenes.
            if not isinstance(error, FileNotFoundError) or previous is not None:
                self._misses[name] = self._misses.get(name, 0) + 1
                if self._misses[name] == 3 or final:
                    logging.getLogger(__name__).warning("3D %s read failed (%s)", name, type(error).__name__)
            return previous, None
        self._misses.pop(name, None)
        return value, stamp

    def poll(self):
        if self._child is None:
            return self._status
        code = self._child.poll()
        final = code is not None
        self._report, _ = self._read("report", self._report, final=final)
        report = self._report or {}
        state, _ = self._read("state", self._status.state, final=final)
        ready = report.get("status") == "ready"
        if not final:
            message, stamp = self._read("progress")
        missed = [name for name, count in self._misses.items() if count >= 3 or final]
        warning = " Could not read 3D " + ", ".join(missed) + "." if missed else ""
        if not final:
            if message and stamp != self._progress_stamp:
                self._progress_stamp = stamp
                self._started = time.monotonic()
                self._status = ProcessStatus(True, ready, message + warning, state)
            elif ready:
                self._status = ProcessStatus(True, True,
                    "3D scene open. Render data is a read-only snapshot." + warning, state)
            elif time.monotonic() - self._started > 60:
                self.stop()
                self._status = _failure("3D startup timed out. The main viewer remains available." + warning, "timeout")
            elif warning or state is not None:
                self._status = ProcessStatus(True, False, "Opening 3D scene…" + warning, state)
            return self._status
        reason = report.get("reason")
        message = ("3D window closed." if code == 0 else
                   f"3D stopped (exit {code}). {reason or 'Graphics startup failed; the main viewer remains available.'}")
        message += warning
        self._cleanup()
        if code == 0 and report.get("status") != "ready" and not self._status.ready:
            self._status = _failure("3D closed before initialization. Check the graphics driver." + warning, "early-close", code)
        elif code:
            self._status = _failure(message, "renderer", code)
        else:
            self._status = ProcessStatus(message=message, state=state)
        return self._status

    def stop(self):
        if self._child is not None and self._child.poll() is None:
            self._child.terminate()
            try:
                self._child.wait(timeout=1.)
            except subprocess.TimeoutExpired:
                self._child.kill()
                self._child.wait(timeout=1.)
        self._cleanup()
        self._status = ProcessStatus(message="3D window closed.")

    def _cleanup(self):
        self._child = None
        if self._temporary is not None:
            try:
                _retry(self._temporary.cleanup)
            except OSError as error:
                logging.getLogger(__name__).warning(
                    "3D temporary directory cleanup failed (OS error %s)", error.errno)
            finally:
                self._temporary = None
