"""Upright per-cell physical graph; never consumes image widths as diameters."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QTextLayout,
    QTextOption,
)
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolTip, QVBoxLayout, QWidget


class _ProfilePlot(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setMinimumSize(30, self.fontMetrics().height() * 4 + 16)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.translate(-self.x(), -self.y())
        self.owner.paint_plot(painter)


class DiameterGraph(QWidget):
    def __init__(self, owner, cell, parent=None):
        super().__init__(parent)
        self.owner, self.cell = owner, cell
        self.profile = None
        self.message = ""
        self.interval = (0.0, 1.0)
        self.markers = ()
        self.drag = None
        self.setMinimumWidth(155)
        self.setMaximumWidth(210)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 4, 5, 4)
        layout.setSpacing(3)
        self.title = QLabel("Equivalent\ndiameter (mm)", self)
        self.title.setWordWrap(True)
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setAccessibleName("Equivalent diameter in millimetres")
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed
        )
        self.status.setAccessibleName("Diameter profile calculation status")
        self.canvas = _ProfilePlot(self)
        self.footer = QLabel("Segmentation estimate", self)
        self.footer.setWordWrap(True)
        self.footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for label in (self.title, self.status, self.footer):
            label.setStyleSheet("color: #e5e7eb; background: transparent;")
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.status.setStyleSheet("color: #fbbf24; background: transparent;")
        layout.addWidget(self.title)
        layout.addWidget(self.status)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.footer)
        self.status.hide()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"CPR {cell + 1} segmentation-derived diameter profile")
        self.setToolTip(
            "Segmentation-derived quantitative estimates · area-equivalent diameter; not validated clinical stenosis measurements"
        )

    def plot(self):
        fm = self.fontMetrics()
        labels = [f"{v:.0f}" for v in np.linspace(*self.interval, 5)]
        tick_width = max(fm.horizontalAdvance(label) for label in labels)
        area = self.canvas.geometry()
        left = fm.height() + tick_width + 13
        return QRectF(
            area.x() + left,
            area.y() + fm.height() / 2 + 3,
            max(16.0, area.width() - left - 7),
            max(12.0, area.height() - fm.height() * 1.7 - 7),
        )

    def distance_ticks(self):
        count = min(
            5,
            max(2, int(self.plot().height() / (self.fontMetrics().height() * 1.5)) + 1),
        )
        return np.linspace(*self.interval, count)

    def _status_text(self):
        """Bounded native wrapping with full detail in a tooltip, outside data."""
        text = self.message
        if not text:
            return ""
        self.status.ensurePolished()
        metrics = self.status.fontMetrics()
        width = max(30, self.width() - 10)
        layout = QTextLayout(text, self.status.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        starts = []
        for _ in range(3):
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            starts.append((line.textStart(), line.textLength()))
        more = layout.createLine().isValid()
        layout.endLayout()
        if not starts:
            return text
        lines = [text[a : a + n].strip() for a, n in starts]
        if more:
            start = starts[-1][0]
            lines[-1] = metrics.elidedText(
                text[start:].replace("\n", " "), Qt.TextElideMode.ElideRight, width
            )
        return "\n".join(lines)

    def refresh_text(self):
        self.status.setText(self._status_text())
        self.status.setToolTip(self.message)
        self.status.setVisible(bool(self.message))
        self.canvas.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "canvas"):
            self.refresh_text()

    def y(self, distance):
        r = self.plot()
        lo, hi = self.interval
        return r.top() + (distance - lo) / max(hi - lo, 1e-8) * r.height()

    def position(self, y):
        r = self.plot()
        lo, hi = self.interval
        return float(np.clip(lo + (y - r.top()) / r.height() * (hi - lo), lo, hi))

    def set_data(self, profile, message, interval, markers):
        self.profile, self.message, self.interval, self.markers = (
            profile,
            message,
            interval,
            markers,
        )
        self.footer.setText(
            "Segmentation estimate\nHatched: uncalculated"
            if profile is not None and profile.partial
            else "Segmentation estimate"
        )
        self.refresh_text()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#141920"))

    def paint_plot(self, painter):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor("#e5e7eb"))
        r = self.plot()
        fm = self.fontMetrics()
        painter.drawRect(r)
        painter.save()
        painter.translate(self.canvas.x() + fm.height() / 2, r.center().y())
        painter.rotate(-90)
        label = fm.elidedText(
            "Path distance (mm)", Qt.TextElideMode.ElideRight, int(r.height())
        )
        painter.drawText(
            QRectF(-r.height() / 2, -fm.height() / 2, r.height(), fm.height()),
            Qt.AlignmentFlag.AlignCenter,
            label,
        )
        painter.restore()
        for distance in self.distance_ticks():
            label = f"{distance:.0f}"
            width = fm.horizontalAdvance(label) + 2
            painter.drawText(
                QRectF(
                    r.left() - width - 4,
                    self.y(distance) - fm.height() / 2,
                    width,
                    fm.height(),
                ),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
        if self.profile is None:
            return
        p = self.profile
        valid = np.asarray(p.diameter_mm)
        finite = valid[np.isfinite(valid)]
        upper = max(1.0, float(finite.max()) * 1.1) if len(finite) else 1.0
        painter.drawText(
            QRectF(
                r.left(), r.bottom() + 3, fm.horizontalAdvance("0") + 4, fm.height()
            ),
            Qt.AlignmentFlag.AlignLeft,
            "0",
        )
        painter.drawText(
            QRectF(
                r.right() - fm.horizontalAdvance(f"{upper:.1f}") - 2,
                r.bottom() + 3,
                fm.horizontalAdvance(f"{upper:.1f}") + 4,
                fm.height(),
            ),
            Qt.AlignmentFlag.AlignRight,
            f"{upper:.1f}",
        )
        painter.save()
        painter.setClipRect(r)
        if p.partial:
            index = p.completed_stations
            start = (
                p.distance_mm[0]
                if index == 0
                else (p.distance_mm[index - 1] + p.distance_mm[index]) * 0.5
            )
            band = QRectF(
                r.left(),
                self.y(start),
                r.width(),
                self.y(p.distance_mm[-1]) - self.y(start),
            ).intersected(r)
            painter.fillRect(
                band, QBrush(QColor("#4b5563"), Qt.BrushStyle.BDiagPattern)
            )
        line = QPainterPath()
        connected = False
        for s, d in zip(p.distance_mm, p.diameter_mm):
            if not np.isfinite(d):
                connected = False
                continue
            point = QPointF(r.left() + d / upper * r.width(), self.y(s))
            if connected:
                line.lineTo(point)
            else:
                line.moveTo(point)
            connected = True
        painter.setPen(QPen(QColor("#6ee7b7"), 2))
        painter.drawPath(line)
        for saved in self.markers:
            y = self.y(saved.position_mm)
            painter.setPen(QPen(QColor(saved.marker_color), 1.5))
            painter.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            # Place an elided name on the side with more space, away from the
            # diameter curve; its full name remains available in the tooltip.
            index = int(np.argmin(abs(np.asarray(p.distance_mm) - saved.position_mm)))
            value = p.diameter_mm[index]
            crossing = (
                r.left() + value / upper * r.width()
                if np.isfinite(value)
                else r.right()
            )
            left_space, right_space = crossing - r.left() - 6, r.right() - crossing - 6
            width = max(left_space, right_space)
            if width >= fm.horizontalAdvance("…") + 4:
                label = fm.elidedText(
                    saved.name, Qt.TextElideMode.ElideRight, int(width)
                )
                x = r.left() + 2 if left_space >= right_space else crossing + 4
                painter.drawText(QRectF(x, y - fm.height(), width, fm.height()), label)
        painter.restore()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.plot().contains(
            event.position()
        ):
            return
        if not self.owner.can_navigate(self.cell):
            event.accept()
            return
        hits = sorted(
            (abs(self.y(s.position_mm) - event.position().y()), s.view_id)
            for s in self.markers
        )
        selected = self.owner.service.selected_orthogonal_id
        near = [h for h in hits if h[0] <= 8]
        if len(near) > 1:
            near = [h for h in near if h[1] == selected]
            if not near:
                self.setToolTip(
                    "Overlapping markers: select the intended saved orthogonal in the palette"
                )
                event.accept()
                return
        if near:
            self.drag = near[0][1], self.owner.service.annotations.case_id
            self.owner.service.begin_edit()
            self.grabMouse()
            self.setFocus()
            self.owner.navigate(
                self.cell, self.position(event.position().y()), self.drag[0]
            )
        else:
            self.owner.navigate(self.cell, self.position(event.position().y()))
        event.accept()

    def mouseMoveEvent(self, event):
        if self.drag:
            if self.drag[
                1
            ] != self.owner.service.annotations.case_id or not self.owner.can_navigate(
                self.cell
            ):
                self.finish(True)
            else:
                self.owner.navigate(
                    self.cell, self.position(event.position().y()), self.drag[0]
                )
            event.accept()
            return
        if self.message and self.status.geometry().contains(event.position().toPoint()):
            QToolTip.showText(event.globalPosition().toPoint(), self.message, self)
            return
        if self.profile and self.plot().contains(event.position()):
            p = self.profile
            s = self.position(event.position().y())
            i = int(np.argmin(abs(np.asarray(p.distance_mm) - s)))
            text = (
                f"{p.distance_mm[i]:.2f} mm · D_eq {p.diameter_mm[i]:.2f} mm · A {p.area_mm2[i]:.2f} mm²"
                if np.isfinite(p.area_mm2[i])
                else f"{p.distance_mm[i]:.2f} mm · Invalid: {p.reasons[i]}"
            )
            names = [
                marker.name
                for marker in self.markers
                if abs(self.y(marker.position_mm) - event.position().y()) <= 8
            ]
            if names:
                text = " · ".join(names) + "\n" + text
            QToolTip.showText(event.globalPosition().toPoint(), text, self)

    def finish(self, cancel=False):
        drag, self.drag = self.drag, None
        if drag:
            self.releaseMouse()
            if drag[1] == self.owner.service.annotations.case_id:
                self.owner.service.end_edit(cancel)
                self.owner.controller.notify_vascular_changed()

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.MouseButton.LeftButton:
            self.finish()
            event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.finish(True)
            event.accept()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event):
        self.finish(True)
        super().hideEvent(event)
