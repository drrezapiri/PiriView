"""AI-05 diagnostics: fake protocol locally; real owned processes on Windows."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from threading import Event, Thread, Timer
from types import SimpleNamespace

import pytest

from piriview.ai.runtime import RuntimeJobService, RuntimeError
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime.owned import OwnedProcess


def wait(service, job_id, *, timeout_seconds=45):
    # Diagnostics allow 30s of worker time, then owned stop/cleanup. Eight seconds
    # incorrectly rejects valid jobs on a slow runner; retain a bounded test wait.
    deadline = time.monotonic() + timeout_seconds
    last_state = "not polled"
    while time.monotonic() < deadline:
        job = next(job for job in service.jobs() if job.job_id == job_id)
        last_state = job.state
        if job.state not in runtime.ACTIVE:
            return job
        time.sleep(0.01)
    pytest.fail(f"Diagnostic did not reach a terminal state in {timeout_seconds}s (last state: {last_state})")


def test_diagnostic_wait_allows_slow_poll_within_runtime_budget(monkeypatch):
    clock = SimpleNamespace(now=0.0, polls=0)

    def sleep(seconds):
        clock.now += seconds

    def jobs():
        clock.polls += 1
        if clock.polls == 1:
            clock.now += 9
        return (SimpleNamespace(job_id="probe", state="running" if clock.polls == 1 else "succeeded"),)

    monkeypatch.setattr(sys.modules[__name__], "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=sleep))
    assert wait(SimpleNamespace(jobs=jobs), "probe").state == "succeeded"


def test_diagnostic_wait_still_fails_for_nonterminal_job(monkeypatch):
    clock = SimpleNamespace(now=0.0)

    def sleep(seconds):
        clock.now += seconds

    monkeypatch.setattr(sys.modules[__name__], "time", SimpleNamespace(
        monotonic=lambda: clock.now, sleep=sleep))
    service = SimpleNamespace(jobs=lambda: (SimpleNamespace(job_id="probe", state="running"),))
    with pytest.raises(pytest.fail.Exception, match="last state: running"):
        wait(service, "probe", timeout_seconds=0.1)
    assert clock.now >= 0.1


class FakeProcess:
    """Protocol test double; never executes an interpreter or imports models."""
    mode = "success"
    stopped = 0
    active = 0
    peak = 0

    def __init__(self, argv, cwd, env, *, memory_bytes):
        assert argv[1:] == ["-I", str(runtime.WORKER)]
        assert not ({"PYTHONPATH", "SECRET_TOKEN", "USERNAME", "USER", "LOGNAME", "LNAME"} & set(env))
        assert env["TORCHINDUCTOR_CACHE_DIR"] == str(cwd / "torchinductor")
        assert memory_bytes in {512 * 1024**2, 2 * 1024**3}
        self.__class__.active += 1
        self.__class__.peak = max(self.peak, self.active)
        request = json.loads((cwd / "request.json").read_text())
        result = {**request, "python": "3.12.0", "executable": argv[0], "platform": "win32", "machine": "AMD64",
                  "versions": {k: None for k in ("nnunetv2", "torch", "numpy", "scipy", "SimpleITK")}
                  if request["operation"] != "diagnostic.echo" else {},
                  "device": "not_probed", "model_execution": False,
                  "framework_check": "not_requested", "framework_message": None,
                  "inventory_sha256": None if request["operation"] == "diagnostic.echo" else "a" * 64}
        if request["operation"] == "runtime.qualify_cpu":
            result.update(framework_check="cpu_smoke_passed", device="cpu")
            result["versions"] = {key: "1.0" for key in result["versions"]}
        if self.mode == "malformed":
            result["command"] = "rejected"
        if self.mode == "wrong_identity":
            result["job_id"] = "wrong"
        (cwd / "result.json").write_text(json.dumps(result))

    def poll(self):
        return None if self.mode == "hang" else (7 if self.mode == "crash" else 0)

    def stop(self):
        self.__class__.stopped += 1

    def close(self):
        self.__class__.active -= 1


@pytest.fixture
def fake_service(tmp_path, monkeypatch):
    FakeProcess.mode, FakeProcess.stopped, FakeProcess.active, FakeProcess.peak = "success", 0, 0, 0
    monkeypatch.setattr(runtime, "OwnedProcess", FakeProcess)
    service = RuntimeJobService(tmp_path, "profile-one")
    # A synthetic executable is fingerprinted but not run by the test double.
    executable = tmp_path / "python.exe"
    executable.write_bytes(b"synthetic interpreter")
    service.configure(executable, trusted=True)
    yield service
    service.shutdown()


def test_success_is_protocol_evidence_not_model_readiness(fake_service):
    job = wait(fake_service, fake_service.submit("runtime.probe"))
    assert job.state == "succeeded"
    assert job.result["qualification"] == "diagnostic_protocol_only"
    assert job.result["inference_ready"] is False
    assert len(job.result["fingerprint_sha256"]) == 64
    assert not list(fake_service.jobs_root.iterdir())
    assert FakeProcess.stopped >= 1
    assert [event["state"] for event in fake_service.events(job.job_id)] == ["preparing", "running", "validating", "succeeded"]


@pytest.mark.parametrize("mode", ["malformed", "wrong_identity", "crash", "hang"])
def test_invalid_crashed_or_timed_out_worker_fails_closed(fake_service, mode):
    FakeProcess.mode = mode
    job = wait(fake_service, fake_service.submit("diagnostic.echo", timeout_seconds=0.1))
    assert job.state == "failed"
    assert job.result is None
    assert FakeProcess.stopped >= 1


def test_cancel_queue_and_active_then_shutdown(fake_service):
    FakeProcess.mode = "hang"
    first = fake_service.submit("diagnostic.echo")
    second = fake_service.submit("diagnostic.echo")
    fake_service.cancel(second)
    fake_service.shutdown()
    states = {job.job_id: job.state for job in fake_service.jobs()}
    assert states[first] == states[second] == "cancelled"
    with pytest.raises(RuntimeError, match="closing"):
        fake_service.submit("diagnostic.echo")


def test_serial_scheduler_and_untrusted_commands(fake_service):
    ids = [fake_service.submit("diagnostic.echo") for _ in range(5)]
    assert all(wait(fake_service, item).state == "succeeded" for item in ids)
    assert FakeProcess.peak == 1
    for command in ("model.infer", "model.train", "pip install", "cmd.exe", "download"):
        with pytest.raises(RuntimeError, match="Only application-owned"):
            fake_service.submit(command)
    with pytest.raises(RuntimeError, match="Explicit"):
        fake_service.configure(Path(sys.executable))


def test_changed_executable_invalidates_trust(fake_service):
    Path(fake_service.configuration()["interpreter"]).write_bytes(b"changed")
    job = wait(fake_service, fake_service.submit("runtime.probe"))
    assert job.state == "failed"
    assert "changed" in job.message
    assert FakeProcess.stopped == 0


def test_disk_failure_does_not_launch(fake_service, monkeypatch):
    from collections import namedtuple
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(runtime.shutil, "disk_usage", lambda path: usage(100, 100, 0))
    job = wait(fake_service, fake_service.submit("diagnostic.echo"))
    assert job.state == "failed"
    assert "disk" in job.message
    assert FakeProcess.stopped == 0


def test_cpu_qualification_remains_separate_from_model_readiness(fake_service):
    job = wait(fake_service, fake_service.submit("runtime.qualify_cpu"))
    assert job.state == "succeeded"
    assert job.result["qualification"] == "cpu_framework_smoke_only"
    assert job.result["device"] == "cpu"
    assert job.result["inference_ready"] is False


@pytest.mark.parametrize("reader", ["jobs", "configuration", "events"])
def test_owned_database_poll_waits_for_transaction_close(fake_service, monkeypatch, reader):
    original = runtime.sqlite3.connect

    def short_busy_wait(*args, **kwargs):
        kwargs["timeout"] = 0.02
        return original(*args, **kwargs)

    monkeypatch.setattr(runtime.sqlite3, "connect", short_busy_wait)
    acquired, release = Event(), Event()
    errors = []

    def writer():
        try:
            with fake_service._db() as db:
                db.execute("BEGIN EXCLUSIVE")
                db.execute("UPDATE profiles SET consent_at='committed'")
                acquired.set()
                assert release.wait(45)
        except BaseException as error:
            errors.append(error)

    thread = Thread(target=writer, daemon=True)
    timer = Timer(0.2, release.set)
    thread.start()
    try:
        # Synchronization barriers are not performance assertions; allow slow CI I/O.
        assert acquired.wait(30)
        timer.start()
        result = getattr(fake_service, reader)("missing-job") if reader == "events" else getattr(fake_service, reader)()
    finally:
        release.set()
        if timer.ident is not None:
            timer.cancel()
            timer.join(30)
        thread.join(30)
    assert not thread.is_alive()
    assert not errors
    assert result["consent_at"] == "committed" if reader == "configuration" else result == ()
    assert fake_service.configuration()["consent_at"] == "committed"


def test_owned_database_rollback_closes_and_releases_transaction(fake_service):
    before = fake_service.configuration()
    with pytest.raises(ValueError, match="injected"):
        with fake_service._db() as db:
            db.execute("UPDATE profiles SET consent_at='discarded'")
            raise ValueError("injected transaction failure")
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        db.execute("SELECT 1")
    assert fake_service.configuration() == before
    with fake_service._db() as db:
        db.execute("UPDATE profiles SET consent_at='committed'")
    assert fake_service.configuration()["consent_at"] == "committed"


def test_owned_database_open_failure_releases_transaction_lock(fake_service, monkeypatch):
    original = runtime.sqlite3.connect

    def failed_open(*args, **kwargs):
        raise sqlite3.OperationalError("injected open failure")

    monkeypatch.setattr(runtime.sqlite3, "connect", failed_open)
    with pytest.raises(sqlite3.OperationalError, match="injected"):
        fake_service.jobs()
    monkeypatch.setattr(runtime.sqlite3, "connect", original)
    finished, errors = Event(), []

    def read():
        try:
            assert fake_service.jobs() == ()
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()

    thread = Thread(target=read, daemon=True)
    thread.start()
    assert finished.wait(30), "Failed connection open retained the database lock."
    thread.join(30)
    assert not thread.is_alive()
    assert not errors


def test_diagnostic_environment_contains_pytorch_cache_without_user_context(tmp_path, monkeypatch):
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setenv("WINDIR", r"C:\Windows")
    monkeypatch.setenv("USERNAME", "private-user")
    monkeypatch.setenv("PYTHONPATH", "untrusted")
    monkeypatch.setenv("TORCHINDUCTOR_CACHE_DIR", r"C:\shared-cache")
    environment = runtime._diagnostic_environment(tmp_path)
    assert environment == {
        "SYSTEMROOT": r"C:\Windows",
        "WINDIR": r"C:\Windows",
        "TEMP": str(tmp_path),
        "TMP": str(tmp_path),
        "TORCHINDUCTOR_CACHE_DIR": str(tmp_path / "torchinductor"),
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
    }
    assert Path(environment["TORCHINDUCTOR_CACHE_DIR"]).parent == tmp_path


@pytest.mark.parametrize("arithmetic_ok", [True, False])
def test_owned_qualification_worker_uses_only_allowed_cpu_smoke(tmp_path, monkeypatch, arithmetic_ok):
    from types import ModuleType, SimpleNamespace
    import importlib.util
    spec = importlib.util.spec_from_file_location("owned_test_worker", runtime.WORKER)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker.importlib.metadata, "version", lambda name: "1.0")
    monkeypatch.setattr(worker, "inventory_digest", lambda: "a" * 64)
    for name in ("torch", "numpy", "scipy", "SimpleITK", "nnunetv2", "nnunetv2.inference", "nnunetv2.inference.predict_from_raw_data"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    def forbidden(*args, **kwargs):
        pytest.fail("Model initialization/load must never be called")
    class Value:
        def __add__(self, number):
            assert number == 1
            return SimpleNamespace(item=lambda: 2 if arithmetic_ok else 0)
    def ones(size, *, device, requires_grad):
        assert size == 1 and device == "cpu" and requires_grad is False
        return Value()
    sys.modules["torch"].ones = ones
    sys.modules["torch"].load = forbidden
    sys.modules["nnunetv2.inference.predict_from_raw_data"].nnUNetPredictor = SimpleNamespace(initialize_from_trained_model_folder=forbidden)
    (tmp_path / "request.json").write_text(json.dumps({"protocol":1,"operation":"runtime.qualify_cpu","job_id":"synthetic"}))
    worker.main()
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["framework_check"] == ("cpu_smoke_passed" if arithmetic_ok else "unavailable")
    assert result["model_execution"] is False


@pytest.mark.parametrize("operation", ["runtime.probe", "diagnostic.echo"])
@pytest.mark.parametrize("machine", ["", "AMD64"])
def test_worker_reports_unavailable_machine_without_claiming_hardware(tmp_path, monkeypatch, operation, machine):
    import importlib.util
    spec = importlib.util.spec_from_file_location("owned_identity_worker", runtime.WORKER)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker.platform, "machine", lambda: machine)
    monkeypatch.setattr(worker.importlib.metadata, "version", lambda name: "1.0")
    monkeypatch.setattr(worker, "inventory_digest", lambda: "a" * 64)
    request = {"protocol": 1, "operation": operation, "job_id": "synthetic"}
    (tmp_path / "request.json").write_text(json.dumps(request))
    worker.main()
    result = json.loads((tmp_path / "result.json").read_text())
    runtime._validate_result(result, request, Path(sys.executable))
    assert result["machine"] == (machine or "unknown")
    assert result["device"] == "not_probed"
    assert result["framework_check"] == "not_requested"
    assert result["model_execution"] is False
    result["python"] = ""
    with pytest.raises(RuntimeError, match="identity field: python"):
        runtime._validate_result(result, request, Path(sys.executable))


@pytest.mark.parametrize("states", [
    [(0, 258), (0, 0)],  # Accounting reaches zero before the process is signaled.
    [(1, 0), (0, 0)],  # A finished direct process does not prove descendants exited.
])
def test_owned_stop_waits_for_tree_and_process(states, monkeypatch):
    process, api, clock = _synthetic_owned_process(states, monkeypatch)
    process.stop(timeout=0.1)
    assert api.queries == 2
    assert clock.now == pytest.approx(0.02)
    assert process.poll() == 1


@pytest.mark.parametrize("state", [(0, 258), (1, 0)])
def test_owned_stop_blocks_release_if_either_exit_condition_times_out(state, monkeypatch):
    process, api, clock = _synthetic_owned_process([state], monkeypatch)
    with pytest.raises(TimeoutError, match="session switch blocked"):
        process.stop(timeout=0.04)
    assert clock.now == pytest.approx(0.04)


def test_owned_stop_fails_closed_on_unreadable_process_state(monkeypatch):
    process, api, clock = _synthetic_owned_process([(0, 0xFFFFFFFF)], monkeypatch)
    with pytest.raises(OSError, match="confirm worker state"):
        process.stop()


def _synthetic_owned_process(states, monkeypatch):
    """Model Windows' asynchronous accounting/handle signals without launching."""
    import ctypes
    from types import SimpleNamespace
    from piriview.ai.runtime import owned

    class API:
        queries = 0
        status = 258

        def TerminateJobObject(self, job, code):
            return True

        def QueryInformationJobObject(self, job, kind, value, size, returned):
            active, self.status = states[min(self.queries, len(states) - 1)]
            self.queries += 1
            value._obj.active = active
            return True

        def WaitForSingleObject(self, process, timeout):
            assert timeout == 0
            return self.status

        def GetExitCodeProcess(self, process, code):
            code._obj.value = 1
            return True

    clock = SimpleNamespace(now=0.0)
    def advance(seconds):
        clock.now += seconds
    monkeypatch.setattr(owned, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=advance))
    process = OwnedProcess.__new__(OwnedProcess)
    process._api, process._c = API(), ctypes
    process._w = SimpleNamespace(DWORD=ctypes.c_uint32)
    process._job, process._process = 1, 2
    return process, process._api, clock


