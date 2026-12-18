"""Shared provider lifecycle, portability and output before completion."""

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_import_ui import app  # noqa: F401
from test_ai_runtime import wait
from test_train_02a import _prepared, _runtime, _wait
from test_train_02a_controls import plans_output

from piriview.ai.engine import (
    AIComputeDevice,
    AIEngineCapabilities,
    AIEngineDescriptor,
    AIEngineProvider,
    AIEngineRegistry,
    AIEngineStatus,
    create_engine_registry,
)
from piriview.ai.engine_installation import MARKER, command_paths
from piriview.ai.runtime.service import RuntimeJobService
from piriview.ai.runtime import service as runtime_module
from piriview.ai.training.pipeline import build_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService
from piriview.ui.ai_engines import AIEnginesDialog


class DiagnosticProcess:
    errors = []
    cpu_ok = True

    def __init__(self, argv, cwd, env, **kwargs):
        req = json.loads((cwd / "request.json").read_text())
        result = {
            **req,
            "python": "3.11",
            "platform": "win32",
            "machine": "AMD64",
            "executable": argv[0],
            "versions": {
                name: "2.8.1"
                for name in ("nnunetv2", "torch", "numpy", "scipy", "SimpleITK")
            },
            "device": "cpu" if self.cpu_ok else "not_probed",
            "model_execution": False,
            "framework_check": "cpu_smoke_passed" if self.cpu_ok else "unavailable",
            "framework_message": None if self.cpu_ok else "Import/API failed",
            "inventory_sha256": "a" * 64,
            "hardware": {
                "cpu_available": True,
                "cuda_devices": [],
                "errors": self.errors,
            }
            if self.cpu_ok
            else None,
        }
        (cwd / "result.json").write_text(json.dumps(result))

    def poll(self):
        return 0

    def stop(self):
        pass

    def close(self):
        pass


def environment(root):
    root.mkdir(parents=True, exist_ok=True)
    interpreter = root / "python.exe"
    interpreter.write_bytes(b"trusted Python")
    (root / "Scripts").mkdir()
    for command in command_paths(interpreter):
        command.write_bytes(b"test launcher\n#!" + str(interpreter).encode() + b"\r\n")
    return interpreter


@pytest.fixture
def machine(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_module, "OwnedProcess", DiagnosticProcess)
    runtime = RuntimeJobService(tmp_path / "application", "profile-f")
    engine = create_engine_registry(runtime).get("local_nnunet")
    yield runtime, engine
    runtime.shutdown()


def register(machine, tmp_path):
    runtime, engine = machine
    interpreter = environment(tmp_path / "external")
    job = engine.register_existing(interpreter.parent, trusted=True)
    assert wait(runtime, job).state == "succeeded"
    return interpreter


def test_shared_registry_provider_and_default_managed_path(machine):
    runtime, engine = machine
    registry = create_engine_registry(runtime)
    assert registry is runtime.ai_engines
    assert registry.enumerate() == (engine,) and isinstance(engine, AIEngineProvider)
    assert registry.resolve("local_nnunet", "nnunet.v2") is engine
    assert registry.inference_adapter({"adapter": {"id": "nnunet.v2"}}) is runtime
    assert runtime._inference_engine({"adapter": {"id": "nnunet.v2"}}) is runtime
    assert (
        engine.installation.default_directory
        == runtime.root.parent / "engines" / "local_nnunet"
    )
    assert engine.status().state == "not_installed"
    assert engine.installation_info()["estimated_download_bytes"] is None


def test_external_registration_qualification_persists_and_unregister_preserves_files(
    machine, tmp_path
):
    runtime, engine = machine
    interpreter = register(machine, tmp_path)
    status = engine.status()
    assert (
        status.ready and status.installation == "external" and status.last_diagnostic_at
    )
    saved = engine.installation.read()
    assert saved["last_diagnostic"]["result"]["hardware"]["cpu_available"]
    assert runtime.configuration()["interpreter"] == str(interpreter)
    with pytest.raises(ValueError, match="Confirm"):
        engine.remove()
    engine.remove(confirmed=True)
    assert interpreter.is_file() and runtime.configuration() is None
    assert (
        engine.installation.read() is None and engine.status().state == "not_installed"
    )


