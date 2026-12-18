"""Staged controls over one ExperimentState and an optional TRAIN execution owner."""

import shutil
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from piriview.ai.training.augmentation import MODES
from piriview.ai.training.log import LOG_TAIL_BYTES, TrainingLogReader
from piriview.ai.training.pipeline import (
    read_single_model_pipeline,
)
from piriview.ui.ai_experiment_preparation import PreparationEditor
from piriview.ui.icons import set_button_icon


def _label(text=""):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


class ExperimentStageView(QWidget):
    """Presentation notifications stay outside the shared domain owner."""

    state_changed = Signal()

    def __init__(self, state, description, parent=None):
        super().__init__(parent)
        self.state = state
        self.body = QVBoxLayout(self)
        self.description = _label(description)
        self.body.addWidget(self.description)
        self.input_summary = _label()
        self.body.addWidget(self.input_summary)

    def refresh_from_state(self):
        dataset = self.state.dataset
        entry = self.state.selected_experiment
        self.input_summary.setText(
            "No Dataset imported"
            if dataset is None
            else f"Dataset: {dataset.snapshot.metadata.get('name', 'Dataset')} · {len(dataset.snapshot.cases)} cases"
            + (
                " · Select or create an experiment in Experiments."
                if entry is None
                else f" · Experiment: {entry.name}"
            )
        )

    def commit_preparation(self, **changes):
        preparation = self.state.configuration.preparation
        if preparation is None:
            return
        try:
            self.state.set_preparation(replace(preparation, **changes))
        except ValueError as error:
            self.refresh_from_state()
            QMessageBox.warning(self, "Experiment preparation", str(error))
            return
        self.refresh_from_state()
        self.state_changed.emit()


