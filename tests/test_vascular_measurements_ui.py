"""VASC-09 uses actual shared gestures/ROI worker in calibrated derived cells."""
from dataclasses import replace
import json
import zipfile
import hashlib
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog,QMessageBox,QInputDialog
from piriview.measurements.models import DistanceAnnotation
from piriview.measurements.roi import analytic_area,perimeter_mm
from piriview.vascular.measurements import needs_review,path_length
from test_vascular_views_ui import cpr_scene as cpr_scene,app as app,viewer as viewer,ready,show,wait,wheel
from test_measurement_ui import drag,pixel_position
from test_fusion_ui import move
from test_assisted_rois import OPTIONS
from test_assisted_roi_ui import wait_guidance
from test_viewer_workspaces import choose


@pytest.fixture
def measured_scene(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,2,'straightened');show(w,cpr,app,0,'orthogonal')
    cpr.change(0,fov_mm=12);ready(app,cpr,0)
    ui.measurements.section.toggle.setChecked(True);app.processEvents()
    return w,ui,cpr,path


def center(w):
    plane=w.controller.measurement_tools.target(0).plane
    return (plane.shape[0]-1)/2,(plane.shape[1]-1)/2


def draw_line(w,ui):
    ui.measurements.buttons['distance'].click()
    r,c=center(w);view=w.viewports[0]
    drag(view,pixel_position(view,r,c-1),pixel_position(view,r,c+1))
    assert len(w.controller.measurements.records())==1
    return w.controller.measurements.records()[0]


@pytest.mark.parametrize('kind',['distance','polygon','freehand','magnetic','smart'])
def test_actual_vascular_tools_commit_one_shared_record(measured_scene,app,kind):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;source=w.imaging.loaded_dataset(path.source.image_id)
    digest=hashlib.sha256(source.volume).hexdigest();before=w.navigation.workspace_snapshot();cp=cpr.results[2]
    assert panel.buttons[kind].isEnabled();panel.buttons[kind].click()
    assert w.tool_palettes.current_key()=='workspace' and w.measurement_presenter.mode==kind
    r,c=center(w);view=w.viewports[0];points=((r-1,c-1),(r-1,c+1),(r+1,c+1),(r+1,c-1))
    if kind=='distance':drag(view,pixel_position(view,r,c-1),pixel_position(view,r,c+1))
    elif kind=='polygon':
        for point in points:QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point))
        assert not w.controller.measurements.records();QTest.keyClick(view,Qt.Key.Key_Return)
    elif kind=='freehand':
        QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[0]))
        for point in (*points[1:],points[0]):move(view,pixel_position(view,*point))
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[0]))
    else:
        w.measurement_presenter.options.set_value(replace(OPTIONS,edge_attraction=0))
        for point in ((r,c),) if kind=='smart' else points:
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point));wait_guidance(w.measurement_presenter)
        if kind=='magnetic':panel.close.click();wait_guidance(w.measurement_presenter)
        assert w.controller.measurements.draft.ready and not w.controller.measurements.records()
        panel.apply.click()
    records=w.controller.measurements.records();assert len(records)==1
    item=records[0];assert item.kind==kind and item.association.owner_id==path.path_id
    assert item.source_id==path.source.image_id and item.association.case_id==path.case_id
    assert item.plane.coplanar(w.controller.measurement_tools.target(0).plane) and item.visible
    assert w.measurement_presenter.service is panel.owner is w.controller.measurements
    assert panel.list.count()==2 and view.image_label.measurement_overlays[0].annotation_id==item.annotation_id
    if kind=='distance':assert item.length_mm==pytest.approx(2*np.linalg.norm(item.plane.column_step),abs=.12)
    else:
        assert analytic_area(item)>0 and perimeter_mm(item)>0 and 'mm²' in panel.list.item(1).text()
        assert 'Perimeter' in panel.details.text() and item.view.orientation=='plane'
    assert cpr.results[2] is cp and w.navigation.workspace_snapshot()==before
    assert hashlib.sha256(source.volume).hexdigest()==digest and not w.controller.segmentation_catalog()
    panel.undo.click();assert not w.controller.measurements.records()
    panel.redo.click();assert w.controller.measurements.records()==records


