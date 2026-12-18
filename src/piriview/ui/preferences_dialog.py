"""Discardable preferences form; the application service commits approved values."""

from dataclasses import replace
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QLabel,
    QPushButton, QVBoxLayout, QCheckBox, QTabWidget, QWidget, QGridLayout, QDoubleSpinBox,
)

from piriview.preferences.models import ApplicationPreferences, OverlayColors, MeasurementAppearance
from piriview.ui.icons import set_button_icon


class PreferencesDialog(QDialog):
    def __init__(self, preferences: ApplicationPreferences,
                 commit: Callable[[ApplicationPreferences], None], parent=None, *, warning=""):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(380)
        self.draft = preferences
        self._commit = commit
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        display_page = QWidget()
        display_layout = QVBoxLayout(display_page)
        layout.addWidget(self.tabs)
        self.tabs.addTab(display_page, "Display")
        appearance = QFormLayout()
        self.theme_combo = QComboBox()
        for key in ("system", "light", "dark"):
            self.theme_combo.addItem(key.title(), key)
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(preferences.theme))
        self.theme_combo.setToolTip("Application theme; remembered between sessions and separate from project contents")
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        appearance.addRow("Theme", self.theme_combo)
        from piriview.preferences.performance import PERFORMANCE_PROFILES
        self.performance_combo = QComboBox()
        self.performance_combo.setAccessibleName('Performance/Quality')
        for profile in PERFORMANCE_PROFILES:
            self.performance_combo.addItem(profile.title(), profile)
        self.performance_combo.setCurrentIndex(self.performance_combo.findData(preferences.rendering_performance))
        self.performance_combo.setToolTip('Interactive display fidelity. CPR currently supports this policy; stationary reconstructions and measurements retain full quality.')
        self.performance_combo.currentIndexChanged.connect(self._performance_changed)
        appearance.addRow('Performance/Quality', self.performance_combo)
        display_layout.addLayout(appearance)
        group = QGroupBox("Display — crosshair and locator planes")
        form = QFormLayout(group)
        self.color_buttons = {}
        for key, title in (("crosshair", "Crosshair"), ("axial", "Axial locator"),
                           ("coronal", "Coronal locator"), ("sagittal", "Sagittal locator")):
            button = QPushButton()
            button.setAccessibleName(f"Choose {title.lower()} color")
            button.setToolTip(f"Choose {title.lower()} color (RGB)")
            button.clicked.connect(lambda _checked=False, name=key, label=title: self._choose_color(name, label))
            self.color_buttons[key] = button
            form.addRow(title, button)
        display_layout.addWidget(group)
        display_layout.addStretch()
        measurements = QGroupBox("Measurements")
        measurement_form = QFormLayout(measurements)
        self.measurement_colors = {}
        for key, title in (("color", "Line"), ("selected_color", "Selected line"), ("text_color", "Label text")):
            button = QPushButton()
            button.setAccessibleName(f"Choose measurement {title.lower()} color")
            button.setToolTip(f"Choose measurement {title.lower()} color (RGB)")
            button.clicked.connect(lambda _checked=False, name=key, label=title: self._measurement_color(name, label))
            self.measurement_colors[key] = button
            measurement_form.addRow(title, button)
        self.measurement_fields = {}
        field_grid = QGridLayout()
        for index, (key, title) in enumerate((("show_name", "Name"), ("show_note", "Note"), ("show_distance", "Distance (mm)"),
                           ("show_area", "Area (mm²)"), ("show_mean", "Mean"), ("show_sd", "Standard deviation"),
                           ("show_min", "Minimum"), ("show_max", "Maximum"), ("show_count", "Pixel count"),
                           ("show_radius", "Circle radius (mm)"), ("show_diameter", "Circle diameter (mm)"),
                           ("show_roi_dimensions", "ROI length / width (mm)"), ("show_roi_axes", "ROI length / width lines"))):
            control = QCheckBox(title)
            control.setChecked(getattr(preferences.measurements, key))
            control.setToolTip("Include when applicable in existing and new measurement labels; intensity values use the source image before W/L")
            control.toggled.connect(lambda checked, name=key: self._measurement_field(name, checked))
            self.measurement_fields[key] = control
            field_grid.addWidget(control, index//2, index%2)
        measurement_form.addRow(field_grid)
        self.fill_opacity = QDoubleSpinBox()
        self.fill_opacity.setRange(0, 50)
        self.fill_opacity.setDecimals(0)
        self.fill_opacity.setSuffix(" %")
        self.fill_opacity.setValue(preferences.measurements.fill_opacity*100)
        self.fill_opacity.setToolTip("ROI shading; contours stay visible at 0%. Does not change measured values.")
        self.fill_opacity.valueChanged.connect(lambda value: self._measurement_field("fill_opacity", value/100))
        measurement_form.addRow("ROI fill", self.fill_opacity)
        self.measurement_reset = QPushButton("Restore measurement defaults")
        set_button_icon(self.measurement_reset, "reset")
        self.measurement_reset.setToolTip("Reset measurement colors and label contents in this draft; Apply or OK to keep")
        self.measurement_reset.clicked.connect(self._reset_measurements)
        measurement_form.addRow(self.measurement_reset)
        self.tabs.addTab(measurements, "Measurements")
        from .statistics_settings import StatisticsMetricSettings
        self.statistics_settings = StatisticsMetricSettings(preferences.statistics_metrics, decimals=preferences.statistics_decimals)
        self.tabs.addTab(self.statistics_settings, "Statistics")
        self.reset_button = QPushButton("Restore default colors")
        set_button_icon(self.reset_button, "reset")
        self.reset_button.setToolTip("Restore the original colors in this dialog; Apply or OK to keep them")
        self.reset_button.clicked.connect(self._restore_defaults)
        layout.addWidget(self.reset_button)
        self.message = QLabel(warning)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                       QDialogButtonBox.StandardButton.Apply |
                                       QDialogButtonBox.StandardButton.Cancel)
        for standard, symbol in ((QDialogButtonBox.StandardButton.Ok, "check"),
                                 (QDialogButtonBox.StandardButton.Apply, "check"),
                                 (QDialogButtonBox.StandardButton.Cancel, "close")):
            set_button_icon(self.buttons.button(standard), symbol)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self._apply)
        layout.addWidget(self.buttons)
        self._refresh_colors()

    def _performance_changed(self, _index):
        self.draft = replace(self.draft, rendering_performance=self.performance_combo.currentData())

    def _theme_changed(self, _index):
        self.draft = replace(self.draft, theme=self.theme_combo.currentData())

    def _choose_color(self, key, title):
        selected = QColorDialog.getColor(QColor(getattr(self.draft.overlay_colors, key)), self,
                                         f"{title} color")
        if selected.isValid():
            self.draft = replace(self.draft, overlay_colors=replace(self.draft.overlay_colors,
                                                                  **{key: selected.name()}))
            self._refresh_colors()

    def _restore_defaults(self):
        old = self.draft.measurements
        defaults = MeasurementAppearance()
        self.draft = replace(self.draft, overlay_colors=OverlayColors(), measurements=replace(old,
                             color=defaults.color, selected_color=defaults.selected_color, text_color=defaults.text_color))
        self._refresh_colors()

    def _measurement_color(self, key, title):
        color = QColorDialog.getColor(QColor(getattr(self.draft.measurements, key)), self, f"Measurement {title.lower()} color")
        if color.isValid():
            self.draft = replace(self.draft, measurements=replace(self.draft.measurements, **{key: color.name()}))
            self._refresh_colors()

    def _measurement_field(self, key, checked):
        self.draft = replace(self.draft, measurements=replace(self.draft.measurements, **{key: checked}))

    def _reset_measurements(self):
        self.draft = replace(self.draft, measurements=MeasurementAppearance())
        for key, control in self.measurement_fields.items():
            control.setChecked(getattr(self.draft.measurements, key))
        self.fill_opacity.setValue(self.draft.measurements.fill_opacity*100)
        self._refresh_colors()

    def _refresh_colors(self):
        pairs = [(button, getattr(self.draft.overlay_colors, key)) for key, button in self.color_buttons.items()]
        pairs += [(button, getattr(self.draft.measurements, key)) for key, button in self.measurement_colors.items()]
        for button, color in pairs:
            swatch = QPixmap(20, 20)
            swatch.fill(QColor(color))
            painter = QPainter(swatch)
            painter.setPen(QColor("#808080"))
            painter.drawRect(0, 0, 19, 19)
            painter.end()
            button.setIcon(QIcon(swatch))
            button.setText(color.upper())

    def _apply(self) -> bool:
        try:
            self.draft = replace(self.draft, statistics_metrics=self.statistics_settings.selection(),
                                 statistics_decimals=self.statistics_settings.decimals.value())
            self._commit(self.draft)
        except (OSError, ValueError, TypeError) as error:
            self.message.setText(f"Preferences were not applied: {error}")
            return False
        self.message.setText("Preferences applied.")
        return True

    def _accept(self):
        if self._apply():
            self.accept()
