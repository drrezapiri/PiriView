"""Real Ctrl gestures across CT/CPR, frozen reconstruction and saved annotations."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog
from test_vascular_deformation_ui import (scene as scene, cpr_scene as cpr_scene,
    base_scene as base_scene,base_cpr_scene as base_cpr_scene,
    app as app, viewer as viewer, begin, move, release, image_bytes)  # noqa: F401
from test_vascular_ui import pixel
from test_vascular_views_ui import ready
from test_measurement_ui import drag as measure_drag
from test_vascular_adaptive_refinement import assert_same_shape
from piriview.app.vascular import path_plane
from piriview.vascular.interpolation import INTERPOLATING_METHOD
from piriview.vascular.point_navigation import control_point_arcs_mm
from piriview.vascular.refinement import at_arc, curve_arcs
from piriview.vascular.measurements import path_length, needs_review


def native_path(w,ui,cell):
    w.controller.select_cell(cell);plane=path_plane(w.controller,cell)
    ui.service.new(plane.source)
    for r,c in ((3,3),(10,15),(20,9),(22,20)):ui.service.add(plane.point(r,c))
    ui.service.finish();ui.service.smooth();ui.changed();ui.edit_button.setChecked(True)
    ui.service.mark_saved()
    return ui.service.get(),plane,w.viewports[cell]


@pytest.mark.parametrize('cell',[0,1,2])
@pytest.mark.parametrize('flexible',[False,True])
@pytest.mark.parametrize('curve_location',[False,True])
def test_actual_ct_refinement_preview_cancel_atomic_history_and_selection(scene,app,cell,flexible,curve_location):
    w,ui,_=scene;old,plane,view=native_path(w,ui,cell)
    ui.edit_mode.setCurrentIndex(int(flexible));ui.radius_mode.setCurrentIndex(1);ui.radius_entry.setValue(8.)
    if curve_location:
        arcs=control_point_arcs_mm(old);world=at_arc(old.curve,curve_arcs(old.curve),(arcs[0]+arcs[1])/2)
    else:world=old.points[1]
    r,c=plane.pixel(world);start=pixel(view,r,c);end=pixel(view,r+1.5,c+.5)
    before=ui.service.annotations;count=len(ui.service._undo)
    begin(view,start);assert ui.drag is not None,ui.notice.text()
    edit=ui.deformation;baseline=ui.service.get()
    assert len(baseline.points)>len(old.points) and len(baseline.points)<=len(old.points)+9
    assert_same_shape(old.curve,baseline.curve)
    assert baseline.smoothing_method==old.smoothing_method
    assert ui.service.selected_point==edit.index
    labels=ui.point_labels(cell)
    assert any(index==edit.index and chosen for index,_,_,chosen in labels)
    move(view,end);app.processEvents();changed=ui.service.get()
    assert changed!=baseline and len(ui.service._undo)==count
    delta=np.asarray(changed.points[edit.index])-baseline.points[edit.index]
    np.testing.assert_allclose(np.asarray(changed.points)-baseline.points,np.asarray(edit.weights)[:,None]*delta,atol=1e-10)
    QTest.keyClick(view,Qt.Key.Key_Escape)
    assert ui.service.annotations==before and not ui.service.dirty and len(ui.service._undo)==count
    begin(view,start);move(view,end);release(view,end);app.processEvents()
    final=ui.service.annotations;selected=ui.service.selected_point
    assert final!=before and len(ui.service._undo)==count+1
    assert ui.points.count()==len(ui.service.get().points) and ui.points.currentRow()==selected
    ui.undo_button.click();assert ui.service.annotations==before and not ui.service.dirty
    ui.redo_button.click();assert ui.service.annotations==final


@pytest.mark.parametrize('curve_location',[False,True])
def test_stationary_and_returned_ct_gestures_do_not_persist_support_or_consume_redo(scene,app,curve_location):
    w,ui,_=scene;old,plane,view=native_path(w,ui,0)
    ui.service.move(2,plane.point(20,10));ui.service.undo();ui.service.select(old.path_id);ui.changed()
    assert ui.service.can_redo
    history_count=len(ui.service._undo)
    if curve_location:
        arcs=control_point_arcs_mm(old);world=at_arc(old.curve,curve_arcs(old.curve),(arcs[0]+arcs[1])/2)
    else:world=old.points[1]
    r,c=plane.pixel(world);start=pixel(view,r,c);end=pixel(view,r+1,c+1)
    for return_to_start in (False,True):
        begin(view,start);assert ui.drag
        if return_to_start:move(view,end);move(view,start)
        release(view,start);app.processEvents()
        assert ui.service.get()==old and ui.service.get().smooth_support is None
        assert not ui.service.dirty and ui.service.can_redo and len(ui.service._undo)==history_count
        assert ui.service.selected_point==(None if curve_location else 1)


def test_ct_curve_overlap_refuses_and_explicit_ordered_insertion_keeps_priority(scene,app):
    w,ui,_=scene;old,plane,view=native_path(w,ui,0)
    points=tuple(plane.point(r,c) for r,c in ((4,4),(20,20),(4,20),(20,4)))
    ui.service.update(points=points);ui.changed();ui.service.mark_saved()
    before=ui.service.annotations;count=len(ui.service._undo)
    start=pixel(view,12,12);begin(view,start)
    assert not ui.drag and 'ambiguous' in ui.notice.text()
    release(view,start);assert ui.service.annotations==before and len(ui.service._undo)==count
    # Explicit Insert After retains its meaning even when the click hits a curve.
    ui.service.select_point(0);ui.refresh();ui.insert_button.setChecked(True)
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,pixel(view,8,8))
    assert len(ui.service.get().points)==5 and ui.service.selected_point==1 and not ui.drag


def test_close_refined_handle_hit_prefers_nearest_and_preserves_selected_rounding(scene,app):
    from PySide6.QtCore import QPointF
    w,ui,_=scene;old,plane,view=native_path(w,ui,0)
    # Two controls within one hit halo simulate close radius caps at low zoom.
    r,c=plane.pixel(old.points[1]);point=plane.point(r,c-.03)
    ui.service.insert(0,point);ui.changed()
    center=view.image_label.image_to_widget(r,c)
    ui.service.selected_point=None
    assert ui.hit_point(view,center)==2
    ui.service.select_point(2)
    near=view.image_label.image_to_widget(r,c-.03)
    assert ui.hit_point(view,QPointF(near))==2


def sparse_cpr(w,ui,cpr,app,mode,method=INTERPOLATING_METHOD):
    old=ui.service.get();g=w.imaging.loaded_dataset(old.source.image_id).mpr_geometry
    points=tuple(g.patient_point(z,10,10) for z in (2,12,22))
    ui.service.put(replace(old,points=points,smooth=True,smoothing_method=method));ui.changed()
    w.controller.select_cell(0);cpr.show(mode);ready(app,cpr,0)
    cpr.change(0,show_pathline=True,fov_mm=12.,rotation_deg=27.);ready(app,cpr,0)
    ui.service.mark_saved();app.processEvents()
    return ui.service.get(),w.viewports[0]


@pytest.mark.parametrize('mode',['straightened','stretched'])
@pytest.mark.parametrize('flexible',[False,True])
@pytest.mark.parametrize('curve_location',[False,True])
def test_cpr_refinement_mapping_pixels_workers_release_and_atomic_undo(cpr_scene,app,monkeypatch,mode,flexible,curve_location):
    w,ui,cpr,_=cpr_scene;old,view=sparse_cpr(w,ui,cpr,app,mode)
    ui.edit_mode.setCurrentIndex(int(flexible));ui.radius_mode.setCurrentIndex(1);ui.radius_entry.setValue(12.)
    surface,controls=ui.cpr_controls(0)
    if curve_location:
        arc=float((control_point_arcs_mm(old)[1]+control_point_arcs_mm(old)[2])/2)
        world=at_arc(old.curve,curve_arcs(old.curve),arc)
        coords=surface.pixel(surface.inverse(world,arc))
    else:coords=controls[1][1]
    start=pixel(view,*coords);end=pixel(view,coords[0]+1.,coords[1]+1.5)
    pixels=image_bytes(view.image_label.pixmap());result=cpr.results[0]
    calls=[];original=cpr.worker.submit
    monkeypatch.setattr(cpr.worker,'submit',lambda requests:(calls.append(requests),original(requests))[-1])
    definition=ui.service.view(0);count=len(ui.service._undo)
    begin(view,start);assert ui.drag is not None,ui.notice.text()
    edit=ui.deformation;baseline=ui.service.get()
    assert len(baseline.points)>len(old.points)
    assert_same_shape(old.curve,baseline.curve)
    move(view,end);app.processEvents();QTest.qWait(80);app.processEvents()
    changed=ui.service.get();assert changed!=baseline and cpr.results[0] is result
    assert not calls and len(ui.service._undo)==count
    np.testing.assert_array_equal(image_bytes(view.image_label.pixmap()),pixels)
    # Screen rounding is handled by the same real canvas coordinates as the event.
    from PySide6.QtCore import QPointF
    current_pixel=view.image_label.widget_to_image(QPointF(end)-QPointF(view.image_label.pos()))
    delta=surface.displacement(baseline.points[edit.index],ui.drag_chart,ui.drag[3],current_pixel)
    np.testing.assert_allclose(changed.points[edit.index],np.asarray(baseline.points[edit.index])+delta,atol=1e-9)
    release(view,end);ready(app,cpr,0)
    assert cpr.results[0] is not result and calls and len(ui.service._undo)==count+1
    assert ui.service.view(0)==definition and ui.service.selected_point==edit.index
    final=ui.service.get();assert path_length(final)>path_length(old)
    ui.undo_button.click();ready(app,cpr,0);assert ui.service.get()==old and not ui.service.dirty
    ui.redo_button.click();ready(app,cpr,0);assert ui.service.get()==final


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_refined_cpr_measurements_cancel_persistence_repeated_edits_and_visibility(cpr_scene,app,tmp_path,monkeypatch,mode):
    w,ui,cpr,_=cpr_scene;old,view=sparse_cpr(w,ui,cpr,app,mode,method='chaikin-v1')
    ui.measurements.buttons['distance'].click()
    coords=ui.cpr_controls(0)[1][1][1]
    measure_drag(view,pixel(view,coords[0]-1,coords[1]-1),pixel(view,coords[0]+1,coords[1]+1))
    w.measurement_presenter.disarm()
    record=w.controller.measurements.records()[0];world=record.physical_points.copy();length=record.length_mm
    ui.service.mark_saved();before=ui.service.annotations;count=len(ui.service._undo)
    start=pixel(view,*coords);end=pixel(view,coords[0],coords[1]+1.)
    begin(view,start);assert ui.drag;move(view,end);QTest.keyClick(view,Qt.Key.Key_Escape)
    assert ui.service.annotations==before and len(ui.service._undo)==count and not ui.service.dirty
    begin(view,start);release(view,start);assert ui.service.annotations==before and not ui.service.dirty
    begin(view,start);move(view,end);release(view,end);ready(app,cpr,0)
    final=ui.service.get();selected=ui.service.selected_point
    assert final.smoothing_method=='chaikin-v1' and needs_review(record,final)
    assert w.controller.measurements.records()==(record,) and record.length_mm==length
    np.testing.assert_array_equal(record.physical_points,world)
    assert ui.measurements.list.item(0).text()==f'Path length · {path_length(final):.2f} mm'
    # Repeated modest edits of the same point reuse the same handles/support.
    for _ in range(3):
        _,controls=ui.cpr_controls(0);coords=controls[selected][1]
        begin(view,pixel(view,*coords));assert ui.drag
        assert len(ui.service.get().points)==len(final.points)
        move(view,pixel(view,coords[0],coords[1]+.2));release(view,pixel(view,coords[0],coords[1]+.2));ready(app,cpr,0)
    final=ui.service.get()
    dest=tmp_path/'refined.piriview';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(dest),''))
    assert w.project_actions.save();saved=ui.service.annotations
    doc,resolver=w.controller.read_project(dest);assert doc.project_format_version==46
    prepared=w.controller.prepare_project(doc,resolver)
    w.controller.commit_project(prepared,dest,w.controller.project_stamp(),_reviewed=True);app.processEvents()
    assert ui.service.annotations==saved and not ui.service.dirty
    assert ui.service.get(final.path_id).curve==final.curve and w.controller.measurements.records()==(record,)
    ready(app,cpr,0)
    cpr.change(0,show_pathline=False);assert not ui.cpr_controls(0)
    begin(view,start);release(view,start);assert not ui.drag and ui.service.get(final.path_id)==final
    ui.service.select(final.path_id);w.controller.select_cell(0);ui.changed()
    cpr.change(0,show_pathline=True);cpr.show('projected');ready(app,cpr,0)
    assert ui.service.view(0).kind=='projected' and not ui.cpr_controls(0)


def test_refinement_rebuilds_orthogonal_once_and_preserves_saved_manual_plane(cpr_scene,app):
    w,ui,cpr,_=cpr_scene;old,view=sparse_cpr(w,ui,cpr,app,'straightened')
    w.controller.select_cell(3);cpr.show('orthogonal');ready(app,cpr,3)
    target=w.controller.measurement_tools.target(3);r,c=(np.asarray(target.plane.shape)-1)/2
    ui.measurements.buttons['distance'].click()
    measure_drag(w.viewports[3],pixel(w.viewports[3],r,c-1),pixel(w.viewports[3],r,c+1))
    w.measurement_presenter.disarm();record=w.controller.measurements.records()[0]
    physical=np.asarray(record.physical_points).copy();plane=record.plane
    w.controller.select_cell(0);ui.service.mark_saved()
    before=cpr.results[3];coords=ui.cpr_controls(0)[1][1][1]
    start=pixel(view,*coords);end=pixel(view,coords[0],coords[1]+1)
    begin(view,start);move(view,end);app.processEvents();assert cpr.results[3] is before
    release(view,end);ready(app,cpr,0,3)
    assert cpr.results[3] is not before and needs_review(record,ui.service.get())
    assert w.controller.measurements.records()==(record,) and record.plane==plane
    np.testing.assert_array_equal(record.physical_points,physical)
    ui.undo_button.click();ready(app,cpr,0,3)
    assert ui.service.get()==old and not needs_review(record,old)


def test_refined_geometry_uses_existing_batch_checkpoint_boundary(viewer,app,tmp_path,monkeypatch):
    from test_batch_ui import populate_batch
    from test_viewer_workspaces import choose
    from PySide6.QtWidgets import QMessageBox
    from piriview.ui.vascular.presenter import VascularPresenter
    from piriview.vascular.deformation import Deformation
    cases=populate_batch(viewer,tmp_path);actions=viewer.batch_actions
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    choose(viewer,'vascular');app.processEvents()
    ui=viewer.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    try:
        plane=path_plane(viewer.controller,0);ui.service.new(plane.source)
        for r,c in ((.5,.5),(1.5,1.),(2.5,2.)):ui.service.add(plane.point(r,c))
        ui.service.finish();ui.service.smooth();old=ui.service.get()
        edit=Deformation.begin(old,1,refine=True);ui.service.begin_edit()
        ui.service.preview_deformation(edit,(.05,0,0));ui.service.end_edit();ui.changed()
        final=ui.service.annotations;assert final.paths[0].smooth_support
        assert actions.batch.content_dirty()
        viewer.project_actions.save_action.trigger()
        assert not ui.service.dirty and not actions.batch.content_dirty()
        assert actions.move(1) and not ui.service.annotations.paths
        assert actions.move(-1) and ui.service.annotations==final
        assert ui.service.annotations.paths[0].curve==final.paths[0].curve
        assert actions.end()
    finally:viewer.controller.vascular.restore()
