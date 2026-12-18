"""Exact saved segmentation selection for ordinary Batch Statistics."""
from dataclasses import replace
import json

import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from piriview.app.batch import DirectCaseSpec
from piriview.app.batch_statistics import bindings_for_case
from piriview.app.batch_structure import BatchStructureDraft
from piriview.app.importing import ImportChoice, ImportRole
from piriview.batch.models import Definition
from piriview.batch.statistics import StatisticsPlan, job_path, read_job, read_result
from piriview.batch.statistics_presets import load_preset, save_preset
from piriview.batch.statistics_selection import (CaseChoice, SavedCaseSelection, SavedLabel,
    discover, freeze_choices, label_options)
from piriview.batch.storage import BatchLabelOutline, BatchSegmentationOutline
from piriview.core.provenance import Attribution
from piriview.project.service import prepare_workspace
from piriview.ui.batch_statistics import BatchStatisticsDialog
from piriview.ui.batch_workspace import NODE_ROLE
from test_batch import setup_batch, register
from test_file_import import write_nifti
from test_import_ui import app, viewer
from uuid import uuid4


def lung_cases(c, tmp_path, second_label='Right lung', first_extra_label=None):
    paths=[]
    for number,value,name in ((90,1,'Right lung'),(78,3,second_label)):
        image=write_nifti(tmp_path/f'Demo_CT-X{number:04d}_CT.nii',
                          np.arange(60,dtype=np.int16).reshape(3,4,5)+number)
        mask=write_nifti(tmp_path/f'Demo_CT-X{number:04d}_Segmentation_Multiclass.nii',
                         np.full((3,4,5),value,dtype=np.uint8))
        labels={str(value):name}
        if number==90 and first_extra_label:labels['2']=first_extra_label
        mask.with_suffix('.json').write_text(json.dumps({'labels':labels}))
        paths.extend((image,mask))
    scan=c.scan_import(paths);choices=[];specs=[]
    for number in (90,78):
        image=next(item for item in scan.candidates if item.name==f'Demo_CT-X{number:04d}_CT.nii')
        mask=next(item for item in scan.candidates if item.name==f'Demo_CT-X{number:04d}_Segmentation_Multiclass.nii')
        choices.extend((ImportChoice(image.key,ImportRole.IMAGE,reviewed=True),
                        ImportChoice(mask.key,ImportRole.SEGMENTATION,image.key,True)))
        specs.append(DirectCaseSpec(image.key,f'X{number:04d}',f'Patient {number}'))
    return c.batch.add_associated_cases(scan,choices,specs)


def test_observed_two_cases_use_exact_ids_and_values_and_match_old_numeric_results(tmp_path):
    c=setup_batch(tmp_path,labels=());cases=lung_cases(c,tmp_path)
    ids=tuple(case.case_id for case in cases);choices=discover(c.batch.store,ids)
    assert all(case.target_map_id=='' for case in cases)
    assert len({choice.selected_id for choice in choices})==2
    assert label_options(choices,{ch.case_id:ch.selected_id for ch in choices})[0].available==2
    selections=freeze_choices(choices,{ch.case_id:ch.selected_id for ch in choices},('Right lung',))
    assert [row.labels[0].value for row in selections]==[1,3]
    plan=StatisticsPlan(('image',),('Right lung',),case_selections=selections,
                        metric_ids=('region_count','volume_mm3','mean'))
    assert StatisticsPlan.from_record(json.loads(json.dumps(plan.to_record())))==plan
    job=c.batch.create_statistics_job(ids,plan)
    before=c.batch.store.path.read_bytes()
    result=c.batch.run_statistics_job(job)
    assert [row['status'] for row in result['cases']]==['succeeded','succeeded'],result
    assert read_job(c.batch.store,job)['schema_version']==2
    assert c.batch.store.path.read_bytes()==before
    for case,row,selection in zip(cases,result['cases'],selections):
        exact=read_result(job_path(c.batch.store,job),row)
        old_name=c.batch.store.case_outline(case.case_id).segmentations[0].name
        old=StatisticsPlan(('image',),('Right lung',),segmentation_name=old_name,
                           metric_ids=plan.metric_ids)
        document,resolver=c.batch.store.read_case(case.case_id)
        prepared=prepare_workspace(document,resolver)
        assert bindings_for_case(prepared,case,plan)==bindings_for_case(prepared,case,old)
        assert selection.segmentation_id==prepared.segmentation.maps()[0].segmentation_id
        legacy_job=c.batch.create_statistics_job((case.case_id,),old)
        legacy_row=c.batch.run_statistics_job(legacy_job)['cases'][0]
        assert legacy_row['status']=='succeeded'
        assert exact.metrics==read_result(job_path(c.batch.store,legacy_job),legacy_row).metrics
    c.batch.export_statistics_job(job,tmp_path/'cohort.zip','csv_zip')
    assert (tmp_path/'cohort.zip').is_file()
    assert all(row['status']=='succeeded' for row in c.batch.run_statistics_job(job)['cases'])


