"""Actual per-cell Qt workflows and calls across the accepted owner boundaries."""
from dataclasses import replace
from threading import Event
import json
import zipfile
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint, QPointF, QEvent
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from test_import_ui import app as app, viewer as viewer
from test_vascular_tracking_ui import tracking_scene as tracking_scene, place_world, generate
from test_vascular_views_ui import ready,wait
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.vascular.models import PathSource
from piriview.measurements.roi import analytic_area,perimeter_mm
from piriview.app.vascular_segmentation import segmentation_binding


def add_mask(w,identity,kind='tube'):
    data=w.imaging.loaded_dataset(identity);g=data.mpr_geometry
    z,y,x=np.indices(data.shape)
    radius=np.where((z>=14)&(z<=16),1,4) if kind=='stenosis' else 4
    values=(((x-16)**2+(y-16)**2<=radius**2)&(z>=1)&(z<=30)).astype(np.uint8)
    if kind=='hole':values[:,16,18]=0
    if kind=='multiple':values[:,4:7,4:7]=1
    a=np.eye(4);a[:3,:3]=np.column_stack((g.column_step,g.row_step,g.slice_step));a[:3,3]=g.origin
    mask=LabelMap('seg:ui-fragment3','','Vessel',values,a,identity,(SegmentLabel(1,'Lumen',(200,80,40)),),'reviewed')
    c=w.controller;c.segmentation.commit((mask,),replace_workspace=False)
    c.segmentation.select((mask.segmentation_id,1));c.segment_tools.changed()
    return c.segmentation.get(mask.segmentation_id)


@pytest.fixture
def graph_scene(tracking_scene,app):
    w,ui,t,identity=tracking_scene;c=w.controller;data=w.imaging.loaded_dataset(identity);g=data.mpr_geometry
    mask=add_mask(w,identity)
    ui.service.new(PathSource.from_dataset(data))
    ui.service.add(g.patient_point(5,16,16));ui.service.add(g.patient_point(26,16,16))
    ui.service.finish(c.current_user);c.notify_vascular_changed();path=ui.service.get()
    for cell,kind in ((0,'straightened'),(1,'orthogonal'),(2,'stretched')):
        c.select_cell(cell);ui.cpr.show(kind);ready(app,ui.cpr,cell)
    ui.cpr.change(1,fov_mm=14);ready(app,ui.cpr,1)
    yield w,ui,ui.cpr,path,mask
    ui.cpr.diameters.reset();ui.measurements.contour.cancel()


def shown(cpr,app,cell=0):
    d=cpr.diameters;d.buttons[cell].click()
    wait(app,lambda:d.graphs[cell].profile is not None or bool(d.failed),timeout=20)
    assert d.graphs[cell].profile is not None,d.failed
    return d.graphs[cell].profile


def test_segmentation_guided_actual_preview_retry_accept_provenance_and_review(tracking_scene,app):
    w,ui,t,identity=tracking_scene;mask=add_mask(w,identity)
    g=w.imaging.loaded_dataset(identity).mpr_geometry
    t.method.setCurrentIndex(1)
    start,end=g.patient_point(5,16,16),g.patient_point(26,16,16)
    place_world(w,t,'start',start);place_world(w,t,'end',end,1)
    result=generate(t,app)
    binding=segmentation_binding(w.controller,t.session.source)
    assert binding.curve_inside(result.curve)
    t.commit();path=ui.service.get();assert path.segmentation_origin.label_id==mask.labels[0].label_id
    assert path.method=='segmentation-guided-v1'
    wait(app,lambda:'Inside linked' in ui.cpr.diameters.review_text(path))
    ui.service.move(0,g.patient_point(5,24,16));w.controller.notify_vascular_changed()
    wait(app,lambda:'Outside linked segmentation' in ui.cpr.diameters.review_text(ui.service.get()))
    w.controller.measurement_tools.undo();wait(app,lambda:'Inside linked' in ui.cpr.diameters.review_text(ui.service.get(path.path_id)))
    w.controller.segmentation.update_label((mask.segmentation_id,1),name='Renamed')
    w.controller.segment_tools.changed()
    assert ui.service.get(path.path_id).segmentation_origin.label_id==mask.labels[0].label_id


