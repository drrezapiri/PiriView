"""STAT-UI-A acceptance: source-bound setup, frozen geometry and owned execution."""
from dataclasses import replace
import json
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog
from test_import_ui import app, viewer
from test_statistics_palette import open_pair, wait_for_statistics
from test_statistics_refinements import fusion_pair
from piriview.core.events import ViewerEvent
from piriview.core.quantities import ValueSemantics
from piriview.app.statistics_setup import regions_for, metric_choices, metric_profile
from piriview.imaging.calibration import QuantitativeCalibration
from piriview.segmentation.models import SegmentLabel, SegmentAssociation
from piriview.measurements.models import RoiAnnotation, MeasurementView, MeasurementDisplay
from piriview.measurements.recall import geometry_for_view
from piriview.quantification.history import requests_for
from piriview.project.statistics import encode_archive, decode_archive


def choose(selector, identities):
    for i in range(selector.items.count()):
        item = selector.items.item(i)
        item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) in identities else Qt.CheckState.Unchecked)


def opened(viewer, tmp_path):
    identity = open_pair(viewer, tmp_path)
    c = viewer.controller
    item = c.segmentation.maps()[0]
    selected = (item.segmentation_id, item.labels[0].value)
    c.segmentation.select(selected)
    viewer.tool_palettes.select('stats')
    p = viewer.statistics_palette
    p.refresh(reset_inputs=True)
    return c, p, identity, selected


def add_roi(c, source, identity='roi', index=0, orientation='axial'):
    view = MeasurementView(orientation, index, display=MeasurementDisplay())
    plane = geometry_for_view(c.imaging.loaded_dataset(source), view)
    points = tuple(plane.geometry.patient_point(y, x) for y, x in ((0, 0), (0, 2), (1, 2), (1, 0)))
    item = RoiAnnotation(identity, source, identity, plane, points, view=view)
    c.measurements.put(item)
    return item


def test_default_priority_no_fallback_and_no_region_run(app, viewer, tmp_path):
    c, p, source, selected = opened(viewer, tmp_path)
    add_roi(c, source)
    c.measurements.select('roi')
    p._resolve_regions(defaults=True);p._extent_changed()
    assert p.segments.selected() == (selected,)
    assert p.region_kind.currentData() == 'segments'
    c.segmentation.select(None)
    p._resolve_regions(defaults=True);p._extent_changed()
    assert p.region_kind.currentData() == 'measurement' and p.rois.selected() == ('roi',)
    c.measurements.select(None)
    p._resolve_regions(defaults=True);p._extent_changed()
    assert not p.segments.selected() and not p.rois.selected()
    assert not p.calculate_button.isEnabled()
    with pytest.raises(ValueError, match='Select associated'):
        p._bindings()
    assert p.source.currentData() == source
    assert not hasattr(p, 'multisource')


def test_associations_filter_masks_label_subsets_and_rois(app, viewer):
    imaging, segmentation, _, fusion = fusion_pair()
    c = viewer.controller
    mask = segmentation.get('seg')
    other = replace(mask, segmentation_id='unrelated', target_dataset_id='target')
    labels = (SegmentLabel(1, 'Same', (255,0,0)), SegmentLabel(2, 'Same', (0,255,0)))
    shared = replace(mask, segmentation_id='shared', name='Shared', labels=labels,
        associations=(SegmentAssociation('image', (2,)),))
    c.imaging.adopt_workspace(imaging)
    c.segmentation.commit((mask, other, shared), replace_workspace=True)
    c.assign_series_to_cell(fusion.dataset_id, cell_id=0);c.select_cell(0)
    add_roi(c, 'image', 'a');add_roi(c, 'target', 'b')
    p = viewer.statistics_palette;p.refresh(reset_inputs=True)
    options = regions_for(c.imaging,c.segmentation,c.measurements,fusion.dataset_id)
    assert set(dict(options.segments)) == {('seg',1),('shared',2)}
    assert set(dict(options.rois)) == {'a'}
    assert dict(options.segments)[('shared',2)] == 'Shared · Same'
    p.source.setCurrentIndex(p.source.findData('target'))
    assert set(dict(regions_for(c.imaging,c.segmentation,c.measurements,'target').segments)) == {('unrelated',1)}
    assert not p.segments.selected()


