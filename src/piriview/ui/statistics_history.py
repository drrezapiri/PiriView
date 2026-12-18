"""Results collection and expandable versions over the single statistics owner."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainter, QColor, QPolygonF
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import (
    QDialog, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QInputDialog, QMessageBox,
    QTreeWidget, QTreeWidgetItem, QAbstractItemView, QSplitter, QTabWidget, QWidget,
    QComboBox, QCheckBox, QApplication,
)
from piriview.ui.icons import set_button_icon
from piriview.quantification.history import result_groups
from piriview.quantification.registry import resolve
from piriview.quantification.exporting import calculation_time


class HistogramComparison(QWidget):
    """Draw only exact stored bins; never silently rebin historical results."""
    def __init__(self):
        super().__init__()
        self.series = ()
        self.message = "Select results containing histograms."
        self.setMinimumHeight(180)
        self.setAccessibleName("Selected statistics histogram comparison")

    def set_results(self, results):
        series = []
        units = set()
        for result in results:
            for h in result.histograms:
                if h.status == "ok":
                    source = next(s for s in result.spec.sources if s.source_key == h.source_key)
                    units.add((source.semantics.quantity, source.semantics.unit_code))
                    series.append(h)
        self.series = tuple(series)
        self.message = ""
        if not series:
            self.message = "Select results containing available histograms."
        elif len(series) > 16:
            self.message = "Select at most 16 histograms for an overlay. All remain available in the tables/export."
        elif len(units) != 1 or any(h.edges != series[0].edges for h in series):
            self.message = "These recorded histograms have different bins or units. Calculate the labels together together for shared bins; existing results are never rebinned."
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.message:
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(self.rect().adjusted(12,12,-12,-12), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.message)
            return
        area = self.rect().adjusted(15, 20, -15, -30)
        for i, histogram in enumerate(self.series):
            painter.setPen(QColor.fromHsv((i*137)%360, 180, 210))
            points = [QPointF(area.left()+area.width()*j/max(1, len(histogram.counts)-1),
                              area.bottom()-area.height()*p)
                      for j, p in enumerate(histogram.cumulative_fractions)]
            painter.drawPolyline(QPolygonF(points))
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(15, self.height()-8, f"Cumulative fraction (0–1) · {self.series[0].edges[0]:.5g} to {self.series[0].edges[-1]:.5g} · {len(self.series)} histogram(s), selection order")


class StatisticsHistoryDialog(QDialog):
    def __init__(self, controller, current_result=None, parent=None, *, export_callback=None):
        super().__init__(parent)
        self.controller, self.current_result = controller, current_result
        self.selected_result = None
        self.applied_result = None
        self.export_callback = export_callback
        self._revision = -1
        self.setWindowTitle("Statistics Results")
        self.resize(1180, 740)
        layout = QVBoxLayout(self)
        note = QLabel("Calculations are collected automatically. Save the project to preserve them. Select several rows to compare/export; expand a row for previous versions.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.keep_versions = QCheckBox("Keep previous versions")
        self.keep_versions.setChecked(controller.statistics.archive.keep_previous_versions)
        self.keep_versions.setToolTip("Keep earlier calculations and applied histogram versions in expandable rows; save the project to persist them")
        self.keep_versions.toggled.connect(controller.statistics.set_keep_previous_versions)
        layout.addWidget(self.keep_versions)
        self.entries = QTreeWidget()
        self.entries.setColumnCount(8)
        self.entries.setHeaderLabels(("Result", "Series", "Segmentation / label", "Scope", "Calculated", "Status", "Mean", "Volume / area"))
        self.entries.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.entries.setAlternatingRowColors(True)
        self.entries.setAccessibleName("Statistics results and previous versions")
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self.entries)
        tabs = QTabWidget()
        self.comparison = QTreeWidget()
        self.comparison.setRootIsDecorated(False)
        self.comparison.setAlternatingRowColors(True)
        self.comparison.setAccessibleName("Selected result values comparison")
        tabs.addTab(self.comparison, "Values")
        histogram_page = QWidget()
        hl = QVBoxLayout(histogram_page)
        self.histogram_choice = QComboBox()
        self.histogram_choice.setAccessibleName("Recorded histogram selection")
        hl.addWidget(self.histogram_choice)
        from piriview.ui.statistics_palette import HistogramView
        self.histogram = HistogramView()
        plots = QVBoxLayout()
        self.histogram.setMinimumHeight(120)
        plots.addWidget(self.histogram)
        from .statistics_histogram_editor import HistogramEditor
        self.editor = HistogramEditor(controller, self.histogram, self.histogram_committed, self, worker=getattr(parent,"worker",None))
        self.editor.setMaximumWidth(440)
        self.overlay = HistogramComparison()
        self.overlay.setMinimumHeight(110)
        plots.addWidget(self.overlay)
        histogram_body = QHBoxLayout()
        histogram_body.addLayout(plots, 1)
        histogram_body.addWidget(self.editor)
        hl.addLayout(histogram_body)
        tabs.addTab(histogram_page, "Histograms")
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop)
        tabs.addTab(self.details, "Provenance")
        splitter.addWidget(tabs)
        splitter.setSizes([300, 320])
        layout.addWidget(splitter)
        self.finished.connect(lambda _: self.editor.stop())
        buttons = QHBoxLayout()
        for text, icon, callback, tooltip in (
                ("Copy values", "copy", self.copy_values, "Copy the selected results comparison table."),
                ("View in palette", "stats", self.view, "Show one recorded calculation without recalculating."),
                ("Export…", "save", self.export, "Export all selected calculations together, preserving each original run and all its rows."),
                ("Rename…", "edit", self.rename, "Rename one Results entry without changing calculation provenance."),
                ("Remove selected", "clear", self.remove, "Remove selected entries; exported files are not deleted."),
                ("Close", "close", self.reject, "Close Results.")):
            button = QPushButton(text)
            set_button_icon(button, icon)
            button.setToolTip(tooltip)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.entries.itemSelectionChanged.connect(self.describe)
        self.entries.itemDoubleClicked.connect(self.view)
        self.histogram_choice.currentIndexChanged.connect(self.show_histogram)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh_if_changed)
        self.timer.start()
        self.refresh()

    def selected_entries(self):
        identities = {row.data(0, Qt.ItemDataRole.UserRole) for row in self.entries.selectedItems()}
        return tuple(r for r in self.controller.statistics.archive.records if r.result.run_id in identities)

    def selected(self):
        entries = self.selected_entries()
        return entries[0] if len(entries) == 1 else None

    def refresh_if_changed(self):
        if self._revision != self.controller.statistics.archive_revision:
            self.refresh()

    def refresh(self):
        from piriview.ui.statistics_palette import _scope_text, _value, _unit
        selected = {e.result.run_id for e in self.selected_entries()}
        if not selected and self.current_result:
            selected.add(self.current_result.run_id)
        self.entries.blockSignals(True)
        self.entries.clear()
        service = self.controller.statistics
        self._revision = service.archive_revision
        for group in result_groups(service.archive):
            parent = None
            for index, entry in enumerate(group):
                result = entry.result
                single = len(result.spec.bindings) == 1
                metric = {m.metric_id:m for m in result.metrics} if single else {}
                def value(key):
                    m = metric.get(key)
                    return f"{_value(m.value)} {_unit(m.unit_code)}" if m else "Not selected" if single else "See values"
                row = QTreeWidgetItem((entry.name if index == 0 else "Previous version · " + entry.name,
                    "; ".join(dict(result.source_metadata).values()) or "Geometry only",
                    "; ".join(dict(result.region_metadata).values()),
                    _scope_text(result.spec.scopes[0]) if single else f"{len(result.spec.bindings)} region/scope rows",
                    calculation_time(result.finished_at), service.freshness(result.run_id), value("mean"),
                    value("area_mm2" if result.spec.scopes[0].kind in ("native_slice", "measurement_plane", "measurement_slab") else "volume_mm3")))
                row.setData(0, Qt.ItemDataRole.UserRole, result.run_id)
                for col in range(8): row.setToolTip(col, row.text(col))
                if parent is None:
                    self.entries.addTopLevelItem(row)
                    parent = row
                else:
                    parent.addChild(row)
                if result.run_id in selected:
                    row.setSelected(True)
                    if index: parent.setExpanded(True)
        for col, width in enumerate((190,150,180,150,170,90,100,120)):
            self.entries.setColumnWidth(col, width)
        self.entries.blockSignals(False)
        self.describe()

    def describe(self):
        from piriview.ui.statistics_palette import _scope_text, _value, _unit, _reason
        entries = self.selected_entries()
        self.comparison.clear()
        metrics = tuple(dict.fromkeys((m.metric_id, m.method_version) for e in entries for m in e.result.metrics))
        self.comparison.setColumnCount(5+len(metrics))
        self.comparison.setHeaderLabels(("Calculated", "Series", "Region", "Scope", "Status", *(resolve(*m).label for m in metrics)))
        self.histogram_choice.blockSignals(True)
        self.histogram_choice.clear()
        descriptions = []
        for entry in entries:
            result = entry.result
            regions, sources = dict(result.region_metadata), dict(result.source_metadata)
            scopes = {s.scope_id:s for s in result.spec.scopes}
            indexed = {(m.source_key,m.region_key,m.scope_id,m.metric_id,m.method_version):m for m in result.metrics}
            for binding in result.spec.bindings:
                source, region, scope = binding
                row = QTreeWidgetItem((calculation_time(result.finished_at), sources.get(source,"Geometry only"), regions[region], _scope_text(scopes[scope]), self.controller.statistics.freshness(result.run_id)))
                for col, key in enumerate(metrics, 5):
                    m = indexed.get((*binding,*key))
                    row.setText(col, f"{_value(m.value)} {_unit(m.unit_code)}" if m else "Not requested")
                    if m: row.setToolTip(col, _reason(m.reason) if m.reason else resolve(*key).definition)
                self.comparison.addTopLevelItem(row)
            for h in result.histograms:
                self.histogram_choice.addItem(f"{calculation_time(result.finished_at)} · {regions[h.region_key]} · {_scope_text(scopes[h.scope_id])}", (h, result.spec.histogram.normalization, result))
            descriptions.append(f"{entry.name}\nCalculated by: {result.analysis_user.display_name} · {result.finished_at}\n"
                + "\n".join(f"{regions[r.region_key]} — creator: {r.creator.display_name}; editor: {r.last_edited_by.display_name if r.last_edited_by else 'Unknown'}" for r in result.spec.regions)
                + f"\nResults entry last edited by: {entry.last_edited_by.display_name}\nExports: {len(entry.exports)}\nRun: {result.run_id}")
        self.histogram_choice.blockSignals(False)
        self.show_histogram()
        self.overlay.set_results(tuple(e.result for e in entries))
        self.overlay.setVisible(self.histogram_choice.count() > 1)
        self.details.setText("\n\n".join(descriptions) or "Select one or more results.")
        for col in range(self.comparison.columnCount()): self.comparison.setColumnWidth(col, 150)

    def show_histogram(self):
        data = self.histogram_choice.currentData()
        if data:
            self.histogram.set_result(data[0], normalization=data[1])
            self.editor.load(data[2], (data[0].source_key,data[0].region_key,data[0].scope_id))
        else:
            self.histogram.set_result(message="No recorded histogram in this selection.")
            self.editor.load(None,None)

    def histogram_committed(self, result):
        self.current_result = result
        self.applied_result = result
        self.entries.clearSelection()
        self.refresh()

    def copy_values(self):
        from .statistics_palette import _cell_text
        rows = [self.comparison.headerItem()] + [self.comparison.topLevelItem(i) for i in range(self.comparison.topLevelItemCount())]
        QApplication.clipboard().setText("\n".join("\t".join(_cell_text(row.text(c)) for c in range(self.comparison.columnCount())) for row in rows))

    def view(self, *args):
        entry = self.selected()
        if entry:
            self.selected_result = entry.result
            self.accept()

    def export(self):
        entries = self.selected_entries()
        if entries and self.export_callback:
            self.export_callback(tuple(e.result for e in entries))
            self.refresh()

    def rename(self):
        entry = self.selected()
        if entry is None:
            return
        name, ok = QInputDialog.getText(self, "Rename statistics result", "Name:", text=entry.name)
        if ok:
            try:
                self.controller.statistics.rename_retained(entry.result.run_id, name, self.controller.current_user)
                self.refresh()
            except ValueError as error:
                QMessageBox.warning(self, "Statistics Results", str(error))

    def remove(self):
        entries = self.selected_entries()
        if entries and QMessageBox.question(self, "Remove statistics results?",
                f"Remove {len(entries)} selected entries and their export-event history? Other versions and exported files remain.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            for entry in entries:
                self.controller.statistics.remove_retained(entry.result.run_id)
            self.refresh()
