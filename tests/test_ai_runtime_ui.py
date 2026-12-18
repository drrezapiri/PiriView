"""Nonexecuting UI and login/exit barrier integration."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication
from test_ai_registry import registry, write_package
from test_ai_runtime import wait

pytest_plugins = ("test_ai_runtime",)


class ReadyDiagnosticService:
    """Synchronous UI double; it never launches an external process."""

    def __init__(self, executable):
        self.session_id = str(uuid4())
        self.executable = str(executable)
        self.records = []

    def configuration(self):
        return {"interpreter": self.executable}

    def submit(self, operation, *, timeout_seconds):
        versions = {name: "1.0" for name in ("nnunetv2", "torch", "numpy", "scipy", "SimpleITK")}
        result = {
            "executable": self.executable,
            "versions": {} if operation == "diagnostic.echo" else versions,
            "framework_check": "cpu_smoke_passed" if operation == "runtime.qualify_cpu" else "not_requested",
        }
        job = SimpleNamespace(
            job_id=str(uuid4()), session_id=self.session_id, operation=operation,
            state="succeeded", message="passed",
            submitted_at=datetime.now(UTC).isoformat(), result=result,
        )
        self.records.insert(0, job)
        return job.job_id

    def jobs(self):
        return tuple(self.records)

    def events(self, job_id):
        return ()

    def cancel(self, job_id):
        return None


def test_probe_success_never_enables_model_run(tmp_path, fake_service):
    from piriview.ui.ai_models import AIModelPalette
    from piriview.ui.ai_runtime import AIRuntimeDialog
    app = QApplication.instance() or QApplication([])
    models = registry(tmp_path / "models")
    models.install(write_package(tmp_path / "source"))
    palette = AIModelPalette(models, "profile-one")
    dialog = AIRuntimeDialog(fake_service)
    dialog.show()
    app.processEvents()
    job = wait(fake_service, fake_service.submit("runtime.probe"))
    dialog.refresh()
    palette.refresh()
    assert job.state == "succeeded"
    assert "diagnostic_protocol_only" in dialog.history.toPlainText()
    assert not palette.run_button.isEnabled()
    dialog.close()
    assert not dialog.timer.isActive()
    palette.close()


def test_simple_view_runs_all_checks_and_keeps_model_scope_explicit(tmp_path):
    from piriview.ui.ai_runtime import AIRuntimeDialog
    app = QApplication.instance() or QApplication([])
    executable = tmp_path / "python.exe"
    executable.write_bytes(b"synthetic interpreter")
    service = ReadyDiagnosticService(executable)
    dialog = AIRuntimeDialog(service)
    dialog.show()
    app.processEvents()

    assert dialog.technical.isHidden()
    dialog.check_setup_button.click()
    for _ in range(4):
        dialog.refresh()
    assert [job.operation for job in reversed(service.jobs())] == [
        "diagnostic.echo", "runtime.probe", "runtime.qualify_cpu"
    ]
    assert all("Ready" in dialog.status_labels[operation].text() for operation in (
        "diagnostic.echo", "runtime.probe", "runtime.qualify_cpu"
    ))
    assert "Test model loading" in dialog.status_labels["model"].text()
    assert "ready for model testing" in dialog.overall.text()

    dialog.details_button.click()
    assert not dialog.technical.isHidden()
    assert "Inference readiness requires model qualification" in dialog.history.toPlainText()
    dialog.close()


def test_semantic_status_does_not_call_missing_packages_ready():
    from piriview.ui.ai_runtime import diagnostic_status
    job = SimpleNamespace(
        state="succeeded", message="protocol passed",
        result={"versions": {name: None for name in ("nnunetv2", "torch", "numpy", "scipy", "SimpleITK")}},
    )
    state, detail = diagnostic_status("runtime.probe", job)
    assert state == "attention"
    assert "Missing AI software" in detail


@pytest.mark.parametrize("confirmed", [False, True])
def test_logout_barrier_precedes_authentication_release(confirmed):
    module = pytest.importorskip("piriview.main")
    events = []
    window = SimpleNamespace(
        stop_ai_jobs=lambda: confirmed,
        statistics_worker=SimpleNamespace(close=lambda: events.append("statistics")),
        ai_palette=SimpleNamespace(shutdown=lambda: events.append("palette")),
        hide=lambda: events.append("hide"), deleteLater=lambda: events.append("delete"),
    )
    coordinator = SimpleNamespace(
        window=window, authentication=SimpleNamespace(sign_out=lambda: events.append("logout")),
        legacy_accounts=SimpleNamespace(logout=lambda: events.append("legacy")),
        _open_local=lambda: events.append("local"),
        app=SimpleNamespace(quit=lambda: events.append("quit"),
            setQuitOnLastWindowClosed=lambda value: events.append("hold_qt" if not value else "release_qt")),
    )
    module.ApplicationCoordinator._logout(coordinator)
    if confirmed:
        assert events == ["hold_qt", "statistics", "logout", "legacy", "palette", "hide", "delete", "local"]
    else:
        assert coordinator.window is window
        assert events == []
