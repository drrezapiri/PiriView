"""Compact source-bound analysis setup and existing result presentation helpers."""
from pathlib import Path
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QProgressBar, QSpinBox, QAbstractItemView, QFileDialog, QMessageBox,
    QScrollArea, QFrame, QTextEdit, QToolButton, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QSizePolicy, QInputDialog,
)

from piriview.quantification.registry import CT_METRICS, PET_METRICS, FILTERED_METRICS, resolve, DISTRIBUTION_METRICS, GEOMETRY_METRICS, DIMENSION_METRICS
from piriview.quantification.models import CalculationError
from piriview.ui.background import run_import_task
from piriview.ui.icons import set_button_icon
from piriview.core.quantities import value_unit_label
from piriview.quantification.units import metric_unit_label


GROUPS = (
    ("Optional source range", FILTERED_METRICS),
    ("CT range", CT_METRICS),
    ("PET", PET_METRICS),
    ("Geometry", ("region_count", "volume_mm3", "area_mm2", *GEOMETRY_METRICS)),
    ("Dimensions", ("axial_max_length_mm", "axial_perpendicular_width_mm", "axial_slice_index",
                    "coronal_max_length_mm", "coronal_perpendicular_width_mm", "coronal_slice_index",
                    "sagittal_max_length_mm", "sagittal_perpendicular_width_mm", "sagittal_slice_index",
                    "obb_long_axis_mm", "obb_intermediate_axis_mm", "obb_short_axis_mm")),
    ("Distribution", DISTRIBUTION_METRICS),
    ("Sampling", ("sample_count", "finite_count", "excluded_count", "out_of_coverage_count")),
    ("Values", ("mean", "minimum", "maximum", "sd_population", "variance_population",
                "median", "p05", "p25", "p75", "p95", "iqr")),
)

REASONS = {
    "collection_full": "Result calculated but not saved in Results: collection limit reached. Remove an entry, then export or calculate again.",
    "no_source": "No scalar source selected",
    "nearest_label_plane_lattice_v1": "Plane area depends on sampling resolution",
    "empty_region": "Selected segment is empty",
    "no_finite_samples": "No finite source values",
    "resource_limit": "The selected data exceed a statistics memory or detail safety limit",
    "numeric_precision_unsupported": "Source integers exceed exact numerical precision",
    "numeric_range_unsupported": "Source range cannot form stable histogram bins",
    "grid_mismatch": "Mask and source are not on the same native grid",
    "stale_inputs": "Inputs changed before the result was ready",
    "selection_changed": "Selection changed",
    "superseded": "Replaced by a newer calculation",
    "cancelled": "Calculation cancelled",
    "calculation_failed": "Calculation failed",
    "incomplete_coverage": "Region extends beyond complete image support",
    "not_applicable_to_scope": "Not applicable to this scope",
}


def _reason(value):
    return REASONS.get(value, str(value or "Unavailable").replace("_", " ").capitalize())


def _value(value):
    if value is None:
        return "—"
    if type(value) is int:
        return f"{value:,}"
    return f"{value:.8g}"


def _unit(value):
    return {"mm3": "mm³", "mm2": "mm²", "pixel": "pixels", "voxel": "voxels", "source_value": "source values",
            "source_value^2": "source values²", "index_0": "0-based index"}.get(
                value, value[:-2] + "²" if value.endswith("^2") else value)


def _index_of(combo, value):
    return next((index for index in range(combo.count()) if combo.itemData(index) == value), -1)


def _cell_text(value):
    return str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")


def _scope_text(scope):
    if scope.kind == "oblique_plane":
        from piriview.quantification.exporting import scope_name
        return scope_name(scope)
    if scope.kind == "volume":
        return "Whole volume"
    if scope.kind.startswith("native_"):
        axis = {"z": "Axial", "y": "Coronal", "x": "Sagittal"}[scope.axis]
        indices = scope.indices
        return (f"{axis} · slice {indices[0]+1}" if scope.kind == "native_slice" else
                f"{axis} · stack {indices[0]+1}–{indices[-1]+1}")
    return ("Saved ROI · plane" if scope.slab_mode == "Off" else
            f"Saved ROI · {scope.slab_mode} {scope.slab_thickness_mm:g} mm · 2D")


