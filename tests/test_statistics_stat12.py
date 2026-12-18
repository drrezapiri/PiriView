"""STAT-12 explicit inputs, captured planes and existing-cohort integration."""
from dataclasses import replace
from threading import Event
import json
from pathlib import Path
from zipfile import ZipFile
import numpy as np
import pytest
from piriview.app.statistics_selection import capture_plane,explicit_bindings,configured_bindings
from piriview.app.batch_statistics import bindings_for_case,calculate_case
from piriview.batch.statistics import StatisticsPlan,read_job,read_result,job_path
from piriview.quantification.models import CalculationCancelled
from piriview.project.service import prepare_workspace
from test_batch import setup_batch,register
from test_statistics_refinements import fusion_pair
from test_statistics_spatial import finished


def test_captured_plane_uses_named_cell_and_is_independent_of_navigation():
    imaging,segmentation,nav,fusion=fusion_pair()
    from piriview.navigation.service import NavigationService
    nav=NavigationService(2)
    nav.set_visible_cells((0,1))
    nav.assign_series(1,0,dict(dataset_id='image',orientation='axial',slice=1,slice_count=2))
    nav.select_cell(0)
    captured=capture_plane(imaging,nav,1)
    assert captured.cell_id==1 and captured.slice_index==1 and 'Cell 2' in captured.title
    bindings=explicit_bindings(imaging,segmentation,None,(('seg',1),),('image','target'),'oblique_plane',plane=captured)
    nav.set_slice(1,0)
    assert explicit_bindings(imaging,segmentation,None,(('seg',1),),('image','target'),'oblique_plane',plane=captured)==bindings
    assert all('cell2:axial:slice2' in b.scope.scope_id for b in bindings)
    requests=configured_bindings(imaging,bindings,('mean','region_count','area_mm2'))
    service,result=finished(imaging,segmentation,requests)
    try:
        assert {m.value for m in result.metrics if m.metric_id=='mean'}=={8.5,108.5}
    finally:service.close()


def test_explicit_sources_and_native_slice_need_no_navigation():
    imaging,segmentation,nav,fusion=fusion_pair()
    requests=explicit_bindings(imaging,segmentation,None,(('seg',1),),('target',),'native_slice',axis='z',first=1)
    requests=configured_bindings(imaging,requests,('mean','region_count'))
    assert requests[0].scope.indices==(1,)
    assert 'suvbw_mean' in {m.metric_id for m in requests[0].volume.metrics}
    ct=configured_bindings(imaging,explicit_bindings(imaging,segmentation,None,(('seg',1),),('image',)),('mean','region_count'))
    assert 'suvbw_mean' not in {m.metric_id for m in ct[0].volume.metrics}
    with pytest.raises(ValueError,match='capture'):explicit_bindings(imaging,segmentation,None,(('seg',1),),('image',),'oblique_plane')


def test_batch_statistics_matches_individual_preserves_view_and_resumes(tmp_path,monkeypatch):
    c=setup_batch(tmp_path);cases=[register(c,tmp_path,n) for n in (1,2)]
    from test_batch import activate,checkpoint
    from test_segment_editing import stroke
    for index,case in enumerate(cases):
        activate(c,case);stroke(c,[(1.,1.)])
        cases[index]=checkpoint(c)
        c.batch.end()
    before=c.project_stamp();catalogue=c.batch.store.digest
    plan=StatisticsPlan(('image',),('Target A',),metric_ids=('region_count','volume_mm3','mean'))
    job=c.batch.create_statistics_job(tuple(case.case_id for case in cases),plan)
    updates=[]
    record=c.batch.run_statistics_job(job,progress=lambda p,text:updates.append(p))
    assert all(row['status']=='succeeded' for row in record['cases'])
    assert updates==sorted(updates)
    assert c.project_stamp()==before and c.batch.store.digest==catalogue
    result=read_result(job_path(c.batch.store,job),record['cases'][0])
    document,resolver=c.batch.read_case(cases[0].case_id);prepared=prepare_workspace(document,resolver)
    direct=calculate_case(prepared,bindings_for_case(prepared,cases[0],plan),c.current_user)
    assert result.metrics==direct.metrics and result.histograms==direct.histograms
    assert 100<=next(m.value for m in result.metrics if m.metric_id=="mean")<160
    from piriview.app import batch_statistics
    monkeypatch.setattr(batch_statistics,'calculate_case',lambda *a,**k:pytest.fail('Completed case recalculated'))
    resumed=c.batch.run_statistics_job(job)
    assert [r['result_digest'] for r in resumed['cases']]==[r['result_digest'] for r in record['cases']]
    c.batch.export_statistics_job(job,tmp_path/'cohort.zip','csv_zip')
    c.batch.export_statistics_job(job,tmp_path/'cohort.xlsx','xlsx')
    with ZipFile(tmp_path/'cohort.zip') as archive:
        rows=archive.read('results_long.csv').decode()
        assert 'Case 1' in rows and 'Case 2' in rows and 'Checkpoint SHA256' in rows
        assert len(json.loads(archive.read('analyses.json')))==2
        assert 'succeeded' in archive.read('cases.csv').decode()
    assert len(c.batch.statistics_jobs())==1


