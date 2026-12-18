"""Thin stage-specific model-loading test view; runtime service owns every job."""
import json

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout

from piriview.ai.registry import RegistryError
from piriview.ai.runtime import RuntimeError
from piriview.ai.runtime.qualification import review_model
from piriview.ai.runtime.service import ACTIVE
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon


class AIModelQualificationDialog(QDialog):
    def __init__(self, service, registry, install_id, parent=None):
        super().__init__(parent)
        self.service, self.registry, self.install_id = service, registry, install_id
        self.review = self.engine = self.job_id = None
        self.setWindowTitle("Test model loading — no patient prediction")
        self.resize(760, 590)
        layout = QVBoxLayout(self)
        note = QLabel("Test one model stage on CPU or a selected NVIDIA CUDA device. This loads trusted model weights and runs a synthetic input. A passed test does not validate predictions or enable Run model.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.component = QComboBox()
        self.component.setAccessibleName("Model stage to test")
        record = registry.load_record(install_id)
        for component in record.components:
            self.component.addItem(component.component_id, component.component_id)
        layout.addWidget(self.component)
        self.device = QComboBox()
        self.device.setAccessibleName("Model test device")
        self.device.addItem("CPU", "cpu")
        for index in range(16):
            self.device.addItem(f"NVIDIA GPU {index} (CUDA; availability checked when testing)", f"cuda:{index}")
        layout.addWidget(self.device)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("Model review and loading test result")
        layout.addWidget(self.report, 1)
        self.trust = QCheckBox("I trust these exact model files and their source. Loading a checkpoint can execute code; process ownership is not a security sandbox.")
        self.trust.setAccessibleName("Explicit trust of the reviewed model bytes")
        # Wrapping via a separate label keeps the checkbox within small windows.
        self.trust.setText("I trust the exact model files shown above and their source.")
        layout.addWidget(self.trust)
        warning = QLabel("Loading a checkpoint can execute code. Process ownership is not a security sandbox.")
        warning.setWordWrap(True)
        layout.addWidget(warning)
        row = QHBoxLayout()
        self.review_button = self.button("Review model files", "check", self.prepare)
        self.start_button = self.button("Test model loading", "check", self.start)
        self.cancel_button = self.button("Cancel test", "close", self.cancel)
        for button in (self.review_button, self.start_button, self.cancel_button):
            row.addWidget(button)
        row.addStretch()
        row.addWidget(self.button("Close", "close", self.accept))
        layout.addLayout(row)
        self.component.currentIndexChanged.connect(self.invalidate)
        self.device.currentIndexChanged.connect(self.invalidate)
        self.trust.toggled.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self.timer.stop)
        self.timer.start()
        self.invalidate()

    def button(self, title, icon, callback):
        button = QPushButton(title)
        set_button_icon(button, icon)
        button.setAccessibleName(title)
        button.clicked.connect(callback)
        return button

    def invalidate(self, *_):
        self.review = self.engine = self.job_id = None
        self.trust.setChecked(False)
        self.report.setPlainText("Select a stage and device, then Review model files.\nNo study needs to be open.\n\nTests have a 10-minute timeout and a 16 GiB worker memory limit. Temporary model copies are removed when the owned worker stops.")
        self.refresh()

    def prepare(self):
        self.job_id = None
        component_id = self.component.currentData()
        try:
            self.review = run_import_task(self, "Verifying model files…", lambda: review_model(
                self.registry, self.install_id, component_id), title="Review model loading")
            self.engine = self.service.configuration()
            if self.engine is None:
                raise RuntimeError("Use Model Manager → Check AI setup → Configure to select and trust an installed Python engine first.")
            self.trust.setChecked(False)
            self.report.setPlainText("Engine: " + self.engine["interpreter"] + "\nDevice: " + self.device.currentData() +
                                     "\nReview SHA-256: " + self.review.sha256 + "\n\n" + json.dumps(self.review.description, indent=2))
        except (OSError, ValueError, RuntimeError, RegistryError) as error:
            self.review = self.engine = None
            QMessageBox.warning(self, "Cannot review model", str(error))
        self.refresh()

    def start(self):
        if self.review is None or not self.trust.isChecked():
            return
        try:
            review, engine, device = self.review, self.engine, self.device.currentData()
            self.job_id = run_import_task(self, "Rechecking reviewed model files…", lambda: self.service.submit_model(
                self.registry, review, device=device, trusted=True, expected_config=engine), title="Start model loading test")
            self.trust.setChecked(False)
        except (OSError, ValueError, RuntimeError, RegistryError) as error:
            QMessageBox.warning(self, "Cannot test model", str(error))
        self.refresh()

    def cancel(self):
        if self.job_id:
            self.service.cancel(self.job_id)
        self.refresh()

    def refresh(self, *_):
        job = next((j for j in self.service.jobs() if j.job_id == self.job_id), None)
        active = job is not None and job.state in ACTIVE
        for control in (self.component, self.device, self.review_button):
            control.setEnabled(not active)
        self.trust.setEnabled(self.review is not None and not active)
        self.start_button.setEnabled(self.review is not None and self.engine is not None and self.trust.isChecked() and not active)
        self.cancel_button.setEnabled(active)
        if job:
            text = f"{job.state.upper()} — {job.message}\nJob: {job.job_id}\n\n"
            if job.result:
                text += json.dumps(job.result, indent=2)
            if text != self.report.toPlainText():
                self.report.setPlainText(text)

    def done(self, result):
        # Closing this view does not abandon ownership. The service retains the job;
        # cancellation and durable evidence remain in Check AI setup / Technical details.
        self.timer.stop()
        super().done(result)
