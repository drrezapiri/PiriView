"""Actual collage CPR, asynchronous reconstruction and project/Batch boundaries."""
from dataclasses import replace
import time
import numpy as np
import pytest
from PySide6.QtCore import QPoint,QPointF,Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
from piriview.vascular.models import PathSource
from piriview.ui.vascular.presenter import VascularPresenter
from piriview.ui.collage import CollageLayout
from test_import_ui import app as app,viewer as viewer
from test_file_import import write_nifti,open_images
from test_viewer_workspaces import choose
from test_vascular_ui import pixel


def wait(app,predicate,timeout=12):
    until=time.monotonic()+timeout
    while not predicate() and time.monotonic()<until:
        app.processEvents();QTest.qWait(10)
    assert predicate(),'Timed out waiting for the addressed CPR result'


def ready(app,cpr,*cells):
    wait(app,lambda:all(cell in cpr.results and cpr.results[cell][0]==cpr.wanted.get(cell) and not cpr.results[cell][1].preview for cell in cells))


def wheel(view,steps):
    event=QWheelEvent(QPointF(50,50),QPointF(view.mapToGlobal(QPoint(50,50))),QPoint(0,0),QPoint(0,steps*120),
        Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(view,event)


@pytest.fixture
def cpr_scene(viewer,app,tmp_path):
    z,y,x=np.indices((24,24,24))
    angle=np.deg2rad(23)
    affine=np.array([[1.2*np.cos(angle),-.8*np.sin(angle),0,12],
        [1.2*np.sin(angle),.8*np.cos(angle),0,-20],[0,0,2.,15],[0,0,0,1.]])
    d=open_images(viewer.controller,[write_nifti(tmp_path/'cpr-source.nii',(20*x+10*y+z).astype(np.float32),affine)]).descriptors[0]
    for cell,axis in enumerate(('axial','coronal','sagittal','axial')):
        viewer.controller.assign_series_to_cell(d.dataset_id,cell_id=cell)
        viewer.controller.set_orientation(cell,axis);viewer.controller.set_slice(cell,8)
    choose(viewer,'vascular');app.processEvents()
    ui=viewer.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    data=viewer.imaging.loaded_dataset(d.dataset_id);g=data.mpr_geometry
    ui.service.new(PathSource.from_dataset(data))
    for p in ((3,8,8),(8,10,11),(15,14,14)):ui.service.add(g.patient_point(*p))
    ui.service.finish(viewer.controller.current_user);viewer.controller.notify_vascular_changed()
    yield viewer,ui,ui.cpr,ui.service.get()
    ui.service.restore();viewer.controller.notify_vascular_changed()


def show(w,cpr,app,cell,kind):
    w.controller.select_cell(cell);cpr.buttons[kind].click();ready(app,cpr,cell)


def test_actual_straightened_orthogonal_cells_wheel_marker_click_and_restore(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    original=w.navigation.workspace_snapshot();catalog=tuple(w.controller.series_catalog())
    source=w.imaging.loaded_dataset(path.source.image_id);values=source.volume.copy()
    show(w,cpr,app,2,'straightened');show(w,cpr,app,0,'orthogonal')
    assert set(cpr.adapters)=={0,2} and tuple(w.controller.series_catalog())==catalog
    assert w.imaging.loaded_dataset(path.source.image_id) is source
    assert np.ptp(cpr.results[2][1].reslice.values)>0
    assert 'Straightened CPR' in w.viewports[2].info_label.text()
    assert 'Vessel-orthogonal' in w.viewports[0].info_label.text()
    wheel(w.viewports[0],4);ready(app,cpr,0)
    assert ui.service.view(0).position_mm>0
    marker=cpr.marker(2);assert marker[1]==ui.service.view(0).position_mm
    result=cpr.results[2][1]
    row=(len(result.reslice.row_mm)-1)*.65
    target=pixel(w.viewports[2],row,(len(result.reslice.column_mm)-1)/2)
    QTest.mouseClick(w.viewports[2],Qt.MouseButton.LeftButton,pos=target);ready(app,cpr,0)
    assert ui.service.view(0).position_mm==pytest.approx(.65*result.length_mm,abs=.5)
    wheel(w.viewports[0],100000);ready(app,cpr,0)
    assert ui.service.view(0).position_mm==cpr.results[0][1].length_mm
    wheel(w.viewports[0],-100000);ready(app,cpr,0)
    assert ui.service.view(0).position_mm==0
    assert w.navigation.workspace_snapshot()['cells']==original['cells']
    w.controller.select_cell(2);cpr.buttons['restore'].click();app.processEvents()
    assert 2 not in w.controller.derived_views and w.controller.viewport_frame(2) is not None
    assert w.navigation.workspace_snapshot()['cells']==original['cells']
    np.testing.assert_array_equal(source.volume,values)


def test_display_tools_fov_maximize_layout_and_workspace_memory(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,1,'straightened')
    before=w.navigation.workspace_snapshot()['cells'][1]
    w.controller.change_view(1,'zoom',steps=2);w.controller.change_view(1,'pan',x=.1,y=-.05)
    assert ui.service.view(1).zoom>1 and w.navigation.workspace_snapshot()['cells'][1]==before
    assert w.controller.set_window_level(1,200,700)
    assert w.controller.window_level_for_cell(1)==(200,700)
    assert w.viewports[1].image_label.transform==ui.service.view(1).transform
    w.view_controls.fit.click();assert ui.service.view(1).zoom==1 and ui.service.view(1).pan==(0,0)
    automatic=cpr.results[1][1].fov_mm;cpr.buttons['more'].click();ready(app,cpr,1)
    assert cpr.results[1][1].fov_mm>automatic
    cpr.buttons['less'].click();ready(app,cpr,1)
    cpr.buttons['automatic'].click();ready(app,cpr,1)
    assert ui.service.view(1).fov_mm is None and cpr.results[1][1].fov_mm==automatic
    w._toggle_cell_maximized(1);app.processEvents()
    assert w.workspace.maximized_cell_id==1 and not w.viewports[1].image_label.pixmap().isNull()
    w._toggle_cell_maximized(1)
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.PAIR));app.processEvents()
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.GRID));app.processEvents()
    definitions=ui.service.annotations.views;cached=cpr.results[1]
    choose(w,'standard');assert not w.controller.derived_views
    w.controller.set_slice(1,12);w.controller.change_view(1,'zoom',steps=1)
    standard=w.navigation.workspace_snapshot()['cells'][1]
    choose(w,'vascular');app.processEvents()
    assert ui.service.annotations.views==definitions and cpr.results[1] is cached
    choose(w,'standard');assert w.navigation.workspace_snapshot()['cells'][1]==standard


