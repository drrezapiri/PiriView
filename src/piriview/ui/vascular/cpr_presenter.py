"""VASC-owned adapters for existing collage cells; source Nav2 state stays intact."""
from dataclasses import replace
import numpy as np
from PySide6.QtCore import QObject,QTimer,QEvent,QPointF,Qt
from PySide6.QtGui import QColor,QPen,QIcon,QPixmap
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QToolButton,QListWidgetItem,QInputDialog,QComboBox,QColorDialog,QSlider,QDoubleSpinBox
from .section import ToolSection,FlowRow
from .palette_widgets import FiveRowList
from piriview.vascular.views import MARKER_COLORS
from piriview.core.view_transform import ViewTransform
from piriview.rendering.grayscale import render_grayscale_slice
from piriview.rendering.segmentation import render_label_overlays
from piriview.vascular.views import VesselView,CPR_MODES
from piriview.vascular.surfaces import viewing_axes
from piriview.vascular.slab import effective_slab
from piriview.vascular.models import PathSource
from piriview.vascular.reconstruction import ReconstructionRequest,effective_fov,fov_limits
from piriview.ui.icons import set_button_icon
from .cpr_worker import CprWorker
from piriview.preferences.performance import display_policy


def fov_text(view,effective):
    text=f'FOV {effective:g} mm'
    if view.fov_mm is not None and abs(view.fov_mm-effective)>1e-6:
        text+=f' (requested {view.fov_mm:g} mm)'
    return text


