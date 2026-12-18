from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPixmap, QPainter, QColor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout

from piriview.rendering.overlays import ViewportOverlay
from piriview.core.view_transform import ViewTransform
from piriview.ui.image_canvas import ImageCanvas
from piriview.ui.icons import set_button_icon, symbol_icon


class CornerLabel(QLabel):
    """Fixed corner text with elision; metadata never changes canvas geometry."""
    def __init__(self, parent, right=False):
        super().__init__(parent)
        self.right = right
        font = self.font()
        font.setPointSizeF(9)
        self.setFont(font)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent; border: none;")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setFont(self.font())
        align = Qt.AlignmentFlag.AlignRight if self.right else Qt.AlignmentFlag.AlignLeft
        for i, line in enumerate(self.text().splitlines()):
            text = self.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, self.width() - 2)
            y = i * self.fontMetrics().lineSpacing()
            rect = self.rect().adjusted(0, y, -1, 0)
            painter.setPen(QColor("black"))
            painter.drawText(rect.translated(1, 1), align | Qt.AlignmentFlag.AlignTop, text)
            painter.setPen(QColor("#dbe4ef"))
            painter.drawText(rect, align | Qt.AlignmentFlag.AlignTop, text)


class ViewportWidget(QFrame):
    """Presentation-only viewport for one exact Nav2 cell."""

    view_requested = Signal(int, str, float, float, float)
    maximize_requested = Signal(int)
    curtain_requested = Signal(int, str, float)
    curtain_toggled = Signal(int, str, bool)
    pet_display_requested = Signal(int)
    activated = Signal(int)
    slice_step = Signal(int, int)
    window_level_delta = Signal(int, float, float)
    crosshair_requested = Signal(int, float, float)
    measurement_requested = Signal(int, str, object, object)
    segment_requested = Signal(int, str, object)
    measurement_cancelled = Signal(int)
    measurement_text_requested = Signal(int, str)
    cursor_position_changed = Signal(int, object)
    slice_menu_requested = Signal(int, object)

    def __init__(self, cell_id: int, parent=None, *, external_controls=False):
        super().__init__(parent)
        self.cell_id = int(cell_id)
        self.external_controls = external_controls
        self.setObjectName(f"viewport_{self.cell_id}")
        self._rotation_drag = None
        self.rotation_guard = lambda: True
        self.derived_adapter = None
        self._fusion_context = None
        self._curtain_dragging = False
        self._source_pixmap: QPixmap | None = None
        self._pixel_spacing = (1.0, 1.0)
        self._window_level_enabled = False
        self._wl_last_position: QPointF | None = None
        self._crosshair_enabled = False
        self._crosshair_dragging = False
        self._pan_enabled = False
        self._pan_last_position = None
        self._pan_button = None
        self._right_pan_dragged = False
        self._right_pan_origin = None
        self._view_context = None
        self._measurement_mode = "none"
        self.segment_mode = False
        self.segment_seed_mode = False
        self.segment_contour_mode = False
        self.segment_radii = None
        self._segment_pressed = False
        self._measurement_pressed = False
        self._measurement_drag_hit = (None, None, None)
        self._measurement_hover = None
        self.measurement_enabled = False
        self.measurement_editable = False
        self.measurement_polygon_draft = False
        self.smart_seed_radii = None
        self.smart_add_mode = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumSize(180, 140)

        layout = QVBoxLayout(self)
        self.title_label = QLabel(f"Viewport {self.cell_id + 1}")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.image_label = ImageCanvas()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumSize(1, 1)
        self.image_label.resized.connect(self._update_pixmap)

        self.info_label = CornerLabel(self.image_label)
        self.plane_label = CornerLabel(self.image_label, right=True)
        self.display_label = CornerLabel(self.image_label)
        self.slab_label = CornerLabel(self.image_label, right=True)
        self.zoom_label = CornerLabel(self.image_label, right=True)
        self.image_label.resized.connect(self._position_annotations)
        for label in (self.title_label, self.image_label):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(1)

        title = QHBoxLayout()
        self.cell_controls = title
        self.title_label.setText(f"{self.cell_id + 1}")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        title.addWidget(self.title_label, 1)
        self.sync_indicator = QLabel()
        self.sync_indicator.setFixedSize(16, 16)
        policy = self.sync_indicator.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.sync_indicator.setSizePolicy(policy)
        self.sync_indicator.hide()
        title.addWidget(self.sync_indicator)
        if not external_controls:
            self.fit_button = QToolButton()
            self.fit_button.setText("Fit")
            self.fit_button.setEnabled(False)
            self.fit_button.setToolTip("Fit and centre this image")
            self.fit_button.clicked.connect(lambda: self.view_requested.emit(self.cell_id, "fit", self.image_label.fit_zoom(), 0., 0.))
            title.addWidget(self.fit_button)
            self.pet_display_button = QToolButton()
            self.pet_display_button.setText("Overlay…")
            self.pet_display_button.setEnabled(False)
            self.pet_display_button.setToolTip("Adjust this fused cell's overlay range (Min/Max) and colormap")
            self.pet_display_button.clicked.connect(lambda: self.pet_display_requested.emit(self.cell_id))
            title.addWidget(self.pet_display_button)
            self.curtain_button = QToolButton()
            self.curtain_button.setText("Curtain")
            self.curtain_button.setCheckable(True)
            self.curtain_button.setEnabled(False)
            self.curtain_button.setToolTip("Reveal or hide the fused overlay by dragging the image divider")
            self.curtain_button.toggled.connect(self._toggle_curtain)
            title.addWidget(self.curtain_button)
            for button, icon in ((self.fit_button, "fit"), (self.pet_display_button, "pet"), (self.curtain_button, "curtain")):
                set_button_icon(button, icon, icon_only=True, light=True)
        layout.addLayout(title)
        from .slice_slider import SliceSlider
        self.slice_scrollbar = SliceSlider(self)
        self.slice_scrollbar.setMinimumWidth(18)
        image_row = QHBoxLayout();image_row.setContentsMargins(0,0,0,0);image_row.setSpacing(0)
        self.image_row = image_row
        self.auxiliary_widget = None
        image_row.addWidget(self.image_label,1);image_row.addWidget(self.slice_scrollbar)
        layout.addLayout(image_row,1)
        self.set_selected(False)

    def add_cell_control(self, widget):
        self.cell_controls.addWidget(widget)

    def set_auxiliary_widget(self, widget):
        """Attach a module-owned panel beside the image, inside this stable cell."""
        if self.auxiliary_widget is not None:
            self.image_row.removeWidget(self.auxiliary_widget)
            self.auxiliary_widget.hide()
        self.auxiliary_widget = widget
        if widget is not None: self.image_row.insertWidget(1, widget)

    def set_fusion_state(self, dataset_id, orientation, display):
        context = (dataset_id, orientation) if display is not None else None
        if context != self._fusion_context or display is None or not display.curtain_enabled or not display.overlay_visible:
            self._curtain_dragging = False
        self._fusion_context = context
        if not self.external_controls:
            self.pet_display_button.setEnabled(display is not None)
            self.curtain_button.blockSignals(True)
            self.curtain_button.setEnabled(display is not None)
            self.curtain_button.setChecked(display is not None and display.curtain_enabled)
            self.curtain_button.blockSignals(False)
        self.image_label.curtain_position = display.curtain_position if display and display.curtain_enabled and display.overlay_visible else None
        self.image_label.update()

    def _toggle_curtain(self, enabled):
        if self._fusion_context is not None:
            self.curtain_toggled.emit(self.cell_id, self._fusion_context[0], enabled)

    def _curtain_local(self, position):
        return position - QPointF(self.image_label.pos())

    def _emit_curtain(self, position):
        rect = self.image_label.image_rect()
        if not rect.isEmpty() and self._fusion_context is not None:
            pixel=self.image_label.widget_to_image(self._curtain_local(position),unbounded=True)
            if pixel is None:return
            value = max(0., min(1., (pixel[1]+.5) / self.image_label.image_shape[1]))
            self.curtain_requested.emit(self.cell_id, self._fusion_context[0], value)

    def set_sync_membership(self, member, enabled, ready):
        self.sync_indicator.setVisible(member)
        color = "#89ceff" if enabled and ready else "#a2adba"
        self.sync_indicator.setPixmap(symbol_icon("link", color).pixmap(14, 14))
        self.sync_indicator.setToolTip("Sync member · " + ("linked" if enabled and ready else "no matching peer" if enabled else "Sync off"))

    def set_selected(self, selected: bool) -> None:
        # Activation must not move the displayed image under an incoming click.
        color = "#71b9f0" if selected else "#566270"
        self.setStyleSheet(f"QFrame#viewport_{self.cell_id} {{ background: black; border: 2px solid {color}; }}"
            "QLabel { color: #cbd5e1; background: transparent; }"
            "QToolButton { color: #cbd5e1; background: #14202e; border: 0; padding: 2px 4px; }"
            "QToolButton:disabled { color: #526071; } QToolButton:checked { background: #23577b; }")

    def set_view_transform(self, transform: ViewTransform, context=None):
        if context is None:context=self._view_context
        if context != self._view_context:
            if self._rotation_drag is not None:
                self._rotation_drag=None;self.releaseMouse()
            self._pan_last_position = None
            self._wl_last_position = None
            self._crosshair_dragging = False
            self._curtain_dragging = False
        self._view_context = context
        self.image_label.transform = transform
        self.zoom_label.setText(f"Zoom {transform.zoom:.0%} of fit")
        self._position_annotations()
        self.image_label.update()

    def set_pan_enabled(self, enabled):
        self._pan_enabled = bool(enabled)
        if not enabled:
            self._pan_last_position = None
        self.refresh_measurement_cursor()

    def set_measurement_mode(self, mode):
        if mode != self._measurement_mode:
            self._measurement_pressed = False
        self._measurement_mode = mode
        self.refresh_measurement_cursor()

    def cancel_segment_gesture(self):
        self._segment_pressed = False
        self.image_label.brush_cursor = None
        self.image_label.update()

    @property
    def navigation_drag_enabled(self):
        return self._pan_enabled or self._window_level_enabled

    def _measurement_interactions(self):
        return self.measurement_enabled and not (self.segment_mode or self._pan_enabled or self._window_level_enabled or self._crosshair_enabled)

    def refresh_measurement_cursor(self):
        from piriview.ui.measurement_overlay import measurement_hit, hit_cursor
        self.image_label.brush_cursor = None
        if self.segment_mode:
            self.image_label.smart_seed_cursor = None
            self.setCursor(Qt.CursorShape.CrossCursor if self.segment_radii else Qt.CursorShape.ForbiddenCursor)
            if self._measurement_hover is not None and self.segment_radii is not None:
                point = self.image_label.widget_to_image(self._measurement_hover-QPointF(self.image_label.pos()))
                if point is not None:
                    if self.segment_seed_mode:
                        self.image_label.smart_seed_cursor = (point, (.5, .5))
                    else:
                        self.image_label.brush_cursor = (point, self.segment_radii)
            self.image_label.update()
            return
        cursor = None
        if self._measurement_interactions():
            hit = self._measurement_drag_hit if self._measurement_pressed else (
                measurement_hit(self.image_label, self._measurement_hover-QPointF(self.image_label.pos()))
                if self._measurement_hover is not None else (None, None, None))
            cursor = hit_cursor(self.image_label, hit, self.measurement_editable, self._measurement_pressed)
        if cursor is None:
            cursor = (Qt.CursorShape.OpenHandCursor if self._pan_enabled else
                      Qt.CursorShape.CrossCursor if self._crosshair_enabled or self._measurement_mode in ("distance", "circle", "ellipse", "polygon", "freehand", "magnetic", "smart", "arrow", "text") else
                      Qt.CursorShape.ArrowCursor)
        self.setCursor(cursor)
        seed = None
        if self._measurement_interactions() and self._measurement_mode == "smart" and self.smart_seed_radii is not None and self._measurement_hover is not None:
            point = self.image_label.widget_to_image(self._measurement_hover-QPointF(self.image_label.pos()))
            if point is not None and (self.smart_add_mode or hit[0] is None or self.measurement_polygon_draft):
                seed = (tuple(round(v) for v in point), self.smart_seed_radii)
        self.image_label.smart_seed_cursor = seed
        self.image_label.update()

    def leaveEvent(self, event):
        self.cursor_position_changed.emit(self.cell_id, None)
        self._measurement_hover = None
        self.refresh_measurement_cursor()
        super().leaveEvent(event)

    def _measurement_event(self, phase, position, *, force_create=False):
        from piriview.ui.measurement_overlay import measurement_hit
        local = position - QPointF(self.image_label.pos())
        hit = measurement_hit(self.image_label, local) if phase == "begin" and not force_create else (None, None, None)
        active_hit = hit if phase == "begin" else self._measurement_drag_hit
        # Upright glyph boxes and screen-sized handles can extend beyond the
        # rotated source polygon. Domain owners still validate medical edits;
        # new point creation retains the bounded source/viewport hit test.
        point = self.image_label.widget_to_image(local,unbounded=active_hit[0] is not None)
        if point is not None:
            if phase == "begin":
                self._measurement_drag_hit = hit
            self.measurement_requested.emit(self.cell_id, phase, point, hit)
            self.refresh_measurement_cursor()
        elif phase == "finish":
            self.measurement_cancelled.emit(self.cell_id)

    def set_corner_details(self, series, plane, display, edges=("", "", "", ""), *, geometry=None):
        self.info_label.setText(series)
        self.plane_label.setText(plane)
        self.display_label.setText(display)
        self.image_label.edge_labels = edges
        self.image_label.orientation_geometry = geometry
        self._update_details_tooltip()
        self._position_annotations()
        self.image_label.update()

    def _update_details_tooltip(self):
        self.setToolTip("\n".join(label.text() for label in
            (self.info_label, self.plane_label, self.display_label, self.slab_label, self.zoom_label))
            + "\n" + self.slab_label.toolTip())

    def _position_annotations(self):
        width, height = self.image_label.width(), self.image_label.height()
        half = max(1, (width - 28) // 2)
        for label, right, bottom, offset in (
            (self.info_label, False, False, 0), (self.plane_label, True, False, 0),
            (self.display_label, False, True, 18), (self.slab_label, True, True, 36),
            (self.zoom_label, True, True, 18),
        ):
            lines = min(4, max(1, len(label.text().splitlines())))
            h = lines * label.fontMetrics().lineSpacing() + 2
            label.setGeometry(width - half - 8 if right else 8,
                              max(4, height - h - offset) if bottom else 5, half, h)
            label.setToolTip(label.text() if label is not self.slab_label else label.toolTip())

    def set_window_level_enabled(self, enabled: bool) -> None:
        self._window_level_enabled = bool(enabled)
        if not self._window_level_enabled:
            self._wl_last_position = None
        self.refresh_measurement_cursor()

    def set_crosshair_enabled(self, enabled: bool) -> None:
        self._crosshair_enabled = bool(enabled)
        if not self._crosshair_enabled:
            self._crosshair_dragging = False
        self.refresh_measurement_cursor()

    def set_overlay(self, overlay: ViewportOverlay) -> None:
        self.image_label.set_overlay(overlay)

    def set_overlay_colors(self, colors) -> None:
        self.image_label.set_overlay_colors(colors)

    def set_state_text(self, text: str) -> None:
        self.info_label.setText(str(text))

    def clear_image(self) -> None:
        self._measurement_pressed = False
        self.image_label.measurement_overlays = ()
        self.set_fusion_state(None, None, None)
        self._source_pixmap = None
        self._pan_last_position = None
        self.set_view_transform(ViewTransform())
        if not self.external_controls:
            self.fit_button.setEnabled(False)
        self.set_corner_details("", "", "")
        self.zoom_label.clear()
        self._wl_last_position = None
        self._crosshair_dragging = False
        self.image_label.image_shape = None
        self.image_label.set_overlay(ViewportOverlay())
        self.image_label.setPixmap(QPixmap())
        self.image_label.setText("Empty")
        self.info_label.clear()
        self.set_slab_text("", "")

    def set_slab_text(self, text: str, detail: str) -> None:
        self.slab_label.setText(text)
        self.slab_label.setToolTip(detail)
        self._update_details_tooltip()
        self._position_annotations()

    def set_grayscale_image(
        self, image: np.ndarray, info_text: str = "",
        *, pixel_spacing: tuple[float, float] = (1.0, 1.0),
    ) -> None:
        array = np.asarray(image)
        if array.ndim != 2:
            raise ValueError("ViewportWidget expects a 2D grayscale image")
        self._set_image(array, QImage.Format.Format_Grayscale8, info_text, pixel_spacing)

    def set_rgb_image(
        self, image: np.ndarray, info_text: str = "",
        *, pixel_spacing: tuple[float, float] = (1.0, 1.0),
    ) -> None:
        array = np.asarray(image)
        if array.ndim != 3 or array.shape[2] != 3:
            raise ValueError("ViewportWidget expects an RGB image with three channels")
        self._set_image(array, QImage.Format.Format_RGB888, info_text, pixel_spacing)

    def _set_image(self, array: np.ndarray, image_format: QImage.Format, info_text: str,
                   pixel_spacing: tuple[float, float]) -> None:
        array = np.ascontiguousarray(array, dtype=np.uint8)
        if len(pixel_spacing) != 2 or any(not np.isfinite(v) or v <= 0 for v in pixel_spacing):
            raise ValueError("Display pixel spacing must be positive and finite")
        self._pixel_spacing = tuple(float(v) for v in pixel_spacing)

        height, width = array.shape[:2]
        qimage = QImage(
            array.data,
            int(width),
            int(height),
            int(array.strides[0]),
            image_format,
        ).copy()

        self._source_pixmap = QPixmap.fromImage(qimage)
        if not self.external_controls:
            self.fit_button.setEnabled(True)
        self.image_label.image_shape = (height, width)
        self.image_label.setText("")
        self.info_label.setText(str(info_text))
        self._update_pixmap()

    def _update_pixmap(self) -> None:
        if self._source_pixmap is None:
            return
        self.image_label.pixel_spacing = self._pixel_spacing
        self.image_label.setPixmap(self._source_pixmap)
        self.image_label.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_pixmap()

    def hideEvent(self, event):
        self._segment_pressed = False
        self.segment_requested.emit(self.cell_id, "cancel", None)
        self._measurement_pressed = False
        self.measurement_cancelled.emit(self.cell_id)
        self._pan_last_position = None
        self._curtain_dragging = False
        self._wl_last_position = None
        self._crosshair_dragging = False
        super().hideEvent(event)

    def _can_start_display_rotation(self):
        return self.rotation_guard() and not (self._measurement_pressed or self._segment_pressed
            or self.measurement_polygon_draft or self._pan_last_position is not None
            or self._crosshair_dragging or self._curtain_dragging or self._wl_last_position is not None
            or getattr(self,"_rotation_pixel",None) is not None)

    def handle_display_rotation(self, event):
        """Shared gesture owner. Logical Qt pixels give 0.5 degrees per horizontal pixel."""
        from PySide6.QtCore import QEvent
        kind = event.type()
        if self._rotation_drag is not None:
            origin, angle = self._rotation_drag
            if kind == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
                event.accept(); return True
            if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self._rotation_drag = None
                self.view_requested.emit(self.cell_id,"rotate_set",angle,0.,0.)
                self.releaseMouse(); event.accept(); return True
            if kind == QEvent.Type.MouseMove:
                self.view_requested.emit(self.cell_id,"rotate_set",angle+(event.position().x()-origin)*.5,0.,0.)
                event.accept(); return True
            if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._rotation_drag = None; self.releaseMouse(); event.accept(); return True
            if kind in (QEvent.Type.Hide,QEvent.Type.FocusOut):
                self._rotation_drag = None; self.releaseMouse()
                self.view_requested.emit(self.cell_id,"rotate_set",angle,0.,0.)
            if kind == QEvent.Type.Wheel: event.accept(); return True
        if self._source_pixmap is None: return False
        shift = event.modifiers() == Qt.KeyboardModifier.ShiftModifier if hasattr(event,"modifiers") else False
        if kind in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress) and shift:
            key=event.key()
            if key not in (Qt.Key.Key_Left,Qt.Key.Key_Right,Qt.Key.Key_0,Qt.Key.Key_ParenRight,Qt.Key.Key_Equal): return False
            # Child text/numeric controls retain their keyboard shortcuts.
            if not self.hasFocus(): return False
            event.accept()
            if kind == QEvent.Type.KeyPress and self._can_start_display_rotation():
                self.view_requested.emit(self.cell_id,"rotate_set" if key in (Qt.Key.Key_0,Qt.Key.Key_ParenRight,Qt.Key.Key_Equal) else "rotate",
                                         0. if key in (Qt.Key.Key_0,Qt.Key.Key_ParenRight,Qt.Key.Key_Equal) else 90. if key==Qt.Key.Key_Right else -90.,0.,0.)
            return True
        if kind == QEvent.Type.MouseButtonPress and shift and event.button()==Qt.MouseButton.LeftButton:
            local=event.position()-QPointF(self.image_label.pos())
            if not self.image_label.rect().contains(local.toPoint()):return False
            event.accept()
            if self._can_start_display_rotation():
                self.setFocus(Qt.FocusReason.MouseFocusReason); self.activated.emit(self.cell_id)
                self._rotation_drag=(event.position().x(),self.image_label.transform.rotation_deg)
                self.grabMouse()
            return True
        return False

    def event(self,event):
        if hasattr(self,"_rotation_drag") and self.handle_display_rotation(event): return True
        return super().event(event)

    def mousePressEvent(self, event):
        from piriview.ui.measurement_overlay import measurement_hit
        self._measurement_hover = event.position()
        self.cursor_position_changed.emit(self.cell_id, event.position())
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self.activated.emit(self.cell_id)
        local = self._curtain_local(event.position())
        if event.button() == Qt.MouseButton.LeftButton and self.segment_mode:
            self._segment_pressed = True
            self.segment_requested.emit(self.cell_id, "begin", self.image_label.widget_to_image(local))
            event.accept()
            return
        if (self._source_pixmap is not None and self.image_label.rect().contains(local.toPoint())
                and (event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton)
                     or event.button() == Qt.MouseButton.LeftButton and self._pan_enabled)):
            self._pan_last_position = event.position()
            self._pan_button = event.button()
            if event.button() == Qt.MouseButton.RightButton:
                self._right_pan_dragged = False
                self._right_pan_origin = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        hit = measurement_hit(self.image_label, local)
        if (event.button() == Qt.MouseButton.LeftButton and self._measurement_interactions()
                and (self._measurement_mode != "none" or hit[0] is not None)):
            self._measurement_pressed = True
            self._measurement_event("begin", event.position(), force_create=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            event.accept()
            return
        position = self.image_label.curtain_position
        local = self._curtain_local(event.position())
        pixel=self.image_label.widget_to_image(local)
        if event.button() == Qt.MouseButton.LeftButton and position is not None and pixel is not None:
            col=position*self.image_label.image_shape[1]-.5
            on_line=self.image_label.image_to_widget(pixel[0],col)
            if (on_line-local).manhattanLength()<=9:
                self._curtain_dragging = True
                self._emit_curtain(event.position())
                event.accept()
                return
        if event.button() == Qt.MouseButton.LeftButton and self._crosshair_enabled and self.derived_adapter is None:
            self._crosshair_dragging = self._emit_crosshair(event.position())
            event.accept()
            return
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._window_level_enabled
            and self._source_pixmap is not None
        ):
            self._wl_last_position = event.position()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        self._measurement_hover = event.position()
        self.cursor_position_changed.emit(self.cell_id, event.position())
        if self._segment_pressed and event.buttons() & Qt.MouseButton.LeftButton:
            self.segment_requested.emit(self.cell_id, "move", self.image_label.widget_to_image(self._curtain_local(event.position())))
            self.refresh_measurement_cursor()
            event.accept()
            return
        if not event.buttons() and self.segment_contour_mode:
            self.segment_requested.emit(self.cell_id, "hover", self.image_label.widget_to_image(self._curtain_local(event.position())))
        if not event.buttons():
            self.refresh_measurement_cursor()
            if self.measurement_polygon_draft and self._measurement_interactions():
                self._measurement_event("move", event.position())
        if self._measurement_pressed and event.buttons() & Qt.MouseButton.LeftButton:
            self._measurement_event("move", event.position())
            event.accept()
            return
        if self._pan_last_position is not None and event.buttons() & self._pan_button:
            delta = event.position() - self._pan_last_position
            if self._pan_button == Qt.MouseButton.RightButton and self._right_pan_origin is not None:
                total = event.position() - self._right_pan_origin
                if abs(total.x()) + abs(total.y()) > 2:
                    self._right_pan_dragged = True
            self._pan_last_position = event.position()
            self.view_requested.emit(self.cell_id, "pan", *self.image_label.unrotated_delta(delta), 0.)
            event.accept()
            return
        if self._curtain_dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_curtain(event.position())
            event.accept()
            return
        if self._crosshair_enabled and self._crosshair_dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self._emit_crosshair(event.position())
            event.accept()
            return
        if (
            self._window_level_enabled
            and self._source_pixmap is not None
            and self._wl_last_position is not None
            and bool(event.buttons() & Qt.MouseButton.LeftButton)
        ):
            position = event.position()
            delta = position - self._wl_last_position
            self._wl_last_position = position
            self.window_level_delta.emit(
                self.cell_id,
                float(delta.x()),
                float(delta.y()),
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._segment_pressed and event.button() == Qt.MouseButton.LeftButton:
            self._segment_pressed = False
            self.segment_requested.emit(self.cell_id, "finish", self.image_label.widget_to_image(self._curtain_local(event.position())))
            event.accept()
            return
        if self._measurement_pressed and event.button() == Qt.MouseButton.LeftButton:
            self._measurement_pressed = False
            self._measurement_event("finish", event.position())
            event.accept()
            return
        if self._pan_last_position is not None and event.button() == self._pan_button:
            self._pan_last_position = None
            self.set_pan_enabled(self._pan_enabled)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._curtain_dragging:
            self._emit_curtain(event.position())
            self._curtain_dragging = False
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._crosshair_dragging:
            self._crosshair_dragging = False
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self._wl_last_position is not None:
            self._wl_last_position = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        local = self._curtain_local(QPointF(event.pos()))
        if self._right_pan_dragged:
            self._right_pan_dragged = False
            event.accept()
            return
        if self.image_label.rect().contains(local.toPoint()) and self._source_pixmap is not None:
            self.slice_menu_requested.emit(self.cell_id, event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)

    def _emit_crosshair(self, position: QPointF) -> bool:
        point = self.image_label.widget_to_image(position - QPointF(self.image_label.pos()))
        if point is None:
            return False
        self.crosshair_requested.emit(self.cell_id, *point)
        return True

    def mouseDoubleClickEvent(self, event):
        if self.segment_mode:
            self.segment_requested.emit(self.cell_id, "cancel", None)
            self._segment_pressed = False
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self.measurement_polygon_draft and self._measurement_interactions():
                self._measurement_pressed = False
                self._measurement_event("close", event.position())
                event.accept()
                return
            from piriview.ui.measurement_overlay import measurement_hit
            hit = measurement_hit(self.image_label, event.position()-QPointF(self.image_label.pos()))
            self._measurement_pressed = False
            self.measurement_cancelled.emit(self.cell_id)
            self._pan_last_position = self._wl_last_position = None
            self._crosshair_dragging = self._curtain_dragging = False
            annotation = next((a for a in self.image_label.measurement_overlays if a.annotation_id == hit[0]), None)
            if self._measurement_interactions() and (hit[1] == "label" or annotation and annotation.kind == "text"):
                self.measurement_text_requested.emit(self.cell_id, hit[0])
                event.accept()
                return
            self.maximize_requested.emit(self.cell_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        if self._source_pixmap is None:
            super().wheelEvent(event)
            return

        delta_y = int(event.angleDelta().y()) or int(event.pixelDelta().y())
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            point = self._curtain_local(event.position())
            anchor = self.image_label.unrotated_delta(point-QRectF(self.image_label.contentsRect()).center())
            self.view_requested.emit(self.cell_id, "zoom", *anchor, delta_y / 120.)
            event.accept()
            return
        if delta_y == 0:
            super().wheelEvent(event)
            return

        steps = int(delta_y / 120)
        if steps == 0:
            steps = 1 if delta_y > 0 else -1

        self.slice_step.emit(self.cell_id, steps)
        event.accept()
