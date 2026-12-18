"""Registry-backed AI Model Manager and compact workflow palette (AI-03/04)."""

from __future__ import annotations

from pathlib import Path
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from piriview.ai.contracts import ModelPackage
from piriview.ai.presentation import AIRegistryPresenter, ModelCard
from piriview.ai.registry import LocalModelRegistry, RegistryError
from piriview.ai.workflows import (
    LocalWorkflowRegistry,
    SelectedInput,
    WorkflowEntry,
    WorkflowError,
)
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon


class AIModelPalette(QWidget):
    """Routine segmentation entry with expandable model maintenance and component tests."""

    registry_changed = Signal()

    def __init__(
        self,
        registry: LocalModelRegistry | None,
        profile_id: str,
        parent=None,
        *,
        workflow_registry: LocalWorkflowRegistry | None = None,
        runtime_service=None,
        imaging=None,
        controller=None,
    ):
        super().__init__(parent)
        self.registry = registry
        self.runtime_service = runtime_service
        self.imaging = imaging
        self.controller = controller
        self.workflow_registry = (
            workflow_registry
            if workflow_registry is not None or registry is None
            else LocalWorkflowRegistry(registry.root.parent, registry)
        )
        self.presenter = (
            None
            if registry is None
            else AIRegistryPresenter(registry, profile_id, self.workflow_registry)
        )
        self._segmentation_choice = None
        self._segmentation_device = "cpu"
        self._input_context = SelectedInput("No image selected.", None, None)
        self._unsubscribe = None
        self._unsubscribe_workflows = None
        self._build()
        self.registry_changed.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        if registry is not None:
            self._unsubscribe = registry.subscribe(
                lambda _change: self.registry_changed.emit()
            )
        if self.workflow_registry is not None:
            self._unsubscribe_workflows = self.workflow_registry.subscribe(
                lambda _change: self.registry_changed.emit()
            )
        self.destroyed.connect(self.shutdown)
        self.refresh()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        title_row = QHBoxLayout()
        title = QLabel("AI Segmentation")
        title.setStyleSheet("font-weight: 600")
        title_row.addWidget(title)
        title_row.addStretch(1)
        self.manage_button = QPushButton("Manage…")
        set_button_icon(self.manage_button, "preferences")
        self.manage_button.setAccessibleName("Open AI Model Manager")
        self.manage_button.setToolTip(
            "Import, inspect and manage local AI model packages"
        )
        self.manage_button.clicked.connect(self.open_manager)
        title_row.addWidget(self.manage_button)
        layout.addLayout(title_row)
        outer = layout
        self.advanced = QWidget()
        layout = QVBoxLayout(self.advanced)
        layout.setContentsMargins(0, 0, 0, 0)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter models")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Filter AI models")
        self.search.textChanged.connect(self.refresh)
        filters.addWidget(self.search, 1)
        self.version_filter = QComboBox()
        self.version_filter.setAccessibleName("AI model version filter")
        self.version_filter.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.version_filter)
        layout.addLayout(filters)

        self.empty_label = QLabel()
        self.empty_label.setWordWrap(True)
        self.empty_label.setProperty("muted", True)
        layout.addWidget(self.empty_label)
        self.models = QListWidget()
        self.models.setObjectName("aiModelList")
        self.models.setAccessibleName("Imported AI models")
        self.models.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.models.currentItemChanged.connect(self._selection_changed)
        layout.addWidget(self.models)

        self.workflow_selector = QComboBox()
        self.workflow_selector.setAccessibleName("Configured AI workflow revision")
        self.workflow_selector.setToolTip(
            "Select an immutable validated workflow revision for the current model"
        )
        self.workflow_selector.currentIndexChanged.connect(self._workflow_changed)
        layout.addWidget(self.workflow_selector)

        status_form = QFormLayout()
        self.status_labels = {}
        for key, title in (
            ("installation", "Installation"),
            ("integrity", "Integrity"),
            ("runtime", "Runtime"),
            ("compatibility", "Input compatibility"),
            ("evidence", "Evidence"),
        ):
            label = QLabel("—")
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.status_labels[key] = label
            status_form.addRow(title + ":", label)
        layout.addLayout(status_form)

        self.pipeline = QTreeWidget()
        self.pipeline.setHeaderLabels(("Pipeline stage", "Declared ports"))
        self.pipeline.setRootIsDecorated(True)
        self.pipeline.setAccessibleName("Declared AI model pipeline stages")
        self.pipeline.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.pipeline.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.pipeline)

        self.default_button = QPushButton("Set as profile default")
        set_button_icon(self.default_button, "check")
        self.default_button.clicked.connect(self._set_default)
        layout.addWidget(self.default_button)
        self.prepare_button = QPushButton("Check model preparation…")
        set_button_icon(self.prepare_button, "check")
        self.prepare_button.setAccessibleName("Check selected AI model preparation")
        self.prepare_button.setToolTip(
            "Read and verify the selected package's declared artifacts and metadata. "
            "Does not load model weights, run Python diagnostics or enable inference."
        )
        self.prepare_button.clicked.connect(self.check_preparation)
        layout.addWidget(self.prepare_button)
        self.predict_button = QPushButton("Test individual component…")
        set_button_icon(self.predict_button, "check")
        self.predict_button.setAccessibleName("Test single-component reference prediction")
        self.predict_button.setToolTip("Predict an original CT volume or explicitly selected 2D slice; inspect a temporary result without adding segmentation.")
        self.predict_button.setEnabled(self.runtime_service is not None and self.imaging is not None)
        self.predict_button.clicked.connect(self.test_prediction)
        layout.addWidget(self.predict_button)
        self.run_button = QPushButton("AI Segmentation…")
        set_button_icon(self.run_button, "ai")
        self.run_button.setEnabled(False)
        self.run_button.setAccessibleName('Open AI Segmentation')
        self.run_button.setToolTip('Review the pinned workflow, original CT and exact model files before execution.')
        self.run_button.clicked.connect(self.run_workflow)
        outer.addWidget(self.run_button)
        layout = outer
        self.summary = QLabel('Run a saved workflow or standalone model, then review and accept its results.')
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.summary)
        self.advanced_toggle = QPushButton('Advanced / Model tools')
        set_button_icon(self.advanced_toggle, 'preferences')
        self.advanced_toggle.setAccessibleName('Expand advanced AI model tools')
        self.advanced_toggle.setToolTip('Model versions, workflow configuration, preparation reports and individual component tests')
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(self.advanced.setVisible)
        layout.addWidget(self.advanced_toggle)
        layout.addWidget(self.advanced)
        self.advanced.hide()
        layout.addStretch(1)

    def set_input_context(self, selected: str | SelectedInput) -> None:
        if self.presenter is not None:
            self._input_context = (
                selected
                if isinstance(selected, SelectedInput)
                else SelectedInput(str(selected or "No image selected."), None, None)
            )
            self.presenter.set_input_context(self._input_context)
            self._selection_changed(self.models.currentItem())

    def refresh(self) -> None:
        selected = self._selected_id()
        self.version_filter.blockSignals(True)
        current_version = self.version_filter.currentData()
        self.version_filter.clear()
        self.version_filter.addItem("All versions", None)
        if self.presenter is not None:
            for version in self.presenter.versions():
                self.version_filter.addItem("v" + version, version)
        index = self.version_filter.findData(current_version)
        self.version_filter.setCurrentIndex(max(0, index))
        self.version_filter.blockSignals(False)

        self.models.clear()
        if self.presenter is None:
            self.empty_label.setText(
                "The local AI registry is unavailable. Restart PiriView or inspect its configuration."
            )
            self.manage_button.setEnabled(False)
            self._show_card(None)
            return
        cards = self.presenter.cards(
            search=self.search.text(), version=self.version_filter.currentData()
        )
        self.empty_label.setText(
            "No imported models. Open Manage to import a local model folder."
            if not cards
            else ""
        )
        self.empty_label.setVisible(not cards)
        for card in cards:
            marker = (
                "Default"
                if card.is_default
                else "Enabled"
                if card.enabled
                else card.installation
            )
            item = QListWidgetItem(f"{card.display_name}  ·  v{card.version}\n{marker}")
            item.setData(Qt.ItemDataRole.UserRole, card.install_id)
            item.setToolTip(card.unavailable_reason)
            self.models.addItem(item)
            if card.install_id == selected:
                self.models.setCurrentItem(item)
        if self.models.currentItem() is None and self.models.count():
            self.models.setCurrentRow(0)
        if not cards:
            self._show_card(None)

    def open_manager(self) -> None:
        if self.registry is None:
            return
        dialog = AIModelManagerDialog(
            self.registry,
            self.presenter.profile_id,
            self.window(),
            workflow_registry=self.workflow_registry,
            runtime_service=self.runtime_service,
        )
        dialog.exec()
        dialog.deleteLater()
        self.refresh()

    def _selected_id(self) -> str | None:
        item = self.models.currentItem()
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def _selection_changed(self, item, _previous=None) -> None:
        if item is None or self.presenter is None:
            self._show_card(None)
            return
        try:
            self._show_card(self.presenter.card(item.data(Qt.ItemDataRole.UserRole)))
        except RegistryError:
            self.refresh()

    def _show_card(self, card: ModelCard | None) -> None:
        self.pipeline.clear()
        previous_workflow = self.workflow_selector.currentData()
        self.workflow_selector.blockSignals(True)
        self.workflow_selector.clear()
        if card is None:
            self.run_button.setEnabled(self.registry is not None and self.runtime_service is not None and self.imaging is not None and self.controller is not None)
            for label in self.status_labels.values():
                label.setText("—")
            self.default_button.setEnabled(False)
            self.workflow_selector.addItem("No workflow selected", None)
            self.workflow_selector.setEnabled(False)
            self.workflow_selector.blockSignals(False)
            return
        workflows = (
            ()
            if self.workflow_registry is None
            else self.workflow_registry.entries_for_package(card.package_id)
        )
        if not workflows:
            self.workflow_selector.addItem("No configured workflow", None)
            self.workflow_selector.setEnabled(False)
        else:
            for workflow in workflows:
                self.workflow_selector.addItem(
                    f"{workflow.display_name} · revision {workflow.revision}",
                    (workflow.workflow_id, workflow.revision),
                )
            # QVariant.findData does not reliably compare Python tuple payloads.
            # Keep the reviewed revision across viewer/context refreshes.
            selected = next((i for i, item in enumerate(workflows)
                             if (item.workflow_id, item.revision) == previous_workflow),
                            max(range(len(workflows)), key=lambda i: workflows[i].revision))
            self.workflow_selector.setCurrentIndex(selected)
            self.workflow_selector.setEnabled(True)
        self.workflow_selector.blockSignals(False)
        for key in self.status_labels:
            self.status_labels[key].setText(getattr(card, key))
        for component in card.components:
            root = QTreeWidgetItem((component.task, component.component_id))
            root.addChild(QTreeWidgetItem(("Inputs", component.inputs)))
            root.addChild(QTreeWidgetItem(("Outputs", component.outputs)))
            root.addChild(QTreeWidgetItem(("Adapter", component.adapter)))
            root.addChild(QTreeWidgetItem(("Artifacts", component.artifacts)))
            root.addChild(QTreeWidgetItem(("Capabilities", component.capabilities)))
            root.setExpanded(True)
            self.pipeline.addTopLevelItem(root)
        self.default_button.setText(
            "Profile default" if card.is_default else "Set as profile default"
        )
        self.default_button.setEnabled(card.enabled and not card.is_default)
        self.run_button.setToolTip("Review configured workflow and every pinned model before running.")
        self._workflow_changed()

    def _workflow_changed(self, *_args) -> None:
        if _args:
            self._segmentation_choice = None
        reference = self.workflow_selector.currentData()
        self.run_button.setEnabled(self.registry is not None and self.runtime_service is not None
                                   and self.imaging is not None and self.controller is not None)
        self.run_button.setToolTip('AI runtime is unavailable. Restart PiriView and check AI setup.' if self.runtime_service is None else 'Select an original CT and saved model or workflow. Preparation checks run automatically.')
        if reference is None or self.workflow_registry is None:
            return
        try:
            result = self.workflow_registry.compatibility(
                reference[0], reference[1], self._input_context
            )
        except WorkflowError as error:
            self.status_labels["compatibility"].setText(
                f"Unavailable — {error}"
            )
            return
        self.status_labels["compatibility"].setText(result.message)

    def _set_default(self) -> None:
        install_id = self._selected_id()
        if install_id is None or self.presenter is None:
            return
        try:
            entry = self.registry.get_entry(install_id)
            self.registry.set_default(self.presenter.profile_id, entry.install_id)
        except RegistryError as error:
            QMessageBox.warning(self, "Cannot set AI default", str(error))

    def run_workflow(self):
        if self.controller is None or self.registry is None or self.runtime_service is None or self.imaging is None:
            return
        from piriview.ui.ai_prediction import AIPredictionDialog
        try:
            cell_id = self.controller.active_cell_id()
            context = self.controller.navigation.context(cell_id) if cell_id is not None else None
            source_id = self.imaging.reference_id(str((context or {}).get('dataset_id', '')))
            dialog = AIPredictionDialog(self.runtime_service, self.registry, self._selected_id(), self.imaging, self,
                controller=self.controller, workflow_registry=self.workflow_registry,
                workflow_reference=self.workflow_selector.currentData(), guided=True,
                initial_source_id=source_id, initial_device=self._segmentation_device,
                initial_choice=self._segmentation_choice)
            dialog.exec()
            self._segmentation_choice = dialog.selected_choice()
            self._segmentation_device = dialog.device.currentData()
            if self._segmentation_choice is not None:
                self.summary.setText(self._segmentation_choice.title + '\nSelect the next CT and open AI Segmentation to run again.')
            dialog.deleteLater()
        except (OSError, ValueError, RegistryError, WorkflowError) as error:
            QMessageBox.warning(self, 'Cannot open AI Segmentation', str(error))

    def test_prediction(self):
        install_id = self._selected_id()
        if install_id is None or self.registry is None or self.runtime_service is None or self.imaging is None:
            QMessageBox.information(self, "Test prediction", "Select an imported model and open an original CT source first.")
            return
        from piriview.ui.ai_prediction import AIPredictionDialog
        try:
            dialog = AIPredictionDialog(self.runtime_service, self.registry, install_id, self.imaging, self, controller=self.controller)
            dialog.exec()
        except (OSError, ValueError, RegistryError) as error:
            QMessageBox.warning(self, "Cannot open prediction", str(error))

    def check_preparation(self) -> None:
        install_id = self._selected_id()
        if install_id is None or self.registry is None:
            QMessageBox.information(self, "Model preparation", "Select an imported model first.")
            return
        from piriview.ai.execution.preflight import inspect_package
        try:
            report = run_import_task(
                self, "Verifying declared model artifacts and reading metadata…",
                lambda: inspect_package(self.registry, install_id), title="Model preparation",
            )
        except (OSError, ValueError, RegistryError) as error:
            QMessageBox.warning(self, "Model preparation unavailable", str(error))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Model preparation — not inference qualification")
        dialog.resize(760, 560)
        layout = QVBoxLayout(dialog)
        details = QPlainTextEdit(report.summary())
        details.setReadOnly(True)
        details.setAccessibleName("Model preparation findings and remaining execution gates")
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def shutdown(self, *_args) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._unsubscribe_workflows is not None:
            self._unsubscribe_workflows()
            self._unsubscribe_workflows = None

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)


