"""Modeless, archive-backed immutable run tabs and sortable scalar tables."""
import json
from PySide6.QtCore import Qt, QAbstractTableModel, QSortFilterProxyModel, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QDialog, QHeaderView, QHBoxLayout, QLabel,
    QPushButton, QTableView, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)
from piriview.quantification.presentation import result_table, row_histogram, tab_name, display_value
from piriview.quantification.exporting import scope_name, calculation_time, _analysis_payload
from .statistics_controls import Section
from .icons import set_button_icon


class ResultModel(QAbstractTableModel):
    def __init__(self, result, decimals, parent=None):
        super().__init__(parent)
        self.snapshot = result
        self.table = result_table(result)
        self.decimals = decimals

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.table.rows)

    def columnCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.table.headers)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            if orientation != Qt.Orientation.Horizontal:
                return section + 1
            text = self.table.headers[section]
            if role == Qt.ItemDataRole.DisplayRole:
                text = text.replace(' [experimental values (units unvalidated)',
                                    '\n[experimental values\n(units unvalidated)')
            return text

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        value = self.table.rows[index.row()][index.column()]
        if role == Qt.ItemDataRole.DisplayRole:
            return display_value(value, self.decimals)
        if role == Qt.ItemDataRole.UserRole:
            return value
        if role == Qt.ItemDataRole.ToolTipRole:
            reason = self.table.reasons[index.row()][index.column()]
            return reason.replace('_', ' ') if reason else str(value)
        if role == Qt.ItemDataRole.TextAlignmentRole and type(value) in (float, int):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def set_decimals(self, value):
        if value != self.decimals:
            self.decimals = value
            self.dataChanged.emit(self.index(0, 0), self.index(self.rowCount()-1, self.columnCount()-1),
                                  [Qt.ItemDataRole.DisplayRole])


class ResultView(QTableView):
    """The left two columns share the same model/selection through a frozen view."""
    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.setModel(model)
        self.setSortingEnabled(True)
        self.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setAlternatingRowColors(True)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setWordWrap(False)
        self.horizontalHeader().setSectionsMovable(True)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.frozen = QTableView(self)
        self.frozen.setModel(model)
        self.frozen.setSelectionModel(self.selectionModel())
        self.frozen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.frozen.setSelectionMode(self.selectionMode())
        self.frozen.setSelectionBehavior(self.selectionBehavior())
        self.frozen.verticalHeader().hide()
        self.frozen.setVerticalScrollMode(self.verticalScrollMode())
        self.frozen.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.frozen.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.frozen.setAlternatingRowColors(True)
        self.frozen.setWordWrap(False)
        for column in range(2, model.columnCount()):
            self.frozen.hideColumn(column)
        self.frozen.horizontalHeader().sectionClicked.connect(
            lambda column: self.sortByColumn(column, Qt.SortOrder.AscendingOrder
                if self.horizontalHeader().sortIndicatorSection() != column or
                self.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
                else Qt.SortOrder.DescendingOrder))
        self.verticalScrollBar().valueChanged.connect(self.frozen.verticalScrollBar().setValue)
        self.frozen.verticalScrollBar().valueChanged.connect(self.verticalScrollBar().setValue)
        self.horizontalHeader().sectionResized.connect(self._resize_column)
        self.frozen.horizontalHeader().sectionResized.connect(lambda c, old, new: self.setColumnWidth(c, new))
        self.verticalHeader().sectionResized.connect(lambda row, old, new: self.frozen.setRowHeight(row, new))
        self.horizontalHeader().sectionMoved.connect(self._moved)
        for column in range(model.columnCount()):
            self.setColumnWidth(column, 170 if column < 2 else 150)
        # Multiline material-unit headings must not misalign the frozen rows.
        height = max(self.horizontalHeader().sizeHint().height(), self.frozen.horizontalHeader().sizeHint().height())
        self.horizontalHeader().setFixedHeight(height)
        self.frozen.horizontalHeader().setFixedHeight(height)
        self.frozen.show()
        self._geometry()

    def _moved(self, logical, old, new):
        if logical < 2 or new < 2:
            header = self.horizontalHeader()
            header.blockSignals(True)
            header.moveSection(new, old)
            header.blockSignals(False)

    def _resize_column(self, column, old, new):
        if column < 2:
            self.frozen.setColumnWidth(column, new)
            self._geometry()

    def _geometry(self):
        self.frozen.setGeometry(self.verticalHeader().width() + self.frameWidth(), self.frameWidth(),
            sum(self.columnWidth(c) for c in range(2)), self.viewport().height() + self.horizontalHeader().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._geometry()

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        horizontal = self.horizontalScrollBar().value()
        super().scrollTo(index, hint)
        if index.column() < 2:
            self.horizontalScrollBar().setValue(horizontal)

    def moveCursor(self, action, modifiers):
        index = super().moveCursor(action, modifiers)
        left = sum(self.columnWidth(c) for c in range(2))
        if index.column() >= 2 and self.visualRect(index).left() < left:
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + self.visualRect(index).left() - left)
        return index

    def column_order(self):
        return tuple(self.horizontalHeader().logicalIndex(i) for i in range(self.model().columnCount()))


