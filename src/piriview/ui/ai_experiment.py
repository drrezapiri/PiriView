"""Staged AI Experiment workspace; navigation is separate from execution."""

import json

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from piriview.ai.contracts.common import thaw_json
from piriview.ai.experiments import (
    DatasetVerification,
    ExperimentState,
    import_portable_dataset,
    verify_portable_dataset,
)
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ui.ai_experiment_stages import (
    AugmentationView,
    PreprocessingView,
    RunView,
    TrainingSetupView,
)
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon


class DatasetView(QWidget):
    """Shared dataset inspection and named experiment lifecycle."""

    state_changed = Signal()

    def __init__(self, state, parent=None, execution=None):
        super().__init__(parent)
        self.state = state
        self.execution = execution
        self.before_switch = None
        self.document = None
        self._saved_collection = None
        self.save_error = ""
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.import_button = QPushButton("Open dataset…")
        self.verify_button = QPushButton("Verify dataset")
        self.save_button = QPushButton("Save experiments")
        for button in (self.import_button, self.verify_button):
            row.addWidget(button)
        self.import_button.clicked.connect(self.choose_dataset)
        self.verify_button.clicked.connect(self.verify_dataset)
        self.save_button.clicked.connect(self.save_experiment)
        self.identity = QLabel("No Dataset imported")
        self.identity.setTextFormat(Qt.TextFormat.PlainText)
        self.identity.setWordWrap(True)
        layout.addWidget(self.identity)
        self.variables = QLabel()
        self.variables.setTextFormat(Qt.TextFormat.PlainText)
        self.variables.setWordWrap(True)
        layout.addWidget(self.variables)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.experiments_table = QTableWidget(0, 2)
        self.experiments_table.setHorizontalHeaderLabels(("Experiment", "Status"))
        self.experiments_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.experiments_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.experiments_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.experiments_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.experiments_table.currentCellChanged.connect(self.select_row)
        # Experiment controls are presented in the separate Experiments view.
        actions = QHBoxLayout()
        self.actions = actions
        self.begin_button = QPushButton("New experiment")
        self.clone_button = QPushButton("Clone experiment")
        self.rename_button = QPushButton("Rename experiment")
        self.delete_button = QPushButton("Delete experiment")
        for button in (
            self.begin_button,
            self.clone_button,
            self.rename_button,
            self.delete_button,
        ):
            actions.addWidget(button)
        self.begin_button.clicked.connect(self.begin)
        self.clone_button.clicked.connect(self.clone)
        self.rename_button.clicked.connect(self.rename)
        self.delete_button.clicked.connect(self.delete_experiment)
        set_button_icon(self.delete_button, "close")
        for button, icon in (
            (self.begin_button, "add"),
            (self.clone_button, "copy"),
            (self.rename_button, "edit"),
            (self.save_button, "check"),
        ):
            set_button_icon(button, icon)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        layout.addWidget(self.details_button)
        self.technical = QWidget()
        technical_layout = QVBoxLayout(self.technical)
        self.technical.hide()
        self.details_button.toggled.connect(self.technical.setVisible)
        self.details_button.toggled.connect(lambda checked: self.show_case(max(0, self.table.currentRow())) if checked else None)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ("Case", "Images", "Segmentation labels", "Coverage", "Geometry")
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        for column, width in enumerate((180, 150, 220, 170, 160)):
            self.table.setColumnWidth(column, width)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(170)
        self.table.currentCellChanged.connect(self.show_case)
        layout.insertWidget(4, self.table, 1)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        technical_layout.addWidget(self.details)
        layout.addWidget(self.technical, 1)
        self.refresh_from_state()

    @property
    def dataset(self):
        return self.state.dataset

    def busy(self):
        return (
            self.execution is not None
            and getattr(self.execution, "busy", lambda: False)()
        )

    def _guard(self):
        if self.before_switch is not None and not self.before_switch():
            raise ValueError(
                "Save or discard training changes before switching experiments"
            )
        if self.save_error:
            raise ValueError(
                "Configuration not saved; retry Save experiments before switching."
            )
        if self.busy():
            raise ValueError(
                "Wait for the active AI job before changing datasets or experiments"
            )

    def _reset_execution(self):
        if self.execution is not None and hasattr(self.execution, "reset_presentation"):
            self.execution.reset_presentation()

    def choose_dataset(self):
        path = QFileDialog.getExistingDirectory(self, "Open portable Dataset")
        if path:
            self.load_dataset(path)

    def load_dataset(self, path):
        try:
            self._guard()

            def load(cancel):
                dataset = import_portable_dataset(path, cancel)
                document, entries, selected = DatasetExperimentsDocument.load(dataset)
                return dataset, document, entries, selected

            dataset, document, entries, selected = run_batch_task(
                self, "Verifying Dataset…", load, title="AI Experiment"
            )
            self._guard()
            self.state.restore_experiments(dataset, entries, selected)
            self.document = document
            self.save_error = ""
            self._saved_collection = (
                self.state.experiments,
                self.state.selected_experiment_id,
            )
            self.state.record_verification(dataset, succeeded=True)
            self._reset_execution()
        except Exception as error:
            QMessageBox.warning(self, "Dataset import", str(error))
            return
        self.refresh_from_state()
        self.state_changed.emit()

    def _name(self, title, default):
        name, accepted = QInputDialog.getText(
            self, title, "Experiment name", text=default
        )
        return name.strip() if accepted else None

    def begin(self, *_):
        name = self._name(
            "New experiment", f"Experiment {len(self.state.experiments) + 1}"
        )
        if name is not None:
            self.begin_experiment(name)

    def begin_experiment(self, name):
        try:
            self._guard()
            self.state.begin_experiment(name)
            self._reset_execution()
            self.refresh_from_state()
            self.state_changed.emit()
        except Exception as error:
            QMessageBox.warning(self, "New experiment", str(error))

    def clone(self, *_):
        entry = self.state.selected_experiment
        if entry is None:
            return
        name = self._name("Clone experiment", entry.name + " copy")
        if name is not None:
            self.clone_experiment(name)

    def clone_experiment(self, name):
        try:
            self._guard()
            self.state.clone_experiment(name)
            self._reset_execution()
            self.refresh_from_state()
            self.state_changed.emit()
        except Exception as error:
            QMessageBox.warning(self, "Clone experiment", str(error))

    def rename(self, *_):
        entry = self.state.selected_experiment
        if entry is None:
            return
        name = self._name("Rename experiment", entry.name)
        if name is None:
            return
        try:
            self._guard()
            self.state.rename_experiment(name)
            self.refresh_from_state()
            self.state_changed.emit()
        except Exception as error:
            QMessageBox.warning(self, "Rename experiment", str(error))

    def delete_experiment(self):
        entry = self.state.selected_experiment
        if entry is None or self.document is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete experiment",
            f"Delete {entry.name}? Its owned fold logs, checkpoints, outputs and model references will be removed. "
            "Clones, the Dataset and shared preprocessing will remain. Any active execution must terminate first.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        previous = (self.state.experiments, self.state.selected_experiment_id)
        try:
            if self.execution is not None and self.execution.busy():
                run_batch_task(
                    self,
                    "Stopping AI job before deletion…",
                    lambda cancel: self.execution.stop_active(),
                    title="AI Experiment",
                )
            self._guard()
            if self.state.selected_experiment_id != entry.experiment_id:
                raise ValueError("Selection changed; experiment deletion cancelled")
            from piriview.ai.experiments.deletion import cleanup_experiment
            from piriview.ai.registry.locking import RegistryMutationLock
            from piriview.ai.training.folds import experiment_lock_path

            with RegistryMutationLock(
                experiment_lock_path(self.state), timeout_seconds=0
            ):
                deleted = self.state.delete_experiment()
                try:
                    document = self.document.save(self.state)
                except Exception:
                    self.state.restore_experiments(self.dataset, *previous)
                    raise
                self.document = document
                self._saved_collection = (
                    self.state.experiments,
                    self.state.selected_experiment_id,
                )
                self._reset_execution()
                cleanup_experiment(self.state, deleted)
            self.state_changed.emit()
        except Exception as error:
            QMessageBox.warning(self, "Delete experiment", str(error))
        self.refresh_from_state()

    def select_row(self, row, *_):
        item = self.experiments_table.item(row, 0)
        if (
            item is None
            or item.data(Qt.ItemDataRole.UserRole) == self.state.selected_experiment_id
        ):
            return
        try:
            self._guard()
            self.state.select_experiment(item.data(Qt.ItemDataRole.UserRole))
            self._reset_execution()
            self.refresh_from_state()
            self.state_changed.emit()
        except Exception as error:
            self.refresh_from_state()
            QMessageBox.warning(self, "Select experiment", str(error))

    def save_experiment(self):
        if self.document is None or self.dataset is None:
            return
        try:
            self.document = self.document.save(self.state)
            self._saved_collection = (
                self.state.experiments,
                self.state.selected_experiment_id,
            )
            self.save_error = ""
        except Exception as error:
            self.save_error = str(error)
            QMessageBox.warning(self, "Save AI experiments", self.save_error)
        self.refresh_from_state()

    def save_changes(self):
        if self.document is not None and self._saved_collection != (
            self.state.experiments,
            self.state.selected_experiment_id,
        ):
            self.save_experiment()

    def refresh_from_state(self):
        from piriview.ai.contracts.task import discover_variables

        dataset = self.dataset
        busy = self.busy()
        self.import_button.setEnabled(not busy)
        self.verify_button.setEnabled(dataset is not None and not busy)
        self.save_button.setEnabled(dataset is not None and self.document is not None)
        self.begin_button.setEnabled(dataset is not None and not busy)
        self.clone_button.setEnabled(
            self.state.selected_experiment is not None and not busy
        )
        self.rename_button.setEnabled(self.clone_button.isEnabled())
        self.delete_button.setEnabled(self.state.selected_experiment is not None)
        self.experiments_table.setEnabled(not busy)
        with QSignalBlocker(self.experiments_table):
            self.experiments_table.setRowCount(len(self.state.experiments))
            for row, entry in enumerate(self.state.experiments):
                item = QTableWidgetItem(entry.name)
                item.setData(Qt.ItemDataRole.UserRole, entry.experiment_id)
                self.experiments_table.setItem(row, 0, item)
                self.experiments_table.setItem(row, 1, QTableWidgetItem(entry.status))
                if entry.experiment_id == self.state.selected_experiment_id:
                    self.experiments_table.setCurrentCell(row, 0)
        if dataset is None:
            self._displayed_dataset = None
            self.identity.setText("No Dataset imported")
            self.variables.clear()
            self.status.setText(
                "Open a dataset to inspect it and select or create an experiment."
            )
            self.table.setRowCount(0)
            self.details.clear()
            return
        snapshot = dataset.snapshot
        self.identity.setText(
            f"{snapshot.metadata.get('name', 'Dataset')} · {len(snapshot.cases)} cases"
        )
        if getattr(self, "_displayed_dataset", None) is not dataset:
            discovered = discover_variables(snapshot)
            text = []
            for kind, label in (
                ("image", "Images"),
                ("segmentation", "Segmentation labels"),
                ("case_field", "Case fields"),
            ):
                text.append(
                    label
                    + ": "
                    + (", ".join(v.name for v in discovered if v.kind == kind) or "None")
                )
            self.variables.setText("\n".join(text))
        self.status.setText(
            "✓ Dataset verified"
            if self.state.verification is DatasetVerification.VERIFIED
            else "Dataset not currently verified"
            if self.state.verification is DatasetVerification.FAILED
            else "Dataset verification required"
        )
        if self.save_error:
            self.status.setText(
                self.status.text() + " · Configuration not saved: " + self.save_error
            )
        if getattr(self, "_displayed_dataset", None) is not dataset:
            with QSignalBlocker(self.table):
                self.table.setRowCount(len(snapshot.cases))
                for row, detail in enumerate(snapshot.metadata["cases"]):
                    labels = ", ".join(
                        l["name"] for m in detail["segmentations"] for l in m["labels"]
                    )
                    for col, value in enumerate(
                        (
                            detail["case_name"],
                            ", ".join(i["channel_id"] for i in detail["inputs"]),
                            labels,
                            detail["target_completeness"].replace("_", " ").capitalize(),
                            detail.get("geometry_readiness", "Not recorded"),
                        )
                    ):
                        self.table.setItem(row, col, QTableWidgetItem(value))
            self._displayed_dataset = dataset
        self.show_case(max(0, self.table.currentRow()))

    def show_case(self, row, *_):
        if not self.details_button.isChecked():
            return
        if self.dataset is None or not 0 <= row < len(self.dataset.snapshot.cases):
            return
        case = self.dataset.snapshot.cases[row]
        detail = self.dataset.snapshot.metadata["cases"][row]
        checkpoint, sources = self.dataset.locations[row]
        record = dict(
            case=case.to_dict(),
            metadata=thaw_json(detail),
            portable_dataset=str(self.dataset.path),
            content_sha256=self.dataset.snapshot.content_sha256,
            package_schema_version=self.dataset.package_schema_version,
            portable_checkpoint=str(checkpoint),
            portable_sources={k: str(p) for k, p in sources},
            manifest_sha256=self.dataset.manifest_sha256,
            experiment_document=None
            if self.document is None
            else str(self.document.path),
            selected_experiment=None
            if self.state.selected_experiment is None
            else self.state.selected_experiment.to_dict(),
        )
        self.details.setPlainText(json.dumps(record, ensure_ascii=False, indent=2))

    def verify_dataset(self):
        dataset = self.dataset
        if dataset is None:
            return
        try:
            run_batch_task(
                self,
                "Verifying Dataset…",
                lambda cancel: verify_portable_dataset(dataset, cancel),
                title="AI Experiment",
            )
            self.state.record_verification(dataset, succeeded=True)
        except Exception as error:
            recorded = self.state.record_verification(dataset, succeeded=False)
            if recorded:
                QMessageBox.warning(self, "Dataset verification", str(error))
        self.refresh_from_state()
        self.state_changed.emit()