def test_shutdown_failure_blocks_session_release(fake_service, monkeypatch):
    FakeProcess.mode = "hang"
    job_id = fake_service.submit("diagnostic.echo")
    deadline = time.monotonic() + 2
    while not FakeProcess.active and time.monotonic() < deadline:
        time.sleep(0.01)
    original = FakeProcess.stop
    def fail(self):
        raise OSError("Cannot confirm tree shutdown")
    monkeypatch.setattr(FakeProcess, "stop", fail)
    with pytest.raises(RuntimeError, match="blocked"):
        fake_service.shutdown()
    assert next(job for job in fake_service.jobs() if job.job_id == job_id).state != "cancelled"
    # Test-only restoration after the fake process has closed, not production retry.
    monkeypatch.setattr(FakeProcess, "stop", original)
    fake_service._shutdown_error = None


def test_recovery_and_profile_isolation(tmp_path):
    service = RuntimeJobService(tmp_path, "one")
    with service._db() as db:
        db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,NULL)",
                   ("old-job", "one", service.session_id, "diagnostic.echo", "running", "old", "old", "old"))
    service.shutdown()
    recovered = RuntimeJobService(tmp_path, "one")
    assert recovered.jobs()[0].state == "interrupted"
    recovered.shutdown()
    other = RuntimeJobService(tmp_path, "two")
    assert other.jobs() == ()
    other.shutdown()


