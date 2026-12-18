"""Compact transient tracking tools composed by the existing VASC presenter."""

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF
from PySide6.QtWidgets import QLabel, QComboBox, QDoubleSpinBox, QProgressBar
from piriview.app.vascular import path_plane
from piriview.vascular.models import PathSource
from piriview.vascular.projection import projected_geometry
from piriview.vascular.tracking import TrackingSettings
from piriview.vascular.tracking_session import TrackingSession
from .tracking_worker import TrackingWorker
from .section import ToolSection, FlowRow
from .palette_widgets import FiveRowList


class TrackingPresenter:
    def __init__(self, host, layout):
        self.host = host
        self.session = None
        self.volume = None
        self.catalog = None
        self.placement = None
        self.pressed = False
        self.running = False
        self.request_binding = None
        self.mask_binding = None
        self.overlay_cache = {}
        self.section = ToolSection("Semi-Automatic", layout, expanded=False)
        content = self.section.content
        self.method = QComboBox()
        self.method.addItems(('CT-based Semi-Automatic', 'Segmentation-Guided'))
        self.method.setAccessibleName('Automatic pathline generation method')
        content.addWidget(self.method)
        self.method.currentIndexChanged.connect(self.workflow_changed)
        self.mode = QComboBox()
        self.mode.addItems(("New Path", "Extend Path"))
        self.mode.setAccessibleName("Tracking workflow")
        content.addWidget(self.mode)
        self.endpoint = QComboBox()
        self.endpoint.addItems(("Last endpoint", "First endpoint"))
        self.endpoint.setAccessibleName("Extend from endpoint")
        content.addWidget(self.endpoint)
        row = FlowRow(content)
        self.start = host.button(
            "Place Start: Ctrl+Click an original image",
            "add",
            lambda: self.arm("start"),
            row,
        )
        self.end = host.button(
            "Place End: Ctrl+Click an original image",
            "select",
            lambda: self.arm("end"),
            row,
        )
        self.guide = host.button(
            "Add Guidance Point: Ctrl+Click an original image",
            "path",
            lambda: self.arm("guide"),
            row,
        )
        self.points = FiveRowList()
        self.points.setAccessibleName("Tracking constraints")
        content.addWidget(self.points)
        row = FlowRow(content)
        self.move = host.button(
            "Move selected tracking point: select a row, then Ctrl+Click",
            "edit",
            self.move_point,
            row,
        )
        self.remove = host.button(
            "Delete selected guidance point", "remove", self.delete_point, row
        )
        self.generate = host.button("Generate Path", "curve", self.calculate, row)
        self.advanced = ToolSection(
            "Advanced Tracking Settings", content, expanded=False
        )
        self.settings = []
        for text, low, high in (
            ("Search-region expansion", 1.0, 3.0),
            ("Intensity tolerance", 0.6, 1.6),
            ("Structural preference", 0.0, 2.0),
        ):
            self.advanced.content.addWidget(QLabel(text + " (automatic = 1)"))
            entry = QDoubleSpinBox()
            entry.setRange(low, high)
            entry.setSingleStep(0.2)
            entry.setValue(1.0)
            entry.setAccessibleName(text)
            self.advanced.content.addWidget(entry)
            self.settings.append(entry)
            entry.valueChanged.connect(self.settings_changed)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName("Tracking status")
        content.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        content.addWidget(self.progress)
        row = FlowRow(content)
        self.accept = host.button("Accept proposed path", "check", self.commit, row)
        self.retry = host.button(
            "Retry tracking with current points", "redo", self.calculate, row
        )
        self.stop = host.button(
            "Cancel Tracking calculation; keep points",
            "close",
            self.cancel_calculation,
            row,
        )
        self.cancel = host.button(
            "Cancel proposal and tracking session", "clear", self.cancel_session, row
        )
        # These workflow actions are less familiar than manual editing icons.
        # Measured text widths wrap through the existing FlowRow owner.
        for button, label in (
            (self.start, "Place Start"),
            (self.end, "Place End"),
            (self.guide, "Add Guidance"),
            (self.generate, "Generate Path"),
            (self.accept, "Accept"),
            (self.retry, "Retry"),
            (self.stop, "Cancel Tracking"),
            (self.cancel, "Cancel"),
        ):
            button.setText(label)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setFixedWidth(button.fontMetrics().horizontalAdvance(label) + 40)
        self.worker = TrackingWorker(self.deliver, host.panel)
        self.mode.currentIndexChanged.connect(self.workflow_changed)
        self.endpoint.currentIndexChanged.connect(self.workflow_changed)
        self.points.currentRowChanged.connect(lambda _: self.refresh())
        self.refresh()

    def error(self, error):
        self.status.setText(str(error))
        self.refresh()

    def workflow_changed(self):
        if self.method.currentIndex() and self.mode.currentIndex():
            self.mode.blockSignals(True); self.mode.setCurrentIndex(0); self.mode.blockSignals(False)
        from piriview.vascular.tracking import track
        from piriview.vascular.segmentation_tracking import track_segmentation
        if hasattr(self, 'worker'): self.worker.compute = track_segmentation if self.method.currentIndex() else track
        self.cancel_session()

    def cancel_session(self):
        self.worker.cancel()
        self.session = None
        # A cancelled job owns its source only until cooperative completion.
        # An idle presenter must not keep a departed case's full CT alive.
        self.volume = None
        self.catalog = None
        self.mask_binding = None
        self.placement = None
        self.running = False
        self.request_binding = None
        self.overlay_cache.clear()
        self.status.clear()
        self.refresh()
        self.repaint()

    def cancel_calculation(self):
        self.worker.cancel()
        self.running = False
        self.request_binding = None
        self.status.setText("Calculation cancelled; points retained. Retry when ready.")
        self.refresh()

    def ensure_session(self):
        host = self.host
        controller = host.controller
        if not controller.annotations_editable():
            raise ValueError("This case is open for inspection")
        if host.service.draft is not None:
            raise ValueError("Finish or cancel the manual drawing first")
        plane = path_plane(controller, controller.active_cell_id())
        if plane is None or controller.navigation.state(
            controller.active_cell_id()
        ).orientation not in ("axial", "coronal", "sagittal"):
            raise ValueError(
                "Select an original axial, sagittal or coronal image with Slab Off"
            )
        if self.session is None:
            if self.method.currentIndex() and self.mode.currentIndex():
                raise ValueError('Segmentation-Guided generates one new user-directed path; use Manual editing to extend it')
            original = host.service.get() if self.mode.currentIndex() else None
            if self.mode.currentIndex() and (
                original is None or original.source != plane.source
            ):
                raise ValueError(
                    "Select a path on its original source image to extend it"
                )
            self.session = TrackingSession(
                host.service.annotations.case_id,
                plane.source,
                original,
                bool(self.endpoint.currentIndex()),
            )
            self.catalog = controller.imaging.catalog_revision
            self.volume = controller.imaging.loaded_dataset(
                plane.source.image_id
            ).volume
        if self.method.currentIndex():
            from piriview.app.vascular_segmentation import segmentation_binding
            segmentation_binding(controller, self.session.source)
        return self.session

    def arm(self, kind, index=None):
        try:
            self.ensure_session()
            if kind == "start" and self.session.original:
                raise ValueError("Extension Start is the fixed path endpoint")
            self.host.end_drag(cancel=True)
            for button in (
                self.host.draw_button,
                self.host.edit_button,
                self.host.insert_button,
            ):
                button.setChecked(False)
            if self.host.context.activate_annotation_tool:
                self.host.context.activate_annotation_tool()
            self.placement = kind, index
            self.host.generation_section.toggle.setChecked(True)
            self.section.toggle.setChecked(True)
            self.status.setText(
                "Ctrl+Click to place " + kind + "; Esc exits placement."
            )
            self.refresh()
        except ValueError as error:
            self.error(error)

    def move_point(self):
        if self.session is None:
            return
        row = self.points.currentRow()
        if row == 0:
            self.arm("start")
        elif 1 <= row <= len(self.session.guidance):
            self.arm("guide", row - 1)
        elif row == len(self.session.guidance) + 1:
            self.arm("end")

    def revised(self):
        self.worker.cancel()
        self.running = False
        self.request_binding = None
        self.overlay_cache.clear()
        self.status.setText(
            "Points/settings changed — Retry to update proposal."
            if self.session.proposal
            else "Ready to Generate Path."
        )
        self.refresh()
        self.repaint()

    def delete_point(self):
        if not self.host.controller.annotations_editable():
            return
        if self.session and 1 <= self.points.currentRow() <= len(self.session.guidance):
            self.session.delete_guidance(self.points.currentRow() - 1)
            self.revised()

    def settings_changed(self):
        if self.session:
            self.session.configure(
                TrackingSettings(*(e.value() for e in self.settings))
            )
            self.revised()

    def calculate(self):
        try:
            session = self.ensure_session()
            session.configure(TrackingSettings(*(e.value() for e in self.settings)))
            request = session.request()
            self.placement = None
            self.running = True
            # Any retry makes the previous proposal non-accepting until completion.
            session.proposal_revision = None
            if self.method.currentIndex():
                from piriview.app.vascular_segmentation import segmentation_binding
                from piriview.vascular.models import SegmentationOrigin
                self.mask_binding = segmentation_binding(self.host.controller, session.source)
                session.segmentation_origin = SegmentationOrigin(self.mask_binding.mask.segmentation_id, self.mask_binding.label_value, self.mask_binding.label_id)
                generation = self.worker.submit(self.mask_binding, request)
            else:
                generation = self.worker.submit(self.volume, request)
            self.request_binding = generation, session, session.revision
            self.status.setText("Tracking…")
            self.refresh()
            self.repaint()
        except ValueError as error:
            self.worker.cancel(); self.running = False; self.request_binding = None
            self.error(error)

    def deliver(self, generation, kind, value):
        self.validate_context()
        if (
            not self.request_binding
            or generation != self.request_binding[0]
            or self.session is not self.request_binding[1]
        ):
            return
        if kind == "progress":
            self.status.setText(value)
        else:
            self.running = False
            if kind == "result" and self.session.receive(
                self.request_binding[2], value
            ):
                self.status.setText(
                    f"Proposal ready · {value.seconds:.2f} s · {len(value.points)} controls. "
                    + ("Native-refined route. " if value.coarse_spacing_mm else "")
                    + (
                        " ".join(value.warnings)
                        or "Review all three views before Accept."
                    )
                )
            elif kind == "error":
                self.status.setText(value)
            self.request_binding = None
            self.overlay_cache.clear()
            self.refresh()
            self.repaint()

    def commit(self):
        try:
            self.validate_context()
            if not self.host.controller.annotations_editable():
                raise ValueError("This case is open for inspection")
            if self.session is None:
                raise ValueError("Start a tracking session first")
            self.session.accept(self.host.service, self.host.controller.current_user)
            self.cancel_session()
            self.host.changed()
            self.host.edit_button.setChecked(True)
        except ValueError as error:
            self.error(error)

    def validate_context(self):
        session = self.session
        if session is None:
            return
        controller = self.host.controller
        data = controller.imaging.loaded_dataset(session.source.image_id)
        active = controller.active_cell_id()
        plane = path_plane(controller, active)
        definition = self.host.service.view(active)
        identity = (
            (controller.navigation.context(active) or {}).get("dataset_id")
            if active is not None
            else None
        )
        incompatible = (
            (definition is None and identity != session.source.image_id)
            or (plane is not None and plane.source != session.source)
            or (
                definition is not None
                and definition.source_id != session.source.image_id
            )
        )
        if (
            session.case_id != self.host.service.annotations.case_id
            or self.catalog != controller.imaging.catalog_revision
            or data is None
            or data.volume is not self.volume
            or data.mpr_geometry is None
            or PathSource.from_dataset(data) != session.source
            or incompatible
            or not controller.annotations_editable()
            or self.host.service.draft is not None
            or session.original is not None
            and self.host.service.get(session.original.path_id) != session.original
        ):
            self.cancel_session()
        if self.session is not None and self.mask_binding is not None:
            from piriview.app.vascular_segmentation import segmentation_binding
            try: current = segmentation_binding(controller, session.source)
            except ValueError: current = None
            if current is None or current.key != self.mask_binding.key:
                session.revision += 1
                session.proposal_revision = None
                self.mask_binding = None
                self.worker.cancel(); self.running = False; self.request_binding = None
                self.status.setText('Segmentation/selection/alignment changed; constraints retained for Retry')
                self.refresh(); self.repaint()

    def refresh(self):
        session = self.session
        self.advanced.setVisible(not self.method.currentIndex())
        self.endpoint.setVisible(self.mode.currentIndex() == 1)
        self.mode.setEnabled(not self.method.currentIndex())
        allowed = self.host.controller.annotations_editable()
        self.start.setEnabled(allowed and self.mode.currentIndex() == 0)
        for button in (self.end, self.guide):
            button.setEnabled(allowed)
        row = self.points.currentRow()
        labels = (
            []
            if session is None
            else [
                "Start"
                + (" · fixed endpoint" if session.original else "")
                + (" · placed" if session.start else " · missing"),
                *(f"Guidance {i + 1}" for i in range(len(session.guidance))),
                "End" + (" · placed" if session.end else " · missing"),
            ]
        )
        if labels != [self.points.item(i).text() for i in range(self.points.count())]:
            self.points.blockSignals(True)
            self.points.clear()
            self.points.addItems(labels)
            self.points.setCurrentRow(min(row, len(labels) - 1))
            self.points.blockSignals(False)
        self.points.setVisible(session is not None)
        row = self.points.currentRow()
        self.move.setEnabled(
            allowed
            and session is not None
            and row >= 0
            and not (row == 0 and session.original)
        )
        self.remove.setEnabled(
            allowed and session is not None and 1 <= row <= len(session.guidance)
        )
        ready = bool(
            session
            and session.start is not None
            and session.end is not None
            and allowed
        )
        self.generate.setEnabled(ready and not self.running)
        self.retry.setEnabled(ready)
        self.accept.setEnabled(
            allowed and bool(session and session.valid) and not self.running
        )
        self.stop.setVisible(self.running)
        self.progress.setVisible(self.running)
        self.cancel.setEnabled(session is not None)
        for button, role in (
            (self.start, "start"),
            (self.end, "end"),
            (self.guide, "guide"),
        ):
            button.setCheckable(True)
            button.setChecked(bool(self.placement and self.placement[0] == role))

    def event(self, view, event):
        if self.placement is None and not self.pressed:
            return False
        kind = event.type()
        if (
            kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
            and event.key() == Qt.Key.Key_Escape
        ):
            if kind == QEvent.Type.KeyPress:
                self.placement = None
                self.pressed = False
                self.status.setText("Placement cancelled; points retained.")
                self.refresh()
            event.accept()
            return True
        if kind == QEvent.Type.MouseButtonRelease and self.pressed:
            self.pressed = False
            return True
        if self.placement is None:
            return False
        if kind not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            return False
        if (
            event.button() != Qt.MouseButton.LeftButton
            or event.modifiers() != Qt.KeyboardModifier.ControlModifier
        ):
            return False
        self.pressed = True
        try:
            if not self.host.controller.annotations_editable():
                raise ValueError("This case is open for inspection")
            plane = path_plane(self.host.controller, view.cell_id)
            state = self.host.controller.navigation.state(view.cell_id)
            if plane is None or state.orientation not in (
                "axial",
                "coronal",
                "sagittal",
            ):
                raise ValueError(
                    "Place constraints on original axial, sagittal or coronal images"
                )
            session = self.session
            if session is None or plane.source != session.source:
                raise ValueError("Place constraints on the same source image")
            local = event.position() - QPointF(view.image_label.pos())
            pixel = view.image_label.widget_to_image(local)
            physical = plane.point(*pixel) if pixel is not None else None
            if physical is None:
                raise ValueError("Place the point inside the source image")
            if self.method.currentIndex():
                from piriview.app.vascular_segmentation import segmentation_binding
                binding = segmentation_binding(self.host.controller, session.source)
                if not binding.inside([physical])[0]:
                    raise ValueError('Point lies outside the selected segmentation; it was not moved')
            session.set_point(self.placement[0], physical, self.placement[1])
            self.placement = None
            self.host.controller.select_cell(view.cell_id)
            view.setFocus(Qt.FocusReason.MouseFocusReason)
            self.revised()
        except ValueError as error:
            self.error(error)
        return True

    def repaint(self):
        for view in self.host.context.viewports:
            view.image_label.update()

    def geometry(self, cell):
        session = self.session
        plane = path_plane(self.host.controller, cell)
        if session is None or plane is None or plane.source != session.source:
            return (), (), ()
        signature = plane.stamp, session.revision, id(session.proposal), session.valid
        old = self.overlay_cache.get(cell)
        if old and old[0] == signature:
            return old[1]
        markers = [
            ("S", session.start, "#5be880"),
            *[(f"G{i + 1}", p, "#53d9ff") for i, p in enumerate(session.guidance)],
            ("E", session.end, "#ff7fe0"),
        ]
        handles = [
            (label, plane.pixel(p), color)
            for label, p, color in markers
            if p is not None
            and abs(plane.signed_distance(p)) <= plane.half_thickness + 1e-8
        ]
        result = session.proposal
        lines, warnings = (), ()
        if result:
            lines = projected_geometry((), result.curve or result.points, plane)[0]
            warnings = tuple(
                edge
                for i in result.warning_edges
                for edge in projected_geometry((), (result.curve or result.points)[i : i + 2], plane)[
                    0
                ]
            )
        geometry = lines, tuple(handles), warnings
        self.overlay_cache[cell] = signature, geometry
        return geometry

    def paint(self, painter, canvas, cell):
        if not self.session:
            return
        lines, handles, warnings = self.geometry(cell)
        painter.save()
        pen = QPen(QColor("#53d9ff" if self.session.valid else "#a0a0a0"), 3.0)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        for a, b in lines:
            painter.drawLine(canvas.image_to_widget(*a), canvas.image_to_widget(*b))
        if self.session.valid:
            painter.setPen(QPen(QColor("#ff923d"), 4.0))
            for a, b in warnings:
                painter.drawLine(canvas.image_to_widget(*a), canvas.image_to_widget(*b))
        for label, pixel, color in handles:
            p = canvas.image_to_widget(*pixel)
            painter.setPen(QPen(QColor("#151515"), 2.0))
            painter.setBrush(QColor(color))
            if label == "S":
                painter.drawRect(p.x() - 5, p.y() - 5, 10, 10)
            elif label == "E":
                painter.drawEllipse(p, 6, 6)
            else:
                painter.drawPolygon(
                    QPolygonF(
                        [
                            p + QPointF(0, -6),
                            p + QPointF(6, 0),
                            p + QPointF(0, 6),
                            p + QPointF(-6, 0),
                        ]
                    )
                )
            painter.setPen(QColor(color))
            painter.drawText(p + QPointF(8, -8), label)
        painter.restore()
