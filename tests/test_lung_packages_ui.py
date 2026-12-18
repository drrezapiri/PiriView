from dataclasses import replace
from pathlib import Path
from threading import Event
import os
import numpy as np
import pytest
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QLabel,QTabWidget,QPushButton
from test_import_ui import app,viewer
from test_lung_perfusion_ui import loaded,wait_for
from test_lung_results_ui import controls,select
from test_viewer_workspaces import choose
from piriview.segmentation.packages import PackageLibrary,ProcessingPackage as Package,PackageStep as Step
from piriview.ui.package_editor import PackageEditor
from piriview.ui.package_progress import PackageProgress,run_package_task
from piriview.ui.workspaces.lung_postprocessing import LungPostprocessing


def ready(viewer,app,tmp_path,monkeypatch):
    ui=loaded(viewer,app,tmp_path,monkeypatch);ui.generate.click()
    panel=viewer.workspace_manager.context_area.currentWidget()
    post=panel.findChild(LungPostprocessing)
    post.library=PackageLibrary(tmp_path/'library.json')
    package=Package('test','Cleanup',(Step('open',radius_mm=.5),Step('fill_holes','slices')))
    post.library.save(package);post.reload(package.package_id)
    return ui,post


def test_editor_order_parameters_cancel_and_save(app,tmp_path):
    library=PackageLibrary(tmp_path/'library.json');editor=PackageEditor(library)
    editor.show();editor.name.setText('Example')
    editor.new_operation.setCurrentIndex(editor.new_operation.findData('close'))
    editor.add.click();editor.controls.radius.setValue(1.5)
    editor.new_operation.setCurrentIndex(editor.new_operation.findData('fill_holes'));editor.add.click()
    editor.controls.scope.setCurrentIndex(editor.controls.scope.findData('slices'));editor.controls.limit.setValue(20)
    editor.up.click();editor.save()
    saved=library.load()[0]
    assert saved.steps==(Step('fill_holes','slices',size_limit=20),Step('close',radius_mm=1.5))
    assert saved.steps[0].size_limit==20 and saved.steps[1].radius_mm==1.5
    other=PackageEditor(library,saved);other.name.setText('Discard');other.reject()
    assert library.load()==(saved,)
    editor.deleteLater();other.deleteLater()


def test_four_sections_ai_tabs_suspend_and_resume(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch)
    sections,results=controls(viewer)
    assert [s.toggle.text() for s in sections]==['Volume Selection','Masking','Segmentation','Postprocessing','Quick Perfusion Defect']
    panel=viewer.workspace_manager.context_area.currentWidget();tabs=panel.findChild(QTabWidget)
    assert tabs.tabText(0)=='Threshold' and tabs.currentIndex()==0
    value=sum(ui.range)/2;ui.cutoff.setValue(value);ui.preview.click()
    wait_for(app,lambda:ui.image is not None)
    tabs.setCurrentIndex(1);app.processEvents()
    assert ui.image is None and not ui.flash.isActive() and ui.preview.isChecked()
    assert 'planned' in tabs.widget(1).text() and not tabs.widget(1).findChildren(QPushButton)
    tabs.setCurrentIndex(0);wait_for(app,lambda:ui.image is not None)
    assert ui.cutoff.value()==value
    sections[3].toggle.click();assert sum(s.toggle.isChecked() for s in sections)==1
    assert results.isVisible()


def test_real_apply_standard_edit_export_and_project_roundtrip(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch)
    c=viewer.controller;_,results=controls(viewer)
    original=results.selected_id;before={m.segmentation_id:m for m in c.segmentation.maps()}
    assert post.apply.isEnabled()
    post.apply.click()
    identity=results.selected_id
    assert identity not in before and c.segmentation.get(identity).name=='POST PROCESS 1'
    assert all(c.segmentation.get(k) is v for k,v in before.items())
    assert not post.apply.isEnabled()
    select(results,original);assert post.apply.isEnabled();post.apply.click()
    second=results.selected_id;assert c.segmentation.get(second).name=='POST PROCESS 2'
    ids={original,identity,second};snapshots={i:c.segmentation.get(i) for i in ids}
    masked=viewer.workspace_presentations.current_fusion()
    choose(viewer,'standard')
    assert c.segment_display_provider is None
    descriptor=c.imaging.fusion_descriptor(masked)
    for cell,source in enumerate((masked,descriptor.base_dataset_id,descriptor.overlay_dataset_id)):
        c.assign_series_to_cell(source,cell_id=cell)
    c.select_cell(0)
    assert ids <= {row[0] for row in c.segmentation_options(0)}
    for i in ids:assert c.segmentation.get(i) is snapshots[i]
    c.segment_tools.select(0,(identity,1));c.segmentation.update_label((identity,1),name='Edited',color=(1,2,3))
    c.segmentation.history();assert c.segmentation.label((identity,1))[1].name=='Perfusion defect'
    from piriview.segmentation.exporting import export_labelmap
    import nibabel as nib
    path=tmp_path/'result.nii.gz';export_labelmap(c.segmentation.get(identity),path)
    np.testing.assert_array_equal(np.asarray(nib.load(path).dataobj).transpose(2,1,0),snapshots[identity].values)
    c.set_segment_visible(0,identity,1,False)
    saved=tmp_path/'result.piriview';c.save_project(c.capture_project(viewer.project_presentation()),saved)
    document,resolver=c.read_project(saved);c.commit_project(c.prepare_project(document,resolver),saved,c.project_stamp())
    assert ids <= {m.segmentation_id for m in c.segmentation.maps()}
    choose(viewer,'lung');viewer.workspace_presentations.load_fusion(masked)
    assert ids <= {results.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(results.list.count())}
    for i in ids:np.testing.assert_array_equal(c.segmentation.get(i).values,snapshots[i].values)
    choose(viewer,'standard');assert c.segment_display_provider is None
    assert not c.segmentation.label((identity,1))[1].visible


