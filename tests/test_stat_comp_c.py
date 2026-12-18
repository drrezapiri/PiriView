"""Cohort arithmetic, immutable job snapshots, exports and generic prediction setup."""
from dataclasses import replace
from types import SimpleNamespace
from threading import Event
from uuid import uuid4
from zipfile import ZipFile
import csv
import io
import json
import math
import xml.etree.ElementTree as ET

import numpy as np
import pytest

from piriview.quantification.comparison import ComparisonPlan, CaseComparison, LabelPair, calculate_comparison
from piriview.quantification.comparison_cohort import (CohortOptions, CohortMapping, summarize,
    validate_snapshot, default_group)
from piriview.batch.statistics import create_job, read_job, read_result, job_path, read_cohort, cohort_history
from piriview.app.batch_statistics import execute_job, export_job, comparison_freshness, prediction_defaults
from test_stat_comp_b import inputs, USER
from test_stat_comp_a import _case_with_second_mask
from test_batch import setup_batch, activate, checkpoint
from test_import_ui import app, viewer


def cohort_fixture(specs, *, micro=True):
    results=[];selections=[];cases=[];mappings=[]
    for i,(left,right,tolerance) in enumerate(specs,1):
        prepared,case,selection=inputs([[left]],[[right]])
        case.case_id=f'{i:032x}'
        selection=replace(selection,case_id=case.case_id,pairs=(replace(selection.pairs[0],tolerance_mm=tolerance),))
        result=calculate_comparison(prepared,case,selection,USER,surface_tolerance_mm=1)
        results.append(result);selections.append(selection)
        cases.append(dict(case_id=case.case_id,case_name=f'Case {i}',patient_id='',checkpoint_file_id=uuid4().hex,
            checkpoint_sha256=result.checkpoint_sha256,status='succeeded',reason='',run_id=result.run_id,result_digest=result.result_digest))
        mappings.append(CohortMapping(case.case_id,1,3,'Target','manual'))
    plan=ComparisonPlan(tuple(selections),surface_tolerance_mm=1,cohort_options=CohortOptions(tuple(mappings),micro=micro))
    return plan,cases,results


def metric(rows,name,kind='Case-average / macro',tol=None):
    return next(r for r in rows if r['metric_id']==name and r['aggregation']==kind and r['tolerance_mm']==tol)


def test_macro_equal_case_weight_empty_counts_and_known_distribution():
    plan,cases,results=cohort_fixture([([1],[3],1),([1]*9,[0]*9,1),([0],[0],1),([0],[3],1)])
    rows=summarize(plan,cases,results);dice=metric(rows,'dice')
    assert dice['eligible_count']==3
    assert dice['mean']==pytest.approx(1/3)
    assert dice['median']==0 and dice['sd']==pytest.approx(math.sqrt(1/3))
    assert (dice['minimum'],dice['maximum'])==(0,1)
    assert (dice['reference_positive'],dice['both_empty'],dice['reference_negative_comparison_positive'])==(2,1,1)
    assert dice['excluded_both_empty']==1 and dice['reasons']=={'both_empty_excluded':1}
    assert results[2].pairs[0].metrics[0].value==1
    assert metric(rows,'iou')['mean']==pytest.approx(1/3)
    micro=metric(rows,'dice','Pooled / micro')
    assert micro['pooled_value']==pytest.approx(2/12) and micro['eligible_count']==4
    assert metric(rows,'iou','Pooled / micro')['pooled_value']==pytest.approx(1/11)
    assert metric(rows,'precision','Pooled / micro')['pooled_value']==.5
    assert metric(rows,'recall','Pooled / micro')['pooled_value']==.1
    assert metric(rows,'tp_count','Pooled / micro')['pooled_value']==1
    assert metric(rows,'fp_count','Pooled / micro')['pooled_value']==1
    assert metric(rows,'fn_count','Pooled / micro')['pooled_value']==9


