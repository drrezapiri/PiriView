"""Image-space overlay presentation and widget/pixel mapping; no medical math."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QTransform, QPainterPath

from piriview.core.view_transform import ViewTransform
from PySide6.QtWidgets import QLabel, QSizePolicy

from piriview.rendering.overlays import ViewportOverlay
from piriview.preferences.models import OverlayColors
from piriview.ui.measurement_overlay import draw_distances


class ImageCanvas(QLabel):
    resized = Signal()

    def __init__(self, parent=None):
        super().__init__("Empty", parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.image_shape: tuple[int, int] | None = None
        self._overlay = ViewportOverlay()
        self.planning_lines = ()
        self.measurement_overlays = ()
        self.annotation_layers = {}
        self.derived_overlay = None
        self.contour_overlays = ()
        self.smart_seed_cursor = None
        self.brush_cursor = None
        self.cursor_value = None
        self.planning_point = None
        self.overlay_colors = OverlayColors()
        self.curtain_position = None
        self._affine_key = None
        self._affine = QTransform()
        self._affine_inverse = QTransform()
        self._affine_valid = False
        self.transform = ViewTransform()
        self.pixel_spacing = None
        self.orientation_geometry = None
        self.edge_labels = ("", "", "", "")
        self.setStyleSheet("background: black; color: #cbd5e1;")

    def set_annotation_layer(self, name, draw):
        """Shared paint extension: source-mapped annotations, no extra canvas."""
        if draw is None:
            self.annotation_layers.pop(name, None)
        else:
            self.annotation_layers[name] = draw
        self.update()

    def set_overlay(self, overlay: ViewportOverlay) -> None:
        self._overlay = overlay
        self.setToolTip("User-linked coordinates (alignment assumed)" if overlay.assumed_alignment else "")
        self.update()

    def set_overlay_colors(self, colors: OverlayColors) -> None:
        self.overlay_colors = colors
        self.update()

    def _unrotated_rect(self) -> QRectF:
        pixmap = self.pixmap()
        if self.image_shape is None or pixmap is None or pixmap.isNull():
            return QRectF()
        contents = QRectF(self.contentsRect())
        size = pixmap.deviceIndependentSize()
        width, height = size.width(), size.height()
        if self.pixel_spacing is not None:
            width = self.image_shape[1] * self.pixel_spacing[1]
            height = self.image_shape[0] * self.pixel_spacing[0]
            fit = min(contents.width() / width, contents.height() / height)
            width, height = width * fit, height * fit
        width, height = width * self.transform.zoom, height * self.transform.zoom
        return QRectF(contents.center().x() - width / 2 + self.transform.pan[0] * contents.width(),
                      contents.center().y() - height / 2 + self.transform.pan[1] * contents.height(),
                      width, height)

    def image_transform(self):
        """One affine for pixels, anatomy, handles and inverse pointer mapping.

        Pan is expressed in the unrotated canvas basis. Composing rotation last
        keeps the visible viewport center fixed without changing scale or pan.
        """
        pixmap=self.pixmap()
        contents=self.contentsRect()
        key=(contents,self.image_shape,self.pixel_spacing,self.transform,
             pixmap.deviceIndependentSize() if pixmap is not None else None)
        if key==self._affine_key:return self._affine
        self._affine_key=key
        rect=self._unrotated_rect()
        self._affine_valid=self.image_shape is not None and not rect.isEmpty()
        if not self._affine_valid:
            self._affine=QTransform();self._affine_inverse=QTransform()
            return self._affine
        center=QRectF(contents).center()
        t=QTransform()
        t.translate(center.x(),center.y());t.rotate(self.transform.rotation_deg)
        t.translate(rect.x()-center.x(),rect.y()-center.y())
        t.scale(rect.width()/self.image_shape[1],rect.height()/self.image_shape[0])
        t.translate(.5,.5)
        self._affine=t
        self._affine_inverse,self._affine_valid=t.inverted()
        return self._affine

    def image_path(self):
        path=QPainterPath()
        if self.image_shape is not None and not self._unrotated_rect().isEmpty():
            path.addRect(QRectF(-.5,-.5,self.image_shape[1],self.image_shape[0]))
        return self.image_transform().map(path)

    def image_rect(self):
        return self.image_path().boundingRect()

    def fit_zoom(self):
        if self.transform.rotation_deg == 0.:return 1.
        rect=self.image_rect();bounds=QRectF(self.contentsRect())
        if rect.isEmpty():return 1.
        return max(.1,min(10.,self.transform.zoom*min(bounds.width()/rect.width(),bounds.height()/rect.height())))

    def unrotated_delta(self,delta):
        from math import radians,cos,sin
        a=radians(self.transform.rotation_deg);c,s=cos(a),sin(a)
        return ((c*delta.x()+s*delta.y())/max(1,self.contentsRect().width()),
                (-s*delta.x()+c*delta.y())/max(1,self.contentsRect().height()))

    def image_to_widget(self, row: float, column: float) -> QPointF:
        transform=self.image_transform()
        if not self._affine_valid:raise ValueError("No image is displayed")
        return transform.map(QPointF(column,row))

    def widget_to_image(self, point: QPointF, *, unbounded=False) -> tuple[float, float] | None:
        self.image_transform()
        if not self._affine_valid:return None
        p=self._affine_inverse.map(point);height,width=self.image_shape
        if not unbounded and (not QRectF(self.contentsRect()).contains(point) or
                not -.5<=p.x()<=width-.5 or not -.5<=p.y()<=height-.5):return None
        return p.y(),p.x()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("black"))
        rect = self.image_rect()
        if rect.isEmpty():
            painter.setPen(QColor("#94a3b8"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())
            return
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pixmap = self.pixmap()
        painter.save()
        painter.setWorldTransform(self.image_transform())
        painter.drawPixmap(QRectF(-.5,-.5,self.image_shape[1],self.image_shape[0]), pixmap, QRectF(pixmap.rect()))
        painter.restore()
        painter.save()
        painter.setClipRect(QRectF(self.contentsRect()))
        painter.setClipPath(self.image_path(),Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.derived_overlay is not None:
            self.derived_overlay(painter,self)
            # Derived presentation replaces source locators/segmentation layers,
            # but calibrated shared measurement previews still belong above it.
            draw_distances(painter,self)
            from piriview.ui.segment_contours import draw_contours
            draw_contours(painter,self)
            self._draw_cursors(painter,(self.smart_seed_cursor,self.brush_cursor))
            painter.restore()
            self._draw_edges(painter)
            return
        if self.curtain_position is not None:
            col=self.curtain_position*self.image_shape[1]-.5
            a=self.image_to_widget(-.5,col);b=self.image_to_widget(self.image_shape[0]-.5,col)
            painter.setPen(QPen(QColor("#ffffff"),2));painter.drawLine(a,b)
            painter.drawEllipse((a+b)/2,4,10)
        for line in self.planning_lines:
            painter.setPen(QPen(QColor(self.overlay_colors.locator_color(line.orientation)), 1.5))
            a, b = self.image_to_widget(*line.start), self.image_to_widget(*line.end)
            painter.drawLine(a, b)
            for t in (.25, .75):
                painter.drawEllipse(a + (b-a)*t, 4, 4)
        if self.planning_point is not None:
            painter.setPen(QPen(QColor(self.overlay_colors.crosshair), 2))
            painter.drawEllipse(self.image_to_widget(*self.planning_point), 6, 6)
        locator = self._overlay.locator
        if locator is not None:
            painter.setPen(QPen(QColor(self.overlay_colors.locator_color(locator.orientation)), 1.5,
                                Qt.PenStyle.DashLine))
            painter.drawLine(self.image_to_widget(*locator.start), self.image_to_widget(*locator.end))

        if self._overlay.crosshair is not None:
            point = self.image_to_widget(*self._overlay.crosshair)
            painter.setPen(QPen(QColor(self.overlay_colors.crosshair), 1.5))
            row,col=self._overlay.crosshair;h,w=self.image_shape
            for a,b in ((self.image_to_widget(row,-.5),self.image_to_widget(row,w-.5)),
                        (self.image_to_widget(-.5,col),self.image_to_widget(h-.5,col))):
                delta=b-a;length=(delta.x()**2+delta.y()**2)**.5
                if length:
                    unit=delta/length
                    painter.drawLine(a,point-unit*5);painter.drawLine(point+unit*5,b)
            painter.drawEllipse(point, 2, 2)
        draw_distances(painter, self)
        for draw in tuple(self.annotation_layers.values()):
            draw(painter, self)
        from piriview.ui.segment_contours import draw_contours
        draw_contours(painter, self)
        if self.cursor_value is not None:
            from piriview.ui.measurement_overlay import draw_cursor_value
            draw_cursor_value(painter, self, self.cursor_value)
        self._draw_cursors(painter,(self.smart_seed_cursor,self.brush_cursor))
        painter.restore()
        if locator is not None:
            painter.setPen(QColor(self.overlay_colors.locator_color(locator.orientation)))
            label = painter.fontMetrics().elidedText(f"{locator.label} locator", Qt.TextElideMode.ElideRight, max(1,self.width()//2-16))
            painter.drawText(QRectF(8, 46, self.width()//2-16, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, label)
        if self._overlay.assumed_alignment:
            painter.setPen(QColor("#ffdf63"))
            painter.drawText(QRectF(self.contentsRect()).adjusted(5, 4, -5, -4),
                             Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft,
                             painter.fontMetrics().elidedText("User-defined alignment", Qt.TextElideMode.ElideRight, max(1,self.width()//2-20)))
        self._draw_edges(painter)
        painter.end()

    def _draw_edges(self,painter):
        painter.setPen(QColor("#cbd5e1"))
        bounds = QRectF(self.contentsRect()).adjusted(4, 4, -4, -4)
        from piriview.rendering.annotations import edge_labels
        labels=edge_labels(self.orientation_geometry,self.transform.rotation_deg) if self.orientation_geometry else self.edge_labels
        for text, alignment in zip(labels, (
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter,
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
        )):
            painter.drawText(bounds, alignment, text)

    def _draw_cursors(self,painter,cursors):
        for cursor in cursors:
            if cursor is None:
                continue
            centre, radii = cursor
            position = self.image_to_widget(*centre)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path=QPainterPath()
            path.addEllipse(QRectF(centre[1]-radii[1],centre[0]-radii[0],2*radii[1],2*radii[0]))
            path=self.image_transform().map(path)
            for color, width in (("#101820", 4), ("#7bffb0", 1.5)):
                painter.setPen(QPen(QColor(color), width))
                painter.drawPath(path)
                painter.drawLine(position-QPointF(3, 0), position+QPointF(3, 0))
                painter.drawLine(position-QPointF(0, 3), position+QPointF(0, 3))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resized.emit()