def test_multiple_masks_require_a_choice_and_exact_tree_choice_wins(tmp_path):
    c=setup_batch(tmp_path,labels=());first,second=lung_cases(c,tmp_path)
    extra=write_nifti(tmp_path/'Manual-segments.nii',np.full((3,4,5),5,np.uint8))
    scan=c.scan_import([extra]);draft=BatchStructureDraft(c.batch,first.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                               first.bindings[0].dataset_id,True),))
    updated,=draft.commit()
    choices=discover(c.batch.store,(updated.case_id,second.case_id))
    assert choices[0].selected_id is None and choices[1].selected_id is not None
    with pytest.raises(ValueError,match='choose a saved segmentation'):
        freeze_choices(choices,{ch.case_id:ch.selected_id for ch in choices},('Right lung',))
    checked=discover(c.batch.store,(updated.case_id,second.case_id),
                     {updated.case_id:updated.segmentation_ids[0]})
    assert checked[0].selected_id==updated.segmentation_ids[0]
    chosen=freeze_choices(checked,{ch.case_id:ch.selected_id for ch in checked},('Right lung',))
    assert chosen[0].segmentation_id==updated.segmentation_ids[0]
    template_dir=tmp_path/'template'
    template_owner=setup_batch(template_dir,labels=('Target A',))
    template=register(template_owner,template_dir,2)
    new_scan=template_owner.scan_import([write_nifti(template_dir/'other-mask.nii',np.full((3,4,5),7,np.uint8))])
    draft=BatchStructureDraft(template_owner.batch,template.case_id)
    draft.add_segmentations(new_scan,(ImportChoice(new_scan.candidates[0].key,ImportRole.SEGMENTATION,
                                                  template.bindings[0].dataset_id,True),))
    template,=draft.commit()
    assert discover(template_owner.batch.store,(template.case_id,))[0].selected_id==template.target_map_id
    assert discover(template_owner.batch.store,(template.case_id,),
                    {template.case_id:template.segmentation_ids[1]})[0].selected_id==template.segmentation_ids[1]


def test_partial_label_availability_and_duplicate_names_fail_before_job(tmp_path):
    c=setup_batch(tmp_path,labels=());cases=lung_cases(c,tmp_path,second_label='Left lung')
    choices=discover(c.batch.store,tuple(case.case_id for case in cases))
    mapping={ch.case_id:ch.selected_id for ch in choices}
    assert [(row.name,row.available,row.total) for row in label_options(choices,mapping)]==[
        ('Left lung',1,2),('Right lung',1,2)]
    with pytest.raises(ValueError,match='X0078.*missing'):
        freeze_choices(choices,mapping,('Right lung',))
    independent=freeze_choices(choices,mapping,{cases[0].case_id:('Right lung',),
                                                cases[1].case_id:('Left lung',)})
    assert tuple(row.labels[0].name for row in independent)==('Right lung','Left lung')
    plan=StatisticsPlan(('image',),('Left lung','Right lung'),case_selections=independent,
                        metric_ids=('region_count','volume_mm3','mean'))
    job=c.batch.create_statistics_job(tuple(case.case_id for case in cases),plan)
    assert read_job(c.batch.store,job)['schema_version']==3
    result=c.batch.run_statistics_job(job)
    assert [case['status'] for case in result['cases']]==['succeeded','succeeded']
    assert StatisticsPlan.from_record(json.loads(json.dumps(plan.to_record())))==plan
    first=choices[0]
    labels=(BatchLabelOutline(1,'Right lung',(1,2,3),False),
            BatchLabelOutline(2,'Right lung',(4,5,6),False))
    duplicate=(replace(first,segmentations=(BatchSegmentationOutline(first.selected_id,'duplicate',labels),)),)
    with pytest.raises(ValueError,match='duplicate label name'):
        label_options(duplicate,{first.case_id:first.selected_id})