class ExperimentsView(QWidget):
    """Lifecycle presentation over the same Dataset controller and ExperimentState."""

    state_changed = Signal()

    def __init__(self, controller, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.state = controller.state
        self.input_summary = QLabel()
        self.note = QLabel(
            "Select an existing experiment to continue, or create a new experiment."
        )
        self.note.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(self.input_summary)
        layout.addWidget(self.note)
        self.table = controller.experiments_table
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            (
                "Experiment",
                "Task / Model",
                "Status",
                "Partition",
                "Preprocessing",
                "Run",
            )
        )
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self.table.setColumnWidth(0, 180)
        self.table.setColumnWidth(1, 250)
        layout.addWidget(self.table, 1)
        layout.addLayout(controller.actions)
        layout.addWidget(controller.save_button)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        layout.addWidget(self.details_button)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.hide()
        layout.addWidget(self.details)
        self.details_button.toggled.connect(self.details.setVisible)
        self.details_button.toggled.connect(self.show_details)
        set_button_icon(self.details_button, "info")
        self._status_cache = {}

    def refresh_from_state(self):
        from piriview.ai.experiments.setup import (
            effective_plan,
            partition_status,
            preprocessing_status,
            registered_model,
        )
        from piriview.ai.training_models import effective_task

        self.input_summary.setText(
            "No Dataset imported"
            if self.state.dataset is None
            else f"Dataset: {self.state.dataset.snapshot.metadata.get('name', 'Dataset')} · {len(self.state.experiments)} experiments"
        )
        snapshot = (
            None
            if self.controller.execution is None
            else self.controller.execution.snapshot()
        )
        version = None
        try:
            version = getattr(
                self.controller.execution.engine_status(self.state.pipeline),
                "version",
                None,
            )
        except (ValueError, AttributeError):
            pass
        keys = set()
        with QSignalBlocker(self.table):
            for row, entry in enumerate(self.state.experiments):
                config = entry.configuration
                task = effective_task(config)
                summary = (
                    "Task not defined"
                    if task is None
                    else ", ".join(v.name for v in task.selected("input"))
                    + " → "
                    + ", ".join(v.name for v in task.selected("target"))
                )
                try:
                    model = registered_model(self.controller.execution.engines, config)
                    if model:
                        summary += " · " + model.name
                except (AttributeError, ValueError):
                    pass
                try:
                    plan = effective_plan(config)
                    partition = partition_status(config)
                    if partition == "Ready":
                        partition += " · " + plan.summary
                except ValueError:
                    partition = "Needs attention"
                key = (
                    id(config),
                    version,
                    None if snapshot is None else snapshot.state,
                )
                keys.add(key)
                if key not in self._status_cache:
                    self._status_cache[key] = preprocessing_status(
                        self.controller.execution, config
                    )
                prep = self._status_cache[key].state
                run = (
                    "—"
                    if entry.experiment_id != self.state.selected_experiment_id
                    or snapshot is None
                    or snapshot.state == "idle"
                    else snapshot.state.title()
                )
                for col, value in enumerate(
                    (summary, entry.status, partition, prep, run), 1
                ):
                    self.table.setItem(row, col, QTableWidgetItem(value))
        self._status_cache = {k: v for k, v in self._status_cache.items() if k in keys}
        self.show_details()

    def show_details(self, *_):
        if not self.details_button.isChecked():
            return
        self.details.setPlainText(
            json.dumps(
                None
                if self.state.selected_experiment is None
                else self.state.selected_experiment.to_dict(),
                indent=2,
            )
        )


