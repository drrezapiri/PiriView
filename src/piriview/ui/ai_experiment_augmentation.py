"""Thin AUG-07 editor over saved TRAIN configuration and snapshot presets."""

from dataclasses import replace
import json
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, Signal, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QGroupBox,
    QLineEdit,
    QSpinBox,
    QDoubleSpinBox,
    QCheckBox,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QPlainTextEdit,
    QScrollArea,
    QInputDialog,
    QMessageBox,
)

from piriview.ai.training.augmentation import (
    AugmentationConfiguration,
    Operation,
    OPERATIONS,
    MODES,
    PresetStore,
    summary,
    operation_summary,
)
from piriview.ai.training.pipeline import read_single_model_pipeline


def label(text=""):
    result = QLabel(text)
    result.setWordWrap(True)
    result.setTextFormat(Qt.TextFormat.PlainText)
    return result


class AugmentationView(QWidget):
    state_changed = Signal()
    draft_changed = Signal()

    def __init__(self, state, execution=None, parent=None, *, preset_path=None):
        super().__init__(parent)
        self.state, self.execution = state, execution
        self.presets = PresetStore(
            preset_path or Path(QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.AppConfigLocation)) / "augmentation-presets.json"
        )
        self.dirty = False
        self._source = None
        self._loading = False
        self._parameter_error = None
        self.body = QVBoxLayout(self)
        self.description = label(
            "Configure dynamic training-time augmentation. Save settings before training."
        )
        self.input_summary = label()
        self.body.addWidget(self.description)
        self.body.addWidget(self.input_summary)
        form = QFormLayout()
        self.body.addLayout(form)
        self.mode = QComboBox()
        for key, name in MODES.items():
            self.mode.addItem(name, key)
        self.preset = QComboBox()
        self.reload_presets()
        form.addRow("Mode", self.mode)
        form.addRow("Recipe / preset", self.preset)
        preset_row = QHBoxLayout()
        self.body.addLayout(preset_row)
        self.preset_buttons = {}
        for text, callback in [
            ("Load preset", self.load_preset),
            ("Save as preset", self.save_preset),
            ("Duplicate preset", self.duplicate_preset),
            ("Rename preset", self.rename_preset),
            ("Delete user preset", self.delete_preset),
        ]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            preset_row.addWidget(button)
            self.preset_buttons[text] = button
        self.preset.currentIndexChanged.connect(self.update_preset_buttons)
        self.effective = label()
        self.declaration = self.effective
        self.status = label()
        self.body.addWidget(self.effective)
        self.body.addWidget(self.status)
        self.configure = QPushButton("Configure")
        self.body.addWidget(self.configure)
        self.advanced = QGroupBox("Advanced")
        self.advanced.setCheckable(True)
        self.advanced.setChecked(False)
        self.advanced.setMaximumHeight(32)
        self.body.addWidget(self.advanced)
        advanced_outer = QVBoxLayout(self.advanced)
        self.editor = QWidget()
        editor_scroll = QScrollArea()
        editor_scroll.setWidgetResizable(True)
        editor_scroll.setMaximumHeight(410)
        editor_scroll.setWidget(self.editor)
        advanced_outer.addWidget(editor_scroll)
        self.editor_scroll = editor_scroll
        editor = QVBoxLayout(self.editor)
        details_form = QFormLayout()
        editor.addLayout(details_form)
        self.recipe_name = QLineEdit()
        self.seed_mode = QComboBox()
        self.seed_mode.addItem("Automatic / recommended", "automatic")
        self.seed_mode.addItem("Explicit seed", "explicit")
        self.seed = QSpinBox()
        self.seed.setRange(0, 2147483647)
        details_form.addRow("Recipe name", self.recipe_name)
        details_form.addRow("Seed policy", self.seed_mode)
        details_form.addRow("Explicit seed", self.seed)
        self.operation_choice = QComboBox()
        self.operation_choice.setAccessibleName("Supported augmentation operation")
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Operation / ordered recipe", "Enabled"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setColumnWidth(0, 440)
        self.table.setMaximumHeight(160)
        editor.addWidget(self.table)
        operations_row = QHBoxLayout()
        editor.addLayout(operations_row)
        operations_row.addWidget(self.operation_choice)
        for text, callback in [
            ("Add", self.add_operation),
            ("Remove", self.remove_operation),
            ("Move up", lambda: self.move_operation(-1)),
            ("Move down", lambda: self.move_operation(1)),
        ]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            operations_row.addWidget(button)
        self.operation_form = QFormLayout()
        editor.addLayout(self.operation_form)
        self.enabled = QCheckBox("Enabled")
        self.probability = QDoubleSpinBox()
        self.probability.setRange(0, 1)
        self.probability.setDecimals(3)
        self.probability.setSingleStep(0.05)
        self.operation_form.addRow(self.enabled)
        self.operation_form.addRow("Probability", self.probability)
        self.range_low = QDoubleSpinBox()
        self.range_high = QDoubleSpinBox()
        for w in (self.range_low, self.range_high):
            w.setDecimals(3)
        self.parameter_label = label()
        ranges = QHBoxLayout()
        ranges.addWidget(self.range_low)
        ranges.addWidget(label("to"))
        ranges.addWidget(self.range_high)
        self.operation_form.addRow(self.parameter_label, ranges)
        self.defaults_button = QPushButton("Reset operation defaults")
        editor.addWidget(self.defaults_button)
        self.defaults_button.clicked.connect(self.reset_operation)
        actions = QHBoxLayout()
        self.body.addLayout(actions)
        self.save_button = QPushButton("Save settings")
        self.revert_button = QPushButton("Revert settings")
        actions.addWidget(self.save_button)
        actions.addWidget(self.revert_button)
        self.save_button.clicked.connect(self.save_settings)
        self.revert_button.clicked.connect(self.revert)
        self.details_button = QPushButton("Details")
        self.details_button.setCheckable(True)
        self.body.addWidget(self.details_button)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.hide()
        self.body.addWidget(self.details)
        self.details_button.toggled.connect(self.details.setVisible)
        self.advanced.toggled.connect(self.editor_scroll.setVisible)
        self.advanced.toggled.connect(
            lambda checked: self.advanced.setMaximumHeight(460 if checked else 32)
        )
        self.editor_scroll.hide()
        self.configure.clicked.connect(
            lambda: self.advanced.setChecked(not self.advanced.isChecked())
        )
        self.table.currentCellChanged.connect(self.select_operation)
        self.table.itemChanged.connect(self.table_enabled)
        for w in (self.mode, self.seed_mode):
            w.currentIndexChanged.connect(self.edited)
        self.recipe_name.textChanged.connect(self.edited)
        self.seed.valueChanged.connect(self.edited)
        self.enabled.toggled.connect(self.operation_edited)
        self.probability.valueChanged.connect(self.operation_edited)
        self.range_low.valueChanged.connect(self.operation_edited)
        self.range_high.valueChanged.connect(self.operation_edited)
        self.body.addStretch()
        self.operations = []
        definitions = (
            self.execution.augmentation_operations(self.state.pipeline)
            if self.execution is not None
            and hasattr(self.execution, "augmentation_operations")
            and self.state.pipeline is not None
            else OPERATIONS.definitions()
        )
        for d in definitions:
            self.operation_choice.addItem(d.category + " · " + d.name, d.operation_id)
        self.refresh_from_state()

    def reload_presets(self, selected=None):
        self.preset.blockSignals(True)
        self.preset.clear()
        self.preset.addItem("Current experiment recipe (saved snapshot)", None)
        try:
            for key, value in self.presets.all().items():
                self.preset.addItem(
                    value.name
                    + (" (built-in)" if key in self.presets.BUILTINS else ""),
                    key,
                )
            if selected is not None:
                self.preset.setCurrentIndex(self.preset.findData(selected))
        except (ValueError, OSError) as error:
            self.preset.addItem("Presets unavailable: " + str(error), None)
        self.preset.blockSignals(False)
        self.update_preset_buttons()

    def update_preset_buttons(self, *_):
        if not hasattr(self, "preset_buttons"):
            return
        key = self.preset.currentData()
        active = (
            self.execution is not None
            and getattr(self.execution, "busy", lambda: False)()
        )
        ready = (
            self.state.selected_experiment is not None
            and self.state.pipeline is not None
            and not active
        )
        for text in ("Load preset", "Duplicate preset"):
            self.preset_buttons[text].setEnabled(ready and key is not None)
        for text in ("Rename preset", "Delete user preset"):
            self.preset_buttons[text].setEnabled(
                ready and key is not None and key not in self.presets.BUILTINS
            )

    def saved_configuration(self):
        try:
            return read_single_model_pipeline(self.state.pipeline)[2].augmentation
        except ValueError:
            return None

    def refresh_from_state(self):
        entry = self.state.selected_experiment
        self.input_summary.setText(
            (
                "No Dataset imported"
                if self.state.dataset is None
                else "Dataset: " + self.state.dataset.snapshot.dataset_id
            )
            + " · "
            + (
                "Select or create an experiment"
                if entry is None
                else "Experiment: " + entry.name
            )
        )
        source = (
            None if entry is None else entry.experiment_id,
            self.saved_configuration(),
        )
        active = (
            self.execution is not None
            and getattr(self.execution, "busy", lambda: False)()
        )
        ready = entry is not None and self.state.pipeline is not None
        self.save_button.setEnabled(ready and not active and self.dirty)
        self.revert_button.setEnabled(self.dirty and not active)
        self.advanced.setEnabled(ready and not active)
        self.mode.setEnabled(ready and not active)
        for button in self.findChildren(QPushButton):
            if button not in (
                self.save_button,
                self.revert_button,
                self.details_button,
            ):
                button.setEnabled(ready and not active)
        self.preset.setEnabled(ready and not active)
        if source != self._source:
            self.operation_choice.clear()
            definitions = (
                self.execution.augmentation_operations(self.state.pipeline)
                if self.execution is not None
                and hasattr(self.execution, "augmentation_operations")
                and self.state.pipeline is not None
                else OPERATIONS.definitions()
            )
            for d in definitions:
                self.operation_choice.addItem(
                    d.category + " · " + d.name, d.operation_id
                )
            self._source = source
            self.dirty = False
            self.load_draft(source[1] or AugmentationConfiguration())
            self.reload_presets()
        self.update_summary()
        self.update_preset_buttons()

    def load_draft(self, configuration):
        self._loading = True
        self._parameter_error = None
        self._draft_base = configuration
        self.mode.setCurrentIndex(self.mode.findData(configuration.mode))
        self.recipe_name.setText(configuration.name)
        self.seed_mode.setCurrentIndex(self.seed_mode.findData(configuration.seed_mode))
        self.seed.setValue(configuration.seed or 0)
        self.operations = list(configuration.operations)
        self.render_operations()
        self._loading = False
        self.update_summary()

    def draft(self):
        return replace(
            self._draft_base,
            mode=self.mode.currentData(),
            name=self.recipe_name.text().strip(),
            operations=tuple(self.operations),
            seed_mode=self.seed_mode.currentData(),
            seed=self.seed.value()
            if self.seed_mode.currentData() == "explicit"
            else None,
        )

    def edited(self, *_):
        if self._loading:
            return
        self.dirty = True
        self.update_summary()
        self.select_operation()
        self.draft_changed.emit()

    def update_summary(self):
        self.seed.setEnabled(
            self.seed_mode.currentData() == "explicit" and self.advanced.isEnabled()
        )
        self.table.setEnabled(self.mode.currentData() == "custom")
        try:
            value = self.draft()
            concise = (
                summary(value)
                if value.mode != "custom"
                else "\n".join(
                    [
                        "Mode: Custom recipe",
                        "Recipe: " + value.name,
                        f"Seed: {value.effective_seed} ({value.seed_mode})",
                        "Operations: "
                        + (
                            ", ".join(
                                OPERATIONS.get(o.operation_id).name
                                + (" (disabled)" if not o.enabled else "")
                                for o in value.operations
                            )
                            or "Empty recipe"
                        ),
                        "Inspect ordered probabilities/ranges in Configure / Advanced.",
                    ]
                )
            )
            if value.mode == "engine_default":
                concise = (
                    "Mode: Engine default\nRecipe: "
                    + value.name
                    + f"\nSeed: {value.effective_seed} ({value.seed_mode})\nNative engine augmentation; inspect Details for the effective default summary."
                )
            if self.saved_configuration() is None and not self.dirty:
                concise = "Mode: Engine default (legacy)\nSeed provenance: not recorded\nSave settings to record an explicit augmentation recipe and seed policy."
            self.effective.setText(concise)
            if self.execution is not None and hasattr(
                self.execution, "validate_augmentation"
            ):
                self.execution.validate_augmentation(self.state.configuration, value)
            message = (
                "Ready"
                if self.state.selected_experiment is not None
                else "Select an experiment"
            )
            effective = (
                self.execution.augmentation_summary(self.state.pipeline, value)
                if self.execution is not None
                and hasattr(self.execution, "augmentation_summary")
                and self.state.pipeline is not None
                else summary(value)
            )
            if self.saved_configuration() is None and not self.dirty:
                effective = (
                    "Last saved configuration: Engine default (legacy); augmentation seed provenance is not recorded. The following is an unsaved recommended augmentation configuration."
                    + "\n\n"
                    + effective
                )
            self.details.setPlainText(
                effective + "\n\n" + json.dumps(value.to_dict(), indent=2)
            )
        except (ValueError, AttributeError) as error:
            message = "Needs attention: " + str(error)
        self.status.setText(
            (
                "Unsaved changes · "
                if self.dirty
                else "Saved settings · "
                if self.saved_configuration()
                else "Engine default · not yet recorded · "
            )
            + message
        )
        active = (
            self.execution is not None
            and getattr(self.execution, "busy", lambda: False)()
        )
        self.save_button.setEnabled(
            (self.dirty or self.saved_configuration() is None)
            and self.state.selected_experiment is not None
            and self.state.pipeline is not None
            and not active
        )
        self.revert_button.setEnabled(self.dirty and not active)

    def render_operations(self, selected=None):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.operations))
        for i, o in enumerate(self.operations):
            self.table.setItem(i, 0, QTableWidgetItem(operation_summary(o)))
            item = QTableWidgetItem()
            item.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable
            )
            item.setCheckState(
                Qt.CheckState.Checked if o.enabled else Qt.CheckState.Unchecked
            )
            self.table.setItem(i, 1, item)
        self.table.blockSignals(False)
        if selected is not None and selected < len(self.operations):
            self.table.setCurrentCell(selected, 0)
        self.select_operation()

    def select_operation(self, *_):
        index = self.table.currentRow()
        if (
            self._parameter_error
            and not self._loading
            and index != getattr(self, "_selected_operation", index)
        ):
            with QSignalBlocker(self.table):
                self.table.setCurrentCell(self._selected_operation, 0)
            return
        self._selected_operation = index
        valid = 0 <= index < len(self.operations)
        for w in (
            self.enabled,
            self.probability,
            self.range_low,
            self.range_high,
            self.defaults_button,
        ):
            w.setEnabled(valid and self.mode.currentData() == "custom")
        if not valid:
            return
        o = self.operations[index]
        p = OPERATIONS.get(o.operation_id).parameters[0]
        blockers = [
            QSignalBlocker(w)
            for w in (self.enabled, self.probability, self.range_low, self.range_high)
        ]
        self.enabled.setChecked(o.enabled)
        self.probability.setValue(o.probability)
        self.parameter_label.setText(p.name + (" (" + p.unit + ")" if p.unit else ""))
        for w in (self.range_low, self.range_high):
            w.setRange(p.minimum, p.maximum)
        self.range_low.setValue(o.parameters[p.key][0])
        self.range_high.setValue(o.parameters[p.key][1])
        del blockers

    def operation_edited(self, *_):
        if self._loading:
            return
        index = self.table.currentRow()
        if not 0 <= index < len(self.operations):
            return
        o = self.operations[index]
        p = OPERATIONS.get(o.operation_id).parameters[0]
        try:
            parameters = (
                {p.key: [self.range_low.value(), self.range_high.value()]}
                if self.sender() in (self.range_low, self.range_high)
                else o.parameters
            )
            new = Operation(
                o.operation_id,
                self.probability.value(),
                parameters,
                self.enabled.isChecked(),
            )
        except ValueError as error:
            self._parameter_error = str(error)
            self.status.setText("Unsaved changes · Needs attention: " + str(error))
            self.dirty = True
            self.draft_changed.emit()
            return
        self._parameter_error = None
        self.operations[index] = new
        self.table.blockSignals(True)
        self.table.item(index, 0).setText(operation_summary(new))
        self.table.item(index, 1).setCheckState(
            Qt.CheckState.Checked if new.enabled else Qt.CheckState.Unchecked
        )
        self.table.blockSignals(False)
        self.edited()

    def table_enabled(self, item):
        if item.column() == 1:
            self.operations[item.row()] = replace(
                self.operations[item.row()],
                enabled=item.checkState() == Qt.CheckState.Checked,
            )
            self.render_operations(item.row())
            self.edited()

    def add_operation(self, *_):
        if self.mode.currentData() != "custom":
            return
        key = self.operation_choice.currentData()
        if key is None:
            return
        self.operations.append(Operation.defaults(key))
        self.render_operations(len(self.operations) - 1)
        self.edited()

    def remove_operation(self, *_):
        i = self.table.currentRow()
        if 0 <= i < len(self.operations):
            self._parameter_error = None
            self.operations.pop(i)
            self.render_operations(min(i, len(self.operations) - 1))
            self.edited()

    def move_operation(self, offset):
        i = self.table.currentRow()
        j = i + offset
        if 0 <= i < len(self.operations) and 0 <= j < len(self.operations):
            self.operations[i], self.operations[j] = (
                self.operations[j],
                self.operations[i],
            )
            self.render_operations(j)
            self.edited()

    def reset_operation(self, *_):
        i = self.table.currentRow()
        if 0 <= i < len(self.operations):
            self._parameter_error = None
            self.operations[i] = Operation.defaults(self.operations[i].operation_id)
            self.render_operations(i)
            self.edited()

    def save_settings(self, *_):
        if (
            self.execution is not None
            and getattr(self.execution, "busy", lambda: False)()
        ):
            return False
        try:
            if self._parameter_error:
                raise ValueError(
                    self._parameter_error
                    + ". Correct the parameter range or Revert settings."
                )
            # Validate even an incomplete parameter edit instead of saving stale row values.
            i = self.table.currentRow()
            if (
                0 <= i < len(self.operations)
                and self.range_low.value() > self.range_high.value()
            ):
                raise ValueError("Parameter minimum must not exceed maximum")
            value = self.draft()
            settings = read_single_model_pipeline(self.state.pipeline)[2]
            if self.execution is not None and hasattr(
                self.execution, "validate_augmentation"
            ):
                self.execution.validate_augmentation(self.state.configuration, value)
            previous = self.saved_configuration()
            if previous is not None and value == previous:
                self.dirty = False
                self.refresh_from_state()
                return True
            if self.execution is not None and hasattr(self.execution, "fold_records"):
                records = self.execution.fold_records(self.state)
                if any(r["state"] != "pending" for r in records):
                    if (
                        QMessageBox.question(
                            self,
                            "New training configuration",
                            "Saving augmentation creates a fresh training configuration. Earlier fold checkpoints/results remain stored but cannot resume or combine with this recipe. Continue?",
                            QMessageBox.StandardButton.Yes
                            | QMessageBox.StandardButton.No,
                            QMessageBox.StandardButton.No,
                        )
                        != QMessageBox.StandardButton.Yes
                    ):
                        return False
            value = replace(
                value,
                recipe_version=(previous.recipe_version + 1)
                if previous is not None and previous.recipe_id == value.recipe_id
                else value.recipe_version,
            )
            self.state.set_training_settings(replace(settings, augmentation=value))
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Augmentation", str(error))
            return False
        self.dirty = False
        self._source = None
        self.state_changed.emit()
        self.refresh_from_state()
        return True

    def revert(self, *_):
        self.dirty = False
        self._source = None
        self.refresh_from_state()
        self.draft_changed.emit()

    def confirm_discard(self):
        if not self.dirty:
            return True
        result = QMessageBox.question(
            self,
            "Unsaved augmentation",
            "Save augmentation settings before continuing?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if result == QMessageBox.StandardButton.Save:
            return self.save_settings()
        if result == QMessageBox.StandardButton.Discard:
            self.revert()
            return True
        return False

    def load_preset(self, *_):
        try:
            self.load_draft(self.presets.load(self.preset.currentData()))
            self.edited()
        except (ValueError, OSError, KeyError) as error:
            QMessageBox.warning(self, "Augmentation preset", str(error))

    def preset_name(self, title, default):
        name, ok = QInputDialog.getText(self, title, "Preset name", text=default)
        return name.strip() if ok and name.strip() else None

    def save_preset(self, *_):
        name = self.preset_name("Save augmentation preset", self.recipe_name.text())
        if name:
            try:
                key = self.presets.save(replace(self.draft(), name=name))
                self.reload_presets(key)
            except (ValueError, OSError) as error:
                QMessageBox.warning(self, "Augmentation preset", str(error))

    def duplicate_preset(self, *_):
        name = self.preset_name(
            "Duplicate augmentation preset", "Copy of " + self.preset.currentText()
        )
        if name:
            try:
                self.reload_presets(
                    self.presets.duplicate(self.preset.currentData(), name)
                )
            except (ValueError, OSError, KeyError) as error:
                QMessageBox.warning(self, "Augmentation preset", str(error))

    def rename_preset(self, *_):
        key = self.preset.currentData()
        name = self.preset_name("Rename augmentation preset", self.preset.currentText())
        if name:
            try:
                self.presets.rename(key, name)
                self.reload_presets(key)
            except (ValueError, OSError, KeyError) as error:
                QMessageBox.warning(self, "Augmentation preset", str(error))

    def delete_preset(self, *_):
        key = self.preset.currentData()
        try:
            self.presets.delete(key)
            self.reload_presets()
        except (ValueError, OSError, KeyError) as error:
            QMessageBox.warning(self, "Augmentation preset", str(error))