def test_machine_registration_survives_restart_but_old_diagnostics_do_not_grant_ready(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(runtime_module, "OwnedProcess", DiagnosticProcess)
    root = tmp_path / "app"
    first = RuntimeJobService(root, "profile-a")
    engine = create_engine_registry(first).get("local_nnunet")
    interpreter = environment(tmp_path / "external")
    wait(first, engine.register_existing(interpreter.parent, trusted=True))
    assert engine.status().ready
    first.shutdown()
    second = RuntimeJobService(root, "profile-b")
    try:
        current = create_engine_registry(second).get("local_nnunet")
        assert second.configuration()["interpreter"] == str(interpreter)
        assert current.status().state == "needs_setup" and not current.status().ready
        assert current.installation_info()["registration"]["last_diagnostic"]["at"]
        wait(second, current.diagnose())
        assert current.status().ready
    finally:
        second.shutdown()


def test_missing_external_installation_is_unavailable_and_can_relink(machine, tmp_path):
    interpreter = register(machine, tmp_path)
    runtime, engine = machine
    interpreter.unlink()
    assert engine.status().state == "unavailable"
    replacement = environment(tmp_path / "replacement")
    wait(runtime, engine.register_existing(replacement.parent, trusted=True))
    assert engine.status().ready and engine.status().environment == str(replacement)


@pytest.mark.parametrize("kind", ["missing", "unrelated", "no_trust"])
def test_invalid_external_registration_does_not_commit(machine, tmp_path, kind):
    runtime, engine = machine
    root = tmp_path / kind
    if kind == "unrelated":
        root.mkdir()
        (root / "python.exe").write_bytes(b"unrelated executable")
    if kind == "no_trust":
        environment(root)
    with pytest.raises(ValueError):
        engine.register_existing(root, trusted=kind != "no_trust")
    assert runtime.configuration() is None and engine.installation.read() is None


@pytest.mark.parametrize(
    "errors,cpu_ok,expected",
    [
        ([], True, "ready"),
        (["GPU 0: CUDA test failed"], True, "warning"),
        ([], False, "broken"),
    ],
)
def test_cpu_readiness_and_cuda_failure_are_independent(
    machine, tmp_path, monkeypatch, errors, cpu_ok, expected
):
    monkeypatch.setattr(DiagnosticProcess, "errors", errors)
    monkeypatch.setattr(DiagnosticProcess, "cpu_ok", cpu_ok)
    runtime, engine = machine
    interpreter = environment(tmp_path / "qualified")
    wait(runtime, engine.register_existing(interpreter.parent, trusted=True))
    status = engine.status()
    assert status.state == expected and status.ready == cpu_ok
    if cpu_ok:
        assert engine.resolve_device("automatic").device_id == "cpu"
    else:
        with pytest.raises(ValueError):
            engine.resolve_device("automatic")


class CPUProvider:
    descriptor = AIEngineDescriptor(
        "fixture_cpu",
        "CPU fixture",
        ("fixture.backend",),
        ("diagnose",),
        description="Test provider",
        supported_devices=("cpu",),
        training=False,
        inference=False,
    )

    def status(self):
        return AIEngineStatus(
            "fixture_cpu", "CPU fixture", True, None, "CPU ready", "ready"
        )

    def capabilities(self):
        return AIEngineCapabilities(
            True,
            (AIComputeDevice("cuda:9", "Ignore unsupported GPU"),),
            True,
            "CPU passed",
            supported_devices=("cpu",),
        )

    def diagnose(self):
        return "cpu-test"


def test_cpu_only_provider_enumerated_without_cuda_controls(app):  # noqa: F811
    provider = CPUProvider()
    registry = AIEngineRegistry((provider,), default_engine_id="fixture_cpu")
    assert provider.capabilities().resolve("automatic").device_id == "cpu"
    with pytest.raises(ValueError):
        provider.capabilities().resolve("cuda:9")
    with pytest.raises(ValueError):
        registry.resolve("local_nnunet", "nnunet.v2")
    manager = AIEnginesDialog(registry)
    try:
        assert manager.table.rowCount() == 1
        assert manager.table.item(0, 0).text() == "CPU fixture"
        assert "CUDA" not in manager.summary.text()
        assert manager.variant.findData("cuda") == -1
        assert manager.install_button.isHidden() and manager.diagnose_button.isEnabled()
    finally:
        manager.close()


def test_supported_and_detected_devices_are_distinct_and_no_gpu_zero_assumption():
    caps = AIEngineCapabilities(
        False,
        (AIComputeDevice("cuda:4", "GPU four"),),
        True,
        supported_devices=("cuda",),
    )
    assert caps.resolve("automatic").device_id == "cuda:4"
    with pytest.raises(ValueError):
        caps.resolve("cpu")
    caps = AIEngineCapabilities(True, (), True, supported_devices=("cpu", "cuda"))
    assert caps.resolve("automatic").device_id == "cpu"


def install_double(engine, *, code=0, blocking=None, events=None):
    events = [] if events is None else events

    class Process:
        def __init__(self, argv, cwd, env, **kwargs):
            req = json.loads(Path(argv[-1]).read_text())
            target = Path(req["target"])
            record = engine.installation.read()
            assert record["state"] == "installing"
            assert engine.runtime_service.engine_busy()
            assert "-I" in argv and "-u" in argv
            interpreter = target / (
                "Scripts/python.exe" if os.name == "nt" else "bin/python"
            )
            interpreter.parent.mkdir(exist_ok=True)
            interpreter.write_bytes(b"installed Python")
            for path in command_paths(interpreter):
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"launcher\n#!" + str(interpreter).encode() + b"\r\n")
            (target / "installation.log").write_text("installed packages")
            self.running = bool(blocking)

        def poll(self):
            return None if self.running else code

        def stop(self):
            self.running = False
            events.append("stopped")

        def close(self):
            events.append("closed")

    engine.installation.process_factory = Process
    return events