def test_surface_distributions_tolerance_groups_and_missing_reasons():
    plan,cases,results=cohort_fixture([([1,0,0],[3,0,0],.5),([1,0,0],[0,0,3],2),([0],[0],.5),([1],[0],2)])
    rows=summarize(plan,cases,results)
    for key in ('hd100_mm','hd95_mm'):
        row=metric(rows,key)
        assert row['eligible_count']==2 and row['mean']==pytest.approx(1)
        assert row['sd']==pytest.approx(math.sqrt(2))
        assert row['unavailable_count']==2
        assert row['reasons']=={'both_empty_no_surfaces':1,'one_surface_absent':1}
    sd=[r for r in rows if r['metric_id']=='surface_dice']
    assert {r['tolerance_mm'] for r in sd}=={.5,2}
    assert all(r['eligible_count']==1 and r['case_count']==2 and r['mean']==1 for r in sd)
    assert all(r['sd'] is None and r['sd_reason']=='insufficient_cases' for r in sd)
    assert not any(r['aggregation']=='Pooled / micro' and r['metric_id'].startswith('hd') for r in rows)
    json.dumps(rows,allow_nan=False)


def test_micro_empty_and_no_eligible_cases_are_distinct():
    plan,cases,results=cohort_fixture([([0],[0],1)])
    rows=summarize(plan,cases,results)
    assert metric(rows,'dice')['mean'] is None
    assert metric(rows,'dice','Pooled / micro')['pooled_value']==1
    assert metric(rows,'precision','Pooled / micro')['pooled_value'] is None
    assert metric(rows,'precision','Pooled / micro')['reasons']=={'empty_denominator':1}
    cases[0].update(status='failed',reason='source unavailable',run_id='',result_digest='')
    rows=summarize(plan,cases,[])
    assert metric(rows,'dice','Pooled / micro')['pooled_value'] is None
    assert metric(rows,'dice')['reasons']=={'case_failed':1}
    assert metric(rows,'dice')['unavailable_count']==1


def test_frozen_grouping_and_optional_micro_contract():
    plan,cases,results=cohort_fixture([([1],[3],1)],micro=False)
    assert not any(r['aggregation']=='Pooled / micro' for r in summarize(plan,cases,results))
    assert ComparisonPlan.from_record(json.loads(json.dumps(plan.to_record())))==plan
    p=plan.case_selections[0]
    with pytest.raises(ValueError,match='at most one'):
        replace(plan.cohort_options,mappings=plan.cohort_options.mappings*2)
    with pytest.raises(ValueError,match='every selected'):
        replace(plan,cohort_options=replace(plan.cohort_options,mappings=(CohortMapping(p.case_id,99,3,'Target'),)))
    with pytest.raises(ValueError):replace(plan.cohort_options,metric_ids=('unknown',))
    assert 'cohort_options' not in replace(plan,cohort_options=None).to_record()


def saved_job(tmp_path):
    c=setup_batch(tmp_path,labels=());case,outline=_case_with_second_mask(c,tmp_path)
    ref,comp=outline.segmentations
    pair=LabelPair(ref.labels[0].name,ref.labels[0].value,comp.labels[0].name,comp.labels[0].value,3)
    selection=CaseComparison(case.case_id,ref.segmentation_id,comp.segmentation_id,(pair,))
    options=CohortOptions((CohortMapping(case.case_id,pair.reference_value,pair.comparison_value,'Lung','manual'),),micro=True)
    plan=ComparisonPlan((selection,),surface_tolerance_mm=2,cohort_options=options)
    job=create_job(c.batch.store,(case.case_id,),plan)
    return c,case,plan,job


def xlsx_tables(path):
    ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with ZipFile(path) as z:
        shared=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            shared=[''.join(si.itertext()) for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('s:si',ns)]
        names=[s.attrib['name'] for s in ET.fromstring(z.read('xl/workbook.xml')).findall('s:sheets/s:sheet',ns)]
        tables={}
        for i,name in enumerate(names,1):
            rows=[]
            for row in ET.fromstring(z.read(f'xl/worksheets/sheet{i}.xml')).findall('s:sheetData/s:row',ns):
                cells={}
                for cell in row.findall('s:c',ns):
                    value=cell.findtext('s:v',default='',namespaces=ns)
                    if cell.get('t')=='s':value=shared[int(value)]
                    elif cell.get('t')=='inlineStr':value=''.join(cell.find('s:is',ns).itertext())
                    cells[''.join(c for c in cell.get('r') if c.isalpha())]=value
                rows.append(cells)
            headers=rows[0] if rows else {}
            tables[name]=[{h:row.get(col,'') for col,h in headers.items()} for row in rows[1:]]
        return tables


