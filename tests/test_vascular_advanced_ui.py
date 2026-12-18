"""VASC-06 real Qt interaction, lifecycle and shared collage gates."""
import json
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPointF,QPoint
from PySide6.QtGui import QWheelEvent,QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QSplitter
from piriview.core.workspace import CollageLayout,WorkspacePresentation
from piriview.vascular.models import VascularAnnotations
from piriview.vascular.views import MARKER_COLORS
from test_import_ui import app as app,viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene,show,ready,wheel
from test_vascular_ui import pixel
from test_viewer_workspaces import choose


def selected(cpr,identity):
    for row in range(cpr.orthogonal_list.count()):
        item=cpr.orthogonal_list.item(row)
        if item.data(Qt.ItemDataRole.UserRole)==identity:
            cpr.orthogonal_list.setCurrentItem(item);return
    pytest.fail('Saved view missing from palette')


def move(view,pos):
    QApplication.sendEvent(view,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(pos),QPointF(view.mapToGlobal(pos)),
        Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier))


def test_rotation_wheel_independence_wrap_zoom_and_orientation(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'straightened');show(w,cpr,app,2,'orthogonal')
    source=w.navigation.snapshot()['cells'];cross=cpr.results[2]
    points=cpr.results[0][1].reslice.points_lps.copy()
    wheel(w.viewports[0],90);ready(app,cpr,0)
    assert ui.service.view(0).rotation_deg==90 and ui.service.view(1).rotation_deg==0
    assert not np.allclose(points,cpr.results[0][1].reslice.points_lps)
    assert cpr.results[2] is cross
    lines=cpr.orientation_lines(2);assert len(lines)==2
    # 90 degrees lies along B (columns); 0 along N (rows).
    assert lines[0][1][0]==pytest.approx(lines[0][2][0],abs=1e-8)
    assert lines[1][1][1]==pytest.approx(lines[1][2][1],abs=1e-8)
    wheel(w.viewports[0],270);ready(app,cpr,0);assert ui.service.view(0).rotation_deg==0
    event=QWheelEvent(QPointF(50,50),QPointF(w.viewports[0].mapToGlobal(QPoint(50,50))),QPoint(),QPoint(0,120),
        Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(w.viewports[0],event)
    assert ui.service.view(0).zoom!=1 and ui.service.view(0).rotation_deg==0
    assert w.navigation.snapshot()['cells']==source


def test_saved_list_hidden_markers_colors_target_and_assignment(cpr_scene,app,monkeypatch):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    cpr.new_saved();a=ui.service.orthogonal();cpr.new_saved();b=ui.service.orthogonal()
    assert not any(v.kind=='orthogonal' for v in ui.service.annotations.views)
    assert len(cpr.markers(0))==2 and cpr.orthogonal_list.count()==2
    ui.service.put_orthogonal(replace(a,position_mm=2));ui.service.put_orthogonal(replace(b,position_mm=7));ui.changed()
    selected(cpr,a.view_id);cpr.click(0,(3,0))
    assert ui.service.orthogonal(a.view_id).position_mm!=2 and ui.service.orthogonal(b.view_id).position_mm==7
    assert set(cpr.adapters)=={0} # Updating a hidden definition never opens/resamples it.
    selected(cpr,b.view_id)
    w.controller.select_cell(2);cpr.show_saved();ready(app,cpr,2)
    w.controller.select_cell(3);cpr.show_saved();ready(app,cpr,3)
    assert ui.service.view(2) is None and ui.service.view(3).orthogonal_id==b.view_id
    cpr.hide_saved();assert ui.service.view(3) is None and ui.service.orthogonal(b.view_id) is not None
    cached=cpr.results[0]
    from PySide6.QtWidgets import QColorDialog
    from PySide6.QtGui import QColor
    monkeypatch.setattr(QColorDialog,'getColor',lambda *args:QColor(MARKER_COLORS[3]))
    cpr.color.click()
    assert ui.service.orthogonal(b.view_id).marker_color==MARKER_COLORS[3]
    item=cpr.orthogonal_list.currentItem();item.setCheckState(Qt.CheckState.Unchecked)
    assert len(cpr.markers(0))==1 and cpr.results[0] is cached
    assert ui.service.orthogonal(b.view_id).position_mm==7
    cpr.delete_saved();assert len(ui.service.annotations.orthogonals)==1
    ui.service.undo();ui.changed();assert len(ui.service.annotations.orthogonals)==2


def test_marker_drag_live_single_history_active_target_unchanged_and_escape(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    a=ui.service.new_orthogonal(position_mm=3);b=ui.service.new_orthogonal(position_mm=18)
    ui.service.assign_view(a.for_cell(1));ui.service.select_orthogonal(b.view_id);ui.changed();ready(app,cpr,1)
    selected(cpr,b.view_id);before=ui.service.annotations;undo=len(ui.service._undo)
    rows=len(cpr.results[0][1].reslice.row_mm);cols=len(cpr.results[0][1].reslice.column_mm)
    row=next(row for row,_,saved in cpr.markers(0) if saved.view_id==a.view_id)
    start=pixel(w.viewports[0],row,(cols-1)/2)
    QTest.mousePress(w.viewports[0],Qt.MouseButton.LeftButton,pos=start)
    assert cpr.drag is not None
    move(w.viewports[0],pixel(w.viewports[0],(rows-1)*.7,(cols-1)/2));ready(app,cpr,1)
    assert cpr.drag is not None and ui.service.orthogonal(a.view_id).position_mm>10
    assert cpr.results[1][1].position_mm==pytest.approx(ui.service.orthogonal(a.view_id).position_mm)
    assert ui.service.selected_orthogonal_id==b.view_id and ui.service.orthogonal(b.view_id).position_mm==18
    QTest.mouseRelease(w.viewports[0],Qt.MouseButton.LeftButton,pos=start)
    assert cpr.drag is None and len(ui.service._undo)==undo+1
    ui.service.undo();ui.changed();assert ui.service.annotations==before
    ready(app,cpr,1)
    row=next(row for row,_,saved in cpr.markers(0) if saved.view_id==a.view_id)
    QTest.mousePress(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel(w.viewports[0],row,(cols-1)/2))
    move(w.viewports[0],pixel(w.viewports[0],(rows-1)*.9,(cols-1)/2))
    QTest.keyClick(w.viewports[0],Qt.Key.Key_Escape)
    assert cpr.drag is None and ui.service.annotations==before


def test_hidden_marker_drag_and_workspace_interruption_do_not_compute_hidden_views(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    saved=ui.service.new_orthogonal(position_mm=4);ui.changed()
    before=ui.service.annotations;result=cpr.results[0]
    row=cpr.markers(0)[0][0];cols=len(result[1].reslice.column_mm);rows=len(result[1].reslice.row_mm)
    QTest.mousePress(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel(w.viewports[0],row,(cols-1)/2))
    move(w.viewports[0],pixel(w.viewports[0],(rows-1)*.8,(cols-1)/2))
    assert ui.service.orthogonal(saved.view_id).position_mm>4 and set(cpr.requests)=={0}
    choose(w,'standard');app.processEvents()
    assert cpr.drag is None and ui.service.annotations==before and not cpr.adapters
    choose(w,'vascular');ready(app,cpr,0);assert cpr.results[0] is result


def test_shared_one_plus_three_and_collapsible_session_state(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    baseline=w.navigation.snapshot()['cells'];widgets=tuple(w.viewports)
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE));app.processEvents()
    root=w.workspace.findChildren(QSplitter)
    assert any(s.count()==3 and s.orientation()==Qt.Orientation.Vertical for s in root)
    assert w.navigation.visible_cell_ids()==(0,1,2,3)
    positions=[v.mapTo(w.workspace,QPoint()) for v in w.viewports]
    assert positions[0].x()<positions[1].x()==positions[2].x()==positions[3].x()
    assert positions[1].y()<positions[2].y()<positions[3].y()
    presentation=WorkspacePresentation(**w.workspace.presentation())
    assert presentation.layout=='1+3'
    w.workspace.toggle_maximized(3);assert w.workspace.maximized_cell_id==3
    w.workspace.toggle_maximized(3);assert w.workspace.mode==CollageLayout.ONE_PLUS_THREE
    ui.service.mark_saved();ui.path_section.toggle.click();ui.views_section.toggle.click();cpr.orthogonal_section.toggle.click()
    assert not ui.service.dirty
    choose(w,'standard');app.processEvents();assert w.workspace.mode==CollageLayout.ONE_PLUS_THREE
    choose(w,'vascular');app.processEvents()
    assert not ui.path_section.toggle.isChecked() and not ui.views_section.toggle.isChecked()
    assert cpr.orthogonal_section.toggle.isChecked()  # Nested state is independent of the main reset.
    assert tuple(w.viewports)==widgets and w.navigation.snapshot()['cells']==baseline
    w.workspace.restore_presentation(presentation);assert w.workspace.mode==CollageLayout.ONE_PLUS_THREE


def test_saved_configuration_roundtrip_hidden_rotation_and_path_dependency(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened');wheel(w.viewports[0],9);ready(app,cpr,0)
    a=ui.service.new_orthogonal(position_mm=5);b=ui.service.new_orthogonal(position_mm=12)
    ui.service.put_orthogonal(replace(a,marker_visible=False,marker_color=MARKER_COLORS[4],name='Proximal'))
    ui.service.assign_view(b.for_cell(1));ui.changed();ready(app,cpr,1)
    payload=json.loads(json.dumps(ui.service.annotations.to_dict()))
    ui.service.restore(VascularAnnotations.from_dict(payload));ui.changed();ready(app,cpr,0,1)
    assert ui.service.view(0).rotation_deg==9 and len(ui.service.annotations.orthogonals)==2
    assert ui.service.orthogonal(a.view_id).marker_color==MARKER_COLORS[4] and not ui.service.orthogonal(a.view_id).marker_visible
    assert ui.service.view(1).orthogonal_id==b.view_id
    ui.service.select(path.path_id);ui.service.update(name='Changed path name');ui.changed()
    assert 'Changed path name' in w.viewports[1].info_label.text()
    ui.service.delete();ui.changed();assert not ui.service.annotations.orthogonals and not cpr.adapters
    ui.service.undo();ui.changed();ready(app,cpr,0,1)
    assert len(ui.service.annotations.orthogonals)==2


def test_marker_drag_clamps_and_releases_outside_viewport(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    saved=ui.service.new_orthogonal(position_mm=3);ui.changed()
    result=cpr.results[0][1];row=cpr.markers(0)[0][0];cols=len(result.reslice.column_mm)
    QTest.mousePress(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel(w.viewports[0],row,(cols-1)/2))
    move(w.viewports[0],QPoint(w.viewports[0].width()//2,10000))
    assert ui.service.orthogonal(saved.view_id).position_mm==pytest.approx(result.length_mm)
    QTest.mouseRelease(w.viewports[0],Qt.MouseButton.LeftButton,pos=QPoint(0,10000))
    assert cpr.drag is None and ui.service.editing is None


def test_vasc05_archive_migrates_existing_orthogonal_identity_once(cpr_scene,app,tmp_path):
    import zipfile
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    original=ui.service.view(1)
    saved=tmp_path/'vasc05.piriview'
    w.controller.save_project(w.controller.capture_project(w.project_presentation()),saved)
    with zipfile.ZipFile(saved) as z:members={name:z.read(name) for name in z.namelist()}
    manifest=json.loads(members['manifest.json']);manifest['project_format_version']=35
    manifest.pop('workspace_state')
    vascular=manifest['vascular_annotations'];vascular['schema_version']=2;vascular.pop('orthogonals')
    for view in vascular['views']:
        view.pop('rotation_deg');view.pop('orthogonal_id')
    members['manifest.json']=json.dumps(manifest).encode()
    with zipfile.ZipFile(saved,'w') as z:
        for name,value in members.items():z.writestr(name,value)
    document,resolver=w.controller.read_project(saved)
    prepared=w.controller.prepare_project(document,resolver)
    w.controller.commit_project(prepared,saved,w.controller.project_stamp(),_reviewed=True)
    assert w.workspace_manager.active_id == 'standard'
    choose(w,'vascular');ready(app,cpr,0,1)
    assert len(ui.service.annotations.orthogonals)==1
    migrated=ui.service.annotations.orthogonals[0]
    assert migrated.path_id==path.path_id and migrated.source_id==path.source.image_id
    assert migrated.position_mm==original.position_mm and ui.service.view(1).orthogonal_id==migrated.view_id
    assert ui.service.view(0).rotation_deg==0 and not ui.service.dirty


def test_visual_smoke_light_dark_and_narrow_sections(cpr_scene,app,tmp_path):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    ui.service.new_orthogonal(position_mm=4);ui.changed()
    wheel(w.viewports[0],6);ready(app,cpr,0)
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE))
    preferences=w.controller.preferences.current
    try:
        for theme in ('light','dark'):
            w.controller.set_user_preferences(replace(preferences,theme=theme))
            w.resize(1400,900);app.processEvents()
            assert w.grab().save(str(tmp_path/('vasc06-'+theme+'.png')))
        w.resize(900,650);app.processEvents()
        assert w.grab().save(str(tmp_path/'vasc06-narrow.png'))
    finally:w.controller.set_user_preferences(preferences)