def test_native_wheel_and_sync_do_not_mutate_derived_underlying_image(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    for cell in (0,3):w.controller.set_scroll_sync_member(cell,True)
    w.controller.set_scroll_sync_enabled(True)
    show(w,cpr,app,3,'orthogonal')
    original=w.navigation.state(3).slice_index
    current=w.navigation.state(0).slice_index
    wheel(w.viewports[0],1)
    assert w.navigation.state(0).slice_index!=current and w.navigation.state(3).slice_index==original
    assert w.controller.available_orientations(3)==() and not w.controller.slab_available(3)
    with pytest.raises(ValueError,match='derived'):w.controller.slice_metadata_for_cell(3)


def test_path_edit_regeneration_waits_for_drag_end_and_deletion_restores_cell(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,2,'straightened');show(w,cpr,app,3,'orthogonal')
    before=cpr.results[2]
    ui.service.select(path.path_id);ui.service.begin_edit()
    ui.service.move(1,tuple(np.asarray(path.points[1])+(.5,0,0)));w.controller.notify_vascular_changed()
    QTest.qWait(150);app.processEvents();assert cpr.results[2] is before
    ui.service.end_edit();w.controller.notify_vascular_changed();ready(app,cpr,2,3)
    assert cpr.results[2][1].reslice.path.points==ui.service.get().points and cpr.results[2] is not before
    ui.smooth_button.click();ready(app,cpr,2,3)
    assert cpr.results[2][1].reslice.path.smooth
    ui.service.insert(1,tuple(np.asarray(path.points[1])+(1,1,0)));w.controller.notify_vascular_changed();ready(app,cpr,2,3)
    assert len(cpr.results[2][1].reslice.path.points)==4
    ui.service.delete_point();w.controller.notify_vascular_changed();ready(app,cpr,2,3)
    assert len(cpr.results[2][1].reslice.path.points)==3
    ui.service.delete();w.controller.notify_vascular_changed();app.processEvents()
    assert not cpr.adapters and not ui.service.annotations.views
    assert w.controller.viewport_frame(2) is not None


def test_project_roundtrip_uses_normal_save_and_no_pixel_payload(cpr_scene,app,tmp_path,monkeypatch):
    from piriview.ui.main_window import MainWindow
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    wheel(w.viewports[1],3);ready(app,cpr,1)
    cpr.orthogonal_fov_buttons['more'].click();ready(app,cpr,1)
    wheel(w.viewports[0],9);ready(app,cpr,0)
    hidden=ui.service.new_orthogonal(position_mm=3.)
    ui.service.put_orthogonal(replace(hidden,name='Hidden saved view',marker_visible=False,marker_color='#81c784'))
    ui.changed()
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE));app.processEvents()
    saved=tmp_path/'cpr.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(saved),''))
    assert w.project_actions.save() and not ui.service.dirty
    expected=ui.service.annotations
    import json,zipfile
    with zipfile.ZipFile(saved) as archive:
        manifest=json.loads(archive.read('manifest.json'))
    assert manifest['project_format_version']==46
    assert len(manifest['vascular_annotations']['views'])==2
    assert 'pixels' not in json.dumps(manifest['vascular_annotations'])
    fresh=MainWindow();fresh.show();app.processEvents()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(saved),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();app.processEvents()
        assert fresh.workspace_manager.active_id == fresh.viewer_toolbar.workspace_selector.currentData() == 'vascular'
        presenter=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,presenter.cpr,0,1)
        assert presenter.service.annotations==expected and not presenter.service.dirty
        assert 'Straightened CPR' in fresh.viewports[0].info_label.text()
        assert fresh.workspace.mode==CollageLayout.ONE_PLUS_THREE
        assert len(presenter.service.annotations.orthogonals)==2
        assert presenter.service.orthogonal(hidden.view_id).name=='Hidden saved view'
        assert presenter.service.view(0).rotation_deg==9
    finally:
        fresh.controller.vascular.restore();fresh.controller.notify_vascular_changed();fresh.close();fresh.deleteLater();app.processEvents()


