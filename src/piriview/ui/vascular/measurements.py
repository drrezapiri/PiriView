"""VASC controls over the window's existing measurement presenter and service."""
from dataclasses import replace
from functools import lru_cache
from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel, QListWidgetItem, QToolButton, QInputDialog, QFormLayout, QSizePolicy
from piriview.measurements.models import DistanceAnnotation, GraphicAnnotation
from piriview.measurements.roi import analytic_area, perimeter_mm
from piriview.ui.icons import set_button_icon
from piriview.ui.roi_options import RoiOptions
from piriview.vascular.measurements import belongs, needs_review, path_length
from piriview.vascular.reconstruction import plane_fov_mm
from .section import ToolSection, FlowRow
from .palette_widgets import VisibilityList


@lru_cache(maxsize=128)
def metric_text(item):
    surface=getattr(item,'surface',None)
    if surface:
        context=surface.representation.title()+' CPR'
        if surface.slab_mode!='thin':context+=f' · {surface.slab_mode.upper()} {surface.thickness_mm:g} mm · nominal center surface'
        if isinstance(item,DistanceAnnotation):return f'{item.length_mm:.2f} mm', f'CPR line length · {context}'
        return f'{analytic_area(item):.2f} mm²',f'CPR surface area · Perimeter {perimeter_mm(item):.2f} mm · {context}'
    if isinstance(item, DistanceAnnotation):return f'{item.length_mm:.2f} mm', 'Diameter line'
    if isinstance(item, GraphicAnnotation):return item.kind.title(), 'Graphic annotation'
    return f'{analytic_area(item):.2f} mm²', f'{item.kind.title()} ROI · Perimeter {perimeter_mm(item):.2f} mm'


