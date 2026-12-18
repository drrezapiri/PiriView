"""Compact Lung cutoff intentions and transient active-cell presentation."""
import numpy as np
from PySide6.QtCore import Qt, QTimer, QRectF, QSignalBlocker
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QGroupBox, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QDoubleSpinBox, QCheckBox, QPushButton
from piriview.app import lung_perfusion as app
from piriview.segmentation import perfusion
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon
from piriview.ui.vascular.tracking_worker import TrackingWorker


def range_job(source, request, cancel, progress):
    return perfusion.intensity_range(source,cancel)


def slice_job(source, target, cancel, progress):
    _,plane,shape,transform=target
    return perfusion.preview_slice(source,plane,shape,transform,cancel)


class CutoffInput(QDoubleSpinBox):
    def textFromValue(self,value):
        return f'{value:.9g}'


class LungSegmentation(QGroupBox):
    def __init__(self, context, parent):
        super().__init__('Segmentation',parent)
        self.context=context
        self.active=False
        self.preview_suspended=False
        self.source=self.range=self.target=self.samples=self.image=None
        self.highlight=False
        layout=QVBoxLayout(self)
        layout.setContentsMargins(6,6,6,6);layout.setSpacing(4)
        self.message=QLabel('Load a masked Fusion to generate perfusion labels.')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        limits=QHBoxLayout()
        self.minimum,self.maximum=QLabel('—'),QLabel('—')
        self.slider=QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0,1000000);self.slider.setTracking(True)
        self.slider.setAccessibleName('Perfusion cutoff slider')
        limits.addWidget(self.minimum);limits.addWidget(self.slider,1);limits.addWidget(self.maximum)
        layout.addLayout(limits)
        row=QHBoxLayout();row.addWidget(QLabel('Cutoff'))
        self.cutoff=CutoffInput();self.cutoff.setDecimals(12)
        self.cutoff.setKeyboardTracking(False);self.cutoff.setAccessibleName('Perfusion cutoff')
        row.addWidget(self.cutoff);layout.addLayout(row)
        self.preview=QCheckBox('Preview');self.preview.setToolTip('Flash candidate defects yellow in the active view (0.25 s on / 0.25 s off).')
        layout.addWidget(self.preview)
        self.generate=QPushButton('Segmentation generation');set_button_icon(self.generate,'segment')
        self.generate.setToolTip('Create independent Perfusion defect and Normal perfusion labels across the eligible 3D lung region.')
        layout.addWidget(self.generate)
        self.range_worker=TrackingWorker(self.range_ready,self,range_job)
        self.preview_worker=TrackingWorker(self.slice_ready,self,slice_job)
        self.debounce=QTimer(self);self.debounce.setSingleShot(True);self.debounce.setInterval(25)
        self.debounce.timeout.connect(self.update_preview)
        self.flash=QTimer(self);self.flash.setInterval(250);self.flash.timeout.connect(self.toggle_flash)
        self.slider.valueChanged.connect(self.slider_changed)
        self.cutoff.valueChanged.connect(self.cutoff_changed)
        self.preview.toggled.connect(self.preview_changed)
        self.generate.clicked.connect(self.generate_result)
        self.set_ready(False)

    def set_ready(self,ready):
        for widget in (self.slider,self.cutoff,self.preview,self.generate):widget.setEnabled(ready)

    def refresh(self):
        if not self.active:return
        try:
            source=app.capture(self.context.controller,self.context.current_lung_fusion())
            if self.source is not None and app.source_key(source)==app.source_key(self.source):return
            self.invalidate()
            self.source=source
            self.message.setText('Measuring eligible Overlay values…')
            self.range_worker.submit(source,None)
        except (ValueError,KeyError,TypeError) as error:
            self.invalidate();self.message.setText(str(error) or "Cancelled; no segmentation published.")

    def invalidate(self):
        self.range_worker.cancel();self.preview_worker.cancel();self.debounce.stop();self.flash.stop()
        self.preview.setChecked(False)
        self.clear_overlay()
        self.source=self.range=self.target=self.samples=None
        self.set_ready(False)
        self.minimum.setText('—');self.maximum.setText('—')

    def valid(self):
        if not self.active or self.source is None:return False
        try:
            current=app.capture(self.context.controller,self.context.current_lung_fusion())
            return app.source_key(current)==app.source_key(self.source)
        except (ValueError,KeyError):return False

    def range_ready(self,generation,kind,value):
        if not self.valid():return
        if kind=='error':
            self.invalidate();self.message.setText(value or 'Range calculation cancelled. Reload the masked Fusion to retry.');return
        if kind!='result':return
        self.range=value
        low,high=value
        semantics=self.source.overlay.value_semantics
        unit=' '+semantics.unit_label if semantics.unit_code!='source_value' else ''
        self.minimum.setText(f'{low:.9g}');self.maximum.setText(f'{high:.9g}')
        self.minimum.setToolTip(f'Minimum eligible value: {low:.17g}{unit}')
        self.maximum.setToolTip(f'Maximum eligible value: {high:.17g}{unit}')
        with QSignalBlocker(self.cutoff):
            self.cutoff.setRange(low,high);self.cutoff.setValue(low)
            self.cutoff.setSingleStep(max((high-low)/1000,1e-12));self.cutoff.setSuffix(unit)
        with QSignalBlocker(self.slider):self.slider.setValue(0)
        self.message.setText('≤ cutoff: defect; > cutoff: normal.')
        self.set_ready(True)

    def slider_changed(self,value):
        if self.range is None:return
        low,high=self.range
        self.cutoff.setValue(low+(high-low)*value/self.slider.maximum())

    def cutoff_changed(self,value):
        if self.range is None:return
        low,high=self.range
        with QSignalBlocker(self.slider):self.slider.setValue(round((value-low)/(high-low)*self.slider.maximum()) if high>low else 0)
        # A running slice samples values independent of cutoff. Reuse its latest
        # result; dragging never launches full-volume classification.
        self.clear_overlay()
        if self.preview.isChecked() and not self.debounce.isActive():self.debounce.start()

    def suspend_preview(self,suspended):
        self.preview_suspended=suspended
        self.preview_changed(self.preview.isChecked())

    def preview_changed(self,enabled):
        self.preview_worker.cancel();self.debounce.stop();self.flash.stop();self.clear_overlay()
        if enabled and not self.preview_suspended:self.debounce.start()

    def clear_overlay(self):
        self.image=None
        for viewport in self.context.viewports:viewport.image_label.set_annotation_layer('lung-perfusion',None)

    def navigation_changed(self):
        self.clear_overlay()
        if self.preview.isChecked():
            self.preview_worker.cancel()
            if not self.debounce.isActive():self.debounce.start()

    def update_preview(self):
        if self.preview_suspended or not self.preview.isChecked() or not self.valid():
            self.clear_overlay();return
        try:
            target=app.preview_target(self.context.controller,self.source)
            if target==self.target and self.samples is not None:
                self.paint_samples();return
            self.target=target;self.samples=None
            self.preview_worker.submit(self.source,target)
        except ValueError as error:
            self.clear_overlay();self.message.setText(str(error) or "Cancelled; no segmentation published.")

    def slice_ready(self,generation,kind,value):
        if self.preview_suspended or not self.preview.isChecked() or not self.valid():return
        if kind=='error':self.message.setText(value);return
        if kind=='result':
            if app.preview_target(self.context.controller,self.source)!=self.target:return
            self.samples=value;self.paint_samples()

    def paint_samples(self):
        if self.preview_suspended or self.samples is None:return
        candidate=np.isfinite(self.samples)&(self.samples<=self.cutoff.value())
        rgba=np.zeros((*candidate.shape,4),np.uint8)
        rgba[candidate]=(255,255,0,190)
        self.image=QImage(rgba.data,rgba.shape[1],rgba.shape[0],rgba.strides[0],QImage.Format.Format_RGBA8888).copy()
        self.highlight=True
        self.context.viewports[self.target[0]].image_label.set_annotation_layer('lung-perfusion',self.draw)
        self.flash.start()

    def draw(self,painter,canvas):
        if not self.highlight or self.image is None:return
        painter.save();painter.setWorldTransform(canvas.image_transform())
        painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform,False)
        painter.drawImage(QRectF(-.5,-.5,self.image.width(),self.image.height()),self.image)
        painter.restore()

    def toggle_flash(self):
        self.highlight=not self.highlight
        if self.target is not None:self.context.viewports[self.target[0]].image_label.update()

    def generate_result(self):
        try:
            if not self.valid() or self.range is None:raise ValueError('Load a valid masked Fusion and wait for its intensity range.')
            source=app.capture(self.context.controller,self.context.current_lung_fusion())
            cutoff=self.cutoff.value()
            self.preview.setChecked(False)
            result,cancel=run_batch_task(self,'Generating perfusion segmentation…',
                lambda cancel,progress:(perfusion.generate(source,cutoff,cancel,progress),cancel),
                with_progress=True,title='Lung Perfusion')
            if cancel.is_set():raise ValueError('Cancelled; no segmentation published.')
            if not self.active or self.context.current_lung_fusion()!=source.fusion_id:
                raise ValueError('The Lung workspace changed; no segmentation published.')
            app.publish(self.context.controller,source,result)
            self.message.setText('Created Perfusion defect and Normal perfusion. Edit/save/export in the Segmentation Palette.')
        except Exception as error:
            self.message.setText(str(error) or "Cancelled; no segmentation published.")

    def activate(self):
        self.active=True;self.refresh()

    def deactivate(self):
        self.active=False;self.invalidate()

    def shutdown(self):
        self.deactivate();self.range_worker.stop();self.preview_worker.stop()
