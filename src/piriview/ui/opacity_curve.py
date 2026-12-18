"""Compact editor for a normalized scalar-to-opacity transfer curve."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QDoubleSpinBox, QFormLayout, QHBoxLayout, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from piriview.ui.icons import set_button_icon


class OpacityCurveCanvas(QWidget):
    points_changed = Signal(object)
    selection_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._points = ((0., 0.), (1., 1.))
        self._selected = 0
        self.setMinimumHeight(145)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName('Volumetric heatmap opacity curve')
        self.setToolTip('Drag points. Click the graph to add a point. Right-click an interior point to remove it.')

    @property
    def points(self):
        return self._points

    @property
    def selected(self):
        return self._selected

    def set_points(self, points, selected=None):
        self._points = tuple((float(x), float(y)) for x, y in points)
        if selected is not None:
            self._selected = max(0, min(int(selected), len(self._points) - 1))
        else:
            self._selected = min(self._selected, len(self._points) - 1)
        self.update()

    def add_point(self):
        if len(self._points) >= 12:
            return
        gaps = [(b[0] - a[0], index, a, b)
                for index, (a, b) in enumerate(zip(self._points, self._points[1:]))]
        _, index, a, b = max(gaps)
        point = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        values = list(self._points); values.insert(index + 1, point)
        self._selected = index + 1; self._emit(values)

    def remove_selected(self):
        if self._selected in (0, len(self._points) - 1):
            return
        values = list(self._points); values.pop(self._selected)
        self._selected = max(0, self._selected - 1); self._emit(values)

    def set_selected_point(self, x, y):
        index = self._selected
        values = list(self._points)
        if index == 0:
            x = 0.
        elif index == len(values) - 1:
            x = 1.
        else:
            x = max(values[index - 1][0] + .001, min(values[index + 1][0] - .001, x))
        values[index] = (float(x), max(0., min(1., float(y))))
        self._emit(values)

    def _plot(self):
        return QRectF(15., 10., max(1., self.width() - 30.), max(1., self.height() - 25.))

    def _pixel(self, point):
        rect = self._plot()
        return QPointF(rect.left() + point[0] * rect.width(), rect.bottom() - point[1] * rect.height())

    def _logical(self, position):
        rect = self._plot()
        return (max(0., min(1., (position.x() - rect.left()) / rect.width())),
                max(0., min(1., (rect.bottom() - position.y()) / rect.height())))

    def _nearest(self, position):
        distances = [(self._pixel(point) - position).manhattanLength() for point in self._points]
        index = min(range(len(distances)), key=distances.__getitem__)
        return index if distances[index] <= 14 else None

    def mousePressEvent(self, event):
        index = self._nearest(event.position())
        if event.button() == Qt.MouseButton.RightButton:
            if index is not None and index not in (0, len(self._points) - 1):
                self._selected = index; self.remove_selected()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if index is None and len(self._points) < 12:
            point = self._logical(event.position())
            values = list(self._points); values.append(point); values.sort()
            self._selected = values.index(point); self._emit(values)
        elif index is not None:
            self._selected = index; self.selection_changed.emit(index); self.update()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.set_selected_point(*self._logical(event.position()))

    def paintEvent(self, _event):
        painter = QPainter(self); painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self._plot()
        painter.fillRect(rect, QColor(28, 31, 36))
        painter.setPen(QPen(QColor(90, 96, 104), 1, Qt.PenStyle.DotLine))
        for fraction in (.25, .5, .75):
            painter.drawLine(QPointF(rect.left(), rect.bottom() - fraction * rect.height()),
                             QPointF(rect.right(), rect.bottom() - fraction * rect.height()))
        path = QPainterPath(self._pixel(self._points[0]))
        for point in self._points[1:]:
            path.lineTo(self._pixel(point))
        painter.setPen(QPen(QColor(56, 189, 248), 2)); painter.drawPath(path)
        for index, point in enumerate(self._points):
            painter.setBrush(QColor(250, 204, 21) if index == self._selected else QColor(226, 232, 240))
            painter.setPen(QPen(QColor(15, 23, 42), 1)); painter.drawEllipse(self._pixel(point), 5, 5)

    def _emit(self, points):
        self._points = tuple(points)
        self.points_changed.emit(self._points)
        self.selection_changed.emit(self._selected)
        self.update()


class OpacityCurveEditor(QWidget):
    curve_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._minimum, self._maximum = 0., 1.
        self._refreshing = False
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        self.canvas = OpacityCurveCanvas(); layout.addWidget(self.canvas)
        form = QFormLayout()
        self.value = QDoubleSpinBox(); self.value.setRange(-1e12, 1e12); self.value.setDecimals(4)
        self.value.setKeyboardTracking(False); self.value.setAccessibleName('Selected heatmap curve source value')
        self.opacity = QDoubleSpinBox(); self.opacity.setRange(0, 100); self.opacity.setDecimals(1)
        self.opacity.setSuffix(' %'); self.opacity.setKeyboardTracking(False)
        self.opacity.setAccessibleName('Selected heatmap curve opacity')
        form.addRow('Point value', self.value); form.addRow('Point opacity', self.opacity)
        layout.addLayout(form)
        row = QHBoxLayout()
        self.add = QPushButton('Add'); set_button_icon(self.add, 'add')
        self.remove = QPushButton('Remove'); set_button_icon(self.remove, 'remove')
        self.add.setToolTip('Add a point midway through the largest interval')
        self.remove.setToolTip('Remove the selected interior point')
        row.addWidget(self.add); row.addWidget(self.remove); layout.addLayout(row)
        self.canvas.points_changed.connect(self._points_changed)
        self.canvas.selection_changed.connect(self._sync_fields)
        self.value.editingFinished.connect(self._field_changed)
        self.opacity.editingFinished.connect(self._field_changed)
        self.add.clicked.connect(self.canvas.add_point)
        self.remove.clicked.connect(self.canvas.remove_selected)
        self._sync_fields(0)

    @property
    def points(self):
        return self.canvas.points

    def set_curve(self, points, minimum, maximum):
        self._refreshing = True
        try:
            self._minimum, self._maximum = float(minimum), float(maximum)
            self.value.setRange(self._minimum, self._maximum)
            self.canvas.set_points(points)
            self._sync_fields(self.canvas.selected)
        finally:
            self._refreshing = False

    def _sync_fields(self, index):
        point = self.canvas.points[index]
        self._refreshing = True
        self.value.setValue(self._minimum + point[0] * (self._maximum - self._minimum))
        self.opacity.setValue(point[1] * 100)
        self.value.setEnabled(index not in (0, len(self.canvas.points) - 1))
        self.remove.setEnabled(index not in (0, len(self.canvas.points) - 1))
        self._refreshing = False

    def _field_changed(self):
        if self._refreshing:
            return
        x = ((self.value.value() - self._minimum) / (self._maximum - self._minimum)
             if self._maximum > self._minimum else 0.)
        self.canvas.set_selected_point(x, self.opacity.value() / 100)

    def _points_changed(self, points):
        self._sync_fields(self.canvas.selected)
        if not self._refreshing:
            self.curve_changed.emit(points)