def test_immutable_snapshot_exports_exact_tables_without_recalculation(tmp_path,monkeypatch):
    c,case,plan,job=saved_job(tmp_path);record=execute_job(c.batch.store,job)
    assert record['schema_version']==7 and record['cases'][0]['status']=='succeeded'
    path=job_path(c.batch.store,job);snapshot=read_cohort(path)
    frozen=json.loads(json.dumps(snapshot));row=record['cases'][0];result=read_result(path,row)
    assert snapshot['plan']==json.loads(json.dumps(plan.to_record()))
    assert snapshot['results'][0]==json.loads(json.dumps(result.to_dict()))
    assert snapshot['results'][0]['geometry']['mapping_id']==result.geometry.mapping_id
    assert snapshot['results'][0]['pairs'][0]['surface_tolerance_mm']==3
    assert snapshot['created_by']['user_id']==c.current_user.user_id
    assert comparison_freshness(c.batch.store,row)=='current'
    import piriview.quantification.comparison_cohort as owner
    import piriview.app.batch_statistics as coordinator
    def forbidden(*a,**k):raise AssertionError('Export/reopen must not calculate')
    monkeypatch.setattr(owner,'summarize',forbidden);monkeypatch.setattr(coordinator,'calculate_comparison',forbidden)
    for format_,suffix in [('csv_zip','zip'),('xlsx','xlsx')]:
        target=tmp_path/('cohort.'+suffix)
        export_job(c.batch.store,job,target,format_)
        if format_=='csv_zip':
            with ZipFile(target) as z:
                assert json.loads(z.read('cohort.json'))==frozen
                tables={name[:-4]:list(csv.DictReader(io.StringIO(z.read(name).decode('utf-8-sig'))))
                        for name in z.namelist() if name.endswith('.csv')}
                assert float(tables['cohort summary'][0]['mean'])==snapshot['summaries'][0]['mean']
                assert tables['label mapping'][0]['Mapping origin']=="'manual"
                assert float(tables['label mapping'][0]['Effective tolerance mm'])==3
                assert len(tables['results'])==len(result.metrics)
                assert json.loads(z.read('manifest.json'))['freshness']==['current']
        else:
            tables=xlsx_tables(target)
            assert {'Cohort Summary','Label Mapping','Frozen Configuration'}<=tables.keys()
            assert float(tables['Cohort Summary'][0]['mean'])==snapshot['summaries'][0]['mean']
            assert tables['Label Mapping'][0]['Group']=='Lung'
            reconstructed=''.join(r['Payload JSON'] for r in tables['Frozen Configuration'])
            assert json.loads(reconstructed)==frozen
        before=target.read_bytes();event=Event();event.set()
        with pytest.raises(ValueError):export_job(c.batch.store,job,target,format_,overwrite=True,cancel=event)
        assert target.read_bytes()==before
    assert read_cohort(path)==frozen
    assert read_result(path,row).result_digest==result.result_digest
    corrupted=json.loads(json.dumps(snapshot));corrupted['summaries'][0]['mean']=.123
    with pytest.raises(ValueError,match='digest'):validate_snapshot(corrupted)


def test_checkpoint_edits_stale_resume_retains_digest_and_new_job(tmp_path,monkeypatch):
    c,case,plan,job=saved_job(tmp_path);record=execute_job(c.batch.store,job);path=job_path(c.batch.store,job)
    first=read_cohort(path);old_result=read_result(path,record['cases'][0]);old_bytes=(path/(case.case_id+'.json')).read_bytes()
    execute_job(c.batch.store,job)
    assert read_result(path,record['cases'][0]).result_digest==old_result.result_digest
    activate(c,case)
    checkpoint(c,notes='later checkpoint')
    c.batch.end()
    assert comparison_freshness(c.batch.store,record['cases'][0])=='stale'
    resumed=execute_job(c.batch.store,job)
    assert resumed['cases'][0]['status']=='changed'
    assert read_cohort(path,first['snapshot_digest'])==first
    assert (path/(case.case_id+'.json')).read_bytes()==old_bytes
    newer=create_job(c.batch.store,(case.case_id,),plan)
    assert newer!=job
    assert execute_job(c.batch.store,newer)['cases'][0]['status']=='succeeded'
    assert len(cohort_history(path))>=2


