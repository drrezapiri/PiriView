"""Rendered drawing feedback, not just successful creation of shared records."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtGui import QImage, QMouseEvent, QColor, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_vascular_measurements_ui import measured_scene as measured_scene, center, draw_line
from test_vascular_views_ui import cpr_scene as cpr_scene, app as app, viewer as viewer, ready, wait
from test_measurement_ui import pixel_position, drag
from test_fusion_ui import move
from test_assisted_roi_ui import wait_guidance
from test_assisted_rois import OPTIONS
from piriview.vascular.measurements import path_length


def pixels(canvas):
    image=canvas.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:, :image.width()*4].reshape(image.height(),image.width(),4).copy()


def ink(canvas, *, cursor=False):
    """Subtract the identical image/vascular layers with shared annotations absent."""
    painted=pixels(canvas)
    overlays,seed=canvas.measurement_overlays,canvas.smart_seed_cursor
    try:
        if cursor:canvas.smart_seed_cursor=None
        else:canvas.measurement_overlays=()
        background=pixels(canvas)
    finally:
        canvas.measurement_overlays,canvas.smart_seed_cursor=overlays,seed
    difference=np.max(np.abs(painted[...,:3].astype(int)-background[...,:3].astype(int)),axis=2)>24
    assert difference.sum()>8,'Shared measurement geometry exists but is absent from rendered image pixels'
    return difference


def ink_at(canvas,mask,point):
    xy=canvas.image_to_widget(*point)*canvas.devicePixelRatioF()
    x,y=round(xy.x()),round(xy.y());radius=round(6*canvas.devicePixelRatioF())
    assert mask[max(0,y-radius):y+radius+1,max(0,x-radius):x+radius+1].any(),(point,xy)


def hover(view,point):
    QApplication.sendEvent(view,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(point),
        QPointF(view.mapToGlobal(point)),Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier))


@pytest.mark.parametrize('derived',[False,True])
def test_shared_canvas_measurement_and_seed_pixels_with_source_layer_isolation(app,derived):
    from piriview.ui.image_canvas import ImageCanvas
    from piriview.measurements.models import DistanceOverlay
    canvas=ImageCanvas();canvas.resize(380,300)
    image=QImage(20,16,QImage.Format.Format_RGB32);image.fill(QColor('#808080'))
    canvas.setPixmap(QPixmap.fromImage(image));canvas.image_shape=(16,20);canvas.pixel_spacing=(.8,1.3)
    if derived:canvas.derived_overlay=lambda painter,c:painter.fillRect(c.image_rect(),QColor('#505050'))
    # A source-only annotation must not accidentally leak into a derived plane.
    source_paints=[]
    canvas.set_annotation_layer('source-only',lambda p,c:source_paints.append(True))
    canvas.show();app.processEvents()
    try:
        canvas.measurement_overlays=(DistanceOverlay('shared',(5,5),(8,11),'',True),)
        ink_at(canvas,ink(canvas),(6.5,8))
        canvas.smart_seed_cursor=((8,10),(1.,2.))
        ink_at(canvas,ink(canvas,cursor=True),(8,10))
        assert bool(source_paints)==(not derived)
        canvas.smart_seed_cursor=None;canvas.measurement_overlays=()
        before=pixels(canvas);canvas.brush_cursor=((10,13),(1.,1.))
        # Accepted Fragment 2 supplies the shared cursor on eligible thin-plane
        # derived views. Target eligibility belongs to SegmentationController;
        # source-only annotation callbacks above still cannot leak across layers.
        assert np.any(pixels(canvas)!=before)
    finally:canvas.close();canvas.deleteLater();app.processEvents()


@pytest.mark.parametrize('theme',['light','dark'])
@pytest.mark.parametrize('kind',['polygon','freehand','magnetic','smart'])
def test_orthogonal_roi_preview_and_completed_contour_are_painted(measured_scene,app,kind,theme):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;view=w.viewports[0];canvas=view.image_label
    preferences=w.controller.preferences.current
    w.controller.set_user_preferences(replace(preferences,theme=theme))
    try:
        panel.buttons[kind].click();w.measurement_presenter.options.set_value(replace(OPTIONS,edge_attraction=0))
        r,c=center(w);points=((r-2,c-2),(r-2,c+2),(r+2,c+2),(r+2,c-2))
        if kind=='freehand':
            QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[0]))
            move(view,pixel_position(view,*points[1]));move(view,pixel_position(view,*points[2]))
        elif kind=='smart':
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,r,c))
            assert canvas.measurement_overlays[0].draft
            ink(canvas)  # Seed/temporary handle must be visible before worker delivery.
            wait_guidance(w.measurement_presenter)
        else:
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[0]))
            if kind=='magnetic':wait_guidance(w.measurement_presenter)
            first=canvas.measurement_overlays[0]
            assert first.draft and len(first.handles)>=1
            ink_at(canvas,ink(canvas),first.handles[0])
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[1]))
            if kind=='magnetic':wait_guidance(w.measurement_presenter)
            hover(view,pixel_position(view,*points[2]))
            if kind=='magnetic':wait_guidance(w.measurement_presenter)
        assert not w.controller.measurements.records()
        assert len(canvas.measurement_overlays)==1 and canvas.measurement_overlays[0].draft
        overlay=canvas.measurement_overlays[0]
        mask=ink(canvas)
        boundary=overlay.outline
        ink_at(canvas,mask,boundary[len(boundary)//2])
        if kind=='polygon':assert w.controller.measurements.draft.preview_point is not None
        if kind=='magnetic':assert w.controller.measurements.draft.preview_path
        if kind=='freehand':
            move(view,pixel_position(view,*points[3]));move(view,pixel_position(view,*points[0]))
            QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[0]))
        elif kind=='polygon':
            for point in points[2:]:QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point))
            QTest.keyClick(view,Qt.Key.Key_Return)
        else:
            if kind=='magnetic':
                for point in points[2:]:
                    QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point));wait_guidance(w.measurement_presenter)
                panel.close.click();wait_guidance(w.measurement_presenter)
            panel.apply.click()
        assert len(w.controller.measurements.records())==1 and w.controller.measurements.draft is None
        assert len(canvas.measurement_overlays)==1 and not canvas.measurement_overlays[0].draft
        ink_at(canvas,ink(canvas),canvas.measurement_overlays[0].outline[0])
        assert not w.viewports[3].image_label.measurement_overlays
        original=w.controller.measurements.records()
        panel.undo.click();assert canvas.measurement_overlays==()
        panel.redo.click();assert w.controller.measurements.records()==original
        ink(canvas)
    finally:w.controller.set_user_preferences(preferences)


@pytest.mark.parametrize('kind',['polygon','freehand','magnetic','smart'])
def test_cancel_removes_preview_pixels_and_keeps_source_image(measured_scene,app,kind):
    w,ui,cpr,path=measured_scene;view=w.viewports[0];canvas=view.image_label
    before=pixels(canvas);records=w.controller.measurements.records();result=cpr.results[0]
    ui.measurements.buttons[kind].click();w.measurement_presenter.options.set_value(replace(OPTIONS,edge_attraction=0))
    r,c=center(w);a,b=pixel_position(view,r-2,c-2),pixel_position(view,r-2,c+2)
    if kind=='freehand':QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=a);move(view,b)
    else:
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=a)
        if kind in ('magnetic','smart'):wait_guidance(w.measurement_presenter)
        if kind!='smart':
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=b)
            if kind=='magnetic':wait_guidance(w.measurement_presenter)
    ink(canvas)
    QTest.keyClick(view,Qt.Key.Key_Escape)
    if kind=='freehand':QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=b)
    assert w.controller.measurements.draft is None and w.controller.measurements.records()==records
    assert canvas.measurement_overlays==() and cpr.results[0] is result
    cursor=canvas.smart_seed_cursor
    try:
        canvas.smart_seed_cursor=None
        np.testing.assert_array_equal(pixels(canvas),before)
    finally:canvas.smart_seed_cursor=cursor


@pytest.mark.parametrize('presentation',['fit','zoom_pan','resize','maximize','fov'])
def test_saved_measurement_pixels_follow_physical_mapping_and_display(measured_scene,app,presentation):
    w,ui,cpr,path=measured_scene;item=draw_line(w,ui);view=w.viewports[0];canvas=view.image_label
    before=cpr.results[0]
    if presentation=='fov':cpr.change(0,fov_mm=8);ready(app,cpr,0)
    elif presentation=='maximize':w._toggle_cell_maximized(0);app.processEvents()
    elif presentation=='resize':w.resize(1200,850);app.processEvents()
    else:
        w.controller.change_view(0,'zoom',steps=2);w.controller.change_view(0,'pan',x=.04,y=-.03)
        if presentation=='fit':w.controller.change_view(0,'fit')
    w.controller.set_window_level(0,300,500)
    if presentation!='fov':assert cpr.results[0] is before
    target=w.controller.measurement_tools.target(0)
    expected=tuple(target.plane.geometry.pixel_coordinates(p)[:2] for p in item.points)
    overlay=canvas.measurement_overlays[0]
    np.testing.assert_allclose((overlay.start,overlay.end),expected)
    midpoint=tuple((np.asarray(expected[0])+expected[1])/2)
    ink_at(canvas,ink(canvas),midpoint)
    assert w.controller.measurements.records()==(item,)
    # Actual handle editing in the recalled original plane, with visible live
    # geometry and cancellation, uses exactly the same shared editing interaction.
    ui.measurements.edit.click();ready(app,cpr,0)
    endpoint=item.plane.geometry.pixel_coordinates(item.points[-1])[:2]
    a=pixel_position(view,*endpoint);b=pixel_position(view,endpoint[0]+1,endpoint[1])
    QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=a);move(view,b)
    assert canvas.measurement_overlays[0].draft
    ink_at(canvas,ink(canvas),canvas.measurement_overlays[0].end)
    QTest.keyClick(view,Qt.Key.Key_Escape);QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=b)
    assert w.controller.measurements.records()==(item,)
    assert w.measurement_presenter.mode=='none'
    ui.measurements.edit.click();ready(app,cpr,0)
    drag(view,a,b)
    edited=w.controller.measurements.records()[0]
    assert edited.annotation_id==item.annotation_id and edited.length_mm!=item.length_mm
    ink(canvas)
    ui.measurements.undo.click();assert w.controller.measurements.records()==(item,)
    ink(canvas)
    ui.measurements.redo.click();assert w.controller.measurements.records()==(edited,)
    row=ui.measurements.list.item(1);row.setCheckState(Qt.CheckState.Unchecked)
    assert canvas.measurement_overlays==()
    ui.measurements.list.setCurrentRow(0);ui.measurements.list.setCurrentRow(1)
    ready(app,cpr,0)
    assert not w.controller.measurements.get(item.annotation_id).visible and canvas.measurement_overlays==()


def test_automatic_length_is_readonly_first_row_without_a_record(measured_scene,app,monkeypatch):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;owner=w.controller.measurements
    ui.service.mark_saved();before=ui.service.annotations;results=dict(cpr.results)
    assert panel.list.count()==1 and owner.records()==() and not hasattr(panel,'length')
    row=panel.list.item(0)
    assert row.text()==f'Path length · {path_length(path):.2f} mm'
    assert not row.flags() & (Qt.ItemFlag.ItemIsUserCheckable|Qt.ItemFlag.ItemIsEditable)
    assert row.data(Qt.ItemDataRole.CheckStateRole) is None
    def forbidden(*a,**k):pytest.fail('The automatic row must not open an editor')
    from PySide6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog,'getText',forbidden)
    QTest.mouseClick(panel.list.viewport(),Qt.MouseButton.LeftButton,pos=panel.list.visualItemRect(row).center())
    QTest.keyClick(panel.list,Qt.Key.Key_Delete);QTest.keyClick(panel.list,Qt.Key.Key_F2)
    QTest.mouseDClick(panel.list.viewport(),Qt.MouseButton.LeftButton,pos=panel.list.visualItemRect(row).center())
    assert not any(b.isEnabled() for b in (panel.edit,panel.rename,panel.delete))
    assert panel.list.item(0) is row and owner.records()==() and not ui.service.dirty
    assert ui.service.annotations==before and all(cpr.results[k] is v for k,v in results.items())
    misses=path_length.cache_info().misses
    for _ in range(5):ui.refresh()
    assert path_length.cache_info().misses==misses and panel.list.item(0) is row


def test_automatic_length_updates_geometry_selection_and_dependency_undo(measured_scene,app):
    w,ui,cpr,path=measured_scene;panel=ui.measurements;s=ui.service;owner=w.controller.measurements
    item=draw_line(w,ui);row=panel.list.item(0)
    def length_row():
        assert panel.list.item(0).text()==f'Path length · {path_length(s.get()):.2f} mm'
        assert owner.records()==(item,)
    s.move(1,tuple(np.asarray(s.get().points[1])+(.4,.1,0)));ui.changed();length_row()
    midpoint=(np.asarray(s.get().points[1])+s.get().points[2])/2+(.2,.1,0)
    s.insert(1,tuple(midpoint));ui.changed();length_row()
    s.delete_point();ui.changed();length_row()
    s.smooth();ui.changed();length_row()
    assert panel.list.item(0) is row
    original=s.get()
    other=replace(original,path_id='another-path',name='Another path',points=original.points[:2],smooth=False)
    s.put(other);s.select(other.path_id);ui.changed()
    assert panel.list.count()==1 and panel.list.item(0).text()==f'Path length · {path_length(other):.2f} mm'
    s.select(original.path_id);ui.changed();length_row();assert panel.list.count()==2
    s.delete();ui.changed()
    assert panel.list.count()==0 and owner.records()==()
    s.undo();s.select(original.path_id);ui.changed();length_row()
    assert panel.list.count()==2 and owner.get(item.annotation_id)==item