def test_tracking_mask_commit_invalidates_proposal_but_keeps_constraints(tracking_scene,app):
    w,ui,t,identity=tracking_scene;mask=add_mask(w,identity);g=w.imaging.loaded_dataset(identity).mpr_geometry
    t.method.setCurrentIndex(1);place_world(w,t,'start',g.patient_point(5,16,16));place_world(w,t,'end',g.patient_point(26,16,16),1)
    generate(t,app);old=t.session;anchors=old.request().anchors
    w.controller.segmentation.delete_segment((mask.segmentation_id,1));w.controller.segment_tools.changed()
    assert t.session is old and not old.valid and old.request().anchors==anchors
    assert not t.accept.isEnabled()


def test_default_hidden_lazy_cache_two_cells_and_display_independence(graph_scene,app,monkeypatch,tmp_path):
    w,ui,cpr,path,mask=graph_scene;d=cpr.diameters
    calls=[];compute=d.worker.compute
    def spy(*args):calls.append(args[1][1]);return compute(*args)
    monkeypatch.setattr(d.worker,'compute',spy)
    assert not calls and not d.inputs and all(not g.isVisible() for g in d.graphs.values())
    data=shown(cpr,app);assert len(calls)==1
    assert all(np.isfinite(data.area_mm2));assert data.area_mm2[0]==49
    other=shown(cpr,app,2);assert other is data and len(calls)==1
    old=cpr.results[0];old_fov=old[1].fov_mm
    d.buttons[0].click();d.buttons[0].click();app.processEvents();assert d.graphs[0].profile is data and len(calls)==1
    cpr.change(0,zoom=2,pan=(0,.1));app.processEvents();assert d.graphs[0].profile is data
    assert d.graphs[0].interval[1]-d.graphs[0].interval[0]<data.distance_mm[-1]
    assert cpr.results[0] is old and old_fov==cpr.results[0][1].fov_mm
    # Labels hidden for overlays remain valid quantitative inputs.
    w.controller.segmentation.set_label_visible(mask.segmentation_id,1,False);w.controller.segment_tools.changed()
    assert d.graphs[0].profile is data and len(calls)==1
    image=d.graphs[0].grab().toImage()
    pixels=np.frombuffer(image.constBits(),np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*4].reshape(image.height(),image.width(),4)
    assert np.count_nonzero((pixels[:,:,1]>170)&(pixels[:,:,2]<160))>20,'The actual green diameter curve must render'
    w.viewports[0].grab().save(str(tmp_path/'diameter-graph.png'))


@pytest.mark.parametrize('kind,slab',[('straightened','thin'),('stretched','thin'),('straightened','mip'),('stretched','minip'),('straightened','average'),('projected','thin')])
def test_all_cpr_modes_share_quantities_without_enabling_unsupported_overlays(graph_scene,app,kind,slab):
    w,ui,cpr,path,mask=graph_scene;data=shown(cpr,app);d=cpr.diameters
    cpr.change(0,**dict(kind=kind,slab={'mode':slab,'thickness_mm':3.}))
    ready(app,cpr,0)
    assert d.graphs[0].profile is data
    if slab!='thin' or kind=='projected':assert cpr.adapters[0].segmentation_layers(cpr.results[0])==()
    if kind=='projected':assert d.graphs[0].interval==(0.,data.distance_mm[-1])


def test_roi_conversion_actual_metrics_editability_history_and_independence(graph_scene,app):
    w,ui,cpr,path,mask=graph_scene;c=w.controller;c.select_cell(1)
    ui.measurements.contour.start()
    wait(app,lambda:bool(c.measurements.records()))
    item=c.measurements.records()[-1]
    assert item.kind=='polygon' and item.association.owner_id==path.path_id
    assert analytic_area(item)==pytest.approx(49,abs=1e-6)
    assert perimeter_mm(item)==pytest.approx(36,abs=1e-6)
    c.measurements.edit_text(item.annotation_id,'Independent','Edited ROI');assert c.measurements.get(item.annotation_id).name=='Independent'
    c.measurement_tools.undo();assert c.measurements.get(item.annotation_id).name=='Segmentation contour'
    c.measurement_tools.undo();assert not c.measurements.records()
    c.measurement_tools.redo();assert c.measurements.get(item.annotation_id)==item
    c.segmentation.delete_segment((mask.segmentation_id,1));c.segment_tools.changed()
    assert c.measurements.get(item.annotation_id)==item


