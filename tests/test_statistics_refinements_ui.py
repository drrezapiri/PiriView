"""Visible fusion auto-selection, authoritative toggles and series-owned calibration."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QMenu,QScrollArea
from test_import_ui import app,viewer
from test_statistics_palette import open_pair,wait_for_statistics
from test_project import save,reload_into
from piriview.imaging.calibration import QuantitativeCalibration
from piriview.quantification.registry import PET_METRICS
from piriview.ui.statistics_clinical import CalibrationDialog
from test_statistics_refinements import fusion_pair


def test_series_menu_calibration_action_uses_clicked_series(app,viewer,tmp_path,monkeypatch):
    identity=open_pair(viewer,tmp_path);c=viewer.controller
    original=c.imaging.loaded_dataset(identity).volume.copy()
    calibration=QuantitativeCalibration('pet_suvbw','Verified acquisition','tester','SUVbw',tracer='other')
    opened=[]
    def accept(self):
        opened.append(self.windowTitle());self.calibration=calibration
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(CalibrationDialog,'exec',accept)
    class Menu(QMenu):
        def exec(self,*args):
            return next(action for action in self.actions() if action.text()=='Quantitative calibration…')
    monkeypatch.setattr('piriview.ui.series_details.QMenu',Menu)
    item=next(viewer.series_list.item(i) for i in range(viewer.series_list.count()) if viewer.series_list.item(i).data(Qt.ItemDataRole.UserRole)==identity)
    before=viewer.navigation.workspace_snapshot()
    viewer.series_list._show_context_menu(viewer.series_list.visualItemRect(item).center())
    assert opened
    assert c.imaging.loaded_dataset(identity).quantitative_calibration==calibration
    assert np.array_equal(c.imaging.loaded_dataset(identity).volume,original)
    assert viewer.navigation.workspace_snapshot()==before
    destination=tmp_path/'series_calibration.piriview';save(c,destination);reload_into(c,destination)
    assert c.imaging.loaded_dataset(identity).quantitative_calibration==calibration


def test_unchecking_pet_removes_rows_even_when_preferences_include_pet(app,viewer,tmp_path):
    identity=open_pair(viewer,tmp_path);c=viewer.controller;p=viewer.statistics_palette
    c.set_quantitative_calibration(identity,QuantitativeCalibration('pet_suvbw','Verified source','tester','SUVbw'))
    c.set_user_preferences(replace(c.user_preferences(),statistics_metrics=('mean','suvbw_mean')))
    assert p.metric_checks[identity]['suvbw_mean'].isChecked()
    p.calculate();wait_for_statistics(app,viewer)
    assert any(m.metric_id=='suvbw_mean' for m in p.last_result.metrics)
    for key,check in p.metric_checks[identity].items():
        if key in PET_METRICS:check.setChecked(False)
    assert p.last_result is None
    assert p.calculate_button.isEnabled()
    p.calculate();wait_for_statistics(app,viewer)
    assert not any(m.metric_id in PET_METRICS for m in p.last_result.metrics)
    from piriview.quantification.clinical import ClinicalOptions
    preset=c.statistics.save_preset('Legacy PET','volume','z',0,0,False,c.current_user,
        metric_ids=('suvbw_mean','suvbw_peak'),clinical_options=ClinicalOptions(method='clinical_v1').record())
    p._refresh_presets();p.presets.setCurrentIndex(p.presets.findData(preset.preset_id));p._apply_preset()
    assert p._bindings()[0].clinical.options.method=='clinical_v2'


def test_fusion_selected_explicitly_includes_sources_and_independent_filters(app,viewer):
    # Adopt immutable test owners through the public workspace restore boundary.
    imaging,segmentation,nav,fusion=fusion_pair()
    c=viewer.controller
    c.imaging.adopt_workspace(imaging)
    c.segmentation.commit(segmentation.maps(),replace_workspace=True)
    c.assign_series_to_cell(fusion.dataset_id,cell_id=0);c.select_cell(0)
    p=viewer.statistics_palette;c.segmentation.select(('seg',1));p.refresh(reset_inputs=True)
    assert p.source.currentData()==fusion.dataset_id
    assert p.metric_checks['target']['suvbw_mean'].isChecked()
    p.clinical.set_sources((c.imaging.loaded_dataset('image'),c.imaging.loaded_dataset('target')))
    p.clinical.primary.enabled.setChecked(True);p.clinical.primary.low.setValue(3);p.clinical.primary.high.setValue(7)
    p.clinical.secondary.enabled.setChecked(True);p.clinical.secondary.units.setCurrentIndex(1)
    p.clinical.secondary.low.setValue(105);p.clinical.secondary.high.setValue(110)
    for checks in p.metric_checks.values():
        checks['filtered_count'].setChecked(True)
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    assert len(p.last_result.spec.sources)==2
    assert len(p.last_result.histograms)==2
    assert p.table.headerItem().text(0)=='Source'
    assert p.table.topLevelItem(0).text(0)=='Original'
    assert 'Original' in p.result_context.text() and 'Target' in p.result_context.text()
    assert p.clinical.rule.itemText(2)=='At least X% of the segmentation’s SUVmax'
    p.clinical.rule.setCurrentIndex(2)
    assert p.clinical.threshold.maximum()==100 and p.clinical.threshold.suffix()==' %'
    assert p.last_result is None
    preset=c.statistics.save_preset('Fusion ranges','volume','z',0,0,False,c.current_user,
        metric_ids=tuple(m.metric_id for m in p._bindings()[0].volume.metrics),clinical_options=p.clinical.options().record())
    p.clinical.primary.enabled.setChecked(False);p.clinical.secondary.enabled.setChecked(False)
    p._refresh_presets();p.presets.setCurrentIndex(p.presets.findData(preset.preset_id));p._apply_preset()
    assert p._bindings()[0].clinical.source_range==(3.,7.,'source')
    assert p._bindings()[1].clinical.source_range==(105.,110.,'SUVbw')