def test_no_shared_label_names_and_recorded_empty_regions_run_independently(viewer,tmp_path):
    owner=viewer.controller.current_user
    definition=Definition(uuid4().hex,'Independent cohort',Attribution.capture(owner),
                          labels=(),required_channels=('image',))
    viewer.controller.batch.attach(viewer.controller.batch.create(tmp_path/'study.piribatch',definition))
    cases=lung_cases(viewer.controller,tmp_path,second_label='Left lung',
                     first_extra_label='Right lung — Subregion')
    dialog=BatchStatisticsDialog(viewer.batch_actions,tuple(case.case_id for case in cases),viewer)
    try:
        assert dialog.run_button.isEnabled()
        assert [tuple(label.name for label in row.labels) for row in dialog.plan().case_selections]==[
            ('Right lung','Right lung — Subregion'),('Left lung',)]
        dialog.run_new()
        record=dialog.jobs.currentData()
        assert record['schema_version']==3
        assert [row['status'] for row in record['cases']]==['succeeded','succeeded']
        first=read_result(job_path(viewer.controller.batch.store,record['job_id']),record['cases'][0])
        region_key=next(key for key,name in first.region_metadata if name.endswith('Subregion'))
        assert any(m.region_key==region_key and m.metric_id=='region_count' and m.value==0
                   for m in first.metrics)
        assert any(m.region_key==region_key and m.metric_id=='mean' and m.value is None
                   and m.reason=='empty_region' for m in first.metrics)
        viewer.controller.batch.export_statistics_job(record['job_id'],tmp_path/'independent.zip','csv_zip')
        assert (tmp_path/'independent.zip').is_file()
        dialog.clear_labels_button.click()
        assert not dialog.run_button.isEnabled()
        dialog.use_saved_settings()
        assert dialog.plan()==StatisticsPlan.from_record(record['plan'])
    finally:
        dialog.close();dialog.deleteLater()


def test_old_job_file_is_read_without_rewriting_and_preset_strips_case_ids(tmp_path):
    c=setup_batch(tmp_path,labels=());case,=lung_cases(c,tmp_path)[:1]
    name=c.batch.store.case_outline(case.case_id).segmentations[0].name
    old=StatisticsPlan(('image',),('Right lung',),segmentation_name=name)
    job=c.batch.create_statistics_job((case.case_id,),old)
    path=job_path(c.batch.store,job)/'job.json';old_bytes=path.read_bytes()
    assert read_job(c.batch.store,job)['schema_version']==1
    assert path.read_bytes()==old_bytes
    record=json.loads(old_bytes);record['plan'].pop('case_selections');record['plan'].pop('histogram_bins')
    assert StatisticsPlan.from_record(record['plan'])==old
    selection=freeze_choices(discover(c.batch.store,(case.case_id,)),
                             {case.case_id:c.batch.store.case_outline(case.case_id).segmentations[0].segmentation_id},
                             ('Right lung',))
    plan=replace(old,segmentation_name='',case_selections=selection)
    preset_path=tmp_path/'calculation.json'
    save_preset(preset_path,plan)
    assert not load_preset(preset_path,'calculation').case_selections
    assert case.case_id not in preset_path.read_text()


