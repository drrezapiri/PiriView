"""Compact CT/PET choices and explicit source calibration review."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QWidget,QFormLayout,QVBoxLayout,QComboBox,QDoubleSpinBox,
    QLineEdit,QCheckBox,QPushButton,QLabel,QDialog,QDialogButtonBox,QMessageBox,QSizePolicy,QScrollArea)
from piriview.quantification.clinical import ClinicalOptions
from piriview.quantification.registry import CT_METRICS,PET_METRICS,STANDARD_PET_METRICS
from piriview.imaging.calibration import QuantitativeCalibration


def number(low,high,value=0,decimals=3):
    field=QDoubleSpinBox();field.setRange(low,high);field.setDecimals(decimals);field.setValue(value)
    return field


class SourceRangeControls(QWidget):
    changed = Signal()

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.form = QFormLayout(self); self.form.setContentsMargins(0,0,0,0)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.enabled = QCheckBox(title); self.form.addRow(self.enabled)
        self.units = QComboBox(); self.units.addItem('Original source units', 'source'); self.units.addItem('SUVbw', 'SUVbw')
        self.low = number(-1e12,1e12,0); self.high = number(-1e12,1e12,10)
        self.form.addRow('Filter units', self.units)
        self.form.addRow('Minimum (inclusive)', self.low); self.form.addRow('Maximum (inclusive)', self.high)
        for field in (self.units,self.low,self.high):
            field.setMinimumWidth(0);field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.enabled.toggled.connect(self._changed)
        self.units.currentIndexChanged.connect(lambda *_: self.changed.emit())
        for field in (self.low,self.high): field.valueChanged.connect(lambda *_: self.changed.emit())
        self._changed()

    def _changed(self):
        for field in (self.units,self.low,self.high): self.form.setRowVisible(field,self.enabled.isChecked())
        self.changed.emit()

    def value(self):
        return (self.low.value(),self.high.value(),self.units.currentData()) if self.enabled.isChecked() else None

    def restore(self,value):
        self.enabled.setChecked(value is not None)
        if value:
            self.low.setValue(value[0]);self.high.setValue(value[1]);self.units.setCurrentIndex(self.units.findData(value[2]))

    def set_source(self,title,dataset):
        from piriview.core.quantities import value_unit_label
        unit = value_unit_label(dataset.value_semantics) if dataset else 'source values'
        self.enabled.setText(title + ' · optional range')
        self.enabled.setToolTip((dataset.description if dataset else title) + ': adds filtered statistics alongside whole-segmentation results.')
        self.units.setItemText(0,unit)
        # Material candidates cannot acquire an SUV meaning through range controls.
        experimental = dataset is not None and dataset.value_semantics.legacy_unvalidated
        self.units.model().item(1).setEnabled(not experimental)
        if experimental:
            self.units.setCurrentIndex(0)


class ClinicalControls(QWidget):
    changed=Signal()
    review=Signal()

    def __init__(self,parent=None):
        super().__init__(parent)
        form=QFormLayout(self);form.setContentsMargins(0,0,0,0)
        self.form=form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.ct=QCheckBox('Include CT range metrics');self.pet=QCheckBox('Include PET metrics')
        form.addRow(self.ct);form.addRow(self.pet)
        self.range=QComboBox()
        for name,bounds in (('Muscle range',(-29,150)),('VAT range',(-150,-50)),('SAT range',(-190,-30)),('Custom HU range',None)):
            self.range.addItem(name,bounds)
        self.low=number(-1e6,1e6,-29);self.high=number(-1e6,1e6,150)
        form.addRow('CT preset',self.range);form.addRow('HU minimum (inclusive)',self.low);form.addRow('HU maximum (inclusive)',self.high)
        self.rule=QComboBox()
        for name,key in (('Entire segmentation','selected_region'),('SUV at least…','absolute_suv'),('At least X% of the segmentation’s SUVmax','percent_max')):
            self.rule.addItem(name,key)
        self.threshold=number(0,1e6,2.5)
        form.addRow('PET uptake-volume selection',self.rule)
        self.rule_hint=QLabel();self.rule_hint.setWordWrap(True);form.addRow(self.rule_hint)
        form.addRow('SUV threshold',self.threshold)
        self.threshold.valueChanged.connect(self._rule_hint_update)
        self.primary=SourceRangeControls('Primary source');self.secondary=SourceRangeControls('Secondary source')
        form.addRow(self.primary);form.addRow(self.secondary)
        self.primary.changed.connect(self.changed);self.secondary.changed.connect(self.changed)
        self.secondary.hide()
        note=QLabel('Optional ranges add filtered results; whole-segmentation values stay available. The PET selection rule affects uptake volume and uptake × volume only.')
        note.setWordWrap(True);form.addRow(note)
        self.calibration_status=QLabel();self.calibration_status.setWordWrap(True);form.addRow(self.calibration_status)
        self.review_button=QPushButton('Series calibration…');form.addRow(self.review_button)
        from .icons import set_button_icon
        set_button_icon(self.review_button,'preferences')
        self.review_button.setToolTip('Review quantitative calibration attached to an original source series')
        self.review_button.clicked.connect(lambda *_: self.review.emit())
        self.range.currentIndexChanged.connect(self._range_changed)
        for field in (self.low,self.high,self.threshold):field.valueChanged.connect(lambda *_: self.changed.emit())
        for field in (self.ct,self.pet):field.toggled.connect(lambda *_: self.changed.emit())
        self.rule.currentIndexChanged.connect(self._rule_changed)
        for combo in (self.range,self.rule):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.ct.toggled.connect(self._visibility)
        self.pet.toggled.connect(self._visibility)
        self._visibility()

    def _visibility(self):
        for field in (self.range,self.low,self.high):self.form.setRowVisible(field,self.ct.isChecked())
        self.form.setRowVisible(self.rule,self.pet.isChecked())
        self.form.setRowVisible(self.threshold,self.pet.isChecked() and self.rule.currentData()!='selected_region')
        self.form.setRowVisible(self.rule_hint,self.pet.isChecked() and self.rule.currentData()!='selected_region')
        self._rule_hint_update()

    def _rule_hint_update(self):
        value=self.threshold.value()
        self.rule_hint.setText(f"At least {value:g}% of the segmentation’s SUVmax." if self.rule.currentData()=="percent_max" else f"SUV at least {value:g}.")
        self.rule.setToolTip(self.rule.currentText())

    def _rule_changed(self):
        percent=self.rule.currentData()=='percent_max'
        self.threshold.blockSignals(True)
        self.threshold.setRange(.001 if percent else 0,100 if percent else 1e6)
        self.threshold.setSuffix(' %' if percent else '')
        self.threshold.blockSignals(False)
        self.form.labelForField(self.threshold).setText('Percentage of SUVmax (%)' if percent else 'SUV threshold')
        self._visibility();self.changed.emit()

    def _range_changed(self):
        bounds=self.range.currentData()
        if bounds:
            self.low.setValue(bounds[0]);self.high.setValue(bounds[1])
        self.changed.emit()

    def options(self):
        return ClinicalOptions(self.low.value(),self.high.value(),self.range.currentText(),self.rule.currentData(),self.threshold.value(), primary_range=self.primary.value(), secondary_range=self.secondary.value() if not self.secondary.isHidden() else None)

    def extra_metrics(self):
        return (*(CT_METRICS if self.ct.isChecked() else ()),*(STANDARD_PET_METRICS if self.pet.isChecked() else ()))

    def restore(self, options, metrics):
        self.ct.setChecked(any(k in CT_METRICS for k in metrics));self.pet.setChecked(any(k in PET_METRICS for k in metrics))
        self.range.setCurrentIndex(max(0,self.range.findText(options.ct_name)))
        self.low.setValue(options.ct_low);self.high.setValue(options.ct_high)
        self.rule.setCurrentIndex(self.rule.findData(options.pet_region));self.threshold.setValue(options.pet_threshold)
        self.primary.restore(options.primary_range);self.secondary.restore(options.secondary_range)

    def set_sources(self,datasets):
        datasets=tuple(datasets)
        fusion=len(datasets)>1
        self.pet.setEnabled(True)
        self.pet.setToolTip('Add calibrated PET uptake statistics; unavailable calibration is reported explicitly')
        self.primary.set_source('Primary source' if fusion else 'Source',datasets[0] if datasets else None)
        self.secondary.setVisible(fusion)
        if fusion:self.secondary.set_source('Secondary source',datasets[1])
        self._visibility()
        self.set_source(datasets[0] if datasets else None)
        if fusion:
            self.calibration_status.setText('\n'.join(self._calibration_text(d) for d in datasets))

    @staticmethod
    def _calibration_text(dataset):
        calibration=getattr(dataset,'quantitative_calibration',None)
        name=dataset.description if dataset else 'Source'
        return name+': '+('calibration not established' if calibration is None else calibration.source_unit +
            (f' → SUVbw × {calibration.factor:.8g}; tracer {calibration.tracer}' if calibration.kind=='pet_suvbw' else ' verified'))

    def set_source(self,dataset):
        calibration=getattr(dataset,'quantitative_calibration',None)
        self.review_button.setEnabled(dataset is not None and hasattr(dataset,'volume'))
        self.calibration_status.setText('Calibration: not established' if calibration is None else
            f'Calibration: {calibration.source_unit}'+(f' → SUVbw × {calibration.factor:.8g}; tracer {calibration.tracer}' if calibration.kind=='pet_suvbw' else '')+'\n'+calibration.basis)


class CalibrationDialog(QDialog):
    def __init__(self,dataset,reviewer,parent=None):
        super().__init__(parent);self.setWindowTitle('Review quantitative source calibration');self.reviewer=reviewer
        self.calibration=None
        layout=QVBoxLayout(self)
        body=QWidget();form=QFormLayout(body)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(body)
        layout.addWidget(scroll)
        title=QLabel(dataset.description);title.setWordWrap(True);form.addRow('Source',title)
        self.kind=QComboBox()
        for title,key in (('Unknown / clear declaration','unknown'),('Verified CT HU','ct_hu'),('PET activity: Bq/mL → SUVbw','BQML'),('Verified source SUVbw','SUVbw')):
            modality = str(dataset.modality or '').upper()
            if modality == 'CT' and key in ('BQML', 'SUVbw') or modality in ('PT', 'PET') and key == 'ct_hu':
                continue
            self.kind.addItem(title,key)
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.kind.setMinimumContentsLength(18)
        form.addRow('Original pixel values',self.kind)
        self.weight=number(0,1000);self.dose=number(0,1e7,decimals=6);self.half=number(0,1e10);self.elapsed=number(0,604800)
        form.addRow('Patient weight (kg)',self.weight);form.addRow('Net administered dose (MBq)',self.dose)
        form.addRow('Radionuclide half-life (s)',self.half)
        self.decay=QComboBox();self.decay.addItems(['START','ADMIN']);form.addRow('Pixel decay reference',self.decay)
        form.addRow('Injection → pixel reference (s)',self.elapsed)
        self.tracer=QComboBox();self.tracer.addItems(['unknown','FDG','other']);form.addRow('Confirmed tracer',self.tracer)
        self.note=QLineEdit();self.note.setMaxLength(512);form.addRow('Source / evidence note',self.note)
        self.confirm=QCheckBox('Verified')
        layout.addWidget(self.confirm)
        help=QLabel('Confirm that source units and inputs were verified against acquisition records. Use only a verified static scalar image. Bq/mL must already be attenuation and decay corrected. START: enter injection-to-image-reference seconds. ADMIN: use zero seconds. Unknown counts, missing times and dynamic frames cannot be converted by guessing. Original pixels remain unchanged.')
        help.setWordWrap(True);form.addRow(help)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        current=dataset.quantitative_calibration
        if current:
            self.kind.setCurrentIndex(max(0, self.kind.findData('ct_hu' if current.kind=='ct_hu' else current.source_unit)))
            self.weight.setValue(current.weight_kg);self.dose.setValue(current.dose_bq/1e6);self.half.setValue(current.half_life_s)
            self.elapsed.setValue(current.elapsed_s);self.decay.setCurrentText(current.decay_reference);self.tracer.setCurrentText(current.tracer);self.note.setText(current.basis)
        self.kind.currentIndexChanged.connect(self._update);self.decay.currentIndexChanged.connect(self._update);self._update()
        for label in body.findChildren(QLabel):
            label.setWordWrap(True)
        for field in body.findChildren(QComboBox)+body.findChildren(QDoubleSpinBox)+body.findChildren(QLineEdit):
            field.setMinimumWidth(0)
            field.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.resize(610,650)

    def _update(self):
        bqml=self.kind.currentData()=='BQML'
        for field in (self.weight,self.dose,self.half,self.decay):field.setEnabled(bqml)
        self.elapsed.setEnabled(bqml and self.decay.currentText()=='START')
        self.tracer.setEnabled(self.kind.currentData() in ('BQML','SUVbw'))

    def value(self):
        kind=self.kind.currentData()
        if kind=='unknown':return None
        if not self.confirm.isChecked():raise ValueError('Verify the source units and calibration inputs before applying.')
        if kind=='ct_hu':return QuantitativeCalibration('ct_hu',self.note.text(),self.reviewer)
        if kind=='SUVbw':return QuantitativeCalibration('pet_suvbw',self.note.text(),self.reviewer,'SUVbw',tracer=self.tracer.currentText())
        return QuantitativeCalibration('pet_suvbw',self.note.text(),self.reviewer,'BQML',self.weight.value(),self.dose.value()*1e6,
            self.half.value(),self.elapsed.value() if self.decay.currentText()=='START' else 0.,self.decay.currentText(),self.tracer.currentText())

    def _accept(self):
        try:self.calibration=self.value()
        except ValueError as error:
            QMessageBox.warning(self,'Calibration',str(error));return
        self.accept()


def review_series_calibration(controller,dataset_id,parent=None):
    from piriview.imaging.models import LoadedImageDataset
    dataset=controller.imaging.loaded_dataset(dataset_id)
    if not isinstance(dataset,LoadedImageDataset):
        QMessageBox.information(parent,'Series calibration','Open this original scalar series before reviewing its calibration.')
        return
    if dataset.value_semantics.legacy_unvalidated:
        QMessageBox.information(parent, 'Legacy scalar export',
                                'Source units are unvalidated. No calibration can be assigned.')
        return
    dialog=CalibrationDialog(dataset,controller.current_user.user_id,parent)
    try:
        if dialog.exec()==QDialog.DialogCode.Accepted:
            try:controller.set_quantitative_calibration(dataset_id,dialog.calibration)
            except ValueError as error:QMessageBox.warning(parent,'Series calibration',str(error))
    finally:dialog.deleteLater()
