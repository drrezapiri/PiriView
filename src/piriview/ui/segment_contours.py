"""Compact magnetic segmentation controls and image-space vector presentation."""
from time import monotonic
from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QPushButton, QDoubleSpinBox, QListWidget, QListWidgetItem, QLabel, QComboBox, QCheckBox)
from piriview.core.roi import RoiAssistance
from piriview.segmentation.contours import compute_contour, calculate_interpolation
from piriview.segmentation.refinement import RefinementOptions
from .icons import set_button_icon
from .roi_worker import RoiWorker
from .background import run_effect_task


class ContourControls(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.target = QLabel()
        self.target.setWordWrap(True)
        layout.addWidget(self.target)
        self.settings_button = self.button("Guidance settings", "preferences", True)
        layout.addWidget(self.settings_button)
        self.settings = QWidget()
        form = QFormLayout(self.settings)
        form.setContentsMargins(0, 0, 0, 0)
        self.edge, self.smooth, self.margin = QDoubleSpinBox(), QDoubleSpinBox(), QDoubleSpinBox()
        for spin, label, low, high, value, suffix in (
            (self.edge, "Edge attraction", 0, 100, 10, ""),
            (self.smooth, "Smoothing", 0, 10, .6, " mm"),
            (self.margin, "Search margin", 1, 100, 12, " mm")):
            spin.setRange(low, high); spin.setValue(value); spin.setDecimals(1)
            spin.setSuffix(suffix); spin.setKeyboardTracking(False)
            spin.setAccessibleName("Magnetic " + label)
            form.addRow(label, spin)
        self.edge.setToolTip("Attraction to locally scaled image edges and their direction. A modest turn penalty reduces zigzags. Window/level does not change the path.")
        self.smooth.setToolTip("Physical image smoothing for magnetic drawing and image-guided interpolation. Larger values can blur thin edges. Existing saved keys and masks change only through Edit or Apply.")
        self.margin.setToolTip("Physical search margin around each anchor pair; closer anchors keep live-wire responsive")
        layout.addWidget(self.settings)
        self.settings.hide()
        self.settings_button.toggled.connect(self.settings.setVisible)
        self.draw = self.button("Draw key", "magnetic", True)
        self.edit = self.button("Edit key", "edit", True)
        row = QHBoxLayout(); row.addWidget(self.draw); row.addWidget(self.edit); layout.addLayout(row)
        self.close = self.button("Close key", "check")
        self.cancel = self.button("Cancel", "close")
        row = QHBoxLayout(); row.addWidget(self.close); row.addWidget(self.cancel); layout.addLayout(row)
        self.draw.setToolTip("Draw or replace a key on this native slice. Place at least three anchors, then click the first anchor or Close key. Stored keys do not change mask voxels until Apply.")
        self.edit.setToolTip("Drag a saved key's anchors to recompute its magnetic boundary; release saves one undoable key edit")
        self.close.setToolTip("Close and store the current contour as one undoable key action")
        self.cancel.setToolTip("Discard the unfinished contour; saved keys and applied masks remain")
        self.keys = QListWidget()
        self.keys.setFixedHeight(65)
        self.keys.setAccessibleName("Magnetic key slices")
        self.keys.setToolTip("Select a key to recall its slice. Indices refer to the original mask grid.")
        layout.addWidget(self.keys)
        self.previous = self.button("Previous key", "up")
        self.next = self.button("Next key", "down")
        self.delete = self.button("Delete key", "clear")
        row = QHBoxLayout()
        for b in (self.previous, self.next, self.delete):
            b.setText(""); row.addWidget(b)
        layout.addLayout(row)
        self.refine = QCheckBox("Follow image edges")
        self.refine.setAccessibleName("Refine interpolated slices using image edges")
        self.refine.setToolTip("Refine intermediate shapes using original image boundaries. Manual keys stay exact. Turn off for shape-only interpolation. Settings are temporary.")
        layout.addWidget(self.refine)
        self.refinement_settings = QWidget()
        refinement_form = QVBoxLayout(self.refinement_settings)
        refinement_form.setContentsMargins(0, 0, 0, 0)
        refinement_form.setSpacing(2)
        self.displacement = QDoubleSpinBox()
        self.displacement.setRange(0, 10); self.displacement.setValue(2)
        self.displacement.setDecimals(1); self.displacement.setSuffix(" mm")
        self.displacement.setKeyboardTracking(False)
        self.displacement.setAccessibleName("Maximum interpolation displacement")
        self.displacement.setToolTip("Maximum distance from the initial mask for changed voxels, in physical millimetres. Zero retains shape-only interpolation. Smaller than one voxel may allow no change.")
        refinement_form.addWidget(QLabel("Maximum movement"))
        refinement_form.addWidget(self.displacement)
        layout.addWidget(self.refinement_settings)
        self.refinement_settings.hide()
        self.refine.toggled.connect(self.refinement_settings.setVisible)
        self.operation = QComboBox()
        for title, value in (("Add", "add"), ("Remove", "remove"), ("Replace between keys", "replace")):
            self.operation.addItem(title, value)
        self.operation.setAccessibleName("Magnetic interpolation operation")
        self.operation.setToolTip("Add fills contours; Remove erases selected-label voxels inside them. Replace also clears the selected label outside contours between the first and last keys. Locked regions are protected.")
        layout.addWidget(self.operation)
        self.apply = self.button("Apply interpolation", "check")
        self.apply.setToolTip("Apply keys and signed-distance interpolation between them as one undoable edit. One key affects only its slice. Nothing grows beyond the first or last key.")
        layout.addWidget(self.apply)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

    @staticmethod
    def button(text, icon, checkable=False):
        b = QPushButton(text)
        b.setCheckable(checkable)
        set_button_icon(b, icon)
        b.setAccessibleName(text)
        b.setToolTip(text)
        return b

    def options(self):
        return RoiAssistance(edge_attraction=self.edge.value(), smoothing_mm=self.smooth.value(),
                             search_margin_mm=self.margin.value())


class ContourPresenter:
    def __init__(self, segment):
        self.segment = segment
        self.window, self.tools, self.service = segment.window, segment.tools, segment.service
        self.panel = segment.panel.contours
        self.worker = RoiWorker(self.deliver, self.window, compute_contour)
        self.hover_time = 0.
        self.drag_index = None
        p = self.panel
        p.draw.toggled.connect(lambda checked: self.arm(False, checked))
        p.edit.toggled.connect(lambda checked: self.arm(True, checked))
        p.close.clicked.connect(lambda: self.submit(None, "close"))
        p.cancel.clicked.connect(self.disarm)
        p.apply.clicked.connect(self.apply)
        p.delete.clicked.connect(self.delete)
        p.keys.itemClicked.connect(self.recall)
        p.previous.clicked.connect(lambda: self.navigate(-1))
        p.next.clicked.connect(lambda: self.navigate(1))
        for spin in (p.edge, p.smooth, p.margin):
            spin.valueChanged.connect(self.disarm)
        self.window.destroyed.connect(self.worker.stop)

    @property
    def mode(self):
        return "magnetic_edit" if self.panel.edit.isChecked() else "magnetic_draw" if self.panel.draw.isChecked() else "none"

    def disarm(self):
        active = self.mode != "none" or self.service.contour_draft is not None
        self.worker.stop()
        self.drag_index = None
        self.service.cancel_stroke()
        for b in (self.panel.draw, self.panel.edit):
            b.blockSignals(True); b.setChecked(False); b.blockSignals(False)
        if active:
            self.tools.contours_changed()

    def arm(self, edit, checked):
        if not checked:
            self.disarm()
            return
        other = self.panel.draw if edit else self.panel.edit
        other.blockSignals(True); other.setChecked(False); other.blockSignals(False)
        self.worker.stop()
        self.window._activate_segmentation_tool()
        self.window.measurement_presenter.disarm()
        self.window.view_controls.pan_button.setChecked(False)
        self.window.wl_tool_button.setChecked(False)
        self.window.crosshair_tool_button.setChecked(False)
        try:
            self.tools.begin_contour(self.window.controller.active_cell_id(), self.panel.options(), edit=edit)
            self.panel.summary.setText("Drag an anchor; release saves the key." if edit else "Place at least three anchors, then click the first anchor or Close key.")
        except (ValueError, KeyError) as error:
            self.disarm()
            self.panel.summary.setText(str(error))

    def submit(self, point, action):
        if self.worker.locked:
            return
        try:
            request = self.tools.contour_request(self.window.controller.active_cell_id(), point, action)
            self.worker.submit(request)
            if action != "hover":
                self.panel.summary.setText("Finding boundary…")
        except (ValueError, KeyError) as error:
            self.panel.summary.setText(str(error))

    def deliver(self, request, result, error):
        if self.service.contour_draft is not request.draft:
            return
        if error:
            self.panel.summary.setText(error)
            return
        try:
            if not self.tools.accept_contour(request, result):
                return
            if request.action in ("close", "edit"):
                for b in (self.panel.draw, self.panel.edit):
                    b.blockSignals(True); b.setChecked(False); b.blockSignals(False)
                self.panel.summary.setText("Key saved on this plane. Edit it or Apply current key." if request.draft.target.footprint is not None else "Key saved. Draw another slice or Apply interpolation.")
            elif request.action != "hover":
                self.panel.summary.setText(f"{len(result.anchors)} anchors. Click the first anchor or Close key to finish.")
            self.segment.refresh()
        except (ValueError, KeyError, MemoryError) as error:
            self.panel.summary.setText(str(error))

    def gesture(self, cell, phase, point):
        if cell != self.window.controller.active_cell_id():
            return
        if phase == "cancel":
            self.disarm()
            return
        if point is None or self.worker.locked:
            return
        draft = self.service.contour_draft
        if draft is None:
            if phase != "begin" or self.mode != "magnetic_draw":
                return
            try:
                self.tools.begin_contour(cell, self.panel.options())
            except (ValueError, KeyError) as error:
                self.panel.summary.setText(str(error)); return
            draft = self.service.contour_draft
        if self.mode == "magnetic_edit":
            if phase == "begin":
                import numpy as np
                distances = np.linalg.norm(np.asarray(draft.anchors)-point, axis=1)
                nearest = int(np.argmin(distances))
                self.drag_index = nearest if distances[nearest] <= 8 else None
            elif phase in ("move", "finish") and self.drag_index is not None:
                self.worker.stop()
                try:
                    self.tools.move_contour_anchor(cell, self.drag_index, point)
                    if phase == "finish":
                        self.drag_index = None
                        self.submit(None, "edit")
                except (ValueError, KeyError) as error:
                    self.panel.summary.setText(str(error))
        elif phase == "begin":
            # Match the donor's display-space target, independent of image spacing
            # and zoom. Hover never commits a key; only a click closes it.
            canvas = next(v.image_label for v in self.window.viewports if v.cell_id == cell)
            start = canvas.image_to_widget(*draft.anchors[0]) if draft.anchors else None
            current = canvas.image_to_widget(*point)
            near_start = (start is not None and current is not None
                          and (start.x()-current.x())**2 + (start.y()-current.y())**2 <= 14**2)
            self.submit(None if near_start else point, "close" if near_start else "anchor")
        elif phase == "hover" and draft.anchors and monotonic()-self.hover_time > .12:
            self.hover_time = monotonic()
            self.submit(point, "hover")

    def recall(self, item):
        if self.window.controller.active_cell_id() in self.window.controller.derived_views:return
        self.disarm()
        try:
            cell = self.window.controller.active_cell_id()
            index = self.tools.recall_contour_key(cell, item.data(Qt.ItemDataRole.UserRole))
            self.window.controller.set_slice(cell, index)
        except (ValueError, KeyError) as error:
            self.panel.summary.setText(str(error))

    def navigate(self, direction):
        cell = self.window.controller.active_cell_id()
        try:
            keys, current = self.tools.contour_keys(cell)
            choices = [k.index for k in keys if (k.index-current)*direction > 0]
            if not choices:
                return
            index = min(choices) if direction > 0 else max(choices)
            self.disarm()
            self.window.controller.set_slice(cell, self.tools.recall_contour_key(cell, index))
        except (ValueError, KeyError) as error:
            self.panel.summary.setText(str(error))

    def delete(self):
        self.disarm()
        self.segment.run(lambda: self.tools.delete_contour_key(self.window.controller.active_cell_id()))

    def apply(self):
        job = None
        try:
            self.worker.stop()
            self.window._activate_segmentation_tool()
            options = RefinementOptions(self.panel.refine.isChecked(), self.panel.displacement.value(),
                                        self.panel.smooth.value())
            job = self.tools.prepare_interpolation(self.window.controller.active_cell_id(),
                                                   self.panel.operation.currentData(), refinement=options)
            result = run_effect_task(self.window, job.request, calculate_interpolation)
            count = self.tools.accept_effect(job, result)
            self.tools.apply_effect(job.draft.target.cell_id)
            message = f"Applied {count:,} changed voxels. Undo reverts this edit."
            if getattr(result,'review_slices',()):
                slices = ", ".join(str(i+1) for i in result.review_slices[:8])
                message += f" Check weak-edge mask slices: {slices}" + ("…" if len(result.review_slices) > 8 else ".")
                message += " Add a key where needed."
            self.panel.summary.setText(message)
        except (ValueError, KeyError, MemoryError, OSError) as error:
            if job is None or self.service.stroke is job.draft:
                self.service.cancel_stroke()
            self.tools.changed(preview=True)
            self.panel.summary.setText(str(error) or "Insufficient memory for interpolation")
        self.segment.refresh()

    def refresh(self, active):
        p = self.panel
        cell = self.window.controller.active_cell_id()
        try:
            keys, current = self.tools.contour_keys(cell)
            physical=self.tools.target(cell).footprint is not None
            p.target.setText("Segment: " + self.service.label()[1].name)
            reason = ""
        except (ValueError, KeyError) as error:
            keys, current, reason = (), None, str(error)
            physical=False
            p.target.setText("Select an editable segment")
        p.keys.blockSignals(True)
        existing = tuple((p.keys.item(i).data(Qt.ItemDataRole.UserRole),p.keys.item(i).text()) for i in range(p.keys.count()))
        labels=tuple((k.index,'Physical orthogonal key' if k.plane is not None else f'Key · mask slice {k.index+1}') for k in keys)
        if labels != existing:
            p.keys.clear()
            for key in keys:
                item = QListWidgetItem('Physical orthogonal key' if key.plane is not None else f"Key · mask slice {key.index+1}")
                item.setData(Qt.ItemDataRole.UserRole, key.index)
                p.keys.addItem(item)
        p.keys.setCurrentRow(next((i for i, k in enumerate(keys) if k.index == current), -1))
        p.keys.blockSignals(False)
        p.apply.setText('Apply current key' if physical else 'Apply interpolation')
        p.refine.setEnabled(not physical);p.refinement_settings.setEnabled(not physical)
        p.refine.setToolTip('Current physical key only; interpolation/refinement between unrelated planes is unavailable' if physical else 'Refine intermediate native slices using original image boundaries')
        has_key = any(k.index == current for k in keys)
        draft = self.service.contour_draft
        p.draw.setEnabled(not reason)
        p.edit.setEnabled(not reason and has_key)
        p.delete.setEnabled(not reason and has_key)
        p.apply.setEnabled(not reason and bool(keys) and draft is None and self.service.stroke is None)
        p.close.setEnabled(draft is not None and not draft.editing and len(draft.anchors) >= 3)
        p.previous.setEnabled(not reason and any(k.index < current for k in keys))
        p.next.setEnabled(not reason and any(k.index > current for k in keys))
        for view in self.window.viewports:
            compatible = view.cell_id not in self.window.controller.derived_views or not self.tools.reason(view.cell_id)
            view.segment_contour_mode = active and self.mode != "none" and compatible
            view.image_label.contour_overlays = self.tools.contour_overlays(view.cell_id) if active and compatible else ()
            view.image_label.update()
        if active:
            self.segment.panel.status.setText(reason or "Keys are saved with the project. Apply changes mask voxels; Undo reverses one action.")


def draw_contours(painter, canvas):
    for points, anchors, closed, kind in canvas.contour_overlays:
        if not points:
            points = anchors
        if not points:
            continue
        polygon = QPolygonF([canvas.image_to_widget(*p) for p in points])
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for color, width in (("#101820", 4), ("#6dffba" if kind == "key" else "#ffdc65", 1.5)):
            painter.setPen(QPen(QColor(color), width))
            if closed:
                painter.drawPolygon(polygon)
            else:
                painter.drawPolyline(polygon)
        painter.setPen(QPen(QColor("#101820"), 1))
        painter.setBrush(QColor("#6dffba" if kind == "key" else "#ffdc65"))
        for point in anchors:
            painter.drawEllipse(canvas.image_to_widget(*point), 3, 3)