class VascularMeasurements(QObject):
    def __init__(self, host, layout):
        super().__init__(host.panel)
        self.host, self.controller = host, host.controller
        self.owner = self.controller.measurements
        self.tools = self.controller.measurement_tools
        self.shared = host.context.measurement_ui() if host.context.measurement_ui else None
        self.pending_recall = self.pending_edit = None
        self.section = ToolSection('Measurements', layout, False)
        column = self.section.content
        row = FlowRow(column)
        self.buttons = {}
        for key, title, icon in (('distance','Diameter line','measure'),('polygon','Polygon ROI','polygon'),
                                ('freehand','Freehand ROI','freehand'),('magnetic','Magnetic ROI','magnetic'),
                                ('smart','Smart ROI','smart')):
            self.buttons[key] = self.button(title,icon,lambda checked=False,k=key:self.activate(k),row,True)
        from .segmentation_contour import SegmentationContour
        self.contour = SegmentationContour(self, FlowRow(column))
        self.guidance = ToolSection('Smart ROI Settings',column,False)
        self.guidance_mode = None
        self.options = RoiOptions(self.controller.user_preferences().roi_assistance)
        # Reuse shared fields, including Windows-friendly wrapping and ranges.
        self.options.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.options.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.guidance.content.addWidget(self.options)
        self.options.changed.connect(self.options_changed)
        self.options_reset = QToolButton();self.options_reset.setText('Restore ROI guidance defaults')
        set_button_icon(self.options_reset,'reset',icon_only=True)
        self.options.form.addRow(self.options_reset)
        self.options_reset.clicked.connect(self.reset_options)
        row = FlowRow(column)
        self.edit = self.button('Edit selected geometry','edit_contour',self.edit_selected,row)
        self.rename = self.button('Rename measurement','text',self.rename_selected,row)
        self.delete = self.button('Delete measurement','clear',self.delete_selected,row)
        self.undo = self.button('Undo annotation edit','undo',self.tools.undo,row)
        self.redo = self.button('Redo annotation edit','redo',self.tools.redo,row)
        self.current_plane = self.button('Return to Current path plane','undo',self.return_to_path,row)
        self.show_measurement = self.button('Show measurement in selected cell','fit',self.show_in_selected,row)
        self.list = VisibilityList();self.list.setMinimumWidth(0)
        self.list.setAccessibleName('Vascular Measurements list');column.addWidget(self.list)
        self.list.currentItemChanged.connect(self.selected)
        self.list.itemClicked.connect(self.reclick)
        self.list.itemChanged.connect(self.visibility)
        self.list.itemDoubleClicked.connect(lambda _:self.rename_selected())
        self.details = QLabel();self.details.setWordWrap(True);self.details.setTextFormat(Qt.TextFormat.PlainText)
        # Let native height-for-width size wrapped details, without allocating a
        # stretch cell between the list and the gesture's Apply/Cancel actions.
        self.details.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
        column.addWidget(self.details)
        if self.shared:self.shared.message_reported.connect(self.details.setText)
        self.assisted_row = FlowRow(column)
        self.close = self.button('Close Magnetic contour for review','polygon',lambda:self.shared.close_assisted(),self.assisted_row)
        self.apply = self.button('Apply reviewed ROI','check',lambda:self.shared.apply_assisted(),self.assisted_row)
        self.cancel = self.button('Cancel measurement gesture','close',self.tools.cancel,self.assisted_row)
        self.shortcuts=[]
        for key, callback in (('Ctrl+Z',self.tools.undo),('Ctrl+Shift+Z',self.tools.redo),
                              ('Delete',self.delete_selected),('F2',self.rename_selected),
                              ('Return',lambda:self.shared.finish_polygon() if self.shared else None),
                              ('Escape',lambda:self.shared.disarm() if self.shared else self.tools.cancel()),('Backspace',self.tools.remove_vertex)):
            shortcut=QShortcut(QKeySequence(key),self.section)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(callback);self.shortcuts.append(shortcut)
        column.addStretch()  # Keep spare palette height below all controls.

    @staticmethod
    def button(title, icon, action, row, checkable=False):
        button=QToolButton();button.setText(title);button.setCheckable(checkable)
        set_button_icon(button,icon,icon_only=True);button.clicked.connect(action);row.addWidget(button)
        return button

    def deactivate(self,force=False):
        self.contour.cancel()
        self.pending_edit=self.pending_recall=None
        if self.shared and (force or self.tools.owner_scope is not None and self.tools.owner_scope[0]=='vascular'):self.shared.disarm()

    def case_replaced(self):
        # After the shared shell restores ordinary presentation intentions, VASC
        # exits drawing in the newly installed case. No stale gesture is restored.
        case=self.host.service.annotations.case_id
        QTimer.singleShot(0,self,lambda:self.deactivate(force=self.host.active) if self.host.service.annotations.case_id==case else None)

    def current(self):
        row=self.list.currentItem()
        if row is None or row.data(Qt.ItemDataRole.UserRole) is None:return None
        item=self.owner.get(self.owner.selected_id);path=self.host.service.get()
        return item if item and item.annotation_id==row.data(Qt.ItemDataRole.UserRole) and path and belongs(item,path) else None

    def activate(self,kind):
        if self.shared is None:return
        if not self.buttons[kind].isChecked():
            self.shared.disarm();self.host.refresh();return
        self.host.draw_button.setChecked(False);self.host.edit_button.setChecked(False);self.host.insert_button.setChecked(False)
        if self.host.context.activate_annotation_tool:self.host.context.activate_annotation_tool()
        self.shared.tool_buttons[kind].setChecked(True)
        path=self.host.service.get()
        if path:self.tools.owner_scope=('vascular',path.case_id,path.path_id)
        self.shared.refresh()
        self.host.refresh()

    def selected(self, item, previous=None):
        record=self.owner.get(item.data(Qt.ItemDataRole.UserRole)) if item else None
        if record:
            self.tools.select(self.controller.active_cell_id(),record.annotation_id)
            self.recall(record)
        elif item is not None:
            # Automatic length is selection-only UI, never a shared record or edit.
            self.pending_edit=self.pending_recall=None
            self.tools.select(self.controller.active_cell_id(),None)

    def reclick(self, item):
        record=self.owner.get(item.data(Qt.ItemDataRole.UserRole))
        if record:self.recall(record)

    def target_view(self,item):
        surface=getattr(item,'surface',None)
        if surface:
            candidates=[v for v in self.host.service.annotations.views if v.kind==surface.representation
                and (v.path_id,v.source_id)==(item.association.owner_id,item.source_id)
                and self.controller.navigation.is_cell_visible(v.cell_id)]
            return next((v for v in candidates if v.cell_id==self.controller.active_cell_id()),next(iter(candidates),None))
        saved=self.host.service.orthogonal()
        if saved is None or (saved.path_id,saved.source_id)!=(item.association.owner_id,item.source_id):return None
        return next((v for v in self.host.service.annotations.views if v.orthogonal_id==saved.view_id
                     and self.controller.navigation.is_cell_visible(v.cell_id)),None)

    def recall(self,item):
        path=self.host.service.get(item.association.owner_id) if item.association else None
        if path is None or not belongs(item,path):raise ValueError('Measurement is not associated with this path/source')
        view=self.target_view(item)
        if view is None:
            self.pending_recall=item.annotation_id
            self.details.setText('Selected measurement: choose a matching Orthogonal View and Show in Selected Cell to recall its plane.')
            return
        self.pending_recall=None
        surface=getattr(item,'surface',None)
        if surface:
            changes=dict(recalled_measurement_id=item.annotation_id,rotation_deg=surface.rotation_deg,
                fov_mm=surface.fov_mm,slab=replace(view.slab,mode=surface.slab_mode,
                    thickness_mm=surface.thickness_mm if surface.slab_mode!='thin' else view.slab.thickness_mm))
            if any(getattr(view,k)!=v for k,v in changes.items()):self.host.cpr.change(view.cell_id,**changes)
            self.owner.select(item.annotation_id);self.tools.changed();return
        plane=item.view.plane if item.view and item.view.orientation=='plane' else item.plane
        changes={'recalled_measurement_id':item.annotation_id,'fov_mm':plane_fov_mm(plane)}
        if not needs_review(item,path):changes['position_mm']=item.association.position_mm
        if any(getattr(view,k)!=v for k,v in changes.items()):self.host.cpr.change(view.cell_id,**changes)
        self.owner.select(item.annotation_id)
        self.tools.changed()

    def show_in_selected(self):
        item=self.current()
        surface=getattr(item,'surface',None) if item else None
        cell=self.controller.active_cell_id()
        if not surface or cell is None or not self.controller.annotations_editable():return
        from piriview.vascular.views import VesselView
        from piriview.vascular.slab import SlabSettings
        view=VesselView(cell,surface.representation,item.association.owner_id,item.source_id,
            rotation_deg=surface.rotation_deg,fov_mm=surface.fov_mm,
            slab=SlabSettings(surface.slab_mode,surface.thickness_mm if surface.slab_mode!='thin' else None),
            recalled_measurement_id=item.annotation_id)
        self.host.service.assign_view(view);self.controller.notify_vascular_changed()
        self.pending_recall=None

    def complete_pending_recall(self):
        item=self.owner.get(self.pending_recall)
        if item:self.recall(item)

    def edit_selected(self):
        item=self.current()
        if item is None or not item.visible:return
        self.pending_edit=item.annotation_id
        self.recall(item);self.refresh()

    def rename_selected(self):
        item=self.current()
        if item is None or not self.controller.annotations_editable():return
        name,ok=QInputDialog.getText(self.section,'Rename measurement','Name:',text=item.name)
        if ok:
            try:self.owner.edit_text(item.annotation_id,name,item.note);self.tools.changed()
            except ValueError as error:self.details.setText(str(error))

    def delete_selected(self):
        item=self.current()
        if item and self.controller.annotations_editable():
            self.owner.delete(item.annotation_id);self.tools.changed()

    def visibility(self,row):
        item=self.owner.get(row.data(Qt.ItemDataRole.UserRole))
        if item and self.controller.annotations_editable():
            self.owner.put(replace(item,visible=row.checkState()==Qt.CheckState.Checked));self.tools.changed()

    def return_to_path(self):
        item=self.current();view=self.target_view(item) if item else None
        if view:self.host.cpr.change(view.cell_id,recalled_measurement_id=None)

    def options_changed(self):
        if self.shared:
            self.shared.options.set_value(self.options.value());self.shared.options_changed()
            # Preserve the shared error message if saving preferences failed.
            self.options.set_value(self.shared.options.value())

    def reset_options(self):
        if self.shared:
            self.shared.reset_options();self.options.set_value(self.shared.options.value())

    def refresh(self):
        path=self.host.service.get();allowed=self.controller.annotations_editable()
        length_path = path
        if path and self.host.drag and self.host.deformation:
            length_path = self.host.deformation.path
        try:length=path_length(length_path) if length_path else None
        except ValueError:length=None
        if self.tools.owner_scope is not None and self.tools.owner_scope[0]=='vascular' and (path is None or self.tools.owner_scope[1:]!=(path.case_id,path.path_id)):
            if self.shared:self.shared.disarm()
        records=tuple(a for a in self.owner.records() if path and belongs(a,path))
        before=self.list.verticalScrollBar().value();self.list.blockSignals(True)
        try:
            offset=1 if path else 0
            ids=([None] if path else [])+[a.annotation_id for a in records]
            if [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]!=ids:
                self.list.clear()
                if path:
                    row=QListWidgetItem()
                    row.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsSelectable)
                    self.list.addItem(row)
                for item in records:
                    row=QListWidgetItem();row.setData(Qt.ItemDataRole.UserRole,item.annotation_id)
                    row.setFlags(row.flags()|Qt.ItemFlag.ItemIsUserCheckable);self.list.addItem(row)
            if path:
                row=self.list.item(0)
                text=f'Path length · {length:.2f} mm' if length is not None else 'Path length · unavailable'
                if row.text()!=text:row.setText(text)
                row.setToolTip('Automatic current represented path length in physical millimeters. Not an independently saved measurement or validated anatomical centerline.')
            selected=0 if path else -1
            for index,item in enumerate(records):
                result,kind=metric_text(item);review=self.review(item,path)
                surface=getattr(item,'surface',None)
                text=f'{item.name} · {result} · '+(surface.representation.title()+' CPR' if surface else f'{item.association.position_mm:.1f} mm')+(' · Needs review' if review else '')
                row=self.list.item(index+offset)
                row.setFlags((row.flags() | Qt.ItemFlag.ItemIsUserCheckable) if allowed else (row.flags() & ~Qt.ItemFlag.ItemIsUserCheckable))
                if row.text()!=text:row.setText(text)
                state=Qt.CheckState.Checked if item.visible else Qt.CheckState.Unchecked
                if row.checkState()!=state or row.data(Qt.ItemDataRole.CheckStateRole) is None:row.setCheckState(state)
                row.setToolTip(f'{text}\n{kind}\nOriginal physical plane and geometry preserved')
                if item.annotation_id==self.owner.selected_id:selected=index+offset
            if self.list.currentRow()!=selected:self.list.setCurrentRow(selected)
            self.list.verticalScrollBar().setValue(before)
        finally:self.list.blockSignals(False)
        item=self.current();target=self.tools.target(self.controller.active_cell_id()) if self.shared else None
        definition=self.host.service.view(self.controller.active_cell_id())
        self.contour.button.setEnabled(bool(self.host.active and allowed and definition and definition.kind=='orthogonal' and target and target.editable and target.allow_create and target.surface is None))
        compatible=bool(target and path and target.association and target.association.owner_id==path.path_id)
        for key,button in self.buttons.items():
            button.setEnabled(bool(self.host.active and allowed and compatible and target.allow_create and key in target.supported_tools))
            button.blockSignals(True);button.setChecked(bool(self.shared and self.shared.mode==key));button.blockSignals(False)
        line_title='CPR line — length traced on nominal sampling surface' if target and target.surface else 'Diameter line'
        self.buttons['distance'].setToolTip(line_title);self.buttons['distance'].setAccessibleName(line_title)
        for button in (self.rename,self.delete):button.setEnabled(bool(item and allowed))
        self.edit.setEnabled(bool(item and item.visible and allowed and self.shared))
        self.show_measurement.setVisible(bool(item and getattr(item,'surface',None)))
        self.show_measurement.setEnabled(bool(item and allowed))
        self.current_plane.setEnabled(bool(item and self.target_view(item) and self.target_view(item).recalled_measurement_id and allowed))
        self.undo.setEnabled(allowed and self.owner.can_undo);self.redo.setEnabled(allowed and self.owner.can_redo)
        assisted=bool(self.shared and target and self.shared.mode in ('magnetic','smart') and self.shared.mode in target.supported_tools)
        self.assisted_row.setVisible(assisted);self.guidance.setVisible(assisted)
        if self.shared:
            mode=self.shared.mode if assisted else None
            if mode!=self.guidance_mode:
                self.guidance_mode=mode;self.guidance.toggle.setChecked(False)
                title='Smart ROI Settings' if mode=='smart' else 'Magnetic ROI Settings'
                self.guidance.toggle.setText(title);self.guidance.toggle.setAccessibleName(title)
            self.close.setEnabled(self.shared.close_roi_button.isEnabled());self.close.setVisible(self.shared.mode=='magnetic')
            self.apply.setEnabled(self.shared.apply_roi_button.isEnabled())
            self.cancel.setEnabled(self.owner.draft is not None)
            self.options.setEnabled(allowed and self.shared.options.isEnabled())
            if assisted:
                self.options.set_mode(self.shared.mode)
                self.options.set_value(self.shared.options.value())
        if self.pending_edit and item and item.annotation_id==self.pending_edit:
            view=self.target_view(item);edit_target=self.tools.target(view.cell_id) if view else None
            from piriview.measurements.service import _compatible_surface
            if edit_target and _compatible_surface(item,edit_target) and item.plane.coplanar(edit_target.plane):
                self.pending_edit=None
                self.controller.select_cell(view.cell_id)
                self.shared.restore_tool(item.kind if item.kind in ('magnetic','smart') else 'measure_select')
                self.tools.owner_scope=('vascular',path.case_id,path.path_id)
                self.shared.edit_contour_button.setChecked(item.kind in ('magnetic','smart'))
                self.shared.refresh()
        if self.owner.draft and assisted:
            draft=self.owner.draft
            self.details.setText(draft.invalid_reason or ('Review contour · Apply to keep' if draft.ready else 'Click anchors · Enter closes'))
        elif item:
            result,kind=metric_text(item)
            self.details.setText(f'{result} · {kind}'+('\nNeeds review · original surface/plane and geometry preserved' if self.review(item,path) else ''))
        else:self.details.setText('')
        if self.pending_recall and self.owner.get(self.pending_recall) is not None:
            self.details.setText('Use Show measurement in selected cell to recall the saved CPR surface.' if getattr(self.owner.get(self.pending_recall),'surface',None) else 'Select a matching Orthogonal View and Show in Selected Cell to recall the saved plane.')
        if self.shared and self.shared.mode not in ('none','measure_select') and (target is None or self.shared.mode not in target.supported_tools):
            self.details.setText('Active measurement tool unavailable in this view. CPR supports Line, Polygon and Freehand; Projected supports none.')

    def review(self,item,path):
        if needs_review(item,path):return True
        surface=getattr(item,'surface',None)
        view=self.target_view(item) if surface else None
        if surface and view is None:
            return any(v.kind in ('straightened','stretched','projected') and (v.path_id,v.source_id)==(item.association.owner_id,item.source_id)
                       for v in self.host.service.annotations.views)
        if view and view.recalled_measurement_id!=item.annotation_id:
            if view.recalled_measurement_id:
                other=self.owner.get(view.recalled_measurement_id)
                return not surface.compatible(getattr(other,'surface',None))
            from piriview.vascular.slab import effective_slab
            return (view.rotation_deg!=surface.rotation_deg or effective_slab(view,path.source)!=(surface.slab_mode,surface.thickness_mm))
        return False
