"""Run real accepted tool workflows on rotated medical presentations."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_roi_ui import app as app,viewer as viewer,roi_viewer as roi_viewer
from test_segment_editing_ui import segment_viewer as segment_viewer
from test_vasc14_ui import rotation_drag
from test_phase6_ui import pixel_position


@pytest.mark.parametrize('kind',['circle','ellipse','polygon','freehand'])
def test_rotated_roi_creation_editing_and_undo(app,roi_viewer,kind):
    from test_roi_ui import test_real_mouse_roi_creation_move_and_undo_in_maximized_cell
    w=roi_viewer;w.controller.change_view(2,'rotate',33.);w.view_controls.fit.click()
    test_real_mouse_roi_creation_move_and_undo_in_maximized_cell(app,w,kind)


def test_rotated_segmentation_brush_preview_commit_undo_cancel(app,segment_viewer):
    from test_segment_editing_ui import test_real_stroke_preview_commit_undo_cursor_and_escape
    w=segment_viewer;w.controller.change_view(2,'rotate',33.);w.view_controls.fit.click()
    test_real_stroke_preview_commit_undo_cursor_and_escape(app,w)


def test_rotated_smart_roi_preview_apply_and_undo(app,roi_viewer):
    from test_assisted_roi_ui import test_smart_mouse_preview_parameter_update_apply_and_undo
    w=roi_viewer;w.controller.change_view(2,'rotate',33.);w.view_controls.fit.click()
    test_smart_mouse_preview_parameter_update_apply_and_undo(app,w)


def test_shift_rotation_wins_over_new_roi_and_preserves_unfinished_polygon(app,roi_viewer):
    w=roi_viewer;c=w.controller;v=w.viewports[2];p=w.measurement_presenter
    p.roi_buttons['polygon'].click();start=pixel_position(v,8,8)
    rotation_drag(v,start,start);assert c.measurements.draft is None
    rotation_drag(v,start,start+v.rect().center()/8)
    assert c.measurements.draft is None and not c.measurements.records()
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,8,8))
    draft=c.measurements.draft;angle=v.image_label.transform.rotation_deg
    assert draft is not None
    rotation_drag(v,start,start+v.rect().center()/8)
    assert c.measurements.draft==draft and v.image_label.transform.rotation_deg==angle
    QTest.keyClick(v,Qt.Key.Key_Escape)


def test_oblique_source_rotation_keeps_physical_plane(app,roi_viewer):
    from piriview.app.oblique import ObliqueWorkspace
    w=roi_viewer;c=w.controller
    c.change_view(2,'rotate',17.)
    planner=ObliqueWorkspace(c,2);planner.set_angles((12,-8,15));planner.commit(0,2)
    assert w.viewports[2].image_label.transform.rotation_deg==0.
    before=c.navigation.state(2).oblique;frame=c.viewport_frame(2);v=w.viewports[2]
    start=pixel_position(v,frame.pixels.shape[0]/2,frame.pixels.shape[1]/2)
    rotation_drag(v,start,start+v.rect().center()/8)
    assert v.image_label.transform.rotation_deg>0.
    assert c.navigation.state(2).oblique==before and c.viewport_frame(2).geometry==frame.geometry
    point=v.image_label.widget_to_image(v.image_label.image_to_widget(3,4),unbounded=True)
    assert point==pytest.approx((3,4))
    c.set_orientation(2,'axial')
    assert w.viewports[2].image_label.transform.rotation_deg==17.


def test_upright_label_outside_rotated_image_footprint_remains_editable(app,roi_viewer):
    from PySide6.QtCore import QPointF,QPoint
    from piriview.ui.measurement_overlay import screen_geometry,measurement_hit
    from test_rois import roi
    from test_fusion_ui import move
    w=roi_viewer;c=w.controller;v=w.viewports[2];canvas=v.image_label
    original=roi(c,start=(8,8),end=(8,11),cell=2)
    c.change_view(2,'rotate',45.)
    w.measurement_presenter.select_button.click();app.processEvents()
    item=next(o for o in canvas.measurement_overlays if o.annotation_id==original.annotation_id)
    _,_,box=screen_geometry(canvas,item)
    candidates=[QPointF(box.x()+box.width()*x/20,box.y()+box.height()*y/20) for x in range(1,20) for y in range(1,20)]
    candidates=[QPointF((p+QPointF(canvas.pos())).toPoint()-canvas.pos()) for p in candidates]
    local=next((p for p in candidates if canvas.widget_to_image(p) is None and measurement_hit(canvas,p)[1]=='label'),None)
    assert local is not None,'Fixture needs a visible upright label beyond the rotated source polygon'
    start=(local+QPointF(canvas.pos())).toPoint();end=start+QPoint(0,15)
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=start)
    assert c.measurements.draft is not None
    move(v,end);QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=end)
    changed=c.measurements.get(original.annotation_id)
    assert changed.points==original.points and changed.label_position is not None
    c.measurement_tools.undo();assert c.measurements.get(original.annotation_id)==original