def test_exact_saved_identity_never_falls_back_to_a_display_name(tmp_path):
    c=setup_batch(tmp_path,labels=());case,=lung_cases(c,tmp_path)[:1]
    original=c.batch.store.case_outline(case.case_id).segmentations[0]
    forged=StatisticsPlan(('image',),('Right lung',),case_selections=(
        SavedCaseSelection(case.case_id,'seg:missing', (SavedLabel('Right lung',1),)),))
    with pytest.raises(ValueError,match='segmentation'):
        c.batch.create_statistics_job((case.case_id,),forged)
    document,resolver=c.batch.store.read_case(case.case_id);prepared=prepare_workspace(document,resolver)
    with pytest.raises(ValueError,match='segmentation identity'):
        bindings_for_case(prepared,case,forged)
    assert original.name.endswith('Segmentation_Multiclass.nii')


def test_new_job_marks_changed_checkpoint_without_remapping_saved_identity(tmp_path):
    c=setup_batch(tmp_path,labels=());first,second=lung_cases(c,tmp_path)
    choices=discover(c.batch.store,(first.case_id,second.case_id))
    selected=freeze_choices(choices,{ch.case_id:ch.selected_id for ch in choices},('Right lung',))
    job=c.batch.create_statistics_job((first.case_id,second.case_id),
        StatisticsPlan(('image',),('Right lung',),case_selections=selected))
    initial=c.batch.run_statistics_job(job)
    saved_result=(job_path(c.batch.store,job)/(first.case_id+'.json')).read_bytes()
    scan=c.scan_import([write_nifti(tmp_path/'another-mask.nii',np.full((3,4,5),8,np.uint8))])
    draft=BatchStructureDraft(c.batch,first.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                               first.bindings[0].dataset_id,True),))
    draft.commit()
    changed=c.batch.run_statistics_job(job)
    assert [row['status'] for row in changed['cases']]==['changed','succeeded']
    assert changed['plan']==initial['plan']
    assert (job_path(c.batch.store,job)/(first.case_id+'.json')).read_bytes()==saved_result


def test_ui_discovers_saved_labels_and_tree_mapping_for_partial_case(viewer,app,tmp_path,monkeypatch):
    owner=viewer.controller.current_user
    definition=Definition(uuid4().hex,'Lung cohort',Attribution.capture(owner),labels=(),required_channels=('image',))
    viewer.controller.batch.attach(viewer.controller.batch.create(tmp_path/'study.piribatch',definition))
    cases=lung_cases(viewer.controller,tmp_path)
    actions=viewer.batch_actions;actions.show();manager=actions.dialog
    manager.refresh()
    roots=[manager.table.topLevelItem(i) for i in range(manager.table.topLevelItemCount())]
    for root in roots:
        segment=next(root.child(i) for i in range(root.childCount())
                     if root.child(i).data(0,NODE_ROLE)=='segmentation')
        segment.setCheckState(0,Qt.CheckState.Checked)
    case_ids,explicit=manager.statistics_selection()
    assert set(case_ids)=={case.case_id for case in cases}
    assert set(explicit)==set(case_ids)
    warnings=[];monkeypatch.setattr(QMessageBox,'warning',lambda *args:warnings.append(args[-1]))
    dialog=BatchStatisticsDialog(actions,case_ids,viewer,selected_segmentations=explicit)
    try:
        assert dialog.selection_hint.text().startswith('2/2 cases resolved')
        assert dialog.saved_tree.topLevelItemCount()==2
        for index,case in enumerate(cases):
            root=dialog.saved_tree.topLevelItem(index)
            assert root.data(0,Qt.ItemDataRole.UserRole)==case.case_id
            assert root.childCount()==1
            segment=root.child(0)
            assert segment.data(0,Qt.ItemDataRole.UserRole)==explicit[case.case_id]
            assert segment.checkState(0)==Qt.CheckState.Checked
            assert segment.childCount()==1
            assert segment.child(0).text(0)==f'Right lung · value {1 if index==0 else 3}'
            assert segment.child(0).checkState(0)==Qt.CheckState.Checked
        dialog.saved_tree.topLevelItem(0).child(0).child(0).setCheckState(0,Qt.CheckState.Unchecked)
        assert dialog._selected_labels()==('Right lung',)
        assert dialog.saved_tree.topLevelItem(1).child(0).child(0).checkState(0)==Qt.CheckState.Checked
        assert not dialog.run_button.isEnabled()  # The first case needs one checked label.
        dialog.check_all_labels.click()
        assert dialog._selected_labels()==('Right lung',)
        assert dialog.run_button.isEnabled()
        dialog.run_new()
        assert not warnings,warnings
        assert all(dialog.table.item(i,2).text()=='succeeded' for i in range(2))
        assert {row.segmentation_id for row in dialog.plan().case_selections}==set(explicit.values())
        dialog.use_saved_settings()
        assert dialog.plan()==StatisticsPlan.from_record(dialog.jobs.currentData()['plan'])
        narrower=BatchStatisticsDialog(actions,(cases[0].case_id,),viewer)
        try:
            narrower.use_saved_settings()
            assert any('Saved case set differs' in text for text in warnings)
            assert len(narrower.plan().case_selections)==1
        finally:
            narrower.close();narrower.deleteLater()
    finally:
        dialog.close();dialog.deleteLater()