def test_plane_recall_survives_view_deletion_and_path_edits(measured_scene,app):
    w,ui,cpr,path=measured_scene;s=ui.service;item=draw_line(w,ui);original=item.plane
    saved=s.orthogonal();other=s.new_orthogonal(position_mm=1);s.select_orthogonal(saved.view_id)
    s.delete_orthogonal(saved.view_id);ui.changed()
    assert w.controller.measurements.get(item.annotation_id)==item
    ui.measurements.recall(item);assert ui.measurements.pending_recall==item.annotation_id
    assert not any(v.kind=='orthogonal' for v in s.annotations.views)
    s.select_orthogonal(other.view_id);w.controller.select_cell(0);cpr.show_saved();ready(app,cpr,0)
    assert s.view(0).recalled_measurement_id==item.annotation_id
    assert w.controller.measurement_tools.target(0).plane==original
    assert 'Saved measurement plane' in w.viewports[0].info_label.text()
    # A path edit cannot transport/recompute the manual geometry or numeric result.
    s.select(path.path_id);s.move(1,tuple(np.asarray(path.points[1])+(1.,.5,0.)));ui.changed()
    assert w.controller.measurements.get(item.annotation_id)==item and needs_review(item,s.get())
    assert w.controller.measurement_tools.target(0).plane==original
    assert 'Needs review' in ui.measurements.details.text() and 'Needs review' in w.viewports[0].plane_label.text()
    assert not w.viewports[0].slice_scrollbar.isEnabled()
    assert not cpr.markers(2) or all(marker[2].view_id!=other.view_id for marker in cpr.markers(2))
    before=s.view(0);wheel(w.viewports[0],1);assert s.view(0)==before
    ui.measurements.current_plane.click();ready(app,cpr,0)
    assert s.view(0).recalled_measurement_id is None and w.viewports[0].slice_scrollbar.isEnabled()
    assert w.controller.measurements.get(item.annotation_id)==item


def test_rename_visibility_geometry_edit_and_path_dependency_undo(measured_scene,app,monkeypatch):
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);owner=w.controller.measurements;s=ui.service
    s.mark_saved();saved=s.annotations
    s.update(name='Renamed path');ui.changed();assert not needs_review(item,s.get())
    row=ui.measurements.list.item(1);row.setCheckState(Qt.CheckState.Unchecked)
    assert not owner.get(item.annotation_id).visible and not w.viewports[0].image_label.measurement_overlays
    row.setCheckState(Qt.CheckState.Checked)
    monkeypatch.setattr(QInputDialog,'getText',lambda *a,**k:('Diameter A',True));ui.measurements.rename.click()
    assert owner.get(item.annotation_id).name=='Diameter A'
    ui.measurements.edit.click();ready(app,cpr,0);app.processEvents()
    original=owner.get(item.annotation_id);view=w.viewports[0]
    endpoint=original.plane.geometry.pixel_coordinates(original.points[-1])[:2]
    drag(view,pixel_position(view,*endpoint),pixel_position(view,endpoint[0]+1,endpoint[1]))
    edited=owner.get(item.annotation_id);assert edited.annotation_id==item.annotation_id and edited.points!=original.points
    # Keep an unrelated ordinary measurement on another source plane.
    target=w.controller.measurement_tools.target(1)
    general=DistanceAnnotation('general',path.source.image_id,'General',target.plane,
        tuple(target.plane.geometry.patient_point(*p) for p in ((1,1),(2,2))),view=target.view)
    owner.put(general);w.controller.measurement_tools.changed()
    s.select(path.path_id);before=(s.annotations,owner.records());count=len(owner._undo)
    notices=[]
    monkeypatch.setattr(QMessageBox,'question',lambda *args:(notices.append(args[2]) or QMessageBox.StandardButton.Yes))
    ui.delete();assert notices and 'vascular measurements' in notices[0]
    assert not s.annotations.paths and owner.records()==(general,) and not s.annotations.views and not s.annotations.orthogonals
    assert len(owner._undo)==count+1
    w.controller.measurement_tools.undo();assert (s.annotations,owner.records())==before
    s.redo();ui.changed();assert owner.records()==(general,) and not s.annotations.paths