class CprAdapter:
    def __init__(self,owner,cell_id):
        self.owner,self.cell_id=owner,cell_id
        self.render_stamp=None
        self._last_definition=owner.service.view(cell_id)
        self._surface_stamp=self._surface=None

    @property
    def definition(self):
        current=self.owner.service.view(self.cell_id)
        if current is not None:self._last_definition=current
        return current or self._last_definition  # Read-only transition snapshot until atomic detach.
    @property
    def source_id(self):return self.definition.source_id
    @property
    def display_identity(self):
        import json
        v=self.definition
        return json.dumps(("vascular",self.owner.service.annotations.case_id,v.path_id,v.source_id,
                           v.kind,v.orthogonal_id,v.recalled_measurement_id),separators=(",", ":"))
    @property
    def transform(self):
        return replace(self.definition.transform,rotation_deg=self.owner.controller.navigation.display_rotation(self.cell_id,self.display_identity))
    @property
    def window_level(self):
        view=self.definition
        result=self.owner.results.get(self.cell_id)
        return result[1].default_window if view.automatic_window and result else (view.center,view.width)

    def change_view(self,action,x,y,steps):
        transform=self.transform
        if action=='fit':transform=ViewTransform((x or 1.) if transform.rotation_deg else 1.,rotation_deg=transform.rotation_deg)
        elif action=='zoom':transform=transform.zoomed(steps,(x,y))
        elif action=='pan':transform=transform.panned(x,y)
        else:return False
        return self.owner.change(self.cell_id,zoom=transform.zoom,pan=transform.pan)

    def set_window(self,center,width):
        return self.owner.change(self.cell_id,center=float(center),width=float(width),automatic_window=False)

    def reset_window(self):return self.owner.change(self.cell_id,automatic_window=True)
    def step(self,steps):self.owner.step(self.cell_id,steps)

    def navigation_state(self):
        from math import ceil
        from piriview.vascular.measurements import path_length
        view=self.definition
        binding=(self.owner.service.annotations.case_id,view.path_id,view.source_id,view.kind,view.recalled_measurement_id)
        if not self.owner.controller.annotations_editable():return 0,0,binding,'Read-only case · saved reconstruction settings preserved'
        if view.kind in CPR_MODES:
            return round(view.rotation_deg*100),36000,binding,f'{view.kind.title()} CPR rotation · {view.rotation_deg:.2f}° · drag 0–359.99°'
        saved=self.owner.service.orthogonal(view.orthogonal_id)
        if saved is None or not self.owner.saved_position_valid(saved):
            return 0,0,binding,'Saved measurement plane · no current path correspondence; return to Current path plane to navigate'
        length=path_length(self.owner.service.get(view.path_id))
        steps=max(1,min(1_000_000,ceil(length*1000)))
        return round(view.position_mm/length*steps),steps+1,binding,f'Along vessel path · {view.position_mm:.3f} / {length:.3f} mm'

    def set_navigation_value(self,value):
        if self.owner.controller.segment_tools.physical_draft() is not None:return
        if not self.owner.controller.annotations_editable():return
        index,count,_,_=self.navigation_state()
        if count<2:return
        self.owner.controller.measurement_tools.cancel()
        value=max(0,min(count-1,value))
        if self.definition.kind in CPR_MODES:self.owner.change(self.cell_id,rotation_deg=value/100)
        else:
            from piriview.vascular.measurements import path_length
            length=path_length(self.owner.service.get(self.definition.path_id))
            self.owner.change(self.cell_id,position_mm=value/(count-1)*length)

    def begin_navigation(self):
        if self.owner.controller.segment_tools.physical_draft() is not None:return
        if self.owner.service.editing is None and self.owner.controller.annotations_editable():
            self.owner.controller.measurement_tools.cancel()
            self.owner.service.begin_edit()
            self.owner.scroll_gesture=(self.cell_id,self.owner.service.annotations.case_id)

    def end_navigation(self):self.owner.end_scroll()

    def measurement_target(self):
        from piriview.measurements.models import MeasurementTarget, MeasurementPlane, MeasurementView, MeasurementDisplay
        from piriview.vascular.measurements import association, needs_review, geometry_fingerprint
        view = self.definition
        if view.kind == 'projected':return None
        cached = self.owner.results.get(self.cell_id)
        try: request = self.owner.request(view)
        except ValueError:return None
        if cached is None or cached[0] != request.key:return None
        if cached[1].preview:return None
        result = cached[1].reslice
        surface=None
        if view.kind in ('straightened','stretched'):
            if self._surface_stamp!=request.key:
                from piriview.vascular.surface_measurements import snapshot as surface_snapshot
                try:self._surface=surface_snapshot(cached[1],view,request.path.source)
                except ValueError:return None
                self._surface_stamp=request.key
            surface=self._surface;plane=surface.chart
        else:plane = MeasurementPlane.from_geometry(result.plane, result.values.shape)
        historical = self.owner.controller.measurements.get(view.recalled_measurement_id)
        context = historical.association if historical else association(request.path, view.position_mm)
        display = MeasurementDisplay(*self.window_level)
        snapshot = MeasurementView('plane', 0, display=display, plane=plane)
        return MeasurementTarget(self.cell_id, view.source_id, plane, (request.key, view.transform, geometry_fingerprint(request.path)),
            self.owner.controller.annotations_editable(), snapshot, context,
            not historical or not needs_review(historical, request.path),surface,
            ('distance','polygon','freehand','measure_select') if surface else ('distance','polygon','freehand','magnetic','smart','measure_select'))

    def measurement_pixels(self):
        if self.measurement_target() is None:raise ValueError('Wait for the current orthogonal reconstruction')
        return self.owner.results[self.cell_id][1].reslice.values

    def segmentation_context(self):
        view=self.definition
        if view.kind!='orthogonal' or self.owner.service.editing is not None or self.owner.service.draft is not None or self.owner.host.drag is not None:return None
        cached=self.owner.results.get(self.cell_id)
        try:request=self.owner.request(view)
        except ValueError:return None
        if cached is None or cached[0]!=request.key or cached[0]!=self.owner.wanted.get(self.cell_id):return None
        result=cached[1]
        if result.preview or result.reslice.plane is None:return None
        return result.reslice.plane,result.reslice.values.shape,result.reslice.values,(request.key,result.sampling_token,self.display_identity)

    def recall_measurement(self, item):
        return self.owner.host.measurements.recall(item)

    def segmentation_layers(self, cached):
        """Only exact, current Thin sampling maps may carry categorical overlays."""
        key,result=cached
        if key!=self.owner.wanted.get(self.cell_id) or self.definition.kind=='projected' or result.reslice.slab is not None:
            return ()
        service=self.owner.controller.segmentation
        return service.point_layers(self.source_id,result.reslice.points_lps,
            (key,result.sampling_token),self.owner.controller.imaging.image_coordinate_mapping,
            valid=np.isfinite(result.reslice.values))

    def present(self,viewport):
        view=self.definition
        if view is None:return
        path=self.owner.service.get(view.path_id)
        if path is None:return
        index,count,binding,tooltip=self.navigation_state()
        viewport.slice_scrollbar.set_state(self.cell_id,index,count,
            (binding,self.owner.controller.active_cell_id()),tooltip)
        cached=self.owner.results.get(self.cell_id)
        title=(view.kind.title()+' CPR') if view.kind in CPR_MODES else 'Vessel-orthogonal'
        if view.recalled_measurement_id:title = 'Saved CPR measurement surface' if view.kind in CPR_MODES else 'Saved measurement plane'
        failed=self.owner.failed.get(self.cell_id)==self.owner.wanted.get(self.cell_id)
        # Retain an older image only for the same source/path and representation.
        if cached is not None:
            key=cached[0];wanted=self.owner.wanted.get(self.cell_id)
            if wanted is not None and (key[:4]!=wanted[:4] or key[4][0]!=wanted[4][0] or key[5]!=wanted[5]):cached=None
        if cached is None:
            viewport.clear_image()
            self.render_stamp=None
            viewport.set_corner_details(f'{title}\n{path.name}',
                'Unavailable — adjust rotation, FOV or slab' if failed else 'Reconstructing…','Vascular derived view')
        else:
            key,result=cached
            slab=result.reslice.slab
            slab_text='Thin' if slab is None else f'{slab.mode.upper() if slab.mode!="average" else "Average"} {slab.thickness_mm:g} mm'
            if slab is not None and slab.density_limited:slab_text+=' · density capped'
            center,width=self.window_level
            layers=self.segmentation_layers(cached)
            # NumPy can recycle a released label-plane object's address between
            # previews. The owner's revision is the content authority, not id().
            stamp=key,id(result),center,width,self.owner.controller.segmentation.revision,tuple((id(layer.values),layer.labels,layer.opacity) for layer in layers)
            if stamp!=self.render_stamp:
                image=render_grayscale_slice(result.reslice.values,window_center=center,window_width=width,invert=result.invert)
                image[~np.isfinite(result.reslice.values)]=0  # Explicit outside-volume background.
                # Composite only approved segmentation layers here. Source
                # locators/edit cursors remain excluded by the derived canvas
                # path; vascular markers and shared measurements paint above.
                if layers:viewport.set_rgb_image(render_label_overlays(image,layers),pixel_spacing=result.spacing)
                else:viewport.set_grayscale_image(image,pixel_spacing=result.spacing)
                self.render_stamp=stamp
            pending=key!=self.owner.wanted.get(self.cell_id)
            position=(f'{result.position_mm:.1f} / {result.length_mm:.1f} mm' if view.kind=='orthogonal'
                      else f'Arc 0–{result.length_mm:.1f} mm')
            if view.recalled_measurement_id:
                from piriview.vascular.measurements import needs_review
                item=self.owner.controller.measurements.get(view.recalled_measurement_id)
                surface=getattr(item,'surface',None)
                subject='CPR surface' if surface else 'plane'
                position=f'Needs review · original {subject} preserved' if item and needs_review(item,path) else f'Recorded physical {subject}'
            if view.kind in CPR_MODES and slab is not None:position+=' · nominal center surface measurements'
            if view.kind in CPR_MODES:position+=f' · {key[7]:g}°'
            if result.density_limited:position+=f' · bounded display {result.spacing[0]:.3g} × {result.spacing[1]:.3g} mm/pixel'
            if result.preview:position='Interactive preview — measurements wait for full quality · '+position
            else:
                saved=self.owner.service.orthogonal(view.orthogonal_id)
                if saved:title+=f' · {saved.name}'
            viewport.set_corner_details(f'{title}\n{path.name}',position+('\nUnavailable — showing previous reconstruction' if failed else '\nUpdating…' if pending else ''),
                f'WL {center:g} / WW {width:g}\n{fov_text(view,result.fov_mm)} · {slab_text}',geometry=result.reslice.plane if view.kind=='orthogonal' else None)
        viewport.set_view_transform(self.transform,('derived',view.kind,view.path_id))
        viewport.set_fusion_state(None,None,None)
        viewport.set_slab_text('','')
        viewport.image_label.derived_overlay=lambda painter,canvas:self.owner.paint_marker(self.cell_id,painter,canvas)
        viewport.image_label.update()