@pytest.mark.parametrize("custom", [False, True])
def test_managed_install_qualifies_then_removes_only_owned_root(
    machine, tmp_path, custom
):
    runtime, engine = machine
    events = install_double(engine)
    target = tmp_path / "custom" if custom else engine.installation.default_directory
    job = engine.install(directory=target if custom else None)
    assert events == ["stopped", "closed"]
    wait(runtime, job)
    assert engine.status().ready and engine.status().installation == "managed"
    assert engine.installation.read()["location"] == str(target)
    sentinel = tmp_path / "Dataset.piridataset"
    sentinel.write_text("keep")
    engine.remove(confirmed=True)
    assert not target.exists() and sentinel.read_text() == "keep"
    assert runtime.configuration() is None


def test_failed_install_cannot_be_ready_and_can_remove_partial_owned_files(machine):
    runtime, engine = machine
    install_double(engine, code=1)
    with pytest.raises(ValueError, match="failed"):
        engine.install()
    assert engine.status().state == "broken" and not engine.status().ready
    assert runtime.configuration() is None and not runtime.engine_busy()
    target = engine.installation.default_directory
    assert (target / MARKER).is_file()
    engine.remove(confirmed=True)
    assert not target.exists()


def test_cancel_install_confirms_process_cleanup_before_release(machine):
    runtime, engine = machine
    events = install_double(engine, blocking=True)
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    with pytest.raises(InterruptedError):
        engine.install(cancel=cancel)
    assert events == ["stopped", "closed"] and not runtime.engine_busy()
    assert not engine.status().ready and runtime.configuration() is None
    engine.remove(confirmed=True)


def test_remove_rejects_wrong_managed_ownership_and_busy_jobs(machine):
    runtime, engine = machine
    install_double(engine)
    wait(runtime, engine.install())
    runtime.begin_training()
    try:
        with pytest.raises(ValueError, match="active AI"):
            engine.remove(confirmed=True)
    finally:
        runtime.end_training()
    marker = engine.installation.default_directory / MARKER
    original = marker.read_bytes()
    marker.write_text("{}")
    with pytest.raises(ValueError, match="ownership"):
        engine.remove(confirmed=True)
    assert marker.parent.exists() and runtime.configuration()
    marker.write_bytes(original)
    engine.remove(confirmed=True)


