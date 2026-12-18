"""Real Lung lifecycle: calculations follow edits/selections and reject stale work."""
from dataclasses import replace
from threading import Event
from pathlib import Path
import os
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from piriview.ui.workspaces.lung_quick import LungQuickPerfusion
from piriview.segmentation.perfusion_fraction import calculate
from piriview.app.lung_quick import capture
from piriview.core.events import ViewerEvent
from test_import_ui import app,viewer
from test_lung_perfusion_ui import loaded,wait_for
from test_lung_packages_ui import ready
from test_lung_results_ui import controls,select
from test_viewer_workspaces import choose


def quick(viewer):
    return viewer.workspace_manager.context_area.currentWidget().findChild(LungQuickPerfusion)


def expected(viewer,results):
    c=viewer.controller
    source=capture(c,viewer.workspace_presentations.current_fusion(),results.selected_id)
    return f'{calculate(source.snapshot,source.classes,Event()).percent:.1f}%'


def test_fifth_section_selection_edits_undo_redo_and_styles(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller
    sections,results=controls(viewer);q=quick(viewer)
    assert len(sections)==5 and sections[-1].toggle.text()=='Quick Perfusion Defect'
    assert [s.toggle.isChecked() for s in sections]==[True,False,False,False,False]
    assert q.value.text()=='—' and q.source is None
    sections[-1].toggle.click();before=c.segmentation.maps();revision=c.segmentation.revision
    wait_for(app,lambda:q.value.text()==expected(viewer,results))
    assert c.segmentation.maps()==before and c.segmentation.revision==revision
    identity=results.selected_id;token=q.source.key;worker_generation=q.worker.generation
    assert q.name.text()==c.segmentation.get(identity).name and results.isVisible()
    c.segmentation.update_label((identity,1),name='Renamed class',color=(8,9,10));c.segment_tools.changed()
    assert q.source.key==token and q.worker.generation==worker_generation
    # Ordinary brush editing is authoritative; committed storage replaces its snapshot.
    results.edit.click();c.segment_tools.select(0,(identity,1))
    from piriview.segmentation.service import sample_labels
    target=c.segment_tools.target(0)
    sampled=sample_labels(c.segmentation.get(identity),target.source_plane,target.shape)
    point=tuple(np.argwhere(sampled==2)[0]);before_count=calculate(q.source.snapshot,q.source.classes,Event()).defect_count
    c.segment_tools.gesture(0,'begin',point,1,False,None)
    c.segment_tools.gesture(0,'finish',point,1,False,None)
    assert q.value.text()=='—'
    wait_for(app,lambda:q.value.text()==expected(viewer,results))
    assert calculate(q.source.snapshot,q.source.classes,Event()).defect_count>before_count
    edited=q.value.text()
    viewer.segment_controls.undo_button.click();assert q.value.text()=='—'
    wait_for(app,lambda:q.value.text()==expected(viewer,results))
    assert calculate(q.source.snapshot,q.source.classes,Event()).defect_count==before_count
    viewer.segment_controls.redo_button.click();wait_for(app,lambda:q.value.text()==edited)
    viewer.tool_palettes.select('workspace')
    sections[-1].toggle.click();assert q.value.text()=='—' and q.source is None
    assert not any(s.toggle.isChecked() for s in sections) and results.selected_id==identity
    sections[-1].toggle.click();wait_for(app,lambda:q.value.text()==edited)
    choose(viewer,'standard');assert q.value.text()=='—'
    choose(viewer,'lung');assert sections[0].toggle.isChecked() and not sections[-1].toggle.isChecked()


def test_results_generation_invalid_selection_label_and_result_deletion(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller
    sections,results=controls(viewer);q=quick(viewer);original=results.selected_id
    sections[-1].toggle.click();wait_for(app,lambda:q.value.text().endswith('%'))
    post.apply.click();first=results.selected_id
    wait_for(app,lambda:q.value.text()==expected(viewer,results));assert q.name.text()=='POST PROCESS 1'
    select(results,original);post.apply.click();second=results.selected_id
    wait_for(app,lambda:q.value.text()==expected(viewer,results));assert q.name.text()=='POST PROCESS 2'
    select(results,first);assert q.value.text()=='—';wait_for(app,lambda:q.name.text()=='POST PROCESS 1' and q.value.text().endswith('%'))
    select(results,ui.source.mask.segmentation_id);assert q.value.text()=='—' and 'perfusion segmentation' in q.message.text()
    select(results,second)
    unrelated=replace(c.segmentation.get(second),segmentation_id='seg:unrelated',association='Reviewed')
    c.segmentation.add_snapshots((unrelated,),expected_revision=c.segmentation.revision)
    c.segmentation.select((unrelated.segmentation_id,1));c.segment_tools.changed()
    assert results.selected_id is None and q.value.text()=='—'
    select(results,second);wait_for(app,lambda:q.value.text().endswith('%'))
    c.segmentation.delete_segment((second,2));c.segmentation.select((second,1));c.segment_tools.changed()
    assert q.value.text()=='—' and 'missing' in q.message.text()
    c.segmentation.history();c.segmentation.select((second,1));c.segment_tools.changed()
    wait_for(app,lambda:q.value.text().endswith('%'))
    monkeypatch.setattr(QMessageBox,'question',lambda *a,**k:QMessageBox.StandardButton.Yes)
    results.delete.click();assert q.value.text()=='—' and results.selected_id is None
    assert first in {m.segmentation_id for m in c.segmentation.maps()}


def test_project_case_source_transitions_and_layout(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller
    sections,results=controls(viewer);q=quick(viewer);identity=results.selected_id
    fusion=viewer.workspace_presentations.current_fusion()
    sections[-1].toggle.click();wait_for(app,lambda:q.value.text().endswith('%'))
    viewer.resize(1100,700);app.processEvents()
    sections[-1].toggle.setChecked(False);sections[-1].toggle.setChecked(True)
    wait_for(app,lambda:q.value.text().endswith("%"))
    scroll_sections=sections[-1].parentWidget().parentWidget().parentWidget()
    value_position=q.value.mapTo(scroll_sections.viewport(),q.value.rect().topLeft())
    assert 0<=value_position.y() and value_position.y()+q.value.height()<=scroll_sections.viewport().height()
    assert results.isVisible() and q.value.isVisible()
    scroll=viewer.tool_palettes.scroll_area('workspace')
    assert scroll.horizontalScrollBar().maximum()==0
    position=results.mapTo(scroll.viewport(),results.rect().topLeft())
    assert 0<=position.y() and position.y()+results.height()<=scroll.viewport().height()
    assert q.value.width()>=q.value.minimumSizeHint().width()
    folder=Path(os.environ.get('LUNG_SCREENSHOT_DIR',tmp_path));folder.mkdir(exist_ok=True)
    viewer.grab().save(str(folder/f'lung05-{os.environ.get("QT_SCALE_FACTOR","1")}.png'))
    path=tmp_path/'quick-ui.piriview';c.save_project(c.capture_project(viewer.project_presentation()),path)
    document,resolver=c.read_project(path);c.commit_project(c.prepare_project(document,resolver),path,c.project_stamp())
    assert q.value.text()=='—' and results.selected_id == identity
    assert viewer.workspace_presentations.current_fusion() == fusion
    sections[-1].toggle.setChecked(True);wait_for(app,lambda:q.value.text()==expected(viewer,results))
    # Unmasked source / another workflow cannot keep the old metric.
    viewer.workspace_presentations.load_fusion(ui.source.background.masked_metadata['fusion_id'])
    assert q.value.text()=='—'
    c.clear_workspace(reviewed=True);assert q.value.text()=='—' and q.source is None


def test_obsolete_worker_is_cancelled_and_cannot_publish(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller
    sections,results=controls(viewer);q=quick(viewer);original=results.selected_id
    post.apply.click();processed=results.selected_id
    started=Event();release=Event();cancelled=[]
    actual=q.worker.compute
    def delayed(source,request,cancel,progress):
        if source.snapshot.owner_id==processed:
            started.set()
            try:
                release.wait(5)
                cancelled.append(cancel.is_set())
            finally:pass
        return actual(source,request,Event(),progress)  # Simulate a worker that ignores cancellation.
    q.worker.compute=delayed
    sections[-1].toggle.click();wait_for(app,started.is_set)
    old_generation=q.worker.generation
    select(results,original);assert q.value.text()=='—'
    release.set();wait_for(app,lambda:q.value.text()==expected(viewer,results))
    assert cancelled==[True] and q.source.snapshot.owner_id==original
    q.deliver(old_generation,'result',type('Old',(),{'percent':99.9})())
    assert q.value.text()==expected(viewer,results)
    sections[-1].toggle.click();assert q.source is None and q.value.text()=='—'


def test_source_revision_guard_without_event_and_error_states(viewer,app,tmp_path,monkeypatch):
    ui=loaded(viewer,app,tmp_path,monkeypatch);ui.generate.click();c=viewer.controller
    sections,results=controls(viewer);q=quick(viewer);identity=results.selected_id
    sections[-1].toggle.click();wait_for(app,lambda:q.value.text().endswith('%'))
    old=q.source;item=c.segmentation.get(identity)
    for values,message in ((np.zeros_like(item.values),'No classified'),(np.ones_like(item.values),'100.0%')):
        changed=replace(item,values=values)
        c.segmentation.commit(tuple(changed if m.segmentation_id==identity else m for m in c.segmentation.maps()),replace_workspace=True)
        c.segmentation.select((identity,1))
        q.deliver(q.worker.generation,'result',type('Old',(),{'percent':99.9})())
        assert q.value.text()=='—'
        wait_for(app,lambda:message in q.message.text() or q.value.text()==message)
    assert q.source.snapshot.values is not old.snapshot.values


def test_elements_move_refreshes_visible_defect_percentage(viewer, app, tmp_path, monkeypatch):
    from piriview.ui.segment_editing import ElementsDialog
    ready(viewer, app, tmp_path, monkeypatch)
    c = viewer.controller
    sections, results = controls(viewer)
    sections[-1].toggle.click()
    q = quick(viewer)
    wait_for(app, lambda: q.value.text().endswith('%'))
    old = q.value.text()
    results.edit.click()
    c.segment_tools.select(0, (results.selected_id, 1))
    dialog = ElementsDialog(viewer.segment_presenter, viewer)
    try:
        dialog.refresh_elements()
        dialog.list.item(0).setSelected(True)
        assert dialog.destination.count() == 1 and dialog.existing_button.isEnabled()
        dialog.existing_button.click()
        wait_for(app, lambda: q.value.text() == expected(viewer, results))
        assert float(q.value.text()[:-1]) < float(old[:-1])
        viewer.segment_controls.undo_button.click()
        wait_for(app, lambda: q.value.text() == old)
    finally:
        dialog.close()