class AIExperimentDialog(QDialog):
    """One workspace; each view observes the same ExperimentState.

    Signals refresh sibling views after commits. Navigation refreshes from the owner
    without configuring or executing any stage. The default session lifetime and
    explicitly injected external-owner support remain unchanged.
    """

    def __init__(
        self,
        parent=None,
        *,
        state=None,
        runtime_service=None,
        execution_service=None,
        open_engines=None,
        model_registry=None,
        open_models=None,
    ):
        super().__init__(parent)
        self.state = state if state is not None else ExperimentState()
        if execution_service is None and runtime_service is not None:
            from piriview.ai.training.service import TrainingExecutionService

            execution_service = TrainingExecutionService(runtime_service)
        self.execution_service = execution_service
        self.open_engines = open_engines
        if execution_service is not None and hasattr(
            execution_service, "ensure_engine_diagnostics"
        ):
            try:
                execution_service.ensure_engine_diagnostics()
            except Exception:
                pass  # Engine status/action supplies setup guidance; opening Dataset stays available.
        self._owns_execution = (
            execution_service is not None and runtime_service is not None
        )
        self.setWindowTitle("AI Experiment")
        self.resize(1000, 720)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setAccessibleName("AI Experiment stages")
        self.engines_button = QPushButton("AI Engines…")
        self.engines_button.clicked.connect(self.show_engines)
        set_button_icon(self.engines_button, "ai")
        layout.addWidget(self.engines_button)
        layout.addWidget(self.tabs)
        self.dataset_view = DatasetView(self.state, execution=self.execution_service)
        self.experiments_view = ExperimentsView(self.dataset_view)
        self.preprocessing_view = PreprocessingView(self.state, self.execution_service)
        self.training_setup_view = TrainingSetupView(
            self.state, execution=self.execution_service
        )
        self.augmentation_view = AugmentationView(self.state, self.execution_service)
        self.dataset_view.before_switch = self.confirm_settings
        self.preprocessing_view.before_configure = (
            self.confirm_settings
        )
        self.training_setup_view.open_engines = self.show_engines
        self.run_view = RunView(
            self.state,
            self.execution_service,
            setup=self.training_setup_view,
            augmentation=self.augmentation_view,
            disk_saved=lambda: not self.dataset_view.save_error,
        )
        from piriview.ai.experiments.results import ExperimentResultsService
        from piriview.ui.ai_experiment_results import ResultsView, ModelCandidateView
        self.results_service = ExperimentResultsService(self.execution_service, model_registry)
        self.results_view = ResultsView(self.state, self.results_service)
        self.candidate_view = ModelCandidateView(self.state, self.results_service, open_models=open_models)
        self.results_view.open_log = self.show_fold_log
        self.results_view.open_postprocessing = self.show_postprocessing
        self.candidate_view.postprocessing_changed.connect(self.results_view.refresh_from_state)
        self.stage_views = (
            ("Dataset", self.dataset_view),
            ("Experiments", self.experiments_view),
            ("Preprocessing", self.preprocessing_view),
            ("Training Setup", self.training_setup_view),
            ("Augmentation", self.augmentation_view),
            ("Run", self.run_view),
            ("Results", self.results_view),
            ("Models", self.candidate_view),
        )
        for name, view in self.stage_views:
            self.tabs.addTab(view, name)
            view.state_changed.connect(self.configuration_changed)
        self.augmentation_view.draft_changed.connect(self.run_view.refresh_from_state)
        self.tabs.currentChanged.connect(self.poll_execution)
        self._execution_timer = QTimer(self)
        self._execution_timer.setInterval(500)
        self._execution_timer.timeout.connect(self.poll_execution)
        self._execution_timer.start()
        self.refresh_from_state()

    @property
    def dataset(self):
        return self.state.dataset

    def refresh_from_state(self, *_):
        """Explicit lifecycle refresh, including fresh external artifact checks."""
        self._observed_state = self.presentation_state()
        # Retain the compared objects to avoid identity reuse between polls.
        self._observed_contracts = (self.state.configuration, self.state.experiments)
        inspection = None
        for _, view in self.stage_views:
            if view is self.candidate_view:
                view.refresh_from_state(inspection=inspection)
            elif view is self.results_view:
                inspection = view.refresh_from_state()
            else:
                view.refresh_from_state()

    def presentation_state(self):
        # Identity comparisons are sufficient for the frozen committed contracts;
        # never serialize a dataset or inspect files just to decide to repaint.
        execution = self.execution_service
        return (
            id(self.state.configuration), id(self.state.experiments),
            self.state.selected_experiment_id, self.state.verification,
            None if execution is None else execution.snapshot(),
            None if execution is None else getattr(execution, "runtime_activity", lambda: None)(),
            bool(execution and getattr(execution, "busy", lambda: False)()),
        )

    def poll_execution(self, *_):
        current = self.presentation_state()
        if current != self._observed_state:
            self.refresh_from_state()
        elif current[-1] and self.tabs.currentWidget() is self.run_view:
            self.run_view.refresh_progress()

    def configuration_changed(self):
        self.dataset_view.save_changes()
        self.refresh_from_state()

    def load_dataset(self, path):
        self.dataset_view.load_dataset(path)

    def verify_dataset(self):
        self.dataset_view.verify_dataset()

    # Preserve the small TRAIN-00B/C inspection API while moving its widgets into
    # Dataset. These accessors forward existing views; none stores domain copies.
    @property
    def table(self):
        return self.dataset_view.table

    @property
    def identity(self):
        return self.dataset_view.identity

    @property
    def details(self):
        return self.dataset_view.details

    @property
    def status(self):
        return self.dataset_view.status

    @property
    def verify_button(self):
        return self.dataset_view.verify_button

    def show_engines(self):
        if self.open_engines is not None:
            self.open_engines()
        elif self.execution_service is not None and hasattr(
            self.execution_service, "engines"
        ):
            from piriview.ui.ai_engines import AIEnginesDialog

            dialog = AIEnginesDialog(self.execution_service.engines, self)
            dialog.exec()
            dialog.deleteLater()
        self.refresh_from_state()

    def show_fold_log(self, fold):
        self.tabs.setCurrentWidget(self.run_view)
        with QSignalBlocker(self.run_view.fold_table):
            self.run_view.fold_table.selectRow(fold)
        self.run_view.select_fold_log()

    def show_postprocessing(self):
        self.tabs.setCurrentWidget(self.candidate_view)
        self.candidate_view.configure_postprocessing()

    def confirm_settings(self):
        return self.training_setup_view.confirm_discard() and self.augmentation_view.confirm_discard()

    def _confirm_close(self):
        if not self.confirm_settings():
            return False
        if self.dataset_view.save_error:
            QMessageBox.warning(
                self,
                "Unsaved experiment",
                "Configuration was not saved. Retry Save experiments before closing: "
                + self.dataset_view.save_error,
            )
            return False
        execution = self.execution_service
        if execution is None or not hasattr(execution, "busy"):
            return True
        if execution.busy():
            answer = QMessageBox.question(
                self,
                "Active AI job",
                "An AI job is active. Terminate it and close? Partial files will be preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        try:
            from piriview.ui.background import run_import_task

            run_import_task(
                self,
                "Confirming AI process-tree termination…",
                execution.stop_active,
                title="Stop TRAIN",
            )
        except Exception as error:
            QMessageBox.warning(self, "TRAIN shutdown", str(error))
            return False
        return True

    def done(self, result):
        if self._confirm_close():
            self._execution_timer.stop()
            super().done(result)

    def closeEvent(self, event):
        if not self._confirm_close():
            event.ignore()
            return
        self._execution_timer.stop()
        event.accept()
        # QDialog.closeEvent invokes reject/done; avoid a second confirmation.
        QDialog.done(self, QDialog.DialogCode.Rejected)