def test_managed_install_never_overwrites_nonempty_custom_directory(machine, tmp_path):
    _, engine = machine
    target = tmp_path / "research"
    target.mkdir()
    (target / "data").write_text("keep")
    with pytest.raises(ValueError, match="empty"):
        engine.install(directory=target)
    assert (
        target / "data"
    ).read_text() == "keep" and engine.installation.read() is None


def test_ui_details_have_paths_diagnostics_and_unknown_sizes(machine, tmp_path, app):  # noqa: F811
    interpreter = register(machine, tmp_path)
    runtime, engine = machine
    manager = AIEnginesDialog(create_engine_registry(runtime))
    try:
        assert manager.table.item(0, 1).text() == "Ready"
        assert manager.table.item(0, 4).text() == "External"
        assert str(interpreter) not in manager.summary.text()
        assert str(interpreter) in manager.details.toPlainText()
        assert "last_diagnostic" in manager.details.toPlainText()
        assert manager.details.isHidden() and manager.advanced.isHidden()
        assert "Unknown" in manager.summary.text()
    finally:
        manager.close()


def test_fold_output_contract_and_ui_reads_before_completion(tmp_path, app):  # noqa: F811
    _, _, dataset, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(dataset, options, settings)
    runtime = _runtime(tmp_path)
    engine = create_engine_registry(runtime).get("local_nnunet")
    workspace = engine.backend.materialize(dataset, pipeline)
    plans_output(workspace)
    engine.backend.mark_preprocessed(workspace, settings)

    class Process:
        def __init__(self, *args, **kwargs):
            workspace.log_path.write_text("Live output while running\n")
            self.running = True

        def poll(self):
            return None if self.running else 1

        def stop(self):
            self.running = False

        def close(self):
            pass

    service = TrainingExecutionService(runtime, process_factory=Process)
    from piriview.ui.ai_experiment_stages import RunView
    from piriview.ai.experiments import ExperimentConfiguration, ExperimentState

    state = ExperimentState(ExperimentConfiguration(dataset, options, pipeline))
    view = RunView(state, execution=service)
    try:
        service.start_training(dataset, pipeline)
        deadline = time.monotonic() + 5
        while service.snapshot().state != "running":
            assert time.monotonic() < deadline
            app.processEvents()
            time.sleep(0.01)
        launch = SimpleNamespace(workspace=workspace)
        text, cursor = engine.read_output(launch)
        assert "Live output while running" in text
        assert engine.read_output(launch, cursor)[0] == ""
        view.refresh_from_state()
        assert "Live output while running" in view.live_log.toPlainText()
        assert service.snapshot().state == "running"
        service.cancel()
        assert _wait(service).state == "cancelled"
    finally:
        view.close()
        service.shutdown()


def test_cuda_qualification_resolves_qualified_nonzero_gpu(
    machine, tmp_path, monkeypatch
):
    runtime, engine = machine
    interpreter = register(machine, tmp_path)
    result = dict(runtime.device_qualification())
    result["hardware"] = {
        "cpu_available": True,
        "errors": [],
        "cuda_devices": [
            {
                "device_id": "cuda:3",
                "name": "Qualified GPU three",
                "memory_bytes": 6 * 1024**3,
            }
        ],
    }
    monkeypatch.setattr(runtime, "device_qualification", lambda: result)
    assert (
        engine.status().ready
        and engine.resolve_device("automatic").device_id == "cuda:3"
    )
    assert engine.resolve_device("cpu").device_id == "cpu"
    assert interpreter.is_file()


def test_pending_inference_prevents_removal_before_any_file_deletion(
    machine, monkeypatch
):
    runtime, engine = machine
    install_double(engine)
    wait(runtime, engine.install())
    engine.status()
    target = engine.installation.default_directory
    with monkeypatch.context() as patch:
        patch.setattr(runtime, "_pending_predictions", (object(),))
        with pytest.raises(ValueError, match="active AI"):
            engine.remove(confirmed=True)
        assert target.is_dir() and runtime.configuration()
    engine.remove(confirmed=True)


