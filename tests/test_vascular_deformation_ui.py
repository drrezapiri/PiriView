"""Actual native/CPR gestures, frozen workers, pixels, history and lifecycle."""
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPointF
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QFileDialog
from test_vascular_views_ui import cpr_scene as base_cpr_scene,app as app,viewer as viewer,ready  # noqa: F401
from test_vascular_ui import scene as base_scene,pixel  # noqa: F401
from test_viewer_workspaces import choose
from test_measurement_ui import drag as measure_drag
from piriview.app.vascular import path_plane
from piriview.vascular.measurements import needs_review,path_length

@pytest.fixture
def cpr_scene(base_cpr_scene):
    yield base_cpr_scene
    w,ui,_,_=base_cpr_scene
    ui.end_drag(cancel=True);ui.measurements.deactivate();w.controller.measurements.cancel()


@pytest.fixture
def scene(base_scene):
    yield base_scene
    _,ui,_=base_scene
    ui.end_drag(cancel=True)


CTRL=Qt.KeyboardModifier.ControlModifier
LEFT=Qt.MouseButton.LeftButton


def image_bytes(pixmap):
    image=pixmap.toImage()
    return np.array(image.bits())


def move(view,position):
    QApplication.sendEvent(view,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(position),
        QPointF(view.mapToGlobal(position)),Qt.MouseButton.NoButton,LEFT,CTRL))


def begin(view,position):QTest.mousePress(view,LEFT,CTRL,position)
def release(view,position):QTest.mouseRelease(view,LEFT,CTRL,position)


@pytest.mark.parametrize('cell',[0,1,2])
@pytest.mark.parametrize('flexible',[False,True])
def test_native_physical_modes_preview_cancel_and_atomic_undo(scene,app,cell,flexible):
    w,ui,_=scene;w.controller.select_cell(cell);plane=path_plane(w.controller,cell)
    ui.service.new(plane.source)
    for c in (4,7,10,13,16):ui.service.add(plane.point(10,c))
    ui.service.finish();ui.changed();path=ui.service.get();ui.service.mark_saved()
    assert ui.edit_mode.currentText()=='Precise' and ui.radius_mode.currentText()=='Automatic'
    ui.edit_mode.setCurrentIndex(int(flexible));app.processEvents()
    assert not ui.service.dirty
    ui.path_section.toggle.setChecked(True);app.processEvents()
    assert ui.radius_box.isVisible()==flexible
    ui.edit_button.setChecked(True);view=w.viewports[cell]
    initial=w.navigation.state(cell).slice_index;count=len(ui.service._undo)
    start,end=pixel(view,10,10),pixel(view,12,11)
    begin(view,start);assert ui.drag and ui.deformation
    deformation=ui.deformation;assert not ui.edit_mode.isEnabled()
    move(view,end);changed=ui.service.get();assert changed.points!=path.points
    delta=np.asarray(changed.points[2])-path.points[2]
    np.testing.assert_allclose(np.asarray(changed.points)-path.points,np.asarray(deformation.weights)[:,None]*delta,atol=1e-10)
    assert len(ui.service._undo)==count and w.navigation.state(cell).slice_index==initial
    QTest.keyClick(view,Qt.Key.Key_Escape);app.processEvents()
    assert not ui.drag and ui.service.get()==path and not ui.service.dirty and len(ui.service._undo)==count
    begin(view,start);move(view,end);release(view,end);app.processEvents()
    final=ui.service.get();assert len(ui.service._undo)==count+1 and final!=path
    assert ui.service.selected_point==2
    ui.undo_button.click();assert ui.service.get()==path and not ui.service.dirty
    ui.redo_button.click();assert ui.service.get()==final


def setup_cpr(w,ui,cpr,app,mode):
    # Straight physical path makes every anchor exactly eligible on both sheets.
    path=ui.service.get();g=w.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    ui.service.update(points=tuple(g.patient_point(z,10,10) for z in (3,8,15)))
    ui.changed();path=ui.service.get();w.controller.select_cell(0);cpr.show(mode);ready(app,cpr,0)
    cpr.change(0,show_pathline=True,fov_mm=12.);ready(app,cpr,0);app.processEvents()
    return path,w.viewports[0]


