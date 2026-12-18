"""Seed session intent; numerical work and atomic mask ownership stay in services."""
from dataclasses import replace
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPen
from piriview.segmentation.smart_seed import SmartSeedOptions
from piriview.segmentation.effects import EffectCancelled
from piriview.segmentation.seed_preview import PreviewSeed
from piriview.ui.background import run_effect_task


class SmartSeedPresenter:
    def __init__(self, owner):
        self.owner, self.panel = owner, owner.panel
        self.seeds = []
        self.context = None
        self.buffer_context = None
        self.estimates = ()
        self.running = False
        self.failed = False
        self.timer = QTimer(owner.window)
        self.timer.setSingleShot(True); self.timer.setInterval(200)
        self.timer.timeout.connect(self.preview)
        p = self.panel
        self.restore_preferences()
        for widget in (p.seed_threshold_mode,p.seed_growth_mode):
            widget.currentIndexChanged.connect(self.mode_changed)
        p.seed_preview.toggled.connect(self.preview_changed)
        p.seed_shape_strength.valueChanged.connect(owner.threshold_changed)
        p.smart_accept.clicked.connect(self.accept)
        p.smart_cancel.clicked.connect(owner.cancel)
        p.seed_remove.clicked.connect(self.remove_selected)
        p.seed_undo.clicked.connect(self.undo_seed)
        p.seed_reset_hu.clicked.connect(self.resample)
        p.seed_list.currentRowChanged.connect(self.show_range)
        for view in owner.window.viewports:
            view.image_label.set_annotation_layer('seed-preview',lambda painter,canvas,cell=view.cell_id: self.draw(painter,canvas,cell))

    @property
    def enabled(self):
        p = self.panel
        return (p.mode_combo.currentData()=='semi_auto' and p.effect_tool_combo.currentData()=='seeded3d'
                and (p.seed_preview.isChecked() or p.seed_threshold_mode.currentData() or p.seed_growth_mode.currentData()))

    @property
    def seed(self):
        return (self.seeds[-1].voxel,*self.context) if self.seeds and self.context else None

    @property
    def override_threshold(self):
        return any(s.correction is not None for s in self.seeds)

    def restore_preferences(self):
        pref = self.owner.window.controller.user_preferences(); p = self.panel
        for widget,value in ((p.seed_threshold_mode,pref.seed_threshold_mode=='adaptive'),
                             (p.seed_growth_mode,pref.seed_growth_mode=='compact')):
            widget.blockSignals(True); widget.setCurrentIndex(int(value)); widget.blockSignals(False)
        p.seed_preview.blockSignals(True); p.seed_preview.setChecked(pref.seed_preview); p.seed_preview.blockSignals(False)

    def save_preferences(self):
        c=self.owner.window.controller;p=self.panel
        try:
            c.set_user_preferences(replace(c.user_preferences(),
                seed_threshold_mode='adaptive' if p.seed_threshold_mode.currentData() else 'manual',
                seed_growth_mode='compact' if p.seed_growth_mode.currentData() else 'free',
                seed_preview=p.seed_preview.isChecked()))
        except (ValueError,OSError) as error:
            self.restore_preferences();p.effect_summary.setText(str(error))

    def clear(self):
        self.timer.stop();self.seeds=[];self.context=None;self.estimates=();self.failed=False;self.buffer_context=None
        self.panel.seed_list.clear();self.panel.seed_estimate.clear()

    def mode_changed(self):
        self.save_preferences()
        if not self.enabled:self.owner.disarm()
        else:self.changed()
        self.owner.refresh()

    def preview_changed(self):
        self.owner.cancel()  # Changing policy never implicitly accepts a draft.
        self.save_preferences();self.owner.refresh()

    def resample(self):
        self.seeds=[replace(s,correction=None) for s in self.seeds]
        self.changed()

    def changed(self, manual_override=False):
        if not self.enabled or not self.seeds or self.running:return False
        if manual_override and self.panel.seed_threshold_mode.currentData():
            i=self.panel.seed_list.currentRow()
            if i<0:i=len(self.seeds)-1
            self.seeds[i]=replace(self.seeds[i],correction=self.owner.threshold)
        self.owner.service.cancel_stroke()
        self.failed=False
        self.timer.start()
        self.owner.refresh();self.owner.tools.changed(preview=True)
        return True

    def remove_selected(self):
        self.remove(self.panel.seed_list.currentRow())

    def undo_seed(self):
        self.remove(len(self.seeds)-1)

    def remove(self,index):
        if self.running or not 0<=index<len(self.seeds):return
        self.seeds.pop(index);self.estimates=()
        if self.seeds:self.changed()
        else:
            self.owner.cancel();self.owner.refresh()
            self.panel.effect_summary.setText('Preview: 0 voxels / 0.000 mL')

    def show_range(self,index):
        if not self.panel.seed_threshold_mode.currentData() or not 0<=index<len(self.estimates):return
        _,estimated,effective=self.estimates[index]
        effective=self.seeds[index].correction or effective
        for spin,value in zip((self.panel.threshold_minimum,self.panel.threshold_maximum),effective):
            spin.blockSignals(True);spin.setValue(value);spin.blockSignals(False)
        self.panel.seed_estimate.setText(f'Seed {index+1} estimated range: {estimated[0]:.1f} to {estimated[1]:.1f}. Edit endpoints to correct this seed.')

    def current_buffer_context(self):
        item,_=self.owner.service.label()
        imaging=self.owner.tools.imaging
        return (id(item.values),imaging.catalog_revision,imaging.alignment_revision,self.owner.service.selected,
                self.owner.tools.fusion_intensity_stamp(self.owner.window.controller.active_cell_id()))

    def preview(self,point=None):
        if not self.enabled or self.running:return
        if point is None and not self.seeds:return
        self.timer.stop();self.running=True;self.failed=False
        owner,p=self.owner,self.panel;cell=owner.window.controller.active_cell_id();job=None
        try:
            if self.context and (self.context!=(owner.service.selected,owner.tools.source_id(cell)) or self.buffer_context!=self.current_buffer_context()):
                raise ValueError('Seed target changed; place new seeds')
            options=SmartSeedOptions(bool(p.seed_threshold_mode.currentData()),bool(p.seed_growth_mode.currentData()),
                p.seed_shape_strength.value(),sampling_diameter_mm=p.diameter.value() if p.seed_threshold_mode.currentData() else None)
            job=owner.tools.prepare_effect(cell,owner.threshold,kind='seeded3d',point=point,
                seed_voxel=self.seeds[0].voxel if point is None else None,smart_seed=options,
                erase=p.effect_operation.currentData(),scope=p.effect_scope.currentData(),
                slice_range=(p.slice_first.value()-1,p.slice_last.value()-1),
                connectivity=p.grow_connectivity.currentData(),min_contacts=p.grow_contacts.value(),max_volume_ml=p.grow_volume.value())
            self.context=(owner.service.selected,job.draft.target.source_id)
            self.buffer_context=self.current_buffer_context()
            if point is not None:
                if not p.seed_preview.isChecked():self.seeds=[]
                if job.request.seed not in [s.voxel for s in self.seeds]:self.seeds.append(PreviewSeed(job.request.seed))
            job=replace(job,request=replace(job.request,smart_seed=replace(options,seeds=tuple(self.seeds))))
            result=run_effect_task(owner.window,job.request)
            owner.tools.accept_effect(job,result)
            self.estimates=result.seed_estimates
            self.update_list()
            message=f'{len(result.indices):,} voxels / {result.physical_size:.3f} mL'
            if p.seed_preview.isChecked():
                p.effect_summary.setText('Preview: '+message+'. '+ ' '.join(result.warnings))
            else:
                owner.tools.apply_effect(cell);self.clear()
                p.effect_summary.setText('Applied: '+message+'. '+ ' '.join(result.warnings))
        except (ValueError,KeyError,MemoryError,OSError) as error:
            if job is None or owner.service.stroke is job.draft:owner.service.cancel_stroke()
            try:
                same_target = self.context == (owner.service.selected,owner.tools.source_id(cell))
            except (ValueError,KeyError):
                same_target = False
            if isinstance(error,EffectCancelled) or not same_target:
                self.clear()
            else:
                self.failed=True;self.update_list()
            p.effect_summary.setText(str(error))
        finally:
            self.running=False;owner.refresh();owner.tools.changed(preview=True)

    def update_list(self):
        p=self.panel;index=p.seed_list.currentRow()
        p.seed_list.blockSignals(True);p.seed_list.clear()
        for i,seed in enumerate(self.seeds):
            extra=''
            if self.panel.seed_threshold_mode.currentData() and i<len(self.estimates):
                lo,hi=seed.correction or self.estimates[i][2];extra=f' · {lo:.1f} to {hi:.1f}'
            p.seed_list.addItem(f'{i+1}: z/y/x {seed.voxel}{extra}')
        p.seed_list.setCurrentRow(min(index if index>=0 else len(self.seeds)-1,len(self.seeds)-1))
        p.seed_list.blockSignals(False);self.show_range(p.seed_list.currentRow())

    def accept(self):
        self.timer.stop()
        def apply():
            draft=self.owner.service.stroke
            if draft is None: raise ValueError("Generate a preview before accepting")
            count=len(draft.touched)
            volume=count*abs(np.linalg.det(draft.original.affine[:3,:3]))/1000
            self.owner.tools.apply_effect(self.owner.window.controller.active_cell_id())
            return count,volume
        applied=self.owner.run(apply)
        if applied is not None:
            self.panel.effect_summary.setText(f'Applied: {applied[0]:,} voxels / {applied[1]:.3f} mL')
        self.clear();self.owner.refresh()

    def refresh(self):
        if self.seeds and not self.running:
            try: stale=self.buffer_context!=self.current_buffer_context()
            except (ValueError,KeyError): stale=True
            if stale:
                self.owner.service.cancel_stroke();self.clear()
        draft=self.owner.service.stroke
        ready=self.enabled and draft is not None and draft.volume_context is not None and not draft.computing
        self.panel.smart_accept.setEnabled(ready)
        self.panel.smart_cancel.setEnabled(bool(self.seeds) or draft is not None)
        self.panel.seed_remove.setEnabled(bool(self.seeds) and not self.running)
        self.panel.seed_undo.setEnabled(bool(self.seeds) and not self.running)
        if self.seeds and draft is None and not self.running and not self.timer.isActive() and not self.failed:self.clear()
        if self.timer.isActive():self.update_list()

    def draw(self,painter,canvas,cell):
        if not self.seeds or self.running:return
        try:
            target=self.owner.tools.target(cell)
            if target.source_id!=self.context[1] or target.footprint is not None:return
            item,_=self.owner.service.label()
            plane=target.source_plane
            normal=np.cross(plane.row_step,plane.column_step);normal/=np.linalg.norm(normal)
            thickness=1/np.linalg.norm(np.linalg.inv(item.affine[:3,:3])@normal)
            painter.setPen(QPen(QColor('#ffdf63'),2))
            for i,seed in enumerate(self.seeds,1):
                world=item.affine[:3,:3]@np.array(seed.voxel[::-1])+item.affine[:3,3]
                row,col,distance=plane.pixel_coordinates(world)
                if distance<=thickness*.51:
                    point=canvas.image_to_widget(row,col)
                    painter.drawEllipse(point,5,5);painter.drawText(point.x()+7,point.y()-7,str(i))
        except (ValueError,KeyError):return
