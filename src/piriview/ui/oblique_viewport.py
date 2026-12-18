"""Planning gestures in screen coordinates; physical rotation belongs to the app."""
from PySide6.QtCore import Qt, Signal
from piriview.ui.viewport import ViewportWidget


class ObliqueViewport(ViewportWidget):
    rotation_requested = Signal(int, object, object)

    def __init__(self, cell_id, parent=None):
        super().__init__(cell_id, parent)
        self._rotation_pixel = None
        self.set_crosshair_enabled(True)
        self.pet_display_button.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.image_label.planning_lines:
            local = self._curtain_local(event.position())
            pixel = self.image_label.widget_to_image(local)
            point = self.image_label.planning_point
            centre = self.image_label.image_to_widget(*point) if point is not None else None
            near_centre = centre is not None and (local-centre).manhattanLength() < 16
            if pixel is not None and not near_centre:
                for line in self.image_label.planning_lines:
                    a, b = self.image_label.image_to_widget(*line.start), self.image_label.image_to_widget(*line.end)
                    d, p = b-a, local-a
                    denominator = d.x()*d.x()+d.y()*d.y()
                    if denominator == 0:
                        continue
                    t = max(0., min(1., (p.x()*d.x()+p.y()*d.y())/denominator))
                    if (local-(a+d*t)).manhattanLength() <= 10:
                        self.activated.emit(self.cell_id)
                        self._rotation_pixel = pixel
                        event.accept()
                        return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._rotation_pixel is not None and event.buttons() & Qt.MouseButton.LeftButton:
            pixel = self.image_label.widget_to_image(self._curtain_local(event.position()))
            if pixel is not None:
                start = self._rotation_pixel
                self._rotation_pixel = pixel
                self.rotation_requested.emit(self.cell_id, start, pixel)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._rotation_pixel is not None:
            self._rotation_pixel = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def hideEvent(self, event):
        self._rotation_pixel = None
        super().hideEvent(event)

    def mouseDoubleClickEvent(self, event):
        event.accept()