def test_non_windows_launch_fails_closed(tmp_path):
    if os.name == "nt":
        pytest.skip("Non-Windows boundary only")
    with pytest.raises(Exception, match="Windows only"):
        OwnedProcess([sys.executable], tmp_path, {}, memory_bytes=512 * 1024**2)


@pytest.mark.skipif(os.name != "nt", reason="Real Windows Job Object acceptance gate")
def test_windows_real_owned_runtime_probe_and_echo(tmp_path):
    service = RuntimeJobService(tmp_path, "windows-test")
    try:
        service.configure(Path(sys.executable), trusted=True)
        for operation in ("runtime.probe", "diagnostic.echo"):
            job = wait(service, service.submit(operation))
            assert job.state == "succeeded", job.message
            assert job.result["model_execution"] is False
    finally:
        service.shutdown()


@pytest.mark.skipif(os.name != "nt", reason="Real Windows descendant containment gate")
def test_windows_cancellation_kills_descendant_tree(tmp_path):
    # Owned synthetic test script only. It never imports AI frameworks or weights.
    script = tmp_path / "descendants.py"
    script.write_text("import subprocess, sys, time\nfrom pathlib import Path\n"
                      "p = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(60)'])\n"
                      "Path('child.pid').write_text(str(p.pid))\ntime.sleep(60)\n")
    env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR"}}
    process = OwnedProcess([sys.executable, "-I", str(script)], tmp_path, env, memory_bytes=512 * 1024**2)
    try:
        deadline = time.monotonic() + 5
        while not (tmp_path / "child.pid").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert (tmp_path / "child.pid").exists()
        process.stop()
        assert process.poll() is not None
        # stop() queries the Job Object until active process count (including descendants) is zero.
    finally:
        process.stop()
        process.close()