def test_scrollbar_values_angles_positions_and_original_restore(measured_scene,app):
    w,ui,cpr,path=measured_scene;s=ui.service
    original=tuple(w.navigation.state(i).snapshot() for i in range(4))
    other=s.new_orthogonal(position_mm=1);active=next(o for o in s.annotations.orthogonals if o.view_id!=other.view_id)
    s.select_orthogonal(active.view_id);ui.changed()
    for kind in ('straightened','stretched','projected'):
        w.controller.select_cell(2);cpr.show(kind);ready(app,cpr,2)
        bar=w.viewports[2].slice_scrollbar;assert bar.isEnabled() and bar.maximum()==35999
        bar.setValue(12345);assert s.view(2).rotation_deg==123.45
        assert cpr.angle_entry.value()==123.45
        bar.sliderPressed.emit();n=len(w.controller.measurements._undo)
        for value in (20000,30000,35999):bar.setValue(value)
        assert s.view(2).rotation_deg==359.99 and bar.value()==35999
        bar.sliderReleased.emit();assert len(w.controller.measurements._undo)==n+1
        wheel(w.viewports[2],1);assert s.view(2).rotation_deg==pytest.approx(.99)
        ready(app,cpr,2)
    w.controller.select_cell(0);bar=w.viewports[0].slice_scrollbar
    bar.setValue(bar.maximum());ready(app,cpr,0)
    assert s.orthogonal(active.view_id).position_mm==path_length(path)
    assert s.orthogonal(other.view_id)==other
    ui.selected_point(1);ready(app,cpr,0)
    assert bar.value()==round(s.view(0).position_mm/path_length(path)*bar.maximum())
    assert tuple(w.navigation.state(i).snapshot() for i in range(4))==original
    cpr.restore();app.processEvents()
    assert 0 not in w.controller.derived_views
    frame=w.controller.viewport_frame(0)
    assert bar.maximum()==frame.slice_count-1 and bar.value()==frame.slice_index
    bar.setValue(0);assert w.navigation.state(0).slice_index==0


def test_gesture_cancellation_pending_pixels_and_readonly(measured_scene,app,monkeypatch):
    w,ui,cpr,path=measured_scene;ui.measurements.buttons['polygon'].click()
    r,c=center(w);view=w.viewports[0]
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,r,c))
    assert w.controller.measurements.draft
    old=cpr.results[0];cpr.step(0,1)
    assert w.controller.measurements.draft is None
    assert w.controller.measurement_tools.target(0) is None  # Old image is explicitly pending.
    assert cpr.results[0] is old;ready(app,cpr,0)
    monkeypatch.setattr(w.controller,'annotations_editable',lambda:False);ui.refresh()
    assert not ui.measurements.buttons['distance'].isEnabled()
    before=w.controller.measurements.records();w.controller.measurement_tools.begin(0,r,c)
    assert w.controller.measurements.draft is None and w.controller.measurements.records()==before


def test_saved_plane_project_roundtrip_and_workspace_navigation(measured_scene,app,tmp_path,monkeypatch):
    from piriview.ui.main_window import MainWindow
    from piriview.ui.vascular.presenter import VascularPresenter
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);ui.measurements.recall(item);ready(app,cpr,0)
    ui.service.move(1,tuple(np.asarray(path.points[1])+(1.,0.,0.)));ui.changed();ready(app,cpr,2)
    cpr.orthogonal_fov_buttons['less'].click();ready(app,cpr,0)
    recalled_grid=w.controller.measurement_tools.target(0).plane
    assert recalled_grid!=item.plane and recalled_grid.coplanar(item.plane)
    expected=(ui.service.annotations,w.controller.measurements.records())
    choose(w,'standard');assert not w.controller.derived_views
    choose(w,'vascular');ready(app,cpr,0,2)
    assert w.controller.measurement_tools.target(0).plane==recalled_grid
    dest=tmp_path/'manual-vascular.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(dest),''));assert w.project_actions.save()
    assert not ui.service.dirty
    with zipfile.ZipFile(dest) as z:manifest=json.loads(z.read('manifest.json'))
    assert manifest['project_format_version']==46
    assert manifest['measurements'][0]['association']['owner_id']==path.path_id
    assert all('values' not in v for v in manifest['vascular_annotations']['views'])
    fresh=MainWindow();fresh.show()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a:(str(dest),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *a:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();choose(fresh,'vascular');app.processEvents()
        restored=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,restored.cpr,0,2)
        assert (restored.service.annotations,fresh.controller.measurements.records())==expected
        assert fresh.controller.measurement_tools.target(0).plane==recalled_grid and not restored.service.dirty
        restored.service.select(path.path_id);restored.refresh()
        assert restored.measurements.list.item(0).text()==f'Path length · {path_length(restored.service.get()):.2f} mm'
        assert len(fresh.controller.measurements.records())==1
        restored.measurements.recall(item);ready(app,restored.cpr,0)
        assert fresh.controller.measurement_tools.target(0).plane==item.plane
    finally:fresh.controller.vascular.restore();fresh.controller.measurements.restore(());fresh.controller.notify_vascular_changed();fresh.close();fresh.deleteLater();app.processEvents()


