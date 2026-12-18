"""Measurement palette and gesture wiring; ownership and physical math stay in services."""
from dataclasses import replace
from piriview.core.roi import RoiAssistance
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QToolButton, QVBoxLayout, QWidget, QMenu
from piriview.ui.icons import set_button_icon, symbol_icon
from piriview.measurements.models import ROI_KINDS, GRAPHIC_KINDS
from piriview.measurements.projection import summary
from piriview.measurements.statistics import projection_caption
from piriview.ui.measurement_text import MeasurementTextDialog
from piriview.ui.flow_layout import FlowLayout
from piriview.ui.roi_options import RoiOptions
from piriview.ui.roi_worker import RoiWorker
from piriview.ui.attached_panel import AttachedPanel
from piriview.imaging.models import LoadedImageDataset


class MeasurementPresenter(QObject):
    message_reported = Signal(str)
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.tools = window.controller.measurement_tools
        self.service = window.controller.measurements
        self.worker = RoiWorker(self.tools.accept_assistance, self)
        self.panel = QWidget()
        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(2, 2, 2, 2)
        row = FlowLayout(spacing=4)
        self.select_button = self.button("Select / edit measurement", "select", True)
        self.ruler_button = self.button("Distance ruler — drag to draw", "measure", True)
        self.roi_buttons = {kind: self.button(f"{kind.title()} ROI — " + ("click vertices; Enter or double-click closes" if kind == "polygon" else
                            "click anchors; Enter closes for review" if kind == "magnetic" else
                            "click a seed; adjust guidance and Apply after review" if kind == "smart" else
                            "drag a closed contour" if kind == "freehand" else "drag from centre to edge") + "; Ctrl+Shift starts inside another measurement (Shift+drag rotates the display)", kind, True) for kind in ROI_KINDS}
        self.annotation_buttons = {kind: self.button("Text box — click to place; double-click to edit" if kind == "text" else
                                  "Arrow — drag from tail to tip; F2 adds text", kind, True) for kind in GRAPHIC_KINDS}
        self.tool_buttons = {"measure_select": self.select_button, "distance": self.ruler_button, **self.roi_buttons, **self.annotation_buttons}
        self.cursor_value_button = self.button("Show / hide values beside the cursor", "cursor_value", True)
        self.cursor_value_button.setToolTip("Show / hide values beside the cursor; the status-bar readout stays available")
        self.cursor_value_button.toggled.connect(self.toggle_cursor_values)
        self.undo_button = self.button("Undo measurement edit (Ctrl+Z)", "undo")
        self.redo_button = self.button("Redo measurement edit (Ctrl+Shift+Z)", "redo")
        self.delete_button = self.button("Delete selected measurement (Delete)", "clear")
        self.text_button = self.button("Rename / edit measurement note (F2)", "edit")
        self.up_button = self.button("Move selected measurement up", "up")
        self.down_button = self.button("Move selected measurement down", "down")
        for buttons in ((self.select_button, self.ruler_button), tuple(self.roi_buttons.values())[:2],
                        tuple(self.roi_buttons.values())[2:4], tuple(self.roi_buttons.values())[4:], tuple(self.annotation_buttons.values())):
            group = QWidget()
            group_layout = QHBoxLayout(group)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(0)
            for button in buttons:
                group_layout.addWidget(button)
            row.addWidget(group)
        row.addWidget(self.cursor_value_button)
        layout.addLayout(row)
        assistance_row = QHBoxLayout()
        assistance_row.setSpacing(0)
        self.options_button = self.button("ROI guidance settings", "preferences")
        self.close_roi_button = self.button("Close Magnetic contour for review (Enter)", "polygon")
        self.apply_roi_button = self.button("Apply reviewed ROI (Enter)", "check")
        self.cancel_roi_button = self.button("Cancel ROI preview (Escape)", "close")
        self.add_smart_button = self.button("Add to Smart ROI — keep clicking to extend this target; toggle off to stop", "add", True)
        self.add_smart_button.setText("Add to ROI")
        self.add_smart_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.smart_add_label = QLabel()
        self.smart_add_label.setTextFormat(Qt.TextFormat.PlainText)
        self.smart_add_label.setWordWrap(True)
        self.smart_add_label.setToolTip("Each new seed samples its own local mean and SD. The previous contour is retained; Max. area limits the combined selection.")
        self.smart_add_target = None
        self.edit_contour_button = self.button("Edit Magnetic / Smart contour points — toggle off to hide handles", "edit_contour", True)
        self.edit_contour_button.toggled.connect(self.contour_mode_changed)
        self.editing_id = None
        for button in (self.options_button, self.edit_contour_button, self.close_roi_button, self.apply_roi_button, self.cancel_roi_button):
            assistance_row.addWidget(button)
        assistance_row.addStretch()
        layout.addLayout(assistance_row)
        self.smart_add_row = QWidget()
        add_row = QHBoxLayout(self.smart_add_row)
        add_row.setContentsMargins(0, 0, 0, 0)
        add_row.addWidget(self.add_smart_button)
        add_row.addWidget(self.smart_add_label, 1)
        layout.addWidget(self.smart_add_row)
        self.options = RoiOptions(window.controller.user_preferences().roi_assistance)
        self.options_panel = AttachedPanel("ROI guidance", self.options, self.options_button, self.panel)
        self.options_reset = self.button("Restore ROI guidance defaults", "reset")
        self.options.form.addRow(self.options_reset)
        self.options_reset.clicked.connect(self.reset_options)
        self.options.changed.connect(self.options_changed)
        self.add_smart_button.toggled.connect(self.add_mode_changed)
        self.close_roi_button.clicked.connect(self.close_assisted)
        self.apply_roi_button.clicked.connect(self.apply_assisted)
        self.cancel_roi_button.clicked.connect(self.tools.cancel)
        self.source_label = QLabel()
        self.source_label.setTextFormat(Qt.TextFormat.PlainText)
        self.source_label.setWordWrap(True)
        layout.addWidget(self.source_label)
        self.list = QListWidget()
        self.list.setMinimumWidth(0)
        layout.addWidget(self.list, 1)
        actions = FlowLayout(spacing=4)
        for buttons in ((self.up_button, self.down_button, self.text_button),
                        (self.undo_button, self.redo_button, self.delete_button)):
            group = QWidget()
            line = QHBoxLayout(group)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(0)
            for button in buttons:
                line.addWidget(button)
            actions.addWidget(group)
        layout.addLayout(actions)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        for mode, button in self.tool_buttons.items():
            button.toggled.connect(lambda checked, key=mode: self.activate(key, checked))
        self.undo_button.clicked.connect(self.tools.undo)
        self.redo_button.clicked.connect(self.tools.redo)
        self.delete_button.clicked.connect(self.delete_selected)
        self.list.currentItemChanged.connect(self._selected)
        self.list.itemClicked.connect(self._recall)
        self.list.itemDoubleClicked.connect(lambda item: self.edit_text(window.controller.active_cell_id(), item.data(Qt.ItemDataRole.UserRole)))
        self.text_button.clicked.connect(lambda: self.edit_text(window.controller.active_cell_id(), self.service.selected_id))
        self.up_button.clicked.connect(lambda: self.tools.reorder_selected(window.controller.active_cell_id(), -1))
        self.down_button.clicked.connect(lambda: self.tools.reorder_selected(window.controller.active_cell_id(), 1))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.shortcuts = []
        for widget in (self.panel, *window.viewports):
            for key, callback in (("Ctrl+Z", self.tools.undo), ("Ctrl+Shift+Z", self.tools.redo),
                                  ("Ctrl+Y", self.tools.redo), ("Delete", self.delete_selected),
                                  ("Escape", self.escape), ("F2", self.text_button.click),
                                  ("Return", self.finish_polygon), ("Enter", self.finish_polygon),
                                  ("Backspace", self.tools.remove_vertex)):
                shortcut = QShortcut(QKeySequence(key), widget)
                shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                shortcut.activated.connect(lambda key=key, callback=callback: self.dispatch_shortcut(key, callback))
                self.shortcuts.append(shortcut)
        for view in window.viewports:
            view.measurement_requested.connect(self.gesture)
            view.measurement_cancelled.connect(self.cancel_cell)
            view.measurement_text_requested.connect(self.edit_text)

    def report_message(self, message):
        self.status.setText(message)
        self.message_reported.emit(message)

    @staticmethod
    def button(text, icon, checked=False):
        button = QToolButton()
        button.setText(text)
        button.setCheckable(checked)
        set_button_icon(button, icon, icon_only=True)
        return button

    def dispatch_shortcut(self, key, callback):
        if (hasattr(self.window, "segment_presenter") and self.window.tool_palettes.current_key() == "segment"
                and self.mode == "none"):
            self.window.segment_presenter.shortcut(key)
        else:
            callback()

    @property
    def mode(self):
        return next((mode for mode, button in self.tool_buttons.items() if button.isChecked()), "none")

    def toggle_cursor_values(self, checked):
        try:
            current = self.window.controller.user_preferences()
            self.window.controller.set_user_preferences(replace(current, cursor_value_overlay=checked))
        except (ValueError, OSError) as error:
            self.report_message(str(error))
            self.cursor_value_button.blockSignals(True)
            self.cursor_value_button.setChecked(self.window.controller.user_preferences().cursor_value_overlay)
            self.cursor_value_button.blockSignals(False)

    def activate(self, mode, checked):
        self.tools.owner_scope = None
        if checked:
            if hasattr(self.window, "segment_presenter"):
                self.window.segment_presenter.disarm()
            for key, button in self.tool_buttons.items():
                if key != mode:
                    button.blockSignals(True)
                    button.setChecked(False)
                    button.blockSignals(False)
            self.window.view_controls.pan_button.setChecked(False)
            self.window.wl_tool_button.setChecked(False)
            self.window.crosshair_tool_button.setChecked(False)
            if mode in ("magnetic", "smart"):
                self.options.set_value(self.window.controller.user_preferences().roi_assistance)
                self.options.set_mode(mode)
        self.tools.cancel()
        self.add_smart_button.setChecked(False)
        self.refresh()

    def disarm(self):
        self.restore_tool("none")
        self.tools.cancel()
        self.refresh()

    def escape(self):
        target=self.tools.target(self.window.controller.active_cell_id())
        contextual=self.tools.owner_scope is not None or target is not None and target.association is not None
        if contextual:self.disarm()
        else:self.tools.cancel()  # Preserve ordinary Viewer cancellation semantics.

    def restore_tool(self, mode):
        self.tools.owner_scope = None
        self.add_smart_button.setChecked(False)
        self.smart_add_target = None
        for key, button in self.tool_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == mode)
            button.blockSignals(False)
        if mode in ("magnetic", "smart"):
            self.options.set_mode(mode)
            self.options.set_value(self.window.controller.user_preferences().roi_assistance)

    def _selected(self, item, previous):
        self.add_smart_button.setChecked(False)
        self.edit_contour_button.setChecked(False)
        self.editing_id = None
        self.tools.select(self.window.controller.active_cell_id(), item.data(Qt.ItemDataRole.UserRole) if item else None)

    def _recall(self, item):
        try:
            self.tools.recall(self.window.controller.active_cell_id(), item.data(Qt.ItemDataRole.UserRole))
        except (ValueError, IndexError) as error:
            self.report_message(str(error))

    def edit_text(self, cell_id, annotation_id):
        original = self.service.get(annotation_id)
        target = self.tools.target(cell_id)
        if original is None:
            return
        self.tools.cancel()
        dialog = MeasurementTextDialog(original, self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.tools.edit_text(cell_id, original, dialog.name.text(), dialog.note.toPlainText(), target)
            except (ValueError, TypeError) as error:
                self.report_message(str(error))
        dialog.deleteLater()

    def delete_selected(self):
        self.tools.delete_selected(self.window.controller.active_cell_id())

    def context_menu(self, position):
        item = self.list.itemAt(position)
        if item is None:
            return
        self.list.setCurrentItem(item)
        menu = QMenu(self.list)
        for title, icon, button in (("Rename / edit note…", "edit", self.text_button),
                                    ("Move up", "up", self.up_button), ("Move down", "down", self.down_button),
                                    ("Delete", "clear", self.delete_button)):
            action = menu.addAction(symbol_icon(icon), title)
            action.setEnabled(button.isEnabled())
            action.triggered.connect(button.click)
        menu.exec(self.list.mapToGlobal(position))

    def gesture(self, cell_id, phase, point, hit):
        draft = self.service.draft
        assisted = bool(draft and draft.target.cell_id == cell_id and draft.kind in ("magnetic", "smart") and (draft.original is None or draft.endpoint == "addition"))
        adding = self.mode == "smart" and self.add_smart_button.isChecked()
        if assisted or phase == "begin" and self.mode in ("magnetic", "smart") and (hit[0] is None or adding):
            if phase == "close":
                self.close_assisted()
            elif phase == "begin":
                self.request_guidance(cell_id, point, "add" if adding else "seed" if self.mode == "smart" else "anchor")
            elif phase == "move" and assisted and draft.kind == "magnetic" and not draft.ready:
                self.request_guidance(cell_id, point, "hover")
            return
        polygon = bool(draft and draft.target.cell_id == cell_id and draft.kind == "polygon" and draft.endpoint == "path")
        if phase == "close":
            if polygon:
                message = self.tools.finish(cell_id)
                if message:
                    self.report_message(message)
            return
        if phase == "begin":
            if self.mode == "text" and hit[0] is None:
                self.create_text(cell_id, point)
                return
            if polygon or self.mode == "polygon" and hit[0] is None:
                self.tools.polygon_vertex(cell_id, *point)
            else:
                self.tools.begin(cell_id, *point, *hit, create=self.mode in ("distance", *ROI_KINDS, *GRAPHIC_KINDS), kind=self.mode)
        else:
            message = self.tools.move(cell_id, *point, finish=phase == "finish" and not polygon)
            if message:
                self.report_message(message)

    def finish_polygon(self):
        draft = self.service.draft
        if draft and draft.kind in ("magnetic", "smart") and (draft.original is None or draft.endpoint == "addition"):
            if draft.ready:
                self.apply_assisted()
            elif draft.kind == "magnetic":
                self.close_assisted()
            return
        if draft and draft.kind == "polygon" and draft.endpoint == "path":
            message = self.tools.finish(self.window.controller.active_cell_id())
            if message:
                self.report_message(message)

    def request_guidance(self, cell_id, point, action):
        if self.worker.locked:
            if action != "hover":
                self.report_message("Finishing ROI guidance; place the next anchor when the preview appears")
            return
        draft = self.service.draft
        if action == "hover" and draft and draft.analysis is None:
            return
        try:
            if action == "add" and self.smart_add_target is not None:
                # The toggle owns only a transient target intention. The actual
                # selected record and all edits remain measurement-service owned.
                if self.service.draft is None:
                    self.service.select(self.smart_add_target)
            request = self.tools.assistance_request(cell_id, *point, self.options.value(), self.mode, action)
            self.worker.submit(request)
        except (ValueError, TypeError) as error:
            self.report_message(str(error))

    def close_assisted(self):
        draft = self.service.draft
        if draft and draft.kind == "magnetic" and draft.original is None and not draft.ready:
            point = draft.target.plane.geometry.pixel_coordinates(draft.points[0])[:2]
            self.request_guidance(draft.target.cell_id, point, "close")

    def apply_assisted(self):
        draft = self.service.draft
        if draft and draft.kind in ("magnetic", "smart") and (draft.original is None or draft.endpoint == "addition"):
            self.edit_contour_button.setChecked(False)
            message = self.tools.finish(draft.target.cell_id)
            if message:
                self.report_message(message)

    def options_changed(self):
        try:
            current = self.window.controller.user_preferences()
            self.window.controller.set_user_preferences(replace(current, roi_assistance=self.options.value()))
        except (ValueError, OSError) as error:
            self.options.set_value(self.window.controller.user_preferences().roi_assistance)
            self.report_message(str(error))
            return
        draft = self.service.draft
        if draft and draft.kind == "smart" and (draft.original is None or draft.endpoint == "addition"):
            seed = draft.addition_seed or (draft.analysis.control_points[0] if draft.analysis else draft.points[0])
            point = draft.target.plane.geometry.pixel_coordinates(seed)[:2]
            # Coalesce parameter edits while native growth is running. Stale
            # results are rejected by the measurement owner's draft identity.
            try:
                request = self.tools.assistance_request(draft.target.cell_id, *point, self.options.value(), "smart",
                                                        "retune_addition" if draft.addition_base is not None else "seed")
                self.worker.submit(request)
            except (ValueError, TypeError) as error:
                self.report_message(str(error))
        for view in self.window.viewports:
            self.refresh_cell(view.cell_id)

    def reset_options(self):
        self.options.set_value(RoiAssistance())
        self.options_changed()

    def add_mode_changed(self, checked):
        if checked:
            candidate = self.service.candidate() if self.service.draft else self.service.get(self.service.selected_id)
            if candidate is None or candidate.kind != "smart":
                self.add_smart_button.setChecked(False)
                return
            self.smart_add_target = candidate.annotation_id
            self.edit_contour_button.setChecked(False)
        else:
            self.smart_add_target = None
        if not checked and self.service.draft and self.service.draft.endpoint == "addition":
            self.tools.cancel()
        self.refresh()

    def contour_mode_changed(self, checked):
        if checked:
            self.add_smart_button.setChecked(False)
        self.refresh()

    def create_text(self, cell_id, point):
        self.tools.begin(cell_id, *point, kind="text")
        draft = self.service.draft
        item = self.service.candidate()
        if item is None:
            return
        dialog = MeasurementTextDialog(item, self.window)
        if dialog.exec() == QDialog.DialogCode.Accepted and self.service.draft is draft and self.tools.target(cell_id) == draft.target:
            self.service.set_draft_text(dialog.name.text(), dialog.note.toPlainText())
            message = self.tools.finish(cell_id)
            if message:
                self.report_message(message)
        else:
            self.tools.cancel()
        dialog.deleteLater()

    def cancel_cell(self, cell_id):
        if self.service.draft and self.service.draft.target.cell_id == cell_id:
            self.tools.cancel()

    def refresh_cell(self, cell_id):
        view = self.window.viewports[cell_id]
        target = self.tools.target(cell_id)
        view.measurement_enabled = target is not None
        view.measurement_editable = target is not None and target.editable
        draft = self.service.draft
        view.measurement_polygon_draft = bool(draft and draft.target.cell_id == cell_id and draft.kind in ("polygon", "magnetic") and draft.endpoint == "path" and not draft.ready)
        appearance = self.window.controller.user_preferences().measurements
        view.image_label.measurement_appearance = appearance
        view.set_measurement_mode(self.mode if target is not None and self.mode in target.supported_tools else "none")
        view.image_label.measurement_overlays = self.tools.overlays(cell_id, appearance, self.editing_id)
        view.smart_seed_radii = self.tools.seed_radii(cell_id, self.options.value().seed_radius_mm) if self.mode == "smart" else None
        view.smart_add_mode = self.mode == "smart" and self.add_smart_button.isChecked()
        view.refresh_measurement_cursor()
        view.image_label.update()

    def refresh(self):
        self.cursor_value_button.blockSignals(True)
        self.cursor_value_button.setChecked(self.window.controller.user_preferences().cursor_value_overlay)
        self.cursor_value_button.blockSignals(False)
        active = self.window.controller.active_cell_id()
        if self.options_panel.isVisible() and self.options_panel.property("cellTarget") != active:
            self.options_panel.hide()
        self.options_panel.setProperty("cellTarget", active)
        target = self.tools.target(active)
        self.ruler_button.setEnabled(target is not None and target.editable and target.allow_create)
        for button in (*self.roi_buttons.values(), *self.annotation_buttons.values()):
            button.setEnabled(target is not None and target.editable and target.allow_create)
        for key,button in self.tool_buttons.items():
            if key!='measure_select':button.setEnabled(bool(target and target.editable and target.allow_create and key in target.supported_tools))
        self.select_button.setEnabled(target is not None)
        self.ruler_button.setToolTip(self.tools.unavailable_reason(active))
        source = self.window.imaging.series_by_id(target.source_id) if target else None
        label = f"{source.modality} · {source.description or 'Unnamed series'}" if source else "No calibrated image selected"
        if target and target.source_id != (self.window.navigation.context(active) or {}).get("dataset_id"):
            label = "Fusion · CT + overlay statistics"
        self.source_label.setText(label)
        records = self.service.records()
        self.list.blockSignals(True)
        scroll = self.list.verticalScrollBar().value()
        ids = [a.annotation_id for a in records]
        if [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())] != ids:
            self.list.clear()
            for record in records:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, record.annotation_id)
                self.list.addItem(item)
        self.list.setCurrentRow(-1)
        for index, record in enumerate(records):
            from piriview.measurements.service import _compatible_surface
            on_plane = bool(target and target.source_id == record.source_id and _compatible_surface(record,target) and record.plane.coplanar(target.plane))
            descriptor = self.window.imaging.series_by_id(record.view.fusion.dataset_id if record.view and record.view.fusion else record.source_id)
            record_source = f"{descriptor.modality or 'Image'} · {descriptor.description or 'Unnamed series'}" if descriptor else record.source_id
            item = self.list.item(index)
            item.setText(f"{record.name} · {summary(record)}\n{record_source}")
            item.setToolTip(f"{record.name}\nSource: {record_source}\n{summary(record)}\n{projection_caption(record.view)}\n" +
                            f"Created by: {record.created_by.display_name}\n" +
                            ("On the displayed plane" if on_plane else "Click to recall in the active cell") +
                            "\nClick recalls plane, W/L and slab, then fits; double-click edits name / note")
            if record.annotation_id == self.service.selected_id:
                self.list.setCurrentItem(item)
        self.list.verticalScrollBar().setValue(scroll)
        self.list.blockSignals(False)
        selected = self.service.get(self.service.selected_id)
        can_edit = bool(self.mode in ("magnetic", "smart") and selected and selected.kind == self.mode and target and target.source_id == selected.source_id and target.plane.coplanar(selected.plane))
        self.edit_contour_button.setVisible(self.mode in ("magnetic", "smart"))
        self.edit_contour_button.setEnabled(can_edit)
        if not can_edit or self.editing_id not in (None, self.service.selected_id):
            self.edit_contour_button.blockSignals(True)
            self.edit_contour_button.setChecked(False)
            self.edit_contour_button.blockSignals(False)
        self.editing_id = self.service.selected_id if can_edit and self.edit_contour_button.isChecked() else None
        self.delete_button.setEnabled(selected is not None and self.window.controller.annotations_editable())
        self.text_button.setEnabled(self.delete_button.isEnabled())
        selected_index = ids.index(self.service.selected_id) if self.service.selected_id in ids else -1
        self.up_button.setEnabled(selected_index > 0)
        self.down_button.setEnabled(0 <= selected_index < len(ids)-1)
        self.undo_button.setEnabled(self.service.can_undo)
        self.redo_button.setEnabled(self.service.can_redo)
        draft = self.service.draft
        assisted = bool(draft and draft.kind in ("magnetic", "smart") and (draft.original is None or draft.endpoint == "addition"))
        for kind in ("magnetic", "smart"):
            self.roi_buttons[kind].setEnabled(bool(target and kind in target.supported_tools and target.editable and target.allow_create and isinstance(self.window.imaging.loaded_dataset(target.source_id), LoadedImageDataset)))
        self.options_button.setEnabled(self.mode in ("magnetic", "smart"))
        for button in (self.options_button, self.apply_roi_button, self.cancel_roi_button):
            button.setVisible(self.mode in ("magnetic", "smart"))
        self.close_roi_button.setVisible(self.mode == "magnetic")
        self.add_smart_button.setVisible(self.mode == "smart")
        self.smart_add_row.setVisible(self.mode == "smart")
        pinned = self.service.get(self.smart_add_target)
        candidate = self.service.candidate() if draft and draft.kind == "smart" else None
        if self.add_smart_button.isChecked() and not (pinned or draft and draft.kind == "smart" and draft.annotation_id == self.smart_add_target):
            self.add_smart_button.blockSignals(True)
            self.add_smart_button.setChecked(False)
            self.add_smart_button.blockSignals(False)
            self.smart_add_target = None
        self.add_smart_button.setEnabled(bool(self.mode == "smart" and (self.add_smart_button.isChecked() or
                                            (draft and draft.kind == "smart" and draft.ready) or (selected and selected.kind == "smart"))))
        if self.mode not in ("magnetic", "smart"):
            self.options_panel.hide()
        self.options.setEnabled(not (assisted and draft.kind == "magnetic"))
        self.options_panel.set_target(active)
        self.close_roi_button.setEnabled(bool(assisted and draft.kind == "magnetic" and len(draft.paths) >= 2 and not draft.ready and not draft.invalid_reason))
        self.apply_roi_button.setEnabled(bool(assisted and draft.ready and not draft.invalid_reason))
        self.cancel_roi_button.setEnabled(assisted)
        message = (draft.invalid_reason or ("Review contour · Apply to keep" if draft.ready else
                   "Click anchors · Enter closes · Backspace removes last") if assisted else
                   "Editing… · Escape cancels" if draft else f"{len(records)} session measurements")
        if assisted and draft.guidance_notice and not draft.invalid_reason:
            message = draft.guidance_notice
        if assisted and draft.kind == "smart" and draft.guidance_range and not draft.invalid_reason:
            low, high = draft.guidance_range
            message += f"\nSeed range {low:.4g} – {high:.4g} · source values"
        if self.add_smart_button.isChecked():
            name = pinned.name if pinned else candidate.name if candidate else "Smart ROI"
            self.smart_add_label.setText(f"Adding to {name}\nClick seeds · Apply keeps")
        else:
            self.smart_add_label.setText("Off · new ROI per seed" if self.add_smart_button.isEnabled() else "Draw or select a Smart ROI")
        self.status.setText(message)
        for view in self.window.viewports:
            self.refresh_cell(view.cell_id)