def test_ui_ambiguous_case_tree_selects_multiple_segmentations_and_independent_labels(viewer,tmp_path):
    owner=viewer.controller.current_user
    definition=Definition(uuid4().hex,'Lung cohort',Attribution.capture(owner),labels=(),required_channels=('image',))
    viewer.controller.batch.attach(viewer.controller.batch.create(tmp_path/'study.piribatch',definition))
    first,second=lung_cases(viewer.controller,tmp_path,first_extra_label='Right lung — Subregion')
    scan=viewer.controller.scan_import([write_nifti(tmp_path/'other-mask.nii',
        np.full((3,4,5),5,np.uint8))])
    draft=BatchStructureDraft(viewer.controller.batch,first.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                               first.bindings[0].dataset_id,True),))
    updated,=draft.commit()
    actions=viewer.batch_actions
    dialog=BatchStatisticsDialog(actions,(updated.case_id,second.case_id),viewer)
    try:
        assert dialog.mapping[updated.case_id] is None
        assert not dialog.run_button.isEnabled()
        assert dialog.selection_hint.text().endswith('1/2 resolved.')
        root=dialog.saved_tree.topLevelItem(0)
        assert {root.child(i).data(0,Qt.ItemDataRole.UserRole) for i in range(root.childCount())}==set(updated.segmentation_ids)
        assert not dialog.check_all_labels.isEnabled()
        segment=next(root.child(i) for i in range(root.childCount())
                     if root.child(i).data(0,Qt.ItemDataRole.UserRole)==updated.segmentation_ids[0])
        segment.setCheckState(0,Qt.CheckState.Checked)
        assert dialog.run_button.isEnabled()
        root=dialog.saved_tree.topLevelItem(0)
        assert root.childCount()==len(updated.segmentation_ids)
        selected=next(root.child(i) for i in range(root.childCount())
                      if root.child(i).data(0,Qt.ItemDataRole.UserRole)==updated.segmentation_ids[0])
        assert selected.checkState(0)==Qt.CheckState.Checked
        assert set(dialog._selected_labels())=={'Right lung','Right lung — Subregion'}
        partial=next(selected.child(i) for i in range(selected.childCount())
                     if 'Subregion' in selected.child(i).text(0))
        partial.setCheckState(0,Qt.CheckState.Unchecked)
        assert dialog.run_button.isEnabled()
        partial.setCheckState(0,Qt.CheckState.Checked)
        assert dialog.run_button.isEnabled()
        assert 'own checked labels' in dialog.selection_hint.text()
        assert [tuple(label.name for label in row.labels) for row in dialog.plan().case_selections]==[
            ('Right lung','Right lung — Subregion'),('Right lung',)]
        dialog.check_all_labels.click()
        assert set(dialog._selected_labels())=={'Right lung','Right lung — Subregion'}
        dialog.clear_labels_button.click()
        assert not dialog.run_button.isEnabled()
        dialog.check_all_labels.click()
        root=dialog.saved_tree.topLevelItem(0)
        selected=next(root.child(i) for i in range(root.childCount())
                      if root.child(i).data(0,Qt.ItemDataRole.UserRole)==updated.segmentation_ids[1])
        selected.setCheckState(0,Qt.CheckState.Checked)
        assert dialog.mapping[updated.case_id]==updated.segmentation_ids[1]
        root=dialog.saved_tree.topLevelItem(0)
        assert sum(root.child(i).checkState(0)==Qt.CheckState.Checked for i in range(root.childCount()))==2
        assert dialog.run_button.isEnabled()
        assert len(dialog.plan().case_selections)==3
        dialog.run_new()
        assert [dialog.table.item(i,2).text() for i in range(2)]==['succeeded','succeeded']
        record=dialog.jobs.currentData()
        assert record['schema_version']==5
        first_result=read_result(job_path(viewer.controller.batch.store,record['job_id']),record['cases'][0])
        region_key=next(key for key,name in first_result.region_metadata if name.endswith('Subregion'))
        counts=[metric for metric in first_result.metrics
                if metric.region_key==region_key and metric.metric_id=='region_count']
        means=[metric for metric in first_result.metrics
               if metric.region_key==region_key and metric.metric_id=='mean']
        assert counts and all(metric.value==0 and metric.status=='ok' for metric in counts)
        assert means and all(metric.value is None and metric.reason=='empty_region' for metric in means)
    finally:
        dialog.close();dialog.deleteLater()