def test_batch_failures_are_isolated_and_cancel_retains_completed_cases(tmp_path,monkeypatch):
    c=setup_batch(tmp_path);cases=[register(c,tmp_path,n) for n in (1,2,3)]
    plan=StatisticsPlan(('image',),('Target A',))
    job=c.batch.create_statistics_job(tuple(case.case_id for case in cases),plan)
    from piriview.app import batch_statistics
    original=batch_statistics.calculate_case;calls=[];cancel=Event()
    def compute(*args,**kwargs):
        calls.append(1)
        if len(calls)==2:raise ValueError('Synthetic per-case failure')
        return original(*args,**kwargs)
    monkeypatch.setattr(batch_statistics,'calculate_case',compute)
    record=c.batch.run_statistics_job(job)
    assert [r['status'] for r in record['cases']]==['succeeded','failed','succeeded']
    monkeypatch.setattr(batch_statistics,'calculate_case',original)
    assert all(r['status']=='succeeded' for r in c.batch.run_statistics_job(job)['cases'])
    new=c.batch.create_statistics_job(tuple(case.case_id for case in cases),plan)
    def progress(value,text):
        if value>=1/3:cancel.set()
    stopped=c.batch.run_statistics_job(new,cancel,progress)
    assert [r['status'] for r in stopped['cases']]==['succeeded','pending','pending']
    assert all(r['status']=='succeeded' for r in c.batch.run_statistics_job(new)['cases'])


@pytest.mark.parametrize('plan,reason',[(StatisticsPlan(('missing',),('Target A',)),'channel'),
    (StatisticsPlan(('image',),('Missing label',)),'label'),
    (StatisticsPlan(('image',),('Target A',),segmentation_name='Missing mask'),'segmentation')])
def test_batch_missing_inputs_are_reported_without_fallback(tmp_path,plan,reason):
    c=setup_batch(tmp_path);case=register(c,tmp_path,1)
    job=c.batch.create_statistics_job((case.case_id,),plan)
    row=c.batch.run_statistics_job(job)['cases'][0]
    assert row['status']=='failed' and reason in row['reason']
    c.batch.export_statistics_job(job,tmp_path/'failures.zip','csv_zip')
    with ZipFile(tmp_path/'failures.zip') as archive:assert 'failed' in archive.read('cases.csv').decode()


def test_batch_changed_checkpoint_and_changed_original_prevent_reuse(tmp_path):
    from test_batch import activate,checkpoint
    c=setup_batch(tmp_path);case=register(c,tmp_path,1)
    job=c.batch.create_statistics_job((case.case_id,),StatisticsPlan(('image',),('Target A',)))
    c.batch.run_statistics_job(job)
    activate(c,case);checkpoint(c,notes='New checkpoint',coverage='')
    assert c.batch.run_statistics_job(job)['cases'][0]['status']=='changed'
    c.batch.end()
    new=c.batch.create_statistics_job((case.case_id,),StatisticsPlan(('image',),('Target A',)))
    c.batch.run_statistics_job(new)
    path=tmp_path/'case-1.nii';path.write_bytes(path.read_bytes()+b'changed')
    row=c.batch.run_statistics_job(new)['cases'][0]
    assert row['status']=='failed' and 'changed' in row['reason']


def test_batch_plan_roundtrip_and_capture_scope_rejection():
    plan=StatisticsPlan(('ct','pet'),('Lesion',),segmentation_name='Tumours')
    assert StatisticsPlan.from_record(json.loads(json.dumps(plan.to_record())))==plan
    with pytest.raises(ValueError,match='per-case'):StatisticsPlan(('image',),('Lesion',),scope='oblique_plane')


def test_statistics_job_permissions_lock_and_corrupt_result(tmp_path):
    from test_batch_permissions import team,session,ANNOTATOR,REVIEWER
    from piriview.batch.storage import mutation_lock
    owner,cases=team(tmp_path)
    plan=StatisticsPlan(('image',),('Target A',))
    # BATCH-A replaced the old annotator role with an assigned Reviewer.
    with pytest.raises(ValueError,match='permission'):session(owner.batch.store,ANNOTATOR)
    reviewer=session(owner.batch.store,REVIEWER)
    with pytest.raises(ValueError,match='permission'):reviewer.batch.create_statistics_job((cases[1].case_id,),plan)
    job=reviewer.batch.create_statistics_job((cases[0].case_id,),plan)
    reviewer.batch.run_statistics_job(job)
    reviewer.batch.export_statistics_job(job,tmp_path/'allowed.zip','csv_zip')
    with mutation_lock(job_path(owner.batch.store,job)/'run.lock'):
        with pytest.raises(ValueError,match='Another local process'):owner.batch.run_statistics_job(job)
    result_path=job_path(owner.batch.store,job)/(cases[0].case_id+'.json')
    payload=json.loads(result_path.read_text());payload['result']['metrics'][0]['value']=999
    result_path.write_text(json.dumps(payload))
    row=owner.batch.run_statistics_job(job)['cases'][0]
    assert row['status']=='failed' and 'digest' in row['reason'].lower()


def test_saved_statistics_plan_keeps_preset_and_calibration_filters(tmp_path):
    from piriview.quantification.history import AnalysisPreset
    from piriview.core.provenance import Attribution
    from piriview.quantification.clinical import ClinicalOptions
    c=setup_batch(tmp_path);case=register(c,tmp_path,1)
    preset=AnalysisPreset('test','Explicit preset','volume','z',0,0,False,Attribution.capture(c.current_user),metric_ids=('mean','region_count'),
        clinical_options=ClinicalOptions(primary_range=(0,200,'source')).record())
    plan=StatisticsPlan(('image',),('Target A',),preset=preset)
    assert StatisticsPlan.from_record(json.loads(json.dumps(plan.to_record())))==plan
    job=c.batch.create_statistics_job((case.case_id,),plan)
    row=c.batch.run_statistics_job(job)['cases'][0]
    assert row['status']=='succeeded'
    result=read_result(job_path(c.batch.store,job),row)
    assert result.spec.preset_id==preset.preset_id
    assert 'filtered_count' in {m.metric_id for m in result.metrics}
