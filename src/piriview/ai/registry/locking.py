"""Small cross-platform advisory lock for registry mutations."""

from __future__ import annotations

import os
from pathlib import Path
import time

from .models import RegistryError


class RegistryMutationLock:
    """Serialize import/removal/recovery across PiriView processes."""

    def __init__(self, path: Path, *, timeout_seconds: float = 5.0):
        self._path = path
        self._timeout_seconds = max(0.0, timeout_seconds)
        self._handle = None

    def __enter__(self) -> "RegistryMutationLock":
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle = self._path.open("a+b")
        deadline = time.monotonic() + self._timeout_seconds
        while True:
            try:
                _try_lock(handle)
                self._handle = handle
                return self
            except OSError as error:
                if time.monotonic() >= deadline:
                    handle.close()
                    raise RegistryError(
                        "registry_busy",
                        "Another PiriView process is changing the AI registry.",
                    ) from error
                time.sleep(0.05)

    def __exit__(self, exc_type, exc, traceback) -> None:
        if self._handle is None:
            return
        try:
            _unlock(self._handle)
        finally:
            self._handle.close()
            self._handle = None


if os.name == "nt":
    import msvcrt

    def _try_lock(handle) -> None:
        handle.seek(0)
        if handle.read(1) == b"":
            handle.seek(0)
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(handle) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(handle) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