class PreprocessingView(ExperimentStageView):
    def __init__(self, state, execution=None, parent=None):
        self.execution = execution
        self.before_configure = lambda: True
        self._status_source = None
        self._cache_status = (False, "Not configured", None)
        super().__init__(
            state,
            "Define the experiment task and reuse compatible preprocessing.",
            parent,
        )
        self.task_status = _label()
        self.partition_status = _label()
        self.body.addWidget(self.task_status)
        partition_row = QHBoxLayout()
        self.body.addLayout(partition_row)
        partition_row.addWidget(self.partition_status, 1)
        self.partition_button = QPushButton("Partition Definition")
        partition_row.addWidget(self.partition_button)
        self.partition_button.clicked.connect(self.show_partition)
        self.mapping = _label()
        self.body.addWidget(self.mapping)
        self.empty = _label("Select or create an experiment in Experiments.")
        self.body.addWidget(self.empty)
        self.edit_button = QPushButton("Edit inputs and validation")
        self.edit_button.setCheckable(True)
        edit_row = QHBoxLayout()
        edit_row.addWidget(self.edit_button)
        edit_row.addStretch()
        self.body.addLayout(edit_row)
        self.editor = PreparationEditor(self)
        self.editor_scroll = QScrollArea()
        self.editor_scroll.setWidgetResizable(True)
        self.editor_scroll.setWidget(self.editor)
        self.body.addWidget(self.editor_scroll, 1)
        self.edit_button.toggled.connect(self.editor_scroll.setVisible)
        controls = QHBoxLayout()
        self.body.addLayout(controls)
        self.run_button = QPushButton("Run preprocessing")
        self.cancel_button = QPushButton("Cancel")
        self.reprocess_button = QPushButton("Reprocess")
        for button in (self.run_button, self.reprocess_button, self.cancel_button):
            controls.addWidget(button)
        controls.addStretch()
        self.run_button.clicked.connect(self.run_preprocessing)
        self.reprocess_button.clicked.connect(self.reprocess)
        self.cancel_button.clicked.connect(self.cancel_preprocessing)
        self.job_status = _label()
        self.body.addWidget(self.job_status)
        self.advanced_button = QPushButton("Advanced")
        self.advanced_button.setCheckable(True)
        self.body.addWidget(self.advanced_button)
        self.settings = QWidget()
        form = QFormLayout(self.settings)
        self.normalization = QComboBox()
        self.normalization.addItem("None", "none")
        self.normalization.addItem("Z-score normalization", "training_zscore")
        form.addRow("Normalization", self.normalization)
        self.body.addWidget(self.settings)
        self.settings.hide()
        self.advanced_button.toggled.connect(self.settings.setVisible)
        self.normalization.currentIndexChanged.connect(self._normalization_changed)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        self.body.addWidget(self.details_button)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.hide()
        self.body.addWidget(self.details, 1)
        self.details_button.toggled.connect(self.details.setVisible)
        self.details_button.toggled.connect(self.show_details)
        for button, icon in (
            (self.partition_button, "preview"),
            (self.edit_button, "edit"),
            (self.run_button, "check"),
            (self.reprocess_button, "reset"),
            (self.cancel_button, "close"),
            (self.advanced_button, "edit"),
            (self.details_button, "info"),
        ):
            set_button_icon(button, icon)
        # Reparent the existing controls into their preparation step.
        for widget in (
            self.task_status,
            self.mapping,
            self.edit_button,
            self.partition_status,
            self.partition_button,
            self.job_status,
            self.run_button,
            self.reprocess_button,
            self.cancel_button,
        ):
            self.body.removeWidget(widget)
        sections = {}
        for title, widgets, offset in (
            ("Task Definition", (self.task_status, self.mapping, self.edit_button), 1),
            ("Partition Definition", (self.partition_status, self.partition_button), 2),
            (
                "Preprocessing",
                (
                    self.job_status,
                    self.run_button,
                    self.reprocess_button,
                    self.cancel_button,
                ),
                4,
            ),
        ):
            box = QGroupBox(title)
            group = QVBoxLayout(box)
            actions = QHBoxLayout()
            for widget in widgets:
                if isinstance(widget, QPushButton):
                    actions.addWidget(widget)
                else:
                    group.addWidget(widget)
            group.addLayout(actions)
            sections[title] = box
            self.body.insertWidget(offset, box)
        while self.body.count():
            self.body.takeAt(0)
        for widget in (
            self.description,
            self.input_summary,
            self.empty,
            sections["Task Definition"],
            self.editor_scroll,
            sections["Partition Definition"],
            sections["Preprocessing"],
            self.advanced_button,
            self.settings,
            self.details_button,
            self.details,
        ):
            self.body.addWidget(widget)
        self.body.addStretch(0)
        self.refresh_from_state()

    def refresh_from_state(self):
        super().refresh_from_state()
        config = self.state.configuration
        prep = config.preparation
        entry = self.state.selected_experiment
        plan = config.fold_plan or (None if prep is None else prep.fold_plan)
        task = config.task
        if task is not None:
            self.mapping.setText(
                "Input: "
                + ", ".join(v.name for v in task.selected("input"))
                + "\nTarget: "
                + ", ".join(v.name for v in task.selected("target"))
                + "\nValidation: "
                + ("Not generated" if plan is None else plan.summary)
            )
        elif prep is not None:
            self.mapping.setText(
                "Input: "
                + ", ".join(prep.recipe.channels)
                + "\nTarget: "
                + ", ".join(prep.recipe.labels)
            )
        else:
            self.mapping.clear()
        self.empty.setVisible(entry is None)
        from piriview.ai.experiments.setup import (
            effective_plan,
            effective_task,
            partition_status,
        )

        ready_task = effective_task(config)
        self.task_status.setText(
            "Task: ✓ Defined"
            if ready_task
            and ready_task.selected("input")
            and ready_task.selected("target")
            else "Task: Not defined"
        )
        try:
            visible_plan = effective_plan(config)
        except ValueError:
            visible_plan = None
        partition = partition_status(config)
        self.partition_status.setText(
            "Partition: ✓ Ready · " + visible_plan.summary
            if partition == "Ready"
            else "Partition: " + partition
        )
        self.partition_status.setStyleSheet(
            "color: #42b883" if partition == "Ready" else ""
        )
        self.partition_button.setEnabled(visible_plan is not None and entry is not None)
        self.editor.refresh_from_state()
        self.edit_button.setVisible(entry is not None)
        self.editor_scroll.setVisible(
            entry is not None and (task is None or self.edit_button.isChecked())
        )
        snapshot = None if self.execution is None else self.execution.snapshot()
        active = snapshot is not None and snapshot.state in {
            "preparing",
            "running",
            "cancelling",
        }
        self.editor.setEnabled(not active)
        self.edit_button.setEnabled(not active)
        with QSignalBlocker(self.normalization):
            self.normalization.setCurrentIndex(
                -1
                if prep is None
                else self.normalization.findData(prep.recipe.normalization)
            )
        self.normalization.setEnabled(prep is not None and not active)
        self.advanced_button.setEnabled(prep is not None)
        version = None
        if self.execution is not None and hasattr(self.execution, "engine_status"):
            try:
                version = getattr(
                    self.execution.engine_status(self.state.pipeline), "version", None
                )
            except ValueError:
                pass
        source = (id(config), None if snapshot is None else snapshot.state, version)
        if source != self._status_source:
            self._status_source = source
            from piriview.ai.experiments.setup import preprocessing_status

            display = preprocessing_status(self.execution, config)
            self._cache_status = (
                display.state == "Ready",
                f"Preprocessing: {display.state} · {display.message}",
                display.path,
            )
        ready, message, root = self._cache_status
        executable = (
            config.pipeline is not None
            and self.execution is not None
            and self.state.verification.value == "verified"
        )
        self.run_button.setEnabled(executable and not active and not ready)
        self.reprocess_button.setVisible(
            ready
            and bool(
                read_single_model_pipeline(config.pipeline)[2].preprocessing_directory
            )
        )
        self.reprocess_button.setEnabled(executable and not active)
        self.cancel_button.setEnabled(active)
        if active:
            message = f"{'Cancelling…' if snapshot.state == 'cancelling' else snapshot.state.title()}: {snapshot.message}"
        elif (
            snapshot is not None
            and snapshot.operation == "preprocess"
            and snapshot.state in {"failed", "cancelled"}
        ):
            message = snapshot.state.title() + ": " + snapshot.message
        elif task is not None and config.pipeline is None:
            message = "Task saved. Local nnU-Net currently executes image inputs → segmentation targets only."
        self.job_status.setText(message)
        self.job_status.setStyleSheet("color: #42b883" if ready and not active else "")
        self.partition_button.setEnabled(
            visible_plan is not None and entry is not None and not active
        )
        self._detail_context = config, plan, version, root
        self.show_details()

    def show_details(self, *_):
        import json

        if self.details_button.isChecked():
            config, plan, version, root = self._detail_context
            details = dict(
                engine="local_nnunet",
                backend="nnunet.v2",
                backend_version=version,
                preprocessing_location=None if root is None else str(root),
                fold_plan=None if plan is None else plan.to_dict(),
                configuration=config.to_dict(),
            )
            self.details.setPlainText(json.dumps(details, ensure_ascii=False, indent=2))

    def show_partition(self):
        from piriview.ui.ai_experiment_partition import PartitionDialog

        dialog = PartitionDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def cancel_preprocessing(self):
        if self.execution is not None:
            self.execution.cancel()
            self.refresh_from_state()

    def _normalization_changed(self, _):
        value = self.normalization.currentData()
        if not self.before_configure():
            self.refresh_from_state()
            return
        prep = self.state.configuration.preparation
        if prep is not None and value is not None:
            self.commit_preparation(recipe=replace(prep.recipe, normalization=value))

    def run_preprocessing(self):
        try:
            self.execution.start_preprocessing(self.state.dataset, self.state.pipeline)
        except Exception as error:
            QMessageBox.warning(self, "TRAIN preprocessing", str(error))
            return
        self.state_changed.emit()

    def reprocess(self):
        if not self.before_configure():
            return
        try:
            settings = read_single_model_pipeline(self.state.pipeline)[2]
            if not settings.preprocessing_directory:
                raise ValueError(
                    "This existing output is preserved. Clone the experiment and apply its task to use a new versioned cache."
                )
            self.state.set_training_settings(
                replace(
                    settings, preprocessing_revision=settings.preprocessing_revision + 1
                )
            )
            self.state_changed.emit()
            self.run_preprocessing()
        except Exception as error:
            QMessageBox.warning(self, "Reprocess", str(error))


