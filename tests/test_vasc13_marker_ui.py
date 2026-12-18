"""Real Qt diagonal marker painting, polyline hit/drag, and nested palette layout."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest
from piriview.ui.collage import CollageLayout
from test_vascular_views_ui import app as app, viewer as viewer, cpr_scene as cpr_scene, ready
from test_vascular_advanced_ui import move
from test_vascular_ui import pixel


def diagonal(scene,app):
    w,ui,cpr,path=scene;g=w.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    path=replace(path,points=tuple(g.patient_point(*p) for p in ((3,8,4),(7,8,4),(11,8,14),(18,10,18))))
    ui.service.put(path);ui.changed()
    w.controller.select_cell(0);cpr.show('stretched');ready(app,cpr,0)
    cpr.change(0,fov_mm=12.);ready(app,cpr,0)
    geometry=cpr.results[0][1].geometry
    s=float((geometry.curve_arc_mm[1]+geometry.curve_arc_mm[2])/2)
    a=ui.service.new_orthogonal(position_mm=s);b=ui.service.new_orthogonal(position_mm=geometry.length_mm*.9)
    ui.service.assign_view(a.for_cell(1));ui.service.select_orthogonal(a.view_id);ui.changed();ready(app,cpr,1)
    return w,ui,cpr,path,a,b


def assert_visual_perpendicular(cpr,canvas,s):
    shape=cpr.marker_shape(0,s,canvas);center=canvas.image_to_widget(*cpr.marker_pixel(0,s))
    i=min(range(len(shape)),key=lambda j:(shape[j]-center).manhattanLength())
    assert 0<i<len(shape)-1
    marker=np.array(((shape[i+1]-shape[i-1]).x(),(shape[i+1]-shape[i-1]).y()))
    before=canvas.image_to_widget(*cpr.marker_pixel(0,s-.001));after=canvas.image_to_widget(*cpr.marker_pixel(0,s+.001))
    vessel=np.array(((after-before).x(),(after-before).y()))
    assert abs(marker@vessel)/(np.linalg.norm(marker)*np.linalg.norm(vessel))<1e-6
    assert abs(shape[-1].y()-shape[0].y())>2
    return shape


def test_diagonal_painted_color_hit_offcenter_drag_sync_undo_and_cancel(cpr_scene,app):
    w,ui,cpr,path,a,b=diagonal(cpr_scene,app)
    canvas=w.viewports[0].image_label;view=w.viewports[0]
    shape=assert_visual_perpendicular(cpr,canvas,a.position_mm)
    cache=cpr.results[0];source=w.imaging.loaded_dataset(path.source.image_id).volume.copy()
    records=w.controller.measurements.records();before=ui.service.annotations
    # A clearly off-center part of the oblique marker, away from its text label.
    center=canvas.image_to_widget(*cpr.marker_pixel(0,a.position_mm))
    target=(shape[-2]+shape[-1])*.5
    assert abs(target.y()-center.y())>8
    assert cpr.marker_distance(shape,target)<1e-6
    assert cpr.marker_distance(shape,target+QPointF(0,30))>8
    image=canvas.grab().toImage()
    rgb=np.array([image.pixelColor(x,y).getRgb()[:3] for y in range(image.height()) for x in range(image.width())])
    color=np.array([int(a.marker_color[i:i+2],16) for i in (1,3,5)])
    assert np.any(np.max(np.abs(rgb-color),axis=1)<=5)
    start=(target+QPointF(canvas.pos())).toPoint()
    QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=start)
    assert cpr.drag is not None
    assert ui.service.orthogonal(a.view_id).position_mm==a.position_mm
    # Preserve the grab offset, using the same authoritative pixel-to-arc map.
    dest=start+pixel(view,*cpr.marker_pixel(0,a.position_mm+2))-pixel(view,*cpr.marker_pixel(0,a.position_mm))
    move(view,dest);ready(app,cpr,1)
    moved=ui.service.orthogonal(a.view_id).position_mm
    assert moved==pytest.approx(a.position_mm+2,abs=.3)
    assert cpr.results[1][1].position_mm==pytest.approx(moved)
    assert cpr.results[0] is cache and ui.service.orthogonal(b.view_id)==b
    assert ui.service.get().points==path.points and w.controller.measurements.records()==records
    np.testing.assert_array_equal(w.imaging.loaded_dataset(path.source.image_id).volume,source)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=dest)
    ui.service.undo();ui.changed();ready(app,cpr,1)
    assert ui.service.annotations==before
    start=pixel(view,*cpr.marker_pixel(0,a.position_mm))
    QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=start)
    move(view,start+pixel(view,*cpr.marker_pixel(0,a.position_mm+1))-start)
    QTest.keyClick(view,Qt.Key.Key_Escape);ready(app,cpr,1)
    assert cpr.drag is None and ui.service.annotations==before


def test_marker_rotation_fov_zoom_pan_resize_visibility_and_overlap(cpr_scene,app):
    w,ui,cpr,path,a,b=diagonal(cpr_scene,app)
    for angle in (0.,20.,70.):
        cpr.change(0,rotation_deg=angle);ready(app,cpr,0)
        cpr.change(0,fov_mm=8.);ready(app,cpr,0)
        w.controller.change_view(0,'zoom',steps=1)
        w.controller.change_view(0,'pan',x=.02,y=-.02)
        w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE))
        w.resize(1170,760);app.processEvents()
        assert_visual_perpendicular(cpr,w.viewports[0].image_label,a.position_mm)
    cached=cpr.results[0]
    ui.service.put_orthogonal(replace(a,marker_visible=False));ui.changed()
    assert all(saved.view_id!=a.view_id for _,_,saved in cpr.markers(0))
    assert cpr.results[0] is cached
    ui.service.put_orthogonal(a);ui.service.put_orthogonal(replace(b,position_mm=a.position_mm));ui.service.select_orthogonal(None);ui.changed()
    before=ui.service.annotations
    QTest.mousePress(w.viewports[0],Qt.MouseButton.LeftButton,pos=pixel(w.viewports[0],*cpr.marker_pixel(0,a.position_mm)))
    assert cpr.drag is None and ui.service.annotations==before
    assert 'Overlapping markers' in cpr.status.text()


@pytest.mark.parametrize('width',[250,420])
def test_nested_headers_have_real_indents_and_independent_accordion(cpr_scene,app,width):
    w,ui,cpr,path=cpr_scene;w.tool_palettes.setFixedWidth(width);w.resize(1100,520)
    before=ui.service.annotations;dirty=ui.service.dirty;history=ui.service.can_undo
    for theme in ('light','dark'):
        w.controller.set_user_preferences(replace(w.controller.user_preferences(),theme=theme))
        for parent,nested in ((ui.generation_section,(ui.manual_section,ui.tracking.section)),(ui.views_section,(cpr.cpr_section,cpr.orthogonal_section))):
            parent.toggle.setChecked(True)
            for section in nested:section.toggle.setChecked(True)
            app.processEvents();QTest.qWait(30)
            px=parent.toggle.mapTo(ui.panel,parent.toggle.rect().topLeft()).x()
            for section in nested:
                assert section.nesting_depth==1
                assert section.toggle.mapTo(ui.panel,section.toggle.rect().topLeft()).x()-px==18
                assert section.body.isVisible() and section.toggle.isChecked()
            assert parent.toggle.isChecked()
            assert sum(s.toggle.isChecked() for s in ui.accordion.sections)==1
        ui.generation_section.toggle.setChecked(True);ui.tracking.section.toggle.setChecked(True)
        advanced=ui.tracking.advanced;advanced.toggle.setChecked(True);app.processEvents()
        assert advanced.nesting_depth==2
        assert advanced.toggle.mapTo(ui.panel,advanced.toggle.rect().topLeft()).x()-ui.tracking.section.toggle.mapTo(ui.panel,ui.tracking.section.toggle.rect().topLeft()).x()==18
        assert w.tool_palettes.pages['workspace'].verticalScrollBar().maximum()>0
        assert ui.service.annotations==before and ui.service.dirty==dirty and ui.service.can_undo==history
