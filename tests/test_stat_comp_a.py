"""STAT-COMP-A: explicit saved-mask identity and versioned overlap evidence."""
import json
import csv
from io import StringIO
from zipfile import ZipFile
from types import SimpleNamespace

import numpy as np
import pytest

from piriview.app.batch_structure import BatchStructureDraft
from piriview.app.importing import ImportChoice, ImportRole
from piriview.batch.models import Definition
from piriview.batch.statistics import job_path, read_job, read_result
from piriview.core.provenance import Attribution, UserIdentity
from piriview.quantification.comparison import CaseComparison, ComparisonPlan
from piriview.quantification.comparison import (LabelPair, calculate_comparison,
    decode_comparison_result, normalize_label_name, suggest_pairs)
from piriview.ui.batch_statistics import BatchStatisticsDialog, ComparisonMappingDialog
from test_batch import setup_batch
from test_file_import import write_nifti
from test_import_ui import app, viewer
from test_stat_sel_a import lung_cases
from uuid import uuid4


def _pair_metrics(reference,comparison):
    first=SimpleNamespace(segmentation_id='seg:ref',name='Reference',values=reference,
        affine=np.eye(4),labels=(SimpleNamespace(name='Target',value=1),))
    second=SimpleNamespace(segmentation_id='seg:comparison',name='Comparison',values=comparison,
        affine=np.eye(4),labels=(SimpleNamespace(name='target_ai',value=3),))
    segmentation=SimpleNamespace(maps=lambda:(first,second),get=lambda value:
        {first.segmentation_id:first,second.segmentation_id:second}[value],revision=1)
    case=SimpleNamespace(case_id='a'*32,current=SimpleNamespace(sha256='b'*64))
    selection=CaseComparison(case.case_id,first.segmentation_id,second.segmentation_id,
                             (LabelPair('Target',1,'target_ai',3),))
    result=calculate_comparison(SimpleNamespace(segmentation=segmentation),case,selection,
                                UserIdentity('local:comparison','tester'))
    return result, {m.metric_id:m for m in result.pairs[0].metrics}


@pytest.mark.parametrize(('reference','comparison','status','expected'),[
    ([0,0,0,0],[0,0,0,0],'both_empty_agreement',(0,0,0,1,1,None,None)),
    ([1,1,0,0],[0,0,0,0],'reference_only',(0,0,2,0,0,None,0)),
    ([0,0,0,0],[3,3,0,0],'comparison_only',(0,2,0,0,0,0,None)),
    ([1,1,0,0],[3,3,0,0],'both_present',(2,0,0,1,1,1,1)),
    ([1,1,0,0],[0,0,3,3],'both_present',(0,2,2,0,0,0,0)),
    ([1,1,1,0],[3,0,3,3],'both_present',(2,1,1,2/3,1/2,2/3,2/3)),
])
def test_overlap_and_empty_policy(reference,comparison,status,expected):
    result,metric=_pair_metrics(np.asarray(reference,dtype=np.uint8).reshape(1,1,4),
                                np.asarray(comparison,dtype=np.uint8).reshape(1,1,4))
    assert result.pairs[0].status==status
    assert tuple(metric[k].value for k in ('tp_count','fp_count','fn_count','dice','iou','precision','recall'))==expected
    for name in ('precision','recall'):
        if metric[name].value is None:
            assert (metric[name].status,metric[name].reason)==('unavailable','empty_denominator')
    assert decode_comparison_result(json.loads(json.dumps(result.to_dict())))==result


def test_semantic_name_suggestions_and_manual_override():
    labels=lambda *names:tuple(SimpleNamespace(name=name,value=index+1) for index,name in enumerate(names))
    assert normalize_label_name('Left_Lung')==normalize_label_name('left lung')
    assert suggest_pairs(labels('Trachea','Left lung'),labels('leftlung_ai','trachea_AI'))=={1:2,2:1}
    assert suggest_pairs(labels('Left lung'),labels('left-lung_ai','left_lung_pred'))=={}
    # Equal numeric values alone never establish label correspondence.
    assert suggest_pairs(labels('Left lung'),labels('Right lung'))=={}