def test_multiple_segments_full_volume_original_values(app, viewer, tmp_path):
    c,p,source,selected = opened(viewer,tmp_path)
    item = c.segmentation.get(selected[0])
    extra = replace(item, segmentation_id='second', name='Second segmentation')
    c.segmentation.commit((extra,),replace_workspace=False)
    p.refresh();choose(p.segments,(selected,('second',selected[1])))
    assert '+1' in p.segments.text()
    c.set_slice(0,0)
    bindings = p._bindings()
    assert len(bindings) == 2 and all(b.resolved_scope.kind == 'volume' for b in bindings)
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    source_values = c.imaging.loaded_dataset(source).volume
    expected = source_values[item.values==selected[1]].mean()
    means = [m.value for m in p.last_result.metrics if m.metric_id=='mean']
    assert means == pytest.approx([expected,expected])
    assert len(p.last_result.spec.regions) == 2
    assert all(m.value == 24 for m in p.last_result.metrics if m.metric_id=='volume_mm3')


@pytest.mark.parametrize('orientation',['axial','coronal','sagittal','oblique'])
def test_frozen_capture_recapture_and_region_edit(app,viewer,tmp_path,orientation):
    c,p,source,selected=opened(viewer,tmp_path)
    if orientation == 'oblique':
        from piriview.ui.oblique_window import ObliqueWindow
        dialog=ObliqueWindow(c,0,viewer);dialog.angles[0].setValue(20);dialog.apply_button.click();dialog.deleteLater()
    elif orientation != 'axial':
        c.set_orientation(0,orientation)
    p.scope.setCurrentIndex(p.scope.findData('oblique_plane'))
    assert not p.calculate_button.isEnabled()
    p.capture_plane_button.click()
    plane = p._captured_plane;assert plane is not None
    before=p._bindings()[0]
    c.set_slice(0,0 if plane.slice_index else 1)
    app.processEvents()
    assert p._captured_plane == plane and p._bindings()[0] == before
    choose(p.segments,());assert not p.calculate_button.isEnabled() and p._captured_plane == plane
    choose(p.segments,(selected,));assert p._captured_plane == plane
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    p.capture_plane_button.click()
    assert p._captured_plane.slice_index != plane.slice_index
    assert p._bindings()[0].scope != before.scope
    assert p.last_result is None
    assert p.capture_plane_button.text()=='Recapture'
    p.source.setCurrentIndex(0)
    assert p._captured_plane is None and not p.calculate_button.isEnabled()
    p.source.setCurrentIndex(p.source.findData(source))
    assert p._captured_plane is None and not p.calculate_button.isEnabled()


def test_multiple_roi_planes_and_independent_results(app,viewer,tmp_path):
    c,p,source,_=opened(viewer,tmp_path)
    add_roi(c,source,'a',0);add_roi(c,source,'b',1);add_roi(c,source,'c',1,'coronal')
    p.refresh();p.region_kind.setCurrentIndex(1);choose(p.rois,('a','b','c'))
    assert p.scope.isHidden() and p.plane_controls.isHidden()
    requests = p._bindings()
    assert {b.measurement_id for b in requests} == {'a','b','c'}
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    assert len(p.last_result.spec.bindings)==3
    assert len({s.scope_id for s in p.last_result.spec.scopes})==3
    assert len({m.value for m in p.last_result.metrics if m.metric_id=='mean'})>1


