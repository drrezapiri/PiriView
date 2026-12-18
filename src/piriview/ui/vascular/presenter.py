"""Manual vessel-path palette and Ctrl gestures on the shared physical Viewer."""
from dataclasses import replace
from math import hypot
import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QColor, QPen, QFontMetricsF
from shiboken6 import isValid
from PySide6.QtWidgets import (QInputDialog, QLabel, QListWidgetItem,
                               QMessageBox, QToolButton, QVBoxLayout, QComboBox, QWidget, QHBoxLayout, QSlider, QDoubleSpinBox)
from piriview.app.vascular import path_plane
from .section import FlowRow
from .palette_widgets import FiveRowList, PaletteContent, VisibilityList
from piriview.ui.icons import set_button_icon, symbol_icon
from piriview.vascular.projection import projected_geometry
from piriview.vascular.models import VesselPath
from piriview.vascular.interpolation import INTERPOLATING_METHOD


class PathList(VisibilityList):
    """Compatibility name for the shared VASC visibility-list interaction."""


class VascularPresenter(QObject):
    def __init__(self, context, parent):
        super().__init__(parent)
        if context.controller is None:
            raise ValueError('Workspace requires the shared Viewer connection')
        self.context = context
        self.controller = context.controller
        self.service = self.controller.vascular
        self.active = False
        self.drag = None
        self.deformation = None
        self.drag_surface = None
        self.hover_point = None
        self._cpr_controls_cache = {}
        self._pressed = False
        self._case_id = self.service.annotations.case_id
        self._cache = {}
        self._visible = {}
        self.panel = PaletteContent('Vascular', parent)
        self.setParent(self.panel)
        self.panel.setAccessibleName('Vascular workspace tools')
        layout = QVBoxLayout(self.panel)
        layout.setSpacing(3);layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.state_label = QLabel()
        self.state_label.setAccessibleName('Vessel paths save state')
        layout.addWidget(self.state_label)
        from .section import ToolSection
        outer_layout=layout
        self.generation_section=ToolSection('Pathline Generation',outer_layout,False)
        self.manual_section=ToolSection('Manual',self.generation_section.content,False)
        layout=self.manual_section.content
        self.manual_section.toggle.setToolTip('Manual physical paths, not validated anatomical centerlines. Only the portion within half a slice step is displayed.')
        row = FlowRow(layout)
        self.new_button = self.button('New Path', 'add', self.new, row)
        self.new_button.setToolTip('New Path: select a regular source image with Slab Off')
        self.draw_button = self.button('Draw Path', 'edit', None, row, True)
        self.finish_button = self.button('Finish Path', 'check', self.finish, row)
        self.cancel_button = self.button('Cancel drawing', 'close', self.cancel, row)
        self.path_section=ToolSection('Pathlines',outer_layout,False)
        layout=self.path_section.content
        self.paths = PathList()
        self.paths.setAccessibleName('Vessel Paths')
        self.paths.setMinimumWidth(0)
        layout.addWidget(self.paths)
        actions = FlowRow(layout)
        self.edit_button = self.button('Edit selected path', 'select', None, actions, True)
        self.insert_button = self.button('Insert After Selected Point', 'add', None, actions, True)
        self.delete_point_button = self.button('Delete selected point', 'remove', self.delete_point, actions)
        self.rename_button = self.button('Rename path', 'text', self.rename, actions)
        self.delete_button = self.button('Delete path', 'clear', self.delete, actions)
        self.smooth_button = self.button('Smooth Path — interpolate through control points; explicitly converts legacy smoothing', 'curve', self.smooth, actions)
        self.original_button = self.button('Original polyline', 'path', self.original, actions)
        self.undo_button = self.button('Undo vascular change', 'undo', lambda: self.run(self.service.undo), actions)
        self.redo_button = self.button('Redo vascular change', 'redo', lambda: self.run(self.service.redo), actions)
        self.edit_mode = QComboBox()
        self.edit_mode.setAccessibleName('Path Editing')
        self.edit_mode.addItems(('Precise','Flexible'))
        self.edit_mode.setToolTip('Ctrl+Drag: move one anchor or deform neighboring anchors along physical path arc')
        layout.addWidget(QLabel('Path Editing'))
        layout.addWidget(self.edit_mode)
        self.radius_box = QWidget()
        radius_layout = QVBoxLayout(self.radius_box);radius_layout.setContentsMargins(0,0,0,0);radius_layout.setSpacing(3)
        self.radius_mode = QComboBox();self.radius_mode.addItems(('Automatic','Manual'))
        self.radius_mode.setAccessibleName('Influence Radius')
        self.radius_mode.setToolTip('Automatic reaches approximately three neighbors per side; Manual uses path arc millimeters')
        radius_layout.addWidget(QLabel('Influence Radius'))
        radius_layout.addWidget(self.radius_mode)
        self.radius_manual = QWidget();row = QHBoxLayout(self.radius_manual);row.setContentsMargins(0,0,0,0)
        self.radius_slider = QSlider(Qt.Orientation.Horizontal);self.radius_slider.setRange(0,1000)
        self.radius_slider.setAccessibleName('Influence radius slider')
        self.radius_entry = QDoubleSpinBox();self.radius_entry.setDecimals(3);self.radius_entry.setRange(.001,1e6)
        self.radius_entry.setSuffix(' mm');self.radius_entry.setValue(10.)
        self.radius_entry.setAccessibleName('Influence radius millimeters')
        row.addWidget(self.radius_slider,1);row.addWidget(self.radius_entry)
        radius_layout.addWidget(self.radius_manual);layout.addWidget(self.radius_box)
        self.edit_mode.currentIndexChanged.connect(self.editing_options_changed)
        self.radius_mode.currentIndexChanged.connect(self.editing_options_changed)
        self.radius_entry.valueChanged.connect(self.radius_changed)
        self.radius_slider.valueChanged.connect(self.radius_slide)
        self.points_toggle = QToolButton()
        self.points_toggle.setText('Control points (0)')
        self.points_toggle.setAccessibleName('Show numbered control points')
        self.points_toggle.setToolTip('Expand to select a point in path order, on any slice')
        self.points_toggle.setCheckable(True)
        self.points_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_button_icon(self.points_toggle, 'right')
        layout.addWidget(self.points_toggle)
        self.points = FiveRowList()
        self.points.setAccessibleName('Ordered control points')
        self.points.setMinimumWidth(0)
        self.points.hide()
        layout.addWidget(self.points)
        self.points_toggle.toggled.connect(self.expand_points)
        self.points.currentRowChanged.connect(self.selected_point)
        self.points.itemClicked.connect(self.point_clicked)
        from .tracking_presenter import TrackingPresenter
        self.tracking = TrackingPresenter(self, self.generation_section.content)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.hide();outer_layout.addWidget(self.notice)
        from .cpr_presenter import CprPresenter
        self.views_section=ToolSection('Views',outer_layout,False)
        self.cpr=CprPresenter(self,self.views_section.content)
        from .measurements import VascularMeasurements
        self.measurements=VascularMeasurements(self,outer_layout)
        from .section import ToolAccordion
        self.accordion=ToolAccordion(self.panel,(self.generation_section,self.path_section,
                                               self.views_section,self.measurements.section))
        self.draw_button.toggled.connect(self.arm)
        self.edit_button.toggled.connect(self.arm)
        self.insert_button.toggled.connect(self.arm)
        self.paths.currentItemChanged.connect(self.selected)
        self.paths.itemChanged.connect(self.visibility)
        self.paths.itemDoubleClicked.connect(lambda _: self.rename())
        self.refresh()
        self.controller.subscribe(self.on_event)
        for viewport in context.viewports:
            viewport.installEventFilter(self)
            viewport.image_label.set_annotation_layer('vascular',
                lambda painter, canvas, view=viewport: self.paint(painter, canvas, view.cell_id))
        controller, listener, views = self.controller, self.on_event, context.viewports
        def cleanup():
            controller.unsubscribe(listener)
            for view in views:
                if isValid(view.image_label):
                    view.image_label.set_annotation_layer('vascular', None)
        self.destroyed.connect(cleanup)

    @staticmethod
    def button(text, icon, callback, layout, checkable=False):
        button = QToolButton()
        button.setText(text); button.setCheckable(checkable)
        button.setFixedSize(32, 32)
        set_button_icon(button, icon, icon_only=True)
        if callback is not None:
            button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def arm(self, checked):
        if checked and hasattr(self, 'tracking'):
            self.tracking.cancel_session()
        if checked and self.context.activate_annotation_tool is not None:
            self.context.activate_annotation_tool()
        if self.sender() is self.insert_button and checked:
            self.edit_button.setChecked(True)
        if self.sender() is self.edit_button and not checked:
            self.insert_button.setChecked(False)
        self.update_hint()
        for view in self.context.viewports:
            view.image_label.update()

    def update_hint(self):
        index = self.service.selected_point
        self.insert_button.setToolTip(f'Insert after Point {index+1}: Ctrl+click the new location' if index is not None
                                     else 'Select a numbered control point to insert after')
        self.draw_button.setToolTip('Ctrl+click adds points to the new path')
        self.edit_button.setToolTip('Ctrl+click selects a point; Ctrl+drag moves it '+self.edit_mode.currentText().lower())

    def editing_options_changed(self):
        self.end_drag(cancel=True)
        self.hover_point = None
        self.refresh()  # Presentation only: never notify or create an annotation edit.

    def radius_bounds(self):
        from piriview.vascular.deformation import radius_limits
        path = self.deformation.path if self.drag else self.service.get()
        return radius_limits(path) if path else (.001,100.)

    def radius_slide(self, value):
        low,high = self.radius_bounds()
        self.radius_entry.setValue(low+(high-low)*value/1000)

    def radius_changed(self):
        self.hover_point = None
        self.sync_editing_controls()
        for view in self.context.viewports:view.image_label.update()

    def sync_editing_controls(self):
        flexible = self.edit_mode.currentText() == 'Flexible'
        self.radius_box.setVisible(flexible)
        self.radius_manual.setVisible(self.radius_mode.currentText() == 'Manual')
        low,high = self.radius_bounds()
        self.radius_slider.blockSignals(True)
        self.radius_slider.setValue(round(np.clip((self.radius_entry.value()-low)/max(high-low,1e-9),0,1)*1000))
        self.radius_slider.blockSignals(False)
        self.radius_slider.setToolTip(f'Physical path arc: {low:.3f}–{high:.3f} mm; numeric entry supports larger radii')
        for control in (self.edit_mode,self.radius_mode,self.radius_manual):control.setEnabled(self.drag is None)

    def deformation_for(self, path, index, *, refine=False, arc_mm=None):
        from piriview.vascular.deformation import Deformation
        return Deformation.begin(path,index,self.edit_mode.currentText() == 'Flexible',
            self.radius_entry.value() if self.radius_mode.currentText() == 'Manual' else None,
            refine=refine,arc_mm=arc_mm)

    def expand_points(self, expanded):
        self.points.setVisible(expanded)
        self.points_toggle.setIcon(symbol_icon('down' if expanded else 'right'))

    def selected_point(self, index):
        if index < 0:
            return
        self.service.select_point(index)
        if self.edit_button.isEnabled():
            self.edit_button.setChecked(True)
        path=self.service.get();cell=self.controller.active_cell_id()
        from piriview.vascular.models import PathSource
        data=self.controller.imaging.loaded_dataset(path.source.image_id) if path else None
        compatible = (path is not None and data is not None and data.mpr_geometry is not None
                      and PathSource.from_dataset(data) == path.source)
        navigated = compatible and self.controller.navigate_to_patient_point(cell,path.source.image_id,path.points[index])
        saved = self.service.orthogonal()
        synchronized = False
        self.notice.clear()
        if compatible and saved is not None and saved.path_id == path.path_id and saved.source_id == path.source.image_id:
            from piriview.vascular.point_navigation import control_point_arc_mm
            try:
                position = control_point_arc_mm(path, index)
                self.cpr.move_saved(saved.view_id, position)
                synchronized = True
            except ValueError as error:
                self.notice.setText(str(error))
        if not navigated and not synchronized and not self.notice.text():
            self.notice.setText('No compatible active original image or selected orthogonal view.')
        self.notice.setVisible(bool(self.notice.text()))
        self.refresh()

    def point_clicked(self,item):
        # Also re-coordinate an already selected row after orthogonal/image scrolling.
        # Position updates are idempotent, including currentRowChanged + itemClicked.
        self.selected_point(self.points.row(item))

    def run(self, action):
        try:
            if not self.controller.annotations_editable():
                raise ValueError('This case is open for inspection; editing is unavailable')
            action()
            self.notice.clear()
            self.notice.hide()
            self.changed()
            return True
        except (ValueError, KeyError, IndexError) as error:
            self.notice.setText(str(error))
            self.notice.show()
            return False

    def changed(self):
        self.controller.notify_vascular_changed()

    def new(self):
        self.tracking.cancel_session()
        def create():
            plane = path_plane(self.controller, self.controller.active_cell_id())
            if plane is None:
                raise ValueError('Select a regular source image with Slab Off; fusion/mask-only views are not supported')
            self.service.new(plane.source)
            self.edit_button.setChecked(False)
            self.draw_button.setChecked(True)
        self.run(create)

    def finish(self):
        if self.run(lambda: self.service.finish(self.controller.current_user)):
            self.draw_button.setChecked(False)
            self.edit_button.setChecked(True)
            self.refresh()

    def cancel(self):
        self.service.cancel()
        self.draw_button.setChecked(False)
        self.changed()

    def selected(self, item, previous):
        if item is not None:
            self.service.select(item.data(Qt.ItemDataRole.UserRole))
            self.edit_button.setChecked(False)
            self.insert_button.setChecked(False)
            self.refresh()

    def visibility(self, item):
        identity = item.data(Qt.ItemDataRole.UserRole)
        path = self.service.get(identity)
        if path is not None:
            self.run(lambda: self.service.put(replace(path, visible=item.checkState() == Qt.CheckState.Checked)))

    def rename(self):
        path = self.service.get()
        if path is None:
            return
        name, ok = QInputDialog.getText(self.panel, 'Rename vessel path', 'Name:', text=path.name)
        if ok:
            self.run(lambda: self.service.update(name=name.strip()))

    def delete(self):
        if self.service.get() is not None and QMessageBox.question(self.panel, 'Delete vessel path',
                f'Delete this path, {sum(o.path_id==self.service.selected_id for o in self.service.annotations.orthogonals)} saved orthogonal views, '
                f'{sum(v.path_id==self.service.selected_id for v in self.service.annotations.views)} cell assignments and '
                f'{sum(a.association is not None and a.association.namespace=="vascular" and a.association.owner_id==self.service.selected_id for a in self.measurements.owner.records())} vascular measurements? Undo restores all dependencies.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.run(self.service.delete)

    def delete_point(self):
        self.run(self.service.delete_point)

    def smooth(self):
        self.run(self.service.smooth)

    def original(self):
        self.run(lambda: self.service.update(smooth=False))

    def refresh(self):
        if hasattr(self, "tracking"):
            self.tracking.validate_context()
            self.tracking.refresh()
        if self.drag is not None and not self.drag_valid():
            self.end_drag(cancel=True);return
        s = self.service
        if s.annotations.case_id != self._case_id:
            self._case_id = s.annotations.case_id
            self.drag = self.deformation = self.drag_surface = None
            self.hover_point = None
            self.edit_button.setChecked(False); self.draw_button.setChecked(False)
            self.insert_button.setChecked(False)
            self._cache.clear()
        plane = path_plane(self.controller, self.controller.active_cell_id())
        source = plane.source if plane is not None else None
        if source is None:
            definition=self.service.view(self.controller.active_cell_id())
            reference=self.service.get() or (self.service.get(definition.path_id) if definition else None)
            if reference is not None:source=reference.source
        signature = (tuple((p.path_id, p.name, p.visible, p.smooth, bool(p.smooth_support), self.cpr.diameters.review_text(p)) for p in s.annotations.paths), source, s.selected_id)
        if signature != getattr(self, '_list_signature', None):
            self._list_signature = signature
            self.paths.blockSignals(True); self.paths.clear()
            for path in s.annotations.paths:
                if source is None or path.source != source:
                    continue
                review = self.cpr.diameters.review_text(path)
                item = QListWidgetItem(path.name + (' · '+review if review else ''), self.paths)
                item.setData(Qt.ItemDataRole.UserRole, path.path_id)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if path.visible else Qt.CheckState.Unchecked)
                item.setToolTip('Manual vessel path' + (' · Stable local smooth editing' if path.smooth_support else ' · Legacy Chaikin smoothing' if path.smooth and path.smoothing_method == 'chaikin-v1' else ' · Interpolating smoothing' if path.smooth else ' · Original polyline'))
                if path.path_id == s.selected_id:
                    self.paths.setCurrentItem(item)
            self.paths.blockSignals(False)
        selected = s.get()
        relevant = bool(selected and source == selected.source and s.draft is None)
        editable = bool(relevant and selected.visible)
        allowed = self.controller.annotations_editable()
        self.new_button.setEnabled(plane is not None and s.draft is None and allowed)
        self.draw_button.setEnabled(s.draft is not None and allowed)
        self.finish_button.setEnabled(s.draft is not None and len(s.draft[3]) >= 2 and allowed)
        self.cancel_button.setEnabled(s.draft is not None)
        for button in (self.edit_button, self.insert_button, self.delete_point_button, self.rename_button,
                       self.delete_button, self.smooth_button, self.original_button):
            button.setEnabled(relevant and allowed)
        if not editable:
            self.edit_button.setChecked(False)
        self.edit_button.setEnabled(editable and allowed)
        point_count = len(selected.points) if selected is not None else 0
        point_signature = (s.selected_id, point_count)
        self.points.blockSignals(True)
        if point_signature != getattr(self, '_point_signature', None):
            self._point_signature = point_signature
            self.points.clear()
            self.points.addItems([f'Point {index + 1}' for index in range(point_count)])
        self.points.setCurrentRow(s.selected_point if s.selected_point is not None else -1)
        self.points.blockSignals(False)
        self.points_toggle.setText(f'Control points ({point_count})')
        self.points_toggle.setEnabled(point_count > 0)
        self.insert_button.setEnabled(editable and allowed and s.selected_point is not None)
        if not self.insert_button.isEnabled():
            self.insert_button.setChecked(False)
        self.update_hint()
        self.sync_editing_controls()
        self.delete_point_button.setEnabled(editable and allowed and s.selected_point is not None)
        self.original_button.setEnabled(relevant and allowed and selected.smooth)
        self.smooth_button.setEnabled(relevant and allowed and (not selected.smooth or selected.smoothing_method != INTERPOLATING_METHOD or selected.smooth_support is not None))
        self.undo_button.setEnabled(s.can_undo and allowed and s.draft is None)
        self.redo_button.setEnabled(s.can_redo and allowed and s.draft is None)
        label = 'Drawing — ' + str(len(s.draft[3])) + ' points · Unsaved' if s.draft else 'Unsaved vascular changes' if s.dirty else 'Vessel paths saved'
        if not s.annotations.paths and not s.draft:
            label = 'No vessel paths — Unsaved changes' if s.dirty else 'No vessel paths'
        self.state_label.setText(label)
        self.state_label.setStyleSheet('color: #d97706; font-weight: 600;' if s.dirty else '')
        self.rebuild()
        self.cpr.refresh()
        self.measurements.refresh()

    def on_event(self, event):
        removed = (event.payload or {}).get('removed_series', ())
        if self.tracking.session and self.tracking.session.source.image_id in removed:
            self.tracking.cancel_session()
        if event.topic=='annotation_tool_activated' and (event.payload or {}).get('owner')=='segmentation':
            self.end_drag(cancel=True)
            self.tracking.cancel_session()
            if self.service.draft is not None:self.service.cancel()
            for button in (self.draw_button,self.edit_button,self.insert_button):
                button.blockSignals(True);button.setChecked(False);button.blockSignals(False)
            self.refresh()
            return
        if event.topic in ('project_loaded', 'workspace_restored') or event.topic == 'workspace_imported' and (event.payload or {}).get('replaced'):
            self.tracking.cancel_session()
        if event.topic=='project_loaded' or event.topic=='workspace_imported' and (event.payload or {}).get('replaced'):
            self.end_drag(cancel=True)
        if event.topic=='project_loaded' or event.topic=='workspace_imported' and (event.payload or {}).get('replaced'):
            self.measurements.case_replaced()
            self.cpr.reset()
        if event.topic == 'project_loaded' or event.topic == 'workspace_imported' and (event.payload or {}).get('replaced'):
            self.drag = self.deformation = self.drag_surface = None
            self.hover_point = None
            self.edit_button.setChecked(False)
            self.draw_button.setChecked(False)
            self.insert_button.setChecked(False)
        if event.topic in ('preferences_changed','derived_view_changed','measurements_changed','vascular_changed', 'navigation_changed', 'crosshair_changed', 'series_assigned', 'slab_changed',
                           'active_cell_changed', 'visible_cells_changed', 'project_loaded', 'workspace_imported',
                           'workspace_restored', 'datasets_changed', 'view_transform_changed','segments_changed','coordinate_links_changed','fusion_changed'):
            if self.drag is not None:
                if not self.drag_valid():self.end_drag(cancel=True)
            self.refresh()

    def rebuild(self):
        for view in self.context.viewports:
            plane = path_plane(self.controller, view.cell_id)
            if plane is None:
                self._visible[view.cell_id] = ()
                continue
            stamp, cache = self._cache.get(view.cell_id, (None, {}))
            if stamp != plane.stamp:
                cache = {}
            visible = []
            rows = [(p.path_id, p, p.source, p.points, p.visible) for p in self.service.annotations.paths]
            if self.service.draft:
                identity, _, source, points = self.service.draft
                rows.append((identity, self.service.draft, source, points, True))
            for identity, record, source, points, shown in rows:
                if not shown or source != plane.source:
                    continue
                old = cache.get(identity)
                if old is None or old[0] is not record:
                    curve = record.curve if isinstance(record, VesselPath) else points
                    segments, handles = projected_geometry(points, curve, plane)
                    old = (record, segments, handles)
                    cache[identity] = old
                visible.append((identity, old[1], old[2]))
            self._cache[view.cell_id] = (plane.stamp, {identity: cache[identity] for identity, _, _ in visible})
            self._visible[view.cell_id] = tuple(visible)
            view.image_label.update()

    def point_labels(self, cell_id):
        """Only selected completed-path handles legitimately inside the slice band."""
        return tuple((index, f'P{index+1}', pixel, index == self.service.selected_point)
                     for identity, _, handles in self._visible.get(cell_id, ())
                     if identity == self.service.selected_id for index, pixel in handles)

    def paint(self, painter, canvas, cell_id):
        if not self.active:
            return
        painter.save()
        ordered = sorted(self._visible.get(cell_id, ()), key=lambda item: item[0] == self.service.selected_id)
        for identity, segments, handles in ordered:
            selected = identity == self.service.selected_id or self.service.draft and identity == self.service.draft[0]
            color = QColor('#ffcf40' if selected else '#72bdcf')
            lines = [(canvas.image_to_widget(*a), canvas.image_to_widget(*b)) for a, b in segments]
            for ink, width in ((QColor(0, 0, 0, 190), 5.8 if selected else 4.2),
                               (color, 3.8 if selected else 2.3)):
                pen = QPen(ink, width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                for a, b in lines:
                    painter.drawLine(a, b)
            painter.setPen(QPen(QColor('#151515'), 1.5))
            for index, pixel in handles:
                p = canvas.image_to_widget(*pixel)
                chosen = selected and index == self.service.selected_point
                painter.setBrush(QColor('#ffffff') if chosen else color)
                painter.drawEllipse(p, 5 if selected else 4.5, 5 if selected else 4.5)
                if chosen:
                    painter.setPen(QPen(color, 2.))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawEllipse(p, 8, 8)
                    painter.setPen(QPen(QColor('#151515'), 1.5))
        # Logical device pixels keep markers/text independent of medical image zoom.
        # Qt font metrics and the canvas device pixel ratio handle high-DPI output.
        font = canvas.font()
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        for _, text, pixel, chosen in self.point_labels(cell_id):
            p = canvas.image_to_widget(*pixel)
            box = metrics.boundingRect(text).adjusted(-3, -2, 3, 2)
            box.moveTopLeft(p + QPointF(9, -box.height()-3))
            box.moveLeft(max(0., min(box.left(), canvas.width()-box.width())))
            box.moveTop(max(0., min(box.top(), canvas.height()-box.height())))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 210))
            painter.drawRoundedRect(box, 2, 2)
            painter.setPen(QColor('#ffffff') if chosen else QColor('#ffcf40'))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()
        self.tracking.paint(painter, canvas, cell_id)

    def hit_point(self, view, local):
        hits=[]
        for identity, _, handles in self._visible.get(view.cell_id, ()):
            if identity != self.service.selected_id:
                continue
            for index, pixel in handles:
                p = view.image_label.image_to_widget(*pixel)
                distance=hypot(p.x()-local.x(), p.y()-local.y())
                if distance <= 9:hits.append((distance,index))
        if not hits:return None
        closest=min(hits)
        # Refinement can put two handles inside one device-pixel hit halo.
        # Preserve the selected anchor across pointer rounding, otherwise take
        # the nearest handle rather than the first one in path order.
        return next((i for d,i in hits if i==self.service.selected_point and d<=closest[0]+1.),closest[1])

    def insert(self, plane, pixel):
        item = self.service.get()
        if item is None or item.source != plane.source or not item.visible:
            raise ValueError('Insert on the original source image with a visible selected path')
        physical = plane.point(*pixel)
        if physical is None:
            raise ValueError('Place a point inside the source volume')
        self.service.insert(self.service.selected_point, physical)

    def curve_handle(self, view, local, plane=None, surface=None):
        """Screen hit testing delegates physical ordering/ambiguity to geometry."""
        from piriview.vascular.refinement import curve_arcs,curve_hit
        from piriview.vascular.projection import clipped_segments
        definition=self.service.view(view.cell_id) if surface else None
        path=self.service.get(definition.path_id) if definition else self.service.get()
        if (path is None or not path.smooth or not path.visible or
                plane is not None and path.source != plane.source):return None
        canvas=view.image_label;curve=path.curve;arcs=curve_arcs(curve)
        segments=[]
        if plane is not None:
            for i,a,b,lo,hi in clipped_segments(curve,plane):
                a=canvas.image_to_widget(*plane.pixel(a));b=canvas.image_to_widget(*plane.pixel(b))
                segments.append((i,(a.x(),a.y()),(b.x(),b.y()),
                    arcs[i]+lo*(arcs[i+1]-arcs[i]),arcs[i]+hi*(arcs[i+1]-arcs[i])))
        elif surface is not None:
            # This projection only finds a candidate. start_drag performs the
            # strict immutable-sheet inverse before opening any transaction.
            pixels=[canvas.image_to_widget(*surface.pixel(surface.inverse(p,s,False))) for p,s in zip(curve,arcs)]
            segments=[(i,(a.x(),a.y()),(b.x(),b.y()),arcs[i],arcs[i+1])
                      for i,(a,b) in enumerate(zip(pixels,pixels[1:]))]
        return curve_hit(segments,(local.x(),local.y()))

    def cpr_controls(self, cell):
        view = self.service.view(cell);cached = self.cpr.results.get(cell)
        if (not self.active or not view or view.kind not in ('straightened','stretched') or
                not view.show_pathline or view.recalled_measurement_id or not cached or cached[1].preview):return ()
        if self.drag is None and cached[0] != self.cpr.wanted.get(cell):return ()
        path = self.service.get(view.path_id)
        if path is None or not path.visible:return ()
        from piriview.vascular.surface_measurements import PathSurfaceAdapter
        from piriview.vascular.point_navigation import control_point_arcs_mm
        signature = (cached[1],path)
        old = self._cpr_controls_cache.get(cell)
        if old is not None and old[0][0] is signature[0] and old[0][1] is path:return old[1]
        try:
            surface = self.drag_surface if self.drag and self.drag[0].cell_id == cell else PathSurfaceAdapter(cached[1],view,path.source)
            arcs = self.deformation.arcs if self.drag and self.deformation.path.path_id == path.path_id else control_point_arcs_mm(path)
            controls = []
            for i,(point,arc) in enumerate(zip(path.points,arcs)):
                try:
                    chart = surface.inverse(point,arc,strict=self.drag is None)
                    controls.append((i,surface.pixel(chart),True))
                except ValueError:
                    # Gray contextual marker permits an explicit concise refusal;
                    # it never establishes an invented physical edit location.
                    q = np.interp(arc,surface.surface.path_positions,surface.surface.stations)
                    x = np.interp(q,surface.surface.stations,(np.asarray(surface.surface.lower)+surface.surface.upper)/2)
                    controls.append((i,surface.pixel((q,x)),False))
            result = surface,tuple(controls)
            self._cpr_controls_cache[cell] = (signature,result)
            return result
        except ValueError:return ()

    def paint_cpr_paths(self, cell, painter, canvas):
        data = self.cpr_controls(cell)
        if not data:return
        surface,controls = data;path = self.service.get(self.service.view(cell).path_id)
        painter.save()
        if self.drag and self.deformation.path.path_id == path.path_id:
            # Overlay projection only; the physical preview stays authoritative.
            original = self.deformation.path
            old_curve = np.asarray(original.curve);new_curve = np.asarray(path.curve)
            arc = np.r_[0.,np.cumsum(np.linalg.norm(np.diff(old_curve,axis=0),axis=1))]
            indices = np.unique(np.linspace(0,len(new_curve)-1,min(384,len(new_curve)),dtype=int))
            pixels = [surface.pixel(surface.inverse(new_curve[i],arc[i],False)) for i in indices]
            painter.setPen(QPen(QColor('#ffcf40'),2.5))
            for a,b in zip(pixels,pixels[1:]):painter.drawLine(canvas.image_to_widget(*a),canvas.image_to_widget(*b))
        affected = self.deformation if self.drag and self.deformation.path.path_id == path.path_id else None
        if affected is None and self.hover_point and self.hover_point[0] == cell:
            affected = self.deformation_for(path,self.hover_point[1])
        if affected and self.edit_mode.currentText() == 'Flexible':
            s = surface.surface;center = affected.arcs[affected.index]
            arcs = np.linspace(max(0,center-affected.radius_mm),min(s.path_positions[-1],center+affected.radius_mm),80)
            qs = np.interp(arcs,s.path_positions,s.stations)
            xs = np.interp(qs,s.stations,(np.asarray(s.lower)+s.upper)/2)
            painter.setPen(QPen(QColor(255,207,64,140),9.))
            pixels = [surface.pixel((q,x)) for q,x in zip(qs,xs)]
            for a,b in zip(pixels,pixels[1:]):painter.drawLine(canvas.image_to_widget(*a),canvas.image_to_widget(*b))
        for index,pixel,eligible in controls:
            chosen = path.path_id == self.service.selected_id and index == self.service.selected_point
            painter.setPen(QPen(QColor('#151515'),1.5))
            painter.setBrush(QColor('#ffffff' if chosen else '#ffcf40' if eligible else '#888888'))
            p = canvas.image_to_widget(*pixel);painter.drawEllipse(p,5,5)
            if chosen:
                painter.setBrush(Qt.BrushStyle.NoBrush);painter.setPen(QPen(QColor('#ffcf40'),2.));painter.drawEllipse(p,8,8)
        painter.restore()

    def drag_valid(self):
        if not self.drag or not self.deformation:return False
        view,plane,_,_,_ = self.drag
        if (self.service.editing is None or not self.active or not self.controller.annotations_editable() or
                self.service.annotations.case_id != self.deformation.path.case_id or
                self.service.selected_id != self.deformation.path.path_id or
                not self.controller.navigation.is_cell_visible(view.cell_id)):return False
        if self.drag_surface:
            definition,catalog = self.drag_binding
            return self.service.view(view.cell_id) == definition and self.controller.imaging.catalog_revision == catalog
        now = path_plane(self.controller,view.cell_id)
        return now is not None and now.stamp == plane.stamp

    def end_drag(self, cancel=False):
        if self.drag is not None:
            view = self.drag[0]
            self.drag = self.deformation = self.drag_surface = None
            self.hover_point = None;self._pressed = False
            view.releaseMouse()
            self.service.end_edit(cancel)
            self.changed()

    def start_drag(self, view, plane, index, pixel, surface=None, arc_mm=None):
        if pixel is None:raise ValueError('Start the drag inside the displayed image surface')
        path = self.service.get()
        deformation = self.deformation_for(path,index,refine=True,arc_mm=arc_mm)
        index=deformation.index
        baseline=deformation.path
        if surface:
            self.drag_chart = surface.inverse(baseline.points[index],deformation.arcs[index])
            self.drag_binding = self.service.view(view.cell_id),self.controller.imaging.catalog_revision
        self.service.begin_edit()
        self.cpr.worker.discard_pending()
        self.deformation = deformation;self.drag_surface = surface
        self.drag = (view,plane,index,pixel,baseline.points[index])
        self.service.preview_deformation(deformation,(0.,0.,0.))
        self._pressed = True
        view.setFocus(Qt.FocusReason.MouseFocusReason);view.grabMouse()
        self.refresh()

    def eventFilter(self, view, event):
        if view not in self.context.viewports:return False
        if self.measurements.contour.event(view, event):return True
        kind = event.type()
        if self.drag is not None:
            if kind == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
                event.accept();return True
            if kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.end_drag(cancel=True);return True
            if kind in (QEvent.Type.Hide,QEvent.Type.FocusOut) and view is self.drag[0]:
                self.end_drag(cancel=True);return False
            if kind == QEvent.Type.Wheel:return True
            if kind == QEvent.Type.MouseMove:
                if not self.drag_valid():self.end_drag(cancel=True);return True
                v,plane,index,start,original = self.drag
                if view is not v:return True
                pixel = view.image_label.widget_to_image(event.position()-QPointF(view.image_label.pos()))
                if pixel is not None:
                    def preview():
                        if self.drag_surface:
                            delta = self.drag_surface.displacement(original,self.drag_chart,start,pixel)
                        else:delta = np.asarray(plane.geometry.patient_point(*pixel))-plane.geometry.patient_point(*start)
                        self.service.preview_deformation(self.deformation,delta)
                    self.run(preview)
                return True
            if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self.end_drag();return True
        if view.handle_display_rotation(event):return True
        if not self.active:return False
        locked=self.controller.segment_tools.physical_draft()
        if locked is not None and view.cell_id!=locked.target.cell_id and kind==QEvent.Type.MouseButtonPress:
            event.accept();return True
        if view._measurement_mode != 'none':return False
        if self.tracking.event(view, event):return True
        derived = view.cell_id in self.controller.derived_views
        if derived:
            data = self.cpr_controls(view.cell_id)
            if not data:return False
            surface,controls = data
            if kind == QEvent.Type.Leave:
                self.hover_point = None;view.image_label.update()
            if kind not in (QEvent.Type.MouseMove,QEvent.Type.MouseButtonPress):return False
            local = event.position()-QPointF(view.image_label.pos())
            hits = [(hypot((p:=view.image_label.image_to_widget(*pixel)).x()-local.x(),p.y()-local.y()),i,eligible)
                    for i,pixel,eligible in controls]
            hit = min(hits,default=(100.,None,False))
            if self.service.selected_id == self.service.view(view.cell_id).path_id:
                hit=next((h for h in hits if h[1]==self.service.selected_point and h[0]<=min(9.,hit[0]+1.)),hit)
            index = hit[1] if hit[0] <= 9 else None
            if kind == QEvent.Type.MouseMove:
                self.hover_point = (view.cell_id,index) if index is not None and hit[2] else None
                view.image_label.update();return False
            if event.button() != Qt.MouseButton.LeftButton or event.modifiers() != Qt.KeyboardModifier.ControlModifier:return False
            if index is not None and not hit[2]:
                self.notice.setText('Point has no unambiguous CPR surface mapping; edit it in an original CT view');self.notice.show();return True
            if not self.controller.annotations_editable():return True
            self.controller.select_cell(view.cell_id)
            definition = self.service.view(view.cell_id)
            arc=None
            if index is None:
                try:arc=self.curve_handle(view,local,surface=surface)
                except ValueError as error:
                    self.notice.setText(str(error));self.notice.show();return True
                if arc is None:return False
            if self.service.selected_id != definition.path_id:self.service.select(definition.path_id)
            self.run(lambda:self.start_drag(view,None,index,view.image_label.widget_to_image(local),surface,arc))
            return True
        if kind in (QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonDblClick) and event.button() == Qt.MouseButton.LeftButton:
            if view.segment_mode or view.segment_contour_mode:return False
            if event.modifiers() != Qt.KeyboardModifier.ControlModifier or not (self.draw_button.isChecked() or self.edit_button.isChecked()):return False
            view.setFocus(Qt.FocusReason.MouseFocusReason)
            self.controller.select_cell(view.cell_id)
            self._pressed = True
            local = event.position()-QPointF(view.image_label.pos())
            plane = path_plane(self.controller,view.cell_id);pixel = view.image_label.widget_to_image(local)
            if plane is None or pixel is None or not self.controller.annotations_editable():return True
            index = self.hit_point(view,local) if self.edit_button.isChecked() else None
            if index is not None and self.service.draft is None:
                self.run(lambda:self.start_drag(view,plane,index,pixel))
            elif self.insert_button.isChecked() and self.service.draft is None:self.run(lambda:self.insert(plane,pixel))
            elif self.edit_button.isChecked() and self.service.draft is None:
                def curve_edit():
                    arc=self.curve_handle(view,local,plane=plane)
                    if arc is not None:self.start_drag(view,plane,None,pixel,arc_mm=arc)
                self.run(curve_edit)
            elif self.draw_button.isChecked() and self.service.draft is not None:
                def add():
                    if plane.source != self.service.draft[2]:raise ValueError('Continue drawing on the original source image')
                    p = plane.point(*pixel)
                    if p is None:raise ValueError('Place a point inside the source volume')
                    self.service.add(p)
                self.run(add)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton and self._pressed:
            self._pressed = False;return True
        return False
