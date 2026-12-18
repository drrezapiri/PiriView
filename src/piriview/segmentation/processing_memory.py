"""Resource accounting and scoped scratch arrays for immutable mask operations.

Available memory already excludes resident application/OS allocations. Keep half
available as headroom, honour Linux container limits, and never count swap as RAM.
Scratch files are private to one calculation and never become committed storage.
"""
from contextlib import AbstractContextManager
import ctypes
import math
import os
from pathlib import Path
import shutil
import tempfile
import numpy as np

MiB = 1024**2


def available_memory():
    if os.name == "nt":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in
                ("total", "available", "page_total", "page_available", "virtual_total", "virtual_available", "extended")]
        status = MemoryStatus(); status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.available)
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        free = int(fields["MemAvailable"].split()[0]) * 1024
        for directory in (Path("/sys/fs/cgroup"),):
            limit = directory / "memory.max"
            if not limit.exists():
                # cgroup v1 hosts and systems without a mounted controller.
                legacy = directory / "memory" / "memory.limit_in_bytes"
                if legacy.exists():
                    free = min(free, int(legacy.read_text()) - int((legacy.parent / "memory.usage_in_bytes").read_text()))
                continue
            maximum = limit.read_text().strip()
            if maximum != "max":
                free = min(free, int(maximum)-int(directory.joinpath("memory.current").read_text()))
        return max(0, free)
    except (OSError, KeyError, ValueError):
        # Conservative fallback on platforms without a supported memory query.
        return 256 * MiB


def memory_budget():
    return max(0, available_memory() // 2)


def require_memory(required, purpose):
    budget = memory_budget()
    if required > budget:
        raise ValueError(f"{purpose} needs {required / MiB:.0f} MiB of additional RAM; "
                         f"safe available budget is {budget / MiB:.0f} MiB. "
                         "Half of currently available physical RAM remains reserved. "
                         "Close unused images/applications or choose a smaller extent.")
    return budget


class Scratch(AbstractContextManager):
    """Bound RAM and disk reservations, including concurrently live intermediates."""
    def __init__(self, ram_bytes=None):
        self.ram_bytes = min(512 * MiB, memory_budget() // 4 if ram_bytes is None else ram_bytes)
        self.ram_used = 0
        self.disk_used = 0
        self.directory = tempfile.TemporaryDirectory(prefix="piriview-postprocess-")
        self.mapped = []
        self.next_file = 0

    def array(self, shape, dtype, *, zero=False, disk=False):
        size = math.prod(shape) * np.dtype(dtype).itemsize
        if not disk and self.ram_used + size <= self.ram_bytes:
            self.ram_used += size
            return np.zeros(shape, dtype) if zero else np.empty(shape, dtype)
        free = shutil.disk_usage(self.directory.name).free
        if size > free - 256 * MiB or self.disk_used + size > 32 * 1024**3:
            raise ValueError(f"Post-processing scratch needs {size / MiB:.0f} MiB more disk space "
                             f"({free / MiB:.0f} MiB free). Free temporary-drive space or use a smaller extent.")
        path = Path(self.directory.name) / str(self.next_file)
        self.next_file += 1
        result = np.memmap(path, mode="w+", dtype=dtype, shape=shape)
        self.mapped.append(result); self.disk_used += size
        if zero:
            result[:] = 0
        return result

    def release(self, array):
        """Release scratch after its last view is gone; callers drop RAM refs."""
        if isinstance(array, np.memmap):
            index = next(i for i, item in enumerate(self.mapped) if item is array)
            self.mapped.pop(index)
            self.disk_used -= array.nbytes
            path = Path(array.filename)
            array._mmap.close()
            path.unlink()
        else:
            self.ram_used -= array.nbytes

    def __exit__(self, *args):
        # Windows requires mappings closed before unlink. No array escapes caller.
        for array in reversed(self.mapped):
            array._mmap.close()
        self.directory.cleanup()


# Worker-local reporting works for nested physical-plane/AI consumers too. Qt
# installs a queued signal callback; numerical code never holds a QWidget.
from contextvars import ContextVar
progress_callback = ContextVar("postprocessing_progress", default=None)


def report(value, message):
    callback = progress_callback.get()
    if callback is not None:
        callback(value, message)