def test_mapping_dialog_suggestion_is_editable_and_ambiguity_stays_unmapped(app):
    label=lambda name,value:SimpleNamespace(name=name,value=value)
    ref=SimpleNamespace(labels=(label('Trachea',1),))
    other=SimpleNamespace(labels=(label('trachea_ai',3),label('Other',9)))
    dialog=ComparisonMappingDialog(ref,other)
    try:
        choice=dialog.table.cellWidget(0,1)
        assert dialog.table.cellWidget(0,0).currentData()==1
        assert choice.currentData()==3
        choice.setCurrentIndex(choice.findData(9))
        assert dialog.pairs()==(LabelPair('Trachea',1,'Other',9),)
    finally:dialog.close();dialog.deleteLater()
    ambiguous=SimpleNamespace(labels=(label('trachea_ai',3),label('trachea_pred',9)))
    dialog=ComparisonMappingDialog(ref,ambiguous)
    try:
        assert dialog.table.cellWidget(0,0).currentData() is None
        assert dialog.table.cellWidget(0,1).currentData() is None
        dialog.table.cellWidget(0,0).setCurrentIndex(1)
        dialog.table.cellWidget(0,1).setCurrentIndex(1)
        assert dialog.pairs()[0].comparison_value==3
    finally:dialog.close();dialog.deleteLater()


def test_one_comparison_label_can_be_explicitly_reused_for_two_reference_labels(app):
    label=lambda name,value:SimpleNamespace(name=name,value=value)
    ref=SimpleNamespace(segmentation_id='ref',name='Multiclass',
        values=np.array([[[1,2,2,0]]],dtype=np.uint8),affine=np.eye(4),
        labels=(label('Right lung',1),label('Right lung — Subregion',2)))
    other=SimpleNamespace(segmentation_id='manual',name='Manual segments',
        values=np.array([[[7,7,0,0]]],dtype=np.uint8),affine=np.eye(4),
        labels=(label('Right',7),))
    dialog=ComparisonMappingDialog(ref,other)
    try:
        assert dialog.table.rowCount()==1
        assert dialog.table.cellWidget(0,0).currentData() is None
        assert dialog.table.cellWidget(0,1).currentData() is None
        # The subregion can be the only Reference label in a comparison.
        dialog.table.cellWidget(0,0).setCurrentIndex(dialog.table.cellWidget(0,0).findData(2))
        dialog.table.cellWidget(0,1).setCurrentIndex(1)
        assert dialog.pairs()==(LabelPair('Right lung — Subregion',2,'Right',7),)
        dialog.add_pair_button.click()
        assert dialog.table.rowCount()==2
        dialog.table.cellWidget(1,0).setCurrentIndex(dialog.table.cellWidget(1,0).findData(1))
        dialog.table.cellWidget(1,1).setCurrentIndex(1)
        pairs=dialog.pairs()
        assert [(p.reference_value,p.comparison_value) for p in pairs]==[(2,7),(1,7)]
        reopened=ComparisonMappingDialog(ref,other,pairs)
        try:
            assert reopened.pairs()==pairs
        finally:reopened.close();reopened.deleteLater()
        case=SimpleNamespace(case_id='a'*32,current=SimpleNamespace(sha256='b'*64))
        selection=CaseComparison(case.case_id,'ref','manual',pairs)
        maps={'ref':ref,'manual':other}
        segmentation=SimpleNamespace(maps=lambda:tuple(maps.values()),get=lambda key:maps[key],revision=1)
        result=calculate_comparison(SimpleNamespace(segmentation=segmentation),case,selection,
                                    UserIdentity('local:comparison','tester'))
        counts=[tuple(next(m.value for m in pair.metrics if m.metric_id==key)
                      for key in ('tp_count','fp_count','fn_count')) for pair in result.pairs]
        assert counts==[(1,1,1),(1,1,0)]
        assert decode_comparison_result(json.loads(json.dumps(result.to_dict())))==result
        dialog.add_pair_button.click()
        dialog.table.cellWidget(2,0).setCurrentIndex(dialog.table.cellWidget(2,0).findData(2))
        dialog.table.cellWidget(2,1).setCurrentIndex(1)
        with pytest.raises(ValueError,match='duplicate'):dialog.pairs()
        dialog.table.cellWidget(2,2).click()
        assert dialog.pairs()==pairs
    finally:dialog.close();dialog.deleteLater()