def test_modality_calibration_and_generic_visibility(app,viewer,tmp_path):
    c,p,source,_=opened(viewer,tmp_path)
    assert not any(k.startswith('suv') or k.startswith('ct_range') for k in p.metric_checks[source])
    c.set_quantitative_calibration(source,QuantitativeCalibration('ct_hu','Verified','tester'))
    assert 'ct_range_count' in p.metric_checks[source]
    assert 'suvbw_mean' not in p.metric_checks[source]
    c.set_quantitative_calibration(source,QuantitativeCalibration('pet_suvbw','Verified','tester','SUVbw'))
    assert p.metric_checks[source]['suvbw_mean'].isChecked()
    assert 'ct_range_count' not in p.metric_checks[source]
    c.set_quantitative_calibration(source,None)
    assert 'suvbw_mean' not in p.metric_checks[source]
    dataset=replace(c.imaging.loaded_dataset(source),modality='PT',
        value_semantics=ValueSemantics('activity_concentration','kBq/mL','kBq/mL',('verified values',)))
    assert metric_profile(dataset)=='pet_activity'
    assert 'mean' in metric_choices(dataset,'volume') and 'suvbw_mean' not in metric_choices(dataset,'volume')
    assert 'suvbw_mean' not in metric_choices(replace(dataset,value_semantics=ValueSemantics()),'volume')


def test_independent_fusion_metrics_execute_restore_and_reselect(app,viewer):
    imaging,segmentation,_,fusion=fusion_pair();c=viewer.controller
    c.imaging.adopt_workspace(imaging);c.segmentation.adopt_workspace(segmentation)
    c.segmentation.select(('seg',1));c.assign_series_to_cell(fusion.dataset_id,cell_id=0);c.select_cell(0)
    p=viewer.statistics_palette;p.refresh(reset_inputs=True)
    assert set(p.metric_checks)=={'image','target'}
    assert 'suvbw_mean' not in p.metric_checks['image']
    assert 'suvbw_mean' in p.metric_checks['target']
    for identity,checks in p.metric_checks.items():
        for key,check in checks.items():check.setChecked(key==('mean' if identity=='image' else 'suvbw_mean'))
    bindings=p._bindings()
    assert [{m.metric_id for m in b.volume.metrics} for b in bindings]==[{'mean'},{'suvbw_mean'}]
    p.calculate();wait_for_statistics(app,viewer)
    result=p.last_result;assert result is not None,p.status.text()
    assert len(result.spec.sources)==2
    assert len([m for m in result.metrics if m.reason=='not_selected'])==2
    assert [b.volume.metrics for b in requests_for(result)]==[b.volume.metrics for b in bindings]
    assert decode_archive(json.loads(json.dumps(encode_archive(c.statistics.archive))))==c.statistics.archive
    from piriview.project.statistics import decode_result
    from piriview.quantification.runs import digest
    broken=result.to_dict()
    row=next(m for m in broken['metrics'] if m['reason']=='not_selected')
    row.update(value=1, status='ok', reason=None)
    # Tampering must fail even before trusting stored digest.
    with pytest.raises(ValueError):decode_result(broken)
    # A previously unselected metric must actually be computed on reselection.
    p.metric_checks['target']['mean'].setChecked(True)
    p.calculate();wait_for_statistics(app,viewer)
    target_key=next(s.source_key for s in p.last_result.spec.sources if s.dataset_id=='target')
    assert next(m for m in p.last_result.metrics if m.source_key==target_key and m.metric_id=='mean').value==106


