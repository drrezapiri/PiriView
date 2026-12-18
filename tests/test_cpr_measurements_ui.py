"""Shared gestures, rendered pixels, toggle state and saved-surface restoration."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_vascular_views_ui import cpr_scene as cpr_scene,app as app,viewer as viewer,ready,show,wheel
from test_measurement_ui import pixel_position,drag
from test_fusion_ui import move
from test_vascular_measurement_feedback_ui import ink,ink_at,hover
from test_viewer_workspaces import choose
from piriview.measurements.roi import analytic_area,perimeter_mm
from piriview.vascular.measurements import needs_review
from piriview.vascular.slab import SlabSettings


def setup(w,ui,cpr,app,mode):
    w.controller.select_cell(0);cpr.show(mode);ready(app,cpr,0)
    cpr.change(0,fov_mm=8.);ready(app,cpr,0)
    ui.measurements.section.toggle.setChecked(True);app.processEvents()
    target=w.controller.measurement_tools.target(0);r=(target.plane.shape[0]-1)*.5;c=(target.plane.shape[1]-1)*.5
    return w.viewports[0],r,c


@pytest.mark.parametrize('mode',['straightened','stretched'])
@pytest.mark.parametrize('kind',['distance','polygon','freehand'])
def test_shared_live_preview_completion_metrics_edit_history(cpr_scene,app,mode,kind):
    w,ui,cpr,path=cpr_scene;view,r,c=setup(w,ui,cpr,app,mode);panel=ui.measurements
    panel.buttons[kind].click();assert panel.buttons[kind].isChecked()
    points=((r-2,c-1),(r-2,c+1),(r+2,c+1),(r+2,c-1))
    if kind in ('distance','freehand'):
        QTest.mousePress(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*points[0]))
        move(view,pixel_position(view,*points[1]));move(view,pixel_position(view,*points[2]))
    else:
        for point in points[:2]:QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point))
        hover(view,pixel_position(view,*points[2]))
    assert w.controller.measurements.draft and not w.controller.measurements.records()
    overlays=view.image_label.measurement_overlays;assert overlays and overlays[-1].draft
    ink_at(view.image_label,ink(view.image_label),overlays[-1].start)
    before=ui.service.view(0).rotation_deg;wheel(view,1)
    assert ui.service.view(0).rotation_deg==before and w.controller.measurements.draft
    if kind=='polygon':
        for point in points[2:]:QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*point))
        QTest.keyClick(view,Qt.Key.Key_Return)
    else:
        if kind=='freehand':move(view,pixel_position(view,*points[3]));move(view,pixel_position(view,*points[0]))
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,*(points[2] if kind=='distance' else points[0])))
    records=w.controller.measurements.records();assert len(records)==1
    item=records[0];assert item.surface.representation==mode and item.association.owner_id==path.path_id
    assert panel.buttons[kind].isChecked() and w.measurement_presenter.mode==kind
    assert 'CPR line length' in panel.details.text() if kind=='distance' else 'CPR surface area' in panel.details.text()
    ink(view.image_label)
    original=item.length_mm if kind=='distance' else (analytic_area(item),perimeter_mm(item))
    cached=cpr.results[0];w.controller.measurement_tools.select(0,item.annotation_id)
    assert cpr.results[0] is cached  # Overlay selection never resamples intensities.
    w.controller.change_view(0,'zoom',steps=1);w.controller.change_view(0,'pan',x=.03,y=.02)
    cpr.change(0,fov_mm=10.);ready(app,cpr,0);ink(view.image_label)
    assert (item.length_mm if kind=='distance' else (analytic_area(item),perimeter_mm(item)))==original
    if kind=='distance':cpr.change(0,slab=SlabSettings('thin',8.,'average'))
    panel.edit.click();ready(app,cpr,0);app.processEvents()
    if kind=='distance':assert ui.service.view(0).slab==SlabSettings('thin',8.,'average')
    p=item.plane.geometry.pixel_coordinates(item.points[-1])[:2]
    drag(view,pixel_position(view,*p),pixel_position(view,p[0]+.6,p[1]))
    edited=w.controller.measurements.get(item.annotation_id)
    assert edited.annotation_id==item.annotation_id and edited.points!=item.points
    panel.undo.click();assert w.controller.measurements.get(item.annotation_id)==item
    panel.redo.click();assert w.controller.measurements.get(item.annotation_id)==edited


@pytest.mark.parametrize('kind',['distance','polygon','freehand','magnetic','smart'])
def test_toggle_click_switch_escape_and_workspace_exit(cpr_scene,app,kind):
    w,ui,cpr,path=cpr_scene;view,r,c=setup(w,ui,cpr,app,'orthogonal');panel=ui.measurements
    w.controller.measurements.mark_saved();ui.service.mark_saved();before=(w.controller.measurements.records(),ui.service.annotations)
    panel.buttons[kind].click();assert w.measurement_presenter.mode==kind and panel.buttons[kind].isChecked()
    panel.buttons[kind].click();assert w.measurement_presenter.mode=='none' and not panel.buttons[kind].isChecked()
    panel.buttons['polygon'].click();QTest.mouseClick(view,Qt.MouseButton.LeftButton,pos=pixel_position(view,r,c))
    assert w.controller.measurements.draft
    panel.buttons['freehand'].click();assert not w.controller.measurements.draft
    assert w.measurement_presenter.mode=='freehand' and not panel.buttons['polygon'].isChecked()
    QTest.keyClick(view,Qt.Key.Key_Escape);app.processEvents()
    assert w.measurement_presenter.mode=='none' and not any(b.isChecked() for b in panel.buttons.values())
    panel.buttons[kind].click();choose(w,'standard');app.processEvents()
    assert w.measurement_presenter.mode=='none'
    assert (w.controller.measurements.records(),ui.service.annotations)==before and not ui.service.dirty


def test_case_replacement_exits_tool_after_shared_presentation_restore(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;setup(w,ui,cpr,app,'orthogonal')
    panel=ui.measurements;panel.buttons['polygon'].click()
    w.controller.notify_project_loaded(w.project_presentation());app.processEvents()
    assert w.measurement_presenter.mode=='none' and not w.controller.measurements.draft


def test_compatibility_nominal_slab_review_and_original_surface(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;view,r,c=setup(w,ui,cpr,app,'straightened');panel=ui.measurements
    cpr.change(0,slab=SlabSettings('mip',4.));ready(app,cpr,0)
    panel.buttons['distance'].click();drag(view,pixel_position(view,r-2,c),pixel_position(view,r+2,c))
    item=w.controller.measurements.records()[0];original=item.physical_points.copy();result=item.length_mm
    assert item.surface.slab_mode=='mip' and 'nominal center surface' in panel.details.text()
    assert not panel.buttons['magnetic'].isEnabled() and not panel.buttons['smart'].isEnabled()
    cpr.change(0,rotation_deg=47.);ready(app,cpr,0)
    assert not view.image_label.measurement_overlays and 'Needs review' in panel.details.text()
    panel.recall(item);ready(app,cpr,0)
    assert ui.service.view(0).rotation_deg==item.surface.rotation_deg and view.image_label.measurement_overlays
    cpr.mode.setCurrentIndex(cpr.mode.findData('projected'));ready(app,cpr,0)
    assert ui.service.view(0).recalled_measurement_id is None and not view.image_label.measurement_overlays
    cpr.mode.setCurrentIndex(cpr.mode.findData('straightened'));ready(app,cpr,0)
    panel.recall(item);ready(app,cpr,0)
    ui.service.move(1,tuple(np.asarray(path.points[1])+(.5,0.,0.)));ui.changed();ready(app,cpr,0)
    assert needs_review(item,ui.service.get()) and not cpr.markers(0)
    np.testing.assert_array_equal(w.controller.measurements.get(item.annotation_id).physical_points,original)
    assert item.length_mm==result and 'original CPR surface' in view.plane_label.text()
    cpr.restore();app.processEvents();panel.recall(item)
    assert panel.pending_recall==item.annotation_id and not ui.service.annotations.views
    panel.show_measurement.click();ready(app,cpr,0)
    assert ui.service.view(0).recalled_measurement_id==item.annotation_id
    assert w.controller.measurement_tools.target(0).surface.compatible(item.surface)
    panel.current_plane.click();ready(app,cpr,0)
    w.controller.select_cell(0);cpr.show('projected');ready(app,cpr,0)
    assert w.controller.measurement_tools.target(0) is None
    assert all(not b.isEnabled() for b in panel.buttons.values())


def test_surface_project_roundtrip_and_dependency_delete_undo(cpr_scene,app,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QFileDialog,QMessageBox
    from piriview.ui.main_window import MainWindow
    from piriview.ui.vascular.presenter import VascularPresenter
    from piriview.project import ProjectSerializer
    from test_project import rewrite_archive
    w,ui,cpr,path=cpr_scene;view,r,c=setup(w,ui,cpr,app,'stretched');panel=ui.measurements
    panel.buttons['distance'].click();drag(view,pixel_position(view,r-2,c),pixel_position(view,r+2,c))
    item=w.controller.measurements.records()[0];panel.recall(item);ready(app,cpr,0)
    panel.list.item(1).setCheckState(Qt.CheckState.Unchecked)
    item=w.controller.measurements.records()[0];expected=(ui.service.annotations,w.controller.measurements.records())
    dest=tmp_path/'surface.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(dest),''));assert w.project_actions.save()
    fresh=MainWindow();fresh.show()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *a:(str(dest),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *a:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();choose(fresh,'vascular');app.processEvents()
        restored=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,restored.cpr,0)
        assert (restored.service.annotations,fresh.controller.measurements.records())==expected
        assert not fresh.viewports[0].image_label.measurement_overlays
        assert fresh.controller.measurement_tools.target(0).surface.compatible(item.surface)
        restored.service.select(path.path_id);restored.refresh()
        fresh.controller.measurements.select(item.annotation_id);restored.measurements.refresh()
        restored.measurements.list.item(1).setCheckState(Qt.CheckState.Checked)
        assert fresh.viewports[0].image_label.measurement_overlays
        before=(restored.service.annotations,fresh.controller.measurements.records())
        restored.measurements.delete.click()
        assert not fresh.controller.measurements.records() and restored.service.annotations.paths
        fresh.controller.measurement_tools.undo()
        assert (restored.service.annotations,fresh.controller.measurements.records())==before
        monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.StandardButton.Yes)
        restored.delete();assert not fresh.controller.measurements.records() and not restored.service.annotations.views
        fresh.controller.measurement_tools.undo()
        assert (restored.service.annotations,fresh.controller.measurements.records())==before
    finally:
        fresh.controller.vascular.restore();fresh.controller.measurements.restore(());fresh.controller.notify_vascular_changed()
        fresh.close();fresh.deleteLater();app.processEvents()
    # VASC-09 migration does not invent surface measurements or change thin views.
    legacy=tmp_path/'legacy.piriview';legacy.write_bytes(dest.read_bytes())
    def old(payload):
        payload.update(project_format_version=40,measurements=[])
        payload.pop('workspace_state')
        payload['vascular_annotations']['schema_version']=7
        for v in payload['vascular_annotations']['views']:v['recalled_measurement_id']=None
    rewrite_archive(legacy,old)
    document=ProjectSerializer.load(legacy)
    assert document.project_format_version==46 and not document.measurements
    assert document.vascular_annotations.paths==ui.service.annotations.paths