def test_selecting_other_path_does_not_reassign_views_or_link_unrelated_paths(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    ui.service.select(path.path_id)
    original_position=ui.service.view(1).position_mm
    other=replace(path,path_id='different',name='Other path')
    ui.service.put(other);ui.service.select(other.path_id);w.controller.notify_vascular_changed()
    show(w,cpr,app,2,'orthogonal')
    assert ui.service.view(0).path_id==path.path_id and ui.service.view(2).path_id==other.path_id
    wheel(w.viewports[2],4);ready(app,cpr,2)
    assert ui.service.view(1).position_mm==original_position and cpr.marker(0)[1]==original_position


def test_obsolete_async_result_cannot_replace_a_newer_configuration(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened')
    stale=cpr.requests[0];stale_result=cpr.results[0][1]
    cpr.change(0,fov_mm=effective_fov_for_test(stale)*1.2)
    cpr.deliver([(stale,stale_result,'')])
    assert cpr.results[0][0]!=cpr.wanted[0]
    ready(app,cpr,0)
    assert cpr.results[0][0]==cpr.wanted[0]


def effective_fov_for_test(request):
    from piriview.vascular.reconstruction import effective_fov
    return effective_fov(request.view,request.path.source)



def test_batch_case_save_reopen_and_case_switch_preserve_derived_definitions(viewer,app,tmp_path,monkeypatch):
    from test_batch_ui import populate_batch
    cases=populate_batch(viewer,tmp_path);actions=viewer.batch_actions
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    choose(viewer,'vascular');app.processEvents()
    ui=viewer.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    data=viewer.imaging.reference_dataset((viewer.navigation.context(0) or {})['dataset_id'])
    ui.service.new(PathSource.from_dataset(data))
    ui.service.add(data.mpr_geometry.patient_point(0,1,1));ui.service.add(data.mpr_geometry.patient_point(1,2,2))
    ui.service.finish(viewer.controller.current_user);viewer.controller.notify_vascular_changed()
    try:
        show(viewer,ui.cpr,app,0,'straightened')
        from piriview.vascular.slab import SlabSettings
        ui.cpr.change(0,slab=SlabSettings('mip',8));ready(app,ui.cpr,0)
        ui.cpr.change(0,show_pathline=False)
        ui.cpr.step(0,9);ready(app,ui.cpr,0)
        hidden=ui.service.new_orthogonal(position_mm=.5)
        ui.service.put_orthogonal(replace(hidden,marker_visible=False,marker_color='#f48fb1'))
        ui.changed()
        viewer.controller.select_cell(1);ui.cpr.show_saved();ready(app,ui.cpr,1)
        target=viewer.controller.measurement_tools.target(1)
        r,c=((n-1)/2 for n in target.plane.shape)
        viewer.controller.measurement_tools.begin(1,r,c-.1)
        viewer.controller.measurement_tools.move(1,r,c+.1,finish=True)
        manual=viewer.controller.measurements.records()[0]
        assert manual.association.owner_id==ui.service.get().path_id
        ui.service.remove_view(1);ui.changed()
        viewer.controller.select_cell(0)
        ui.selected_point(1)
        assert ui.service.orthogonal(hidden.view_id).position_mm==pytest.approx(ui.cpr.results[0][1].length_mm)
        viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE));app.processEvents()
        assert actions.batch.content_dirty()
        monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Cancel)
        assert not actions.move(1) and 0 in ui.cpr.adapters
        viewer.project_actions.save_action.trigger()
        assert not ui.service.dirty and not actions.batch.content_dirty()
        definitions=ui.service.annotations.views
        saved_views=ui.service.annotations.orthogonals
        assert actions.move(1)
        assert not ui.cpr.adapters and not viewer.controller.derived_views
        assert actions.move(-1);ready(app,ui.cpr,0)
        assert ui.service.annotations.views==definitions and not ui.service.dirty
        assert ui.cpr.results[0][1].reslice.slab.thickness_mm==8
        assert not ui.service.view(0).show_pathline
        assert ui.service.annotations.orthogonals==saved_views
        assert viewer.controller.measurements.records()==(manual,)
        assert actions.end()
    finally:
        ui.service.restore();viewer.controller.notify_vascular_changed()


