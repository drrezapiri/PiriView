"""Saved model-output recipe editor; no masks, algorithms or TRAIN state ownership."""
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTableWidget,
    QSpinBox, QTableWidgetItem, QVBoxLayout,
)
from piriview.ai.postprocessing import (
    DEFINITIONS, SPECIAL_LABEL_NAMES, PostprocessingOperation, PostprocessingRecipe,
    operation_definition,
)
from piriview.ui.icons import set_button_icon


class PostprocessingDialog(QDialog):
    def __init__(self, outputs, recipe, save_settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configure model postprocessing")
        self.resize(820, 680)
        self._loading = False
        self.parameters = {}
        self.outputs, self.original = tuple(outputs), recipe
        self.operations = list(recipe.operations)
        self.save_settings = save_settings
        self.saved_draft = None
        layout = QVBoxLayout(self)
        explanation = QLabel("Deterministic processing runs after the engine's fold inference/ensemble.\n"
                             "It does not change training or the model's output signature.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        form = QFormLayout()
        self.output = QComboBox()
        self.output.setAccessibleName("Postprocessing target model output")
        for port in self.outputs:
            if any(port.kind.value in d.output_kinds and port.spatial_dimensions in d.dimensions for d in DEFINITIONS):
                self.output.addItem(f"{port.name} ({port.spatial_dimensions}D)", port.name)
        form.addRow("Model output", self.output)
        self.labels = QListWidget()
        self.labels.setAccessibleName("Postprocessing target segmentation labels")
        self.labels.setMaximumHeight(95)
        form.addRow("Labels (processed independently)", self.labels)
        self.operation = QComboBox()
        self.operation.setAccessibleName("Deterministic postprocessing operation")
        form.addRow("Available operation to add", self.operation)
        layout.addLayout(form)
        self.advanced = QCheckBox("Advanced operations")
        self.advanced.setAccessibleName("Show Advanced postprocessing operations")
        self.advanced.setToolTip("Erosion/dilation change anatomy boundaries; voxel thresholds do not represent physical volume")
        layout.addWidget(self.advanced)
        self.add = self.button("Add operation", "add", "Add an operation to the unsaved ordered recipe")
        layout.addWidget(self.add)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(("Enabled", "Operation", "Output", "Labels"))
        self.table.setAccessibleName("Ordered model postprocessing recipe")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 65)
        self.table.setColumnWidth(1, 255)
        self.table.setColumnWidth(2, 120)
        layout.addWidget(self.table, 1)
        self.parameter_group = QGroupBox("Selected recipe operation")
        parameter_layout = QVBoxLayout(self.parameter_group)
        self.selected_details = QLabel()
        self.selected_details.setWordWrap(True)
        self.selected_details.setTextFormat(Qt.TextFormat.PlainText)
        parameter_layout.addWidget(self.selected_details)
        self.parameter_form = QFormLayout()
        parameter_layout.addLayout(self.parameter_form)
        layout.addWidget(self.parameter_group)
        actions = QHBoxLayout()
        self.remove = self.button("Remove", "close", "Remove the selected operation from the draft")
        self.up = self.button("Move earlier", "edit", "Move the selected operation earlier in the recipe")
        self.down = self.button("Move later", "edit", "Move the selected operation later in the recipe")
        self.reset = self.button("Reset to None", "undo", "Clear the draft; Save settings is still required")
        for button in (self.remove, self.up, self.down, self.reset):
            actions.addWidget(button)
        layout.addLayout(actions)
        policy = QLabel("Component/hole connectivity: 4-connected in 2D / 6-connected in 3D; first-raster ties.\n"
                        "Growth uses available background only; unrelated/protected labels win conflicts.\n"
                        "Physical radii use mask spacing in mm, including anisotropic spacing.")
        policy.setWordWrap(True)
        layout.addWidget(policy)
        self.status = QLabel()
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.save = self.button("Save settings", "save", "Save this deployment recipe; invalidate only its comparison/finalization")
        self.cancel = self.button("Cancel", "close", "Discard unsaved postprocessing changes")
        row.addWidget(self.save)
        row.addWidget(self.cancel)
        layout.addLayout(row)
        self.output.currentIndexChanged.connect(self.select_output)
        self.advanced.toggled.connect(self.update_operations)
        self.advanced.toggled.connect(lambda _checked: self.populate())
        self.add.clicked.connect(self.add_operation)
        self.remove.clicked.connect(self.remove_operation)
        self.up.clicked.connect(lambda: self.move(-1))
        self.down.clicked.connect(lambda: self.move(1))
        self.reset.clicked.connect(self.reset_recipe)
        self.table.itemChanged.connect(self.enable_operation)
        self.table.currentCellChanged.connect(self.select_recipe)
        self.save.clicked.connect(self.commit)
        self.cancel.clicked.connect(self.reject)
        self.select_output()
        self.populate()

    @staticmethod
    def button(text, icon, tooltip):
        button = QPushButton(text)
        set_button_icon(button, icon)
        button.setAccessibleName(text)
        button.setToolTip(tooltip)
        return button

    def select_output(self, *_):
        self.labels.clear()
        port = next((p for p in self.outputs if p.name == self.output.currentData()), None)
        if port is not None:
            for value in port.labels:
                if value.value and value.name.strip().casefold() not in SPECIAL_LABEL_NAMES:
                    item = QListWidgetItem(value.name)
                    item.setData(Qt.ItemDataRole.UserRole, value.value)
                    item.setCheckState(Qt.CheckState.Unchecked)
                    self.labels.addItem(item)
        self.update_operations()
        self.add.setEnabled(port is not None and self.labels.count() > 0)

    def update_operations(self, *_):
        self.operation.clear()
        port = next((p for p in self.outputs if p.name == self.output.currentData()), None)
        if port is not None:
            for definition in DEFINITIONS:
                if (port.kind.value in definition.output_kinds and port.spatial_dimensions in definition.dimensions
                        and (not definition.advanced or self.advanced.isChecked())):
                    self.operation.addItem(definition.name, (definition.operation_id, definition.version))

    def select_recipe(self, *_):
        if self._loading:
            return
        while self.parameter_form.count():
            item = self.parameter_form.takeAt(0)
            if item.widget() is not None:
                item.widget().blockSignals(True)
                item.widget().hide()
                item.widget().deleteLater()
        self.parameters = {}
        row = self.table.currentRow()
        if not 0 <= row < len(self.operations):
            self.parameter_group.hide()
            return
        self.parameter_group.show()
        operation = self.operations[row]
        definition = operation_definition(operation.operation_id, operation.version)
        port = next(p for p in self.outputs if p.name == operation.output)
        names = {v.value: v.name for v in port.labels}
        self.selected_details.setText(definition.name + " — " + operation.output + ": "
            + ", ".join(names[v] for v in operation.labels) + f"\nWhole declared {port.spatial_dimensions}D output; other labels are preserved."
            + ("\nEnable Advanced operations to edit this operation." if definition.advanced and not self.advanced.isChecked() else ""))
        if definition.advanced and not self.advanced.isChecked():
            return
        for parameter in definition.editable_parameters:
            widget = QSpinBox() if parameter.kind == "integer" else QDoubleSpinBox()
            if parameter.kind != "integer":
                widget.setDecimals(6)
            widget.setRange(parameter.minimum, parameter.maximum) if parameter.kind != "integer" else widget.setRange(int(parameter.minimum), int(parameter.maximum))
            widget.setValue(operation.parameters[parameter.key])
            if parameter.unit:
                widget.setSuffix(" " + parameter.unit)
            widget.setAccessibleName(parameter.name)
            widget.valueChanged.connect(lambda value, key=parameter.key: self.change_parameter(key, value))
            self.parameter_form.addRow(parameter.name, widget)
            self.parameters[parameter.key] = widget

    def change_parameter(self, key, value):
        from dataclasses import replace
        row = self.table.currentRow()
        if self._loading or not 0 <= row < len(self.operations):
            return
        operation = self.operations[row]
        self.operations[row] = replace(operation, parameters={**operation.parameters, key: value})
        self.update_dirty()

    def recipe(self):
        return PostprocessingRecipe(tuple(self.operations))

    def update_dirty(self):
        dirty = self.recipe() != self.original
        self.status.setText("Unsaved changes" if dirty else "Saved settings")
        self.save.setEnabled(dirty)

    def populate(self, selected_row=None):
        names = {p.name: {v.value: v.name for v in p.labels} for p in self.outputs}
        selected = self.table.currentRow() if selected_row is None else selected_row
        self._loading = True
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.operations))
            for row, operation in enumerate(self.operations):
                definition = operation_definition(operation.operation_id, operation.version)
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                if definition.advanced and not self.advanced.isChecked():
                    check.setFlags(check.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                    check.setToolTip("Enable Advanced operations to change this operation's enabled state")
                check.setCheckState(Qt.CheckState.Checked if operation.enabled else Qt.CheckState.Unchecked)
                self.table.setItem(row, 0, check)
                values = (definition.name, operation.output,
                          ", ".join(names.get(operation.output, {}).get(v, str(v)) for v in operation.labels))
                for column, text in enumerate(values, 1):
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    self.table.setItem(row, column, item)
            if self.operations:
                self.table.selectRow(max(0, min(selected, len(self.operations) - 1)))
        self._loading = False
        self.select_recipe()
        self.update_dirty()

    def add_operation(self):
        if len(self.operations) >= 32:
            self.status.setText("The recipe supports at most 32 ordered operations")
            return
        labels = tuple(self.labels.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.labels.count())
                       if self.labels.item(i).checkState() == Qt.CheckState.Checked)
        if not labels:
            self.status.setText("Select at least one foreground label")
            return
        operation_id, version = self.operation.currentData()
        self.operations.append(PostprocessingOperation(self.output.currentData(), labels, operation_id, version,
            parameters=operation_definition(operation_id, version).default_parameters))
        self.populate(len(self.operations) - 1)

    def remove_operation(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.operations):
            del self.operations[row]
            self.populate()

    def move(self, delta):
        row = self.table.currentRow()
        other = row + delta
        if 0 <= row < len(self.operations) and 0 <= other < len(self.operations):
            self.operations[row], self.operations[other] = self.operations[other], self.operations[row]
            self.populate()
            self.table.selectRow(other)

    def reset_recipe(self):
        self.operations.clear()
        self.populate()

    def enable_operation(self, item):
        from dataclasses import replace
        if item.column() == 0:
            self.operations[item.row()] = replace(self.operations[item.row()], enabled=item.checkState() == Qt.CheckState.Checked)
            self.update_dirty()

    def commit(self):
        try:
            recipe = self.recipe()
            recipe.validate_outputs(self.outputs)
            self.saved_draft = self.save_settings(recipe)
        except Exception as error:
            QMessageBox.warning(self, "Postprocessing settings not saved", str(error))
            return
        self.accept()
