"""Compact per-result-row views; all changes use at most 4096 recorded bins."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox, QComboBox, QCheckBox, QLineEdit, QPushButton
from piriview.quantification.histogram_view import HistogramViewSettings, default_settings, present_histogram, summary_markers
from .icons import set_button_icon


class HistogramControls(QWidget):
    def __init__(self, result, plot, parent=None):
        super().__init__(parent)
        self.result, self.plot = result, plot
        self.key = None
        self.states = {}
        self.presentation = None
        self._loading = False
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel('Bins'))
        self.bins = QSpinBox(); self.bins.setRange(0, 4096); self.bins.setSpecialValueText('Auto')
        self.bins.setAccessibleName('Histogram bins')
        top.addWidget(self.bins)
        self.mode = QComboBox()
        for label, mode in (('Count', 'count'), ('Percent', 'percent'), ('Fraction', 'fraction'), ('Density', 'density')):
            self.mode.addItem(label, mode)
        self.mode.setAccessibleName('Histogram vertical axis')
        self.mode.setToolTip('Percent/fraction use all finite samples. Changing the view range does not change this denominator.')
        top.addWidget(self.mode)
        self.cumulative = QCheckBox('Cumulative'); top.addWidget(self.cumulative)
        self.markers = QCheckBox('Summary markers'); top.addWidget(self.markers)
        top.addStretch()
        self.reset = QPushButton('Reset / Auto'); set_button_icon(self.reset, 'reset')
        self.reset.setToolTip('Restore this row’s recorded histogram presentation')
        top.addWidget(self.reset)
        layout.addLayout(top)
        bounds = QHBoxLayout()
        self.custom = QCheckBox('Custom view range'); bounds.addWidget(self.custom)
        self.custom.setToolTip('Zoom the horizontal axis. Recorded samples, bin counts and scalar statistics stay unchanged.')
        self.low, self.high = QLineEdit(), QLineEdit()
        for field, label in ((self.low, 'Histogram minimum'), (self.high, 'Histogram maximum')):
            field.setAccessibleName(label); field.setMaximumWidth(150); field.setMaxLength(32)
            bounds.addWidget(field)
        bounds.addStretch(); layout.addLayout(bounds)
        self.message = QLabel(); self.message.setWordWrap(True); self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        for signal in (self.bins.valueChanged, self.mode.currentIndexChanged, self.cumulative.toggled, self.markers.toggled, self.custom.toggled,
                       self.low.editingFinished, self.high.editingFinished):
            signal.connect(self.changed)
        self.reset.clicked.connect(self.reset_view)

    def load(self, key):
        if key == self.key:
            return
        self.key = key
        self.restore()

    def restore(self):
        if self.key is None:
            return
        self._loading = True
        settings = self.states.get(self.key, default_settings(self.result))
        presentation = present_histogram(self.result, self.key, settings)
        h = presentation.histogram
        valid = h is not None and h.status == 'ok'
        for control in (self.bins, self.mode, self.custom, self.reset):
            control.setEnabled(valid)
        original = present_histogram(self.result, self.key).histogram
        n = len(original.counts) if valid else 0
        self.bins.setSpecialValueText(f'Auto ({n})')
        self.bins.setToolTip(f'Combine recorded adjacent bins exactly: 1–{n}. Finer bins require a new calculation.')
        self.bins.setValue(settings.bins)
        self.mode.setCurrentIndex(self.mode.findData(settings.normalization))
        self.cumulative.setChecked(settings.cumulative)
        self.cumulative.setEnabled(valid and settings.normalization != 'density')
        self.markers.setChecked(settings.markers)
        self.markers.setEnabled(valid and bool(summary_markers(self.result, self.key, presentation.unit)))
        self.custom.setChecked(settings.range is not None)
        low, high = settings.range or ((h.edges[0], h.edges[-1]) if valid else (0, 1))
        self.low.setText(f'{low:.12g}'); self.high.setText(f'{high:.12g}')
        self.low.setEnabled(valid and self.custom.isChecked()); self.high.setEnabled(valid and self.custom.isChecked())
        self._loading = False
        self.message.clear()
        self.draw(presentation)

    def changed(self, *args):
        if self._loading or self.key is None:
            return
        self.low.setEnabled(self.custom.isChecked()); self.high.setEnabled(self.custom.isChecked())
        self.cumulative.setEnabled(self.mode.currentData() != 'density')
        if self.mode.currentData() == 'density':
            self.cumulative.blockSignals(True); self.cumulative.setChecked(False); self.cumulative.blockSignals(False)
        try:
            settings = HistogramViewSettings(self.bins.value(),
                (float(self.low.text()), float(self.high.text())) if self.custom.isChecked() else None,
                self.mode.currentData(), self.cumulative.isChecked(), self.markers.isChecked())
            presentation = present_histogram(self.result, self.key, settings)
        except ValueError as error:
            self.message.setText(str(error))
            return  # Preserve the last valid plot and its export configuration.
        self.states[self.key] = settings
        self.message.clear()
        self.draw(presentation)

    def draw(self, presentation):
        self.presentation = presentation
        self.plot.view_range = presentation.settings.range
        self.plot.x_label, self.plot.y_label = presentation.unit, presentation.y_label
        self.plot.display_values = presentation.values
        self.plot.markers = presentation.markers
        h = presentation.histogram
        self.plot.set_result(h, 'No histogram recorded.' if h is None else (h.reason or '').replace('_', ' '))
        if presentation.markers:
            self.message.setText(' · '.join(f'{name}: {value:.6g}' for name, value in presentation.markers))

    def reset_view(self):
        self.states.pop(self.key, None)
        self.restore()