def test_live_worker_coalesces_latest_request_and_never_adopts_a_stale_result(cpr_scene,app):
    from threading import Event
    from piriview.vascular.reconstruction import Reconstructor
    from piriview.vascular.slab import SlabSettings
    w,ui,cpr,path=cpr_scene
    entered,release=Event(),Event()
    engine=Reconstructor();calls=[]
    def compute(requests):
        calls.append(requests)
        if len(calls)==1:
            entered.set();release.wait(5)
        return engine(requests)
    cpr.worker.compute=compute
    w.controller.select_cell(0);cpr.buttons['straightened'].click()
    wait(app,entered.is_set)
    for value in (4.,5.,6.,7.):cpr.change(0,slab=SlabSettings('mip',value))
    app.processEvents();QTest.qWait(120);app.processEvents()
    release.set();ready(app,cpr,0)
    assert cpr.results[0][1].reslice.slab.thickness_mm==pytest.approx(7.)
    assert len(calls)==2 and calls[-1][0].view.slab.thickness_mm==7.


def test_case_replacement_drops_old_pixels_and_pending_callbacks(cpr_scene,app,tmp_path,monkeypatch):
    from test_vascular_ui import open_replacement
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened')
    from piriview.vascular.slab import SlabSettings
    cpr.change(0,slab=SlabSettings('average',6));ready(app,cpr,0)
    stale=cpr.requests[0];result=cpr.results[0][1]
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Discard)
    w.controller.commit_import(open_replacement(w,tmp_path));app.processEvents()
    assert not cpr.results and not cpr.adapters and not w.controller.derived_views
    cpr.deliver([(stale,result,'')]);app.processEvents()
    assert not cpr.results and not w.controller.derived_views
    assert w.imaging.loaded_dataset(path.source.image_id) is None