def test_ui_tree_resolves_two_cases_with_manual_and_multiclass_masks(viewer,tmp_path,monkeypatch):
    owner=viewer.controller.current_user
    definition=Definition(uuid4().hex,'Lung cohort',Attribution.capture(owner),labels=(),required_channels=('image',))
    viewer.controller.batch.attach(viewer.controller.batch.create(tmp_path/'study.piribatch',definition))
    cases=lung_cases(viewer.controller,tmp_path)
    for case in cases:
        mask=write_nifti(tmp_path/f'{case.name}-manual.nii',np.full((3,4,5),9,np.uint8))
        scan=viewer.controller.scan_import([mask]);draft=BatchStructureDraft(viewer.controller.batch,case.case_id)
        draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                                  case.bindings[0].dataset_id,True),))
        draft.commit()
    errors=[];monkeypatch.setattr(QMessageBox,'warning',lambda *args:errors.append(args[-1]))
    dialog=BatchStatisticsDialog(viewer.batch_actions,tuple(case.case_id for case in cases),viewer)
    try:
        dialog.show()
        assert dialog.selection_hint.text().endswith('0/2 resolved.')
        assert not dialog.run_button.isEnabled()
        for index in range(2):
            root=dialog.saved_tree.topLevelItem(index)
            assert root.childCount()==2
            segment=next(root.child(i) for i in range(root.childCount())
                         if 'Multiclass' in root.child(i).text(0))
            dialog.saved_tree.scrollToItem(segment)
            rect=dialog.saved_tree.visualItemRect(segment)
            QTest.mouseClick(dialog.saved_tree.viewport(),Qt.MouseButton.LeftButton,
                             pos=QPoint(rect.right()-4,rect.center().y()))
            assert segment.checkState(0)==Qt.CheckState.Checked
            assert all(dialog.saved_tree.topLevelItem(previous).child(0).checkState(0)==Qt.CheckState.Checked
                       for previous in range(index+1))
        first=dialog.saved_tree.topLevelItem(0).child(0)
        second=dialog.saved_tree.topLevelItem(1).child(0)
        dialog.saved_tree.scrollToItem(first)
        rect=dialog.saved_tree.visualItemRect(first)
        QTest.mouseClick(dialog.saved_tree.viewport(),Qt.MouseButton.LeftButton,
                         pos=QPoint(rect.right()-4,rect.center().y()))
        assert first.checkState(0)==Qt.CheckState.Unchecked
        assert second.checkState(0)==Qt.CheckState.Checked
        QTest.mouseClick(dialog.saved_tree.viewport(),Qt.MouseButton.LeftButton,
                         pos=QPoint(rect.right()-4,rect.center().y()))
        assert first.checkState(0)==second.checkState(0)==Qt.CheckState.Checked
        QTest.mouseClick(dialog.saved_tree.viewport(),Qt.MouseButton.LeftButton,
                         pos=QPoint(rect.left()+10,rect.center().y()))
        assert first.checkState(0)==Qt.CheckState.Unchecked
        assert second.checkState(0)==Qt.CheckState.Checked
        QTest.mouseClick(dialog.saved_tree.viewport(),Qt.MouseButton.LeftButton,
                         pos=QPoint(rect.left()+10,rect.center().y()))
        assert first.checkState(0)==second.checkState(0)==Qt.CheckState.Checked
        assert dialog.run_button.isEnabled()
        assert dialog._selected_labels()==('Right lung',)
        assert dialog.selection_hint.text().startswith('2/2 cases resolved')
        dialog.clear_labels_button.click()
        assert not dialog.run_button.isEnabled()
        dialog.check_all_labels.click()
        assert dialog.run_button.isEnabled()
        assert all(dialog.saved_tree.topLevelItem(i).child(0).child(0).checkState(0)==Qt.CheckState.Checked
                   for i in range(2))
        assert [row.labels[0].value for row in dialog.plan().case_selections]==[1,3]
        dialog.run_new()
        assert not errors,errors
        assert [dialog.table.item(i,2).text() for i in range(2)]==['succeeded','succeeded']
    finally:
        dialog.close();dialog.deleteLater()


