from dataclasses import replace
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QListWidgetItem
from test_import_ui import app, viewer
from test_batch_ui import populate_batch
from piriview.batch.statistics import StatisticsPlan
from piriview.ui.batch_statistics import BatchStatisticsDialog
from piriview.ui.batch_statistics_options import CalculationOptionsDialog
from piriview.quantification.clinical import ClinicalOptions
from piriview.quantification.export_profile import StatisticsExportProfile


def test_calculation_controls_presets_and_saved_result_export(app,viewer,tmp_path,monkeypatch):
    cases=populate_batch(viewer,tmp_path);errors=[]
    monkeypatch.setattr(QMessageBox,'warning',lambda *a:errors.append(a[-1]))
    dialog=BatchStatisticsDialog(viewer.batch_actions,tuple(c.case_id for c in cases),viewer)
    original=dialog.plan()
    def configure(options):
        options.automatic.setChecked(False)
        for key,box in options.metrics.fields.items():box.setChecked(key in ('mean','region_count'))
        options.bins.setValue(12)
        options.clinical.primary.enabled.setChecked(True)
        options.clinical.primary.low.setValue(0);options.clinical.primary.high.setValue(1000)
        options.accept()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(CalculationOptionsDialog,'exec',configure)
    dialog.configure_calculation()
    configured=dialog.plan()
    assert configured.metric_ids==('region_count','mean')
    assert configured.histogram_bins==12 and not configured.automatic_metrics
    assert ClinicalOptions.from_record(configured.clinical_options).primary_range==(0.,1000.,'source')
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**k:(str(tmp_path/'calc.json'),'Statistics preset (*.json)'))
    dialog.save_calculation_preset()
    dialog.apply_plan(original)
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a,**k:(str(tmp_path/'calc.json'),'Statistics preset (*.json)'))
    dialog.load_calculation_preset();assert dialog.plan()==configured
    before=viewer.controller.project_stamp();dialog.run_new();assert not errors,errors
    assert viewer.controller.project_stamp()==before
    assert dialog.export_options.metrics.count()>2
    profile=StatisticsExportProfile(('mean',),('Results',),('Case','Label name'),True,'per_case','csv_zip')
    dialog.export_options.restore(profile);assert dialog.export_options.value()==profile
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**k:(str(tmp_path/'export.json'),'Statistics preset (*.json)'))
    dialog.export_options.save()
    dialog.export_options.restore(StatisticsExportProfile())
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a,**k:(str(tmp_path/'export.json'),'Statistics preset (*.json)'))
    dialog.export_options.load();assert dialog.export_options.value()==profile
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**k:(str(tmp_path/'per-case'),'New folder (*)'))
    dialog.export()
    assert len(list((tmp_path/'per-case').glob('case_*.zip')))==3 and not errors,errors
    dialog.close();dialog.deleteLater()


def test_loaded_channel_order_preserves_range_meaning_and_missing_export_choices(app,viewer,tmp_path):
    cases=populate_batch(viewer,tmp_path)
    dialog=BatchStatisticsDialog(viewer.batch_actions,tuple(c.case_id for c in cases),viewer)
    dialog.channels.addItem(QListWidgetItem('pet'))
    plan=replace(dialog.plan(),channels=('pet','image'),clinical_options=ClinicalOptions(primary_range=(2.,10.,'SUVbw')).record())
    dialog.apply_plan(plan)
    assert dialog.plan()==plan
    options=CalculationOptionsDialog(plan,dialog)
    assert 'pet' in options.clinical.primary.enabled.text() and 'image' in options.clinical.secondary.enabled.text()
    options.accept();assert options.values[1].primary_range==(2.,10.,'SUVbw')
    profile=StatisticsExportProfile(('median',))
    dialog.export_options.restore(profile);dialog.export_options.set_available(('mean',))
    assert dialog.export_options.value()==profile
    assert any('not recorded' in dialog.export_options.metrics.item(i).text() for i in range(dialog.export_options.metrics.count()))
    options.deleteLater()
    from piriview.quantification.history import AnalysisPreset
    from piriview.quantification.registry import DIMENSION_METRICS, DISTRIBUTION_METRICS
    from piriview.core.provenance import Attribution
    legacy=AnalysisPreset('legacy','Legacy dimensions','volume','z',0,0,True,Attribution.capture(viewer.controller.current_user),include_distribution=False)
    legacy_options=CalculationOptionsDialog(replace(plan,preset=legacy),dialog)
    selection=legacy_options.metrics.selection()
    assert set(DIMENSION_METRICS)<=set(selection) and not set(DISTRIBUTION_METRICS)&set(selection)
    legacy_options.deleteLater();dialog.close();dialog.deleteLater()