def test_roi_rejects_fov_clipping_and_holes(graph_scene,app):
    w,ui,cpr,path,mask=graph_scene;c=w.controller;c.select_cell(1)
    cpr.change(1,fov_mm=4);ready(app,cpr,1)
    converter=ui.measurements.contour;converter.start()
    wait(app,lambda:converter.context is None)
    assert 'incomplete' in ui.measurements.details.text() and not c.measurements.records()
    # Keep the original identity and use the shared sparse edit transaction.
    original=c.segmentation.get(mask.segmentation_id);values=original.values.copy();values[:,16,18]=0
    indices=np.flatnonzero(values!=original.values)
    c.segmentation._record(original,replace(original,values=values),indices,'Synthetic hole',c.segmentation.selected)
    c.segment_tools.changed();cpr.change(1,fov_mm=14);ready(app,cpr,1)
    converter.start();wait(app,lambda:converter.context is None)
    assert 'interior holes' in ui.measurements.details.text() and not c.measurements.records()


def test_graph_marker_drag_and_click_use_existing_history_and_confirmation(graph_scene,app,monkeypatch):
    w,ui,cpr,path,mask=graph_scene;shown(cpr,app);d=cpr.diameters;graph=d.graphs[0]
    saved=ui.service.orthogonal();old=saved.position_mm
    ui.service.begin_edit();d.navigate(0,4);assert ui.service.orthogonal(saved.view_id).position_mm==old
    ui.service.end_edit(cancel=True)
    point=QPoint(round(graph.plot().center().x()),round(graph.y(old)))
    QTest.mousePress(graph,Qt.MouseButton.LeftButton,pos=point)
    destination=point+QPoint(0,35)
    event=QMouseEvent(QEvent.Type.MouseMove,QPointF(destination),QPointF(graph.mapToGlobal(destination)),Qt.MouseButton.NoButton,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
    from PySide6.QtWidgets import QApplication
    QApplication.sendEvent(graph,event);QTest.mouseRelease(graph,Qt.MouseButton.LeftButton,pos=destination)
    assert ui.service.orthogonal(saved.view_id).position_mm>old
    c=w.controller;c.measurement_tools.undo();assert ui.service.orthogonal(saved.view_id).position_mm==old
    ui.service.delete_orthogonal(saved.view_id);c.notify_vascular_changed()
    queries=[]
    monkeypatch.setattr(QMessageBox,'question',lambda *args:(queries.append(args),QMessageBox.StandardButton.No)[1])
    d.navigate(0,3);assert queries and not ui.service.annotations.orthogonals
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Yes)
    d.navigate(0,3);assert len(ui.service.annotations.orthogonals)==1 and ui.service.orthogonal().position_mm==3


def test_event_invalidation_hidden_graphs_preview_and_stale_delivery(graph_scene,app,monkeypatch):
    w,ui,cpr,path,mask=graph_scene;c=w.controller;d=cpr.diameters;data=shown(cpr,app)
    calls=[];compute=d.worker.compute
    monkeypatch.setattr(d.worker,'compute',lambda *args:(calls.append(1),compute(*args))[1])
    c.segment_tools.changed(preview=True);app.processEvents();assert not calls
    cpr_cache=dict(cpr.results)
    original=c.segmentation.get(mask.segmentation_id);values=original.values.copy();values[15,16,17]=0
    indices=np.flatnonzero(values!=original.values)
    c.segmentation._record(original,replace(original,values=values),indices,'Synthetic commit',c.segmentation.selected);c.segment_tools.changed()
    assert d.graphs[0].profile is None and d.graphs[0].message=='Updating…'
    wait(app,lambda:d.graphs[0].profile is not None);assert len(calls)==1
    assert all(cpr.results[k] is v for k,v in cpr_cache.items())
    d.buttons[0].click();c.segmentation.history();c.segment_tools.changed();QTest.qWait(100);app.processEvents()
    assert len(calls)==1 and not d.inputs
    d.buttons[0].click();wait(app,lambda:d.graphs[0].profile is not None)
    assert len(calls)==2 # Undo commits a new native storage revision.
    current=d.graphs[0].profile
    d.running=(777,('obsolete-case',));d.deliver(777,'result',data)
    assert d.graphs[0].profile is current