def test_vascular_creation_scope_and_unrelated_planes(measured_scene,app):
    w,ui,cpr,path=measured_scene;ui.measurements.buttons['distance'].click()
    assert w.controller.measurement_tools.target(2).surface is not None
    w.controller.measurement_tools.begin(2,2,2,kind='smart');assert not w.controller.measurements.draft
    w.controller.select_cell(1)
    assert not w.controller.measurement_tools.target(1).allow_create
    w.controller.measurement_tools.begin(1,2,2);assert not w.controller.measurements.draft
    # An explicit ordinary tool action clears the contextual creation scope.
    w.measurement_presenter.select_button.click()
    assert w.controller.measurement_tools.target(1).allow_create
    w.controller.select_cell(0);item=draw_line(w,ui)
    cpr.step(0,3);ready(app,cpr,0)
    assert not w.viewports[0].image_label.measurement_overlays
    ui.measurements.recall(item);ready(app,cpr,0)
    assert w.viewports[0].image_label.measurement_overlays[0].annotation_id==item.annotation_id


def test_actual_derived_scrollbar_drag_coalesces_one_undo(measured_scene,app):
    from PySide6.QtWidgets import QStyleOptionSlider,QStyle,QApplication
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QMouseEvent
    w,ui,cpr,path=measured_scene;bar=w.viewports[2].slice_scrollbar
    before=ui.service.view(2);history=len(w.controller.measurements._undo)
    option=QStyleOptionSlider();bar.initStyleOption(option)
    handle=bar.style().subControlRect(QStyle.ComplexControl.CC_Slider,option,QStyle.SubControl.SC_SliderHandle,bar)
    QTest.mousePress(bar,Qt.MouseButton.LeftButton,pos=handle.center())
    for y in (bar.height()//3,bar.height()//2,bar.height()-12):
        pos=QPoint(handle.center().x(),y)
        QApplication.sendEvent(bar,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(pos),QPointF(bar.mapToGlobal(pos)),
            Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier))
        ready(app,cpr,2)
        assert ui.service.editing is not None and cpr.results[2][0]==cpr.request(ui.service.view(2)).key
    QTest.mouseRelease(bar,Qt.MouseButton.LeftButton,pos=pos)
    assert ui.service.view(2).rotation_deg>before.rotation_deg and len(w.controller.measurements._undo)==history+1
    ready(app,cpr,2)
    ui.service.undo();ui.changed();assert ui.service.view(2)==before


def test_stale_smart_guidance_is_rejected_after_path_edit(measured_scene,app,monkeypatch):
    from threading import Event
    import piriview.ui.roi_worker as module
    w,ui,cpr,path=measured_scene;entered,release=Event(),Event();compute=module.compute_guidance
    def blocked(request):
        entered.set();release.wait(5);return compute(request)
    monkeypatch.setattr(module,'compute_guidance',blocked)
    ui.measurements.buttons['smart'].click();w.measurement_presenter.options.set_value(OPTIONS)
    r,c=center(w);QTest.mouseClick(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[0],r,c))
    try:
        wait(app,entered.is_set)
        ui.service.move(1,tuple(np.asarray(path.points[1])+(1.,0.,0.)));ui.changed()
        assert w.controller.measurements.draft is None
    finally:release.set()
    wait_guidance(w.measurement_presenter)
    assert not w.controller.measurements.records() and w.controller.measurements.draft is None


