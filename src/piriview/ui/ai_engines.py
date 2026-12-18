"""Registry-driven lifecycle manager; providers own runtime/install mechanics."""

import json
from pathlib import Path

from PySide6.QtCore import QTimer, QSignalBlocker
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from piriview.ui.background import run_batch_task, run_import_task
from piriview.ui.icons import set_button_icon

STATE_NAMES = {
    "ready": "Ready",
    "warning": "Ready with warning",
    "needs_setup": "Needs setup",
    "broken": "Broken / qualification failed",
    "not_installed": "Not installed",
    "registered": "Registered",
    "qualifying": "Qualifying…",
    "installing": "Installing…",
    "unavailable": "Unavailable",
}


class AIEnginesDialog(QDialog):
    def __init__(self, registry, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.setWindowTitle("AI Engines")
        self.resize(860, 570)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ("Engine", "Status", "Version", "Usable devices", "Installation")
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setMaximumHeight(170)
        layout.addWidget(self.table)
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 18px; font-weight: 600")
        layout.addWidget(self.title)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.install_button = self.button(
            "Install",
            "open",
            "Install the selected PiriView-managed engine",
            self.install,
        )
        self.register_button = self.button(
            "Add existing installation…",
            "open",
            "Register a trusted installed environment without copying it",
            self.register,
        )
        self.diagnose_button = self.button(
            "Diagnose / Test",
            "check",
            "Test runtime, packages and supported devices without a real training run",
            self.diagnose,
        )
        self.remove_button = self.button(
            "Remove / Unregister…",
            "close",
            "Remove managed engine files or unregister an external installation",
            self.remove,
        )
        for b in (
            self.install_button,
            self.register_button,
            self.diagnose_button,
            self.remove_button,
        ):
            actions.addWidget(b)
        toggles = QHBoxLayout()
        layout.addLayout(toggles)
        self.advanced_button = self.button(
            "Advanced",
            "edit",
            "Show installation directory and compute package variant",
            lambda: None,
        )
        self.advanced_button.setCheckable(True)
        self.details_button = self.button(
            "Details",
            "open",
            "Show paths, source metadata, last diagnostics and installation logs",
            lambda: None,
        )
        self.details_button.setCheckable(True)
        toggles.addWidget(self.advanced_button)
        toggles.addWidget(self.details_button)
        toggles.addStretch()
        self.advanced = QWidget()
        form = QFormLayout(self.advanced)
        self.directory = QLineEdit()
        self.directory.setPlaceholderText("Default PiriView-owned location")
        self.directory.setAccessibleName("Custom managed engine installation directory")
        directory_row = QHBoxLayout()
        directory_row.addWidget(self.directory)
        directory_row.addWidget(
            self.button(
                "Browse…",
                "open",
                "Choose a dedicated empty engine directory",
                self.browse_install,
            )
        )
        form.addRow("Install directory", directory_row)
        self.variant = QComboBox()
        self.variant.setAccessibleName("Engine installation package variant")
        form.addRow("Package variant", self.variant)
        note = QLabel(
            "CPU packages work without NVIDIA hardware. CUDA packages require compatible NVIDIA hardware/driver. Device selection for jobs remains Automatic."
        )
        note.setWordWrap(True)
        form.addRow(note)
        layout.addWidget(self.advanced)
        self.advanced.hide()
        self.advanced_button.toggled.connect(self.advanced.setVisible)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMinimumHeight(160)
        self.details.hide()
        self.details.setAccessibleName(
            "Engine technical details and last diagnostic output"
        )
        layout.addWidget(self.details, 1)
        self.details_button.toggled.connect(self.details.setVisible)
        layout.addStretch()
        layout.addWidget(
            self.button("Close", "close", "Close engine management", self.accept)
        )
        self.table.currentCellChanged.connect(self.selection_changed)
        self._engines = registry.enumerate()
        self._selected_id = None
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self.timer.stop)
        self.timer.start()
        self.refresh()

    def button(self, text, icon, tip, action):
        button = QPushButton(text)
        set_button_icon(button, icon)
        button.setToolTip(tip)
        button.setAccessibleName(text)
        button.clicked.connect(action)
        return button

    def selected_engine(self):
        index = self.table.currentRow()
        return self._engines[index] if 0 <= index < len(self._engines) else None

    def selection_changed(self, *_):
        self.refresh()

    def browse_install(self):
        value = QFileDialog.getExistingDirectory(
            self, "Choose empty managed installation directory"
        )
        if value:
            self.directory.setText(value)

    def perform(self, operation):
        try:
            return operation()
        except Exception as error:
            QMessageBox.warning(self, "AI Engines", str(error))
        finally:
            self.refresh()

    def install(self):
        engine = self.selected_engine()
        if engine is None:
            return
        self.perform(
            lambda: run_batch_task(
                self,
                "Installing engine…",
                lambda cancel, progress: engine.install(
                    directory=self.directory.text().strip() or None,
                    variant=self.variant.currentData(),
                    cancel=cancel,
                    progress=progress,
                ),
                with_progress=True,
                title="Install AI engine",
            )
        )

    def register(self):
        engine = self.selected_engine()
        if engine is None:
            return
        location = QFileDialog.getExistingDirectory(
            self, "Select existing Python engine environment"
        )
        if not location:
            return
        answer = QMessageBox.question(
            self,
            "Register existing installation",
            "Register and test this Python environment and its installed frameworks?\n"
            + location
            + "\nChoose Yes only if you trust this installation. External files will remain in place.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.perform(
            lambda: run_import_task(
                self,
                "Validating existing engine…",
                lambda: engine.register_existing(Path(location), trusted=True),
                title="Register AI engine",
            )
        )

    def diagnose(self, engine=None):
        engine = engine if hasattr(engine, "diagnose") else self.selected_engine()
        if engine:
            self.perform(engine.diagnose)

    def remove(self):
        engine = self.selected_engine()
        if engine is None:
            return
        record = getattr(engine, "installation_info", lambda: {})().get("registration")
        if record is None:
            return
        text = (
            "Delete this PiriView-managed engine environment and its installed packages?"
            if record["ownership"] == "managed"
            else "Unregister this external engine? Its files will remain untouched."
        )
        text += (
            "\nExperiments, datasets and model records will remain.\n"
            + record["location"]
        )
        answer = QMessageBox.question(
            self,
            "Remove AI engine",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.perform(
                lambda: run_import_task(
                    self,
                    "Removing engine registration…",
                    lambda: engine.remove(confirmed=True),
                    title="Remove AI engine",
                )
            )

    def refresh(self):
        self._engines = self.registry.enumerate()
        current = max(0, min(self.table.currentRow(), len(self._engines) - 1))
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self._engines))
            for row, engine in enumerate(self._engines):
                status = engine.status()
                caps = engine.capabilities()
                values = (
                    engine.descriptor.display_name,
                    STATE_NAMES.get(status.state, status.state.title()),
                    status.version or "Unknown",
                    ", ".join(d.name for d in caps.available_devices)
                    or "Not qualified",
                    (
                        status.installation
                        or ("External" if status.environment else "—")
                    ).title(),
                )
                for col, value in enumerate(values):
                    self.table.setItem(row, col, QTableWidgetItem(value))
            if self._engines:
                self.table.setCurrentCell(current, 0)
        engine = self.selected_engine()
        if engine is None:
            self.title.setText("No engine providers registered")
            for b in (
                self.install_button,
                self.register_button,
                self.diagnose_button,
                self.remove_button,
            ):
                b.setEnabled(False)
            return
        status = engine.status()
        caps = engine.capabilities()
        descriptor = engine.descriptor
        info = getattr(engine, "installation_info", lambda: {})()
        record = info.get("registration")
        busy = status.busy
        self.title.setText(descriptor.display_name)
        cpu = (
            "Available"
            if caps.cpu_available and "cpu" in descriptor.supported_devices
            else "Not qualified"
        )
        cuda = (
            ", ".join(
                d.name
                for d in caps.available_devices
                if d.device_id.startswith("cuda:")
            )
            or "Unavailable / not qualified"
        )
        checks = f"CPU: {cpu}" if "cpu" in descriptor.supported_devices else ""
        if "cuda" in descriptor.supported_devices:
            checks += f"\nCUDA: {cuda}"
        self.summary.setText(
            f"{descriptor.description}\nStatus: {STATE_NAMES.get(status.state, status.state.title())}\n"
            f"Runtime / framework: {'✓ Qualified' if status.ready else 'Not qualified'}\n"
            f"Supported devices: {', '.join(descriptor.supported_devices).upper()}\n{checks}\n"
            f"Training: {'Yes' if descriptor.training else 'No'} · Inference: {'Yes' if descriptor.inference else 'No'} · Resume: {'Yes' if descriptor.checkpoint_resume else 'No'}\n"
            "Estimated download: Unknown · Installed size: Unknown"
        )
        for b, action in (
            (self.install_button, "install"),
            (self.register_button, "register"),
            (self.diagnose_button, "diagnose"),
            (self.remove_button, "remove"),
        ):
            b.setVisible(action in descriptor.lifecycle_actions)
            b.setEnabled(
                not busy
                and (action != "install" or not status.environment)
                and (action != "remove" or record is not None)
                and (
                    action != "diagnose"
                    or status.state
                    not in {"not_installed", "unavailable", "installing"}
                )
            )
        self.register_button.setText(
            "Re-link installation…"
            if status.state == "unavailable"
            else "Add existing installation…"
        )
        if self._selected_id != descriptor.engine_id:
            self._selected_id = descriptor.engine_id
            self.directory.clear()
            self.variant.clear()
            for variant in info.get("install_variants", ()):
                if variant["device_type"] in descriptor.supported_devices:
                    self.variant.addItem(variant["name"], variant["id"])
        self.advanced.setEnabled(not busy)
        self.advanced_button.setVisible("install" in descriptor.lifecycle_actions)
        lines = [
            f"Engine ID: {descriptor.engine_id}",
            f"Runtime: {status.environment or 'Not configured'}",
            status.message,
            status.details or "",
            caps.message,
            f"Source: {descriptor.source_url or 'Unknown'}",
            f"Documentation: {descriptor.documentation_url or 'Unknown'}",
            "GPU checks qualify framework arithmetic, not model fit.",
            json.dumps(info, indent=2),
        ]
        if record:
            log = (
                Path(info["installation_log"]) if info.get("installation_log") else None
            )
            if (
                record["ownership"] == "managed"
                and log is not None
                and log.is_file()
                and not log.is_symlink()
            ):
                with log.open("rb") as stream:
                    stream.seek(max(0, log.stat().st_size - 32768))
                    lines.append(stream.read().decode("utf-8", errors="replace"))
        content = "\n".join(lines)
        if content != self.details.toPlainText():
            self.details.setPlainText(content)