def test_preferences_no_patient_ids_and_fixed_footer(app,viewer,tmp_path):
    c,p,source,_=opened(viewer,tmp_path)
    p.metric_checks[source]['mean'].setChecked(False)
    p.sections['metrics'].header.setChecked(False)
    from piriview.preferences.storage import JsonPreferencesStore
    store=JsonPreferencesStore(tmp_path/'preferences.json');store.save(c.user_preferences())
    loaded=store.load();assert loaded==c.user_preferences()
    assert source not in store.path.read_text()
    p.source.setCurrentIndex(0);p.source.setCurrentIndex(p.source.findData(source))
    assert not p.metric_checks[source]['mean'].isChecked()
    p.sections['metrics'].header.setChecked(True)
    p.resize(286,520);p.show();app.processEvents()
    before=p.footer.pos()
    p.setup_scroll.verticalScrollBar().setValue(p.setup_scroll.verticalScrollBar().maximum())
    app.processEvents()
    assert p.footer.pos()==before
    assert p.setup_scroll.horizontalScrollBar().maximum()==0
    p.grab().save(str(tmp_path/'statistics-setup.png'))


def test_details_opens_without_retargeting(app,viewer,tmp_path,monkeypatch):
    c,p,source,_=opened(viewer,tmp_path)
    before=p._bindings()
    monkeypatch.setattr(QDialog,'exec',lambda self: QDialog.DialogCode.Rejected)
    p.show_details()
    assert p._bindings()==before


@pytest.mark.parametrize('unit',['Bq/mL','kBq/mL','source_value'])
def test_pet_fallback_executes_original_scale(app,viewer,unit):
    from test_statistics_spatial import pair
    from piriview.imaging.workspace import ImagingWorkspace
    from piriview.imaging.service import ImagingService
    imaging,segmentation=pair();c=viewer.controller
    target=replace(imaging.loaded_dataset('target'), value_semantics=ValueSemantics() if unit=='source_value'
        else ValueSemantics('activity_concentration',unit,unit,('verified activity scale',)))
    imaging=ImagingService.from_workspace(ImagingWorkspace(imaging.series(),(imaging.loaded_dataset('image'),target),()))
    segmentation.set_associations('seg',(SegmentAssociation('image'),SegmentAssociation('target')))
    c.imaging.adopt_workspace(imaging);c.segmentation.adopt_workspace(segmentation);c.segmentation.select(('seg',1))
    c.assign_series_to_cell('target',cell_id=0);c.select_cell(0)
    p=viewer.statistics_palette;p.refresh(reset_inputs=True)
    assert not set(p.metric_checks['target']).intersection(('suvbw_mean','suvbw_peak','ct_range_count'))
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    mean=next(m for m in p.last_result.metrics if m.metric_id=='mean')
    assert mean.value==106 and mean.unit_code==unit


def test_fusion_two_segments_and_two_rois_each_have_four_bindings(app,viewer):
    imaging,segmentation,_,fusion=fusion_pair();c=viewer.controller
    mask=segmentation.get('seg')
    segmentation.commit((replace(mask,segmentation_id='seg2',name='Second'),),replace_workspace=False)
    c.imaging.adopt_workspace(imaging);c.segmentation.adopt_workspace(segmentation);c.segmentation.select(('seg',1))
    c.assign_series_to_cell(fusion.dataset_id,cell_id=0);c.select_cell(0)
    p=viewer.statistics_palette;p.refresh(reset_inputs=True)
    choose(p.segments,(('seg',1),('seg2',1)))
    assert len(p._bindings())==4
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    assert len(p.last_result.spec.bindings)==4
    add_roi(c,'image','r1',0);add_roi(c,'image','r2',1)
    p.refresh();p.region_kind.setCurrentIndex(1);choose(p.rois,('r1','r2'))
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    assert len(p.last_result.spec.bindings)==4 and len(p.last_result.histograms)==4
    assert decode_archive(json.loads(json.dumps(encode_archive(c.statistics.archive))))==c.statistics.archive