def test_project_presentation_roundtrip_excludes_profile_arrays(graph_scene,app,tmp_path):
    w,ui,cpr,path,mask=graph_scene;shown(cpr,app);c=w.controller
    destination=tmp_path/'fragment3.piriview'
    c.save_project(c.capture_project(w.project_presentation()),destination)
    with zipfile.ZipFile(destination) as archive:payload=json.loads(archive.read('manifest.json'))
    assert payload['project_format_version']==46
    assert payload['vascular_annotations']['views'][0]['show_diameter']
    assert 'diameter_mm' not in json.dumps(payload)
    document,resolver=c.read_project(destination)
    prepared=c.prepare_project(document,resolver)
    assert prepared.vascular.view(0).show_diameter
    assert prepared.segmentation.get(mask.segmentation_id).labels[0].label_id==mask.labels[0].label_id


def test_multiple_contour_regions_need_actual_user_click(graph_scene,app):
    from test_phase6_ui import pixel_position
    w,ui,cpr,path,mask=graph_scene;c=w.controller;c.select_cell(1)
    original=c.segmentation.get(mask.segmentation_id);values=original.values.copy();values[:,16,22]=1
    indices=np.flatnonzero(values!=original.values)
    c.segmentation._record(original,replace(original,values=values),indices,'Second component',c.segmentation.selected);c.segment_tools.changed()
    converter=ui.measurements.contour;converter.start();wait(app,lambda:converter.section is not None)
    assert len(converter.section.regions)==2 and not c.measurements.records()
    target=converter.context[2];g=w.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    row,col,_=target.plane.geometry.pixel_coordinates(g.patient_point(15.5,16,22))
    QTest.mouseClick(w.viewports[1],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[1],row,col))
    assert len(c.measurements.records())==1
    assert analytic_area(c.measurements.records()[0])==pytest.approx(1,abs=1e-6)


def test_running_profile_cancel_and_case_departure_reject_late_worker(graph_scene,app,monkeypatch):
    from piriview.vascular.models import VascularAnnotations
    from piriview.vascular.segmentation_geometry import DiameterProfile
    w,ui,cpr,path,mask=graph_scene;c=w.controller;d=cpr.diameters
    entered=Event();cancelled=Event();release=Event()
    def delayed(binding,request,cancel,progress):
        entered.set()
        while not release.is_set():
            if cancel.wait(.005):cancelled.set();break
        return DiameterProfile(request[1],(0.,1.),(999.,999.),(999.,999.),('', ''),0.)
    monkeypatch.setattr(d.worker,'compute',delayed)
    d.buttons[0].click();wait(app,entered.is_set)
    original=c.segmentation.get(mask.segmentation_id);values=original.values.copy();values[15,16,17]=0
    indices=np.flatnonzero(values!=original.values)
    c.segmentation._record(original,replace(original,values=values),indices,'Committed change',c.segmentation.selected);c.segment_tools.changed()
    wait(app,cancelled.is_set)
    ui.service.restore(VascularAnnotations());c.notify_vascular_changed();release.set()
    wait(app,lambda:d.worker.current is None)
    assert not d.cache and not d.inputs and all(g.profile is None for g in d.graphs.values())
    assert not ui.service.annotations.paths


def test_graph_stays_upright_under_rotation_fit_and_cell_resize(graph_scene,app):
    w,ui,cpr,path,mask=graph_scene;c=w.controller;data=shown(cpr,app);d=cpr.diameters;graph=d.graphs[0]
    def heading():
        image=graph.grab().toImage()
        return image.copy(0,0,image.width(),round(24*image.devicePixelRatio()))
    header=heading()
    marker=ui.service.orthogonal();position=marker.position_mm
    c.change_view(0,'rotate',90);app.processEvents()
    assert heading()==header # Exclude physical distance ticks, which change with the visible interval.
    assert ui.service.orthogonal(marker.view_id).position_mm==position and graph.profile is data
    cpr.change(0,zoom=3,pan=(0,.2));app.processEvents()
    c.select_cell(0);w.view_controls.fit.click();app.processEvents()
    assert graph.interval==(0.,data.distance_mm[-1])
    cpr.change(0,fov_mm=8);ready(app,cpr,0);assert graph.profile is data
    w.resize(w.width()+120,w.height()+60);app.processEvents()
    assert graph.profile is data and graph.isVisible() and graph.plot().height()>0
