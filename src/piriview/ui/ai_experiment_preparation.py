"""Discovered task selectors and explicit reproducible fold planning."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from piriview.ai.contracts.task import TaskAssignment, TaskSignature, discover_variables
from piriview.ai.contracts.folds import PartitionStrategy, generate_fold_plan
from piriview.ai.experiments.preparation import validate_preparation
from piriview.ai.experiments.state import ExperimentState
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon


class PreparationEditor(QWidget):
    """An edit draft. Apply commits one immutable active-experiment configuration."""

    def _selected_text_model(self, config):
        """Read provider capability once per task refresh, never on hover or idle."""
        execution = getattr(self.owner, "execution_service", None)
        if execution is not None and config.pipeline is not None:
            try:
                from piriview.ai.training.pipeline import read_single_model_pipeline
                selected_id = read_single_model_pipeline(config.pipeline)[2].model_id
                if selected_id:
                    models = execution.engines.training_models(
                        dataset=config.dataset, pipeline=config.pipeline)
                    return next((m for m in models if m.model_id == selected_id), None)
            except (AttributeError, ValueError):
                pass  # An unconfigured task offers storage roles only.
        return None

    @staticmethod
    def _text_roles(variable, model):
        """Expose model roles only when the selected provider declares Text support."""
        roles = []
        if model is not None:
            for role, rules in (("input", model.capability.inputs),
                                ("target", model.capability.targets)):
                if any(rule.accepts(variable) for rule in rules):
                    roles.append(role)
        return (*roles, "report", "ignore")

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self._source = None
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.note = QLabel(
            "Define inputs and targets, then generate the Training/Validation plan."
        )
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(("Variable", "Type", "Role"))
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.setAccessibleName("Discovered experiment inputs and targets")
        self.table.setMinimumHeight(150)
        layout.addWidget(self.table)
        self.partition = QLabel()
        self.partition.setWordWrap(True)
        layout.addWidget(self.partition)
        self.method = QComboBox()
        for label, strategy in (
            ("Automatic K-fold cross-validation", PartitionStrategy.KFOLD),
            ("Single Training/Validation split", PartitionStrategy.SINGLE_SPLIT),
            ("Custom / Manual", PartitionStrategy.CUSTOM),
        ):
            self.method.addItem(label, strategy)
        self.method.setAccessibleName("Partition method")
        layout.addWidget(self.method)
        self.advanced_button = QPushButton("Advanced")
        self.advanced_button.setCheckable(True)
        layout.addWidget(self.advanced_button)
        self.advanced = QWidget()
        form = QFormLayout(self.advanced)
        self.advanced.hide()
        self.advanced_button.toggled.connect(self.advanced.setVisible)
        self.k = QSpinBox()
        self.k.setRange(0, 20)
        self.k.setSpecialValueText("Automatic (recommended)")
        self.k.setToolTip(
            "K-fold: 0 adapts to independent groups; choose 2–20. Custom: choose a partition count."
        )
        form.addRow("K / custom partition count", self.k)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        self.seed.setValue(42)
        form.addRow("Partition seed", self.seed)
        self.fraction = QDoubleSpinBox()
        self.fraction.setRange(0.05, 0.95)
        self.fraction.setSingleStep(0.05)
        self.fraction.setValue(0.2)
        form.addRow("Single-split validation fraction", self.fraction)
        grouping_note = QLabel(
            "Group and Stratify roles use recorded case fields. Patient IDs are also kept together."
        )
        grouping_note.setWordWrap(True)
        form.addRow(grouping_note)
        layout.addWidget(self.advanced)
        self.apply_button = QPushButton("Apply task and generate partition")
        self.apply_button.clicked.connect(self.apply)
        layout.addWidget(self.apply_button)
        set_button_icon(self.advanced_button, "preferences")
        set_button_icon(self.apply_button, "check")
        self.method.currentIndexChanged.connect(self.method_changed)
        self.method_changed()

    def method_changed(self):
        strategy = PartitionStrategy(self.method.currentData())
        self.k.setEnabled(strategy is not PartitionStrategy.SINGLE_SPLIT)
        self.fraction.setEnabled(strategy is not PartitionStrategy.KFOLD)
        if strategy is PartitionStrategy.SINGLE_SPLIT:
            self.k.setValue(1)
        elif strategy is PartitionStrategy.KFOLD and self.k.value() == 1:
            self.k.setValue(0)
        elif strategy is PartitionStrategy.CUSTOM and not self.k.value():
            self.k.setValue(1)

    def refresh_from_state(self):
        state = self.owner.state
        entry = state.selected_experiment
        self.setVisible(entry is not None)
        source = (
            id(state.dataset),
            id(state.configuration),
            state.selected_experiment_id,
        )
        if source == self._source:
            return
        self._source = source
        self.rows = []
        self.table.setRowCount(0)
        if entry is None:
            return
        config = state.configuration
        task = config.task
        selected = (
            {}
            if task is None
            else {a.variable.variable_id: a.role for a in task.assignments}
        )
        variables = discover_variables(state.dataset.snapshot)
        if task is None and config.preparation is not None:
            selected.update(
                {"image:" + n: "input" for n in config.preparation.recipe.channels}
            )
            selected.update(
                {
                    "segmentation:" + n: "target"
                    for n in config.preparation.recipe.labels
                }
            )
        elif task is None:
            first_image = next((v for v in variables if v.kind == "image"), None)
            first_target = next(
                (v for v in variables if v.kind == "segmentation"), None
            )
            if first_image:
                selected[first_image.variable_id] = "input"
            if first_target:
                selected[first_target.variable_id] = "target"
        self.table.setRowCount(len(variables))
        text_model = (self._selected_text_model(config) if any(
            v.kind == "case_field" and v.value_type == "text" for v in variables) else None)
        for i, v in enumerate(variables):
            for col, text in ((0, v.name), (1, "Case field — " + v.value_type.title()
                    if v.kind == "case_field" else v.kind.replace("_", " ").title())):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i, col, item)
            role = QComboBox()
            options = (
                self._text_roles(v, text_model) if v.kind == "case_field" and v.value_type == "text"
                else ("input", "target", "stratify", "group", "report", "ignore")
                if v.kind == "case_field"
                else ("input", "target", "ignore")
            )
            for value in options:
                role.addItem(
                    "Report only" if value == "report" else value.title(), value
                )
            choice = role.findData(selected.get(v.variable_id, "ignore"))
            role.setCurrentIndex(choice if choice >= 0 else role.findData("ignore"))
            role.setAccessibleName(v.name + " role")
            self.table.setCellWidget(i, 2, role)
            self.rows.append((v, role))
        plan = config.fold_plan or (
            None if config.preparation is None else config.preparation.fold_plan
        )
        self.partition.setText(
            "Validation: Automatic · Training + Validation only"
            if plan is None
            else "✓ Partition generated · " + plan.summary
        )
        self.k.setValue(0 if plan is None else len(plan.folds))
        self.seed.setValue(42 if plan is None else plan.seed)
        self.fraction.setValue(0.2 if plan is None else plan.validation_fraction)
        with QSignalBlocker(self.method):
            self.method.setCurrentIndex(self.method.findData(
                PartitionStrategy.KFOLD if plan is None else plan.strategy
            ))
        self.method_changed()

    def task(self):
        return TaskSignature(
            tuple(TaskAssignment(v, role.currentData()) for v, role in self.rows)
        )

    def apply(self):
        try:
            task = self.task()
            count, seed, fraction = self.k.value(), self.seed.value(), self.fraction.value()
            if not self.owner.before_configure():
                return
            state = self.owner.state
            dataset = state.dataset
            reviewed_config = state.configuration
            reviewed_id = state.selected_experiment_id
            group = task.selected("group")
            stratify = task.selected("stratify")
            if group and group[0].value_type == "text":
                raise ValueError("Text case fields cannot group partitions; use a categorical field")
            if stratify and stratify[0].value_type not in ("categorical", "boolean"):
                raise ValueError(
                    "Stratify requires a categorical or boolean case field"
                )
            grouping = "" if not group else group[0].variable_id.removeprefix("field:")
            stratification = (
                "" if not stratify else stratify[0].variable_id.removeprefix("field:")
            )
            old = state.configuration.fold_plan
            strategy = PartitionStrategy(self.method.currentData())
            if strategy is PartitionStrategy.SINGLE_SPLIT:
                count = 1
            same = old is not None and (
                old.strategy,
                len(old.folds),
                old.seed,
                old.validation_fraction,
                old.grouping_field,
                old.stratification_field,
            ) == (
                strategy,
                count,
                seed,
                fraction,
                grouping,
                stratification,
            )
            plan = (
                old
                if same
                else generate_fold_plan(
                    dataset.snapshot,
                    k=count or None,
                    seed=seed,
                    validation_fraction=fraction,
                    grouping_field=grouping,
                    stratification_field=stratification,
                    strategy=strategy,
                )
            )
            candidate = ExperimentState()
            candidate.restore_experiments(
                dataset, state.experiments, state.selected_experiment_id
            )
            candidate.configure_task(task, plan)
            preparation = candidate.configuration.preparation
            if preparation is not None:
                run_batch_task(
                    self,
                    "Checking selected inputs, targets and partitions…",
                    lambda cancel: validate_preparation(dataset, preparation, cancel),
                    title="AI Experiment",
                )
            if (
                dataset is not state.dataset
                or reviewed_config is not state.configuration
                or reviewed_id != state.selected_experiment_id
            ):
                raise ValueError("Experiment changed during task review; apply again")
            state.commit_configuration(candidate.configuration)
            self.owner.refresh_from_state()
            self.owner.state_changed.emit()
        except Exception as error:
            QMessageBox.warning(self, "Experiment task", str(error))