def test_roi_oblique_and_native_planes_remain_independent(app,viewer,tmp_path):
    from piriview.ui.oblique_window import ObliqueWindow
    c,p,source,_=opened(viewer,tmp_path)
    add_roi(c,source,'native')
    dialog=ObliqueWindow(c,0,viewer);dialog.angles[0].setValue(20);dialog.apply_button.click();dialog.deleteLater()
    state=c.navigation.state(0)
    view=MeasurementView('oblique',state.slice_index,oblique=state.oblique,display=MeasurementDisplay())
    plane=geometry_for_view(c.imaging.loaded_dataset(source),view)
    cy,cx=((n-1)/2 for n in plane.shape)
    points=tuple(plane.geometry.patient_point(y,x) for y,x in ((cy-.5,cx-.5),(cy-.5,cx+.5),(cy+.5,cx+.5),(cy+.5,cx-.5)))
    c.measurements.put(RoiAnnotation('oblique',source,'Oblique ROI',plane,points,view=view))
    p.refresh();p.region_kind.setCurrentIndex(1);choose(p.rois,('native','oblique'))
    before=p._bindings()
    c.set_slice(0,0)
    assert p._bindings()==before
    p.calculate();wait_for_statistics(app,viewer)
    assert p.last_result is not None,p.status.text()
    assert {s.measurement_view.orientation for s in p.last_result.spec.scopes}=={'axial','oblique'}


def test_cancel_does_not_publish_a_completed_result(app,viewer,tmp_path):
    c,p,_,_=opened(viewer,tmp_path)
    # Cancel the queued owned job before it starts; this exercises the real timer/service.
    p.calculate()
    assert p.cancel_button.isEnabled() and not p.calculate_button.isEnabled()
    run=p.run_id
    p.cancel()
    wait_for_statistics(app,viewer)
    assert c.statistics.status(run).state=='cancelled'
    assert p.last_result is None and not c.statistics.archive.records
    assert p.calculate_button.isEnabled()


def test_source_change_resets_filtered_settings(app,viewer,tmp_path):
    c,p,source,_=opened(viewer,tmp_path)
    p.metric_checks[source]['filtered_count'].setChecked(True)
    assert not p.calculate_button.isEnabled()
    p.clinical.primary.enabled.setChecked(True)
    assert p.calculate_button.isEnabled()
    p.source.setCurrentIndex(0);p.source.setCurrentIndex(p.source.findData(source))
    assert not p.clinical.primary.enabled.isChecked()
    assert not p.calculate_button.isEnabled() # remembered metric still needs an explicit range


def test_preferences_schema9_migration_and_project31_history(tmp_path):
    from piriview.preferences.storage import JsonPreferencesStore
    from piriview.preferences.models import ApplicationPreferences
    path=tmp_path/'old-preferences.json'
    path.write_text(json.dumps({'schema_version':9,'theme':'dark','statistics_metrics':['mean']}))
    preferences=JsonPreferencesStore(path).load()
    assert preferences.theme=='dark' and preferences.statistics_metrics==('mean',)
    assert preferences.statistics_setup_metrics==() and preferences.statistics_sections==()
    with pytest.raises(ValueError):
        replace(preferences,statistics_setup_metrics=(('patient-id',('mean',)),))
    with pytest.raises(ValueError):
        replace(preferences,statistics_sections=(('source','yes'),))
    from test_statistics_spatial import finished
    from test_statistics_service import owners,drain
    from piriview.app.statistics import binding
    from piriview.project import ProjectDocument
    from piriview.project.codec import to_manifest
    from piriview.project.migrations import migrate_project_dict
    imaging,segmentation,_,_=owners()
    service,result=finished(imaging,segmentation,binding(imaging,segmentation,'seg',1,'image'))
    try:
        payload=json.loads(json.dumps(to_manifest(replace(ProjectDocument(),analyses=service.archive))))
        payload['project_format_version']=31;payload['analyses']['schema_version']='6.0'
        migrated=migrate_project_dict(payload)
        assert migrated['project_format_version']==46 and migrated['analyses']['schema_version']=='8.0'
        assert decode_archive(migrated['analyses']).records[0].result.result_digest==result.result_digest
    finally:service.close();drain(service)