class CprPresenter(QObject):
    def __init__(self,parent_presenter,layout):
        super().__init__(parent_presenter.panel)
        self.host=parent_presenter
        self.controller=parent_presenter.controller
        self.context=parent_presenter.context
        self.service=parent_presenter.service
        self.active=False
        self.drag=None
        self.scroll_gesture=None
        self.case_id=self.service.annotations.case_id
        self.results={}
        self.wanted={}
        self.requests={}
        self.adapters={}
        self.failed={}
        self._refreshing=False
        self._presentation=None
        self.rotating=set()
        self.latency_ms={}
        self.profile=self.controller.user_preferences().rendering_performance
        self.settle_timer=QTimer(self);self.settle_timer.setSingleShot(True)
        self.settle_timer.timeout.connect(self.settle)
        self.worker=CprWorker(self.deliver,self)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(8)
        self.timer.timeout.connect(self.submit)
        self.orthogonal_section=ToolSection('Orthogonal',layout,False)
        ortho_layout=self.orthogonal_section.content
        self.orthogonal_list=FiveRowList();self.orthogonal_list.setAccessibleName('Saved Orthogonal Views')
        self.orthogonal_list.setMinimumWidth(0)
        ortho_layout.addWidget(self.orthogonal_list)
        self.orthogonal_list.currentItemChanged.connect(self.select_saved)
        self.orthogonal_list.itemChanged.connect(self.visibility_saved)
        self.orthogonal_list.itemDoubleClicked.connect(lambda _:self.rename_saved())
        self.saved_buttons={}
        row=FlowRow(ortho_layout)
        for name,text,icon,callback in (
            ('new','New Orthogonal View','add',self.new_saved),
            ('rename','Rename saved view','text',self.rename_saved),
            ('show','Show in Selected Cell','axial',self.show_saved),
            ('hide','Hide from collage','undo',self.hide_saved),
            ('delete','Delete saved view','clear',self.delete_saved)):
            button=QToolButton();button.setText(text);set_button_icon(button,icon,icon_only=True)
            button.clicked.connect(callback);row.addWidget(button);self.saved_buttons[name]=button
        self.color=QToolButton();self.color.setAccessibleName('Marker color')
        self.color.clicked.connect(self.color_saved);row.addWidget(self.color)
        self.orthogonal_pathline=self.pathline_button(ortho_layout)
        self.orthogonal_fov_buttons={}
        row=QHBoxLayout();row.setSpacing(3)
        for name,text,icon,factor in (('less','Decrease orthogonal FOV','zoom_in',.8),
            ('more','Increase orthogonal FOV','zoom_out',1.25),('automatic','Automatic orthogonal FOV','reset',None)):
            button=QToolButton();button.setText(text);set_button_icon(button,icon,icon_only=True)
            button.clicked.connect(lambda checked=False,f=factor:self.change_saved_fov(f));row.addWidget(button)
            self.orthogonal_fov_buttons[name]=button
        row.addStretch();ortho_layout.addLayout(row);self.orthogonal_fov_label=QLabel();ortho_layout.addWidget(self.orthogonal_fov_label)
        self.cpr_section=ToolSection('CPR',layout,False)
        controls=QWidget()
        column=QVBoxLayout(controls);column.setContentsMargins(0,0,0,0);column.setSpacing(3)
        self.mode=QComboBox();self.mode.setAccessibleName('CPR Mode');self.mode.setToolTip('CPR Mode')
        for kind in CPR_MODES:self.mode.addItem(kind.title(),kind)
        self.mode.currentIndexChanged.connect(self.mode_changed);column.addWidget(self.mode)
        self.buttons={}
        row=QHBoxLayout();row.setSpacing(4)
        for name,text,icon,callback in (
            ('straightened','Show CPR','path',lambda:self.show(self.mode.currentData())),
            ('restore','Restore Original View','undo',self.restore)):
            button=QToolButton();button.setText(text);set_button_icon(button,icon,icon_only=name=='restore')
            button.clicked.connect(callback);row.addWidget(button);self.buttons[name]=button
        self.buttons['orthogonal']=self.saved_buttons['show']
        row.addStretch();column.addLayout(row)
        row=QHBoxLayout();row.setSpacing(4)
        for name,text,icon,callback in (
            ('less','Decrease reconstruction FOV','zoom_in',lambda:self.change_fov(.8)),
            ('more','Increase reconstruction FOV','zoom_out',lambda:self.change_fov(1.25)),
            ('automatic','Reset reconstruction FOV to Automatic','reset',lambda:self.change_fov(None))):
            button=QToolButton();button.setText(text);set_button_icon(button,icon,icon_only=True)
            button.clicked.connect(callback);row.addWidget(button);self.buttons[name]=button
        row.addStretch();column.addLayout(row)
        self.fov_label=QLabel('FOV — Automatic');self.fov_label.setWordWrap(True);column.addWidget(self.fov_label)
        self.cpr_pathline=self.pathline_button(column)
        from .slab_controls import SlabControls
        self.slab_controls=SlabControls(self,column)
        self.status=QLabel();self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText)
        column.addWidget(self.status)
        self.cpr_section.content.addWidget(controls)
        layout.removeWidget(self.cpr_section)
        layout.insertWidget(0,self.cpr_section)
        self.rotation_section=ToolSection('Advanced rotation',self.cpr_section.content,False)
        self.angle_slider=QSlider(Qt.Orientation.Horizontal);self.angle_slider.setRange(0,359)
        self.angle_slider.setAccessibleName('CPR angle slider')
        self.angle_entry=QDoubleSpinBox();self.angle_entry.setRange(0,359.99);self.angle_entry.setDecimals(2)
        self.angle_entry.setSuffix('°');self.angle_entry.setAccessibleName('Precise CPR angle')
        self.angle_slider.valueChanged.connect(self.set_angle);self.angle_entry.valueChanged.connect(self.set_angle)
        self.rotation_section.content.addWidget(self.angle_slider);self.rotation_section.content.addWidget(self.angle_entry)
        self.angle_reset=QToolButton();self.angle_reset.setText('Reset CPR rotation');set_button_icon(self.angle_reset,'reset',icon_only=True)
        self.angle_reset.clicked.connect(lambda:self.set_angle(0.));self.rotation_section.content.addWidget(self.angle_reset)
        for view in self.context.viewports:view.installEventFilter(self)
        from .diameter_presenter import DiameterPresenter
        self.diameters = DiameterPresenter(self)
        # MainWindow's accepted-close path shuts down adapters before UI teardown.

    def settle(self):
        self.rotating.clear()
        if any(r.display_stride>1 for r in (self.worker.current or ())+(self.worker.pending or ())):
            self.worker.discard_pending()
        self.refresh()

    def saved_action(self,action):
        if self.controller.segment_tools.physical_draft() is not None:return
        self.host.end_drag(cancel=True)
        if not self.controller.annotations_editable():return
        try:
            action();self.controller.notify_vascular_changed()
        except ValueError as error:self.status.setText(str(error))

    def new_saved(self):
        self.saved_action(self.service.new_orthogonal)

    def select_saved(self,item,previous=None):
        if self.controller.segment_tools.physical_draft() is not None:return
        if item is not None:
            self.service.select_orthogonal(item.data(Qt.ItemDataRole.UserRole));self.refresh()

    def visibility_saved(self,item):
        saved=self.service.orthogonal(item.data(Qt.ItemDataRole.UserRole))
        if saved:self.saved_action(lambda:self.service.put_orthogonal(replace(saved,marker_visible=item.checkState()==Qt.CheckState.Checked)))

    def rename_saved(self):
        saved=self.service.orthogonal()
        if saved is None:return
        name,ok=QInputDialog.getText(self.host.panel,'Rename orthogonal view','Name:',text=saved.name)
        if ok:self.saved_action(lambda:self.service.put_orthogonal(replace(saved,name=name.strip())))

    def pathline_button(self,layout):
        button=QToolButton();button.setText('Show Pathline');button.setCheckable(True)
        button.setAccessibleName('Show Pathline');button.setToolTip('Show the selected derived cell pathline or orthogonal center point')
        button.toggled.connect(lambda shown:self.change(self.controller.active_cell_id(),show_pathline=shown))
        layout.addWidget(button);return button

    def color_saved(self):
        saved=self.service.orthogonal()
        if saved is None:return
        picked=QColorDialog.getColor(QColor(saved.marker_color),self.host.panel,'Marker color')
        if not picked.isValid():return
        color=picked.name(QColor.NameFormat.HexRgb)
        self.saved_action(lambda:self.service.put_orthogonal(replace(saved,marker_color=color)))

    def show_saved(self):
        saved=self.service.orthogonal();cell=self.controller.active_cell_id()
        if saved is None or saved.path_id!=self.service.selected_id:
            self.show('orthogonal');return
        if cell is not None:
            self.saved_action(lambda:self.service.assign_view(saved.for_cell(cell)))
            self.host.measurements.complete_pending_recall()

    def hide_saved(self):
        saved=self.service.orthogonal()
        if saved is not None:
            def hide():
                cells=[v.cell_id for v in self.service.annotations.views if v.orthogonal_id==saved.view_id]
                for cell in cells:self.service.remove_view(cell)
            self.saved_action(hide)

    def delete_saved(self):
        saved=self.service.orthogonal()
        if saved:self.saved_action(lambda:self.service.delete_orthogonal(saved.view_id))

    def refresh_saved(self):
        self.orthogonal_list.blockSignals(True);self.orthogonal_list.clear()
        allowed=self.controller.annotations_editable()
        selected=self.service.orthogonal()
        for saved in self.service.annotations.orthogonals:
            if saved.path_id!=self.service.selected_id:continue
            cell=next((v.cell_id for v in self.service.annotations.views if v.orthogonal_id==saved.view_id),None)
            item=QListWidgetItem(f'{saved.name} · {saved.position_mm:.1f} mm · '+(f'Cell {cell+1}' if cell is not None else 'Hidden'))
            item.setData(Qt.ItemDataRole.UserRole,saved.view_id)
            item.setData(Qt.ItemDataRole.DecorationRole,QColor(saved.marker_color))
            flags=item.flags() | Qt.ItemFlag.ItemIsUserCheckable
            if not allowed:flags &= ~Qt.ItemFlag.ItemIsUserCheckable
            item.setFlags(flags);item.setCheckState(Qt.CheckState.Checked if saved.marker_visible else Qt.CheckState.Unchecked)
            self.orthogonal_list.addItem(item)
            if selected and saved.view_id==selected.view_id:self.orthogonal_list.setCurrentItem(item)
        self.orthogonal_list.blockSignals(False)
        compatible=selected is not None and selected.path_id==self.service.selected_id
        for name,button in self.saved_buttons.items():
            button.setEnabled(allowed and (self.service.get() is not None if name=='new' else compatible))
        self.color.setEnabled(allowed and compatible)
        swatch=QPixmap(20,20);swatch.fill(QColor(selected.marker_color if selected else '#808080'))
        self.color.setIcon(QIcon(swatch));self.color.setToolTip('Marker color '+(selected.marker_color if selected else '— select a saved view'))
        for button in self.orthogonal_fov_buttons.values():button.setEnabled(allowed and compatible)
        path=self.service.get(selected.path_id) if selected else None
        self.orthogonal_fov_label.setText((f'FOV {effective_fov(selected,path.source):g} mm'+
            (' · Automatic' if selected.fov_mm is None else '')) if compatible and path else 'FOV — select an orthogonal view')

    def mode_changed(self,index):
        view=self.service.view(self.controller.active_cell_id())
        if view is not None and view.kind in CPR_MODES:
            self.end_drag(cancel=True)
            self.saved_action(lambda:self.service.put_view(replace(view.with_mode(self.mode.itemData(index)),recalled_measurement_id=None)))

    def set_angle(self,angle):
        cell=self.controller.active_cell_id();view=self.service.view(cell)
        if view is not None and view.kind in CPR_MODES:self.change(cell,rotation_deg=float(angle)%360.)

    def change_saved_fov(self,factor):
        saved=self.service.orthogonal()
        path=self.service.get(saved.path_id) if saved else None
        if path is None:return
        lower,upper,_=fov_limits(path.source)
        fov=None if factor is None else float(np.clip(effective_fov(saved,path.source)*factor,lower,upper))
        self.saved_action(lambda:self.service.put_orthogonal(replace(saved,fov_mm=fov)))

    def emit(self,cell):self.controller.notify_derived_view_changed(cell)

    def change(self,cell,**changes):
        if self.controller.segment_tools.physical_draft() is not None:return False
        self.host.end_drag(cancel=True)
        if not self.controller.annotations_editable():return False
        view=self.service.view(cell)
        if view is None:return False
        if "position_mm" in changes:changes.setdefault("recalled_measurement_id",None)
        if any(k in changes for k in ('rotation_deg','kind','slab')):changes.setdefault('recalled_measurement_id',None)
        try:self.service.put_view(replace(view,**changes))
        except ValueError as error:self.status.setText(str(error));return False
        self.controller.notify_vascular_changed()
        return True

    def request(self,view):
        path=self.service.get(view.path_id)
        data=self.controller.imaging.loaded_dataset(view.source_id)
        if (path is None or data is None or data.mpr_geometry is None
                or PathSource.from_dataset(data)!=path.source):
            raise ValueError('CPR path/source is missing or incompatible; ordinary view restored')
        plane = surface = None
        if view.recalled_measurement_id:
            from piriview.vascular.measurements import belongs
            item = self.controller.measurements.get(view.recalled_measurement_id)
            if item is None or not belongs(item, path):raise ValueError('Saved measurement plane is unavailable')
            surface=getattr(item,'surface',None)
            if surface is None:
                if view.kind!='orthogonal':raise ValueError('A saved plane requires an orthogonal presentation')
                plane = item.view.plane if item.view and item.view.orientation == "plane" else item.plane
            elif surface.representation!=view.kind:raise ValueError('Saved CPR representation is incompatible')
            elif view.rotation_deg!=surface.rotation_deg or effective_slab(view,path.source)!=(surface.slab_mode,surface.thickness_mm):
                raise ValueError('Saved CPR surface and presentation settings disagree; recall the measurement again')
        return ReconstructionRequest(self.service.annotations.case_id,view,path,data,plane,surface)

    def show(self,kind):
        self.host.end_drag(cancel=True)
        path=self.service.get()
        cell=self.controller.active_cell_id()
        if path is None or cell is None or not self.controller.annotations_editable():return
        if self.context.activate_annotation_tool:self.context.activate_annotation_tool()
        view=VesselView(cell,kind,path.path_id,path.source.image_id)
        previous=self.service.view(cell)
        if kind in CPR_MODES and previous is not None and previous.kind in CPR_MODES and previous.path_id==path.path_id:
            view=previous if previous.kind==kind else replace(previous.with_mode(kind),recalled_measurement_id=None)
        try:self.request(view)
        except ValueError as error:self.status.setText(str(error));return
        if kind=='orthogonal':
            saved=self.service.orthogonal()
            if saved is None or saved.path_id!=path.path_id:
                saved=self.service.new_orthogonal(path.path_id)
            view=saved.for_cell(cell)
        try:self.request(view)
        except ValueError as error:self.status.setText(str(error));return
        self.failed.pop(cell,None)
        self.service.assign_view(view)
        self.controller.notify_vascular_changed()

    def restore(self):
        self.host.end_drag(cancel=True)
        cell=self.controller.active_cell_id()
        if cell is not None and self.controller.annotations_editable():
            self.service.remove_view(cell);self.controller.notify_vascular_changed()

    def change_fov(self,factor):
        cell=self.controller.active_cell_id();view=self.service.view(cell)
        if view is None or view.kind not in CPR_MODES:return
        path=self.service.get(view.path_id)
        if path is None:return
        surface=self.request(view).surface
        lower,upper,_=fov_limits(path.source,view,path,surface)
        fov=None if factor is None else float(np.clip(effective_fov(view,path.source,path,surface)*factor,lower,upper))
        self.change(cell,fov_mm=fov)

    def step(self,cell,steps,coarse=False):
        if self.controller.segment_tools.physical_draft() is not None:return
        draft=self.controller.measurements.draft
        if draft and draft.target.cell_id==cell and draft.target.surface is not None:return
        view=self.service.view(cell);cached=self.results.get(cell)
        if view and view.kind=='orthogonal' and view.recalled_measurement_id:
            saved=self.service.orthogonal(view.orthogonal_id)
            if saved and not self.saved_position_valid(saved):
                self.status.setText('Saved measurement plane: choose Current path plane to resume navigation')
                return
        if view is None:return
        if view.kind in CPR_MODES:
            self.change(cell,rotation_deg=(view.rotation_deg+(5 if coarse else 1)*steps)%360.)
            return
        if cached is None:return
        result=cached[1]
        interval=max(.25,min(self.request(view).dataset.mpr_geometry.spacing))
        self.change(cell,position_mm=float(np.clip(view.position_mm+steps*interval,0,result.length_mm)))

    def partner(self,view):
        active=self.service.orthogonal()
        return active if active and active.path_id==view.path_id and active.source_id==view.source_id else None

    def markers(self,cell):
        if self.results.get(cell,(None,))[0]!=self.wanted.get(cell):return ()
        view=self.service.view(cell);cached=self.results.get(cell)
        if view is None or view.kind not in CPR_MODES or cached is None:return ()
        if view.recalled_measurement_id:
            from piriview.vascular.measurements import needs_review
            item=self.controller.measurements.get(view.recalled_measurement_id)
            if item and needs_review(item,self.service.get(view.path_id)):return ()
        result=cached[1]
        markers=[]
        for saved in self.service.annotations.orthogonals:
            if saved.path_id!=view.path_id or saved.source_id!=view.source_id or not saved.marker_visible:continue
            if not self.saved_position_valid(saved):continue
            position=float(np.clip(saved.position_mm,0,result.length_mm))
            location=self.marker_pixel(cell,position)
            if location is not None:markers.append((location[0],position,saved))
        return tuple(markers)

    def marker_pixel(self,cell,position):
        cached=self.results.get(cell)
        if cached is None:return None
        reslice=cached[1].reslice
        if reslice.mapping is not None:return reslice.mapping.pixel(position)
        return float(np.interp(position,reslice.row_mm,np.arange(len(reslice.row_mm)))),(len(reslice.column_mm)-1)/2

    def marker_shape(self,cell,position,canvas):
        result=self.results[cell][1];mapping=result.reslice.mapping
        location=self.marker_pixel(cell,position)
        if location is None:return None
        if mapping is not None and mapping.mode=='projected':
            p=canvas.image_to_widget(*location);return p,p
        if mapping is not None and mapping.mode=='stretched':
            cache=getattr(self,'_marker_cache',{})
            stamp,curves=cache.get(cell,(None,{}))
            if stamp is not result:curves={}
            if position not in curves:
                if len(curves)>=64:curves.clear()
                curves[position]=mapping.marker_curve(position,result.fov_mm,result.geometry)
            cache[cell]=(result,curves)
            self._marker_cache={c:v for c,v in cache.items() if c in self.results}
            return tuple(canvas.image_to_widget(*p) for p in curves[position]) or None
        if mapping is not None:a,b=mapping.marker_span(position,result.fov_mm)
        else:a,b=(location[0],0),(location[0],canvas.image_shape[1]-1)
        return canvas.image_to_widget(*a),canvas.image_to_widget(*b)

    @staticmethod
    def marker_distance(shape,point):
        """Screen-space distance to the actual visible polyline, including dots."""
        if not shape:return float('inf')
        distance=float('inf')
        for a,b in zip(shape,shape[1:]):
            dx,dy=b.x()-a.x(),b.y()-a.y();length=dx*dx+dy*dy
            t=max(0.,min(1.,((point.x()-a.x())*dx+(point.y()-a.y())*dy)/length)) if length else 0.
            distance=min(distance,float(np.hypot(point.x()-a.x()-t*dx,point.y()-a.y()-t*dy)))
        return distance

    def marker(self,cell):
        markers=self.markers(cell)
        if not markers:return None
        row,position,saved=markers[0]
        target=next((v.cell_id for v in self.service.annotations.views if v.orthogonal_id==saved.view_id),None)
        return row,position,target

    def orientation_lines(self,cell):
        view=self.service.view(cell);cached=self.results.get(cell)
        if view is None or view.kind!='orthogonal' or cached is None or view.recalled_measurement_id:return ()
        result=cached[1];rows,cols=result.reslice.values.shape
        # Orthogonal rows=N, columns=B. CPR transverse=N*cos(angle)+B*sin(angle).
        lines=[]
        for cpr in self.service.annotations.views:
            if cpr.kind not in CPR_MODES or cpr.path_id!=view.path_id or cpr.source_id!=view.source_id:continue
            angle=np.deg2rad(cpr.rotation_deg);radius=.45*result.fov_mm
            direction=np.array([np.cos(angle),np.sin(angle)])
            if cpr.kind=='stretched' and result.geometry is not None:
                u=viewing_axes(result.geometry,cpr.rotation_deg)[0]
                _,_,n,b=result.geometry.at(result.position_mm)
                direction=np.array([np.dot(u,n),np.dot(u,b)])
                norm=np.linalg.norm(direction)
                if norm<1e-5:continue
                direction/=norm
            dr=radius*direction[0]/result.spacing[0];dc=radius*direction[1]/result.spacing[1]
            lines.append((cpr.cell_id,((rows-1)/2-dr,(cols-1)/2-dc),((rows-1)/2+dr,(cols-1)/2+dc)))
        return tuple(lines)

    def paint_marker(self,cell,painter,canvas):
        for line in self.pathline_pixels(cell):
            for color,width in (('#111111',3.),('#8de5e5',1.2)):
                painter.setPen(QPen(QColor(color),width));painter.setBrush(Qt.BrushStyle.NoBrush)
                if len(line)==1:painter.drawEllipse(canvas.image_to_widget(*line[0]),3.5,3.5)
                else:
                    for a,b in zip(line,line[1:]):painter.drawLine(canvas.image_to_widget(*a),canvas.image_to_widget(*b))
        for row,position,saved in self.markers(cell):
            shape=self.marker_shape(cell,position,canvas)
            if shape is None:continue
            a=shape[0]
            for color,width in (('#111111',5.),('#ffffff',3.),(saved.marker_color,2.)):
                painter.setPen(QPen(QColor(color),width))
                if len(shape)==2 and shape[0]==shape[1]:painter.drawEllipse(a,5,5)
                else:
                    for p,q in zip(shape,shape[1:]):painter.drawLine(p,q)
            name=saved.name if len(saved.name)<=20 else saved.name[:19]+'…'
            text=f'{name} · {position:.1f} mm'
            rect=painter.fontMetrics().boundingRect(text).adjusted(-3,-2,3,2)
            rect.moveBottomLeft((a+QPointF(3,-3)).toPoint())
            rect.moveLeft(max(0,min(rect.left(),canvas.width()-rect.width())))
            rect.moveTop(max(0,min(rect.top(),canvas.height()-rect.height())))
            painter.save();painter.setClipping(False)
            painter.fillRect(rect,QColor(0,0,0,210));painter.setPen(QColor(saved.marker_color) if QColor(saved.marker_color).lightness()>90 else QColor('#ffffff'))
            painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,text);painter.restore()
        for identity,a,b in self.orientation_lines(cell):
            a,b=canvas.image_to_widget(*a),canvas.image_to_widget(*b)
            for color,width in (('#111111',4.),(MARKER_COLORS[identity%len(MARKER_COLORS)],1.5)):
                painter.setPen(QPen(QColor(color),width));painter.drawLine(a,b)
            painter.drawText(b,f'CPR {identity+1}')

        self.host.paint_cpr_paths(cell,painter,canvas)

    def pathline_pixels(self,cell):
        view=self.service.view(cell)
        if view is not None and view.recalled_measurement_id:return ()
        cached=self.results.get(cell)
        if (view is None or not view.show_pathline or cached is None or cached[0]!=self.wanted.get(cell)
                or self.service.get(view.path_id) is None):return ()
        from piriview.vascular.overlays import path_indicator
        old=getattr(self,'_pathline_cache',{})
        if old.get(cell,(None,))[0] is not cached[1]:old[cell]=(cached[1],path_indicator(cached[1]))
        self._pathline_cache={c:v for c,v in old.items() if c in self.results}
        return old[cell][1]

    def position_at(self,cell,pixel,clamp=False):
        cached=self.results.get(cell)
        if cached is None or pixel is None:return None
        if cached[0]!=self.wanted.get(cell):
            self.status.setText('Reconstruction updating; wait before navigating');return None
        mapping=cached[1].reslice.mapping
        if mapping is not None:
            result=mapping.arc_at(pixel,clamp)
            if result is None and mapping.mode=='projected':self.status.setText('No unambiguous visible surface here; use orthogonal scrolling or rotate CPR')
            elif result is not None:self.status.clear()
            return result
        rows=cached[1].reslice.row_mm
        if clamp or 0<=pixel[0]<=len(rows)-1:
            return float(np.interp(pixel[0],np.arange(len(rows)),rows))
        return None

    def saved_position_valid(self, saved):
        from piriview.vascular.measurements import needs_review
        for view in self.service.annotations.views:
            if view.orthogonal_id == saved.view_id and view.recalled_measurement_id:
                item = self.controller.measurements.get(view.recalled_measurement_id)
                path = self.service.get(saved.path_id)
                if item is None or path is None or needs_review(item, path):return False
        return True

    def move_saved(self,identity,position):
        saved=self.service.orthogonal(identity)
        assigned=tuple(v for v in self.service.annotations.views if v.orthogonal_id==identity and v.recalled_measurement_id)
        if saved is not None and position is not None and (abs(saved.position_mm-position)>1e-6 or assigned):
            def move():
                def apply():
                    self.service.put_orthogonal(replace(saved,position_mm=position))
                    for view in assigned:
                        current=self.service.view(view.cell_id)
                        self.service.put_view(replace(current,recalled_measurement_id=None))
                self.controller.measurements.transaction(apply)
            self.saved_action(move)

    def click(self,cell,pixel):
        view=self.service.view(cell)
        if view is None or view.kind not in CPR_MODES:return
        partner=self.partner(view)
        if partner:self.move_saved(partner.view_id,self.position_at(cell,pixel))

    def end_drag(self,cancel=False):
        if self.drag is None:return
        view,identity,case=self.drag;self.drag=None
        self._marker_grab=None
        view.releaseMouse()
        if case==self.service.annotations.case_id:
            self.service.end_edit(cancel);self.controller.notify_vascular_changed()

    def end_scroll(self,cancel=False):
        gesture,self.scroll_gesture=self.scroll_gesture,None
        if gesture and gesture[1]==self.service.annotations.case_id:
            self.service.end_edit(cancel)
            self.controller.notify_vascular_changed()

    def set_active(self,active):
        if not active:
            self.end_scroll(cancel=True)
            self.end_drag(cancel=True);self.slab_controls.finish()
        if not active:
            self.timer.stop();self.settle_timer.stop();self.rotating.clear()
            self.worker.discard_pending()
        self.active=active;self.refresh()

    def detach(self,cell,notify=True):
        getattr(self,'_marker_cache',{}).pop(cell,None)
        adapter=self.adapters.pop(cell,None)
        if adapter is None:return
        if self.controller.derived_views.get(cell) is adapter:self.controller.derived_views.pop(cell)
        view=self.context.viewports[cell]
        view.derived_adapter=None;view.image_label.derived_overlay=None
        if notify:self.emit(cell)

    def reset(self):
        self.diameters.reset()
        self._pathline_cache={}
        self._marker_cache={}
        self.end_scroll(cancel=True)
        self.end_drag(cancel=True)
        self.slab_controls.finish()
        self.timer.stop();self.settle_timer.stop();self.rotating.clear();self.latency_ms.clear()
        self.worker.discard_pending()
        self.wanted.clear();self.requests.clear();self.results.clear();self.failed.clear()
        removed=tuple(self.adapters)
        for cell in removed:self.detach(cell,notify=False)
        for cell in removed:self.emit(cell)
        self._presentation=None

    def shutdown(self):
        self.diameters.stop()
        self._pathline_cache={}
        self._marker_cache={}
        self.end_scroll(cancel=True)
        self.end_drag(cancel=True)
        self.slab_controls.finish()
        self.worker.stop();self.timer.stop();self.settle_timer.stop()
        self.active=False
        self.drag=None
        # No UI callbacks from pure jobs after stop; the window is already closing.
        for cell,adapter in self.adapters.items():
            if self.controller.derived_views.get(cell) is adapter:self.controller.derived_views.pop(cell)
            viewport=self.context.viewports[cell]
            viewport.derived_adapter=None;viewport.image_label.derived_overlay=None
        self.adapters.clear();self.results.clear();self.requests.clear();self.wanted.clear()

    def refresh(self):
        if self._refreshing:return
        self._refreshing=True
        try:self._refresh()
        finally:self._refreshing=False

    def _refresh(self):
        if self.host.drag is not None:
            # Freeze every displayed intensity and request mapping during a path
            # gesture. Only overlays change; release rebuilds current requests.
            for viewport in self.context.viewports:viewport.image_label.update()
            return
        if self.case_id!=self.service.annotations.case_id:
            self.case_id=self.service.annotations.case_id;self.reset()
        if self.scroll_gesture is not None and self.service.editing is None:
            self.context.viewports[self.scroll_gesture[0]].slice_scrollbar.cancel_gesture()
            self.scroll_gesture=None
        definitions={v.cell_id:v for v in self.service.annotations.views}
        requests={}
        for cell,view in definitions.items():
            try:requests[cell]=self.request(view)
            except ValueError as error:self.status.setText(str(error))
        profile=self.controller.user_preferences().rendering_performance
        if profile!=self.profile:
            self.profile=profile;self.rotating.clear();self.settle_timer.stop()
            self.worker.discard_pending()
        for cell,request in requests.items():
            old=self.requests.get(cell)
            if (self.active and old is not None and old.view.kind==request.view.kind and
                    request.view.kind in CPR_MODES and old.key[:7]==request.key[:7] and
                    old.view.rotation_deg!=request.view.rotation_deg):
                self.rotating.add(cell)
                self.settle_timer.start(display_policy(profile,self.latency_ms.get(cell,0.)).settle_ms)
        self.rotating.intersection_update(requests)
        for cell in self.rotating:
            request=requests[cell]
            policy=display_policy(profile,self.latency_ms.get(cell,0.))
            if (request.view.kind in ('straightened','stretched') and
                    effective_slab(request.view,request.path.source)[0]=='thin' and
                    request.plane is None and request.surface is None):
                requests[cell]=replace(request,display_stride=policy.interactive_stride)
        self.requests=requests
        self.worker.retain(tuple(r for cell,r in requests.items() if self.active and self.controller.navigation.is_cell_visible(cell)))
        self.wanted={cell:r.key for cell,r in requests.items()}
        active=set(requests) if self.active else set()
        removed=set(self.adapters)-active
        for cell in removed:self.detach(cell,notify=False)
        changed=list(removed)
        for cell in active:
            if cell not in self.adapters:
                adapter=CprAdapter(self,cell)
                self.adapters[cell]=adapter;self.controller.derived_views[cell]=adapter
                self.context.viewports[cell].derived_adapter=adapter
                self.context.viewports[cell].cancel_segment_gesture()
                changed.append(cell)
            self.adapters[cell].present(self.context.viewports[cell])
        signature=dict(definitions)
        previous=self._presentation or {}
        if signature!=previous:
            changed.extend(cell for cell in active if previous.get(cell)!=signature[cell])
            self._presentation=signature
        for cell in set(changed):self.emit(cell)
        for cell in set(self.results)-set(definitions):self.results.pop(cell)
        missing=any((self.results.get(cell,(None,))[0]!=r.key or
                     r.display_stride==1 and self.results[cell][1].preview) and self.failed.get(cell)!=r.key
                    for cell,r in requests.items() if self.controller.navigation.is_cell_visible(cell))
        if self.active and missing and (self.service.editing is None or self.drag is not None or self.slab_controls.gesture is not None or self.scroll_gesture is not None) and not self.timer.isActive():
            self.timer.start(display_policy(self.profile,max(self.latency_ms.values(),default=0.)).dispatch_ms)
        self.diameters.refresh()
        self.refresh_saved()
        cell=self.controller.active_cell_id();definition=definitions.get(cell)
        allowed=self.controller.annotations_editable()
        for button,kind in ((self.cpr_pathline,CPR_MODES),(self.orthogonal_pathline,('orthogonal',))):
            button.blockSignals(True);button.setChecked(bool(definition and definition.show_pathline))
            button.setEnabled(bool(self.active and allowed and definition and definition.kind in kind));button.blockSignals(False)
        for name in ('straightened','orthogonal'):
            self.buttons[name].setEnabled(self.active and cell is not None and self.service.get() is not None and allowed)
        self.buttons['restore'].setEnabled(self.active and definition is not None and allowed)
        longitudinal=definition is not None and definition.kind in CPR_MODES
        for name in ('less','more','automatic'):self.buttons[name].setEnabled(self.active and longitudinal and allowed)
        self.mode.blockSignals(True)
        if longitudinal:self.mode.setCurrentIndex(self.mode.findData(definition.kind))
        self.mode.setEnabled(allowed)
        self.mode.blockSignals(False)
        for widget in (self.angle_slider,self.angle_entry,self.angle_reset):widget.setEnabled(self.active and longitudinal and allowed)
        if longitudinal:
            self.angle_slider.blockSignals(True);self.angle_entry.blockSignals(True)
            self.angle_slider.setValue(int(definition.rotation_deg)%360);self.angle_entry.setValue(definition.rotation_deg)
            self.angle_slider.blockSignals(False);self.angle_entry.blockSignals(False)
        if longitudinal and cell in requests:
            self.fov_label.setText(fov_text(definition,effective_fov(definition,requests[cell].path.source,requests[cell].path,requests[cell].surface))
                                  +(' · Automatic' if definition.fov_mm is None else ' · Manual'))
        else:self.fov_label.setText('FOV — select a CPR cell')
        self.slab_controls.refresh(definition,requests[cell].path.source if cell in requests else None,allowed and self.active)

    def submit(self):
        if self.host.drag is not None:return
        if not self.active or (self.service.editing is not None and self.drag is None and self.slab_controls.gesture is None and self.scroll_gesture is None):return
        current={r.key for r in (self.worker.current or ())} if not self.worker.obsolete else set()
        missing=tuple(r for cell,r in self.requests.items()
            if r.key not in current and self.controller.navigation.is_cell_visible(cell) and (self.results.get(cell,(None,))[0]!=r.key or r.display_stride==1 and self.results[cell][1].preview)
            and self.failed.get(cell)!=r.key)
        self.worker.submit(missing)

    def deliver(self,outputs):
        if self.host.drag is not None:return  # Reject even already-finishing workers.
        for request,result,error in outputs:
            cell=request.view.cell_id
            if not self.active or self.wanted.get(cell)!=request.key:continue
            if result is not None and result.preview and (cell not in self.rotating or
                    request.display_stride!=self.requests[cell].display_stride):continue
            if error:
                self.failed[cell]=request.key;self.status.setText(f'CPR unavailable: {error}')
                if self.active:self.emit(cell)
                continue
            if not result.preview:
                previous=self.latency_ms.get(cell,result.computation_ms)
                self.latency_ms[cell]=.7*previous+.3*result.computation_ms
            self.failed.pop(cell,None);self.results[cell]=(request.key,result)
            if request.view.kind=='orthogonal' and request.view.position_mm!=result.position_mm:
                clamped=replace(request,view=replace(request.view,position_mm=result.position_mm))
                if self.change(cell,position_mm=result.position_mm) and self.wanted.get(cell)==clamped.key:
                    self.results[cell]=(clamped.key,result)
            if self.active:
                self.status.clear();self.emit(cell)
        self.refresh()

    def eventFilter(self,view,event):
        kind=event.type()
        if self.drag is not None:
            if kind==QEvent.Type.ShortcutOverride and event.key()==Qt.Key.Key_Escape:
                event.accept();return True
            if kind==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:
                self.end_drag(cancel=True);return True
            if kind in (QEvent.Type.Hide,QEvent.Type.FocusOut) and view is self.drag[0]:
                self.end_drag(cancel=True)
            elif kind==QEvent.Type.MouseMove:
                origin,identity,case=self.drag
                if view is origin:
                    local=event.position()-QPointF(view.image_label.pos())
                    # Unlike widget_to_image, dragging clamps outside image/viewport bounds.
                    canvas=view.image_label
                    pixel=canvas.widget_to_image(local)
                    mapping=self.results.get(view.cell_id,(None,None))[1]
                    projected=mapping is not None and mapping.reslice.mapping is not None and mapping.reslice.mapping.mode=='projected'
                    if pixel is None and not projected:
                        pixel=canvas.widget_to_image(local,unbounded=True)
                    position=self.position_at(view.cell_id,pixel,True)
                    grab=getattr(self,'_marker_grab',None)
                    if position is not None and grab is not None:
                        position=float(np.clip(grab[1]+position-grab[0],0,mapping.length_mm))
                    self.move_saved(identity,position)
                return True
            elif kind==QEvent.Type.MouseButtonRelease and event.button()==Qt.MouseButton.LeftButton:
                self.end_drag();return True
        if view.handle_display_rotation(event):return True
        if not self.active or view.cell_id not in self.adapters:return False
        locked=self.controller.segment_tools.physical_draft()
        if locked is not None and view.cell_id!=locked.target.cell_id and kind==QEvent.Type.MouseButtonPress:
            event.accept();return True
        if self.controller.segment_tools.physical_draft() is not None and kind==QEvent.Type.Wheel:
            event.accept();return True
        if kind==QEvent.Type.Wheel and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            draft=self.controller.measurements.draft
            if draft and draft.target.cell_id==view.cell_id and draft.target.surface is not None:
                event.accept();return True
            delta=event.angleDelta().y() or event.pixelDelta().y()
            if delta:self.controller.measurement_tools.cancel();self.controller.select_cell(view.cell_id);self.step(view.cell_id,int(delta/120) or (1 if delta>0 else -1),bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return True
        if view.segment_mode or view.segment_contour_mode:return False
        if view._measurement_interactions() and view._measurement_mode != "none":return False
        if kind==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:
            self.controller.select_cell(view.cell_id)
            if event.modifiers()==Qt.KeyboardModifier.NoModifier:
                local=event.position()-QPointF(view.image_label.pos())
                canvas=view.image_label
                hits=[]
                for row,position,saved in self.markers(view.cell_id):
                    shape=self.marker_shape(view.cell_id,position,canvas)
                    distance=self.marker_distance(shape,local)
                    if canvas.rect().contains(local.toPoint()) and distance<=8:
                        hits.append((distance,saved.view_id!=self.service.selected_orthogonal_id,saved.view_id))
                if hits and self.controller.annotations_editable():
                    hits.sort()
                    near=[h for h in hits if h[0]<=hits[0][0]+1.]
                    preferred=[h for h in near if not h[1]]
                    if len(near)>1 and not preferred:
                        self.status.setText('Overlapping markers: select the saved orthogonal view in the palette')
                        return True
                    identity=(preferred[0] if preferred else near[0])[2]
                    start=self.position_at(view.cell_id,canvas.widget_to_image(local),True)
                    if start is None:return True
                    saved=self.service.orthogonal(identity)
                    # Preserve Straightened/Projected press navigation. On an
                    # oblique Stretched trace retain the grab offset instead:
                    # pressing away from the centerline must not move its plane.
                    mapping=self.results[view.cell_id][1].reslice.mapping
                    stretched=mapping is not None and mapping.mode=='stretched'
                    self._marker_grab=(start,saved.position_mm) if stretched else None
                    self.service.begin_edit();self.drag=(view,identity,self.service.annotations.case_id)
                    view.setFocus(Qt.FocusReason.MouseFocusReason);view.grabMouse()
                    if not stretched:self.move_saved(identity,start)
                    return True
                if not view.navigation_drag_enabled:
                    self.click(view.cell_id,canvas.widget_to_image(local));return True
        return False
