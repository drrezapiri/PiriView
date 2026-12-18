"""Explicit statistics controls and Batch Workspace task UI."""
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox,QFileDialog
from piriview.core.events import ViewerEvent
from test_import_ui import app,viewer
from test_statistics_palette import open_pair,wait_for_statistics
from test_statistics_refinements import fusion_pair
from test_batch_ui import populate_batch


def test_captured_plane_survives_scrolling_and_cell_changes(app,viewer,tmp_path):
    identity=open_pair(viewer,tmp_path);c=viewer.controller;p=viewer.statistics_palette
    c.assign_series_to_cell(identity,cell_id=1);c.set_slice(1,1)
    p.scope.setCurrentIndex(p.scope.findData('oblique_plane'))
    c.select_cell(1);p.capture_plane_button.click()
    assert 'C2' in p.plane_summary.text() and '#2' in p.plane_summary.text()
    p.calculate();wait_for_statistics(app,viewer)
    result=p.last_result;assert result is not None,p.status.text()
    c.select_cell(0);c.set_slice(1,0);app.processEvents()
    assert p.last_result is result
    assert p._captured_plane.slice_index==1
    assert all('cell2:axial:slice2' in b.scope.scope_id for b in p._bindings())
    c.select_cell(1);p.capture_plane_button.click()
    assert p._captured_plane.slice_index==0 and p.last_result is None


def test_batch_statistics_dialog_runs_resumes_and_exports_without_ai(app,viewer,tmp_path,monkeypatch):
    from piriview.ui.batch_statistics import BatchStatisticsDialog
    cases=populate_batch(viewer,tmp_path);actions=viewer.batch_actions
    errors=[];monkeypatch.setattr(QMessageBox,'warning',lambda *a:errors.append(a[-1]))
    dialog=BatchStatisticsDialog(actions,tuple(c.case_id for c in cases),viewer)
    before=viewer.controller.project_stamp()
    assert viewer.ai_runtime is None and not actions.batch.active
    dialog.run_new()
    assert not errors,errors
    assert dialog.table.rowCount()==3
    assert all(dialog.table.item(i,2).text()=='succeeded' for i in range(3))
    assert viewer.controller.project_stamp()==before
    run=dialog.job_id;dialog.resume();assert dialog.job_id==run
    from piriview.batch.statistics import StatisticsPlan
    saved=StatisticsPlan.from_record(dialog.jobs.currentData()['plan'])
    dialog.clear_labels_button.click();dialog.use_saved_settings()
    assert dialog.plan()==saved
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(tmp_path/'cohort.zip'),'CSV package (*.zip)'))
    dialog.export();assert (tmp_path/'cohort.zip').exists() and not errors
    dialog.close();dialog.deleteLater()