class ResultPage(QWidget):
    def __init__(self, controller, result, parent=None):
        super().__init__(parent)
        self.controller, self.result = controller, result
        layout = QVBoxLayout(self)
        self.summary = QLabel()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.model = ResultModel(result, controller.user_preferences().statistics_decimals, self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.ItemDataRole.UserRole)
        self.table = ResultView(self.proxy)
        self.table.setAccessibleName('Statistics result table')
        layout.addWidget(self.table, 1)
        self.distribution = Section('Histogram', False)
        layout.addWidget(self.distribution)
        self.histogram_label = QLabel()
        self.histogram_label.setTextFormat(Qt.TextFormat.PlainText)
        self.histogram_label.setWordWrap(True)
        self.distribution.body_layout.addWidget(self.histogram_label)
        from .statistics_palette import HistogramView
        self.histogram = HistogramView()
        self.histogram.setMinimumHeight(190)
        from .statistics_histogram_controls import HistogramControls
        self.histogram_controls = HistogramControls(result, self.histogram, self)
        self.distribution.body_layout.addWidget(self.histogram_controls)
        self.distribution.body_layout.addWidget(self.histogram)
        self.table.selectionModel().currentChanged.connect(self.show_histogram)
        self.proxy.layoutChanged.connect(self.show_histogram)
        self.copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self)
        self.copy_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.copy_shortcut.activated.connect(self.copy_selected)
        self.table.setCurrentIndex(self.proxy.index(0, 0))
        self.refresh()

    def refresh(self):
        result = self.result
        state = self.controller.statistics.freshness(result.run_id)
        self.model.set_decimals(self.controller.user_preferences().statistics_decimals)
        extent = ' · '.join(dict.fromkeys(scope_name(s) for s in result.spec.scopes))
        regions = result.spec.regions
        kind = 'ROIs' if all(r.owner_kind == 'measurement' for r in regions) else 'regions'
        self.summary.setText(f"{' · '.join(dict(result.source_metadata).values())} · {len(regions)} {kind} · "
                             f"{extent} · {calculation_time(result.finished_at)} · {state.capitalize()}")
        self.summary.setToolTip(f'Run: {result.run_id}\nCalculated by: {result.analysis_user.display_name}')

    def active_key(self):
        index = self.proxy.mapToSource(self.table.currentIndex())
        return self.model.table.keys[index.row()] if index.isValid() else None

    def show_histogram(self, *args):
        key = self.active_key()
        if key is None:
            self.histogram.set_result(message='Select a result row.')
            return
        row = self.model.table.rows[self.model.table.keys.index(key)]
        self.histogram_label.setText(f'{row[0]} · {row[1]}')
        self.histogram_controls.load(key)

    def copy_selected(self, *, all_cells=False):
        selected = {(i.row(), i.column()) for i in self.table.selectionModel().selectedIndexes()}
        if not selected and not all_cells:
            return
        rows = range(self.proxy.rowCount()) if all_cells else sorted({r for r, c in selected})
        columns = self.table.column_order()
        if not all_cells:
            columns = tuple(c for c in columns if any((r, c) in selected for r in rows))
        clean = lambda value: str(value).replace('\t', ' ').replace('\r', ' ').replace('\n', ' ')
        lines = ['\t'.join(clean(self.model.table.headers[c]) for c in columns)]
        lines += ['\t'.join(clean(self.proxy.data(self.proxy.index(r, c)))
                    if all_cells or (r, c) in selected else '' for c in columns) for r in rows]
        QApplication.clipboard().setText('\n'.join(lines))

    def show_details(self):
        dialog = QDialog(self)
        dialog.setWindowTitle('Recorded result details')
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(dialog)
        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(json.dumps(_analysis_payload(self.result), indent=2, ensure_ascii=False))
        layout.addWidget(text)
        dialog.resize(720, 620)
        dialog.show()