def test_failure_isolation_retry_and_snapshot_preservation(tmp_path,monkeypatch):
    from piriview.app.batch_structure import BatchStructureDraft
    from piriview.app.importing import ImportChoice,ImportRole
    from test_file_import import write_nifti
    import piriview.app.batch_statistics as coordinator
    c,first,plan,unused=saved_job(tmp_path)
    second=next(case for case in c.batch.store.catalogue.cases if case.case_id!=first.case_id)
    scan=c.scan_import([write_nifti(tmp_path/'second-prediction.nii',np.full((3,4,5),7,np.uint8))])
    draft=BatchStructureDraft(c.batch,second.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,second.bindings[0].dataset_id,True),))
    second,=draft.commit();ref,comp=c.batch.store.case_outline(second.case_id).segmentations
    pair=LabelPair(ref.labels[0].name,ref.labels[0].value,comp.labels[0].name,comp.labels[0].value)
    selection=CaseComparison(second.case_id,ref.segmentation_id,comp.segmentation_id,(pair,))
    options=replace(plan.cohort_options,mappings=plan.cohort_options.mappings+(CohortMapping(second.case_id,pair.reference_value,pair.comparison_value,'Lung'),))
    plan=replace(plan,case_selections=plan.case_selections+(selection,),cohort_options=options)
    job=create_job(c.batch.store,(first.case_id,second.case_id),plan);original=coordinator.calculate_comparison
    def fail(prepared,case,*args,**kwargs):
        if case.case_id==first.case_id:raise ValueError('deliberate per-case failure')
        return original(prepared,case,*args,**kwargs)
    monkeypatch.setattr(coordinator,'calculate_comparison',fail)
    record=execute_job(c.batch.store,job)
    assert [r['status'] for r in record['cases']]==['failed','succeeded']
    path=job_path(c.batch.store,job);snapshot=read_cohort(path)
    assert metric(snapshot['summaries'],'dice')['unavailable_count']==1
    export_job(c.batch.store,job,tmp_path/'partial.xlsx','xlsx')
    retained=read_result(path,record['cases'][1]).result_digest
    monkeypatch.setattr(coordinator,'calculate_comparison',original)
    record=execute_job(c.batch.store,job)
    assert all(r['status']=='succeeded' for r in record['cases'])
    assert read_result(path,record['cases'][1]).result_digest==retained
    assert metric(read_cohort(path)['summaries'],'dice')['eligible_count']==2
    assert read_cohort(path,snapshot['snapshot_digest'])==snapshot
    export_job(c.batch.store,job,tmp_path/'old-partial.xlsx','xlsx',snapshot_digest=snapshot['snapshot_digest'])


