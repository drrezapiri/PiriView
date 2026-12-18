"""Strategy-aware partition drafts over the existing exact saved FoldPlan."""

from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from piriview.ai.contracts.folds import PartitionStrategy, generate_fold_plan
from piriview.ai.contracts.task import discover_variables
from piriview.ai.experiments.preparation import validate_preparation
from piriview.ai.experiments.setup import (
    effective_plan,
    manual_plan,
    partition_status,
    partition_warnings,
)
from piriview.ai.experiments.state import ExperimentState
from piriview.ai.training_models import effective_task
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon


class PartitionDialog(QDialog):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.configuration = owner.state.configuration
        self.plan = effective_plan(self.configuration)
        self.setWindowTitle("Partition Definition")
        self.resize(850, 540)
        layout = QVBoxLayout(self)
        method_row = QHBoxLayout()
        method_row.addWidget(QLabel("Partition method"))
        self.method = QComboBox()
        for label, strategy in (
            ("K-fold cross-validation", PartitionStrategy.KFOLD),
            ("Single Training/Validation split", PartitionStrategy.SINGLE_SPLIT),
            ("Custom / Manual", PartitionStrategy.CUSTOM),
        ):
            self.method.addItem(label, strategy)
        self.method.setAccessibleName("Partition method")
        method_row.addWidget(self.method, 1)
        layout.addLayout(method_row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.advanced_button = QPushButton("Advanced")
        self.advanced_button.setCheckable(True)
        set_button_icon(self.advanced_button, "preferences")
        layout.addWidget(self.advanced_button)
        self.advanced = QWidget()
        self.advanced.hide()
        form = QFormLayout(self.advanced)
        self.k = QSpinBox()
        self.k.setRange(0, 20)
        self.k.setSpecialValueText("Automatic (recommended)")
        form.addRow("K / custom partition count", self.k)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2**31 - 1)
        form.addRow("Partition seed", self.seed)
        self.fraction = QDoubleSpinBox()
        self.fraction.setRange(0.05, 0.95)
        self.fraction.setSingleStep(0.05)
        form.addRow("Validation fraction (single/custom)", self.fraction)
        self.grouping, self.stratification = QComboBox(), QComboBox()
        for combo in (self.grouping, self.stratification):
            combo.addItem("None", "")
        for v in discover_variables(owner.state.dataset.snapshot):
            if v.kind == "case_field":
                self.grouping.addItem(v.name, v.variable_id.removeprefix("field:"))
                if v.value_type in {"categorical", "boolean"}:
                    self.stratification.addItem(
                        v.name, v.variable_id.removeprefix("field:")
                    )
        form.addRow("Grouping (patient identity always protected)", self.grouping)
        form.addRow("Stratification", self.stratification)
        layout.addWidget(self.advanced)
        self.advanced_button.toggled.connect(self.advanced.setVisible)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.edit = QPushButton("Edit assignments")
        self.edit.setCheckable(True)
        self.save = QPushButton("Save partition")
        self.automatic = QPushButton("Generate automatically")
        self.close_button = QPushButton("Close")
        for b in (self.edit, self.save, self.automatic, self.close_button):
            row.addWidget(b)
        self.edit.toggled.connect(self.toggle_edit)
        self.save.clicked.connect(self.save_partition)
        self.automatic.clicked.connect(self.regenerate)
        self.close_button.clicked.connect(self.accept)
        for button, icon in (
            (self.edit, "edit"),
            (self.save, "check"),
            (self.automatic, "reset"),
            (self.close_button, "close"),
        ):
            set_button_icon(button, icon)
        self.fill()
        self.method.currentIndexChanged.connect(self.method_changed)

    def method_changed(self):
        strategy = PartitionStrategy(self.method.currentData())
        self.k.setEnabled(strategy is not PartitionStrategy.SINGLE_SPLIT)
        self.fraction.setEnabled(strategy is not PartitionStrategy.KFOLD)
        if strategy is PartitionStrategy.SINGLE_SPLIT:
            self.k.setValue(1)
        elif strategy is PartitionStrategy.KFOLD and self.k.value() == 1:
            self.k.setValue(0)
        elif strategy is PartitionStrategy.CUSTOM and not self.k.value():
            self.k.setValue(len(self.plan.folds) if self.plan is not None else 1)
        if self.plan is None:
            return
        # Method selection is a draft. Keep assignments for Custom; never regenerate
        # or throw away edits merely because the method dropdown changed.
        if strategy is PartitionStrategy.CUSTOM:
            self.plan = replace(self.plan, strategy=strategy)
            for i in range(self.tabs.count()):
                self.tabs.setTabText(i, self.plan.partition_label(i))
            self.summary.setText(
                "Custom draft: current assignments retained. Edit or Save partition."
            )
            self.toggle_edit(True)
            self.edit.setChecked(True)
        elif strategy is self.plan.strategy:
            self.summary.setText(
                self.plan.summary + " · Edit or generate automatically"
            )
        else:
            self.summary.setText(
                "Method changed. Generate automatically to review a new plan before saving."
            )
            self.save.setEnabled(False)

    def fill(self):
        if self.plan is None:
            self.summary.setText("Partition: Not generated. Apply the task first.")
            self.edit.setEnabled(False)
            self.save.setEnabled(False)
            self.automatic.setEnabled(False)
            return
        warnings = partition_warnings(self.owner.state.dataset.snapshot, self.plan)
        self.summary.setText(
            "Partition: "
            + partition_status(self.configuration)
            + " · "
            + self.plan.summary
            + (" · Manual" if self.plan.manual else " · Automatic")
            + ("\n" + "\n".join(warnings) if warnings else "")
        )
        snapshot = self.owner.state.dataset.snapshot
        self.legacy_held_out = set(
            self.plan.folds[0].training + self.plan.folds[0].validation
        ) != {c.case_id for c in snapshot.cases}
        if self.legacy_held_out:
            self.summary.setText(
                self.summary.text()
                + "\nLegacy held-out cases remain excluded; apply the task on a clone to define a new plan."
            )
        self.edit.setEnabled(not self.legacy_held_out)
        self.automatic.setEnabled(not self.legacy_held_out)
        self.method.setEnabled(not self.legacy_held_out)
        with QSignalBlocker(self.method):
            self.method.setCurrentIndex(self.method.findData(self.plan.strategy))
        self.k.setValue(len(self.plan.folds))
        self.k.setEnabled(self.plan.strategy is not PartitionStrategy.SINGLE_SPLIT)
        self.seed.setValue(self.plan.seed)
        self.fraction.setValue(self.plan.validation_fraction)
        self.fraction.setEnabled(self.plan.strategy is not PartitionStrategy.KFOLD)
        self.grouping.setCurrentIndex(self.grouping.findData(self.plan.grouping_field))
        self.stratification.setCurrentIndex(
            self.stratification.findData(self.plan.stratification_field)
        )
        while self.tabs.count():
            self.tabs.widget(0).deleteLater()
            self.tabs.removeTab(0)
        self.tables, self.fold_rows = [], []
        # K-fold tabs coordinate rotation; custom tabs edit independent memberships.
        for index, fold in enumerate(self.plan.folds):
            table = QTableWidget(len(snapshot.cases), 2)
            table.setHorizontalHeaderLabels(("Case", "Assignment"))
            table.horizontalHeader().setSectionResizeMode(
                QHeaderView.ResizeMode.Stretch
            )
            rows = []
            for row, (case, detail) in enumerate(
                zip(snapshot.cases, snapshot.metadata["cases"])
            ):
                item = QTableWidgetItem(detail["case_name"])
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, 0, item)
                combo = QComboBox()
                combo.addItem("Training", "train")
                combo.addItem("Validation", "validation")
                if case.case_id not in fold.training + fold.validation:
                    combo.addItem("Held out (legacy)", "excluded")
                    combo.setCurrentIndex(2)
                else:
                    combo.setCurrentIndex(1 if case.case_id in fold.validation else 0)
                table.setCellWidget(row, 1, combo)
                combo.currentIndexChanged.connect(
                    lambda _, f=index, c=case.case_id: self.assignment_changed(f, c)
                )
                rows.append((case.case_id, combo))
            self.tabs.addTab(table, self.plan.partition_label(index))
            self.tables.append(table)
            self.fold_rows.append(rows)
        self.table = self.tables[0]
        self.rows = self.fold_rows[0]
        self.toggle_edit(self.edit.isChecked())

    def assignment_changed(self, fold, case):
        if (
            len(self.fold_rows) < 2
            or PartitionStrategy(self.method.currentData())
            is not PartitionStrategy.KFOLD
        ):
            return
        combo = dict(self.fold_rows[fold])[case]
        if combo.currentData() == "validation":
            for index, rows in enumerate(self.fold_rows):
                if index != fold:
                    other = dict(rows)[case]
                    with QSignalBlocker(other):
                        other.setCurrentIndex(0)
        # Switching a Validation case to Training requires assigning another
        # validation fold before Save; the domain validation reports the gap.

    def toggle_edit(self, editing):
        for rows in getattr(self, "fold_rows", []):
            for _, combo in rows:
                combo.setEnabled(editing and not self.legacy_held_out)
        self.save.setEnabled(
            editing
            and self.plan is not None
            and not getattr(self, "legacy_held_out", False)
            and PartitionStrategy(self.method.currentData()) is self.plan.strategy
        )

    def commit(self, plan):
        state = self.owner.state
        if state.configuration is not self.configuration or (
            self.owner.execution is not None
            and getattr(self.owner.execution, "busy", lambda: False)()
        ):
            raise ValueError(
                "Experiment changed or an AI job is active; reopen partition review"
            )
        candidate = ExperimentState()
        if not self.owner.before_configure():
            return
        self.configuration = state.configuration
        candidate.restore_experiments(
            state.dataset, state.experiments, state.selected_experiment_id
        )
        candidate.configure_task(effective_task(self.configuration), plan)
        prep = candidate.configuration.preparation
        if prep is not None:
            run_batch_task(
                self,
                "Checking partition…",
                lambda cancel: validate_preparation(state.dataset, prep, cancel),
                title="Partition",
            )
        if state.configuration is not self.configuration:
            raise ValueError("Experiment changed during review; reopen partition")
        state.commit_configuration(candidate.configuration)
        self.configuration = state.configuration
        self.plan = plan
        self.owner.state_changed.emit()
        self.owner.refresh_from_state()
        self.fill()
        self.edit.setChecked(False)

    def save_partition(self):
        try:
            if PartitionStrategy(self.method.currentData()) is not self.plan.strategy:
                raise ValueError(
                    "Generate and review the selected method before saving"
                )
            assignments = tuple(
                {case: combo.currentData() for case, combo in rows}
                for rows in self.fold_rows
            )
            try:
                plan = manual_plan(
                    self.owner.state.dataset.snapshot, self.plan, assignments
                )
            except ValueError as error:
                if (
                    self.plan.strategy is not PartitionStrategy.KFOLD
                    or "K-fold validation" not in str(error)
                ):
                    raise
                if (
                    QMessageBox.question(
                        self,
                        "Convert to Custom / Manual?",
                        "These edits no longer form Standard K-fold: each case must be Validation exactly once. "
                        "Save them as Custom / Manual? Your assignments will be retained.",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    != QMessageBox.StandardButton.Yes
                ):
                    return
                plan = manual_plan(
                    self.owner.state.dataset.snapshot,
                    replace(self.plan, strategy=PartitionStrategy.CUSTOM),
                    assignments,
                )
            warnings = partition_warnings(self.owner.state.dataset.snapshot, plan)
            if warnings:
                QMessageBox.warning(self, "Stratification warning", "\n".join(warnings))
            self.commit(plan)
        except Exception as e:
            QMessageBox.warning(self, "Partition", str(e))

    def regenerate(self):
        try:
            if (
                self.edit.isChecked()
                and QMessageBox.question(
                    self,
                    "Generate partition",
                    "Replace the displayed assignment draft with an automatically generated plan?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                != QMessageBox.StandardButton.Yes
            ):
                return
            strategy = PartitionStrategy(self.method.currentData())
            self.commit(
                generate_fold_plan(
                    self.owner.state.dataset.snapshot,
                    k=1
                    if strategy is PartitionStrategy.SINGLE_SPLIT
                    else (self.k.value() or None),
                    seed=self.seed.value(),
                    validation_fraction=self.fraction.value(),
                    grouping_field=self.grouping.currentData(),
                    stratification_field=self.stratification.currentData(),
                    strategy=strategy,
                )
            )
        except Exception as e:
            QMessageBox.warning(self, "Partition", str(e))