class HistogramView(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.view_range = None
        self.message = "Calculate with a scalar source to show the histogram."
        self.setMinimumHeight(165)
        self.setAccessibleName("Source-value histogram")

    def set_result(self, result=None, message="", normalization="count"):
        self.result, self.message, self.normalization = result, message, normalization
        self.update()

    def set_range(self, low, high):
        self.view_range = (low,high) if low < high else None
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        labeled = bool(getattr(self, 'x_label', ''))
        area = self.rect().adjusted(60 if labeled else 8, 12, -12, -48 if labeled else -24)
        result = self.result
        if result is None or result.status != "ok" or not result.counts:
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(self.rect().adjusted(8, 8, -8, -8), Qt.AlignmentFlag.AlignCenter |
                             Qt.TextFlag.TextWordWrap, self.message or _reason(result.reason))
            return
        values = {"count": result.counts, "fraction": result.fractions, "density": result.densities,
                  "cumulative": result.cumulative_fractions}.get(getattr(self, "normalization", "count"), result.counts)
        values = getattr(self, 'display_values', values)
        values = tuple(value or 0 for value in values)
        maximum = max(values) or 1
        xmin,xmax = self.view_range or (result.edges[0], result.edges[-1])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().highlight())
        for index, count in enumerate(values):
            left,right = max(xmin,result.edges[index]),min(xmax,result.edges[index+1])
            if right <= left: continue
            height = area.height() * count / maximum
            x = area.left()+area.width()*(left-xmin)/(xmax-xmin)
            width = area.width()*(right-left)/(xmax-xmin)
            painter.drawRect(int(x), int(area.bottom() - height), max(1,int(width+.5)), int(height))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawLine(area.bottomLeft(), area.bottomRight())
        for index, (label, value) in enumerate(getattr(self, 'markers', ())):
            if xmin <= value <= xmax:
                x = int(area.left()+area.width()*(value-xmin)/(xmax-xmin))
                painter.setPen(QPen(self.palette().color(self.foregroundRole()), 1, Qt.PenStyle.DashLine))
                painter.drawLine(x, area.top(), x, area.bottom())
                painter.drawText(x+3, area.top()+12*(1+index%3), label)
        painter.setPen(self.palette().color(self.foregroundRole()))
        low, high = f"{xmin:.5g}", f"{xmax:.5g}"
        baseline = area.bottom() + 18
        painter.drawText(area.left(), baseline, low)
        painter.drawText(area.right()-painter.fontMetrics().horizontalAdvance(high), baseline, high)
        if labeled:
            painter.drawText(area.left(), self.height()-5, self.x_label)
            painter.drawText(area.left(), area.top()+12, f'{maximum:.4g}')
            painter.save()
            painter.translate(16, area.center().y())
            painter.rotate(-90)
            label = getattr(self, 'y_label', 'Count')
            painter.drawText(-painter.fontMetrics().horizontalAdvance(label)//2, 0, label)
            painter.restore()


class StatisticsPalette(QWidget):
    def __init__(self, controller, worker, parent=None):
        super().__init__(parent)
        from .statistics_controls import Section, RegionSelector
        self.controller, self.worker = controller, worker
        self.run_id = self.last_result = self._captured_plane = None
        self._results_window = None
        self._source_initialized = False
        self._refreshing = False
        self._metric_signature = None
        self.metric_checks = {}
        self._preference_metrics = controller.user_preferences().statistics_metrics
        self._applying_preset = False
        self._active_preset = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setup_scroll = QScrollArea()
        self.setup_scroll.setWidgetResizable(True)
        self.setup_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.setup_scroll.setMinimumSize(0, 0)
        body = QWidget()
        content = QVBoxLayout(body)
        content.setContentsMargins(0, 0, 0, 0)
        states = dict(controller.user_preferences().statistics_sections)
        self.sections = {key: Section(title, states.get(key, True))
                         for key, title in (('source', 'Source'), ('region', 'Region'), ('metrics', 'Metrics'))}
        for section in self.sections.values():
            content.addWidget(section)
        self.source = QComboBox()
        self.source.setAccessibleName('Statistics source')
        self.source.setToolTip('One image series or fusion. Changing source clears the captured slice.')
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.setMinimumContentsLength(8)
        self.source.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.sections['source'].body_layout.addWidget(self.source)
        self.comparison_label = QLabel('Compare with (same physical region)')
        self.comparison_label.setWordWrap(True)
        self.compare_sources = RegionSelector('Compare with sources')
        set_button_icon(self.compare_sources, 'layout_pair')
        self.compare_sources.setAccessibleName('Compare with sources')
        self.compare_sources.setToolTip('Measure the same ROI or segmentation in compatible original sources. No region is copied.')
        self.sections['source'].body_layout.addWidget(self.comparison_label)
        self.sections['source'].body_layout.addWidget(self.compare_sources)
        self.material_status = QLabel()
        self.material_status.setWordWrap(True)
        self.material_status.setTextFormat(Qt.TextFormat.PlainText)
        self.material_status.hide()
        self.sections['source'].body_layout.addWidget(self.material_status)
        self.calibration_status = QPushButton('Quantitative calibration…')
        set_button_icon(self.calibration_status, 'preferences')
        self.calibration_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.calibration_status.clicked.connect(self._review_calibration)
        self.sections['source'].body_layout.addWidget(self.calibration_status)
        self.region_kind = QComboBox()
        self.region_kind.addItem('Segment(s)', 'segments')
        self.region_kind.addItem('ROI(s)', 'measurement')
        self.region_kind.setAccessibleName('Statistics region type')
        self.segments = RegionSelector('Segments')
        self.rois = RegionSelector('ROIs')
        self.scope = QComboBox()
        self.scope.addItem('Whole volume', 'volume')
        self.scope.addItem('Captured slice', 'oblique_plane')
        self.scope.setAccessibleName('Segment extent')
        self.scope.setToolTip('Whole volume uses the entire 3D mask. Captured slice uses a frozen physical plane.')
        region = self.sections['region'].body_layout
        region.addWidget(self.region_kind)
        region.addWidget(self.segments)
        region.addWidget(self.rois)
        region.addWidget(self.scope)
        self.plane_controls = QWidget()
        plane_layout = QVBoxLayout(self.plane_controls)
        plane_layout.setContentsMargins(0, 0, 0, 0)
        self.capture_plane_button = QPushButton('Capture slice')
        set_button_icon(self.capture_plane_button, 'copy')
        self.capture_plane_button.setToolTip('Freeze the selected viewer cell and exact plane. Select a source cell with Slab off.')
        self.plane_summary = QLabel('No slice captured')
        self.plane_summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        plane_layout.addWidget(self.capture_plane_button)
        plane_layout.addWidget(self.plane_summary)
        region.addWidget(self.plane_controls)
        self.metric_body = self.sections['metrics'].body_layout
        self.details_button = QPushButton('Details / Debug…')
        set_button_icon(self.details_button, 'preferences')
        self.details_button.setToolTip('Source units, calibration, geometry, unavailable metrics and calculation details')
        content.addWidget(self.details_button)
        content.addStretch(1)
        self.setup_scroll.setWidget(body)
        layout.addWidget(self.setup_scroll, 1)
        # Footer is outside the scrolling setup body.
        self.footer = QWidget()
        footer = QVBoxLayout(self.footer)
        footer.setContentsMargins(0, 3, 0, 0)
        actions = QHBoxLayout()
        self.calculate_button = QPushButton('Run')
        set_button_icon(self.calculate_button, 'stats')
        self.calculate_button.setToolTip('Calculate the selected regions and metrics')
        self.cancel_button = QToolButton()
        self.cancel_button.setText('Cancel')
        set_button_icon(self.cancel_button, 'close', icon_only=True)
        self.cancel_button.setToolTip('Cancel the active calculation safely')
        self.history_button = QPushButton('Open results')
        set_button_icon(self.history_button, 'stats')
        self.history_button.setToolTip('Open recorded results, history and export')
        for button in (self.calculate_button, self.cancel_button, self.history_button):
            actions.addWidget(button)
        footer.addLayout(actions)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setMaximumHeight(16)
        footer.addWidget(self.progress)
        self.status = QLabel('Select a region')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status.setMaximumHeight(42)
        footer.addWidget(self.status)
        layout.addWidget(self.footer)
        # Keep the existing downstream presentation/export API, out of setup.
        self.result_context = QLabel(self)
        self.table = QTreeWidget(self)
        self.table.setColumnCount(4)
        self.table.setHeaderLabels(('Measure', 'Value', 'Unit', 'Status'))
        self.histogram_label = QLabel(self)
        self.histogram = HistogramView(self)
        self.copy_button = QPushButton('Copy table', self)
        self.export_button = QPushButton('Export…', self)
        self.expand_button = QPushButton('Expand table…', self)
        for control in (self.result_context, self.table, self.histogram_label, self.histogram,
                        self.copy_button, self.export_button, self.expand_button):
            control.hide()
        from .statistics_clinical import ClinicalControls
        self.clinical = ClinicalControls(self)
        self.clinical.hide()
        self.preset_controls = QWidget(self)
        preset_layout = QVBoxLayout(self.preset_controls)
        self.presets = QComboBox()
        self.presets.setAccessibleName('Project statistics preset')
        preset_layout.addWidget(self.presets)
        self.save_preset_button = QPushButton('Save preset…')
        self.remove_preset_button = QPushButton('Remove preset')
        for button, icon in ((self.save_preset_button, 'save'), (self.remove_preset_button, 'clear')):
            set_button_icon(button, icon)
            preset_layout.addWidget(button)
        self.save_preset_button.setToolTip('Save current single-source metric and histogram settings without patient selections')
        self.remove_preset_button.setToolTip('Remove this project preset; retained results stay intact')
        self.presets.activated.connect(self._apply_preset)
        self.save_preset_button.clicked.connect(self.save_preset)
        self.remove_preset_button.clicked.connect(self.remove_preset)
        self.preset_controls.hide()
        self.clinical.changed.connect(self._settings_changed)
        self.clinical.review.connect(self._review_calibration)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.compare_sources.changed.connect(self._comparison_changed)
        self.region_kind.currentIndexChanged.connect(self._extent_changed)
        self.scope.currentIndexChanged.connect(self._extent_changed)
        self.segments.changed.connect(self._selection_changed)
        self.rois.changed.connect(self._extent_changed)
        self.capture_plane_button.clicked.connect(self._capture_plane)
        self.calculate_button.clicked.connect(self.calculate)
        self.cancel_button.clicked.connect(self.cancel)
        self.history_button.clicked.connect(self.show_history)
        self.details_button.clicked.connect(self.show_details)
        self.copy_button.clicked.connect(self.copy_table)
        self.export_button.clicked.connect(lambda: self.export_result())
        for key, section in self.sections.items():
            section.toggled.connect(lambda value, key=key: self._remember_section(key, value))
        self.worker.changed.connect(self.on_status)
        self.refresh()
        self._clear('Select a region')
        self._update_controls()

    def _remember_section(self, key, expanded):
        preferences = self.controller.user_preferences()
        values = dict(preferences.statistics_sections)
        values[key] = expanded
        try:
            self.controller.set_user_preferences(replace(preferences, statistics_sections=tuple(values.items())))
        except (ValueError, OSError) as error:
            self.status.setText('Could not save preferences')
            self.status.setToolTip(str(error))

    def _kind(self):
        return 'measurement' if self.region_kind.currentData() == 'measurement' else self.scope.currentData()

    def _metric_scope(self):
        if self._kind() != 'measurement':
            return self._kind()
        selected = set(self.rois.selected())
        return 'measurement_slab' if any(item.annotation_id in selected and item.view.display.slab_mode != 'Off'
            for item in self.controller.measurements.records()) else 'measurement_plane'

    def _source_ids(self):
        from piriview.app.statistics import source_ids
        return (*source_ids(self.controller.imaging, self.source.currentData()),
                *self.compare_sources.selected()) if self.source.currentData() else ()

    def _resolve_comparison_sources(self, *, reset=False):
        from piriview.app.statistics_setup import comparison_sources
        options = comparison_sources(self.controller.imaging, self.source.currentData())
        self.compare_sources.set_choices(options, () if reset else self.compare_sources.selected())
        self._comparison_caption()
        self.compare_sources.setVisible(bool(options))
        self.comparison_label.setVisible(bool(options))

    def _comparison_changed(self):
        if self._refreshing:
            return
        self._active_preset = None
        self._comparison_caption()
        self._rebuild_metrics()
        self._selection_changed()

    def _comparison_caption(self):
        count = len(self.compare_sources.selected())
        self.compare_sources.setText(f'{count} additional source' + ('s' if count != 1 else '') if count else 'Choose sources…')

    def refresh(self, message=None, *, reset_inputs=False):
        from piriview.app.statistics_selection import source_choices
        if self._refreshing:
            return
        self._refreshing = True
        try:
            previous = self.source.currentData()
            if reset_inputs:
                self._active_preset = None
                self._source_initialized = False
                self._captured_plane = None
            self.source.blockSignals(True)
            self.source.clear()
            self.source.addItem('Select source', None)
            for item in source_choices(self.controller.imaging):
                if item.dataset_id is not None:
                    self.source.addItem(item.title, item.dataset_id)
                    self.source.setItemData(self.source.count()-1, item.unit_label, Qt.ItemDataRole.ToolTipRole)
            if not self._source_initialized:
                cell = self.controller.navigation.active_cell_id()
                context = self.controller.navigation.context(cell) if cell is not None else None
                previous = (context or {}).get('dataset_id')
            index = self.source.findData(previous)
            self.source.setCurrentIndex(max(0, index))
            self.source.blockSignals(False)
            changed = reset_inputs or previous != self.source.currentData()
            if changed:
                self._captured_plane = None
            self._resolve_comparison_sources(reset=changed)
            self._resolve_regions(defaults=changed or not self._source_initialized)
            self._source_initialized = self.source.currentData() is not None
            self._rebuild_metrics()
            self._refresh_presets()
        finally:
            self._refreshing = False
        if message:
            self._selection_changed()
        else:
            self._update_controls()

    def showEvent(self, event):
        super().showEvent(event)
        # Opening the palette resolves current editing context once.
        before = (self.region_kind.currentData(), self.segments.selected(), self.rois.selected())
        self._resolve_regions(defaults=True)
        if before != (self.region_kind.currentData(), self.segments.selected(), self.rois.selected()):
            self._extent_changed()
        else:
            self._update_controls()

    def _resolve_regions(self, *, defaults=False):
        from piriview.app.statistics_setup import regions_for
        choices = regions_for(self.controller.imaging, self.controller.segmentation,
                              self.controller.measurements, self.source.currentData())
        segments, rois = self.segments.selected(), self.rois.selected()
        if defaults:
            segments = (choices.preferred_segment,) if choices.preferred_segment else ()
            rois = (choices.preferred_roi,) if choices.preferred_roi else ()
            self.region_kind.blockSignals(True)
            self.region_kind.setCurrentIndex(1 if rois else 0)
            self.region_kind.blockSignals(False)
        self.segments.set_choices(choices.segments, segments)
        self.rois.set_choices(choices.rois, rois)

    def _source_changed(self):
        self._active_preset = None
        self._source_initialized = self.source.currentData() is not None
        self._captured_plane = None
        self._resolve_comparison_sources(reset=True)
        from piriview.quantification.clinical import ClinicalOptions
        self.clinical.blockSignals(True)
        self.clinical.restore(ClinicalOptions(), ())
        self.clinical.blockSignals(False)
        self._resolve_regions(defaults=True)
        self._rebuild_metrics(force=True)
        self._selection_changed()

    def _extent_changed(self):
        if self._refreshing:
            return
        self._active_preset = None
        self._rebuild_metrics()
        self._selection_changed()

    def on_navigation(self, event):
        # The first loaded view can seed an empty form; scrolling never changes a capture.
        if not self._source_initialized and event.topic in ('series_assigned', 'active_cell_changed'):
            self.refresh()
        self._update_controls()

    def _capture_plane(self):
        from piriview.app.statistics_selection import capture_plane
        try:
            plane = capture_plane(self.controller.imaging, self.controller.navigation,
                                  self.controller.navigation.active_cell_id())
            if plane.reference_id != self.controller.imaging.reference_id(self.source.currentData()):
                raise ValueError('Select a cell showing this source')
            self._captured_plane = plane
            self._selection_changed()
        except (ValueError, KeyError) as error:
            self.status.setText(str(error))
            self.status.setToolTip(str(error))

    def _rebuild_metrics(self, *, force=False):
        from .statistics_controls import Section
        from piriview.app.statistics_setup import metric_choices, default_metrics, metric_profile
        ids, scope = self._source_ids(), self._metric_scope()
        sources = tuple(self.controller.imaging.loaded_dataset(i) for i in ids)
        signature = (scope, tuple((i, s.modality, s.value_semantics, s.quantitative_calibration) for i, s in zip(ids, sources)))
        self._update_calibration_status(sources)
        if signature == self._metric_signature and not force:
            return
        self._metric_signature = signature
        while self.metric_body.count():
            widget = self.metric_body.takeAt(0).widget()
            if widget:
                widget.hide()
                widget.deleteLater()
        self.metric_checks = {}
        preferences = self.controller.user_preferences()
        common = {'mean', 'median', 'sd_population', 'minimum', 'maximum', 'volume_mm3', 'area_mm2',
                  'suvbw_mean', 'suvbw_max', 'suvbw_peak'}
        for identity, source in zip(ids, sources):
            from piriview.imaging.calibration import calibration_matches_modality
            unit = value_unit_label(source.value_semantics) if calibration_matches_modality(source.modality, source.quantitative_calibration) else 'Review calibration'
            title = QLabel((source.description if len(ids) > 1 else source.modality or 'Image') + ' · ' + unit)
            title.setTextFormat(Qt.TextFormat.PlainText)
            title.setToolTip(source.description)
            title.setWordWrap(True)
            self.metric_body.addWidget(title)
            more = Section('More', dict(preferences.statistics_sections).get('more', False))
            selected = default_metrics(source, scope, preferences)
            checks = {}
            for key in metric_choices(source, scope):
                definition = resolve(key)
                label = definition.label
                check = QCheckBox(label)
                check.setToolTip(definition.definition)
                check.setAccessibleName(source.description + ': ' + label)
                check.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                check.setChecked(key in selected)
                checks[key] = check
                (self.metric_body if key in common else more.body_layout).addWidget(check)
                check.toggled.connect(lambda _, identity=identity: self._metrics_changed(identity))
            self.metric_body.addWidget(more)
            more.toggled.connect(lambda expanded: self._remember_section('more', expanded))
            self.metric_checks[identity] = checks

    def _metrics_changed(self, identity):
        self._active_preset = None
        from piriview.app.statistics_setup import metric_profile
        preferences = self.controller.user_preferences()
        values = dict(preferences.statistics_setup_metrics)
        key = metric_profile(self.controller.imaging.loaded_dataset(identity)) + ':' + self._metric_scope()
        values[key] = tuple(k for k, check in self.metric_checks[identity].items() if check.isChecked())
        try:
            self.controller.set_user_preferences(replace(preferences, statistics_setup_metrics=tuple(values.items())))
        except (ValueError, OSError) as error:
            self.status.setToolTip(str(error))
        self._selection_changed()

    def _bindings(self):
        from piriview.app.statistics_setup import setup_bindings
        bindings = setup_bindings(self.controller.imaging, self.controller.segmentation, self.controller.measurements,
            self.source.currentData(), self.segments.selected(), self.rois.selected(), self._kind(), self._captured_plane,
            tuple((i, tuple(k for k, check in checks.items() if check.isChecked())) for i, checks in self.metric_checks.items()),
            self.clinical.options(), compare_with=self.compare_sources.selected())
        from piriview.quantification.history import requests_for, selection_key
        key = selection_key(bindings, inputs_only=True)
        prior = next((e.result for e in reversed(self.controller.statistics.archive.records)
                      if selection_key(requests_for(e.result), inputs_only=True) == key), None)
        if self._active_preset is not None:
            preset = self._active_preset
            return tuple(replace(b, preset_id=preset.preset_id, preset_version=preset.version,
                histogram=replace(b.histogram, bin_count=preset.histogram_bins, normalization=preset.histogram_normalization)) for b in bindings)
        if prior is not None:
            bindings = tuple(replace(b, histogram=prior.spec.histogram) for b in bindings)
        return bindings

    def _update_controls(self):
        roi = self._kind() == 'measurement'
        self.segments.setVisible(not roi)
        self.rois.setVisible(roi)
        self.scope.setVisible(not roi)
        self.plane_controls.setVisible(self._kind() == 'oblique_plane')
        plane = self._captured_plane
        self.capture_plane_button.setText('Recapture' if plane else 'Capture slice')
        self.plane_summary.setText(f'{plane.orientation.capitalize()} · #{plane.slice_index+1} · C{plane.cell_id+1}' if plane else 'No slice captured')
        self.plane_summary.setToolTip(repr(plane) if plane else 'Select a viewer cell, then capture')
        self.sections['source'].set_summary(self.source.currentText() if self.source.currentData() else 'None')
        selector = self.rois if roi else self.segments
        self.sections['region'].set_summary(selector.text() + ('' if roi else ' · ' + self.scope.currentText()))
        count = sum(check.isChecked() for checks in self.metric_checks.values() for check in checks.values())
        self.sections['metrics'].set_summary(f'{count} selected')
        try:
            from piriview.app.statistics_setup import validate_setup
            validate_setup(self.controller.imaging, self.controller.segmentation,
                           self.controller.measurements, self._bindings())
            reason = ''
        except (ValueError, KeyError) as error:
            reason = str(error)
        self.calculate_button.setEnabled(not reason and self.controller.statistics.accepts_run)
        self.calculate_button.setToolTip(reason or 'Run the selected analysis')
        self.history_button.setEnabled(bool(self.last_result or self.controller.statistics.archive.records))

    def _selection_changed(self):
        if self._refreshing:
            return
        self.controller.detach_statistics_selection()
        if self.run_id is not None:
            try:
                if self.controller.statistics.status(self.run_id).state in ('queued', 'running', 'cancelling'):
                    self._update_controls()
                    return  # Edits configure the next Run; keep this job's footer.
            except KeyError:
                pass
        self.run_id = None
        self._clear('Ready' if self.source.currentData() else 'Select a source')
        self._restore_matching()
        self._update_controls()
        if not self.calculate_button.isEnabled() and not self.controller.statistics.busy:
            self.status.setText(self.calculate_button.toolTip())

    def _settings_changed(self):
        if not self._applying_preset:
            self._active_preset = None
            self._selection_changed()

    def _clear(self, message):
        self.last_result = None
        self.table.clear()
        for button in (self.copy_button, self.export_button, self.expand_button, self.cancel_button):
            button.setEnabled(False)
        self.cancel_button.hide()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        self.status.setText(message)
        self.result_context.clear()
        self.histogram_label.setText('Histogram · 64 equal-width bins')
        self.histogram.set_result(message='Run statistics to show the histogram.')

    def _restore_matching(self):
        try:
            result = self.controller.statistics.matching_result(self._bindings())
            if result is not None:
                self._show_result(result, True)
        except (ValueError, KeyError):
            pass

    def preferences_changed(self):
        if self._results_window is not None:
            self._results_window.sync()
        current = self.controller.user_preferences().statistics_metrics
        if current != self._preference_metrics:
            self._preference_metrics = current
            # Explicit shared preferences remain an input, filtered per component.
            for checks in self.metric_checks.values():
                for key, check in checks.items():
                    check.blockSignals(True)
                    check.setChecked(key in current)
                    check.blockSignals(False)
            for identity in self.metric_checks:
                self._metrics_changed(identity)

    def show_details(self):
        from piriview.app.statistics_setup import metric_choices
        dialog = QDialog(self)
        dialog.setWindowTitle('Statistics details')
        layout = QVBoxLayout(dialog)
        text = QTextEdit()
        text.setReadOnly(True)
        lines = []
        if self.run_id is not None:
            try:
                job = self.controller.statistics.status(self.run_id)
                lines.append(f'Run: {job.run_id}\nState: {job.state}\nReason: {job.reason or "None"}')
            except KeyError:
                pass
        for identity in self._source_ids():
            source = self.controller.imaging.loaded_dataset(identity)
            lines.extend((source.description, f'Modality: {source.modality}', f'Units: {source.value_semantics}',
                          f'Calibration: {source.quantitative_calibration}', f'Geometry: {source.mpr_geometry}'))
            allowed = metric_choices(source, self._metric_scope())
            from piriview.quantification.registry import definitions
            lines.append('Unavailable for this source/calibration/extent: ' + ', '.join(d.label for d in definitions() if d.metric_id not in allowed))
        for identity, _ in self.segments.selected():
            item = self.controller.segmentation.get(identity)
            lines.append(f'Segmentation {item.name}: shape {item.values.shape}, affine {item.affine}')
        for identity in self.rois.selected():
            item = self.controller.measurements.acquire_quantitative_snapshot(identity, self.controller.measurements.revision).item
            lines.append(f'ROI {item.name}: {item.view}')
        lines.extend((f'Captured plane: {self._captured_plane}', self.result_context.text(), self.status.text()))
        text.setPlainText('\n\n'.join(lines))
        layout.addWidget(text, 1)
        # Reuse existing range/threshold and calibration controls in technical details.
        self.clinical.blockSignals(True)
        self.clinical.set_sources(tuple(self.controller.imaging.loaded_dataset(i) for i in self._source_ids()))
        selected = {k for checks in self.metric_checks.values() for k, check in checks.items() if check.isChecked()}
        self.clinical.ct.setChecked(bool(selected.intersection(CT_METRICS)))
        self.clinical.pet.setChecked(bool(selected.intersection(PET_METRICS)))
        self.clinical.form.setRowVisible(self.clinical.ct, False)
        self.clinical.form.setRowVisible(self.clinical.pet, False)
        self.clinical.blockSignals(False)
        self._refresh_presets()
        self.save_preset_button.setEnabled(len(self._source_ids()) == 1 and self.calculate_button.isEnabled())
        self.preset_controls.setParent(dialog)
        layout.addWidget(self.preset_controls)
        self.preset_controls.show()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.clinical)
        self.clinical.show()
        layout.addWidget(scroll)
        dialog.resize(620, 650)
        try:
            dialog.exec()
        finally:
            self.preset_controls.setParent(self)
            self.preset_controls.hide()
            scroll.takeWidget()
            self.clinical.setParent(self)
            self.clinical.hide()
            dialog.deleteLater()

    def _refresh_presets(self):
        previous = self._active_preset.preset_id if self._active_preset else None
        self.presets.blockSignals(True)
        self.presets.clear()
        self.presets.addItem('Custom / source defaults', None)
        for preset in self.controller.statistics.archive.presets:
            self.presets.addItem(preset.name, preset.preset_id)
        self.presets.setCurrentIndex(max(0, self.presets.findData(previous)))
        self.presets.blockSignals(False)

    def _apply_preset(self):
        preset = next((p for p in self.controller.statistics.archive.presets if p.preset_id == self.presets.currentData()), None)
        if preset is None:
            self._active_preset = None
            self._rebuild_metrics(force=True)
            self._selection_changed()
            return
        if preset.scope not in ('volume', 'oblique_plane', 'measurement'):
            self.status.setText('Native slice/range presets remain available in Batch Statistics')
            return
        self._applying_preset = True
        try:
            self.region_kind.setCurrentIndex(1 if preset.scope == 'measurement' else 0)
            if preset.scope != 'measurement':
                self.scope.setCurrentIndex(self.scope.findData(preset.scope))
            from piriview.quantification.registry import DEFAULT_METRICS, DIMENSION_METRICS
            from piriview.quantification.clinical import ClinicalOptions
            keys = preset.metric_ids or tuple(k for k in DEFAULT_METRICS if preset.include_dimensions or k not in DIMENSION_METRICS)
            for checks in self.metric_checks.values():
                for key, check in checks.items():
                    check.blockSignals(True)
                    check.setChecked(key in keys)
                    check.blockSignals(False)
            options = ClinicalOptions.from_record(preset.clinical_options) if preset.clinical_options else ClinicalOptions()
            if options.method == 'clinical_v1':
                options = replace(options, method='clinical_v2')
            self.clinical.restore(options, keys)
            self._active_preset = preset
        finally:
            self._applying_preset = False
        self._selection_changed()

    def save_preset(self):
        if len(self._source_ids()) != 1:
            self.status.setText('Component metric preferences are remembered automatically')
            return
        name, ok = QInputDialog.getText(self, 'Save statistics preset', 'Preset name:')
        if not ok:
            return
        try:
            bindings = self._bindings()
            histogram = bindings[0].histogram
            preset = self.controller.statistics.save_preset(name, self._kind(), 'z', 0, 0, False,
                self.controller.current_user, metric_ids=tuple(m.metric_id for m in bindings[0].volume.metrics),
                histogram_bins=histogram.bin_count, histogram_normalization=histogram.normalization,
                clinical_options=self.clinical.options().record())
            self._refresh_presets()
            self.presets.setCurrentIndex(self.presets.findData(preset.preset_id))
            self._active_preset = preset
        except (ValueError, KeyError) as error:
            self.status.setText(str(error))

    def remove_preset(self):
        identity = self.presets.currentData()
        if identity:
            self.controller.statistics.remove_preset(identity)
            self._active_preset = None
            self._refresh_presets()
            self._selection_changed()

    def calculate(self):
        try:
            bindings = self._bindings()
            self.run_id = self.worker.submit(bindings, self.controller.current_user,
                selection_generation=self.controller.statistics_selection_generation, new_snapshot=True)
            self.table.clear()
            self.last_result = None
            self.copy_button.setEnabled(False)
            self.export_button.setEnabled(False)
            self.expand_button.setEnabled(False)
            self.cancel_button.setEnabled(True)
            self.cancel_button.show()
            self.progress.setVisible(True)
            self.progress.setRange(0, 0)
            self.status.setText("Queued…")
            self._update_controls()
            self.histogram.set_result(message="Calculating histogram…" if self.source.currentData() else
                                      "Geometry-only calculation has no histogram.")
        except CalculationError as error:
            self._clear(_reason(error.reason))
        except (KeyError, ValueError) as error:
            self._clear(str(error))

    def cancel(self):
        if self.run_id is not None:
            self.controller.statistics.cancel(self.run_id)
            self.status.setText("Cancelling…")
            self.progress.setRange(0, 0)
            self.cancel_button.setEnabled(False)
        self.cancel_button.hide()
        self._update_controls()
        if not self.controller.statistics.busy:
            self.status.setText('Cancelled')

    def on_status(self, status):
        if status.run_id != self.run_id:
            self._update_controls()
            return
        busy = status.state in ('queued', 'cancelling') or status.state == 'running' and status.progress == 0
        self.progress.setRange(0, 0 if busy else 100)
        if not busy:
            self.progress.setValue(min(99, round(status.progress * 100)) if status.state != "succeeded" else 100)
        self.cancel_button.setEnabled(status.state in ("queued", "running"))
        self.cancel_button.setVisible(status.state in ("queued", "running", "cancelling"))
        if status.state == "queued":
            self.status.setText("Queued…")
            self._update_controls()
        elif status.state == "running":
            self.status.setText("Calculating…" + (" reused cached numerical data" if status.cache_hit else ""))
        elif status.state == "cancelling":
            self.status.setText("Cancelling…")
        elif status.state == "succeeded":
            self._show_result(self.controller.statistics.result(status.run_id), status.cache_hit)
            if self._results_window is not None:
                self._results_window.sync(focus_run=status.run_id)
            if status.reason:
                self.status.setText(_reason(status.reason))
        else:
            self.progress.setVisible(False)
            self.status.setText(_reason(status.reason))
            self.histogram.set_result(message=_reason(status.reason))

        self._update_controls()

    def _show_result(self, result, cache_hit):
        self.last_result = result
        self.table.clear()
        self._populate_table(self.table, result)
        self.copy_button.setEnabled(True)
        self.export_button.setEnabled(True)
        self.expand_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.cancel_button.hide()
        self.progress.setValue(100)
        self.progress.setVisible(False)
        suffix = " · reused saved result" if cache_hit else ""
        caption = _scope_text(result.spec.scopes[0]) if len(result.spec.bindings) == 1 else f"{len(result.spec.bindings)} region/scope rows"
        source_name = " · ".join(dict(result.source_metadata).values()) or "Geometry only"
        region_name = (next(iter(dict(result.region_metadata).values())) if len(result.spec.regions) == 1 else
                       f"{len(result.spec.regions)} separate regions")
        from piriview.quantification.exporting import calculation_time
        self.result_context.setTextFormat(Qt.TextFormat.PlainText)
        self.result_context.setText(f"Series: {source_name}\nRegion: {region_name}\nScope: {caption}\nCalculated: {calculation_time(result.finished_at)}")
        from piriview.quantification.clinical import recorded_clinical
        text=self.result_context.text()
        seen=set()
        for (source,region,scope),clinical in recorded_clinical(result.spec).items():
            identity=(source,clinical.record())
            if identity in seen:continue
            seen.add(identity)
            o=clinical.options
            source_name=dict(result.source_metadata).get(source,'Source')
            details=[]
            keys={m.metric_id for m in result.metrics if m.source_key==source and m.region_key==region and m.scope_id==scope}
            calibration=clinical.calibration
            if keys.intersection(CT_METRICS) and calibration and calibration.kind=='ct_hu':
                details.append(f'CT range [{o.ct_low:g}, {o.ct_high:g}] HU')
            if keys.intersection(PET_METRICS) and calibration and calibration.kind=='pet_suvbw':
                rule={'selected_region':'entire segmentation','absolute_suv':f'SUV at least {o.pet_threshold:g}',
                      'percent_max':f'at least {o.pet_threshold:g}% of segmentation SUVmax'}[o.pet_region]
                details.append('PET uptake volume: '+rule)
            if clinical.source_range:
                low,high,unit=clinical.source_range
                details.append(f'Additional filtered results: [{low:g}, {high:g}] '+('original source units' if unit=='source' else unit))
            if details:text+='\n'+source_name+': '+'; '.join(details)
        if recorded_clinical(result.spec):text+='\nWhole-segmentation statistics and original-unit histograms remain unfiltered.'
        self.result_context.setText(text)
        if "spatial_sampling_v1" in dict(result.spec.extensions):
            self.result_context.setText(self.result_context.text() + "\nSampling: linear image values; complete coverage required")
        freshness = self.controller.statistics.freshness(result.run_id)
        self.status.setText(f"{freshness.capitalize()} result · {caption}{suffix}" +
                            (" · " + "; ".join(_reason(w) for w in result.warnings) if result.warnings else ""))
        if result.histograms:
            histogram = result.histograms[0]
            units = value_unit_label(result.spec.sources[0].semantics)
            normalization = result.spec.histogram.normalization if result.spec.histogram else "count"
            self.histogram_label.setText(f"Histogram · {len(histogram.counts)} equal-width bins · {units} · {normalization}" +
                                         (" · first region (all in Results)" if len(result.histograms)>1 else ""))
            self.histogram.set_result(histogram, _reason(histogram.reason), normalization)
        else:
            self.histogram_label.setText("Histogram · no scalar source" if not result.spec.sources else "Histogram · single segment only")
            self.histogram.set_result(message="Geometry-only calculation has no histogram." if not result.spec.sources else
                                      "Comparison and saved-ROI histograms are not included in this calculation.")

        self.history_button.setEnabled(True)
        self.status.setToolTip(self.status.text())
        self.status.setText(f"{len(result.spec.bindings)} rows · {len(result.spec.metrics)} metrics · Done")

    @staticmethod
    def _populate_table(table, result):
        table.clear()
        if len(result.spec.bindings) > 1:
            requests = tuple(sorted(result.spec.metrics, key=lambda m: m.metric_id != "mean"))
            table.setColumnCount(3 + len(requests))
            multi_source=len(result.spec.sources)>1
            labels=tuple(resolve(m.metric_id).label for m in requests)
            table.setHeaderLabels(("Source", "Region", "Scope", *labels) if multi_source else ("Region", "Scope", *labels, "Source"))
            regions, sources = dict(result.region_metadata), dict(result.source_metadata)
            scopes = {s.scope_id: s for s in result.spec.scopes}
            indexed = {(m.source_key, m.region_key, m.scope_id, m.metric_id): m for m in result.metrics}
            for source, region, scope in result.spec.bindings:
                row = QTreeWidgetItem((sources.get(source,"Geometry only"),regions[region], _scope_text(scopes[scope])) if multi_source else (regions[region], _scope_text(scopes[scope])))
                row.setToolTip(1 if multi_source else 0, region)
                row.setToolTip(2 if multi_source else 1, _scope_text(scopes[scope]))
                if not multi_source:row.setText(2 + len(requests), sources.get(source, "Geometry only"))
                for column, request in enumerate(requests, 3 if multi_source else 2):
                    m = indexed[(source, region, scope, request.metric_id)]
                    row.setText(column, f"{_value(m.value)} {metric_unit_label(result, m)}")
                    row.setToolTip(column, "Available" if m.status == "ok" else _reason(m.reason))
                table.addTopLevelItem(row)
            for column in range(table.columnCount()):
                table.setColumnWidth(column, 110 if column > 1 else 90 if column == 0 else 125)
            return
        table.setColumnCount(4)
        table.setHeaderLabels(("Measure", "Value", "Unit", "Status"))
        metrics = {item.metric_id: item for item in result.metrics}
        for group_name, keys in GROUPS:
            if not any(key in metrics for key in keys):
                continue
            heading = QTreeWidgetItem((group_name, "", "", ""))
            heading.setFlags(heading.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            table.addTopLevelItem(heading)
            heading.setFirstColumnSpanned(True)
            for key in keys:
                if key not in metrics:
                    continue
                item = metrics[key]
                status = "Available" if item.status == "ok" else _reason(item.reason)
                row = QTreeWidgetItem((resolve(key).label, _value(item.value), metric_unit_label(result, item), status))
                if item.status != "ok":
                    row.setText(1, "—")
                    row.setToolTip(1, status)
                row.setData(0, Qt.ItemDataRole.UserRole, key)
                table.addTopLevelItem(row)
        table.resizeColumnToContents(0)

    def expand_table(self):
        self.show_history()

    def copy_table(self):
        result = self.last_result
        if result is None:
            return
        source = dict(result.source_metadata)
        region = dict(result.region_metadata)
        scopes = {s.scope_id: s for s in result.spec.scopes}
        lines = [f"Run ID\t{_cell_text(result.run_id)}",
                 f"Source\t{_cell_text(next(iter(source.values()), 'Geometry only'))}",
                 f"Region\t{_cell_text(next(iter(region.values()), ''))}",
                 "Metric ID\tMeasure\tValue\tUnit\tStatus\tReason\tSource ID\tSource\tRegion ID\tRegion\tScope ID\tScope\tMethod"]
        for item in result.metrics:
            lines.append("\t".join((_cell_text(item.metric_id), _cell_text(resolve(item.metric_id, item.method_version).label),
                                    "" if item.value is None else str(item.value), item.unit_code,
                                    item.status, _cell_text(item.reason or ""), _cell_text(item.source_key or ""),
                                    _cell_text(source.get(item.source_key, "Geometry only")), item.region_key,
                                    _cell_text(region[item.region_key]), item.scope_id, _scope_text(scopes[item.scope_id]),
                                    item.method_version)))
        QApplication.clipboard().setText("\n".join(lines))
        self.status.setText(f"Copied {len(result.metrics)} measures to the clipboard.")

    def export_result(self, format_=None, results=None, *, wide=False, column_orders=None, histogram_views=None):
        results = tuple(results) if results is not None else ((self.last_result,) if self.last_result else ())
        if not results:
            return
        result = results[0]
        format_ = format_ or self.controller.user_preferences().statistics_export_format
        suffix = ".zip" if format_ == "csv_zip" else ".xlsx"
        filters = {"xlsx": "Excel workbook (*.xlsx)", "csv_zip": "CSV package (*.zip)"}
        default = f"statistics-{result.run_id.split(':')[-1][:12]}{suffix}"
        path, selected_filter = QFileDialog.getSaveFileName(self, "Export statistics", default,
            ";;".join(filters.values()), filters[format_])
        if not path:
            return
        format_ = next((key for key, value in filters.items() if value == selected_filter), format_)
        suffix = ".zip" if format_ == "csv_zip" else ".xlsx"
        if Path(path).suffix.lower() in (".zip", ".xlsx"):
            path = str(Path(path).with_suffix(suffix))
        if not path.lower().endswith(suffix):
            path += suffix
        overwrite = False
        if Path(path).exists():
            overwrite = QMessageBox.question(
                self, "Replace statistics export?", f"Replace {Path(path).name}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes
            if not overwrite:
                return
        try:
            freshness = tuple(self.controller.statistics.freshness(r.run_id) for r in results)
            historical = any(state != "current" for state in freshness)
            if historical and QMessageBox.question(self, "Export historical statistics?",
                    "These recorded results are stale or unverified. Export the historical snapshot without recalculating?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            from piriview.quantification.exporting import export_collection
            user = self.controller.current_user
            operation = (self.controller.statistics_export_operation(result, path, format_, overwrite=overwrite, historical=historical)
                         if len(results) == 1 and not wide else lambda: export_collection(results, path, user, format_, freshness=freshness, overwrite=overwrite, wide=wide, column_orders=column_orders, histogram_views=histogram_views))
            record = run_import_task(self, "Writing and validating the statistics export…", operation,
                                     title="Export statistics")
            records = (record,) if len(results) == 1 and not wide else record
            self.status.setText(f"Exported {len(results)} result(s) to {Path(path).name}.")
            try:
                for item, event in zip(results, records):
                    self.controller.statistics.retain(item, self.controller.current_user, export=event)
                self.controller.set_user_preferences(replace(self.controller.user_preferences(), statistics_export_format=format_))
            except (ValueError, OSError) as error:
                QMessageBox.warning(self, "Export saved", "The file was saved, but history/defaults could not be updated: " + str(error))
        except (ValueError, OSError, RuntimeError) as error:
            self.status.setText(str(error) or "Statistics export failed")
            QMessageBox.warning(self, "Statistics export failed", self.status.text())

    def _review_calibration(self):
        from .statistics_clinical import review_series_calibration
        from piriview.app.statistics import source_ids
        ids=self._source_ids()
        if not ids:return
        identity=ids[0]
        if len(ids)>1:
            names=[f'{index+1}: {self.controller.imaging.series_by_id(i).description}' for index,i in enumerate(ids)]
            name,ok=QInputDialog.getItem(self,'Series calibration','Original source series',names,0,False)
            if not ok:return
            identity=ids[names.index(name)]
        if identity:review_series_calibration(self.controller,identity,self)

    def _update_calibration_status(self, sources):
        from piriview.imaging.calibration import calibration_matches_modality
        parts = []
        for source in sources:
            calibration = source.quantitative_calibration
            unit = ('HU ✓' if calibration.kind == 'ct_hu' else 'SUVbw ✓') if calibration else (
                'Image value' if source.value_semantics.unit_code == 'source_value'
                and not source.value_semantics.legacy_unvalidated
                else value_unit_label(source.value_semantics))
            if not calibration_matches_modality(source.modality, calibration):
                unit = 'Review calibration'
            parts.append((source.modality + ' · ' if len(sources) > 1 and source.modality else '') + unit)
        experimental = any(s.value_semantics.legacy_unvalidated for s in sources)
        self.material_status.setText('Material maps: experimental values (units unvalidated) · research only' if experimental else '')
        self.material_status.setVisible(experimental)
        self.calibration_status.setText('Review source units…' if experimental else (' / '.join(parts) or 'Quantitative calibration…'))
        self.calibration_status.setEnabled(bool(sources))
        self.calibration_status.setToolTip('Quantitative calibration…\n' + '\n'.join(
            s.description + ': ' + (s.quantitative_calibration.basis if s.quantitative_calibration else value_unit_label(s.value_semantics))
            for s in sources))

    def show_history(self):
        from .statistics_results import StatisticsResultsWindow
        if self._results_window is None:
            self._results_window = StatisticsResultsWindow(self.controller, self, export_callback=self.export_result)
        self._results_window.sync(focus_run=self.last_result.run_id if self.last_result else None)
        self._results_window.show()
        self._results_window.raise_()
        self._results_window.activateWindow()