@pytest.mark.parametrize('outcome',['cancel','failure','stale','package','workspace'])
def test_atomic_ui_failures(viewer,app,tmp_path,monkeypatch,outcome):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller
    before=c.segmentation.maps()
    def run(parent,name,calculate,publish):
        cancel=Event()
        if outcome=='cancel':cancel.set()
        if outcome=='failure':raise ValueError('Step 2 failed')
        result=calculate(cancel,lambda *a:None)
        if outcome=='stale':c.segmentation.select((ui.source.mask.segmentation_id,1))
        if outcome=='workspace':choose(viewer,'standard')
        if outcome=='package':post.library.save(replace(post.selected_package(),name='Changed'),expected=post.selected_package())
        publish(result);return result
    monkeypatch.setattr('piriview.ui.workspaces.lung_postprocessing.run_package_task',run)
    post.apply.click()
    assert c.segmentation.maps()==before
    assert post.status.text()


def test_progress_waits_for_publication_and_acknowledges_cancel(app):
    pulses=[];timer=QTimer();timer.setInterval(1);timer.timeout.connect(lambda:pulses.append(1));timer.start()
    def calculate(cancel,progress):
        import time
        progress(-1,'Step 1 of 2 — Opening');time.sleep(.03)
        progress(.5,'Step 1 of 2 complete');time.sleep(.03)
        return 7
    def publish(result):
        dialog=next(w for w in app.topLevelWidgets() if isinstance(w,PackageProgress) and w.isVisible())
        assert dialog.bar.value()<100 and result==7
    assert run_package_task(None,'Test',calculate,publish)==7
    assert pulses
    def cancel_dialog():
        dialog=next(w for w in app.topLevelWidgets() if isinstance(w,PackageProgress) and w.isVisible())
        dialog.reject();assert 'Cancelling' in dialog.status.text() and not dialog.button.isEnabled()
    QTimer.singleShot(10,cancel_dialog)
    with pytest.raises(ValueError,match='cancelled'):run_package_task(None,'Test',calculate,lambda _:pytest.fail('published cancelled job'))
    timer.stop()


def test_ui_fit_and_capture(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch)
    sections,results=controls(viewer);sections[3].toggle.click()
    viewer.resize(1200,800);app.processEvents()
    assert post.apply.isVisible() and results.edit.isVisible()
    root=Path(os.environ.get('LUNG_SCREENSHOT_DIR',tmp_path));root.mkdir(exist_ok=True)
    viewer.grab().save(str(root/f'lung04-{os.environ.get("QT_SCALE_FACTOR","1")}.png'))
    editor=PackageEditor(post.library,post.selected_package(),viewer);editor.show();app.processEvents()
    assert editor.controls.radius.isVisible()
    editor.grab().save(str(root/f'lung04-editor-{os.environ.get("QT_SCALE_FACTOR","1")}.png'))
    editor.reject();editor.deleteLater()


def test_editor_remove_reorder_edit_and_library_across_cases(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch)
    package=post.selected_package();editor=PackageEditor(post.library,package,viewer)
    editor.name.setText('Changed name');editor.down.click()
    assert [s.operation for s in editor.steps]==['fill_holes','open']
    editor.remove.click();assert [s.operation for s in editor.steps]==['fill_holes']
    editor.save();editor.deleteLater()
    saved=post.library.load()[0]
    assert saved.package_id==package.package_id and saved.name=='Changed name'
    viewer.controller.clear_workspace(reviewed=True)
    assert post.library.load()==(saved,)
    assert not post.apply.isEnabled()
