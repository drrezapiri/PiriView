"""Doctor-friendly view of the session-owned, nonexecuting diagnostic service."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from piriview.ai.runtime import RuntimeError
from piriview.ai.runtime.service import ACTIVE
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon

REQUIRED_PACKAGES = ("nnunetv2", "torch", "numpy", "scipy", "SimpleITK")
SETUP_OPERATIONS = ("diagnostic.echo", "runtime.probe", "runtime.qualify_cpu")


def diagnostic_status(operation, job):
    """Return a plain-language semantic state for one diagnostic job."""
    if job is None:
        return "not_checked", "Not checked"
    if job.state in ACTIVE:
        return "checking", "Checking…"
    if job.state != "succeeded" or not job.result:
        return "attention", job.message or "The check did not finish successfully."
    if operation == "diagnostic.echo":
        return "ready", "Connection to the selected AI engine works."
    if operation == "runtime.probe":
        versions = job.result.get("versions", {})
        missing = [name for name in REQUIRED_PACKAGES if not versions.get(name)]
        if missing:
            return "attention", "Missing AI software: " + ", ".join(missing)
        return "ready", "Required AI software was found."
    if job.result.get("framework_check") == "cpu_smoke_passed":
        return "ready", "CPU framework test passed."
    return "attention", job.result.get("framework_message") or "CPU framework test did not pass."


class AIRuntimeDialog(QDialog):
    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self._setup_queue = []
        self._setup_job_id = None
        self._setup_job_ids = {}
        self.setWindowTitle("AI setup check")
        self.resize(720, 430)
        layout = QVBoxLayout(self)

        title = QLabel("AI setup")
        title.setStyleSheet("font-size: 18px; font-weight: 600;")
        layout.addWidget(title)
        intro = QLabel("Check whether this computer can communicate with the selected AI engine and load its required software. No patient study or AI model is opened.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        engine_row = QHBoxLayout()
        engine_row.addWidget(QLabel("AI engine:"))
        self.engine_summary = QLabel()
        self.engine_summary.setAccessibleName("Selected AI engine")
        engine_row.addWidget(self.engine_summary, 1)
        self.configure_button = self.button("Configure…", "open", "Choose or change the local AI engine", self.show_configuration)
        engine_row.addWidget(self.configure_button)
        layout.addLayout(engine_row)

        self.status_labels = {}
        for key, name in (
            ("diagnostic.echo", "Connection"),
            ("runtime.probe", "AI software"),
            ("runtime.qualify_cpu", "CPU test"),
            ("gpu", "GPU test"),
            ("model", "Model readiness"),
        ):
            label = QLabel()
            label.setWordWrap(True)
            label.setAccessibleName(f"{name} status")
            self.status_labels[key] = label
            layout.addWidget(label)

        self.overall = QLabel()
        self.overall.setWordWrap(True)
        self.overall.setAccessibleName("Overall AI setup status")
        self.overall.setStyleSheet("font-weight: 600;")
        layout.addWidget(self.overall)

        simple_actions = QHBoxLayout()
        self.check_setup_button = self.button(
            "Check AI setup", "check",
            "Run the connection, software and CPU checks in order; no model is opened",
            self.check_setup,
        )
        simple_actions.addWidget(self.check_setup_button)
        self.details_button = self.button("Show technical details", "open", "Show interpreter controls, individual checks, results and logs", self.toggle_details)
        simple_actions.addWidget(self.details_button)
        simple_actions.addStretch(1)
        layout.addLayout(simple_actions)

        self.technical = QWidget()
        technical_layout = QVBoxLayout(self.technical)
        technical_layout.setContentsMargins(0, 8, 0, 0)
        note = QLabel("Select an already installed Python interpreter. Diagnostics execute trusted interpreter code, but never model weights. Probe reads package metadata. CPU qualification imports allowlisted frameworks and tests tiny CPU arithmetic. No CUDA test, installation or download occurs. Use the model workflow for inference.")
        note.setWordWrap(True)
        technical_layout.addWidget(note)
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setAccessibleName("External Python interpreter path")
        config = service.configuration()
        if config:
            self.path.setText(config["interpreter"])
        row.addWidget(self.path, 1)
        row.addWidget(self.button("Browse…", "open", "Select an existing Python executable", self.browse))
        technical_layout.addLayout(row)
        self.trust = QCheckBox("I trust this interpreter and its installed frameworks. Process ownership is not a security sandbox.")
        self.trust.setAccessibleName("Explicit external interpreter trust")
        self.path.textChanged.connect(lambda: self.trust.setChecked(False))
        technical_layout.addWidget(self.trust)
        actions = QHBoxLayout()
        for title, icon, tip, callback in (
            ("Save interpreter", "save", "Save this profile's interpreter and trust fingerprint", self.configure),
            ("Probe runtime", "check", "Run an owned metadata/protocol probe, without loading models", lambda: self.submit("runtime.probe")),
            ("Diagnostic echo", "check", "Test the owned job protocol only", lambda: self.submit("diagnostic.echo")),
            ("Cancel diagnostics", "close", "Cancel queued and active jobs in this session", self.cancel),
        ):
            actions.addWidget(self.button(title, icon, tip, callback))
        technical_layout.addLayout(actions)
        technical_layout.addWidget(self.button("Qualify CPU runtime", "check", "Explicitly import allowlisted frameworks and test CPU arithmetic; no weights or model execution", lambda: self.submit("runtime.qualify_cpu")))
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setAccessibleName("Diagnostic job history and qualification limits")
        technical_layout.addWidget(self.history, 1)
        self.technical.hide()
        layout.addWidget(self.technical, 1)

        close_row = QHBoxLayout()
        close_row.addStretch(1)
        close_row.addWidget(self.button("Close", "close", "Close this view; jobs stay owned by the current application session", self.accept))
        layout.addLayout(close_row)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self.timer.stop)
        self.timer.start()
        self.refresh()

    def button(self, title, icon, tip, callback):
        button = QPushButton(title)
        set_button_icon(button, icon)
        button.setToolTip(tip)
        button.setAccessibleName(title)
        button.clicked.connect(callback)
        return button

    def toggle_details(self):
        visible = not self.technical.isVisible()
        self.technical.setVisible(visible)
        self.details_button.setText("Hide technical details" if visible else "Show technical details")
        if visible:
            self.resize(max(self.width(), 800), max(self.height(), 650))
        else:
            self.resize(720, 430)

    def show_configuration(self):
        if not self.technical.isVisible():
            self.toggle_details()
        self.path.setFocus()

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select Python interpreter", "", "Executable (*.exe);;All files (*)")
        if path:
            self.path.setText(path)
            self.trust.setChecked(False)

    def configure(self):
        path, trusted = Path(self.path.text()), self.trust.isChecked()
        try:
            from piriview.ai.engine import create_engine_registry
            engine = create_engine_registry(self.service).default_for("nnunet.v2")
            run_import_task(self, "Registering the selected engine…",
                            lambda: engine.register_existing(path, trusted=trusted), title="Configure AI engine")
            self._setup_job_ids.clear()
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Runtime configuration failed", str(error))
        self.refresh()

    def _validate_configuration(self):
        configured = self.service.configuration()
        if configured is None or Path(self.path.text()).resolve() != Path(configured["interpreter"]).resolve():
            raise RuntimeError("Configure and explicitly trust the displayed AI engine before checking it.")
        return configured

    def submit(self, operation):
        try:
            self._validate_configuration()
            self.service.submit(operation, timeout_seconds=60 if operation == "runtime.qualify_cpu" else 30)
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Cannot start diagnostic", str(error))
        self.refresh()

    def check_setup(self):
        try:
            self._validate_configuration()
            if any(job.state in ACTIVE and job.session_id == self.service.session_id for job in self.service.jobs()):
                raise RuntimeError("Wait for the current diagnostic to finish, or cancel it first.")
            self._setup_queue = list(SETUP_OPERATIONS)
            self._setup_job_ids.clear()
            self._submit_setup_next()
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self, "Cannot check AI setup", str(error))
        self.refresh()

    def _submit_setup_next(self):
        operation = self._setup_queue.pop(0)
        job_id = self.service.submit(operation, timeout_seconds=60 if operation == "runtime.qualify_cpu" else 30)
        self._setup_job_id = job_id
        self._setup_job_ids[operation] = job_id

    def _advance_setup(self, jobs):
        if not self._setup_job_id:
            return
        current = next((job for job in jobs if job.job_id == self._setup_job_id), None)
        if current is None or current.state in ACTIVE:
            return
        self._setup_job_id = None
        state, _ = diagnostic_status(current.operation, current)
        if state == "ready" and self._setup_queue:
            try:
                self._submit_setup_next()
            except (OSError, RuntimeError, ValueError):
                self._setup_queue.clear()
        else:
            self._setup_queue.clear()

    def cancel(self):
        self._setup_queue.clear()
        self._setup_job_id = None
        for job in self.service.jobs():
            if job.session_id == self.service.session_id:
                self.service.cancel(job.job_id)
        self.refresh()

    def _latest_job(self, operation, jobs, configured):
        selected_id = self._setup_job_ids.get(operation)
        for job in jobs:
            if job.operation != operation:
                continue
            if job.job_id == selected_id:
                return job
            if job.result and Path(job.result.get("executable", "")).resolve() == Path(configured["interpreter"]).resolve():
                return job
        return None

    def _show_status(self, key, name, state, detail):
        marker, word, color = {
            "ready": ("●", "Ready", "#42b883"),
            "attention": ("●", "Needs attention", "#ff6b6b"),
            "checking": ("●", "Checking", "#4dabf7"),
            "not_checked": ("●", "Not checked", "#9aa4ad"),
        }[state]
        label = self.status_labels[key]
        label.setText(f"{marker}  {name}: {word} — {detail}")
        label.setStyleSheet(f"color: {color};")

    def refresh(self):
        jobs = self.service.jobs()
        self._advance_setup(jobs)
        jobs = self.service.jobs()
        configured = self.service.configuration()
        path_matches = False
        if configured:
            try:
                path_matches = Path(self.path.text()).resolve() == Path(configured["interpreter"]).resolve()
            except OSError:
                path_matches = False
        self.engine_summary.setText(Path(configured["interpreter"]).parent.name if configured and path_matches else "Not configured")
        if configured and path_matches:
            self.engine_summary.setToolTip(configured["interpreter"])
            states = {}
            for operation, name in (
                ("diagnostic.echo", "Connection"),
                ("runtime.probe", "AI software"),
                ("runtime.qualify_cpu", "CPU test"),
            ):
                state, detail = diagnostic_status(operation, self._latest_job(operation, jobs, configured))
                states[operation] = state
                self._show_status(operation, name, state, detail)
        else:
            states = {operation: "not_checked" for operation in SETUP_OPERATIONS}
            for operation, name in zip(SETUP_OPERATIONS, ("Connection", "AI software", "CPU test")):
                self._show_status(operation, name, "not_checked", "Configure an AI engine first.")
        self._show_status("gpu", "GPU test", "not_checked", "Use Model Manager → Test model loading for a selected stage.")
        self._show_status("model", "Model readiness", "not_checked", "Use Model Manager → Test model loading for a selected stage.")
        if self._setup_job_id:
            self.overall.setText("Checking AI setup…")
        elif all(states.get(operation) == "ready" for operation in SETUP_OPERATIONS):
            self.overall.setText("AI setup is ready for model testing. Use Model Manager → Test model loading next.")
        elif any(value == "attention" for value in states.values()):
            self.overall.setText("AI setup needs attention. Open Technical details for the failure reason.")
        elif configured and path_matches:
            self.overall.setText("Select Check AI setup to run all three checks.")
        else:
            self.overall.setText("Configure an AI engine, then select Check AI setup.")
        active = self._setup_job_id is not None or any(
            job.state in ACTIVE and job.session_id == self.service.session_id for job in jobs
        )
        self.check_setup_button.setEnabled(configured is not None and path_matches and not active)

        lines = ["Inference readiness requires model qualification.",
                 "Saved results are historical evidence, not current framework/device qualification."]
        for job in jobs:
            lines.extend(("", f"{job.operation} — {job.state} — {job.submitted_at}", job.message,
                          f"Job: {job.job_id}; session: {job.session_id}"))
            if job.result:
                lines.append(json.dumps(job.result, indent=2, ensure_ascii=False))
            for event in self.service.events(job.job_id):
                lines.append(f"  {event['at']}  {event['state']}: {event['message']}")
        text = "\n".join(lines)
        if text != self.history.toPlainText():
            self.history.setPlainText(text)

    def done(self, result):
        self.timer.stop()
        super().done(result)

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)
