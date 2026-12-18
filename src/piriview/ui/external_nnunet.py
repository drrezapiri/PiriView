"""External result selection and the shared Complete registry editor."""
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from piriview.ai.experiments.registry_sections import REQUIRED_FIELDS, SECTIONS
from piriview.ai.external_nnunet import discover
from .background import run_batch_task, run_import_task
from .complete_registry import CompleteRegistryForm, label


class ExternalModelDialog(QDialog):
    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Import external nnU-Net v2 model")
        layout = QVBoxLayout(self)
        self.models = QComboBox()
        self.models.setAccessibleName("Trainer and configuration folder")
        if len(paths) > 1:
            self.models.addItem("Choose a trainer/configuration…", None)
        for path in paths:
            self.models.addItem(path.name, str(path))
        layout.addWidget(self.models)
        self.summary = QPlainTextEdit()
        self.summary.setReadOnly(True)
        layout.addWidget(self.summary)
        layout.addWidget(QLabel("Choose a checkpoint for each fold to include."))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll)
        self.status = label()
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.import_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.import_button.setText("Continue to Complete registry")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.models.currentIndexChanged.connect(self.change_model)
        self.change_model()
        self.resize(560, 490)

    def change_model(self):
        path = self.models.currentData()
        self.choices = {}
        self.result = None
        self.import_button.setEnabled(False)
        self.summary.clear()
        rows = QWidget()
        form = QFormLayout(rows)
        self.scroll.setWidget(rows)
        if path is None:
            self.status.setText("Choose which result folder to inspect.")
            return
        try:
            result = run_import_task(self, "Reading nnU-Net metadata…", lambda: discover(path),
                                     title="Inspect external model")
        except (OSError, ValueError, RuntimeError) as error:
            self.status.setText(str(error))
            return
        self.result = result
        labels = sorted(result.dataset['labels'].items(), key=lambda pair: pair[1])
        self.summary.setPlainText(
            f"{result.dataset_name}\nTrainer: {result.trainer}\nPlans: {result.plans_name}\n"
            f"Configuration: {result.configuration}\nInput: {result.dataset['channel_names']['0']} volume\n"
            f"Output on input grid: {', '.join(f'{v} = {name}' for name, v in labels)}\n"
            "Prediction covers the whole input grid. Test-time mirroring: off."
        )
        for i, (fold, files) in enumerate(result.folds.items()):
            combo = QComboBox()
            combo.setAccessibleName(f"Checkpoint for fold {fold}")
            for name, info in files.items():
                combo.addItem(f"{name} ({info[0]:,} bytes)", name)
            combo.addItem("Omit fold" if files else "No checkpoint available", None)
            if i >= 20:
                combo.setCurrentIndex(combo.count()-1)
            form.addRow(f"fold_{fold}", combo)
            self.choices[fold] = combo
            combo.currentIndexChanged.connect(self.update_selection)
        self.update_selection()

    def update_selection(self):
        chosen = self.selection()
        self.import_button.setEnabled(1 <= len(chosen) <= 20)
        if not 1 <= len(chosen) <= 20:
            self.status.setText("Select between 1 and 20 folds.")
        elif any('checkpoint_final.pth' not in self.result.folds[f] for f in chosen):
            self.status.setText("A selected fold has no final checkpoint. Best/latest can be used for research while training is paused.")
        else:
            self.status.setText("Continue to review verified artifacts and complete the registry.")

    def selection(self):
        return {fold: box.currentData() for fold, box in self.choices.items() if box.currentData() is not None}


class ExternalRegistryDialog(QDialog, CompleteRegistryForm):
    def __init__(self, registry, candidate, metadata, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Complete registry")
        self.registry, self.candidate, self.metadata = registry, candidate, metadata
        self._draft = candidate.draft(registry)
        self._loading, self._technical, self.entry = True, None, None
        layout = QVBoxLayout(self)
        self.readiness = label()
        layout.addWidget(self.readiness)
        row = QHBoxLayout()
        self.complete = QPushButton("Complete registry")
        self.complete.setCheckable(True)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        row.addWidget(self.complete)
        row.addWidget(self.details_button)
        layout.addLayout(row)
        self.build_registry_form(layout)
        self.complete.setChecked(True)
        for key, field in self.fields.items():
            field.setText(self._draft["fields"][key])
        self.refresh_sections(metadata)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.save = buttons.addButton("Save draft and close", QDialogButtonBox.ButtonRole.ActionRole)
        self.add = buttons.addButton("Add to AI Models", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save.clicked.connect(self.save_draft)
        buttons.accepted.connect(self.register)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._loading = False
        self.edit()
        self.resize(760, 620)

    def edit(self):
        if self._loading:
            return
        self._draft["fields"] = {key: field.text() for key, field in self.fields.items()}
        self._draft["registry_inclusion"] = {s.section_id: self.sections[s.title].isChecked() for s in SECTIONS}
        missing = [title for key, title in REQUIRED_FIELDS.items() if not self._draft["fields"][key].strip()]
        raw = dict(registry=self.metadata, draft=self._draft, component=self.candidate.component.to_dict())
        error = "Required to register: " + ", ".join(missing) if missing else ""
        if not error:
            try:
                raw = self.candidate.package(self._draft, self.metadata).to_dict()
            except ValueError as exc:
                error = str(exc)
        self.display_registry(self.metadata, raw)
        self.readiness.setText(error or "Ready to add to AI Models.")
        self.add.setEnabled(not error)

    def save_draft(self):
        try:
            self.candidate.save_draft(self.registry, self._draft)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Cannot save registry draft", str(error))
            return
        self.accept()

    def register(self):
        try:
            self.candidate.save_draft(self.registry, self._draft)
            self.entry = run_batch_task(self, "Copying and verifying selected artifacts…",
                lambda cancel: self.candidate.register(self.registry, self._draft, self.metadata, cancel.is_set),
                title="Add to AI Models")
        except (OSError, ValueError, RuntimeError) as error:
            self.readiness.setText(str(error))
            return
        self.accept()
