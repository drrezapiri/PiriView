"""Small JSON messages between one renderer and its polling parent."""
import json
import logging
import os
from pathlib import Path
import tempfile
import time

from .models import SceneState


_log = logging.getLogger(__name__)


def _sharing_error(error):
    # Access denied can also be permanent. Never retry by errno alone.
    return getattr(error, "winerror", None) in (5, 32, 33)


def _retry(operation):
    for delay in (.004, .008, .016):
        try:
            return operation()
        except OSError as error:
            if not _sharing_error(error):
                raise
            time.sleep(delay)
    return operation()


def publish(path, value):
    data = json.dumps(value, allow_nan=False).encode("utf-8")

    def attempt():
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.stem + "-",
                                             suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            temporary.replace(path)
            temporary = None
        finally:
            if temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError as error:
                    # The process owner also removes this directory on exit.
                    _log.warning("3D %s temporary cleanup failed (%s)", path.stem, error.errno)

    _retry(attempt)


def publish_optional(path, value, warn):
    try:
        publish(path, value)
        return True
    except OSError as error:
        code = getattr(error, "winerror", None) or error.errno
        warn(f"3D {path.stem} synchronization failed (OS error {code}). "
             "The main viewer may retain earlier settings.")
        return False


class StatePublisher:
    """Qt thread only. A single-shot timer always consults the newest snapshot."""

    def __init__(self, output, timer, warn):
        self.path = output / "state.json"
        self.timer = timer
        self.warn = warn
        self.pending = None
        timer.setSingleShot(True)
        timer.timeout.connect(self.flush)

    def update(self, state):
        self.timer.stop()
        self.pending = state.to_dict()
        if not self.flush():
            self.timer.start(250)

    def flush(self):
        if self.pending is None:
            return True
        if publish_optional(self.path, self.pending, self.warn):
            self.pending = None
            return True
        return False

    def close(self):
        self.timer.stop()
        self.flush()


def read_message(path):
    """Bound the read itself. Close before parsing, including on malformed input."""
    limit = 1024 if path.stem == "progress" else 65536
    with path.open("rb") as stream:
        stamp = os.fstat(stream.fileno()).st_mtime_ns
        raw = stream.read(limit)
    if len(raw) >= limit:
        raise ValueError("Oversized renderer message")
    value = json.loads(raw.decode("utf-8"))
    if path.stem == "progress":
        if not isinstance(value, str) or not value:
            raise ValueError("Invalid progress")
    elif path.stem == "state":
        SceneState.from_dict(value)
    elif (not isinstance(value, dict) or value.get("status") not in ("ready", "failed", "unavailable")
          or not isinstance(value.get("reason", ""), str)):
        raise ValueError("Invalid renderer report")
    return value, stamp