class TrainingSetupView(ExperimentStageView):
    """Widget drafts never replace saved TRAIN configuration before explicit Save."""

    def __init__(self, state, parent=None, *, execution=None):
        self.execution = execution
        self.open_engines = None
        self._source = None
        self.dirty = False
        self._selected_counts_cache = None
        super().__init__(
            state,
            "Select a compatible training model and save the training plan.",
            parent,
        )
        self.empty = _label()
        self.body.addWidget(self.empty)
        self.settings = QWidget()
        form = QFormLayout(self.settings)
        self.model = QComboBox()
        form.addRow("Model configuration", self.model)
        self.configuration_summary = _label()
        form.addRow(self.configuration_summary)
        self.representation = QComboBox()
        self.representation.addItem("Whole volume — slice-wise", "whole_volume")
        self.representation.addItem("Selected slices from case fields", "selected_slices")
        form.addRow("2D data representation", self.representation)
        self.slice_fields = QWidget()
        self.slice_fields_layout = QVBoxLayout(self.slice_fields)
        self.slice_fields_layout.setContentsMargins(0, 0, 0, 0)
        self._slice_checks = []
        form.addRow("Selected slice fields", self.slice_fields)
        self.slice_summary = _label()
        form.addRow(self.slice_summary)
        self.discover_button = QPushButton("Discover configurations")
        self.discover_button.setToolTip("Generate dataset plans without preprocessing or training; requires the configured engine")
        self.discover_button.clicked.connect(self.discover_configurations)
        form.addRow(self.discover_button)
        self.model_engine = _label()
        form.addRow("Engine", self.model_engine)
        self.engines_action = QPushButton("Open AI Engines")
        self.engines_action.clicked.connect(
            lambda: self.open_engines() if self.open_engines else None
        )
        form.addRow(self.engines_action)
        self.workspace = _label()
        form.addRow("Workspace", self.workspace)
        self.epochs = _label()
        form.addRow("Epochs", self.epochs)
        self.partitions = _label()
        form.addRow("Fold plan", self.partitions)
        self.device_summary = _label()
        form.addRow("Device", self.device_summary)
        self.planned_batch = _label()
        form.addRow("Batch size", self.planned_batch)
        self.batch_notice = _label()
        self.batch_notice.hide()
        form.addRow(self.batch_notice)
        self.body.addWidget(self.settings)
        self.unsaved = _label()
        self.body.addWidget(self.unsaved)
        self.advanced_button = QPushButton("Advanced")
        self.advanced_button.setCheckable(True)
        self.body.addWidget(self.advanced_button)
        self.advanced = QWidget()
        advanced_form = QFormLayout(self.advanced)
        self.advanced.hide()
        self.advanced_button.toggled.connect(self.advanced.setVisible)
        self.body.addWidget(self.advanced)
        self.epoch_override = QSpinBox()
        self.epoch_override.setRange(0, 100000)
        self.epoch_override.setSpecialValueText("Model default")
        advanced_form.addRow("Epochs", self.epoch_override)
        self.device = QComboBox()
        advanced_form.addRow("Compute device", self.device)
        self.cuda_device = QComboBox()
        self.cuda_label = QLabel("CUDA device")
        advanced_form.addRow(self.cuda_label, self.cuda_device)
        self.batch_size = QSpinBox()
        self.batch_size.setRange(0, 128)
        self.batch_size.setSpecialValueText("Automatic (nnU-Net plan)")
        advanced_form.addRow("Batch size", self.batch_size)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        advanced_form.addRow("Training seed", self.seed)
        self.fold = QSpinBox()
        self.fold.setRange(0, 19)
        advanced_form.addRow("Legacy selected fold", self.fold)
        advanced_form.labelForField(self.fold).hide()
        self.fold.hide()
        self.output = QLineEdit()
        self.output_button = QPushButton("Choose new…")
        output_row = QWidget()
        row = QHBoxLayout(output_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.output, 1)
        row.addWidget(self.output_button)
        advanced_form.addRow("Output directory", output_row)
        self.output_button.clicked.connect(self._choose_output)
        self.dataset_number = QSpinBox()
        self.dataset_number.setRange(1, 999)
        advanced_form.addRow("nnU-Net dataset number", self.dataset_number)
        self.configuration = QLineEdit()
        self.configuration.setReadOnly(True)
        advanced_form.addRow("Configuration ID", self.configuration)
        self.plan_details = QPlainTextEdit()
        self.plan_details.setReadOnly(True)
        self.plan_details.setMaximumHeight(150)
        advanced_form.addRow("Plan Details", self.plan_details)
        self.trainer = QLineEdit()
        advanced_form.addRow("Trainer class", self.trainer)
        self.plans = QLineEdit()
        self.plans.setReadOnly(True)
        advanced_form.addRow("Plans identifier", self.plans)
        self.save_button = QPushButton("Save settings")
        self.body.addWidget(self.save_button)
        self.configure_button = self.save_button
        self.save_button.clicked.connect(self.save_settings)
        for button, icon in (
            (self.engines_action, "ai"),
            (self.output_button, "open"),
            (self.save_button, "check"),
            (self.advanced_button, "edit"),
        ):
            set_button_icon(button, icon)
        self.body.addStretch()
        for w in (
            self.seed,
            self.fold,
            self.batch_size,
            self.dataset_number,
            self.epoch_override,
        ):
            w.valueChanged.connect(self._edited)
        self.model.currentIndexChanged.connect(self._model_edited)
        self.representation.currentIndexChanged.connect(self._edited)
        for w in (self.device, self.cuda_device):
            w.currentIndexChanged.connect(self._edited)
        for w in (self.trainer, self.output):
            w.textChanged.connect(self._edited)
        self.refresh_from_state()

    def _settings(self):
        try:
            return read_single_model_pipeline(self.state.pipeline)[2]
        except ValueError:
            return None

    def refresh_from_state(self):
        from piriview.ai.engine import AIEngineCapabilities
        from piriview.ai.experiments.setup import effective_plan
        from piriview.ai.training_models import effective_task

        super().refresh_from_state()
        config = self.state.configuration
        current = self._settings()
        source = (self.state.selected_experiment_id, id(config))
        changed = source != self._source
        if changed:
            self._source = source
            self.dirty = False
            self.batch_notice.clear()
            self.batch_notice.hide()
        task = effective_task(config)
        models = (
            ()
            if self.execution is None or not hasattr(self.execution, "engines")
            else self.execution.engines.training_models(task, installed_only=True, dataset=config.dataset, pipeline=config.pipeline)
            if task
            else ()
        )
        self.empty.setText(
            "Select or create an experiment in Experiments."
            if self.state.selected_experiment is None
            else "Define the task in Preprocessing."
            if task is None
            else "No compatible installed training model."
            if not models
            else ""
        )
        self.settings.setVisible(config.preparation is not None or task is not None)
        self.engines_action.setVisible(not models)
        caps = AIEngineCapabilities()
        if self.execution is not None and hasattr(self.execution, "capabilities"):
            try:
                caps = self.execution.capabilities(self.state.pipeline)
            except ValueError:
                pass
        widgets = (
            self.model,
            self.representation,
            self.device,
            self.cuda_device,
            self.seed,
            self.fold,
            self.batch_size,
            self.dataset_number,
            self.epoch_override,
            self.output,
            self.trainer,
            self.plans,
            self.configuration,
        )
        blockers = [QSignalBlocker(w) for w in widgets]
        if changed or getattr(self, "_models", None) != models:
            selected = self.model.currentData() if self.dirty else None
            self.model.clear()
            for m in models:
                self.model.addItem(m.name + (" · Default" if m.is_default and m.supported else "") + " · " + m.state, (m.engine_id, m.model_id))
                index = self.model.count() - 1
                self.model.setItemData(index, m.reason, Qt.ItemDataRole.ToolTipRole)
                self.model.model().item(index).setEnabled(m.supported)
            if current and not self.dirty:
                from piriview.ai.experiments.setup import registered_model

                actual = (
                    registered_model(self.execution.engines, config)
                    if self.execution is not None and hasattr(self.execution, "engines")
                    else None
                )
                selected = (
                    None if actual is None else (actual.engine_id, actual.model_id)
                )
            self.model.setCurrentIndex(
                next(
                    (
                        i
                        for i in range(self.model.count())
                        if tuple(self.model.itemData(i)) == tuple(selected)
                    ),
                    -1,
                )
                if selected is not None
                else (0 if models else -1)
            )
            self._models = models
        # Hardware qualification may finish after opening. Preserve an unsaved override.
        preference = (
            self._draft_device()
            if self.dirty
            else (
                config.preparation.device
                if current is None and config.preparation is not None
                else "automatic"
                if current is None
                else current.device
            )
        )
        self.device.clear()
        self.device.addItem("Automatic (recommended)", "automatic")
        if caps.cpu_available and "cpu" in caps.supported_devices:
            self.device.addItem("CPU", "cpu")
        if caps.cuda_devices and "cuda" in caps.supported_devices:
            self.device.addItem("CUDA", "cuda")
        self.cuda_device.clear()
        for d in caps.available_devices:
            if not d.device_id.startswith("cuda:"):
                continue
            self.cuda_device.addItem(f"{d.device_id} · {d.name}", d.device_id)
        self.device.setCurrentIndex(
            self.device.findData(
                "cuda" if preference and preference.startswith("cuda:") else preference
            )
        )
        self.cuda_device.setCurrentIndex(
            self.cuda_device.findData(preference)
            if preference and preference.startswith("cuda:")
            else 0
        )
        if changed:
            prep = config.preparation
            self.seed.setValue(42 if prep is None else prep.seed)
            self.output.setText("" if prep is None else prep.output_directory)
            self.dataset_number.setValue(
                1 if current is None else current.dataset_number
            )
            self.trainer.setText(
                "nnUNetTrainer" if current is None else current.trainer
            )
            self.plans.setText(
                "nnUNetPlans" if current is None else current.plans_identifier
            )
            self.batch_size.setValue(0 if current is None else current.batch_size or 0)
            self.epoch_override.setValue(0 if current is None else current.epochs or 0)
            self.representation.setCurrentIndex(self.representation.findData(
                "whole_volume" if current is None else current.representation_mode))
            for check in self._slice_checks:
                self.slice_fields_layout.removeWidget(check)
                check.deleteLater()
            self._slice_checks = []
            if config.dataset is not None:
                from piriview.ai.contracts.task import discover_variables
                for variable in discover_variables(config.dataset.snapshot):
                    if variable.kind == "case_field" and variable.value_type == "text":
                        check = QCheckBox(variable.name)
                        check.setProperty("field_id", variable.variable_id)
                        check.setChecked(current is not None and variable.variable_id in current.slice_field_ids)
                        check.toggled.connect(self._edited)
                        self.slice_fields_layout.addWidget(check)
                        self._slice_checks.append(check)
            try:
                plan = effective_plan(config)
            except ValueError:
                plan = None
            self.fold.setMaximum(
                4
                if config.fold_plan is None and (prep is None or prep.fold_plan is None)
                else len(plan.folds) - 1
            )
            self.fold.setValue(
                0 if current is None else min(current.fold, self.fold.maximum())
            )
        del blockers
        self._summary(caps, models, current)
        choice = self.model.currentData()
        model = next((m for m in models if choice == (m.engine_id, m.model_id)), None)
        is_2d = model is not None and model.configuration == "2d"
        self.representation.setVisible(is_2d)
        self.slice_fields.setVisible(is_2d and self.representation.currentData() == "selected_slices")
        self.slice_summary.setVisible(is_2d and self.representation.currentData() == "selected_slices")
        self.slice_summary.setText(self._selected_summary(current, config))
        snapshot = None if self.execution is None else self.execution.snapshot()
        active = snapshot is not None and snapshot.state in {
            "preparing",
            "running",
            "cancelling",
        }
        self.advanced.setEnabled(current is not None and not active)
        self.model.setEnabled(not active and bool(models))
        self.representation.setEnabled(is_2d and not active)
        for check in self._slice_checks:
            check.setEnabled(is_2d and not active)
        self.discover_button.setEnabled(current is not None and not active and not self.dirty and hasattr(self.execution, "discover_configurations"))
        self.advanced_button.setEnabled(current is not None)
        self.save_button.setEnabled(
            self.dirty and current is not None and bool(models) and not active
        )

    def _summary(self, caps, models, current):
        from piriview.ai.experiments.setup import effective_plan

        selected = self.state.selected_experiment
        choice = self.model.currentData()
        chosen = next((m for m in models if choice == (m.engine_id, m.model_id)), None)
        if chosen:
            self.configuration.setText(chosen.configuration or "")
            self.configuration_summary.setText(chosen.description + "\n" + chosen.state + " · " + chosen.reason)
            self.plan_details.setPlainText("\n".join(f"{key}: {value}" for key, value in chosen.plan))
        self.model_engine.setText(
            self.execution.engines.get(choice[0]).descriptor.display_name
            if choice is not None
            else "No compatible model selected"
        )
        self.workspace.setText(
            "No experiment selected" if selected is None else selected.name
        )
        try:
            plan = effective_plan(self.state.configuration)
        except ValueError:
            plan = None
        self.partitions.setText("Not generated" if plan is None else plan.summary)
        default = next(
            (
                m.default_epochs
                for m in models
                if current
                and m.configuration == current.configuration
                and current.model_id in (None, m.model_id)
            ),
            None,
        )
        self.epochs.setText(
            "Not configured"
            if current is None
            else f"{current.epochs} · Manual"
            if current.epochs
            else f"{default} · Model default"
            if default and any(m.default_trainer == current.trainer for m in models)
            else "Trainer default (custom trainer)"
        )
        preference = (
            self.state.configuration.preparation.device
            if current is None and self.state.configuration.preparation is not None
            else "automatic"
            if current is None
            else current.device
        )
        try:
            device = caps.resolve(preference)
            self.device_summary.setText(
                f"{'Automatic → ' if preference == 'automatic' else 'Manual → '}{device.name} ({device.device_id})"
            )
        except ValueError:
            self.device_summary.setText("Device not qualified · Open AI Engines")
        planned = None
        if (
            current
            and self.execution is not None
            and hasattr(self.execution, "planned_batch_size")
        ):
            try:
                planned = self.execution.planned_batch_size(self.state.pipeline)
            except (ValueError, OSError):
                pass
        selected_planned = dict(chosen.plan).get("batch_size") if chosen else None
        if selected_planned:
            planned = selected_planned
        override = self.batch_size.value() if self.dirty else (current.batch_size if current else None)
        self.planned_batch.setText(
            f"{override} · Manual"
            if override
            else f"{planned} · Model plan"
            if planned
            else "Automatic · available after preprocessing"
        )
        self.cuda_device.setVisible(self.device.currentData() == "cuda")
        self.cuda_label.setVisible(self.device.currentData() == "cuda")
        self.unsaved.setText(
            "Unsaved changes — Save settings before training."
            if self.dirty
            else "Training settings: Ready"
            if current
            else "Training settings: Not configured"
        )

    def _draft_device(self):
        value = self.device.currentData()
        return self.cuda_device.currentData() if value == "cuda" else value

    def _selected_summary(self, current, config):
        import json
        from piriview.ai.training.nnunet import selected_manifest_path

        count = sum(check.isChecked() for check in self._slice_checks)
        pending = f"{count} Text fields selected · Save and prepare to validate sample counts and geometry."
        if (self.dirty or current is None or current.representation_mode != "selected_slices"
                or config.dataset is None or self.execution is None):
            return pending
        try:
            engine = self.execution.engines.default_for("nnunet.v2")
            path = selected_manifest_path(engine, config.dataset, config.pipeline)
            stat = path.stat()
            key = (str(path), stat.st_size, stat.st_mtime_ns)
            if self._selected_counts_cache is None or self._selected_counts_cache[0] != key:
                if stat.st_size > 8 * 1024 * 1024:
                    raise ValueError("Selected sample manifest is oversized")
                mapping = json.loads(path.read_text(encoding="utf-8"))["case_mapping"]
                samples = mapping["case_samples"]
                axes = {item["axis"] for group in samples.values() for item in group}
                if len(axes) != 1:
                    raise ValueError("Selected samples have mixed axes")
                counts = (len([group for group in samples.values() if group and group[0]["sample_id"] in mapping["train"]]),
                          len(mapping["train"]),
                          len([group for group in samples.values() if group and group[0]["sample_id"] in mapping["validation"]]),
                          len(mapping["validation"]), next(iter(axes)).capitalize())
                self._selected_counts_cache = (key, counts)
            cases_train, slices_train, cases_val, slices_val, axis = self._selected_counts_cache[1]
            return (f"{count} Text fields · Training: {cases_train} cases / {slices_train} slices · "
                    f"Validation: {cases_val} cases / {slices_val} slices · Axis: {axis} · Ready")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return pending

    def _edited(self, *_):
        if self._settings() is None:
            return
        self.dirty = True
        choice = self.model.currentData()
        is_2d = next((m.configuration == "2d" for m in getattr(self, "_models", ())
                      if choice == (m.engine_id, m.model_id)), False)
        self.slice_fields.setVisible(is_2d and self.representation.currentData() == "selected_slices")
        self.slice_summary.setVisible(is_2d and self.representation.currentData() == "selected_slices")
        self.slice_summary.setText(f"{sum(c.isChecked() for c in self._slice_checks)} Text fields selected. Save settings before preparing.")
        if self.batch_size.value():
            self.batch_notice.clear()
            self.batch_notice.hide()
        self.cuda_device.setVisible(self.device.currentData() == "cuda")
        self.cuda_label.setVisible(self.device.currentData() == "cuda")
        self.unsaved.setText("Unsaved changes — Save settings before training.")
        self.save_button.setEnabled(
            self._settings() is not None and self.model.currentData() is not None
        )
        self.state_changed.emit()

    def _model_edited(self, *_):
        current = self._settings()
        chosen = next((m for m in getattr(self, "_models", ()) if self.model.currentData() == (m.engine_id, m.model_id)), None)
        if current and chosen and chosen.configuration != current.configuration and self.batch_size.value():
            with QSignalBlocker(self.batch_size):
                self.batch_size.setValue(0)
            self.unsaved.setToolTip("Configuration changed: manual batch size reset to Automatic. A new explicit override may be entered.")
            self.batch_notice.setText("Configuration changed: manual batch size reset to Automatic. Enter a new override only if intended.")
            self.batch_notice.show()
        self._edited()

    def save_settings(self, *_):
        from dataclasses import replace
        current = self._settings()
        if current is None:
            return False
        try:
            if (
                self.execution is not None
                and getattr(self.execution, "busy", lambda: False)()
            ):
                raise ValueError("Wait for the active AI job")
            choice = self.model.currentData()
            if choice is None:
                raise ValueError(
                    "No compatible installed training model. Open AI Engines."
                )
            from piriview.ai.training_models import effective_task

            model = self.execution.engines.resolve_training_model(*choice)
            selected = next((m for m in self._models if choice == (m.engine_id, m.model_id)), None)
            if selected is None or not selected.supported:
                raise ValueError("The selected configuration is unavailable: " + (selected.reason if selected else "Refresh the catalog"))
            if not model.capability.matches(effective_task(self.state.configuration)):
                raise ValueError("Model is incompatible with the task")
            settings = replace(
                current,
                model_id=model.model_id,
                configuration=model.configuration,
                representation_mode=(self.representation.currentData() if model.configuration == "2d" else "whole_volume"),
                slice_field_ids=(tuple(check.property("field_id") for check in self._slice_checks if check.isChecked())
                                 if model.configuration == "2d" and self.representation.currentData() == "selected_slices" else ()),
                epochs=self.epoch_override.value() or None,
                batch_size=self.batch_size.value() or None,
                device=self._draft_device(),
                fold=self.fold.value(),
                output_directory=self.output.text().strip(),
                dataset_number=self.dataset_number.value(),
                trainer=self.trainer.text().strip(),
            )
            # Validate and commit both stochastic seed and the saved settings atomically.
            from piriview.ai.experiments.state import ExperimentState

            candidate = ExperimentState(self.state.configuration)
            candidate.set_preparation(
                replace(candidate.configuration.preparation, seed=self.seed.value())
            )
            candidate.set_training_settings(settings)
            self.state.commit_configuration(candidate.configuration)
            self.dirty = False
            self._source = None
            self.refresh_from_state()
            self.state_changed.emit()
            return True
        except (ValueError, TypeError) as e:
            QMessageBox.warning(self, "Training settings", str(e))
            return False

    def discover_configurations(self, *_):
        try:
            self.execution.discover_configurations(self.state.dataset, self.state.pipeline)
            self.state_changed.emit()
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, "Configuration discovery", str(error))

    def confirm_discard(self):
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved training settings",
            "Save training settings before continuing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save_settings()
        if answer == QMessageBox.StandardButton.Discard:
            self.dirty = False
            self._source = None
            self.refresh_from_state()
            return True
        return False

    def _choose_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Choose a new TRAIN output directory", self.output.text()
        )
        if path:
            self.output.setText(path)

    _training_changed = _edited
    _device_changed = _edited
    _seed_changed = _edited
    _output_changed = _edited
    _configure = save_settings