@pytest.mark.parametrize('kind',['magnetic','smart'])
def test_shared_assisted_contour_editing_in_saved_plane(measured_scene,app,kind):
    from test_vascular_measurement_feedback_ui import ink
    w,ui,cpr,path=measured_scene;panel=ui.measurements;panel.buttons[kind].click()
    w.measurement_presenter.options.set_value(replace(OPTIONS,edge_attraction=0))
    r,c=center(w);view=w.viewports[0]
    for point in ((r,c),) if kind=='smart' else ((r-2,c-2),(r-2,c+2),(r+2,c+2),(r+2,c-2)):
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point));wait_guidance(w.measurement_presenter)
    if kind=='magnetic':panel.close.click();wait_guidance(w.measurement_presenter)
    panel.apply.click();item=w.controller.measurements.records()[0]
    ui.service.move(1,tuple(np.asarray(path.points[1])+(1.,0.,0.)));ui.changed()
    assert needs_review(item,ui.service.get())
    w.controller.select_cell(2);panel.edit.click();ready(app,cpr,0);app.processEvents()
    assert w.controller.active_cell_id()==0 and w.measurement_presenter.editing_id==item.annotation_id
    ink(view.image_label)
    control=item.plane.geometry.pixel_coordinates(item.points[0])[:2]
    drag(view,pixel_position(view,*control),pixel_position(view,control[0]+.5,control[1]))
    edited=w.controller.measurements.get(item.annotation_id)
    assert edited.points!=item.points and edited.analysis.manually_edited
    assert edited.association==item.association and edited.plane==item.plane
    ink(view.image_label)


def test_fov_transform_invariance_and_incomplete_polygon_feedback(measured_scene,app):
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);result=item.length_mm
    w.controller.measurement_tools.changed()
    cpr.change(0,fov_mm=8);ready(app,cpr,0)
    for action in ('zoom','pan','fit'):
        w.controller.change_view(0,action,x=.2,y=.1,steps=2)
        assert w.controller.measurements.get(item.annotation_id)==item
        assert w.controller.measurements.get(item.annotation_id).length_mm==result
    ui.measurements.buttons['polygon'].click();r,c=center(w)
    for point in ((r-1,c),(r,c),(r+1,c)):
        QTest.mouseClick(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[0],*point))
    QTest.keyClick(w.viewports[0],Qt.Key.Key_Return)
    assert w.controller.measurements.records()==(item,)
    assert 'not changed' in ui.measurements.details.text()