def test_prediction_defaults_are_conservative_and_overridable(app,tmp_path,monkeypatch):
    from piriview.batch.storage import BatchSegmentationOutline
    from piriview.batch.statistics_selection import CaseChoice
    from piriview.ui.batch_statistics import BatchStatisticsDialog
    pred=BatchSegmentationOutline('p','Prediction',(),True)
    ref=BatchSegmentationOutline('r','Manual',(),False,True)
    other=BatchSegmentationOutline('r2','Manual 2',(),False,True)
    choice=CaseChoice('case','Case',(pred,ref),None)
    assert prediction_defaults((choice,))=={'case':('r','p')}
    assert prediction_defaults((replace(choice,segmentations=(pred,ref,other)),))=={'case':(None,'p')}
    pred2=replace(pred,segmentation_id='p2')
    ambiguous=replace(choice,segmentations=(pred,pred2,ref))
    assert prediction_defaults((ambiguous,))=={'case':('r',None)}
    assert prediction_defaults((ambiguous,),{'case':'p2'})=={'case':('r','p2')}
    c,case,plan,job=saved_job(tmp_path)
    import piriview.ui.batch_statistics as ui
    original=ui.discover
    def discover(*a,**kw):
        choices=original(*a,**kw)
        return tuple(replace(ch,segmentations=(replace(ch.segmentations[0],manual_reference=True),
                                              replace(ch.segmentations[1],accepted_prediction=True))) for ch in choices)
    monkeypatch.setattr(ui,'discover',discover)
    dialog=BatchStatisticsDialog(SimpleNamespace(batch=c.batch),(case.case_id,),accepted_predictions=True)
    try:
        assert dialog.analysis_type.currentData()=='comparison'
        reference,comparison,_=dialog.comparison_controls[case.case_id]
        assert reference.currentData()==plan.case_selections[0].reference_id
        assert comparison.currentData()==plan.case_selections[0].comparison_id
        reference.setCurrentIndex(0)
        assert reference.currentData() is None and not dialog.comparison_run.isEnabled()
        comparison.setCurrentIndex(comparison.findData(plan.case_selections[0].reference_id))
        assert comparison.currentData()==plan.case_selections[0].reference_id
    finally:dialog.close();dialog.deleteLater()


def test_mapper_records_manual_override_group_and_tolerance(app):
    from piriview.ui.batch_statistics import ComparisonMappingDialog
    label=lambda name,value:SimpleNamespace(name=name,value=value)
    ref=SimpleNamespace(labels=(label('Lung',1),label('Lung part',2)))
    comp=SimpleNamespace(labels=(label('Lung AI',3),label('Other',4)))
    dialog=ComparisonMappingDialog(ref,comp)
    try:
        assert dialog.cohort_mapping('a'*32)[0].origin=='semantic_suggestion_confirmed'
        dialog.table.cellWidget(0,1).setCurrentIndex(2)
        dialog.table.cellWidget(0,4).setText('Reviewed group')
        dialog.table.cellWidget(0,3).setValue(2.5)
        mappings=dialog.cohort_mapping('a'*32)
        assert mappings[0].origin=='manual' and mappings[0].group=='Reviewed group'
        assert dialog.pairs()[0].tolerance_mm==2.5
        reopened=ComparisonMappingDialog(ref,comp,dialog.pairs(),cohort_mappings=mappings)
        try:assert reopened.cohort_mapping('a'*32)==mappings
        finally:reopened.close();reopened.deleteLater()
    finally:dialog.close();dialog.deleteLater()


def test_snapshot_no_overwrite_on_failed_export_and_late_cancel(tmp_path):
    from piriview.quantification.exporting import export_comparison_collection,ExportCancelled
    c,case,plan,job=saved_job(tmp_path);record=execute_job(c.batch.store,job)
    path=job_path(c.batch.store,job);snapshot=read_cohort(path);_,results=validate_snapshot(snapshot)
    destination=tmp_path/'existing.xlsx';destination.write_bytes(b'keep existing output')
    event=Event()
    with pytest.raises(ExportCancelled):
        export_comparison_collection(results,tuple(snapshot['cases']),('current',),destination,c.current_user,'xlsx',
            overwrite=True,cancel=event.is_set,before_publish=event.set,cohort=snapshot)
    assert destination.read_bytes()==b'keep existing output'
    assert read_cohort(path)==snapshot
    assert not list(tmp_path.glob('*.tmp'))


def test_cancelled_job_snapshot_and_resume(tmp_path):
    c,case,plan,job=saved_job(tmp_path);event=Event();event.set()
    record=execute_job(c.batch.store,job,event);path=job_path(c.batch.store,job)
    first=read_cohort(path)
    assert record['cases'][0]['status']=='pending'
    assert metric(first['summaries'],'dice')['eligible_count']==0
    assert metric(first['summaries'],'dice')['reasons']=={'case_pending':1}
    event.clear();execute_job(c.batch.store,job,event)
    assert metric(read_cohort(path)['summaries'],'dice')['eligible_count']==1
    assert read_cohort(path,first['snapshot_digest'])==first


