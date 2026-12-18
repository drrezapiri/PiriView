"""Windows process-tree ownership. No shell, inherited handles or breakaway."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import time


class OwnedProcess:
    """Create suspended, assign a kill-on-close Job Object, then resume.

    Windows is the qualified platform for this bounded checkpoint. Refuse launch
    elsewhere until equivalent crash/descendant containment is implemented.
    """

    def __init__(self, argv: list[str], cwd: Path, env: dict[str, str], *, memory_bytes: int,
                 active_process_limit: int = 8):
        if os.name != "nt":
            raise RuntimeError("Owned AI diagnostic workers are currently supported on Windows only.")
        if type(active_process_limit) is not int or not 1 <= active_process_limit <= 128:
            raise ValueError("Owned process limit must be between 1 and 128.")
        import ctypes as c
        from ctypes import wintypes as w

        class Basic(c.Structure):
            _fields_ = [("per_process", c.c_int64), ("per_job", c.c_int64),
                        ("flags", w.DWORD), ("min_working", c.c_size_t),
                        ("max_working", c.c_size_t), ("active_limit", w.DWORD),
                        ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD)]

        class IO(c.Structure):
            _fields_ = [(name, c.c_uint64) for name in
                        ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

        class Limits(c.Structure):
            _fields_ = [("basic", Basic), ("io", IO), ("process_memory", c.c_size_t),
                        ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t)]

        class Startup(c.Structure):
            _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
                        ("title", w.LPWSTR), ("x", w.DWORD), ("y", w.DWORD),
                        ("xsize", w.DWORD), ("ysize", w.DWORD), ("xchars", w.DWORD),
                        ("ychars", w.DWORD), ("fill", w.DWORD), ("flags", w.DWORD),
                        ("show", w.WORD), ("reserved2size", w.WORD), ("reserved2", c.c_void_p),
                        ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]

        class Info(c.Structure):
            _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE),
                        ("pid", w.DWORD), ("tid", w.DWORD)]

        api = c.WinDLL("kernel32", use_last_error=True)
        signatures = {
            "CreateJobObjectW": ([c.c_void_p, w.LPCWSTR], w.HANDLE),
            "SetInformationJobObject": ([w.HANDLE, c.c_int, c.c_void_p, w.DWORD], w.BOOL),
            "AssignProcessToJobObject": ([w.HANDLE, w.HANDLE], w.BOOL),
            "TerminateJobObject": ([w.HANDLE, w.UINT], w.BOOL),
            "QueryInformationJobObject": ([w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p], w.BOOL),
            "CreateProcessW": ([w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p, w.BOOL,
                                w.DWORD, c.c_void_p, w.LPCWSTR, c.POINTER(Startup), c.POINTER(Info)], w.BOOL),
            "ResumeThread": ([w.HANDLE], w.DWORD),
            "WaitForSingleObject": ([w.HANDLE, w.DWORD], w.DWORD),
            "GetExitCodeProcess": ([w.HANDLE, c.POINTER(w.DWORD)], w.BOOL),
            "TerminateProcess": ([w.HANDLE, w.UINT], w.BOOL),
            "CloseHandle": ([w.HANDLE], w.BOOL),
        }
        for name, (args, result) in signatures.items():
            getattr(api, name).argtypes = args
            getattr(api, name).restype = result
        self._api, self._c, self._w = api, c, w
        self._job = api.CreateJobObjectW(None, None)
        self._process = None
        if not self._job:
            raise c.WinError(c.get_last_error())
        info = Info()
        try:
            limits = Limits()
            # KILL_ON_JOB_CLOSE | JOB_MEMORY | ACTIVE_PROCESS. No breakaway flags.
            limits.basic.flags = 0x2000 | 0x200 | 0x8
            limits.basic.active_limit = active_process_limit
            limits.job_memory = memory_bytes
            if not api.SetInformationJobObject(self._job, 9, c.byref(limits), c.sizeof(limits)):
                raise c.WinError(c.get_last_error())
            startup = Startup()
            startup.cb = c.sizeof(startup)
            command = c.create_unicode_buffer(subprocess.list2cmdline(argv))
            environment = c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in sorted(env.items())) + "\0\0")
            if not api.CreateProcessW(argv[0], command, None, None, False,
                                      0x4 | 0x08000000 | 0x400, environment, str(cwd),
                                      c.byref(startup), c.byref(info)):
                raise c.WinError(c.get_last_error())
            self._process, self.pid = info.process, info.pid
            if not api.AssignProcessToJobObject(self._job, info.process):
                raise c.WinError(c.get_last_error())
            if api.ResumeThread(info.thread) == 0xFFFFFFFF:
                raise c.WinError(c.get_last_error())
        except Exception:
            if info.process:
                api.TerminateProcess(info.process, 1)
                api.WaitForSingleObject(info.process, 5000)
            self.close()
            raise
        finally:
            if info.thread:
                api.CloseHandle(info.thread)

    def poll(self) -> int | None:
        result = self._api.WaitForSingleObject(self._process, 0)
        if result == 258:
            return None
        if result != 0:
            raise OSError("Could not confirm worker state.")
        code = self._w.DWORD()
        if not self._api.GetExitCodeProcess(self._process, self._c.byref(code)):
            raise OSError("Could not read worker exit status.")
        return code.value

    def stop(self, timeout: float = 5.0) -> None:
        if not self._job:
            return
        if not self._api.TerminateJobObject(self._job, 1):
            raise OSError("Could not terminate the owned worker tree.")
        # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION: 4 LARGE_INTEGER + 4 DWORD.
        class Accounting(self._c.Structure):
            _fields_ = [("times", self._c.c_int64 * 4), ("page_faults", self._w.DWORD),
                        ("total", self._w.DWORD), ("active", self._w.DWORD), ("terminated", self._w.DWORD)]
        deadline = time.monotonic() + timeout
        while True:
            value = Accounting()
            if not self._api.QueryInformationJobObject(
                self._job, 1, self._c.byref(value), self._c.sizeof(value), None
            ):
                raise OSError("Could not confirm owned worker-tree shutdown.")
            # Termination is asynchronous: zero active job members can precede
            # the direct process handle becoming signaled. Require both within
            # the same deadline before cleanup or session release.
            if value.active == 0 and self.poll() is not None:
                return
            if time.monotonic() >= deadline:
                raise TimeoutError("Owned worker tree did not stop; session switch blocked.")
            time.sleep(0.02)

    def close(self) -> None:
        for name in ("_job", "_process"):
            handle = getattr(self, name, None)
            if handle:
                self._api.CloseHandle(handle)
                setattr(self, name, None)
