"""Lazy shared profile computation, provenance review and graph coordination."""

from collections import OrderedDict
from time import monotonic

import numpy as np
from PySide6.QtCore import QPointF, QTimer
from PySide6.QtWidgets import QMessageBox, QToolButton

from piriview.app.vascular_segmentation import segmentation_binding
from piriview.ui.icons import set_button_icon
from piriview.vascular.measurements import geometry_fingerprint, path_length
from piriview.vascular.segmentation_geometry import calculate_profile
from piriview.vascular.views import CPR_MODES

from .diameter_graph import DiameterGraph
from .tracking_worker import TrackingWorker


def containment(binding, path, cancel, progress):
    started = monotonic()

    def check():
        if cancel.is_set():
            raise ValueError("Containment review cancelled")
        if monotonic() - started > 30:
            raise ValueError("Containment review exceeded 30 s; Needs review")

    return binding.curve_inside(path.curve, check)


class DiameterPresenter:
    def __init__(self, cpr):
        self.cpr = cpr
        self.host = cpr.host
        self.controller = cpr.controller
        self.service = cpr.service
        self.cache = OrderedDict()
        self.failed = {}
        self.inputs = {}
        self.progress = {}
        self.running = None
        self.case = self.service.annotations.case_id
        self.worker = TrackingWorker(self.deliver, self.host.panel, calculate_profile)
        self.review_worker = TrackingWorker(
            self.review_deliver, self.host.panel, containment
        )
        self.reviews = {}
        self.review_inputs = {}
        self.review_running = None
        self.graphs = {}
        self.buttons = {}
        self.errors = {}
        self.timer = QTimer(self.host.panel)
        self.timer.setSingleShot(True)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.dispatch)
        for viewport in self.host.context.viewports:
            cell = viewport.cell_id
            button = QToolButton()
            button.setText("Diameter profile")
            button.setCheckable(True)
            set_button_icon(button, "measure", icon_only=True, light=True)
            button.setToolTip("Show/Hide segmentation-derived diameter profile")
            button.setAccessibleName(
                f"Show/Hide diameter profile in CPR cell {cell + 1}"
            )
            button.toggled.connect(
                lambda visible, cell=cell: self.toggle(cell, visible)
            )
            viewport.add_cell_control(button)
            button.hide()
            self.buttons[cell] = button
            graph = DiameterGraph(self, cell, viewport)
            viewport.set_auxiliary_widget(graph)
            graph.hide()
            self.graphs[cell] = graph
            viewport.image_label.resized.connect(self.presentation)

    def reset(self):
        self.worker.cancel()
        self.review_worker.cancel()
        self.timer.stop()
        self.running = self.review_running = None
        self.inputs.clear()
        self.cache.clear()
        self.failed.clear()
        self.errors.clear()
        self.progress.clear()
        self.review_inputs.clear()
        self.reviews.clear()
        for graph in self.graphs.values():
            graph.finish(True)
            graph.set_data(None, "", (0.0, 1.0), ())
            graph.hide()
        for button in self.buttons.values():
            button.hide()

    def stop(self):
        self.reset()
        self.worker.stop()
        self.review_worker.stop()

    def toggle(self, cell, visible):
        view = self.service.view(cell)
        if (
            view is not None
            and view.kind in CPR_MODES
            and not self.cpr.change(cell, show_diameter=bool(visible))
        ):
            self.buttons[cell].blockSignals(True)
            self.buttons[cell].setChecked(view.show_diameter)
            self.buttons[cell].blockSignals(False)

    def refresh(self):
        if self.case != self.service.annotations.case_id:
            self.reset()
            self.case = self.service.annotations.case_id
        inputs = {}
        self.errors = {}
        for cell, graph in self.graphs.items():
            view = self.service.view(cell)
            available = bool(
                self.cpr.active
                and view
                and view.kind in CPR_MODES
                and cell in self.cpr.adapters
            )
            button = self.buttons[cell]
            button.setVisible(available)
            button.blockSignals(True)
            button.setChecked(bool(available and view.show_diameter))
            button.blockSignals(False)
            button.setEnabled(self.controller.annotations_editable())
            shown = bool(available and view.show_diameter)
            graph.setVisible(shown)
            if not shown or not self.controller.navigation.is_cell_visible(cell):
                continue
            path = self.service.get(view.path_id)
            try:
                binding = segmentation_binding(self.controller, path.source)
                key = (
                    binding.key,
                    path.path_id,
                    geometry_fingerprint(path),
                    "exact-cell-areas-v2-1mm-2049",
                )
                inputs[key] = binding, (path, key)
            except ValueError as error:
                self.errors[cell] = str(error)
        self.inputs = inputs
        for key in set(self.progress) - set(inputs):
            self.progress.pop(key, None)
        if self.running is not None and self.running[1] not in inputs:
            self.worker.cancel()
            self.running = None
        self.refresh_reviews()
        self.presentation()
        if (
            any(k not in self.cache and k not in self.failed for k in inputs)
            and self.running is None
            and self.service.editing is None
        ):
            self.timer.start()

    def dispatch(self):
        if self.running is not None or self.service.editing is not None:
            return
        for key, (binding, request) in self.inputs.items():
            if key in self.cache or key in self.failed:
                continue
            self.progress[key] = "Preparing physical sections…"
            self.running = self.worker.submit(binding, request), key
            return

    def deliver(self, generation, kind, value):
        if self.running is None or generation != self.running[0]:
            return
        if kind == "progress":
            self.progress[self.running[1]] = str(value)
            self.presentation()
            return
        key = self.running[1]
        self.running = None
        self.progress.pop(key, None)
        # Refresh quantitative identities before accepting even an already queued result.
        self.refresh()
        if key not in self.inputs:
            return
        if kind == "result" and value.key == key:
            self.cache[key] = value
            self.cache.move_to_end(key)
            while len(self.cache) > 16:
                self.cache.popitem(last=False)
        elif kind == "error":
            self.failed[key] = value
            while len(self.failed) > 16:
                self.failed.pop(next(iter(self.failed)))
        self.presentation()
        self.timer.start()

    def interval(self, cell, length):
        cached = self.cpr.results.get(cell)
        view = self.service.view(cell)
        if not cached or cached[0] != self.cpr.wanted.get(cell):
            return 0.0, length
        reslice = cached[1].reslice
        mapping = reslice.mapping
        # Projected images can fold/occlude. Their honest graph retains physical
        # arc length instead of inventing a one-to-one row correspondence.
        if view.kind == "projected":
            return 0.0, length
        canvas = self.host.context.viewports[cell].image_label
        corners = [
            canvas.widget_to_image(QPointF(x, y), unbounded=True)
            for x in (0, canvas.width())
            for y in (0, canvas.height())
        ]
        if any(p is None for p in corners):
            return 0.0, length
        rows = [p[0] for p in corners]
        axis = mapping.row_arcs if mapping is not None else reslice.row_mm
        if mapping is not None and (
            mapping.row_arcs is None or np.any(np.diff(mapping.row_arcs) < 0)
        ):
            return 0.0, length
        a, b = np.interp((min(rows), max(rows)), np.arange(len(axis)), axis)
        return (float(a), float(b)) if b - a > 1e-6 else (0.0, length)

    def presentation(self):
        for cell, graph in self.graphs.items():
            view = self.service.view(cell)
            if view is None or view.kind not in CPR_MODES or not view.show_diameter:
                continue
            path = self.service.get(view.path_id)
            if path is None:
                continue
            keys = [k for k in self.inputs if k[1] == path.path_id]
            key = next(iter(keys), None)
            profile = self.cache.get(key)
            message = self.errors.get(
                cell,
                self.failed.get(
                    key, self.progress.get(key, "Updating…") if profile is None else ""
                ),
            )
            if profile is not None and profile.partial:
                message = f"{profile.completed_stations}/{len(profile.distance_mm)} calculated · {profile.stop_reason}. Hatched region: not calculated."
            markers = tuple(
                s
                for s in self.service.annotations.orthogonals
                if s.path_id == view.path_id
                and s.source_id == view.source_id
                and s.marker_visible
                and self.cpr.saved_position_valid(s)
            )
            graph.set_data(
                profile, message, self.interval(cell, path_length(path)), markers
            )

    def can_navigate(self, cell):
        return bool(
            self.cpr.active
            and self.service.view(cell)
            and self.controller.navigation.is_cell_visible(cell)
            and self.controller.annotations_editable()
            and self.controller.segmentation.stroke is None
            and self.controller.segmentation.contour_draft is None
            and self.host.drag is None
            and self.cpr.drag is None
            and self.cpr.scroll_gesture is None
            and self.cpr.slab_controls.gesture is None
            and (self.service.editing is None or self.graphs[cell].drag is not None)
        )

    def navigate(self, cell, position, identity=None):
        if not self.can_navigate(cell):
            return
        view = self.service.view(cell)
        if view is None or view.kind not in CPR_MODES:
            return
        if self.host.context.activate_annotation_tool:
            self.host.context.activate_annotation_tool()
        self.controller.measurement_tools.cancel()
        self.controller.select_cell(cell)
        saved = (
            self.service.orthogonal(identity) if identity else self.cpr.partner(view)
        )
        if saved:
            if (saved.path_id, saved.source_id) != (view.path_id, view.source_id):
                return
            self.service.select_orthogonal(saved.view_id)
            self.cpr.move_saved(saved.view_id, position)
        elif identity is None:
            if any(
                (s.path_id, s.source_id) == (view.path_id, view.source_id)
                for s in self.service.annotations.orthogonals
            ):
                self.cpr.status.setText(
                    "Select the intended saved orthogonal view for this pathline"
                )
                return
            case, path_id, source = (
                self.service.annotations.case_id,
                view.path_id,
                view.source_id,
            )
            answer = QMessageBox.question(
                self.host.panel,
                "Create orthogonal view",
                f"Create a saved orthogonal view at {position:.2f} mm?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            current = self.service.view(cell)
            if (
                answer == QMessageBox.StandardButton.Yes
                and self.can_navigate(cell)
                and case == self.service.annotations.case_id
                and current
                and (current.path_id, current.source_id) == (path_id, source)
            ):
                self.cpr.saved_action(
                    lambda: self.service.new_orthogonal(path_id, position)
                )

    def refresh_reviews(self):
        inputs = {}
        for path in self.service.annotations.paths:
            origin = path.segmentation_origin
            if origin is None:
                continue
            try:
                binding = segmentation_binding(
                    self.controller,
                    path.source,
                    (origin.segmentation_id, origin.label_value),
                    origin.label_id,
                )
                key = binding.key, geometry_fingerprint(path)
                inputs[path.path_id] = key, binding, path
                if self.reviews.get(path.path_id, (None,))[0] != key:
                    self.reviews[path.path_id] = key, "Checking linked segmentation…"
            except ValueError as error:
                self.reviews[path.path_id] = (
                    None,
                    f"Originating segmentation missing or incompatible — Needs review: {error}",
                )
        self.review_inputs = inputs
        for identity in set(self.reviews) - {
            p.path_id for p in self.service.annotations.paths
        }:
            self.reviews.pop(identity)
        if self.review_running:
            _, identity, key = self.review_running
            if identity not in inputs or inputs[identity][0] != key:
                self.review_worker.cancel()
                self.review_running = None
        if self.review_running is None and self.service.editing is None:
            for identity, (key, binding, path) in inputs.items():
                if self.reviews[identity][1] == "Checking linked segmentation…":
                    self.review_running = (
                        self.review_worker.submit(binding, path),
                        identity,
                        key,
                    )
                    break

    def review_deliver(self, generation, kind, value):
        if (
            self.review_running is None
            or generation != self.review_running[0]
            or kind == "progress"
        ):
            return
        _, identity, key = self.review_running
        self.review_running = None
        current = self.review_inputs.get(identity)
        if current and current[0] == key:
            self.reviews[identity] = (
                key,
                (
                    "Inside linked segmentation"
                    if value
                    else "Outside linked segmentation — Needs review"
                )
                if kind == "result"
                else str(value) + " — Needs review",
            )
        self.host.refresh()

    def review_text(self, path):
        return (
            self.reviews.get(path.path_id, (None, ""))[1]
            if path.segmentation_origin
            else ""
        )
