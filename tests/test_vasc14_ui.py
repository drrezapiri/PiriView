"""Actual Viewer, Fusion and vascular Qt events through the shared rotation owner."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit
from test_phase6_ui import app as app, viewer as viewer, pixel_position
from test_view_transform import zoom, drag
from test_vascular_views_ui import cpr_scene as cpr_scene, ready
from test_fusion_ui import viewer as fusion_viewer  # noqa: F401 - pytest fixture
from test_fusion_ct import ct_pair as ct_pair
from test_project import save, reload_into


def rotation_drag(view,start,end,cancel=False):
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ShiftModifier,start)
    QApplication.sendEvent(view,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(end),QPointF(view.mapToGlobal(end)),
        Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ShiftModifier))
    if cancel:QTest.keyClick(view,Qt.Key.Key_Escape)
    else:QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ShiftModifier,end)


@pytest.mark.parametrize('cell',[0,1,2])
def test_standard_rotation_shortcuts_pivot_zoom_crosshair_fit_and_source_immutability(app,viewer,cell):
    w=viewer;c=w.controller;v=w.viewports[cell];canvas=v.image_label
    before=c.navigation.workspace_snapshot();source=canvas.pixmap().cacheKey()
    initial=c.viewport_frame(cell);pixels=initial.pixels.copy();geometry=initial.geometry
    center=canvas.rect().center()+canvas.pos();start=QPoint(center)
    rotation_drag(v,start,start+QPoint(60,100))
    assert canvas.transform.rotation_deg==30.
    assert c.navigation.view_transform(cell).rotation_deg==30.
    assert canvas.pixmap().cacheKey()==source
    assert c.viewport_frame(cell).geometry==geometry
    np.testing.assert_array_equal(c.viewport_frame(cell).pixels,pixels)
    for i in range(4):
        if i!=cell:assert c.navigation.workspace_snapshot()['cells'][i]==before['cells'][i]
    QTest.keyClick(v,Qt.Key.Key_Right,Qt.KeyboardModifier.ShiftModifier);assert canvas.transform.rotation_deg==120.
    QTest.keyClick(v,Qt.Key.Key_Left,Qt.KeyboardModifier.ShiftModifier);assert canvas.transform.rotation_deg==30.
    rotation_drag(v,start,start+QPoint(100,-50),cancel=True);assert canvas.transform.rotation_deg==30.
    QTest.keyClick(v,Qt.Key.Key_0,Qt.KeyboardModifier.ShiftModifier);assert canvas.transform.rotation_deg==0.
    rotation_drag(v,start,start+QPoint(0,80));assert canvas.transform.rotation_deg==0.
    c.change_view(cell,'rotate',45.)
    point=pixel_position(v,1,2);sample=canvas.widget_to_image(QPointF(point)-QPointF(canvas.pos()))
    zoom(v,point)
    assert canvas.widget_to_image(QPointF(point)-QPointF(canvas.pos()))==pytest.approx(sample,abs=1e-9)
    # A right drag pans in screen coordinates even on a rotated image.
    fixed=canvas.image_to_widget(1,2)
    drag(v,point,point+QPoint(18,13),Qt.MouseButton.RightButton)
    moved=canvas.image_to_widget(1,2)-fixed
    assert (moved.x(),moved.y())==pytest.approx((18,13),abs=1e-7)
    c.select_cell(cell);w.view_controls.fit.click()
    assert canvas.transform.rotation_deg==45. and canvas.transform.pan==(0.,0.)
    assert canvas.image_rect().width()<=canvas.width()+1e-7
    assert canvas.image_rect().height()<=canvas.height()+1e-7
    w.crosshair_tool_button.setChecked(True)
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,1,2))
    assert c.navigation.crosshair().patient_point==pytest.approx(geometry.patient_point(1,2),abs=.1)


def test_saved_project_rotations_replacement_and_keyboard_text_focus(app,viewer,tmp_path):
    c=viewer.controller
    c.change_view(0,'rotate',30);c.change_view(1,'rotate',-90)
    path=tmp_path/'rotated.piriview';save(c,path)
    c.change_view(0,'rotate',40);reload_into(c,path)
    assert c.navigation.view_transform(0).rotation_deg==30
    assert c.navigation.view_transform(1).rotation_deg==270
    assert c.navigation.view_transform(2).rotation_deg==0
    editor=QLineEdit(viewer);editor.show();editor.setFocus();app.processEvents()
    QTest.keyClick(editor,Qt.Key.Key_Right,Qt.KeyboardModifier.ShiftModifier)
    assert c.navigation.view_transform(0).rotation_deg==30
    other=c.navigation.context(3)['dataset_id'];c.assign_series_to_cell(other,cell_id=0)
    assert c.navigation.view_transform(0).rotation_deg==0
    editor.deleteLater()


@pytest.mark.parametrize('kind',['straightened','stretched','projected','orthogonal'])
def test_derived_rotates_pixels_marker_and_inverse_without_reconstruction_or_annotation_undo(cpr_scene,app,kind,tmp_path):
    w,ui,cpr,path=cpr_scene;c=w.controller;c.select_cell(0);cpr.show(kind);ready(app,cpr,0)
    v=w.viewports[0];canvas=v.image_label;cache=cpr.results[0];annotations=ui.service.annotations
    history=(ui.service.can_undo,ui.service.can_redo);request=cpr.wanted[0]
    s=cache[1].length_mm*.5;pixel=cpr.marker_pixel(0,s) if kind!='orthogonal' else ((canvas.image_shape[0]-1)/2,(canvas.image_shape[1]-1)/2)
    point=canvas.image_to_widget(*pixel)
    start=(point+QPointF(canvas.pos())).toPoint()
    rotation_drag(v,start,start+QPoint(60,30))
    assert canvas.transform.rotation_deg==30.
    assert cpr.results[0] is cache and cpr.wanted[0]==request
    assert ui.service.annotations==annotations and (ui.service.can_undo,ui.service.can_redo)==history
    assert canvas.widget_to_image(canvas.image_to_widget(*pixel),unbounded=True)==pytest.approx(pixel)
    # Pure display reset keeps source and physical CPR settings untouched.
    QTest.keyClick(v,Qt.Key.Key_0,Qt.KeyboardModifier.ShiftModifier)
    assert canvas.transform.rotation_deg==0 and ui.service.annotations==annotations
    c.change_view(0,'rotate',45.)
    saved=tmp_path/f'{kind}.piriview';save(c,saved);reload_into(c,saved);ready(app,cpr,0)
    assert c.derived_views[0].transform.rotation_deg==45.
    assert w.viewports[0].image_label.transform.rotation_deg==45.
    if kind=='stretched':
        cpr.change(0,fov_mm=500.);ready(app,cpr,0)
        assert cpr.results[0][1].fov_mm<500.
        assert 'requested 500 mm' in cpr.fov_label.text()
        assert 'requested 500 mm' in w.viewports[0].display_label.text()
        assert w.viewports[0].image_label.transform.rotation_deg==45.


def test_ct_fusion_rotation_keeps_reviewed_alignment_and_composed_pixels(ct_pair):
    c,ids,w=ct_pair;w.adjust_alignment((.5,0,0),(0,0,10));recipe=w.commit(description='CT pair',confirmed=True)
    c.assign_series_to_cell(recipe.dataset_id,cell_id=2)
    frame=c.viewport_frame(2);image=frame.pixels.copy();overlay=frame.overlay_pixels.copy()
    before=c.imaging.workspace_snapshot();alignment=c.imaging.alignment_revision
    c.change_view(2,'rotate',90)
    assert c.navigation.view_transform(2).rotation_deg==90
    assert c.imaging.workspace_snapshot()==before and c.imaging.alignment_revision==alignment
    np.testing.assert_array_equal(c.viewport_frame(2).pixels,image)
    np.testing.assert_array_equal(c.viewport_frame(2).overlay_pixels,overlay)


def test_rotated_pet_ct_fusion_curtain_and_ruler_keep_pair_mapping(app,fusion_viewer):
    from test_fusion_ui import create_fusion,move
    w,ids=fusion_viewer;create_fusion(app,w);c=w.controller;v=w.viewports[2];canvas=v.image_label
    alignment=c.imaging.alignment_revision;link=c.imaging.coordinate_transform(ids[1],ids[0])
    stamp=canvas.pixmap().cacheKey();c.change_view(2,'rotate',33.)
    assert canvas.pixmap().cacheKey()==stamp
    display=c.navigation.fusion_display(2)
    c.set_fusion_display(2,replace(display,curtain_enabled=True))
    h,width=canvas.image_shape
    start=(canvas.image_to_widget((h-1)/2,width*.5-.5)+QPointF(canvas.pos())).toPoint()
    end=(canvas.image_to_widget((h-1)/2,width*.7-.5)+QPointF(canvas.pos())).toPoint()
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=start);move(v,end);QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=end)
    assert c.navigation.fusion_display(2).curtain_position==pytest.approx(.7,abs=.015)
    w.measurement_presenter.ruler_button.click()
    from test_measurement_ui import drag as line_drag
    line_drag(v,pixel_position(v,2,3.5),pixel_position(v,4,5))
    item=c.measurements.records()[0]
    assert item.source_id==ids[0] and item.length_mm>0
    assert c.imaging.alignment_revision==alignment and c.imaging.coordinate_transform(ids[1],ids[0])==link


def test_workspace_switch_keeps_native_and_derived_view_rotations_separate(cpr_scene,app):
    from test_viewer_workspaces import choose
    w,ui,cpr,path=cpr_scene;c=w.controller
    c.change_view(0,'rotate',30.);c.select_cell(0);cpr.show('stretched');ready(app,cpr,0)
    assert w.viewports[0].image_label.transform.rotation_deg==0.
    c.change_view(0,'rotate',45.)
    choose(w,'standard');app.processEvents()
    assert w.viewports[0].image_label.transform.rotation_deg==30.
    before=c.navigation.state(0).slice_index
    c.step_slice(0,1);assert c.navigation.view_transform(0).rotation_deg==30.
    c.set_slice(0,before)
    choose(w,'vascular');ready(app,cpr,0)
    assert w.viewports[0].image_label.transform.rotation_deg==45.
