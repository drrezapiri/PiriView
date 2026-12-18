"""Bounded transient log presentation helpers; no Qt or persistent TRAIN state."""

import codecs
import os
from pathlib import Path

LOG_CHUNK_BYTES = 64 * 1024
LOG_TAIL_BYTES = 256 * 1024


class TrainingLogReader:
    """Incremental UTF-8 reader; follow append, replacement, truncation and path changes."""

    def __init__(self):
        self.path = None
        self.identity = None
        self.offset = 0
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")

    def read(self, path):
        path = None if path is None else Path(path)
        reset = path != self.path
        if reset:
            self.path, self.identity, self.offset = path, None, 0
            self.decoder.reset()
        if path is None:
            return "", reset
        try:
            if path.is_symlink():
                return "", reset
            with path.open("rb") as stream:
                info = os.fstat(stream.fileno())
                identity = (info.st_dev, info.st_ino)
                if identity != self.identity or info.st_size < self.offset:
                    self.offset = 0
                    self.decoder.reset()
                    self.identity = identity
                    reset = True
                prefix = ""
                if self.offset == 0 and info.st_size > LOG_TAIL_BYTES:
                    self.offset = info.st_size - LOG_TAIL_BYTES
                    prefix = (
                        "[Earlier log output omitted; Save full log preserves it.]\n"
                    )
                stream.seek(self.offset)
                data = stream.read(LOG_CHUNK_BYTES)
                self.offset += len(data)
                return prefix + self.decoder.decode(data), reset
        except OSError:
            # Preparing may precede file creation. Retry on the next UI tick.
            return "", reset


def runtime_failure_message(path, operation, *, start_offset=0):
    """Recognize a bounded error from this attempt, never from an earlier appended job."""
    generic = "nnU-Net failed; inspect the live TRAIN log for details"
    try:
        path = Path(path)
        if path.is_symlink():
            return generic
        with path.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(start_offset, stream.tell() - LOG_TAIL_BYTES))
            text = stream.read(LOG_TAIL_BYTES).decode("utf-8", "replace")
        _, separator, attempt = text.rpartition(f"=== {operation} ===")
        # Another operation after that header belongs to a different attempt.
        if separator and "=== " not in attempt:
            lowered = attempt.lower()
            # Report the cause before the downstream augmenter/cleanup errors.
            if "paging file is too small" in lowered or "winerror 1455" in lowered:
                return (
                    "Windows memory/page-file capacity was exhausted. "
                    "An AI worker could not load or allocate memory. "
                    "Check available RAM and Windows paging-file settings; see the live TRAIN log."
                )
            if "CUDA out of memory" in attempt:
                return (
                    "CUDA out of memory: this training plan exceeded available GPU memory. "
                    "Try a smaller batch size in Training Setup. If it still fails, "
                    "a smaller-patch plan is needed. See the live TRAIN log."
                )
            if "MemoryError" in attempt or "not enough memory" in lowered:
                return "System memory exhausted during AI execution; see the live TRAIN log."
            dependencies = [
                line
                for line in attempt.splitlines()
                if line.startswith(("ModuleNotFoundError:", "ImportError:"))
            ]
            if dependencies:
                return (
                    "AI runtime dependency failed: "
                    + dependencies[0][:500]
                    + " See the live TRAIN log."
                )
            if "background workers are no longer alive" in attempt:
                return (
                    "An AI background worker stopped. Inspect the earlier exceptions "
                    "in the live TRAIN log for the underlying cause."
                )
    except OSError:
        pass
    return generic