class StatisticsResultsWindow(QDialog):
    def __init__(self, controller, parent=None, *, export_callback=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.controller, self.export_callback = controller, export_callback
        self._revision = -1
        self.setWindowTitle('Statistics Results')
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.resize(1150, 730)
        self.setMinimumSize(660, 420)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.refresh_current)
        layout.addWidget(self.tabs, 1)
        buttons = QHBoxLayout()
        self.actions = []
        for title, icon, tooltip, callback in (
                ('Copy all', 'copy', 'Copy the current table in displayed column and row order', self.copy_all),
                ('Export current…', 'save', 'Export this recorded result with underlying numeric precision', self.export_current),
                ('Export all…', 'save', 'Export all retained tabs, one table per run', self.export_all),
                ('Details…', 'preferences', 'Inspect recorded provenance, calibration and missing-value reasons', self.show_details)):
            button = QPushButton(title)
            set_button_icon(button, icon)
            button.setToolTip(tooltip)
            button.clicked.connect(callback)
            buttons.addWidget(button)
            self.actions.append(button)
        buttons.addStretch()
        close = QPushButton('Close')
        set_button_icon(close, 'close')
        close.setToolTip('Close this window; retained result tabs stay available')
        close.clicked.connect(self.close)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.empty = QLabel('Run Statistics to add a result. Save the project to preserve retained tabs.')
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.sync)

    def showEvent(self, event):
        super().showEvent(event)
        self.sync()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def sync(self, focus_run=None):
        service = self.controller.statistics
        if self._revision != service.archive_revision:
            entries = service.archive.records
            identities = {e.result.run_id for e in entries}
            self.tabs.blockSignals(True)
            for i in reversed(range(self.tabs.count())):
                page = self.tabs.widget(i)
                if page.result.run_id not in identities:
                    self.tabs.removeTab(i)
                    page.deleteLater()
            existing = {self.tabs.widget(i).result.run_id for i in range(self.tabs.count())}
            for entry in entries:
                if entry.result.run_id not in existing:
                    self.tabs.addTab(ResultPage(self.controller, entry.result, self), tab_name(entry.result))
            self.tabs.blockSignals(False)
            self._revision = service.archive_revision
        if focus_run:
            for i in range(self.tabs.count()):
                if self.tabs.widget(i).result.run_id == focus_run:
                    self.tabs.setCurrentIndex(i)
                    break
        self.empty.setVisible(self.tabs.count() == 0)
        for button in self.actions:
            button.setEnabled(self.tabs.count() > 0)
        self.refresh_current()

    def refresh_current(self, *args):
        page = self.tabs.currentWidget()
        if page:
            page.refresh()
            page.show_histogram()

    def close_tab(self, index):
        page = self.tabs.widget(index)
        if page:
            self.controller.statistics.remove_retained(page.result.run_id)
            self.sync()

    def copy_all(self):
        if self.tabs.currentWidget():
            self.tabs.currentWidget().copy_selected(all_cells=True)

    def show_details(self):
        if self.tabs.currentWidget():
            self.tabs.currentWidget().show_details()

    def export_current(self):
        page = self.tabs.currentWidget()
        if page:
            self._export((page.result,))

    def export_all(self):
        self.sync()
        self._export(tuple(e.result for e in self.controller.statistics.archive.records))

    def _export(self, results):
        if results and self.export_callback:
            orders = {self.tabs.widget(i).result.run_id: self.tabs.widget(i).table.column_order()
                      for i in range(self.tabs.count())}
            selected = {r.run_id for r in results}
            views = {(self.tabs.widget(i).result.run_id, *key): settings
                     for i in range(self.tabs.count()) if self.tabs.widget(i).result.run_id in selected
                     for key, settings in self.tabs.widget(i).histogram_controls.states.items()}
            self.export_callback(results=results, wide=True, column_orders=orders, histogram_views=views)