@pytest.mark.skipif(os.name != "nt", reason="Real Windows parent-crash ownership gate")
def test_windows_parent_crash_kills_owned_worker(tmp_path):
    script = tmp_path / "owner.py"
    source = str(Path(__file__).parents[1] / "src")
    script.write_text(
        "import sys, os, time\nfrom pathlib import Path\n"
        f"sys.path.insert(0, {source!r})\n"
        "from piriview.ai.runtime.owned import OwnedProcess\n"
        "env = {k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR'}}\n"
        "child = OwnedProcess([sys.executable, '-I', '-c', 'import time; time.sleep(60)'], "
        "Path.cwd(), env, memory_bytes=512*1024**2)\n"
        "Path('owned.pid').write_text(str(child.pid))\ntime.sleep(60)\n"
    )
    owner = subprocess.Popen([sys.executable, "-I", str(script)], cwd=tmp_path)
    child_handle = None
    import ctypes as c
    from ctypes import wintypes as w
    api = c.WinDLL("kernel32", use_last_error=True)
    api.OpenProcess.argtypes, api.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    api.WaitForSingleObject.argtypes, api.WaitForSingleObject.restype = [w.HANDLE, w.DWORD], w.DWORD
    api.CloseHandle.argtypes = [w.HANDLE]
    try:
        deadline = time.monotonic() + 5
        while not (tmp_path / "owned.pid").exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert (tmp_path / "owned.pid").exists()
        child_handle = api.OpenProcess(0x100000, False, int((tmp_path / "owned.pid").read_text()))
        assert child_handle
        owner.kill()
        owner.wait(timeout=5)
        assert api.WaitForSingleObject(child_handle, 5000) == 0
    finally:
        if owner.poll() is None:
            owner.kill()
            owner.wait(timeout=5)
        if child_handle:
            api.CloseHandle(child_handle)


@pytest.mark.skipif(os.name != "nt", reason="Real Windows suspended-start failure gate")
def test_windows_assignment_failure_never_starts_worker(tmp_path, monkeypatch):
    import ctypes as c
    original = c.WinDLL
    class FailingAPI:
        def __init__(self):
            self.real = original("kernel32", use_last_error=True)
            self.AssignProcessToJobObject = lambda *args: 0
        def __getattr__(self, name):
            return getattr(self.real, name)
    monkeypatch.setattr(c, "WinDLL", lambda *args, **kwargs: FailingAPI())
    with pytest.raises(OSError):
        OwnedProcess([sys.executable, "-I", "-c", "from pathlib import Path; Path('ran').touch()"],
                     tmp_path, {k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR"}},
                     memory_bytes=512 * 1024**2)
    assert not (tmp_path / "ran").exists()