def test_repeated_workspace_switching_reuses_widgets_handlers_and_cached_results(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,3,'orthogonal')
    original=tuple(w.viewports);cached=cpr.results[3]
    start=ui.service.view(3).position_mm
    for _ in range(5):
        choose(w,'standard');assert not w.controller.derived_views
        choose(w,'vascular');app.processEvents()
    assert tuple(w.viewports)==original and cpr.results[3] is cached
    wheel(w.viewports[3],1);ready(app,cpr,3)
    assert ui.service.view(3).position_mm==pytest.approx(start+min(w.imaging.loaded_dataset(path.source.image_id).mpr_geometry.spacing))


def test_failed_reconstruction_keeps_explicit_derived_placeholder_and_original_restorable(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    def failure(requests):return [(r,None,'Synthetic sampling error') for r in requests]
    cpr.worker.compute=failure
    w.controller.select_cell(0);cpr.buttons['straightened'].click()
    wait(app,lambda:bool(cpr.failed))
    assert 0 in cpr.adapters and 0 in w.controller.derived_views
    assert 'Straightened CPR' in w.viewports[0].info_label.text()
    assert 'Unavailable' in w.viewports[0].plane_label.text()
    assert w.viewports[0].image_label.image_shape is None
    cpr.buttons['restore'].click();app.processEvents()
    assert 0 not in w.controller.derived_views
    assert w.controller.viewport_frame(0) is not None and 'Synthetic' in cpr.status.text()


def test_hidden_cell_configs_return_on_layout_restore_without_reconstruction(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,3,'orthogonal');result=cpr.results[3]
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.SINGLE));app.processEvents()
    assert 3 in cpr.adapters and not w.navigation.is_cell_visible(3)
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.GRID));app.processEvents()
    assert w.navigation.is_cell_visible(3) and cpr.results[3] is result



def test_native_mouse_window_level_pan_and_ctrl_wheel_use_derived_display(cpr_scene,app):
    from PySide6.QtGui import QMouseEvent
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'orthogonal')
    before=w.navigation.workspace_snapshot()['cells'][0]
    view=w.viewports[0]
    def drag(button,start,end):
        QTest.mousePress(view,button,Qt.KeyboardModifier.NoModifier,start)
        QApplication.sendEvent(view,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(end),QPointF(view.mapToGlobal(end)),
            Qt.MouseButton.NoButton,button,Qt.KeyboardModifier.NoModifier))
        QTest.mouseRelease(view,button,Qt.KeyboardModifier.NoModifier,end)
    w.wl_tool_button.setChecked(True)
    initial=w.controller.window_level_for_cell(0)
    start=pixel(view,2,2);end=start+QPoint(12,7)
    drag(Qt.MouseButton.LeftButton,start,end)
    assert w.controller.window_level_for_cell(0)!=initial
    w.wl_tool_button.setChecked(False)
    drag(Qt.MouseButton.MiddleButton,start,start+QPoint(15,9))
    assert ui.service.view(0).pan!=(0,0)
    event=QWheelEvent(QPointF(start),QPointF(view.mapToGlobal(start)),QPoint(),QPoint(0,120),
        Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(view,event)
    assert ui.service.view(0).zoom>1
    assert w.navigation.workspace_snapshot()['cells'][0]==before


def test_invalid_saved_view_reference_does_not_block_ordinary_project_reopen(cpr_scene,app,tmp_path,monkeypatch):
    import json,zipfile
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    saved=tmp_path/'invalid-view.piriview'
    w.controller.save_project(w.controller.capture_project(w.project_presentation()),saved)
    with zipfile.ZipFile(saved) as z:members={name:z.read(name) for name in z.namelist()}
    manifest=json.loads(members['manifest.json'])
    manifest['vascular_annotations']['views'][1]['source_id']='missing-image'
    members['manifest.json']=json.dumps(manifest).encode()
    with zipfile.ZipFile(saved,'w') as z:
        for name,value in members.items():z.writestr(name,value)
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(saved),''))
    monkeypatch.setattr(w.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Discard)
    w.project_actions.open();app.processEvents();ready(app,cpr,0)
    assert ui.service.view(1) is None and w.controller.viewport_frame(1) is not None
    assert ui.service.annotations.paths and not ui.service.dirty