def test_snapshot_resource_failure_retains_case_results(tmp_path,monkeypatch):
    import piriview.batch.statistics as jobs
    c,case,plan,job=saved_job(tmp_path);record=execute_job(c.batch.store,job)
    path=job_path(c.batch.store,job);snapshot=read_cohort(path)
    before=(path/(case.case_id+'.json')).read_bytes()
    monkeypatch.setattr(jobs,'MAX_RESULT_BYTES',512)
    with pytest.raises(ValueError):jobs.save_cohort(path,record,c.current_user)
    assert (path/(case.case_id+'.json')).read_bytes()==before
    monkeypatch.undo()
    assert read_cohort(path)==snapshot


def test_reported_metric_selection_frozen_and_exported(tmp_path):
    c,case,plan,job=saved_job(tmp_path)
    plan=replace(plan,cohort_options=replace(plan.cohort_options,metric_ids=('dice','hd95_mm'),micro=False))
    job=create_job(c.batch.store,(case.case_id,),plan);execute_job(c.batch.store,job)
    snapshot=read_cohort(job_path(c.batch.store,job))
    assert {r['metric_id'] for r in snapshot['summaries']}=={'dice','hd95_mm'}
    export_job(c.batch.store,job,tmp_path/'selected.zip','csv_zip')
    with ZipFile(tmp_path/'selected.zip') as z:
        rows=list(csv.DictReader(io.StringIO(z.read('results.csv').decode('utf-8-sig'))))
        assert {r['Metric'].lstrip("'") for r in rows}=={'dice','hd95_mm'}


def test_freshness_missing_and_changed_originals(tmp_path):
    c,case,plan,job=saved_job(tmp_path);record=execute_job(c.batch.store,job);row=record['cases'][0]
    source=tmp_path/'Demo_CT-X0090_CT.nii';before=source.read_bytes()
    source.unlink()
    assert comparison_freshness(c.batch.store,row)=='unverified'
    source.write_bytes(b'changed original')
    assert comparison_freshness(c.batch.store,row)=='stale'
    source.write_bytes(before)
    assert comparison_freshness(c.batch.store,row)=='current'


def test_saved_ui_cohort_and_input_changes_do_not_reinterpret(app,tmp_path):
    from piriview.ui.batch_statistics import BatchStatisticsDialog
    c,case,plan,job=saved_job(tmp_path);execute_job(c.batch.store,job)
    snapshot=read_cohort(job_path(c.batch.store,job))
    dialog=BatchStatisticsDialog(SimpleNamespace(batch=c.batch),(case.case_id,))
    try:
        dialog.show();app.processEvents()
        assert dialog.history_tabs.tabText(2)=='Cohort summary'
        assert dialog.history_tabs.currentIndex()==2
        assert dialog.cohort_results.rowCount()==len(snapshot['summaries'])
        assert float(dialog.cohort_results.item(0,5).text())==snapshot['summaries'][0]['mean']
        assert 'current' in dialog.jobs.currentText()
        dialog.surface_tolerance.setValue(99);dialog.micro_summary.setChecked(False)
        dialog.show_job()
        assert dialog.comparison_results.item(0,13).text()=='3'
        assert read_cohort(job_path(c.batch.store,job))==snapshot
    finally:dialog.close();dialog.deleteLater()


from test_batch_inference import batch as accepted_batch


def test_saved_prediction_origin_drives_metadata_suggestions(accepted_batch):
    from test_batch_inference import run,accept
    from piriview.batch.statistics_selection import discover
    c,cases,*_=accepted_batch
    run(accepted_batch);accept(accepted_batch)
    case=c.batch.store.catalogue.case(cases[0].case_id)
    choices=discover(c.batch.store,(case.case_id,))
    accepted=[m for m in choices[0].segmentations if m.accepted_prediction]
    assert len(accepted)==2
    assert prediction_defaults(choices)=={case.case_id:(case.target_map_id,None)}
    assert prediction_defaults(choices,{case.case_id:accepted[0].segmentation_id})=={
        case.case_id:(case.target_map_id,accepted[0].segmentation_id)}
