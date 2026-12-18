"""Explicit contour conversion through the shared ROI owner and history."""

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt

from piriview.app.vascular_segmentation import segmentation_binding
from piriview.vascular.segmentation_geometry import intersect

from .tracking_worker import TrackingWorker


def calculate_contour(binding, target, cancel, progress):
    plane = target.plane
    spacing = np.linalg.norm((plane.row_step, plane.column_step), axis=1)
    return intersect(
        binding,
        plane.origin,
        plane.row_step,
        plane.column_step,
        (-0.5 * spacing, (np.array(plane.shape) - 0.5) * spacing),
        cancel,
    )


class SegmentationContour:
    def __init__(self, measurements, layout):
        self.ui = measurements
        self.host = measurements.host
        self.context = None
        self.section = None
        self.worker = TrackingWorker(self.deliver, self.host.panel, calculate_contour)
        self.button = measurements.button(
            "Use Segmentation Contour", "polygon", self.start, layout
        )
        self.button.setText("Use Segmentation Contour")
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setAccessibleName("Use Segmentation Contour")

    def cancel(self):
        self.worker.cancel()
        self.context = self.section = None

    def capture(self):
        c = self.ui.controller
        cell = c.active_cell_id()
        if not c.annotations_editable():
            raise ValueError("This case is open for inspection")
        if (
            c.segmentation.stroke is not None
            or c.segmentation.contour_draft is not None
            or self.host.service.editing is not None
        ):
            raise ValueError("Finish or cancel the current annotation edit first")
        adapter = c.derived_views.get(cell)
        if adapter is None or adapter.definition.kind != "orthogonal":
            raise ValueError("Display a current vessel-orthogonal cross-section first")
        target = adapter.measurement_target()
        if (
            target is None
            or not target.allow_create
            or adapter.segmentation_context() is None
        ):
            raise ValueError("Wait for the complete current physical orthogonal plane")
        path = self.host.service.get(adapter.definition.path_id)
        binding = segmentation_binding(c, path.source)
        return binding, target

    def start(self):
        try:
            binding, target = self.capture()
            self.cancel()
            if self.ui.shared:
                self.ui.shared.disarm()
            self.host.draw_button.setChecked(False)
            self.host.edit_button.setChecked(False)
            self.host.insert_button.setChecked(False)
            if self.host.context.activate_annotation_tool:
                self.host.context.activate_annotation_tool()
            generation = self.worker.submit(binding, target)
            self.context = generation, binding.key, target
            self.ui.details.setText("Calculating segmentation contour…")
        except ValueError as error:
            self.ui.details.setText(str(error))

    def valid(self):
        if self.context is None:
            return False
        try:
            binding, target = self.capture()
            return binding.key == self.context[1] and target == self.context[2]
        except ValueError:
            return False

    def deliver(self, generation, kind, value):
        if self.context is None or self.context[0] != generation:
            return
        if not self.valid():
            self.cancel()
            self.ui.details.setText(
                "Contour context changed; choose Use Segmentation Contour again"
            )
            return
        if kind == "result":
            self.section = value
            if len(value.regions) > 1:
                self.ui.details.setText(
                    "Multiple regions: click the intended segmentation region in this orthogonal image; Esc cancels"
                )
            else:
                self.commit(None)
        elif kind == "error":
            self.cancel()
            self.ui.details.setText(value)

    def commit(self, location):
        try:
            if not self.valid():
                raise ValueError(
                    "Contour context changed; choose Use Segmentation Contour again"
                )
            from piriview.vascular.segmentation_geometry import contour_roi

            target = self.context[2]
            view = self.host.service.view(target.cell_id)
            source = self.host.service.get(view.path_id).source
            item = contour_roi(
                self.section, location, target, source, self.ui.owner.new_attribution()
            )
            self.ui.owner.put(item)
            self.cancel()
            self.ui.tools.changed()
            self.ui.details.setText(
                "Independent editable segmentation-derived ROI created"
            )
        except ValueError as error:
            self.cancel()
            self.ui.details.setText(str(error))

    def event(self, view, event):
        if self.section is None or self.context is None:
            return False
        if (
            event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            and event.key() == Qt.Key.Key_Escape
        ):
            if event.type() == QEvent.Type.KeyPress:
                self.cancel()
            event.accept()
            return True
        if view.cell_id != self.context[2].cell_id:
            return False
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            pixel = view.image_label.widget_to_image(
                event.position() - QPointF(view.image_label.pos())
            )
            if pixel is not None:
                spacing = np.linalg.norm(
                    (self.context[2].plane.row_step, self.context[2].plane.column_step),
                    axis=1,
                )
                self.commit(np.asarray(pixel) * spacing)
            event.accept()
            return True
        return False