def test_quantitative_labels_from_two_masks_in_one_case_keep_exact_identity(viewer,tmp_path):
    owner=viewer.controller.current_user
    definition=Definition(uuid4().hex,'Two masks',Attribution.capture(owner),
                          labels=(),required_channels=('image',))
    viewer.controller.batch.attach(viewer.controller.batch.create(tmp_path/'study.piribatch',definition))
    case,=lung_cases(viewer.controller,tmp_path)[:1]
    manual=write_nifti(tmp_path/'Manual-segments.nii',np.full((3,4,5),1,np.uint8))
    manual.with_suffix('.json').write_text(json.dumps({'labels':{'1':'Right lung'}}))
    scan=viewer.controller.scan_import([manual])
    draft=BatchStructureDraft(viewer.controller.batch,case.case_id)
    draft.add_segmentations(scan,(ImportChoice(scan.candidates[0].key,ImportRole.SEGMENTATION,
                                               case.bindings[0].dataset_id,True),))
    updated,=draft.commit()
    dialog=BatchStatisticsDialog(viewer.batch_actions,(updated.case_id,),viewer)
    try:
        root=dialog.saved_tree.topLevelItem(0)
        imported,manual_item=(root.child(i) for i in range(2))
        imported.setCheckState(0,Qt.CheckState.Checked)
        assert manual_item.checkState(0)==Qt.CheckState.Unchecked
        manual_item.child(0).setCheckState(0,Qt.CheckState.Checked)
        assert imported.checkState(0)==manual_item.checkState(0)==Qt.CheckState.Checked
        assert dialog.run_button.isEnabled()
        selections=dialog.plan().case_selections
        assert len(selections)==2
        assert {row.segmentation_id for row in selections}==set(updated.segmentation_ids)
        assert [row.labels[0].value for row in selections]==[1,1]
        dialog.run_new()
        record=dialog.jobs.currentData()
        assert record['schema_version']==5
        assert record['cases'][0]['status']=='succeeded'
        result=read_result(job_path(viewer.controller.batch.store,record['job_id']),record['cases'][0])
        counts=[m for m in result.metrics if m.metric_id=='region_count']
        assert len({m.region_key for m in counts})==2
        assert all(m.value==60 for m in counts)
        path=tmp_path/'two-masks.zip'
        viewer.controller.batch.export_statistics_job(record['job_id'],path,'csv_zip')
        assert path.is_file()
        dialog.clear_labels_button.click()
        dialog.use_saved_settings()
        assert dialog.plan()==StatisticsPlan.from_record(record['plan'])
    finally:
        dialog.close();dialog.deleteLater()