@pytest.mark.parametrize('mode',['straightened','stretched'])
@pytest.mark.parametrize('flexible',[False,True])
@pytest.mark.parametrize('direction',[(2.,0.),(0.,1.5)])
def test_cpr_surface_drag_freeze_preview_release_selection_and_history(cpr_scene,app,monkeypatch,mode,flexible,direction):
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    ui.edit_mode.setCurrentIndex(int(flexible));ui.service.mark_saved();count=len(ui.service._undo)
    surface,controls=ui.cpr_controls(0);assert len(controls)==3 and all(c[2] for c in controls)
    index=1;coords=controls[index][1]
    start=pixel(view,*coords);end=pixel(view,coords[0]+direction[0],coords[1]+direction[1])
    before=cpr.results[0];pixels=image_bytes(view.image_label.pixmap())
    calls=[];original=cpr.worker.submit
    monkeypatch.setattr(cpr.worker,'submit',lambda req:(calls.append(req),original(req))[-1])
    cpr.worker.pending=(cpr.requests[0],)
    begin(view,start);assert ui.drag and ui.drag_surface is surface and cpr.worker.pending is None
    deformation=ui.deformation;start_pixel=view.image_label.widget_to_image(QPointF(start)-QPointF(view.image_label.pos()))
    end_pixel=view.image_label.widget_to_image(QPointF(end)-QPointF(view.image_label.pos()))
    expected=surface.displacement(path.points[index],ui.drag_chart,start_pixel,end_pixel)
    move(view,end);app.processEvents();QTest.qWait(100);app.processEvents()
    changed=ui.service.get();assert changed.points!=path.points and cpr.results[0] is before
    np.testing.assert_allclose(np.asarray(changed.points)-path.points,np.asarray(deformation.weights)[:,None]*expected,atol=1e-9)
    np.testing.assert_array_equal(image_bytes(view.image_label.pixmap()),pixels)
    assert not calls and len(ui.service._undo)==count and ui.service.selected_point==index
    # A finishing worker with the old matching key must not replace the image/map.
    cpr.deliver(((cpr.requests[0],None,'synthetic stale completion'),));assert cpr.results[0] is before and not cpr.failed
    assert ui.cpr_controls(0)[1][index][1]!=coords
    release(view,end);ready(app,cpr,0)
    assert cpr.results[0] is not before and len(ui.service._undo)==count+1
    assert ui.service.selected_point==index and ui.service.view(0).kind==mode
    assert ui.service.view(0).fov_mm==12
    assert ui.measurements.list.item(0).text()==f'Path length · {path_length(ui.service.get()):.2f} mm'
    final=ui.service.get();ui.undo_button.click();ready(app,cpr,0)
    assert ui.service.get()==path and not ui.service.dirty
    ui.redo_button.click();ready(app,cpr,0);assert ui.service.get()==final


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_cpr_endpoint_cancel_noop_and_pathline_visibility(cpr_scene,app,mode):
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    ui.edit_mode.setCurrentIndex(1);ui.radius_mode.setCurrentIndex(1);ui.radius_entry.setValue(4.)
    assert ui.deformation_for(path,0).radius_mm==4.
    ui.radius_slider.setValue(500);assert 4<ui.radius_entry.value()<path_length(path)
    ui.service.mark_saved();before=ui.service.annotations;count=len(ui.service._undo)
    coords=ui.cpr_controls(0)[1][0][1];start=pixel(view,*coords);end=pixel(view,coords[0]+2,coords[1]+1)
    begin(view,start);move(view,end);assert ui.service.get().points[0]!=path.points[0], (ui.notice.text(),ui.drag,coords,start,end)
    QTest.keyClick(view,Qt.Key.Key_Escape);assert ui.service.annotations==before and not ui.service.dirty
    assert len(ui.service._undo)==count
    begin(view,start);release(view,start);assert ui.service.annotations==before and len(ui.service._undo)==count
    cpr.change(0,show_pathline=False);assert not ui.cpr_controls(0)
    begin(view,start);move(view,end);release(view,end);assert not ui.drag and ui.service.get()==path
    cpr.change(0,show_pathline=True);assert ui.cpr_controls(0)
    cpr.show('projected');ready(app,cpr,0);assert not ui.cpr_controls(0)


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_cpr_manual_measurements_preserved_review_save_reopen(cpr_scene,app,tmp_path,monkeypatch,mode):
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    panel=ui.measurements;panel.buttons['distance'].click()
    r,c=ui.cpr_controls(0)[1][1][1]
    measure_drag(view,pixel(view,r-1,c-1),pixel(view,r+1,c+1))
    record=w.controller.measurements.records()[0];world=record.physical_points.copy();length=record.length_mm
    # Active drawing tool owns Ctrl+Drag until it is explicitly toggled off.
    begin(view,pixel(view,r,c));assert not ui.drag;QTest.keyClick(view,Qt.Key.Key_Escape)
    panel.buttons['distance'].setChecked(False);w.measurement_presenter.disarm()
    before=w.controller.measurements.records()
    begin(view,pixel(view,r,c));assert ui.drag
    move(view,pixel(view,r+1,c+1));release(view,pixel(view,r+1,c+1));ready(app,cpr,0)
    assert w.controller.measurements.records()==before
    current=ui.service.get();assert needs_review(record,current)
    np.testing.assert_array_equal(record.physical_points,world);assert record.length_mm==length
    assert panel.list.item(0).text().startswith('Path length')
    dest=tmp_path/'deformed.piriview';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(dest),''))
    assert w.project_actions.save();saved=ui.service.annotations
    doc,resolver=w.controller.read_project(dest);prepared=w.controller.prepare_project(doc,resolver)
    w.controller.commit_project(prepared,dest,w.controller.project_stamp(),_reviewed=True);app.processEvents()
    assert ui.service.annotations==saved and not ui.service.dirty
    assert ui.service.get(path.path_id)==current and w.controller.measurements.records()==before


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_context_change_cancels_cpr_gesture(cpr_scene,app,mode):
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    coords=ui.cpr_controls(0)[1][1][1];start=pixel(view,*coords);end=pixel(view,coords[0]+1,coords[1]+1)
    ui.service.mark_saved();begin(view,start);move(view,end);assert ui.drag
    choose(w,'standard');app.processEvents()
    assert not ui.drag and ui.service.get()==path and not ui.service.dirty


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_per_cell_visibility_hover_pixels_and_content_change(cpr_scene,app,mode):
    from test_vascular_measurement_feedback_ui import pixels,hover
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    w.controller.select_cell(1);cpr.show(mode);ready(app,cpr,1)
    cpr.change(1,show_pathline=False)
    assert ui.cpr_controls(0) and not ui.cpr_controls(1)
    w.controller.select_cell(0);ui.edit_mode.setCurrentIndex(1);ui.service.mark_saved()
    index,coords,_=ui.cpr_controls(0)[1][1]
    before=pixels(view.image_label).copy();hover(view,pixel(view,*coords));app.processEvents()
    assert ui.hover_point==(0,index) and not ui.service.dirty
    after=pixels(view.image_label);assert np.any(after!=before)
    start=pixel(view,*coords);begin(view,start);move(view,pixel(view,coords[0]+1,coords[1]+1));assert ui.drag
    cpr.change(0,show_pathline=False);app.processEvents()
    assert not ui.drag and ui.service.get()==path and not ui.service.view(0).show_pathline
    assert not ui.cpr_controls(0) and not ui.cpr_controls(1)


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_legacy_off_surface_point_declines_edit_without_history(cpr_scene,app,mode):
    from dataclasses import replace
    w,ui,cpr,path=cpr_scene
    g=w.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    points=tuple(g.patient_point(*v) for v in ((3,6,6),(7,8,14),(11,15,9),(15,9,18),(20,16,14)))
    ui.service.put(replace(path,points=points,smooth=True));ui.changed()
    w.controller.select_cell(0);cpr.show(mode);ready(app,cpr,0)
    cpr.change(0,show_pathline=True,rotation_deg=61.);ready(app,cpr,0)
    data=ui.cpr_controls(0);assert data
    ineligible=[(i,p) for i,p,eligible in data[1] if not eligible]
    if not ineligible:
        pytest.fail('Legacy curved fixture must exercise a substantially off-surface control point')
    before=ui.service.annotations;count=len(ui.service._undo);view=w.viewports[0]
    i,coords=ineligible[0];start=pixel(view,*coords)
    begin(view,start);assert not ui.drag and 'original CT' in ui.notice.text()
    release(view,start);assert ui.service.annotations==before and len(ui.service._undo)==count


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_cpr_drag_updates_orthogonal_preserving_original_manual_plane(cpr_scene,app,mode):
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    w.controller.select_cell(3);cpr.show('orthogonal');ready(app,cpr,3)
    orth=w.viewports[3];target=w.controller.measurement_tools.target(3)
    row,col=(np.asarray(target.plane.shape)-1)/2
    ui.measurements.buttons['distance'].click()
    measure_drag(orth,pixel(orth,row,col-1),pixel(orth,row,col+1))
    record=w.controller.measurements.records()[0];physical=np.asarray(record.physical_points).copy()
    w.measurement_presenter.disarm();w.controller.select_cell(0);ui.edit_mode.setCurrentIndex(1)
    coords=ui.cpr_controls(0)[1][1][1];start=pixel(view,*coords);end=pixel(view,coords[0],coords[1]+2)
    before=cpr.results[3];count=len(ui.service._undo)
    begin(view,start);move(view,end);app.processEvents();assert cpr.results[3] is before
    release(view,end);ready(app,cpr,0,3)
    final=ui.service.get();assert cpr.results[3] is not before and len(ui.service._undo)==count+1
    assert w.controller.measurements.records()==(record,) and needs_review(record,final)
    np.testing.assert_array_equal(record.physical_points,physical)
    ui.undo_button.click();ready(app,cpr,0,3)
    assert ui.service.get()==path and not needs_review(record,path)
    ui.redo_button.click();ready(app,cpr,0,3)
    assert ui.service.get()==final and w.controller.measurements.records()==(record,)


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_endpoint_marker_hit_outside_image_refuses_transaction(cpr_scene,app,mode):
    w,ui,cpr,_=cpr_scene;path,view=setup_cpr(w,ui,cpr,app,mode)
    cpr.change(0,zoom=.35);app.processEvents()
    canvas=view.image_label;coords=ui.cpr_controls(0)[1][0][1]
    center=canvas.image_to_widget(*coords)
    outside=QPointF(center.x(),canvas.image_rect().top()-1)
    assert abs(outside.y()-center.y())<9 and canvas.widget_to_image(outside) is None
    position=(outside+QPointF(canvas.pos())).toPoint()
    before=ui.service.annotations;count=len(ui.service._undo)
    begin(view,position)
    assert ui.drag is None and ui.service.editing is None and 'inside' in ui.notice.text()
    move(view,pixel(view,coords[0]+2,coords[1]+1));release(view,position)
    assert ui.service.annotations==before and len(ui.service._undo)==count
