"""Shared statistics controls and presentation-only batch export configuration."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QTabWidget,
    QWidget, QCheckBox, QComboBox, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem,
    QPushButton, QFileDialog, QMessageBox, QScrollArea, QSpinBox)
from piriview.batch.statistics_presets import save_preset, load_preset
from piriview.quantification.export_profile import StatisticsExportProfile, TABLES, OPTIONAL_COLUMNS
from piriview.quantification.registry import resolve
from piriview.quantification.clinical import ClinicalOptions
from piriview.ui.statistics_settings import StatisticsMetricSettings
from piriview.ui.statistics_clinical import ClinicalControls
from piriview.ui.icons import set_button_icon


def action(layout, text, icon, callback):
    button = QPushButton(text); set_button_icon(button, icon)
    button.setToolTip(text.replace('…', '')); button.setAccessibleName(text.replace('…', ''))
    button.clicked.connect(callback); layout.addWidget(button)
    return button


def preset_file(parent, value=None, *, kind):
    try:
        if value is None:
            path, _ = QFileDialog.getOpenFileName(parent, 'Open '+kind+' preset', '', 'Statistics preset (*.json)')
            return load_preset(path, kind) if path else None
        path, _ = QFileDialog.getSaveFileName(parent, 'Save '+kind+' preset', kind+'-preset.json', 'Statistics preset (*.json)')
        if path:
            from pathlib import Path
            target = Path(path).with_suffix('.json')
            if target.exists() and QMessageBox.question(parent, 'Replace preset?', 'Replace '+target.name+'?') != QMessageBox.StandardButton.Yes:
                return None
            save_preset(target, value, overwrite=target.exists())
    except (ValueError, OSError, TypeError, KeyError) as error:
        QMessageBox.warning(parent, 'Statistics preset', str(error))
    return None


class CalculationOptionsDialog(QDialog):
    def __init__(self, plan, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Batch calculation · metrics and CT/PET options'); self.resize(760, 700)
        layout = QVBoxLayout(self); tabs = QTabWidget(); layout.addWidget(tabs)
        selected = plan.preset.metric_ids if plan.preset and plan.preset.metric_ids is not None else plan.metric_ids
        if plan.preset and plan.preset.metric_ids is None:
            from piriview.quantification.registry import VOLUME_METRICS, SCOPED_METRICS, DIMENSION_METRICS, DISTRIBUTION_METRICS
            base = VOLUME_METRICS if plan.scope == 'volume' else SCOPED_METRICS
            selected = tuple(dict.fromkeys((*base, *(DISTRIBUTION_METRICS if plan.preset.include_distribution else ()))))
            if not plan.preset.include_dimensions:
                selected = tuple(key for key in selected if key not in DIMENSION_METRICS)
        self.metrics = StatisticsMetricSettings(selected)
        precision = self.metrics.layout().itemAt(0).layout()
        for i in range(precision.count()):
            widget = precision.itemAt(i).widget()
            if widget: widget.hide()
        tabs.addTab(self.metrics, 'Metrics')
        body = QWidget(); form = QFormLayout(body)
        self.automatic = QCheckBox('Use source-specific metric defaults'); self.automatic.setChecked(plan.automatic_metrics and plan.preset is None)
        self.automatic.setToolTip('Uses preference defaults with PET additions. Uncheck to use the exact metric selection.')
        layout.insertWidget(0, self.automatic)
        self.bins = QSpinBox(); self.bins.setRange(1, 4096); self.bins.setValue(plan.histogram_bins or (plan.preset.histogram_bins if plan.preset else 64))
        form.addRow('Recorded histogram bins', self.bins)
        self.clinical = ClinicalControls(); self.clinical.review_button.hide(); self.clinical.calibration_status.hide()
        self.clinical.secondary.setVisible(len(plan.channels)>1)
        self.clinical.primary.enabled.setText('Source range · '+plan.channels[0])
        self.clinical.secondary.enabled.setText('Source range · '+(plan.channels[1] if len(plan.channels)>1 else 'second channel'))
        options = ClinicalOptions.from_record(plan.preset.clinical_options if plan.preset and plan.preset.clinical_options else plan.clinical_options)
        self.clinical.restore(options, selected)
        # Metrics have one authority: the metric selector. CT/PET checkboxes here expose options only.
        self.clinical.ct.setText('Show CT range options'); self.clinical.pet.setText('Show PET uptake options')
        form.addRow(self.clinical)
        note = QLabel('Settings apply to each saved case. Calibration comes from that case; these controls do not assign HU/SUV units. Missing calibration or unsupported metrics remain explicitly unavailable. Optional ranges apply only to the named first two channels; they add filtered metrics.')
        note.setWordWrap(True); form.addRow(note)
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(body); tabs.addTab(scroll, 'CT/PET and histograms')
        self.automatic.toggled.connect(lambda checked: self.metrics.setEnabled(not checked))
        self.metrics.setEnabled(not self.automatic.isChecked())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        for role, icon in ((QDialogButtonBox.StandardButton.Ok, 'check'), (QDialogButtonBox.StandardButton.Cancel, 'close')):
            button=buttons.button(role);set_button_icon(button, icon)
            button.setToolTip('Apply calculation settings' if icon=='check' else 'Discard these settings')
            button.setAccessibleName(button.toolTip())

    def accept(self):
        try:
            self.values = (self.metrics.selection(), self.clinical.options(), self.automatic.isChecked(), self.bins.value())
        except ValueError as error:
            QMessageBox.warning(self, 'Calculation settings', str(error)); return
        super().accept()


class BatchExportOptions(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self); form = QFormLayout(); layout.addLayout(form)
        self.format = QComboBox(); self.format.addItem('Excel workbook (.xlsx)', 'xlsx'); self.format.addItem('CSV tables in ZIP (.zip)', 'csv_zip')
        self.destination = QComboBox(); self.destination.addItem('One combined file', 'combined'); self.destination.addItem('Separate file per case in a NEW folder', 'per_case')
        form.addRow('Format', self.format); form.addRow('Organisation', self.destination)
        self.names = QCheckBox('Include recorded case, patient/group, image, segmentation and label names'); self.names.setChecked(True)
        layout.addWidget(self.names)
        self.all_metrics = QCheckBox('All metrics calculated in the saved run'); self.all_metrics.setChecked(True); layout.addWidget(self.all_metrics)
        self.metrics = QListWidget(); self.metrics.setMaximumHeight(130); layout.addWidget(self.metrics)
        self.all_metrics.toggled.connect(lambda checked: self.metrics.setEnabled(not checked)); self.metrics.setEnabled(False)
        self.tables, self.columns = {}, {}
        for title, options, target in (('Tables', TABLES, self.tables), ('Optional columns', OPTIONAL_COLUMNS, self.columns)):
            group = QWidget(); row = QHBoxLayout(group); row.setContentsMargins(0,0,0,0)
            for key in options:
                box = QCheckBox(key); box.setChecked(True); row.addWidget(box); target[key] = box
            form.addRow(title, group)
        note = QLabel('Export uses saved results only. Missing metrics require a new calculation. Case status, IDs, units, scope, unavailable reasons and provenance are retained. Per-slice and histogram tables contain only data recorded by the run. Omitting display names is not full de-identification.')
        note.setWordWrap(True); layout.addWidget(note)
        row = QHBoxLayout(); layout.addLayout(row)
        action(row, 'Save export preset…', 'save', self.save)
        action(row, 'Open export preset…', 'open', self.load)
        self._selected = None

    def set_available(self, metrics):
        selected = self._selected if self._selected is not None else (self.selection() if self.metrics.count() else ())
        self.metrics.clear()
        for key in dict.fromkeys((*metrics, *selected)):
            item = QListWidgetItem(resolve(key).label + (' · not recorded in this run' if key not in metrics else ''))
            item.setData(Qt.ItemDataRole.UserRole, key); item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if key in selected else Qt.CheckState.Unchecked); self.metrics.addItem(item)
        self._selected = None

    def selection(self):
        return tuple(self.metrics.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.metrics.count())
            if self.metrics.item(i).checkState() == Qt.CheckState.Checked)

    def value(self):
        return StatisticsExportProfile(None if self.all_metrics.isChecked() else self.selection(),
            tuple(k for k, v in self.tables.items() if v.isChecked()), tuple(k for k, v in self.columns.items() if v.isChecked()),
            self.names.isChecked(), self.destination.currentData(), self.format.currentData())

    def restore(self, profile):
        self.all_metrics.setChecked(profile.metric_ids is None); self.names.setChecked(profile.include_names)
        self.format.setCurrentIndex(self.format.findData(profile.format)); self.destination.setCurrentIndex(self.destination.findData(profile.layout))
        for values, selected in ((self.tables, profile.tables), (self.columns, profile.columns)):
            for key, box in values.items(): box.setChecked(key in selected)
        self._selected = profile.metric_ids or ()
        self.set_available(tuple(self.metrics.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.metrics.count())))

    def save(self):
        try: preset_file(self, self.value(), kind='export')
        except ValueError as error: QMessageBox.warning(self, 'Export preset', str(error))

    def load(self):
        profile = preset_file(self, kind='export')
        if profile is not None: self.restore(profile)