class AIModelManagerDialog(QDialog):
    """Inspect and manage local packages without exposing execution controls."""

    registry_changed = Signal()

    def __init__(
        self,
        registry: LocalModelRegistry,
        profile_id: str,
        parent=None,
        *,
        workflow_registry: LocalWorkflowRegistry | None = None,
        runtime_service=None,
    ):
        super().__init__(parent)
        self.registry = registry
        self.runtime_service = runtime_service
        self.workflow_registry = workflow_registry or LocalWorkflowRegistry(
            registry.root.parent, registry
        )
        self.presenter = AIRegistryPresenter(
            registry, profile_id, self.workflow_registry
        )
        self._unsubscribe = registry.subscribe(
            lambda _change: self.registry_changed.emit()
        )
        self._unsubscribe_workflows = self.workflow_registry.subscribe(
            lambda _change: self.registry_changed.emit()
        )
        self.setWindowTitle("AI Models")
        self.resize(960, 720)
        self._build()
        self.registry_changed.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        self.refresh()

    def _build(self) -> None:
        layout = QVBoxLayout(self)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, ID, version or task")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        self.search.setAccessibleName("Search imported AI models")
        filters.addWidget(self.search, 1)
        self.state_filter = QComboBox()
        self.state_filter.setAccessibleName("AI model state filter")
        for title, value in (
            ("All states", "all"),
            ("Enabled", "enabled"),
            ("Drafts", "drafts"),
            ("Needs attention", "attention"),
        ):
            self.state_filter.addItem(title, value)
        self.state_filter.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.state_filter)
        self.version_filter = QComboBox()
        self.version_filter.setAccessibleName("AI model version filter")
        self.version_filter.currentIndexChanged.connect(self.refresh)
        filters.addWidget(self.version_filter)
        layout.addLayout(filters)

        self.table = QTableWidget(0, 8)
        self.table.setObjectName("aiModelTable")
        self.table.setAccessibleName("Imported AI model packages")
        self.table.setHorizontalHeaderLabels(
            ("Model", "Version", "Installation", "Integrity", "Runtime", "Default", "Engine", "Task / I/O")
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for column in range(1, 6):
            self.table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        self.table.itemSelectionChanged.connect(self._selection_changed)
        layout.addWidget(self.table, 2)

        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Selected AI model details")
        self.technical_details = QPlainTextEdit()
        self.technical_details.setReadOnly(True)
        self.technical_details.setAccessibleName("AI Model Technical Details")
        self.raw_registry = QPlainTextEdit()
        self.raw_registry.setReadOnly(True)
        self.raw_registry.setAccessibleName("Raw registry data")
        self.registry_tabs = QTabWidget()
        self.registry_tabs.setAccessibleName("AI Model registry and Details")
        self.registry_tabs.addTab(self.details, "Registry")
        self.registry_tabs.addTab(self.technical_details, "Technical Details")
        self.registry_tabs.addTab(self.raw_registry, "Raw registry data")
        layout.addWidget(self.registry_tabs, 1)

        workflow_group = QGroupBox("Configured workflows")
        workflow_layout = QVBoxLayout(workflow_group)
        self.workflow_table = QTableWidget(0, 4)
        self.workflow_table.setAccessibleName("Configured immutable AI workflows")
        self.workflow_table.setHorizontalHeaderLabels(
            ("Workflow", "Revision", "Parent", "Pinned packages")
        )
        self.workflow_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.workflow_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.workflow_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.workflow_table.verticalHeader().setVisible(False)
        self.workflow_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for column in range(1, 4):
            self.workflow_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        self.workflow_table.itemSelectionChanged.connect(
            self._workflow_selection_changed
        )
        workflow_layout.addWidget(self.workflow_table)
        self.workflow_details = QPlainTextEdit()
        self.workflow_details.setReadOnly(True)
        self.workflow_details.setMaximumHeight(130)
        self.workflow_details.setAccessibleName("Selected AI workflow details")
        workflow_layout.addWidget(self.workflow_details)
        workflow_actions = QHBoxLayout()
        self.import_workflow_button = QPushButton("Import workflow JSON…")
        self.import_workflow_button.clicked.connect(self.import_workflow)
        workflow_actions.addWidget(self.import_workflow_button)
        self.configure_workflow_button = QPushButton("Duplicate / configure…")
        self.configure_workflow_button.clicked.connect(self.configure_workflow)
        workflow_actions.addWidget(self.configure_workflow_button)
        self.export_workflow_button = QPushButton("Export workflow JSON…")
        self.export_workflow_button.clicked.connect(self.export_workflow)
        workflow_actions.addWidget(self.export_workflow_button)
        workflow_actions.addStretch(1)
        workflow_layout.addLayout(workflow_actions)
        layout.addWidget(workflow_group, 1)

        builder_actions = QHBoxLayout()
        for title, icon, tip, callback in (
            ("New package…", "open", "Build a portable package from a form and explicit technical JSON", lambda: self.build_package(False)),
            ("Build new version…", "save", "Edit a selected model card without changing installed versions", lambda: self.build_package(True)),
            ("Create single-stage workflow…", "check", "Generate explicit wiring for a one-component package; multistage requires reviewed JSON", self.create_workflow),
            ("Check AI setup…", "check", "Check the selected AI engine and show simple readiness guidance; no model runs", self.runtime_diagnostics),
        ):
            button = QPushButton(title)
            set_button_icon(button, icon)
            button.setToolTip(tip)
            button.setAccessibleName(title.rstrip("…"))
            button.clicked.connect(callback)
            builder_actions.addWidget(button)
        layout.addLayout(builder_actions)
        self.test_model_button = QPushButton("Test model loading…")
        set_button_icon(self.test_model_button, "check")
        self.test_model_button.setAccessibleName("Test model loading")
        self.test_model_button.setToolTip("Review and explicitly trust a stage, then test CPU or CUDA loading with synthetic input")
        self.test_model_button.clicked.connect(self.test_model_loading)
        layout.addWidget(self.test_model_button)

        actions = QHBoxLayout()
        self.import_button = QPushButton("&Import folder…")
        self.import_button.setShortcut("Ctrl+I")
        set_button_icon(self.import_button, "open")
        self.import_button.clicked.connect(self.import_folder)
        actions.addWidget(self.import_button)
        self.verify_button = QPushButton("&Verify")
        self.verify_button.setShortcut("F5")
        set_button_icon(self.verify_button, "check")
        self.verify_button.clicked.connect(self.verify_selected)
        actions.addWidget(self.verify_button)
        self.enable_button = QPushButton("Disable")
        set_button_icon(self.enable_button, "check")
        self.enable_button.setToolTip("Enable or disable the selected verified model")
        self.enable_button.clicked.connect(self.toggle_selected)
        actions.addWidget(self.enable_button)
        self.default_button = QPushButton("Set &default")
        set_button_icon(self.default_button, "check")
        self.default_button.setToolTip(
            "Use this version as the default for the current profile"
        )
        self.default_button.clicked.connect(self.set_default_selected)
        actions.addWidget(self.default_button)
        self.remove_button = QPushButton("&Remove…")
        set_button_icon(self.remove_button, "remove")
        self.remove_button.clicked.connect(self.remove_selected)
        actions.addWidget(self.remove_button)
        actions.addStretch(1)
        close = QPushButton("Close")
        set_button_icon(close, "close")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        layout.addLayout(actions)

    def build_package(self, selected: bool = True) -> None:
        from piriview.ui.ai_builder import ModelPackageBuilderDialog
        install_id = self._selected_id() if selected else None
        if selected and install_id is None:
            QMessageBox.warning(self, "Select a package", "Select the installed model whose card you want to derive.")
            return
        try:
            dialog = ModelPackageBuilderDialog(self.registry, self, install_id=install_id)
            dialog.exec()
            dialog.deleteLater()
        except RegistryError as error:
            QMessageBox.warning(self, "Package unavailable", str(error))

    def create_workflow(self) -> None:
        from piriview.ai.builder import single_component_workflow
        from piriview.ai.contracts import ContractError
        install_id = self._selected_id()
        if install_id is None:
            return
        try:
            record = self.registry.load_record(install_id)
            if len(record.components) != 1:
                raise RegistryError("builder_multistage", "This package has multiple components. Use Import workflow JSON with explicitly reviewed stages and connections.")
            workflow_id, accepted = QInputDialog.getText(self, "Create workflow", "New workflow ID (lowercase letters, digits, dots, underscores or hyphens):")
            if not accepted:
                return
            workflow = single_component_workflow(record, workflow_id=workflow_id.strip(), display_name=record.display_name)
            self.workflow_registry.register(workflow)
            self.refresh()
        except (RegistryError, WorkflowError, ContractError) as error:
            QMessageBox.warning(self, "Cannot create workflow", str(error))

    def test_model_loading(self) -> None:
        from piriview.ui.ai_qualification import AIModelQualificationDialog
        install_id = self._selected_id()
        if install_id is None or self.runtime_service is None:
            QMessageBox.warning(self, "Model test unavailable", "Select a model and ensure this session owns the AI runtime. Close another PiriView instance if necessary.")
            return
        try:
            dialog = AIModelQualificationDialog(self.runtime_service, self.registry, install_id, self)
            dialog.exec()
            dialog.deleteLater()
        except (RegistryError, ValueError, OSError) as error:
            QMessageBox.warning(self, "Model unavailable", str(error))

    def runtime_diagnostics(self) -> None:
        from piriview.ui.ai_engines import AIEnginesDialog
        from piriview.ai.engine import create_engine_registry
        if self.runtime_service is None:
            QMessageBox.warning(self, "Runtime unavailable", "This application session could not acquire the AI runtime owner. Close another PiriView instance or restart the application.")
            return
        dialog = AIEnginesDialog(create_engine_registry(self.runtime_service), self)
        dialog.exec()
        dialog.deleteLater()

    def refresh(self) -> None:
        selected = self._selected_id()
        self.version_filter.blockSignals(True)
        version = self.version_filter.currentData()
        self.version_filter.clear()
        self.version_filter.addItem("All versions", None)
        for item in self.presenter.versions():
            self.version_filter.addItem("v" + item, item)
        self.version_filter.setCurrentIndex(
            max(0, self.version_filter.findData(version))
        )
        self.version_filter.blockSignals(False)
        cards = self.presenter.cards(
            search=self.search.text(),
            state_filter=self.state_filter.currentData(),
            version=self.version_filter.currentData(),
        )
        self.table.setRowCount(len(cards))
        selected_row = -1
        for row, card in enumerate(cards):
            values = (
                card.display_name,
                card.version,
                card.installation,
                card.integrity,
                card.runtime,
                "Yes" if card.is_default else "",
                card.engine,
                card.task_summary,
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, card.install_id)
                self.table.setItem(row, column, cell)
            if card.install_id == selected:
                selected_row = row
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        elif cards:
            self.table.selectRow(0)
        else:
            self._show_details(None)
        self._refresh_workflows()

    def import_folder(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "Select AI model folder")
        if not selected:
            return
        try:
            folder = Path(selected)
            manifest = folder / "model.json"
            if not manifest.exists() and not manifest.is_symlink():
                from piriview.ai.external_nnunet import candidate_paths, prepare_external
                from .external_nnunet import ExternalModelDialog, ExternalRegistryDialog
                from .background import run_batch_task
                paths = run_import_task(self, "Looking for nnU-Net results…", lambda: candidate_paths(folder))
                dialog = ExternalModelDialog(paths, self)
                try:
                    if dialog.exec() != QDialog.DialogCode.Accepted:
                        return
                    selected_result, choices = dialog.result, dialog.selection()
                finally:
                    dialog.deleteLater()

                def prepare(cancel):
                    candidate = prepare_external(self.registry, selected_result, choices, cancel.is_set)
                    return candidate, candidate.technical_metadata()

                candidate, metadata = run_batch_task(self, "Verifying selected artifacts…", prepare,
                                                     title="Prepare registry draft")
                editor = ExternalRegistryDialog(self.registry, candidate, metadata, self)
                try:
                    if editor.exec() != QDialog.DialogCode.Accepted or editor.entry is None:
                        return
                    entry = editor.entry
                finally:
                    editor.deleteLater()
                self.refresh()
                for row in range(self.table.rowCount()):
                    if self.table.item(row, 0).data(Qt.ItemDataRole.UserRole) == entry.install_id:
                        self.table.selectRow(row)
                        break
                return
            inspection = run_import_task(
                self,
                "Inspecting model.json and declared artifacts…",
                lambda: self.registry.inspect_import(Path(selected)),
                title="Inspect AI model",
            )
            preview = _inspection_text(inspection)
            if not inspection.cataloguable:
                _show_import_preview(
                    self, "Model cannot be imported", preview, confirm=False
                )
                return
            approved = _show_import_preview(
                self,
                "Import AI model",
                preview
                + "\n\nImport a managed local copy? No model code or weights will run.",
                confirm=True,
            )
            if not approved:
                return
            run_import_task(
                self,
                "Copying and verifying selected model artifacts…",
                lambda: self.registry.install(Path(selected)),
                title="Import AI model",
            )
        except (OSError, RegistryError, ValueError) as error:
            QMessageBox.warning(self, "AI model import failed", str(error))

    def import_workflow(self) -> None:
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "Select AI workflow JSON",
            "",
            "JSON files (*.json);;All files (*)",
        )
        if not selected:
            return
        try:
            entry = self.workflow_registry.import_file(Path(selected))
        except WorkflowError as error:
            QMessageBox.warning(self, "Workflow cannot be imported", str(error))
            return
        self.refresh()
        self._select_workflow(entry)

    def configure_workflow(self) -> None:
        reference = self._selected_workflow_ref()
        if reference is None:
            return
        try:
            workflow = self.workflow_registry.load(*reference)
        except WorkflowError as error:
            QMessageBox.warning(self, "Workflow unavailable", str(error))
            return
        options = run_import_task(self, 'Reading installed model versions…',
                                  lambda: self.workflow_registry.replacement_options(workflow))
        dialog = WorkflowConfigureDialog(workflow, self, replacement_options=options)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            name, parameters, replacements = dialog.display_name(), dialog.parameter_values(), dialog.component_replacements()
            entry = run_import_task(self, 'Checking workflow model versions…', lambda: self.workflow_registry.duplicate(
                workflow.workflow_id,
                workflow.revision,
                display_name=name,
                parameter_values=parameters,
                component_replacements=replacements,
            ))
        except WorkflowError as error:
            QMessageBox.warning(self, "Workflow configuration is invalid", str(error))
            return
        self.refresh()
        self._select_workflow(entry)

    def export_workflow(self) -> None:
        reference = self._selected_workflow_ref()
        if reference is None:
            return
        selected, _filter = QFileDialog.getSaveFileName(
            self,
            "Export AI workflow JSON",
            f"{reference[0]}.revision-{reference[1]}.json",
            "JSON files (*.json);;All files (*)",
        )
        if not selected:
            return
        destination = Path(selected)
        overwrite = False
        if destination.exists():
            answer = QMessageBox.question(
                self,
                "Replace workflow export?",
                f"Replace {destination.name}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            overwrite = True
        try:
            self.workflow_registry.export_file(
                *reference, destination, overwrite=overwrite
            )
        except WorkflowError as error:
            QMessageBox.warning(self, "Workflow export failed", str(error))

    def verify_selected(self) -> None:
        self._apply("AI model verification failed", self.registry.verify_integrity)

    def toggle_selected(self) -> None:
        install_id = self._selected_id()
        if install_id is None:
            return
        try:
            entry = self.registry.get_entry(install_id)
            self.registry.set_enabled(install_id, not entry.enabled)
        except RegistryError as error:
            QMessageBox.warning(self, "Cannot change AI model state", str(error))

    def set_default_selected(self) -> None:
        self._apply(
            "Cannot set AI default",
            lambda install_id: self.registry.set_default(
                self.presenter.profile_id, install_id
            ),
        )

    def remove_selected(self) -> None:
        install_id = self._selected_id()
        if install_id is None:
            return
        card = self.presenter.card(install_id)
        answer = QMessageBox.question(
            self,
            "Remove managed AI model",
            f"Move {card.display_name} v{card.version} to recoverable registry trash?\n\n"
            "The original imported folder, studies and outputs will not be changed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._apply("Cannot remove AI model", self.registry.remove)

    def _apply(self, title: str, operation) -> None:
        install_id = self._selected_id()
        if install_id is None:
            return
        try:
            operation(install_id)
        except RegistryError as error:
            QMessageBox.warning(self, title, str(error))

    def _selected_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0 or self.table.item(row, 0) is None:
            return None
        return self.table.item(row, 0).data(Qt.ItemDataRole.UserRole)

    def _selection_changed(self) -> None:
        install_id = self._selected_id()
        self._show_details(
            None if install_id is None else self.presenter.card(install_id)
        )

    def _refresh_workflows(self) -> None:
        selected = self._selected_workflow_ref()
        entries = self.workflow_registry.list_entries()
        self.workflow_table.setRowCount(len(entries))
        selected_row = -1
        for row, entry in enumerate(entries):
            values = (
                entry.display_name,
                str(entry.revision),
                "—" if entry.parent_revision is None else str(entry.parent_revision),
                ", ".join(entry.package_versions),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setData(
                        Qt.ItemDataRole.UserRole,
                        (entry.workflow_id, entry.revision),
                    )
                self.workflow_table.setItem(row, column, cell)
            if selected == (entry.workflow_id, entry.revision):
                selected_row = row
        if selected_row >= 0:
            self.workflow_table.selectRow(selected_row)
        elif entries:
            self.workflow_table.selectRow(0)
        else:
            self._show_workflow_details(None)

    def _selected_workflow_ref(self) -> tuple[str, int] | None:
        row = self.workflow_table.currentRow()
        if row < 0 or self.workflow_table.item(row, 0) is None:
            return None
        value = self.workflow_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        return None if value is None else (str(value[0]), int(value[1]))

    def _workflow_selection_changed(self) -> None:
        reference = self._selected_workflow_ref()
        if reference is None:
            self._show_workflow_details(None)
            return
        try:
            self._show_workflow_details(self.workflow_registry.load(*reference))
        except WorkflowError as error:
            self.workflow_details.setPlainText(str(error))

    def _show_workflow_details(self, workflow) -> None:
        selected = workflow is not None
        self.configure_workflow_button.setEnabled(selected)
        self.export_workflow_button.setEnabled(selected)
        if workflow is None:
            self.workflow_details.setPlainText(
                "No configured workflows. Import a schema-2 workflow JSON after its exact model package version is installed."
            )
            return
        pins = sorted({
            f"{node.component.package_id}@{node.component.model_version} "
            f"[{node.component.component_id}; {node.component.package_sha256}]"
            for node in workflow.nodes if node.component is not None
        })
        parameters = [
            f"{name}: {spec.value!r} ({spec.parameter_type})"
            for name, spec in workflow.parameters.items()
        ]
        self.workflow_details.setPlainText("\n".join((
            f"Workflow: {workflow.display_name}",
            f"ID / revision: {workflow.workflow_id} / {workflow.revision}",
            f"Parent revision: {workflow.parent_revision or 'none'}",
            "Exact component pins:",
            *(f"  {item}" for item in pins),
            "Parameters:",
            *(f"  {item}" for item in parameters),
            "This revision is configuration data only. Verify the runtime and model before execution.",
        )))

    def _select_workflow(self, entry: WorkflowEntry) -> None:
        for row in range(self.workflow_table.rowCount()):
            item = self.workflow_table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == (
                entry.workflow_id,
                entry.revision,
            ):
                self.workflow_table.selectRow(row)
                return

    def _show_details(self, card: ModelCard | None) -> None:
        selected = card is not None
        self.verify_button.setEnabled(selected)
        self.remove_button.setEnabled(selected)
        self.enable_button.setEnabled(selected and (card.enabled or card.can_enable))
        self.default_button.setEnabled(
            selected and card.can_default and not card.is_default
        )
        if card is None:
            self.details.setPlainText("No model matches the current filters.")
            self.technical_details.clear()
            self.raw_registry.clear()
            return
        pipeline = (
            "\n".join(
                f"  {index}. {item.task} [{item.component_id}]\n"
                f"     Inputs: {item.inputs}\n"
                f"     Outputs: {item.outputs}\n"
                f"     Adapter: {item.adapter}\n"
                f"     Artifacts: {item.artifacts}\n"
                f"     Capabilities: {item.capabilities}"
                for index, item in enumerate(card.components, 1)
            )
            or "  Package record unavailable"
        )
        requirement_text = ""
        postprocessing_text = "Postprocessing: None / not configured"
        ports_text = "\n".join(f"Inputs: {item.inputs}\nOutputs: {item.outputs}" for item in card.components)
        self.technical_details.clear()
        self.raw_registry.clear()
        try:
            record = self.registry.load_record(card.install_id)
            from piriview.ai.postprocessing import PostprocessingRecipe, recipe_summary
            postprocessing_text = "Model-bound postprocessing:\n" + "\n".join(
                c.component_id + ": " + recipe_summary(c.postprocessing or PostprocessingRecipe(), c.outputs)
                for c in record.components)
            metadata = record.registry_metadata if isinstance(record, ModelPackage) else None
            from piriview.ai.registry_presentation import registry_text, readable_rows, io_rows
            from piriview.ai.contracts.common import thaw_json
            self.raw_registry.setPlainText(json.dumps(record.to_dict(), ensure_ascii=False, indent=2))
            ports_text = "\n".join(io_rows(dict(typed_io=[dict(inputs=[p.to_dict() for p in c.inputs],
                outputs=[p.to_dict() for p in c.outputs]) for c in record.components],
                task=record.extensions.get("org.piriview.model", {}).get("task"))))
            self.technical_details.setPlainText(
                (registry_text(metadata.details, technical=True) + "\n\n" if metadata else "") +
                "\n".join(readable_rows({k: v for k, v in thaw_json(record.extensions).items()
                                        if k != "org.piriview.model"}, technical=True)) +
                "\n\n" + card.technical_details + "\n" + pipeline)
            if metadata is not None:
                status = "Not checked (AI runtime owner unavailable)"
                name = metadata.details["engine"].get("display_name", metadata.engine_id)
                if self.runtime_service is not None:
                    from piriview.ai.engine import create_engine_registry
                    try:
                        engine = create_engine_registry(self.runtime_service).get(metadata.engine_id)
                        name = engine.descriptor.display_name
                        status = engine.status().state.replace("_", " ").capitalize()
                    except ValueError:
                        status = "Not installed"
                requirement_text = (f"Required engine: {name} ({metadata.engine_id})\nStatus: {status}\n"
                                    "Configure or install through AI → AI Engines.\n")
        except (ValueError, OSError):
            pass  # Existing integrity diagnostics below remain authoritative.
        self.details.setPlainText(
            "\n".join(
                (
                    requirement_text + card.details,
                    "",
                    f"Installation: {card.installation}",
                    f"Integrity: {card.integrity}",
                    f"Runtime: {card.runtime}",
                    f"Input compatibility: {card.compatibility}",
                    f"Evidence: {card.evidence}",
                    "",
                    "Declared inputs and final outputs:",
                    ports_text,
                    postprocessing_text,
                    "\n".join(f"Adapter: {item.adapter}" for item in card.components),
                    "",
                    "Why Run is unavailable:",
                    card.unavailable_reason,
                )
            )
        )
        self.enable_button.setText("Disable" if card.enabled else "Enable")
        self.default_button.setEnabled(card.can_default and not card.is_default)

    def done(self, result: int) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._unsubscribe_workflows is not None:
            self._unsubscribe_workflows()
            self._unsubscribe_workflows = None
        super().done(result)


class WorkflowConfigureDialog(QDialog):
    """Typed form that creates a child revision; it never edits stored JSON."""

    def __init__(self, workflow, parent=None, *, replacement_options=None):
        super().__init__(parent)
        self.setWindowTitle("Duplicate and configure AI workflow")
        self.resize(740, 480)
        layout = QVBoxLayout(self)
        note = QLabel(
            f"Create a new child revision from immutable revision {workflow.revision}."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        form = QFormLayout(body)
        scroll.setWidget(body)
        self.name_edit = QLineEdit(workflow.display_name)
        self.name_edit.setMaxLength(512)
        form.addRow("Display name:", self.name_edit)
        self.editors = {}
        for name, spec in workflow.parameters.items():
            editor = _parameter_editor(spec)
            editor.setAccessibleName(f"Workflow parameter {name}")
            self.editors[name] = (editor, spec)
            form.addRow(name.replace("_", " ").title() + ":", editor)
        self.model_editors = {}
        for node in workflow.nodes:
            if node.component is None:
                continue
            editor = QComboBox()
            original = node.component.to_dict()
            editor.addItem(f'Keep v{node.component.model_version} — {(node.component.package_sha256 or "unresolved")[:12]}', original)
            for ref in (replacement_options or {}).get(node.node_id, ()):
                editor.addItem(f'Use v{ref["model_version"]} — {ref["package_sha256"][:12]}', ref)
            editor.setAccessibleName(f'Model package version for stage {node.node_id}')
            editor.currentIndexChanged.connect(lambda _=None, e=editor: e.setToolTip(json.dumps(e.currentData(), indent=2)))
            editor.setToolTip(json.dumps(original, indent=2))
            self.model_editors[node.node_id] = editor
            form.addRow(f'{node.node_id}: {node.component.component_id}\n{node.component.package_id}', editor)
        layout.addWidget(scroll, 1)
        warning = QLabel(
            "Changing anatomy or acquisition assumptions may be scientifically invalid. "
            "Choose repaired model versions explicitly for each affected stage. Saving checks their preparation "
            "and creates a new revision; the original workflow and model files are preserved. "
            "Selected model limitations and execution review still apply."
        )
        warning.setWordWrap(True)
        warning.setProperty("muted", True)
        layout.addWidget(warning)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept_if_valid)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def display_name(self) -> str:
        return self.name_edit.text().strip()

    def component_replacements(self) -> dict:
        return {node: editor.currentData() for node, editor in self.model_editors.items()
                if editor.currentIndex() > 0}

    def parameter_values(self) -> dict[str, object]:
        result = {}
        for name, (editor, spec) in self.editors.items():
            if spec.parameter_type == "enum":
                result[name] = editor.currentData()
            elif spec.parameter_type == "integer":
                result[name] = editor.value()
            elif spec.parameter_type == "number":
                result[name] = editor.value()
            elif spec.parameter_type == "boolean":
                result[name] = editor.isChecked()
            else:
                result[name] = editor.text()
        return result

    def _accept_if_valid(self) -> None:
        if not self.display_name():
            QMessageBox.warning(self, "Workflow name required", "Enter a display name.")
            return
        self.accept()


def _parameter_editor(spec):
    if spec.parameter_type == "enum":
        editor = QComboBox()
        for value in spec.choices:
            editor.addItem(str(value), value)
        editor.setCurrentIndex(max(0, editor.findData(spec.value)))
        return editor
    if spec.parameter_type == "integer":
        editor = QSpinBox()
        editor.setRange(
            int(spec.minimum if spec.minimum is not None else -2_147_483_647),
            int(spec.maximum if spec.maximum is not None else 2_147_483_647),
        )
        editor.setValue(int(spec.value))
        return editor
    if spec.parameter_type == "number":
        editor = QDoubleSpinBox()
        editor.setDecimals(6)
        editor.setRange(
            float(spec.minimum if spec.minimum is not None else -1e12),
            float(spec.maximum if spec.maximum is not None else 1e12),
        )
        editor.setValue(float(spec.value))
        return editor
    if spec.parameter_type == "boolean":
        editor = QCheckBox()
        editor.setChecked(bool(spec.value))
        return editor
    editor = QLineEdit(str(spec.value))
    editor.setMaxLength(4096)
    return editor


def _show_import_preview(parent, title: str, text: str, *, confirm: bool) -> bool:
    """Show long diagnostics in a resizable, readable dialog."""

    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(720, 500)
    layout = QVBoxLayout(dialog)
    browser = QTextBrowser()
    browser.setPlainText(text)
    browser.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
    browser.setAccessibleName("AI import diagnostics")
    layout.addWidget(browser)
    buttons = QDialogButtonBox(
        (
            QDialogButtonBox.StandardButton.Yes
            | QDialogButtonBox.StandardButton.Cancel
        )
        if confirm
        else QDialogButtonBox.StandardButton.Ok
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog.exec() == QDialog.DialogCode.Accepted


def _inspection_text(inspection) -> str:
    name = (
        inspection.record.display_name
        if inspection.record is not None
        else "Unknown model"
    )
    version = inspection.model_version or "unknown"
    lines = [
        f"Model: {name}",
        f"Version: {version}",
        f"Selected artifacts: {len(inspection.artifacts)}",
        f"Required managed space: {_human_bytes(inspection.required_bytes)}",
    ]
    if inspection.ignored_top_level_entries:
        lines.append("Ignored: " + ", ".join(inspection.ignored_top_level_entries))
    if inspection.warnings:
        lines.append("Warnings:")
        lines.extend(f"- {item.message}" for item in inspection.warnings)
    if inspection.problems:
        lines.append("Blocking problems:")
        lines.extend(f"- {item.message}" for item in inspection.problems)
    return "\n".join(lines)


def _human_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{value} B"
