"""Segment palette/Elements presentation. Geometry and history stay in services."""
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QColorDialog, QDialog, QDialogButtonBox, QInputDialog,
    QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout,
    QAbstractItemView, QFileDialog, QLineEdit, QComboBox, QFormLayout, QCheckBox)
from piriview.segmentation.exporting import EXPORT_FILTER, export_paths, normalize_export_path
from piriview.ui.background import run_import_task, run_effect_task
from piriview.ui.icons import set_button_icon


class SegmentPresenter:
    def __init__(self, window):
        self.window = window
        self.panel = window.segment_controls
        self.service = window.controller.segmentation
        self.tools = window.controller.segment_tools
        self._refreshing = False
        self._range_source = None
        self._fusion_range_key = None
        self._fusion_ranges = {}
        from piriview.ui.smart_seed import SmartSeedPresenter
        self.smart_seed = SmartSeedPresenter(self)
        from piriview.ui.segment_contours import ContourPresenter
        self.contours = ContourPresenter(self)
        from piriview.ui.segment_postprocessing import PostprocessPresenter
        self.postprocessing = PostprocessPresenter(self)
        p = self.panel
        p.diameter.setKeyboardTracking(False)
        p.diameter.setValue(window.controller.user_preferences().segment_brush_diameter_mm)
        p.new_button.clicked.connect(self.new_segmentation)
        p.new_label_button.clicked.connect(self.new_segment)
        p.combine_button.clicked.connect(self.combine_segmentations)
        p.tree.currentItemChanged.connect(self.selected)
        p.lock_changed.connect(lambda cell, identity, value, locked: self.property((identity, value), locked=locked))
        p.rename_button.clicked.connect(self.rename)
        p.color_button.clicked.connect(self.color)
        p.delete_button.clicked.connect(self.delete)
        p.undo_button.clicked.connect(lambda: self.history(False))
        p.redo_button.clicked.connect(lambda: self.history(True))
        p.elements_button.clicked.connect(self.elements)
        p.export_full_action.triggered.connect(lambda: self.export(False))
        p.export_selected_action.triggered.connect(lambda: self.export(True))
        p.export_pair_full_action.triggered.connect(lambda: self.export_pair(False))
        p.export_pair_selected_action.triggered.connect(lambda: self.export_pair(True))
        p.effect_apply_button.clicked.connect(self.apply_effect)
        p.effect_operation.currentIndexChanged.connect(self.threshold_changed)
        p.effect_tool_combo.currentIndexChanged.connect(self.mode_changed)
        p.effect_scope.currentIndexChanged.connect(self.threshold_changed)
        p.slice_first.valueChanged.connect(self.threshold_changed)
        p.slice_last.valueChanged.connect(self.threshold_changed)
        p.grow_connectivity.currentIndexChanged.connect(self.connectivity_changed)
        p.grow_contacts.valueChanged.connect(self.threshold_changed)
        p.grow_area.valueChanged.connect(self.threshold_changed)
        p.grow_volume.valueChanged.connect(self.threshold_changed)
        p.seed_button.toggled.connect(self.activate_seed)
        p.brush_button.toggled.connect(lambda checked: self.activate(False, checked))
        p.eraser_button.toggled.connect(lambda checked: self.activate(True, checked))
        p.mode_combo.currentIndexChanged.connect(self.mode_changed)
        p.diameter.valueChanged.connect(self.size_changed)
        p.threshold_minimum.valueChanged.connect(lambda _: self.threshold_changed(manual_override=True))
        p.threshold_maximum.valueChanged.connect(lambda _: self.threshold_changed(manual_override=True))
        p.background_enabled.toggled.connect(self.threshold_changed)
        p.overlay_enabled.toggled.connect(self.threshold_changed)
        p.overlay_minimum.valueChanged.connect(self.threshold_changed)
        p.overlay_maximum.valueChanged.connect(self.threshold_changed)
        for view in window.viewports:
            view.segment_requested.connect(self.gesture)
        window.tool_palettes.stack.currentChanged.connect(self.palette_changed)
        self.shortcuts = []
        for key in ("Ctrl+Z", "Ctrl+Shift+Z", "Ctrl+Y", "Escape", "Delete", "F2"):
            shortcut = QShortcut(QKeySequence(key), p)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda key=key: self.shortcut(key))
            self.shortcuts.append(shortcut)

    @property
    def mode(self):
        if self.panel.mode_combo.currentData() == "postprocess":
            return "none"
        threshold = self.panel.mode_combo.currentData() == "semi_auto"
        if threshold and self.panel.effect_tool_combo.currentData() == "magnetic":
            return self.contours.mode
        if threshold and self.panel.effect_tool_combo.currentData() != "brush":
            return "seeded" if self.panel.seed_button.isChecked() else "none"
        if self.panel.brush_button.isChecked():
            return "threshold_brush_add" if threshold else "brush"
        if self.panel.eraser_button.isChecked():
            return "threshold_brush_remove" if threshold else "eraser"
        return "none"

    @property
    def threshold(self):
        if self.panel.mode_combo.currentData() != "semi_auto":
            return None
        background = (self.panel.threshold_minimum.value(),self.panel.threshold_maximum.value())
        if self._fusion_range_key is not None and self.panel.effect_tool_combo.currentData() != "magnetic":
            from piriview.segmentation.intensity import FusionRanges
            return FusionRanges(self._fusion_range_key[1],
                background if self.panel.background_enabled.isChecked() else None,
                (self.panel.overlay_minimum.value(),self.panel.overlay_maximum.value())
                    if self.panel.overlay_enabled.isChecked() else None)
        return background

    def run(self, operation):
        try:
            result = operation()
            reason = self.tools.reason(self.window.controller.active_cell_id(), self.threshold)
            if reason:
                self.panel.status.setText(reason)
            return result
        except (ValueError, KeyError, MemoryError, OSError) as error:
            self.service.cancel_stroke()
            self.panel.status.setText(str(error) or "Insufficient memory for this operation")
            self.tools.changed(preview=True)

    def property(self, identity, **changes):
        def apply():
            if not self.tools.editable():raise ValueError('This case does not permit segmentation editing')
            self.service.update_label(identity, **changes)
            self.tools.changed()
        self.run(apply)

    def selected(self, item, previous):
        if self._refreshing:
            return
        identity = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if isinstance(identity, tuple):
            self.run(lambda: self.tools.select(self.window.controller.active_cell_id(), identity))
        elif item is not None:
            self.run(lambda: self.tools.select(self.window.controller.active_cell_id(), None))

    def new_segment(self):
        cell = self.window.controller.active_cell_id()
        item = self.panel.tree.currentItem()
        map_id = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if isinstance(map_id, tuple):
            map_id = map_id[0]
        if map_id is None or self.service.is_read_only_mask(map_id):
            self.panel.status.setText('Select a writable segmentation before adding a label')
            return
        name, ok = QInputDialog.getText(self.window, 'New label', 'Label name', text='Label')
        if ok and name.strip():
            self.run(lambda: self.tools.new(cell, name, map_id))

    def new_segmentation(self):
        cell = self.window.controller.active_cell_id()
        name, ok = QInputDialog.getText(self.window, 'New segmentation', 'Segmentation name',
                                        text='New segmentation')
        if ok and name.strip():
            identity = self.run(lambda: self.tools.new_segmentation(cell, name))
            if identity:
                for index in range(self.panel.tree.topLevelItemCount()):
                    root = self.panel.tree.topLevelItem(index)
                    if root.data(0, Qt.ItemDataRole.UserRole) == identity:
                        self.panel.tree.setCurrentItem(root)
                        break

    def combine_segmentations(self):
        self.disarm()
        dialog = CombineSegmentationsDialog(self.service.maps(),
                                             self.service.selected[0] if self.service.selected else None,
                                             self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            dialog.deleteLater()
            return
        try:
            prepared = run_import_task(
                self.window, "Combining original-grid segmentations…",
                lambda: self.service.prepare_combination(
                    dialog.segmentation_ids(), dialog.combined_name(), dialog.overlap_policy()),
                title="Combine segmentations")
            identity = self.service.commit_combination(prepared)
            self.tools.changed()
            self.window.controller.select_three_d_segmentation(identity[0])
            overlap = f"; resolved {prepared.overlap_voxels:,} overlapping voxels" if prepared.overlap_voxels else ""
            self.panel.status.setText(f"Created {prepared.item.name} with {len(prepared.item.labels)} segments{overlap}")
        except (ValueError, KeyError, MemoryError, OSError) as error:
            self.panel.status.setText(str(error) or "Insufficient memory for this operation")
            QMessageBox.warning(self.window, "Combine segmentations", self.panel.status.text())
        finally:
            dialog.deleteLater()

    def rename(self):
        if self.service.selected is None:
            return
        _, label = self.service.label()
        identity = self.service.selected
        name, ok = QInputDialog.getText(self.window, "Rename segment", "Name", text=label.name)
        if ok:
            self.property(identity, name=name)

    def color(self):
        if self.service.selected is None:
            return
        _, label = self.service.label()
        identity = self.service.selected
        color = QColorDialog.getColor(QColor(*label.color), self.window, "Segment color")
        if color.isValid():
            self.property(identity, color=(color.red(), color.green(), color.blue()))

    def delete(self):
        if not self.tools.editable():return
        if self.service.selected is None:
            return
        _, label = self.service.label()
        if QMessageBox.question(self.window, "Delete segment", f"Delete {label.name}? This can be undone.") == QMessageBox.StandardButton.Yes:
            def apply():
                self.service.delete_segment(self.service.selected)
                self.tools.changed()
            self.run(apply)

    def history(self, redo):
        if not self.tools.editable():return
        self.run(lambda: self.service.history(redo))
        self.tools.changed()

    def shortcut(self, key):
        if key == "Ctrl+Z" and self.smart_seed.enabled and self.smart_seed.seeds:
            self.smart_seed.undo_seed()
            return
        if self.panel.mode_combo.currentData() == "semi_auto" and self.panel.effect_tool_combo.currentData() == "magnetic":
            if key == "Delete":
                self.contours.delete()
                return
        actions = {"Ctrl+Z": lambda: self.history(False), "Ctrl+Shift+Z": lambda: self.history(True),
                   "Ctrl+Y": lambda: self.history(True), "Escape": self.cancel, "Delete": self.delete, "F2": self.rename}
        if key in actions:
            actions[key]()

    def cancel(self):
        self.smart_seed.clear()
        self.contours.disarm()
        self.service.cancel_stroke()
        for view in self.window.viewports:
            view.cancel_segment_gesture()
        self.tools.changed(preview=True)

    def disarm(self):
        self.smart_seed.clear()
        self.contours.worker.stop()
        for button in (self.panel.contours.draw, self.panel.contours.edit):
            button.blockSignals(True); button.setChecked(False); button.blockSignals(False)
        had_stroke = self.service.stroke is not None
        self.service.cancel_stroke()
        for button in (self.panel.brush_button, self.panel.eraser_button, self.panel.seed_button):
            button.blockSignals(True); button.setChecked(False); button.blockSignals(False)
        for view in self.window.viewports:
            view.segment_mode = False
            view.segment_seed_mode = False
            view.segment_contour_mode = False
            view.image_label.contour_overlays = ()
            view.cancel_segment_gesture()
            view.segment_radii = None
            view.refresh_measurement_cursor()
        if had_stroke:
            self.tools.changed(preview=True)

    def mode_changed(self):
        self.disarm()
        p = self.panel
        is_3d = p.effect_tool_combo.currentData() == "seeded3d"
        choices = (("6 (faces)", 6), ("26 (+ edges/corners)", 26)) if is_3d else (("4 (edges)", 4), ("8 (+ corners)", 8))
        if p.grow_connectivity.itemData(0) != choices[0][1]:
            p.grow_connectivity.blockSignals(True)
            p.grow_connectivity.clear()
            for title, value in choices:
                p.grow_connectivity.addItem(title, value)
            p.grow_connectivity.blockSignals(False)
            p.grow_contacts.setMaximum(choices[0][1])
            p.grow_contacts.setValue(1)
        p.grow_connectivity.setToolTip("6 face neighbors or 26 including edges and corners" if is_3d else "4 edge neighbors or 8 including corners")
        p.effect_scope.model().item(0).setEnabled(not is_3d)
        if is_3d and p.effect_scope.currentData() == "slice":
            p.effect_scope.setCurrentIndex(p.effect_scope.findData("volume"))
        p.effect_summary.clear()
        self.refresh()

    def threshold_changed(self, *args, manual_override=False):
        if self._refreshing:return
        if self.smart_seed.changed(manual_override):
            return
        self.cancel()
        self.refresh()

    def connectivity_changed(self):
        self.panel.grow_contacts.blockSignals(True)
        self.panel.grow_contacts.setMaximum(self.panel.grow_connectivity.currentData())
        self.panel.grow_contacts.blockSignals(False)
        self.threshold_changed()

    def activate_seed(self, checked):
        self.service.cancel_stroke()
        if checked:
            self.window._activate_segmentation_tool()
            self.window.measurement_presenter.disarm()
            self.window.view_controls.pan_button.setChecked(False)
            self.window.wl_tool_button.setChecked(False)
            self.window.crosshair_tool_button.setChecked(False)
        self.refresh()
        self.tools.changed(preview=True)

    def apply_effect(self):
        self.disarm()
        self.window._activate_segmentation_tool()
        self.window.measurement_presenter.disarm()
        self.window.view_controls.pan_button.setChecked(False)
        self.window.wl_tool_button.setChecked(False)
        self.window.crosshair_tool_button.setChecked(False)
        self.calculate_and_apply()

    def calculate_and_apply(self, point=None):
        p = self.panel
        job, error_text = None, None
        try:
            job = self.tools.prepare_effect(
                self.window.controller.active_cell_id(), self.threshold,
                kind=p.effect_tool_combo.currentData(), erase=p.effect_operation.currentData(),
                scope=p.effect_scope.currentData(), slice_range=(p.slice_first.value()-1, p.slice_last.value()-1),
                point=point, connectivity=p.grow_connectivity.currentData(),
                min_contacts=p.grow_contacts.value(), max_area_cm2=p.grow_area.value(),
                max_volume_ml=p.grow_volume.value())
            self.refresh_effect_controls()
            result = run_effect_task(self.window, job.request)
            count = self.tools.accept_effect(job, result)
            self.tools.apply_effect(job.draft.target.cell_id)
            unit = "pixels" if job.request.kind == "seeded" else "voxels"
            amount = f" ({result.physical_size:.3f} {result.physical_unit})" if result.physical_size is not None else ""
            action = "Removed" if job.request.erase else "Added"
            p.effect_summary.setText((f"Applied: {count:,} voxels / {result.physical_size:.3f} mL. " if job.request.kind == "seeded3d" else f"{action} {count:,} {unit}{amount}. ") +
                ("Growth limit reached. " if result.capped else "") +
                ("Undo reverts this edit." if count else "No eligible new changes."))
        except (ValueError, KeyError, MemoryError, OSError) as error:
            if job is None or self.service.stroke is job.draft:
                self.service.cancel_stroke()
            error_text = str(error) or "Insufficient memory for this effect; use a smaller range or area"
            self.tools.changed(preview=True)
        self.refresh()
        if error_text:
            p.effect_summary.setText(error_text)
            p.status.setText(error_text)

    def refresh_effect_controls(self):
        draft = self.service.stroke
        computing = draft is not None and draft.effect and draft.computing
        if computing:
            self.panel.effect_summary.setText("Calculating… Cancel leaves the segmentation unchanged.")
        self.panel.undo_button.setEnabled(self.service.can_undo)
        self.panel.redo_button.setEnabled(self.service.can_redo)

    def activate(self, erase, checked):
        self.service.cancel_stroke()
        if checked:
            self.window._activate_segmentation_tool()
            other = self.panel.brush_button if erase else self.panel.eraser_button
            other.blockSignals(True); other.setChecked(False); other.blockSignals(False)
            self.window.measurement_presenter.disarm()
            self.window.view_controls.pan_button.setChecked(False)
            self.window.wl_tool_button.setChecked(False)
            self.window.crosshair_tool_button.setChecked(False)
        self.refresh()
        self.tools.changed(preview=True)

    def size_changed(self):
        resample = self.smart_seed.enabled and bool(self.panel.seed_threshold_mode.currentData())
        if not resample: self.cancel()
        try:
            current = self.window.controller.user_preferences()
            self.window.controller.set_user_preferences(replace(current, segment_brush_diameter_mm=self.panel.diameter.value()))
            if resample: self.smart_seed.resample()
        except (ValueError, OSError) as error:
            self.panel.diameter.blockSignals(True)
            self.panel.diameter.setValue(self.window.controller.user_preferences().segment_brush_diameter_mm)
            self.panel.diameter.blockSignals(False)
            self.panel.status.setText(str(error))
            return
        self.refresh()

    def palette_changed(self):
        if self.window.tool_palettes.current_key() != "segment":
            self.disarm()
        elif self.window.measurement_presenter.mode != "none":
            self.window.measurement_presenter.disarm()

    def gesture(self, cell_id, phase, point):
        if phase != "cancel" and self.mode == "none":
            return
        if self.mode.startswith("magnetic"):
            self.contours.gesture(cell_id, phase, point)
            return
        if self.mode == "seeded":
            if phase == "begin" and point is not None:
                for view in self.window.viewports:
                    view.cancel_segment_gesture()
                if cell_id != self.window.controller.active_cell_id():
                    return
                if self.smart_seed.enabled:
                    self.smart_seed.preview(point)
                else:
                    self.calculate_and_apply(point)
            elif phase == "cancel":
                self.smart_seed.clear()
                self.service.cancel_stroke()
                self.tools.changed(preview=True)
            return
        erase = self.mode in ("eraser", "threshold_brush_remove")
        self.run(lambda: self.tools.gesture(cell_id, phase, point, self.panel.diameter.value()/2,
                                            erase, self.threshold))

    def refresh_fusion_ranges(self,cell):
        info=self.tools.fusion_intensity_sources(cell)
        key=(cell,info[0]) if info else None
        p=self.panel
        controls=(p.background_enabled,p.overlay_enabled,p.threshold_minimum,p.threshold_maximum,
                  p.overlay_minimum,p.overlay_maximum)
        if key!=self._fusion_range_key:
            if self._fusion_range_key is not None:
                self._fusion_ranges[self._fusion_range_key]=(p.background_enabled.isChecked(),p.overlay_enabled.isChecked(),
                    p.threshold_minimum.value(),p.threshold_maximum.value(),p.overlay_minimum.value(),p.overlay_maximum.value())
            values=self._fusion_ranges.get(key,(True,False,-1000.,1000.,0.,1.))
            for widget in controls:widget.blockSignals(True)
            try:
                # Retain scalar controls when entering/leaving Fusion; each Fusion
                # cell remembers its own explicitly selected ranges for this session.
                if self._fusion_range_key is None:
                    self._scalar_range=(p.threshold_minimum.value(),p.threshold_maximum.value())
                for widget in (p.threshold_minimum,p.threshold_maximum):
                    widget.setDecimals(6 if key and info[1][0][2]!="HU" else 1)
                p.background_enabled.setChecked(values[0]);p.overlay_enabled.setChecked(values[1])
                for widget,value in zip(controls[2:],values[2:]):widget.setValue(value)
                if key is None:
                    p.threshold_minimum.setValue(self._scalar_range[0]);p.threshold_maximum.setValue(self._scalar_range[1])
            finally:
                for widget in controls:widget.blockSignals(False)
            self._fusion_range_key=key
        return info[1] if info else None

    def refresh(self):
        cell = self.window.controller.active_cell_id()
        fusion_sources = self.refresh_fusion_ranges(cell)
        self.panel.diameter.blockSignals(True)
        self.panel.diameter.setValue(self.window.controller.user_preferences().segment_brush_diameter_mm)
        self.panel.diameter.blockSignals(False)
        self._refreshing = True
        try:
            self.panel.tree.blockSignals(True)
            current = None
            for index in range(self.panel.tree.topLevelItemCount()):
                root = self.panel.tree.topLevelItem(index)
                for child in range(root.childCount()):
                    item = root.child(child)
                    if item.data(0, Qt.ItemDataRole.UserRole) == self.service.selected:
                        current = item
            if current is None:
                previous = self.panel.tree.currentItem()
                if previous is not None:
                    identity = previous.data(0, Qt.ItemDataRole.UserRole)
                    map_id = identity[0] if isinstance(identity, tuple) else identity
                    for index in range(self.panel.tree.topLevelItemCount()):
                        root = self.panel.tree.topLevelItem(index)
                        if root.data(0, Qt.ItemDataRole.UserRole) == map_id:
                            current = root
                            break
            self.panel.tree.setCurrentItem(current)
        finally:
            self.panel.tree.blockSignals(False)
            self._refreshing = False
        try:
            self.tools.source(cell)
            available = self.tools.editable()
        except (ValueError, KeyError):
            available = False
        self.panel.new_button.setEnabled(available)
        chosen = self.panel.tree.currentItem()
        chosen_id = chosen.data(0, Qt.ItemDataRole.UserRole) if chosen else None
        if isinstance(chosen_id, tuple):
            chosen_id = chosen_id[0]
        self.panel.new_label_button.setEnabled(bool(available and chosen_id
            and not self.service.is_read_only_mask(chosen_id)))
        self.panel.combine_button.setEnabled(len(self.service.maps()) >= 2 and self.tools.editable())
        selected = current is not None and current.data(0, Qt.ItemDataRole.UserRole) == self.service.selected
        for button in (self.panel.rename_button, self.panel.color_button, self.panel.delete_button,
                       self.panel.elements_button, self.panel.export_button):
            button.setEnabled(selected)
        if not self.tools.editable():
            for button in (self.panel.rename_button,self.panel.color_button,self.panel.delete_button):button.setEnabled(False)
        self.panel.undo_button.setEnabled(self.service.can_undo)
        self.panel.redo_button.setEnabled(self.service.can_redo)
        threshold = self.threshold
        units = "intensity"
        try:
            units = self.tools.threshold_units(cell)
            threshold_available = True
        except (ValueError, KeyError):
            threshold_available = False
        self.panel.set_threshold_mode(threshold is not None, units)
        self.panel.set_fusion_intensity_sources(fusion_sources)
        try:
            state, _, source, dataset = self.tools.source(cell)
            derived=cell in self.window.controller.derived_views
            orientation='axial' if derived else state.orientation
            if orientation != "oblique":
                axis = ("axial", "coronal", "sagittal").index(orientation)
                key = (source, orientation, dataset.shape[axis])
                if key != self._range_source:
                    self._range_source = key
                    for spin in (self.panel.slice_first, self.panel.slice_last):
                        spin.blockSignals(True)
                        spin.setRange(1, dataset.shape[axis])
                    self.panel.slice_first.setValue(1)
                    self.panel.slice_last.setValue(dataset.shape[axis])
                    for spin in (self.panel.slice_first, self.panel.slice_last):
                        spin.blockSignals(False)
                self.panel.slice_range_hint.setText(f"{'Native axial' if derived else orientation.title()} source slices · 1–{dataset.shape[axis]} inclusive")
        except (ValueError, KeyError):
            pass
        self.panel.threshold_widget.setEnabled(selected and threshold_available)
        reason = self.tools.reason(cell, threshold)
        derived = cell in self.window.controller.derived_views
        self.panel.effect_scope.setItemText(self.panel.effect_scope.findData('slice'),'Current plane' if derived else 'Current slice')
        self.panel.effect_scope.setItemText(self.panel.effect_scope.findData('range'),'Native axial range' if derived else 'Slice range')
        post=self.panel.postprocessing
        post.scope.setItemText(post.scope.findData('slice'),'Current plane' if derived else 'Current slice')
        post.scope.setToolTip('Current plane processes the displayed orthogonal plane. Every slice and All 3 planes retain native mask axes; True 3D processes the full mask.'
            if derived else 'Native mask slices. All 3 planes fills holes sequentially: axial → coronal → sagittal; this differs from true 3D cavities.')
        for button in (self.panel.brush_button, self.panel.eraser_button):
            button.setEnabled(not derived or not reason)
        if derived and reason:
            for button in (self.panel.brush_button, self.panel.eraser_button, self.panel.seed_button):
                button.blockSignals(True); button.setChecked(False); button.blockSignals(False)
        draft = self.service.stroke
        reviewing = draft is not None and draft.effect
        self.panel.effect_apply_button.setEnabled(threshold is not None and not reason)
        self.panel.seed_button.setEnabled(threshold is not None and not reason)
        self.refresh_effect_controls()
        self.smart_seed.refresh()
        if reason:
            status = reason
        elif reviewing:
            status = (f"{draft.description}: {len(draft.touched):,} voxels would change. "
                      + ("Calculation in progress." if draft.computing else "Inspect preview, then Accept or Cancel."))
        elif threshold is not None and self.panel.effect_tool_combo.currentData() != "brush":
            status = ("Pick a seed to preview. Adjust settings, then Accept or Cancel." if self.smart_seed.enabled else
                      "Each seed click applies one edit. Undo reverts it." if self.panel.effect_tool_combo.currentData() in ("seeded", "seeded3d")
                      else "Choose the extent, then Apply. Undo reverts the edit.")
        elif threshold is not None:
            action = "Add" if self.mode == "threshold_brush_add" else "Remove" if self.mode == "threshold_brush_remove" else "+ or −"
            status = (f"Threshold Brush {action}: enabled Fusion ranges must all match. "
                      "Uses original source values; drag and release to commit.") if fusion_sources else (
                      f"Threshold Brush {action}: {threshold[0]:g} to {threshold[1]:g} {units}. "
                      "Uses original source values; drag and release to commit.")
        elif self.panel.mode_combo.currentData() == "postprocess":
            status = "Apply changes the selected segment. Other labels and locked regions are protected."
        else:
            status = "Drag to paint; release commits one stroke. Escape cancels."
        self.panel.status.setText(status)
        for view in self.window.viewports:
            compatible=view.cell_id not in self.window.controller.derived_views or not self.tools.reason(view.cell_id,threshold)
            view.segment_mode = self.mode != "none" and compatible
            view.segment_seed_mode = view.segment_mode and (self.mode == "seeded" or self.mode.startswith("magnetic"))
            view.segment_radii = self.tools.cursor_radii(
                view.cell_id, self.panel.diameter.value()/2, threshold) if view.segment_mode else None
            view.refresh_measurement_cursor()
        self.contours.refresh(self.panel.mode_combo.currentData() == "semi_auto" and
                              self.panel.effect_tool_combo.currentData() == "magnetic")
        self.postprocessing.refresh(self.panel.mode_combo.currentData() == "postprocess", reason)


    def elements(self):
        if self.service.stroke is not None or self.service.contour_draft is not None or self.smart_seed.seeds:
            self.panel.status.setText("Finish or cancel the active edit or preview before opening Elements.")
            return
        self.disarm()
        dialog = ElementsDialog(self, self.window)
        dialog.refresh_elements()
        dialog.exec()
        self.service.set_highlight()
        self.tools.changed(preview=True)
        dialog.deleteLater()

    def export(self, binary):
        if self.service.stroke is not None and self.service.stroke.effect:
            QMessageBox.warning(self.window, "Export segmentation", "Apply or cancel the segmentation preview first.")
            return
        self.disarm()
        identity = self.service.selected
        if identity is None:
            return
        item, label = self.service.label(identity)
        base = label.name if binary else item.name
        default = "".join(character if character not in '<>:"/\\|?*' else "_" for character in base).strip()
        path, selected_filter = QFileDialog.getSaveFileName(
            self.window, "Export segmentation", default or "segmentation", EXPORT_FILTER)
        if not path:
            return
        target = normalize_export_path(path, selected_filter)
        conflicts = tuple(output for output in export_paths(target) if output.exists())
        overwrite = False
        if conflicts:
            names = ", ".join(output.name for output in conflicts)
            overwrite = QMessageBox.question(
                self.window, "Replace segmentation export?",
                f"Replace {names}? This cannot be undone.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes
            if not overwrite:
                return
        try:
            result = run_import_task(
                self.window, "Writing the original-grid segmentation…",
                lambda: self.tools.export(identity, target, binary=binary, overwrite=overwrite),
                title="Export segmentation")
            companions = " and " + ", ".join(path.name for path in result.companion_paths) if result.companion_paths else ""
            self.panel.status.setText(f"Exported {result.path.name}{companions}")
        except (ValueError, KeyError, MemoryError, OSError, RuntimeError) as error:
            self.panel.status.setText(str(error) or "Segmentation export failed")
            QMessageBox.warning(self.window, "Export segmentation", self.panel.status.text())

    def export_pair(self, binary):
        if self.service.stroke is not None:
            QMessageBox.warning(self.window, "Export training pair", "Apply or cancel the segmentation preview first.")
            return
        self.disarm()
        from piriview.segmentation.training_export import export_training_pair
        try:
            pair = self.tools.prepare_training_pair(self.window.controller.active_cell_id(),
                                                     self.service.selected, binary=binary)
            dialog = TrainingExportDialog(self.window)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                dialog.deleteLater()
                return
            case_id, names = dialog.case_id.text().strip(), dialog.names.isChecked()
            dialog.deleteLater()
            folder = QFileDialog.getExistingDirectory(self.window, "Choose parent folder for the new training case")
            if not folder:
                return
            target = run_import_task(self.window, "Writing and verifying the original image and mask…",
                lambda: export_training_pair(pair, folder, case_id, include_label_names=names),
                title="Export training pair")
            self.panel.status.setText(f"Exported training case {target.name}: image, mask, labels and manifest")
        except (ValueError, KeyError, MemoryError, OSError, RuntimeError) as error:
            self.panel.status.setText(str(error) or "Training export failed")
            QMessageBox.warning(self.window, "Export training pair", self.panel.status.text())


class TrainingExportDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export image + segmentation for AI training")
        self.resize(480, 250)
        layout = QVBoxLayout(self)
        description = QLabel("Export the selected view’s original scalar image (CT for a CT view) and mask "
            "on identical grids. A fusion view exports its CT reference, not the blended display. "
            "A new case folder will be created; existing cases are never overwritten.")
        description.setWordWrap(True)
        layout.addWidget(description)
        form = QFormLayout()
        self.case_id = QLineEdit("case_001")
        self.case_id.setAccessibleName("De-identified training case ID")
        form.addRow("Case ID (no patient identifiers)", self.case_id)
        layout.addLayout(form)
        self.names = QCheckBox("Include segment names (review for identifiers)")
        self.names.setToolTip("Off by default: use generic segment names while keeping exact label values")
        layout.addWidget(self.names)
        privacy = QLabel("Source IDs, paths and patient metadata are omitted. Image content and spatial "
            "coordinates remain: review for burned-in identifiers/anatomy before sharing. "
            "Generic image values are not automatically declared HU.")
        privacy.setWordWrap(True)
        layout.addWidget(privacy)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        set_button_icon(buttons.button(QDialogButtonBox.StandardButton.Ok), "save")
        set_button_icon(buttons.button(QDialogButtonBox.StandardButton.Cancel), "close")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def accept(self):
        from piriview.segmentation.training_export import validate_case_id
        try:
            validate_case_id(self.case_id.text().strip())
        except ValueError as error:
            self.status.setText(str(error))
            return
        super().accept()


class CombineSegmentationsDialog(QDialog):
    def __init__(self, segmentations, current_id=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Combine segmentations")
        self.resize(520, 430)
        layout = QVBoxLayout(self)
        explanation = QLabel(
            "Create a new multiclass segmentation. The original segmentations remain unchanged. "
            "Only masks with the same native voxel grid and reviewed coordinate anchor can be combined.")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        self.list = QListWidget()
        self.list.setAccessibleName("Segmentations to combine")
        for item in segmentations:
            row = QListWidgetItem(f"{item.name} · {len(item.labels)} segment{'s' if len(item.labels) != 1 else ''}")
            row.setData(Qt.ItemDataRole.UserRole, item.segmentation_id)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.segmentation_id == current_id else Qt.CheckState.Unchecked)
            row.setToolTip(item.association)
            self.list.addItem(row)
        layout.addWidget(self.list, 1)
        form = QFormLayout()
        self.name = QLineEdit("Combined segmentation")
        self.name.setAccessibleName("Combined segmentation name")
        form.addRow("Name", self.name)
        self.overlap = QComboBox()
        self.overlap.addItem("Stop and report overlaps", "error")
        self.overlap.addItem("Earlier listed segmentation wins", "first")
        self.overlap.addItem("Later listed segmentation wins", "last")
        self.overlap.setToolTip("A multiclass labelmap can store only one segment value at each voxel")
        self.overlap.setAccessibleName("Overlap handling")
        form.addRow("If masks overlap", self.overlap)
        layout.addLayout(form)
        self.status = QLabel("Select at least two segmentations.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                        QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.list.itemChanged.connect(self.refresh_acceptance)
        self.name.textChanged.connect(self.refresh_acceptance)
        self.refresh_acceptance()

    def segmentation_ids(self):
        return tuple(self.list.item(index).data(Qt.ItemDataRole.UserRole)
                     for index in range(self.list.count())
                     if self.list.item(index).checkState() == Qt.CheckState.Checked)

    def combined_name(self):
        return self.name.text().strip()

    def overlap_policy(self):
        return self.overlap.currentData()

    def refresh_acceptance(self):
        ready = len(self.segmentation_ids()) >= 2 and bool(self.combined_name())
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ready)
        self.status.setText("" if ready else
                            "Select at least two segmentations." if len(self.segmentation_ids()) < 2 else
                            "Enter a name for the combined segmentation.")

    def accept(self):
        if len(self.segmentation_ids()) < 2:
            self.status.setText("Select at least two segmentations.")
            return
        if not self.combined_name():
            self.status.setText("Enter a name for the combined segmentation.")
            return
        super().accept()


class ElementsDialog(QDialog):
    def __init__(self, presenter, parent=None):
        super().__init__(parent)
        self.presenter = presenter
        self.snapshot = None
        self.setWindowTitle("Segment Elements")
        self.resize(520, 560)
        layout = QVBoxLayout(self)
        self.summary = QLabel("Six-connected regions · physical volume in mL")
        self.summary.setWordWrap(True); layout.addWidget(self.summary)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self.highlight)
        self.list.itemDoubleClicked.connect(self.locate)
        self.list.setToolTip("Select to highlight; double-click to locate in the active native view")
        layout.addWidget(self.list, 1)
        self.selection_summary = QLabel("0 selected · 0.000 mL")
        layout.addWidget(self.selection_summary)
        self.destination = QComboBox()
        self.destination.setAccessibleName("Destination segment")
        self.destination.setPlaceholderText("No eligible destination")
        form = QFormLayout()
        form.addRow("Destination segment", self.destination)
        layout.addLayout(form)
        self.existing_button = QPushButton("Move selected to existing segment")
        self.existing_button.setEnabled(False)
        self.refresh_button = QPushButton("Refresh elements")
        self.move_button = QPushButton("Move selected to new segment…")
        self.delete_button = QPushButton("Delete selected elements")
        for button, icon, callback in ((self.refresh_button, "reset", self.refresh_elements),
                (self.existing_button, "segment", self.move_existing),
                (self.move_button, "segment", self.move), (self.delete_button, "clear", self.delete)):
            set_button_icon(button, icon); button.clicked.connect(callback); layout.addWidget(button)
        self.status = QLabel(); self.status.setWordWrap(True); layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject); layout.addWidget(buttons)
        self.finished.connect(self.clear_highlight)

    def clear_highlight(self):
        self.presenter.service.set_highlight()
        self.presenter.tools.changed(preview=True)

    def selected_values(self):
        return tuple(item.data(Qt.ItemDataRole.UserRole) for item in self.list.selectedItems())

    def locate(self, item):
        try:
            self.presenter.tools.locate_element(self.presenter.window.controller.active_cell_id(), self.snapshot,
                                                item.data(Qt.ItemDataRole.UserRole))
        except (ValueError, KeyError) as error:
            self.status.setText(str(error))

    def refresh_elements(self):
        self.snapshot = None
        previous_destination = self.destination.currentData()
        self.destination.clear()
        self.presenter.service.set_highlight()
        self.list.blockSignals(True); self.list.clear(); self.list.blockSignals(False)
        try:
            self.snapshot = run_import_task(self, "Finding connected regions…", self.presenter.service.calculate_elements, title="Elements")
            _, label = self.presenter.service.label()
            self.summary.setText(f"{label.name}: {len(self.snapshot.elements)} elements · "
                                 f"{sum(e.volume_ml for e in self.snapshot.elements):.3f} mL\nSix-connected regions; select one or more to highlight.")
            for rank, element in enumerate(self.snapshot.elements, 1):
                item = QListWidgetItem(f"{rank}.  {element.volume_ml:.3f} mL  ·  {element.voxels:,} voxels")
                item.setData(Qt.ItemDataRole.UserRole, element.value)
                item.setData(Qt.ItemDataRole.UserRole + 1, element.volume_ml)
                self.list.addItem(item)
            self.status.clear()
            cell = self.presenter.window.controller.active_cell_id()
            for other in self.presenter.tools.element_destinations(cell):
                swatch = QPixmap(14, 14)
                swatch.fill(QColor(*other.color))
                identity = (self.snapshot.identity[0], other.label_id)
                self.destination.addItem(QIcon(swatch), f"{other.name} ({other.value})", identity)
                if identity == previous_destination:
                    self.destination.setCurrentIndex(self.destination.count() - 1)
            if self.destination.count() and self.destination.currentIndex() < 0:
                self.destination.setCurrentIndex(0)
        except (ValueError, KeyError, RuntimeError, MemoryError) as error:
            self.status.setText(str(error))
        self.highlight()

    def highlight(self):
        values = self.selected_values()
        volume = sum(row.data(Qt.ItemDataRole.UserRole + 1) for row in self.list.selectedItems())
        self.selection_summary.setText(f"{len(values)} selected · {volume:.3f} mL")
        self.existing_button.setEnabled(False)
        try:
            self.presenter.service.set_highlight(self.snapshot, values)
            self.presenter.tools.changed(preview=True)
            self.presenter.tools.element_destinations(self.presenter.window.controller.active_cell_id())
            self.move_button.setEnabled(bool(values))
            self.delete_button.setEnabled(bool(values))
            self.existing_button.setEnabled(bool(values) and self.destination.currentData() is not None)
        except (ValueError, KeyError, MemoryError) as error:
            self.move_button.setEnabled(False); self.delete_button.setEnabled(False)
            self.status.setText(str(error))

    def apply(self, name=None, *, destination=None):
        try:
            cell = self.presenter.window.controller.active_cell_id()
            self.presenter.tools.change_elements(cell, self.snapshot, self.selected_values(), name,
                                                 destination=destination)
            self.refresh_elements()
        except (ValueError, KeyError, MemoryError) as error:
            self.status.setText(str(error))

    def move_existing(self):
        destination = self.destination.currentData()
        if destination is not None:
            self.apply(destination=destination)

    def move(self):
        name, ok = QInputDialog.getText(self, "Move Elements", "New segment name", text="Selected elements")
        if ok:
            self.apply(name)

    def delete(self):
        if QMessageBox.question(self, "Delete Elements", "Delete the selected elements? This can be undone.") == QMessageBox.StandardButton.Yes:
            self.apply()
