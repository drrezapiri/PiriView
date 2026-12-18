"""Thin Results and model-finalization views over experiment/registry services."""

import json

from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .complete_registry import CompleteRegistryForm, label
from piriview.ai.registry_presentation import registry_section
from piriview.ai.experiments.results import (
    REGISTRY_NAMESPACE, RegisteredModelReceiptError, SavedModelReceiptError,
)
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon
from piriview.ai.experiments.registry_sections import SECTIONS


class ResultsView(QWidget):
    state_changed = Signal()

    def __init__(self, state, service, parent=None):
        super().__init__(parent)
        self.state, self.service = state, service
        self.open_log = None
        self.open_postprocessing = None
        self._report = None
        layout = QVBoxLayout(self)
        self.summary = label()
        layout.addWidget(self.summary)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Experiment fold validation results")
        self.table.setHorizontalHeaderLabels(("Fold / Partition", "Status", "Foreground Dice", "Foreground IoU", "Model"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.currentCellChanged.connect(self.show_details)
        layout.addWidget(self.table, 1)
        self.postprocessing_status = label()
        layout.addWidget(self.postprocessing_status)
        self.comparison = QTableWidget(0, 4)
        self.comparison.setHorizontalHeaderLabels(("Validation", "Metric", "Raw (recomputed)", "Postprocessed"))
        self.comparison.setAccessibleName("Raw versus postprocessed validation metrics")
        self.comparison.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.comparison.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.comparison.setMaximumHeight(170)
        layout.addWidget(self.comparison)
        row = QHBoxLayout()
        self.log_button = QPushButton("View fold log")
        set_button_icon(self.log_button, "open")
        self.log_button.setToolTip("Open the selected fold's persistent log in Run")
        self.log_button.clicked.connect(self.show_log)
        row.addWidget(self.log_button)
        self.postprocessing_button = QPushButton("Configure postprocessing…")
        set_button_icon(self.postprocessing_button, "edit")
        self.postprocessing_button.setAccessibleName("Configure postprocessing in Models")
        self.postprocessing_button.setToolTip("Models owns the saved recipe; Results only displays its comparison")
        self.postprocessing_button.clicked.connect(lambda: self.open_postprocessing() if self.open_postprocessing else None)
        row.addWidget(self.postprocessing_button)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        set_button_icon(self.details_button, "info")
        row.addWidget(self.details_button)
        row.addStretch()
        layout.addLayout(row)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName("Fold metrics, artifacts and checkpoint details")
        self.details.hide()
        self.details_button.toggled.connect(self.details.setVisible)
        self.details_button.toggled.connect(self.show_details)
        layout.addWidget(self.details, 1)

    def refresh_from_state(self):
        try:
            context, report = self.service.inspect(self.state)
        except Exception as error:
            self.summary.setText(str(error))
            self.table.setRowCount(0)
            self.refresh_comparison({})
            self.postprocessing_button.setEnabled(False)
            self._report = None
            return
        if report == self._report:
            return context, report
        selected = self.table.currentRow()
        self._report = report
        lines = [f"{report['completed']} / {report['planned']} folds completed", report["coverage"]]
        for name, metric in report["aggregate"].items():
            lines.append(f"Mean {name}: {metric['mean']:.4f} · SD: {metric['sd']:.4f} · {metric['count']} fold(s)")
        if report["aggregate"]:
            lines.append("Equal fold weighting; population SD. Only available Completed-fold metrics are included.")
        else:
            lines.append("Validation metrics are not available yet.")
        self.summary.setText("\n".join(lines))
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(report["folds"]))
            for row, record in enumerate(report["folds"]):
                values = (context.plan.partition_label(record["fold"]), record["state"].title(),
                          *(f"{record['metrics'][m]:.4f}" if m in record["metrics"] else "—" for m in ("Dice", "IoU")),
                          "Available" if record["model_available"] else "Unavailable")
                for column, value in enumerate(values):
                    self.table.setItem(row, column, QTableWidgetItem(value))
            if report["folds"]:
                self.table.selectRow(max(0, min(selected, len(report["folds"]) - 1)))
        self.log_button.setEnabled(bool(report["folds"]))
        self.postprocessing_button.setEnabled(context is not None)
        self.refresh_comparison(report.get("postprocessing", {}))
        self.show_details()
        return context, report

    def refresh_comparison(self, processing):
        evaluation = processing.get("evaluation")
        self.postprocessing_status.setText("Postprocessing: " + processing.get("status", "None")
            + ("\nSame native per-fold predictions/references; not an independent ensemble evaluation." if evaluation else ""))
        rows = []
        if evaluation:
            for name, metric in evaluation["raw_aggregate"].items():
                post = evaluation["postprocessed_aggregate"].get(name)
                rows.append(("Equal-fold mean", name, f"{metric['mean']:.4f}", "—" if post is None else f"{post['mean']:.4f}"))
            for fold in evaluation["folds"]:
                for name in sorted(set(fold["raw_metrics"]) | set(fold["postprocessed_metrics"])):
                    def displayed(values):
                        return "—" if name not in values else f"{values[name]:.4f}"
                    rows.append((f"Fold {fold['fold']}", name, displayed(fold["raw_metrics"]), displayed(fold["postprocessed_metrics"])))
        with QSignalBlocker(self.comparison):
            self.comparison.setRowCount(len(rows))
            for row, values in enumerate(rows):
                for column, value in enumerate(values):
                    self.comparison.setItem(row, column, QTableWidgetItem(value))
        self.comparison.setVisible(bool(rows))

    def show_details(self, *_):
        if not self.details_button.isChecked():
            return
        if self._report and 0 <= self.table.currentRow() < len(self._report["folds"]):
            text = json.dumps(self._report["folds"][self.table.currentRow()], indent=2, ensure_ascii=False)
        else:
            text = "Select a fold to inspect validation, artifacts, logs and checkpoint history."
        if self.details.toPlainText() != text:
            self.details.setPlainText(text)

    def show_log(self):
        if self.open_log is not None and self.table.currentRow() >= 0:
            self.open_log(self.table.currentRow())


class ModelCandidateView(QWidget, CompleteRegistryForm):
    state_changed = Signal()
    postprocessing_changed = Signal()

    def __init__(self, state, service, parent=None, open_models=None):
        super().__init__(parent)
        self.state, self.service, self.open_models = state, service, open_models
        self._context, self._draft, self._loading = None, None, False
        self._report = None
        self._preview_bundle = None
        self._technical = None
        layout = QVBoxLayout(self)
        self.summary = label()
        layout.addWidget(self.summary)
        deployment = QFormLayout()
        self.strategy = QComboBox()
        self.strategy.setAccessibleName("Model deployment strategy")
        deployment.addRow("Deployment", self.strategy)
        self.folds = QListWidget()
        self.folds.setAccessibleName("Completed folds selected for deployment")
        self.folds.setMaximumHeight(100)
        deployment.addRow("Deploy folds", self.folds)
        layout.addLayout(deployment)
        processing = QGroupBox("Postprocessing")
        processing_layout = QVBoxLayout(processing)
        self.postprocessing_summary = label("None")
        processing_layout.addWidget(self.postprocessing_summary)
        controls = QHBoxLayout()
        self.configure_postprocessing_button = QPushButton("Configure…")
        self.evaluate_postprocessing_button = QPushButton("Evaluate postprocessing")
        for button, icon, tooltip in (
            (self.configure_postprocessing_button, "edit", "Review and explicitly save a deterministic model-output recipe"),
            (self.evaluate_postprocessing_button, "check", "Compare actual saved raw validation masks with postprocessed copies; no retraining"),
        ):
            set_button_icon(button, icon)
            button.setAccessibleName(button.text())
            button.setToolTip(tooltip)
            controls.addWidget(button)
        processing_layout.addLayout(controls)
        layout.addWidget(processing)
        self.configure_postprocessing_button.clicked.connect(self.configure_postprocessing)
        self.evaluate_postprocessing_button.clicked.connect(self.evaluate_postprocessing)
        self.strategy.currentIndexChanged.connect(self.change_strategy)
        self.folds.itemChanged.connect(self.edit)
        self.readiness = label()
        layout.addWidget(self.readiness)
        row = QHBoxLayout()
        self.save = QPushButton("Save Model…")
        set_button_icon(self.save, "save")
        self.save.setToolTip("Save a finalized portable model package in a new folder without adding it to AI Models")
        self.save.clicked.connect(self.save_model)
        row.addWidget(self.save)
        self.complete = QPushButton("Complete registry")
        self.complete.setCheckable(True)
        set_button_icon(self.complete, "edit")
        self.complete.setToolTip("Review automatically populated technical sections and complete required semantic fields")
        row.addWidget(self.complete)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        set_button_icon(self.details_button, "info")
        self.details_button.setToolTip("Inspect technical provenance or Raw registry data")
        self.details_button.setAccessibleName("Model registry Details")
        row.addWidget(self.details_button)
        self.add = QPushButton("Add to AI Models")
        set_button_icon(self.add, "add")
        self.add.setToolTip("Register a finalized version with durable verified artifacts independent of this experiment")
        self.add.clicked.connect(self.register)
        row.addWidget(self.add)
        self.models_button = QPushButton("AI Models…")
        set_button_icon(self.models_button, "ai")
        self.models_button.setEnabled(open_models is not None)
        self.models_button.clicked.connect(lambda: self.open_models() if self.open_models else None)
        row.addWidget(self.models_button)
        layout.addLayout(row)
        self.build_registry_form(layout)

    def refresh_from_state(self, *, inspection=None):
        self._preview_bundle = None
        try:
            context, report = self.service.inspect(self.state) if inspection is None else inspection
            self._report = report
            if context is None:
                self._context = self._draft = None
                self._technical = None
                self.summary.setText("Configure and complete training to create a model candidate.")
                self.add.setEnabled(False)
                self.save.setEnabled(False)
                self.complete.setEnabled(False)
                self.complete.setChecked(False)
                self.form.hide()
                self.details.clear()
                self.raw_registry.clear()
                for field in self.technical_fields.values():
                    field.clear()
                self.folds.clear()
                self.strategy.clear()
                self.postprocessing_summary.setText("None")
                self.configure_postprocessing_button.setEnabled(False)
                self.evaluate_postprocessing_button.setEnabled(False)
                return
            changed = self._context is None or context.identity != self._context.identity
            self._context = context
            if changed:
                self._draft = self.service.draft(context)
                self._loading = True
                try:
                    self.strategy.clear()
                    for c in context.engine.deployment_strategies():
                        self.strategy.addItem(c.name, c.strategy_id)
                    self.strategy.setCurrentIndex(self.strategy.findData(self._draft["strategy"]))
                    for key, field in self.fields.items():
                        field.setText(self._draft["fields"][key])
                finally:
                    self._loading = False
            self._loading = True
            try:
                choice = self.service.strategy(context, self._draft)
                if choice.requires_all:
                    selected = [r["fold"] for r in report["folds"] if r["model_available"]]
                    if selected != self._draft["selected"]:
                        self._draft["selected"] = selected
                        self._draft["registered"] = self._draft["saved"] = self._draft["finalized_at"] = None
                        self.service.save_draft(context, self._draft)
                self.folds.clear()
                for r in report["folds"]:
                    item = QListWidgetItem(f"{context.plan.partition_label(r['fold'])} · {r['state'].title()}")
                    item.setData(Qt.ItemDataRole.UserRole, r["fold"])
                    if not r["model_available"]:
                        item.setToolTip(r["result"].get("deployment_message", "Requires a compatible Completed fold with verified artifacts"))
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    if not r["model_available"] or choice.requires_all:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                    item.setCheckState(Qt.CheckState.Checked if r["fold"] in self._draft["selected"] else Qt.CheckState.Unchecked)
                    self.folds.addItem(item)
            finally:
                self._loading = False
            self.complete.setEnabled(True)
            self._loading = True
            try:
                for index, strategy in enumerate(context.engine.deployment_strategies()):
                    recommended = (strategy.recommended and report['completed'] == report['planned'] and
                                   all(r['model_available'] for r in report['folds']))
                    if recommended:
                        try:
                            selection = [r['fold'] for r in report['folds']]
                            strategy.validate(selection, selection, report['planned'])
                            context.engine.deployment_bundle(self.state.dataset, context.folds, strategy.strategy_id, selection)
                        except (ValueError, OSError):
                            recommended = False
                    self.strategy.setItemText(index, strategy.name + (" — Recommended" if recommended else ""))
            finally:
                self._loading = False
            self.update_candidate(report)
        except Exception as error:
            self.readiness.setText(str(error))
            self.add.setEnabled(False)
            self.save.setEnabled(False)

    def change_strategy(self):
        if self._loading or self._draft is None:
            return
        self._draft["strategy"] = self.strategy.currentData()
        choice = self.service.strategy(self._context, self._draft)
        if choice.maximum_folds == 1:
            self._loading = True
            try:
                checked = [self.folds.item(i) for i in range(self.folds.count())
                           if self.folds.item(i).checkState() == Qt.CheckState.Checked]
                for item in checked[1:]:
                    item.setCheckState(Qt.CheckState.Unchecked)
            finally:
                self._loading = False
        self.edit()
        # A deployment change also changes which fold choices are editable.
        self.refresh_from_state()

    def edit(self, *args):
        if self._loading or self._context is None or self._draft is None:
            return
        if (args and isinstance(args[0], QListWidgetItem) and
                args[0].checkState() == Qt.CheckState.Checked and
                self.service.strategy(self._context, self._draft).maximum_folds == 1):
            self._loading = True
            try:
                for i in range(self.folds.count()):
                    if self.folds.item(i) is not args[0]:
                        self.folds.item(i).setCheckState(Qt.CheckState.Unchecked)
            finally:
                self._loading = False
        self._draft["fields"] = {key: field.text() for key, field in self.fields.items()}
        self._draft["registry_inclusion"] = {s.section_id: True if s.mandatory else self.sections[s.title].isChecked() for s in SECTIONS}
        self._draft["strategy"] = self.strategy.currentData()
        self._draft["selected"] = [self.folds.item(i).data(Qt.ItemDataRole.UserRole)
                                   for i in range(self.folds.count())
                                   if self.folds.item(i).checkState() == Qt.CheckState.Checked]
        self._draft["registered"] = None
        self._draft["saved"] = None
        self._draft["finalized_at"] = None
        try:
            self.service.save_draft(self._context, self._draft)
        except Exception as error:
            self.readiness.setText("Registry draft could not be saved: " + str(error))
            self.add.setEnabled(False)
            self.save.setEnabled(False)
            return
        try:
            self.update_candidate(self._report)
        except Exception as error:
            self.readiness.setText(str(error))
            self.add.setEnabled(False)
            self.save.setEnabled(False)

    def update_candidate(self, report):
        context, draft = self._context, self._draft
        choice = self.service.strategy(context, draft)
        validation_summary = "; ".join(f"{name} {value['mean']:.4f} ± {value['sd']:.4f}"
                                      for name, value in report['aggregate'].items()) or "Unavailable"
        self.summary.setText(f"Engine: {context.engine.descriptor.display_name}\n"
                             f"Model: {report['model_name']} · Task: {report['task_summary']}\n"
                             f"{report['coverage']}\n"
                             f"{report['completed']} / {report['planned']} planned folds completed · "
                             f"Deployment: {choice.name} · Folds {', '.join(map(str, draft['selected'])) or 'none'}\n"
                             f"Validation: {validation_summary}")
        self.summary.setToolTip(choice.description)
        errors = []
        technical = self.service.technical_metadata(self.state, context, report, draft=draft)
        metadata = technical
        technical_complete = False
        try:
            from piriview.ai.postprocessing import PostprocessingRecipe
            key = (context.identity, draft["strategy"], tuple(draft["selected"]),
                   PostprocessingRecipe.from_dict(draft.get("postprocessing")).fingerprint)
            if self._preview_bundle is None or self._preview_bundle[0] != key:
                bundle = self.service.candidate(self.state, context, report, draft)
                self._preview_bundle = (key, bundle)
            else:
                bundle = self._preview_bundle[1]
            technical["components"] = [c.to_dict() for c in bundle.components]
            metadata = self.service.technical_metadata(self.state, context, report, bundle, draft)
            technical[REGISTRY_NAMESPACE] = metadata
            technical_complete = True
            missing = self.service.missing_fields(draft)
            if missing:
                errors.append("Required to register: " + ", ".join(missing))
            else:
                technical = self.service.package(self.state, context, report, draft, bundle).to_dict()
        except (ValueError, OSError) as error:
            errors.append(str(error))
        if self.service.execution is not None and self.service.execution.busy():
            errors.append("Wait for the active AI job and cleanup")
        receipt = draft.get("registered")
        message = "Technical registry information complete" if technical_complete else "Technical registry requires attention"
        self.readiness.setText(message + "\n" + ("\n".join(errors) if errors else
                               "Registered in AI Models" if receipt else "Candidate and registry are ready"))
        self.save.setEnabled(not errors)
        self.add.setEnabled(not errors and not receipt and self.service.registry is not None)
        self.display_registry(metadata, technical)
        deployment_summary = "\n".join(line for line in registry_section(metadata, "deployment").splitlines()
                                       if line.startswith(("Folds used:", "Method:", "Engine recommendation:", "Final outputs:")))
        self.summary.setText(self.summary.text() + "\n" + deployment_summary)
        processing = metadata["postprocessing"]
        from piriview.ai.postprocessing import recipe_summary
        concise = recipe_summary(PostprocessingRecipe.from_dict(draft.get("postprocessing")), self.service.postprocessing_outputs(self.state, context), concise=True)
        self.postprocessing_summary.setText(concise + "\n" + processing["deployment_status"]
                                           + (" · " + processing["status"] if processing["summary"] != "None" else ""))
        busy = bool(self.service.execution and self.service.execution.busy())
        self.configure_postprocessing_button.setEnabled(not busy and bool(self.service.postprocessing_outputs(self.state, context)))
        from piriview.ai.postprocessing import PostprocessingRecipe
        self.evaluate_postprocessing_button.setEnabled(not busy and PostprocessingRecipe.from_dict(draft.get("postprocessing")).active)
        self.configure_postprocessing_button.setText("Review…" if (draft.get("postprocessing") or {}).get("operations") else "Configure…")
    def configure_postprocessing(self):
        if self._context is None or self._draft is None:
            return
        from piriview.ai.postprocessing import PostprocessingRecipe
        from piriview.ui.ai_postprocessing import PostprocessingDialog
        dialog = PostprocessingDialog(self.service.postprocessing_outputs(self.state, self._context),
            PostprocessingRecipe.from_dict(self._draft.get("postprocessing")),
            lambda recipe: self.service.save_postprocessing(self.state, self._context, self._draft, recipe), self)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self._draft = dialog.saved_draft
            self.refresh_from_state()
            self.postprocessing_changed.emit()
        dialog.deleteLater()

    def evaluate_postprocessing(self):
        if self._draft is None:
            return
        try:
            run_batch_task(self, "Comparing raw and postprocessed native validation predictions…",
                           lambda cancel: self.service.evaluate_postprocessing(self.state, self._draft, cancel),
                           title="Evaluate postprocessing")
        except Exception as error:
            QMessageBox.warning(self, "Postprocessing evaluation unavailable", str(error))
        self.refresh_from_state()
        self.postprocessing_changed.emit()

    def register(self):
        try:
            entry = run_batch_task(self, "Registering verified model artifacts…",
                                   lambda cancel: self.service.register(self.state, self._draft, cancel),
                                   title="Add to AI Models")
            self._draft = self.service.draft(self._context)
            QMessageBox.information(self, "AI Model registered", f"{entry.display_name} v{entry.model_version} is available in AI Models.\n"
                                    "Its durable artifacts are independent of this experiment. Model loading/qualification remains the existing AI Models action.")
        except RegisteredModelReceiptError as error:
            QMessageBox.warning(self, "Model registered; receipt not saved", str(error))
        except Exception as error:
            QMessageBox.warning(self, "Cannot add to AI Models", str(error))
        self.refresh_from_state()

    def save_model(self):
        from pathlib import Path
        folder, _ = QFileDialog.getSaveFileName(self, "Save Model — choose a NEW package folder",
                                               self.fields["name"].text() + ".pirimodel",
                                               "PiriView model package folder (*.pirimodel);;All names (*)")
        if not folder:
            return
        try:
            path = run_batch_task(self, "Saving verified model artifacts…",
                                  lambda cancel: self.service.save_model(self.state, self._draft, Path(folder), cancel),
                                  title="Save Model")
            self._draft = self.service.draft(self._context)
            QMessageBox.information(self, "Model saved", f"Model package saved to:\n{path}\n"
                                    "model.json and verified artifacts can be moved together to another PC.")
        except SavedModelReceiptError as error:
            QMessageBox.warning(self, "Model saved; receipt not saved", str(error))
        except Exception as error:
            QMessageBox.warning(self, "Cannot save model", str(error))
        self.refresh_from_state()