def test_two_explicit_pairs_and_cross_grid_rejection():
    left=np.array([[[1,2,1,0]]],dtype=np.uint8)
    right=np.array([[[7,8,8,0]]],dtype=np.uint8)
    ref=SimpleNamespace(segmentation_id='ref',name='Reader 1',values=left,affine=np.eye(4),
        labels=(SimpleNamespace(name='A',value=1),SimpleNamespace(name='B',value=2)))
    other=SimpleNamespace(segmentation_id='other',name='Reader 2',values=right,affine=np.eye(4),
        labels=(SimpleNamespace(name='Different A',value=7),SimpleNamespace(name='Different B',value=8)))
    maps={'ref':ref,'other':other}
    prepared=SimpleNamespace(segmentation=SimpleNamespace(maps=lambda:tuple(maps.values()),
        get=lambda key:maps[key],revision=1))
    case=SimpleNamespace(case_id='c'*32,current=SimpleNamespace(sha256='d'*64))
    pairs=(LabelPair('A',1,'Different A',7),LabelPair('B',2,'Different B',8))
    selection=CaseComparison(case.case_id,'ref','other',pairs)
    result=calculate_comparison(prepared,case,selection,UserIdentity('local:comparison','tester'))
    assert len(result.pairs)==2
    assert [tuple(m.value for m in row.metrics[-3:]) for row in result.pairs]==[(1,0,1),(1,1,0)]
    two_targets=CaseComparison(case.case_id,'ref','other',(
        LabelPair('A',1,'Different A',7),LabelPair('A',1,'Different B',8)))
    repeated=calculate_comparison(prepared,case,two_targets,UserIdentity('local:comparison','tester'))
    assert len(repeated.pairs)==2
    assert decode_comparison_result(json.loads(json.dumps(repeated.to_dict())))==repeated
    other.affine=other.affine.copy();other.affine[0,3]=1
    with pytest.raises(ValueError,match='same-grid'):
        calculate_comparison(prepared,case,selection,UserIdentity('local:comparison','tester'))


def _case_with_second_mask(controller,tmp_path):
    case,=lung_cases(controller,tmp_path)[:1]
    mask=write_nifti(tmp_path/'prediction.nii',np.full((3,4,5),7,np.uint8))
    mask.with_suffix('.json').write_text(json.dumps({'labels':{'7':'Right lung_AI'}}))
    scan=controller.scan_import([mask]);draft=BatchStructureDraft(controller.batch,case.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                              case.bindings[0].dataset_id,True),))
    updated,=draft.commit()
    outline=controller.batch.store.case_outline(updated.case_id)
    return updated,outline