from piriview.ui.ai_experiment_augmentation import AugmentationView  # noqa: F401


class DeferredExperimentView(ExperimentStageView):
    """An honest empty view; selecting it cannot create jobs/results/model artifacts."""

    def __init__(self, state, description, parent=None):
        super().__init__(state, description, parent)
        self.body.addStretch()
        self.refresh_from_state()


class RunView(ExperimentStageView):
    """Small execution surface; configuration remains in ExperimentState/TRAIN."""

    def __init__(
        self, state, execution=None, parent=None, *, setup=None, augmentation=None, disk_saved=lambda: True
    ):
        self.execution = execution
        self.setup = setup
        self.augmentation = augmentation
        self.disk_saved = disk_saved
        super().__init__(
            state,
            "Run the configured single model after preprocessing completes.",
            parent,
        )
        self.pipeline_summary = _label()
        self.body.addWidget(self.pipeline_summary)
        self.engine_summary = _label()
        self.body.addWidget(self.engine_summary)
        self.fold_summary = _label()
        self.body.addWidget(self.fold_summary)
        self.fold_mode = QComboBox()
        for label, value in (
            ("All folds", "all"),
            ("Pending folds", "pending"),
            ("Selected folds", "selected"),
        ):
            self.fold_mode.addItem(label, value)
        self.fold_mode.setAccessibleName("Fold execution selection")
        self.fold_mode.setToolTip(
            "All folds continues eligible unfinished folds; Completed folds are skipped. Pending folds starts only untouched folds."
        )
        self.body.addWidget(self.fold_mode)
        self.fold_table = QTableWidget(0, 4)
        self.fold_table.setHorizontalHeaderLabels(
            ("Train", "Fold / Status", "Epoch", "Resume")
        )
        self.fold_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.fold_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.fold_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.fold_table.setMaximumHeight(180)
        self.fold_table.setColumnWidth(1, 230)
        self.body.addWidget(self.fold_table)
        self.fold_table.currentCellChanged.connect(self.select_fold_log)
        self._fold_records = ()
        self.resume_button = QPushButton("Resume selected fold")
        self.restart_button = QPushButton("Restart / retry selected fold")
        self.stop_queue_button = QPushButton("Stop queue after current fold")
        fold_actions = QHBoxLayout()
        for button in (self.resume_button, self.restart_button, self.stop_queue_button):
            fold_actions.addWidget(button)
        self.body.addLayout(fold_actions)
        self.resume_button.clicked.connect(lambda: self.run_fold_action("resume"))
        self.restart_button.clicked.connect(lambda: self.run_fold_action("restart"))
        self.stop_queue_button.clicked.connect(lambda: self.execution.stop_queue())
        for button, icon in (
            (self.resume_button, "check"),
            (self.restart_button, "reset"),
            (self.stop_queue_button, "close"),
        ):
            set_button_icon(button, icon)
        row = QHBoxLayout()
        self.body.addLayout(row)
        self.readiness = _label()
        self.body.insertWidget(2, self.readiness)
        self.start_button = QPushButton("Start training")
        self.save_start_button = QPushButton("Save and start")
        row.addWidget(self.save_start_button)
        self.save_start_button.clicked.connect(self.save_and_start)
        self.cancel_button = QPushButton("Cancel current fold and stop queue")
        row.addWidget(self.start_button)
        row.addWidget(self.cancel_button)
        self.job_status = _label()
        self.body.addWidget(self.job_status)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        self.body.addWidget(self.details_button)
        self.log_path = _label()
        self.log_path.hide()
        self.body.addWidget(self.log_path)
        self.details_button.toggled.connect(self.log_path.setVisible)
        self.log_reader = TrainingLogReader()
        self.current_log_path = None
        log_row = QHBoxLayout()
        self.body.addLayout(log_row)
        self.pause_log = QCheckBox("Pause log updates")
        self.auto_scroll = QCheckBox("Auto-scroll")
        self.auto_scroll.setChecked(True)
        self.follow_fold = QCheckBox("Follow active fold")
        self.follow_fold.setChecked(True)
        self.copy_log_button = QPushButton("Copy visible log")
        self.save_log_button = QPushButton("Save full log…")
        for widget in (
            self.pause_log,
            self.auto_scroll,
            self.follow_fold,
            self.copy_log_button,
            self.save_log_button,
        ):
            log_row.addWidget(widget)
        self.live_log = QPlainTextEdit()
        self.live_log.setReadOnly(True)
        self.live_log.setPlaceholderText(
            "Waiting for runtime output. Dataset preparation precedes nnU-Net launch."
        )
        self.live_log.setAccessibleName("Live TRAIN log")
        self.live_log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.live_log.setMaximumBlockCount(2000)
        self.live_log.setMinimumHeight(120)
        self.body.addWidget(self.live_log, 1)
        self.copy_log_button.clicked.connect(
            lambda: QApplication.clipboard().setText(self.live_log.toPlainText())
        )
        self.save_log_button.clicked.connect(self.save_log)
        self.pause_log.toggled.connect(lambda *_: self.refresh_log())
        self.follow_fold.toggled.connect(lambda *_: self.refresh_from_state())
        self.fold_mode.currentIndexChanged.connect(lambda *_: self.refresh_from_state())
        self.fold_table.itemChanged.connect(lambda *_: self.refresh_from_state())
        self.start_button.clicked.connect(self.start_training)
        self.cancel_button.clicked.connect(self.cancel)
        for button, icon in (
            (self.start_button, "check"),
            (self.save_start_button, "check"),
            (self.cancel_button, "close"),
            (self.details_button, "info"),
            (self.copy_log_button, "copy"),
            (self.save_log_button, "check"),
        ):
            set_button_icon(button, icon)
        self.refresh_from_state()

    def refresh_from_state(self):
        super().refresh_from_state()
        try:
            _, _, settings = read_single_model_pipeline(self.state.pipeline)
            from piriview.ai.experiments.setup import registered_model

            model = (
                registered_model(self.execution.engines, self.state.configuration)
                if self.execution is not None and hasattr(self.execution, "engines")
                else None
            )
            summary = (
                f"Experiment: {self.state.selected_experiment.name if self.state.selected_experiment else 'Not selected'}\n"
                f"Model: {model.name if model else 'Not selected'}\n"
                f"Augmentation: {MODES[settings.augmentation.mode] if settings.augmentation else 'Engine default (legacy)'}"
            )
            configured = True
        except ValueError:
            summary, configured = (
                "Single-model TRAIN pipeline is not configured.",
                False,
            )
        self.pipeline_summary.setText(summary)
        if configured and self.execution is not None:
            try:
                status = self.execution.engine_status(self.state.pipeline)
                self.engine_summary.setText(
                    f"Engine: {status.display_name} · {status.message}"
                )
            except ValueError as error:
                self.engine_summary.setText("Engine unavailable: " + str(error))
        else:
            self.engine_summary.setText("Engine: Local nnU-Net")
        snapshot = None if self.execution is None else self.execution.snapshot()
        if snapshot is None:
            self.job_status.setText(
                "AI runtime execution is unavailable in this window."
            )
            self.log_path.clear()
            active = False
        else:
            word = {"succeeded": "Completed", "cancelling": "Cancelling…"}.get(
                snapshot.state, snapshot.state.title()
            )
            self.job_status.setText(f"{word}: {snapshot.message}")
            self.log_path.setText(
                ("Log: " + snapshot.log_path if snapshot.log_path else "")
                + (
                    f"\nBackend: nnunet.v2 · {settings.configuration} · {settings.trainer}\nOutput: {settings.output_directory}"
                    if configured
                    else ""
                )
            )
            active = snapshot.state in {"preparing", "running", "cancelling"}
        from piriview.ai.experiments.setup import readiness

        dirty = (self.setup is not None and self.setup.dirty) or (self.augmentation is not None and self.augmentation.dirty)
        checks, can_start = readiness(
            self.state, self.execution, unsaved=dirty, augmentation_unsaved=self.augmentation is not None and self.augmentation.dirty, disk_saved=self.disk_saved()
        )
        from html import escape

        self.readiness.setTextFormat(Qt.TextFormat.RichText)
        dark = self.palette().window().color().lightness() < 128
        success_color = "#69d6a5" if dark else "#23865e"
        attention_color = "#edb26b" if dark else "#c77b24"
        running_color = "#7fb9ff" if dark else "#398cd6"
        cells = [
            f'<td style="padding-right: 24px; color: {success_color if value in {"Ready", "Selected", "Verified"} else attention_color}">'
            f"{'✓' if value in {'Ready', 'Selected', 'Verified'} else '⚠'} {escape(name)}: {escape(value)}</td>"
            for name, value in checks.items()
        ]
        self.readiness.setText(
            "<table>"
            + "".join(
                "<tr>" + "".join(cells[i : i + 2]) + "</tr>"
                for i in range(0, len(cells), 2)
            )
            + "</table>"
        )
        active = active or bool(
            self.execution and getattr(self.execution, "busy", lambda: False)()
        )
        self.start_button.setEnabled(can_start and not active)
        self.save_start_button.setVisible(dirty)
        self.save_start_button.setEnabled(dirty and not active)
        self.cancel_button.setEnabled(active)
        self.fold_mode.setEnabled(not active)
        self.stop_queue_button.setEnabled(
            active and bool(getattr(self.execution, "_queue_active", False))
        )
        self._epoch_total = (settings.epochs or (model.default_epochs if model and settings.trainer == model.default_trainer else "?")) if configured else "?"
        self._fold_records = ()
        history_error = ""
        if (
            configured
            and self.execution is not None
            and hasattr(self.execution, "fold_records")
        ):
            try:
                self._fold_records = self.execution.fold_records(self.state)
            except Exception as error:
                history_error = str(error)
                self.start_button.setEnabled(False)
        current = self.fold_table.currentRow()
        from piriview.ai.experiments.setup import effective_plan
        from piriview.ai.contracts.folds import PartitionStrategy

        plan = effective_plan(self.state.configuration)
        single = plan is not None and plan.strategy is PartitionStrategy.SINGLE_SPLIT
        custom = plan is not None and plan.strategy is PartitionStrategy.CUSTOM
        self.fold_mode.setVisible(not single)
        self.stop_queue_button.setVisible(not single)
        if single:
            with QSignalBlocker(self.fold_mode):
                self.fold_mode.setCurrentIndex(self.fold_mode.findData("all"))
        for i, title in enumerate(("All", "Pending", "Selected")):
            self.fold_mode.setItemText(i, title + (" partitions" if custom else " folds"))
        self.fold_table.setHorizontalHeaderLabels(
            ("Train", "Run / Status" if single else "Partition / Status" if custom else "Fold / Status", "Epoch", "Resume")
        )
        self.resume_button.setText("Resume run" if single else "Resume selected partition" if custom else "Resume selected fold")
        self.restart_button.setText("Restart / retry run" if single else "Restart / retry selected partition" if custom else "Restart / retry selected fold")
        self.cancel_button.setText("Cancel training" if single else "Cancel current partition and stop queue" if custom else "Cancel current fold and stop queue")
        self.stop_queue_button.setText("Stop queue after current partition" if custom else "Stop queue after current fold")
        for button in (self.resume_button, self.restart_button, self.cancel_button, self.stop_queue_button):
            button.setAccessibleName(button.text())
            button.setToolTip(button.text())
        def label(i):
            return f"Fold {i}" if plan is None else plan.partition_label(i)

        unit = "run" if single else "partitions" if plan is not None and plan.strategy is PartitionStrategy.CUSTOM else "folds"
        if self.follow_fold.isChecked():
            current = next(
                (
                    i
                    for i, r in enumerate(self._fold_records)
                    if r["state"] in {"preparing", "running", "cancelling"}
                ),
                current,
            )
        checked = {
            i
            for i in range(self.fold_table.rowCount())
            if self.fold_table.item(i, 0).checkState() == Qt.CheckState.Checked
        }
        with QSignalBlocker(self.fold_table):
            self.fold_table.setRowCount(len(self._fold_records))
            for i, record in enumerate(self._fold_records):
                choice = QTableWidgetItem()
                choice.setFlags(
                    Qt.ItemFlag.NoItemFlags
                    if active
                    else Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable
                )
                choice.setCheckState(
                    Qt.CheckState.Checked if i in checked else Qt.CheckState.Unchecked
                )
                self.fold_table.setItem(i, 0, choice)
                word = (
                    "Cancelling…"
                    if record["state"] == "cancelling"
                    else record["state"].title()
                )
                item = QTableWidgetItem(f"{label(i)} · {word}")
                from PySide6.QtGui import QColor

                item.setForeground(
                    QColor(
                        success_color
                        if record["state"] == "completed"
                        else running_color
                        if record["state"] in {"running", "preparing"}
                        else attention_color
                    )
                )
                self.fold_table.setItem(i, 1, item)
                epoch = record["epoch"]
                self.fold_table.setItem(
                    i,
                    2,
                    QTableWidgetItem(
                        "—"
                        if epoch is None
                        else f"{epoch} / {settings.epochs or (model.default_epochs if model and settings.trainer == model.default_trainer else '?')}"
                    ),
                )
                self.fold_table.setItem(
                    i, 3, QTableWidgetItem("Yes" if record["resumable"] else "No")
                )
                item.setToolTip(record["message"])
            if self._fold_records:
                current = max(0, min(current, len(self._fold_records) - 1))
                self.fold_table.setCurrentCell(current, 1)
        complete = sum(r["state"] == "completed" for r in self._fold_records)
        self.fold_summary.setText(
            history_error
            or (
                f"{complete} / {len(self._fold_records)} {unit} completed"
                if self._fold_records
                else ""
            )
        )
        self.start_button.setText(
            "Continue training"
            if any(r["state"] != "pending" for r in self._fold_records)
            else "Start training"
        )
        mode = self.fold_mode.currentData()
        candidates = [
            r
            for i, r in enumerate(self._fold_records)
            if mode != "selected" or i in checked
        ]
        eligible = any(
            r["state"] == "pending"
            or (mode != "pending" and r["state"] == "interrupted" and r["resumable"])
            for r in candidates
        )
        if self._fold_records:
            self.start_button.setEnabled(
                can_start and not active and eligible and not history_error
            )
        record = (
            self._fold_records[current]
            if 0 <= current < len(self._fold_records)
            else None
        )
        self.resume_button.setEnabled(
            can_start
            and not active
            and bool(
                record
                and record["resumable"]
                and record["state"] in {"failed", "cancelled", "interrupted"}
            )
        )
        self.restart_button.setEnabled(can_start and not active and bool(record))
        self.current_log_path = (
            record["log_path"]
            if record
            else None
            if snapshot is None
            else snapshot.log_path
        )
        if record and record["state"] in {"preparing", "running", "cancelling"} and snapshot is not None:
            self.current_log_path = self.current_log_path or snapshot.log_path
        if record:
            self.log_path.setText(
                f"{label(current)}\nLog: {self.current_log_path or 'Not started'}\nCheckpoint: {record['checkpoint']}\nModel artifacts: {record['artifacts']}"
            )
        self.refresh_log()

    def select_fold_log(self, *_):
        with QSignalBlocker(self.follow_fold):
            self.follow_fold.setChecked(False)
        self.refresh_from_state()

    def refresh_progress(self):
        """Poll only live in-memory epochs and the bounded incremental log tail.

        Job transitions use the dialog's lifecycle refresh. An unchanged running
        job needs neither readiness checks nor checkpoint/result discovery.
        """
        if self.execution is not None and hasattr(self.execution, "live_fold_records"):
            records = self.execution.live_fold_records()
            with QSignalBlocker(self.fold_table):
                for row, record in enumerate(records):
                    if row >= self.fold_table.rowCount():
                        break
                    item = self.fold_table.item(row, 2)
                    if item is not None and record["epoch"] is not None:
                        item.setText(f"{record['epoch']} / {self._epoch_total}")
        self.refresh_log()

    def refresh_log(self):
        from pathlib import Path

        selected_path = (
            None if self.current_log_path is None else Path(self.current_log_path)
        )
        if self.pause_log.isChecked() and selected_path == self.log_reader.path:
            return
        text, reset = self.log_reader.read(self.current_log_path)
        scrollbar = self.live_log.verticalScrollBar()
        old_scroll = scrollbar.value()
        if reset:
            self.live_log.clear()
        if text:
            cursor = self.live_log.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            cursor.insertText(text.replace("\r\n", "\n").replace("\r", "\n"))
            # Bound even a single huge line; the original file remains available.
            excess = self.live_log.document().characterCount() - LOG_TAIL_BYTES
            if excess > 0:
                cursor.movePosition(cursor.MoveOperation.Start)
                cursor.movePosition(
                    cursor.MoveOperation.Right, cursor.MoveMode.KeepAnchor, excess
                )
                cursor.removeSelectedText()
        scrollbar.setValue(
            scrollbar.maximum() if self.auto_scroll.isChecked() else old_scroll
        )
        self.copy_log_button.setEnabled(bool(self.live_log.toPlainText()))
        self.save_log_button.setEnabled(self.current_log_path is not None)

    def save_log(self):
        if self.current_log_path is None:
            return
        destination, _ = QFileDialog.getSaveFileName(
            self,
            "Save full TRAIN log",
            "nnunet.log",
            "Log files (*.log);;All files (*)",
        )
        if destination:
            try:
                shutil.copyfile(self.current_log_path, destination)
            except OSError as error:
                QMessageBox.warning(self, "TRAIN log", str(error))

    def save_and_start(self):
        if self.setup is not None and self.setup.dirty and not self.setup.save_settings():
            return
        if self.augmentation is not None and self.augmentation.dirty and not self.augmentation.save_settings():
            return
        self.start_training()

    def start_training(self):
        from piriview.ai.experiments.setup import readiness

        checks, ready = readiness(
            self.state,
            self.execution,
            unsaved=self.setup is not None and self.setup.dirty,
            augmentation_unsaved=self.augmentation is not None and self.augmentation.dirty,
            disk_saved=self.disk_saved(),
        )
        if not ready:
            missing = ", ".join(
                f"{name}: {value}"
                for name, value in checks.items()
                if value not in {"Ready", "Selected", "Verified"}
            )
            QMessageBox.warning(self, "Training readiness", missing)
            return
        try:
            if (
                hasattr(self.execution, "start_folds")
                and self.state.selected_experiment is not None
            ):
                selected = tuple(
                    i
                    for i in range(self.fold_table.rowCount())
                    if self.fold_table.item(i, 0).checkState() == Qt.CheckState.Checked
                )
                self.follow_fold.setChecked(True)
                self.execution.start_folds(
                    self.state, mode=self.fold_mode.currentData(), selected=selected
                )
            else:
                self.execution.start_training(self.state.dataset, self.state.pipeline)
        except Exception as error:  # noqa: BLE001 -- presentation boundary reports backend failures
            QMessageBox.warning(self, "TRAIN execution", str(error))
            return
        self.refresh_from_state()
        self.state_changed.emit()

    def run_fold_action(self, action):
        row = self.fold_table.currentRow()
        if (
            row < 0
            or not self.disk_saved()
            or (self.setup is not None and self.setup.dirty)
            or (self.augmentation is not None and self.augmentation.dirty)
        ):
            return
        if (
            action == "restart"
            and QMessageBox.question(
                self,
                "Restart fold",
                f"Restart Fold {row} from scratch? Its earlier logs/checkpoints will remain in the previous attempt.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            self.follow_fold.setChecked(True)
            self.execution.start_folds(
                self.state, mode="selected", selected=(row,), action=action
            )
        except Exception as error:
            QMessageBox.warning(self, "Fold execution", str(error))
        self.refresh_from_state()

    def cancel(self):
        if self.execution is not None:
            self.execution.cancel()
            self.refresh_from_state()
            self.state_changed.emit()
