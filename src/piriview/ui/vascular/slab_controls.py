"""Compact VASC slab controls; domain settings and history stay with existing owners."""
from dataclasses import replace
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QSlider,QToolButton,QDoubleSpinBox
from .section import ToolSection
from piriview.ui.icons import set_button_icon
from piriview.vascular.slab import SLAB_MODES, automatic_thickness, THICKNESS_LIMITS


class SlabControls(QObject):
    def __init__(self,presenter,layout):
        super().__init__(presenter)
        self.presenter=presenter
        self.gesture=None
        self.widget=QWidget();column=QVBoxLayout(self.widget)
        column.setContentsMargins(0,0,0,0);column.setSpacing(3)
        row=QHBoxLayout();row.addWidget(QLabel('Slab'))
        self.mode=QComboBox();self.mode.setAccessibleName('CPR slab compositing')
        for label,value in zip(('Thin','MIP','MinIP','Average'),SLAB_MODES):self.mode.addItem(label,value)
        row.addWidget(self.mode);column.addLayout(row)
        self.note=QLabel();self.note.setWordWrap(True);column.addWidget(self.note)
        self.thickness=QWidget();body=QVBoxLayout(self.thickness);body.setContentsMargins(0,0,0,0);body.setSpacing(3)
        row=QHBoxLayout();self.slider=QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(50,4000);self.slider.setSingleStep(50);self.slider.setPageStep(200)
        self.slider.setAccessibleName('CPR slab thickness')
        self.slider.setToolTip('Total centered thickness; keyboard step 0.5 mm')
        row.addWidget(self.slider)
        self.auto=QToolButton();self.auto.setText('Automatic slab thickness');set_button_icon(self.auto,'reset',icon_only=True)
        row.addWidget(self.auto);body.addLayout(row)
        self.readout=QLabel();body.addWidget(self.readout)
        self.advanced=ToolSection('Advanced slab settings',body,False)
        self.exact=QDoubleSpinBox();self.exact.setRange(*THICKNESS_LIMITS);self.exact.setDecimals(2)
        self.exact.setSingleStep(.1);self.exact.setSuffix(' mm');self.exact.setAccessibleName('Exact total slab thickness')
        self.exact.setKeyboardTracking(False);self.advanced.content.addWidget(self.exact)
        column.addWidget(self.thickness);layout.addWidget(self.widget)
        self.mode.currentIndexChanged.connect(self.select_mode)
        self.slider.valueChanged.connect(lambda value:self.set_thickness(value/100))
        self.exact.valueChanged.connect(self.set_thickness)
        self.auto.clicked.connect(lambda:self.set_thickness(None))
        self.slider.sliderPressed.connect(self.begin)
        self.slider.sliderReleased.connect(self.finish)
        self.slider.installEventFilter(self)

    def view(self):
        return self.presenter.service.view(self.presenter.controller.active_cell_id())

    def select_mode(self,index):
        view=self.view()
        if view is not None and view.kind in ('straightened','stretched'):
            self.presenter.change(view.cell_id,slab=replace(view.slab,mode=self.mode.itemData(index)))

    def set_thickness(self,value):
        view=self.view()
        if view is not None and view.kind in ('straightened','stretched'):
            if self.gesture is not None and self.gesture[0]!=view.cell_id:self.finish()
            self.presenter.change(view.cell_id,slab=replace(view.slab,thickness_mm=value))

    def begin(self):
        view=self.view();service=self.presenter.service
        if view is not None and service.editing is None:
            self.gesture=(view.cell_id,service.annotations.case_id)
            service.begin_edit()

    def finish(self):
        gesture,self.gesture=self.gesture,None
        if gesture is not None and gesture[1]==self.presenter.service.annotations.case_id:
            self.presenter.service.end_edit()
            self.presenter.controller.notify_vascular_changed()

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.Hide,QEvent.Type.FocusOut):self.finish()
        return False

    def refresh(self,view,source,allowed):
        if self.gesture is not None and (view is None or self.gesture[0]!=view.cell_id):self.finish()
        supported=view is not None and view.kind in ('straightened','stretched')
        projected=view is not None and view.kind=='projected'
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(self.mode.findData(view.slab.mode if supported else 'thin'))
        self.mode.setEnabled(supported and allowed);self.mode.blockSignals(False)
        self.note.setText('Projected CPR is Thin only; slab preferences retained.' if projected else '')
        self.note.setVisible(projected)
        thick=supported and view.slab.mode!='thin'
        self.thickness.setVisible(thick)
        self.thickness.setEnabled(allowed)
        if supported and source is not None:
            value=automatic_thickness(source) if view.slab.thickness_mm is None else view.slab.thickness_mm
            self.slider.blockSignals(True);self.exact.blockSignals(True)
            self.slider.setValue(round(value*100));self.exact.setValue(value)
            self.slider.blockSignals(False);self.exact.blockSignals(False)
            self.readout.setText(f'{value:g} mm total · '+('Automatic' if view.slab.thickness_mm is None else 'Manual'))