def test_batch_comparison_job_roundtrip_export_and_stale_checkpoint(tmp_path):
    c=setup_batch(tmp_path,labels=())
    case,outline=_case_with_second_mask(c,tmp_path)
    ref,other=outline.segmentations
    selection=CaseComparison(case.case_id,ref.segmentation_id,other.segmentation_id,
        (LabelPair(ref.labels[0].name,ref.labels[0].value,other.labels[0].name,other.labels[0].value),))
    plan=ComparisonPlan((selection,))
    assert ComparisonPlan.from_record(json.loads(json.dumps(plan.to_record())))==plan
    job=c.batch.create_statistics_job((case.case_id,),plan)
    assert read_job(c.batch.store,job)['schema_version']==4
    before=c.batch.store.path.read_bytes()
    record=c.batch.run_statistics_job(job)
    assert record['cases'][0]['status']=='succeeded',record
    assert c.batch.store.path.read_bytes()==before
    result=read_result(job_path(c.batch.store,job),record['cases'][0])
    assert result.pairs[0].metrics[0].value==1
    assert result.reference.segmentation_id==ref.segmentation_id
    assert result.comparison.segmentation_id==other.segmentation_id
    assert result.checkpoint_sha256==case.current.sha256
    original=(job_path(c.batch.store,job)/(case.case_id+'.json')).read_bytes()
    c.batch.export_statistics_job(job,tmp_path/'comparison.zip','csv_zip')
    assert (tmp_path/'comparison.zip').exists()
    with ZipFile(tmp_path/'comparison.zip') as archive:
        rows=list(csv.DictReader(StringIO(archive.read('results.csv').decode('utf-8'))))
        assert {row['Metric'].removeprefix("'") for row in rows}=={'dice','iou','precision','recall',
            'tp_count','fp_count','fn_count'}
        assert len(json.loads(archive.read('analyses.json')))==1
    c.batch.export_statistics_job(job,tmp_path/'comparison.xlsx','xlsx')
    assert (tmp_path/'comparison.xlsx').is_file()
    with pytest.raises(FileExistsError):
        c.batch.export_statistics_job(job,tmp_path/'comparison.zip','csv_zip')
    assert (job_path(c.batch.store,job)/(case.case_id+'.json')).read_bytes()==original
    # Retrying a job with an existing result must not replace that result.
    from piriview.batch.statistics import write_job
    recorded=read_job(c.batch.store,job)
    recorded['cases'][0]['status']='failed'
    write_job(job_path(c.batch.store,job),recorded)
    rejected=c.batch.run_statistics_job(job)
    assert rejected['cases'][0]['status']=='failed'
    assert 'existing comparison result' in rejected['cases'][0]['reason']
    assert (job_path(c.batch.store,job)/(case.case_id+'.json')).read_bytes()==original
    recorded['cases'][0]['status']='succeeded'
    recorded['cases'][0]['reason']=''
    write_job(job_path(c.batch.store,job),recorded)
    # A later checkpoint does not rewrite this result or substitute its new masks.
    extra=write_nifti(tmp_path/'later-mask.nii',np.full((3,4,5),8,dtype=np.uint8))
    scan=c.scan_import([extra]);draft=BatchStructureDraft(c.batch,case.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                              case.bindings[0].dataset_id,True),))
    draft.commit()
    changed=c.batch.run_statistics_job(job)
    assert changed['cases'][0]['status']=='changed'
    assert (job_path(c.batch.store,job)/(case.case_id+'.json')).read_bytes()==original
    assert read_result(job_path(c.batch.store,job),changed['cases'][0])==result
    c.batch.export_statistics_job(job,tmp_path/'stale-comparison.zip','csv_zip')
    assert (tmp_path/'stale-comparison.zip').exists()
    with ZipFile(tmp_path/'stale-comparison.zip') as archive:
        assert list(csv.DictReader(StringIO(archive.read('cases.csv').decode('utf-8'))))[0]['Status']=="'changed"


def test_comparison_ui_mode_manual_mapping_and_run(viewer,app,tmp_path):
    owner=viewer.controller.current_user
    definition=Definition(uuid4().hex,'Comparison cases',Attribution.capture(owner),labels=(),required_channels=('image',))
    viewer.controller.batch.attach(viewer.controller.batch.create(tmp_path/'study.piribatch',definition))
    case,outline=_case_with_second_mask(viewer.controller,tmp_path)
    dialog=BatchStatisticsDialog(viewer.batch_actions,(case.case_id,),viewer)
    try:
        dialog.show();app.processEvents()
        dialog.analysis_type.setCurrentIndex(dialog.analysis_type.findData('comparison'))
        assert dialog.comparison_panel.isVisible()
        assert not dialog.channels.isVisible()
        reference,comparison,_=dialog.comparison_controls[case.case_id]
        reference.setCurrentIndex(reference.findData(outline.segmentations[0].segmentation_id))
        comparison.setCurrentIndex(comparison.findData(outline.segmentations[1].segmentation_id))
        assert not dialog.comparison_run.isEnabled()
        mapping=ComparisonMappingDialog(outline.segmentations[0],outline.segmentations[1],parent=dialog)
        try:
            assert mapping.pairs()[0].comparison_value==7
            mapping.table.cellWidget(0,1).setCurrentIndex(0)
            with pytest.raises(ValueError,match='Choose both labels'):mapping.pairs()
            mapping.table.cellWidget(0,1).setCurrentIndex(1)
            dialog.comparison_pairs[case.case_id]=mapping.pairs()
        finally:mapping.close();mapping.deleteLater()
        dialog._comparison_valid()
        assert dialog.comparison_run.isEnabled()
        dialog.comparison_run.click()
        assert dialog.table.item(0,2).text()=='succeeded · current'
        assert dialog.comparison_results.rowCount()==1
        assert dialog.comparison_results.item(0,3).text()=='1.0'
    finally:dialog.close();dialog.deleteLater()