@pytest.mark.parametrize('width',[250,420])
def test_measurements_accordion_five_rows_and_nested_guidance_geometry(measured_scene,app,width):
    from test_vascular_ui_refinement import settle,scroll
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);owner=w.controller.measurements
    for i in range(7):owner.put(replace(item,annotation_id=f'manual-{i}',name=f'Diameter {i}'))
    w.controller.measurement_tools.changed();ui.measurements.buttons['magnetic'].click()
    page=w.tool_palettes.pages['workspace'];preferences=w.controller.preferences.current
    w.tool_palettes.setFixedWidth(width);w.resize(1100,500)
    try:
        for theme in ('light','dark'):
            w.controller.set_user_preferences(replace(preferences,theme=theme))
            for size in (width,300,width):
                w.tool_palettes.setFixedWidth(size)
                if w.measurement_presenter.mode!='magnetic':ui.measurements.buttons['magnetic'].click()
                ui.measurements.section.toggle.setChecked(True);ui.measurements.guidance.toggle.setChecked(True);settle(app)
                assert len(ui.accordion.sections)==4 and sum(s.toggle.isChecked() for s in ui.accordion.sections)==1
                assert ui.measurements.list.height()>=5*ui.measurements.list.sizeHintForRow(0)
                first_row=ui.measurements.buttons['distance'].parentWidget()
                assert first_row.y()<=3
                assert ui.measurements.details.y()-ui.measurements.list.geometry().bottom()<=4
                assert ui.measurements.assisted_row.y()-ui.measurements.details.geometry().bottom()<=4
                assert ui.measurements.details.height()>=ui.measurements.details.heightForWidth(ui.measurements.details.width())
                assert ui.measurements.list.verticalScrollBar().maximum()>0 and page.verticalScrollBar().maximum()>0
                for button in (ui.measurements.undo,ui.measurements.rename,ui.measurements.options.controls['search_margin_mm']):
                    page.ensureWidgetVisible(button);settle(app)
                    assert button.visibleRegion().contains(button.rect().center())
                ui.measurements.buttons['smart'].click();settle(app)
                assert not ui.measurements.guidance.toggle.isChecked()
                ui.measurements.guidance.toggle.setChecked(True);settle(app)
                exact=ui.measurements.options.controls['maximum_area_mm2']
                page.ensureWidgetVisible(exact,0,0);settle(app)
                assert exact.visibleRegion().contains(exact.rect())
                assert ui.measurements.options.width()<=ui.measurements.guidance.body.width()
                before=(owner.records(),ui.service.annotations)
                ui.measurements.guidance.toggle.setChecked(False);ui.measurements.guidance.toggle.setChecked(True);settle(app)
                assert (owner.records(),ui.service.annotations)==before
            inner=ui.measurements.list.verticalScrollBar();outer=page.verticalScrollBar()
            outer.setValue(0);inner.setValue(inner.maximum());scroll(ui.measurements.list.viewport(),-1);settle(app)
            assert outer.value()>0
        w.tool_palettes.select('segment');w.tool_palettes.select('workspace');settle(app)
        assert not any(s.toggle.isChecked() for s in ui.accordion.sections)
    finally:w.controller.set_user_preferences(preferences)


def test_adding_a_source_preserves_unsaved_manual_measurements(measured_scene,app,tmp_path):
    from test_file_import import open_images,write_nifti
    w,ui,cpr,path=measured_scene;ui.service.mark_saved();item=draw_line(w,ui)
    assert ui.service.dirty
    open_images(w.controller,[write_nifti(tmp_path/'added.nii',np.zeros((4,4,4),np.float32),np.eye(4))])
    assert w.controller.measurements.get(item.annotation_id)==item
    assert ui.service.dirty and ui.service.get(path.path_id) is not None


def test_visibility_and_recall_do_not_retarget_other_path_views(measured_scene,app):
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);s=ui.service
    compatible=s.new_orthogonal(position_mm=3);before=s.annotations
    row=ui.measurements.list.item(1)
    row.setCheckState(Qt.CheckState.Unchecked)
    assert s.annotations==before and not w.viewports[0].image_label.measurement_overlays
    from piriview.vascular.models import PathSource
    data=w.imaging.loaded_dataset(path.source.image_id)
    s.new(PathSource.from_dataset(data))
    for point in path.points:s.add(point)
    s.finish(w.controller.current_user);other_path=s.get();other=s.new_orthogonal(position_mm=2)
    w.controller.select_cell(3);cpr.show_saved();ready(app,cpr,3)
    s.select(path.path_id);s.select_orthogonal(other.view_id);ui.changed()
    views=s.annotations.views;positions=s.annotations.orthogonals
    ui.measurements.recall(w.controller.measurements.get(item.annotation_id))
    assert s.annotations.views==views and s.annotations.orthogonals==positions
    assert ui.measurements.pending_recall==item.annotation_id and s.view(3).path_id==other_path.path_id
    assert s.orthogonal(compatible.view_id).position_mm==3


def test_vasc08_project_migrates_without_invented_measurements(measured_scene,tmp_path,monkeypatch):
    w,ui,cpr,path=measured_scene
    target=tmp_path/'legacy08.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(target),''))
    assert w.project_actions.save()
    from test_project import rewrite_archive
    def old(payload):
        payload['project_format_version']=39
        payload.pop('workspace_state')
        payload['vascular_annotations']['schema_version']=6
        for view in payload['vascular_annotations']['views']:view.pop('recalled_measurement_id',None)
    rewrite_archive(target,old)
    document,resolver=w.controller.read_project(target)
    prepared=w.controller.prepare_project(document,resolver)
    assert prepared.measurements.records()==() and document.project_format_version==46
    assert prepared.vascular.annotations==ui.service.annotations