def test_creation_in_an_empty_cell_preserves_empty_original_view(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    w.navigation.clear_cell(3)
    show(w,cpr,app,3,'straightened')
    assert not w.navigation.state(3).assigned and w.controller.derived_views.get(3)
    assert w.view_controls.isEnabled()
    cpr.buttons['restore'].click();app.processEvents()
    assert w.controller.viewport_frame(3) is None and w.viewports[3].image_label.image_shape is None


def test_dirty_view_settings_follow_save_discard_cancel(cpr_scene,app,tmp_path,monkeypatch):
    from piriview.core.events import WorkspaceChangeCancelled
    from test_vascular_ui import open_replacement
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened')
    saved=tmp_path/'saved.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(saved),''))
    assert w.project_actions.save()
    cpr.buttons['more'].click();ready(app,cpr,0)
    assert ui.service.dirty
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Cancel)
    replacement=open_replacement(w,tmp_path)
    with pytest.raises(WorkspaceChangeCancelled):w.controller.commit_import(replacement)
    assert 0 in cpr.adapters
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Save)
    w.controller.commit_import(replacement)
    assert not cpr.adapters
    doc,_=w.controller.read_project(saved)
    assert doc.vascular_annotations.views[0].fov_mm is not None



def test_showing_orthogonal_in_another_cell_moves_single_partner_and_keeps_settings(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    wheel(w.viewports[1],4);ready(app,cpr,1)
    previous=ui.service.view(1)
    show(w,cpr,app,2,'orthogonal')
    assert ui.service.view(1) is None and ui.service.view(2)==replace(previous,cell_id=2)
    assert w.controller.viewport_frame(1) is not None and cpr.marker(0)[2]==2


def test_format34_vascular_schema1_migrates_without_inventing_cpr_views(cpr_scene,app,tmp_path):
    import json,zipfile
    w,ui,cpr,path=cpr_scene
    ui.smooth_button.click();original=ui.service.get()
    saved=tmp_path/'old34.piriview'
    w.controller.save_project(w.controller.capture_project(w.project_presentation()),saved)
    with zipfile.ZipFile(saved) as z:members={name:z.read(name) for name in z.namelist()}
    manifest=json.loads(members['manifest.json'])
    manifest['project_format_version']=34
    manifest.pop('workspace_state')
    manifest['vascular_annotations'].pop('views')
    manifest['vascular_annotations'].pop('orthogonals')
    manifest['vascular_annotations']['schema_version']=1
    members['manifest.json']=json.dumps(manifest).encode()
    with zipfile.ZipFile(saved,'w') as z:
        for name,value in members.items():z.writestr(name,value)
    document,resolver=w.controller.read_project(saved)
    prepared=w.controller.prepare_project(document,resolver)
    w.controller.commit_project(prepared,saved,w.controller.project_stamp(),_reviewed=True)
    assert ui.service.annotations.paths==(original,) and not ui.service.annotations.views
    assert not ui.service.dirty and document.project_format_version==46
