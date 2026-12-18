"""STAT-11 Qt controls and saved source calibration/analysis round trip."""
from dataclasses import replace
import pytest
from PySide6.QtWidgets import QDialog, QScrollArea, QLabel
from test_import_ui import app,viewer
from test_statistics_palette import open_pair,wait_for_statistics
from test_project import save,reload_into
from piriview.imaging.calibration import QuantitativeCalibration
from piriview.quantification.clinical import ClinicalOptions
from piriview.quantification.registry import CT_METRICS
from piriview.ui.statistics_clinical import CalibrationDialog


@pytest.mark.parametrize("font_size", [10, 16])
def test_calibration_review_requires_explicit_inputs(app,viewer,tmp_path,font_size):
    identity=open_pair(viewer,tmp_path);dataset=viewer.controller.imaging.loaded_dataset(identity)
    dialog=CalibrationDialog(dataset,'tester')
    dialog.setStyleSheet(f"QWidget {{ font-size: {font_size}pt; }}")
    try:
        dialog.kind.setCurrentIndex(dialog.kind.findData('BQML'))
        with pytest.raises(ValueError):dialog.value()
        dialog.confirm.setChecked(True);dialog.note.setText('Acquisition record')
        with pytest.raises(ValueError):dialog.value()
        dialog.weight.setValue(70);dialog.dose.setValue(350);dialog.half.setValue(3600);dialog.elapsed.setValue(3600)
        assert dialog.value().factor==pytest.approx(.0004)
        dialog.decay.setCurrentText('ADMIN')
        assert dialog.value().factor==pytest.approx(.0002)
        dialog.show();app.processEvents()
        assert dialog.width()<900
        assert dialog.confirm.width()>=dialog.confirm.minimumSizeHint().width()
        scroll=dialog.findChild(QScrollArea)
        assert scroll.horizontalScrollBar().maximum()==0
        assert all(label.width()>0 for label in scroll.widget().findChildren(QLabel))
    finally:dialog.close();dialog.deleteLater()


def test_ct_pack_controls_presets_and_project_reopen(app,viewer,tmp_path):
    identity=open_pair(viewer,tmp_path);c=viewer.controller;p=viewer.statistics_palette
    before=viewer.navigation.workspace_snapshot()
    calibration=QuantitativeCalibration('ct_hu','Verified source header','tester')
    c.set_quantitative_calibration(identity,calibration)
    viewer.tool_palettes.select('stats');p.metric_checks[identity]['ct_range_count'].setChecked(True)
    p.clinical.range.setCurrentIndex(3);p.clinical.low.setValue(30);p.clinical.high.setValue(40)
    p.calculate();wait_for_statistics(app,viewer)
    result=p.last_result;assert result is not None,p.status.text()
    assert next(r for r in result.metrics if r.metric_id=='ct_range_count').value>0
    assert result.spec.sources[0].semantics.unit_code=='HU'
    preset=c.statistics.save_preset('CT custom','volume','z',0,0,False,c.current_user,metric_ids=CT_METRICS,clinical_options=p.clinical.options().record())
    p._refresh_presets();p.presets.setCurrentIndex(p.presets.findData(preset.preset_id));p._apply_preset()
    assert p._bindings()[0].clinical.options.ct_low==30
    path=tmp_path/'clinical.piriview';save(c,path);reload_into(c,path)
    assert c.imaging.loaded_dataset(identity).quantitative_calibration==calibration
    assert c.statistics.archive.records[0].result.result_digest==result.result_digest
    assert c.statistics.freshness(result.run_id)=='current'
    assert viewer.navigation.workspace_snapshot()==before
    c.set_quantitative_calibration(identity,None)
    save(c,path);reload_into(c,path)
    assert c.imaging.loaded_dataset(identity).quantitative_calibration is None
    assert c.statistics.freshness(result.run_id)!='current'


def test_clinical_controls_emit_changes_without_qt_argument_errors(app):
    from PySide6.QtTest import QSignalSpy
    from piriview.ui.statistics_clinical import ClinicalControls
    controls=ClinicalControls();changed=QSignalSpy(controls.changed);review=QSignalSpy(controls.review)
    controls.ct.setChecked(True);controls.low.setValue(-28);controls.rule.setCurrentIndex(1)
    assert changed.count()==3
    controls.review_button.click();assert review.count()==1
    controls.deleteLater()