def test_remove_holds_execution_fence_until_unregistered(machine, monkeypatch):
    from piriview.ai import engine_installation

    runtime, engine = machine
    install_double(engine)
    wait(runtime, engine.install())
    engine.status()
    original = engine_installation.shutil.rmtree

    def delete(path):
        assert runtime.engine_busy()
        with pytest.raises(runtime_module.RuntimeError):
            runtime.begin_training()
        with pytest.raises(runtime_module.RuntimeError):
            runtime.submit("diagnostic.echo")
        with pytest.raises(runtime_module.RuntimeError):
            runtime.configure(
                Path(runtime.configuration()["interpreter"]), trusted=True
            )
        original(path)

    monkeypatch.setattr(engine_installation.shutil, "rmtree", delete)
    engine.remove(confirmed=True)
    assert not runtime.engine_busy() and runtime.configuration() is None


def test_same_portable_experiment_resolves_machine_local_engine(machine, tmp_path):
    from piriview.ai.experiments import ExperimentConfiguration

    _, _, dataset, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(dataset, options, settings)
    portable = ExperimentConfiguration(dataset, options, pipeline).to_dict()
    current, _ = machine
    external = register(machine, tmp_path)
    assert str(external) not in json.dumps(portable)
    second = RuntimeJobService(tmp_path / "second-PC", "second-user")
    try:
        restored = ExperimentConfiguration.from_dict(portable, dataset=dataset)
        first_service = TrainingExecutionService(current)
        second_service = TrainingExecutionService(second)
        assert first_service.engine_status(restored.pipeline).ready
        assert second_service.engine_status(restored.pipeline).state == "not_installed"
        second_engine = second_service.engines.get("local_nnunet")
        wait(
            second,
            second_engine.register_existing(
                environment(tmp_path / "second-runtime").parent, trusted=True
            ),
        )
        assert second_service.engine_status(restored.pipeline).ready
        assert restored.to_dict() == portable
    finally:
        second.shutdown()


def test_owned_training_entry_flushes_real_child_output_before_exit(
    tmp_path, monkeypatch
):
    from piriview.ai.training import worker

    entry = tmp_path / "nnunet_entry.py"
    entry.write_text(
        "import sys, time\nfrom pathlib import Path\nprint('backend output before exit')\nwhile not Path(sys.argv[2]).exists(): time.sleep(.02)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(worker, "__file__", str(tmp_path / "worker.py"))
    executable = tmp_path / "nnUNetv2_train.exe"
    executable.write_text("allowlisted stub")
    release = tmp_path / "release"
    (tmp_path / "request.json").write_text(
        json.dumps(
            {
                "protocol": 1,
                "operation": "train",
                "argv": [str(executable), str(release)],
                "epochs": 1,
            }
        )
    )
    results = []
    thread = threading.Thread(
        target=lambda: results.append(worker.main(tmp_path)), daemon=True
    )
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while (
            not (tmp_path / "nnunet.log").exists()
            or "backend output before exit" not in (tmp_path / "nnunet.log").read_text()
        ):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        assert thread.is_alive() and not (tmp_path / "result.json").exists()
    finally:
        release.touch()
        thread.join(5)
    assert not thread.is_alive() and results == [0]


def test_legacy_runtime_configuration_routes_registration_errors_to_ui(
    machine, tmp_path, app, monkeypatch  # noqa: F811
):
    from piriview.ui import ai_runtime

    runtime, _ = machine
    dialog = ai_runtime.AIRuntimeDialog(runtime)
    warnings = []
    monkeypatch.setattr(
        ai_runtime.QMessageBox,
        "warning",
        lambda parent, title, message: warnings.append(message),
    )
    monkeypatch.setattr(
        ai_runtime,
        "run_import_task",
        lambda parent, message, operation, **kwargs: operation(),
    )
    try:
        dialog.path.setText(str(tmp_path / "unrelated-project"))
        dialog.trust.setChecked(True)
        dialog.configure()
        assert warnings and "Python executable" in warnings[0]
        assert runtime.configuration() is None
    finally:
        dialog.close()
