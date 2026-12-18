"""Real window wheel routing and coordinated numbered-point/saved-view navigation."""
from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from PySide6.QtCore import QPoint,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog,QMessageBox
from test_vascular_views_ui import cpr_scene as cpr_scene,app as app,viewer as viewer,ready,wait,show
from test_vascular_ui_refinement import settle,scroll
from piriview.vascular.point_navigation import control_point_arc_mm
from piriview.vascular.slab import SlabSettings


def native_wheel(w,widget,delta,pos=None):
    # QTest's QWindow wheel injector consumes native pixels (QWidget input
    # helpers handle this conversion internally); do not miss the palette at DPI.
    local=widget.mapTo(w,pos if pos is not None else widget.rect().center())
    page=w.tool_palettes.pages['workspace']
    point=widget.mapTo(page.viewport(),pos if pos is not None else widget.rect().center())
    assert page.viewport().rect().contains(point), 'Wheel target must actually be visible'
    QTest.wheelEvent(w.windowHandle(),local*w.devicePixelRatioF(),QPoint(0,delta))


@pytest.mark.parametrize('width',[250,420])
def test_cpr_palette_native_wheel_controls_and_resizing(cpr_scene,app,width):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    cpr.change(0,slab=SlabSettings('mip',8));ready(app,cpr,0)
    page=w.tool_palettes.pages['workspace'];bar=page.verticalScrollBar()
    preferences=w.controller.preferences.current
    try:
        for theme in ('light','dark'):
            w.controller.set_user_preferences(replace(preferences,theme=theme))
            for size in (width,300,width):
                w.tool_palettes.setFixedWidth(size);w.resize(1100,480)
                ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True);cpr.rotation_section.toggle.setChecked(True)
                slab=cpr.slab_controls;slab.advanced.toggle.setChecked(True);settle(app)
                assert bar.maximum()>0
                saved=ui.service.annotations;key=cpr.wanted[0];cached=cpr.results[0]
                for widget in (cpr.cpr_section.body,cpr.fov_label,cpr.buttons['straightened'],cpr.mode,
                               slab.mode,slab.slider,slab.readout,slab.auto,slab.exact,
                               slab.exact.lineEdit(),cpr.angle_slider,cpr.angle_entry):
                    page.ensureWidgetVisible(widget);settle(app)
                    before=bar.value();delta=120 if before>bar.maximum()/2 else -120
                    native_wheel(w,widget,delta);settle(app)
                    assert bar.value()!=before,(type(widget).__name__,size,theme)
                    assert ui.service.annotations==saved and cpr.wanted[0]==key and cpr.results[0] is cached
                controls=cpr.mode.parentWidget()
                # Target the row's stretch beside Restore, not the far border
                # which native Windows frame/scroll metrics may clip by a pixel.
                restore=cpr.buttons['restore']
                blank=QPoint(restore.geometry().right()+max(1,controls.layout().spacing()),restore.geometry().center().y())
                assert controls.childAt(blank) is None
                content_point=controls.mapTo(page.widget(),blank)
                page.ensureVisible(content_point.x(),content_point.y(),10,10);settle(app)
                before=bar.value();delta=120 if before>bar.maximum()/2 else -120
                native_wheel(w,controls,delta,blank);settle(app)
                assert bar.value()!=before
                # Keyboard input still edits; a wheel during a live drag does not.
                page.ensureWidgetVisible(slab.slider);settle(app)
                slab.slider.setSliderDown(True);before=bar.value();scroll(slab.slider,1)
                assert bar.value()==before and ui.service.annotations==saved
                slab.slider.setSliderDown(False)
                slab.exact.setFocus();QTest.keyClick(slab.exact,Qt.Key.Key_Up)
                assert ui.service.view(0).slab.thickness_mm==pytest.approx(8.1)
                slab.exact.setValue(8);ready(app,cpr,0)
                # Deliberately open a combo: native popup owns its wheel.
                page.ensureWidgetVisible(cpr.mode);settle(app);cpr.mode.showPopup();settle(app)
                before=bar.value();scroll(cpr.mode.view().viewport(),-1)
                assert bar.value()==before;cpr.mode.hidePopup()
                cpr.cpr_section.toggle.setChecked(False);settle(app)
                collapsed=bar.maximum();cpr.cpr_section.toggle.setChecked(True);settle(app)
                assert bar.maximum()>collapsed
        w.tool_palettes.select('segment');w.tool_palettes.select('workspace');settle(app)
        assert not any(s.toggle.isChecked() for s in ui.accordion.sections)
    finally:w.controller.set_user_preferences(preferences)


def test_fine_wheel_deltas_accumulate_without_changing_cpr_values(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    w.tool_palettes.setFixedWidth(250);w.resize(1100,480)
    ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True);cpr.rotation_section.toggle.setChecked(True);settle(app)
    page=w.tool_palettes.pages['workspace'];page.ensureWidgetVisible(cpr.angle_entry);settle(app)
    bar=page.verticalScrollBar();before=bar.value();saved=ui.service.annotations
    for _ in range(12):native_wheel(w,cpr.angle_entry,1)
    assert bar.value()<before and ui.service.annotations==saved
    # Trackpads can supply physical pixels with no angular wheel component.
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QPointF
    before=bar.value();widget=cpr.angle_entry
    QApplication.sendEvent(widget,QWheelEvent(QPointF(3,3),QPointF(widget.mapToGlobal(QPoint(3,3))),
        QPoint(0,8),QPoint(),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False))
    assert bar.value()<before and ui.service.annotations==saved


@pytest.mark.parametrize('kind',['straightened','stretched','projected','orthogonal'])
@pytest.mark.parametrize('displayed',[False,True])
def test_point_selection_moves_only_selected_saved_view_and_overlays(cpr_scene,app,kind,displayed):
    w,ui,cpr,path=cpr_scene;s=ui.service
    w.controller.select_cell(0);cpr.show(kind);ready(app,cpr,0)
    active=s.orthogonal() if kind=='orthogonal' else s.new_orthogonal(position_mm=0)
    active=replace(active,position_mm=0,name='Active target',marker_color='#123abc',fov_mm=12,center=77,width=333)
    s.put_orthogonal(active)
    if displayed and kind!='orthogonal':s.assign_view(active.for_cell(1))
    # A second linked CPR and a second independently saved marker.
    other=s.new_orthogonal(position_mm=2);s.select_orthogonal(active.view_id)
    s.assign_view(replace(s.view(0),slab=SlabSettings('mip',8),fov_mm=14) if kind!='orthogonal' else s.view(0))
    w.controller.select_cell(2);cpr.show('straightened');ready(app,cpr,*[v.cell_id for v in s.annotations.views])
    w.controller.select_cell(0);s.mark_saved();before=s.annotations;count=len(s._undo)
    cells=w.navigation.workspace_snapshot()['cells'];adapters=dict(cpr.adapters);cached=dict(cpr.results);keys=dict(cpr.wanted)
    ui.selected_point(2);position=control_point_arc_mm(path,2)
    assert s.orthogonal(active.view_id)==replace(active,position_mm=position)
    assert s.orthogonal(other.view_id)==other and s.selected_orthogonal_id==active.view_id
    assert s.get().points==path.points and s.dirty and len(s._undo)==count+1
    assert w.controller.active_cell_id()==0 and w.navigation.workspace_snapshot()['cells']==cells
    assert cpr.adapters==adapters and ui.notice.isHidden()
    for cell,v in enumerate([s.view(i) for i in range(4)]):
        if v is None:continue
        if v.kind!='orthogonal':
            assert v==next(x for x in before.views if x.cell_id==cell)
            assert cpr.results[cell] is cached[cell] and cpr.wanted[cell]==keys[cell]
            markers={o.view_id:(p,d) for p,d,o in cpr.markers(cell)}
            expected=cpr.marker_pixel(cell,position)
            assert (active.view_id in markers)==(expected is not None)
            if expected is not None:assert markers[active.view_id][1]==position
    changed=[cell for cell in keys if cpr.wanted[cell]!=keys[cell]]
    assert changed==([0] if kind=='orthogonal' else [1] if displayed else [])
    if changed:
        assert 'Updating' in w.viewports[changed[0]].plane_label.text() or 'Updating' in w.viewports[changed[0]].info_label.text()
        ready(app,cpr,*changed)
    ui.selected_point(2);assert len(s._undo)==count+1  # Re-click is a true no-op.
    unchanged=s.annotations;revision=s.revision;wanted=dict(cpr.wanted)
    cpr.move_saved(active.view_id,position+5e-7)
    assert s.annotations is unchanged and s.revision==revision and cpr.wanted==wanted
    s.undo();ui.changed();assert s.annotations==before and not s.dirty
    s.redo();ui.changed();assert s.orthogonal(active.view_id).position_mm==position


def test_no_selected_or_unrelated_orthogonal_is_not_retargeted(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;s=ui.service
    otherpath=replace(path,path_id='unrelated',name='Other path');s.put(otherpath)
    other=s.new_orthogonal(path_id=otherpath.path_id,position_mm=1)
    s.select(path.path_id);s.mark_saved();before=s.annotations
    w.controller.select_cell(0);ui.selected_point(1)
    assert s.annotations==before and not s.dirty and s.orthogonal()==other
    np.testing.assert_allclose(w.navigation.crosshair().patient_point,path.points[1])
    s.select_orthogonal(None);ui.selected_point(2)
    assert s.annotations==before and not s.dirty


def test_hidden_marker_and_unloaded_source_are_preserved(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;s=ui.service
    show(w,cpr,app,0,'straightened');active=s.new_orthogonal(position_mm=0)
    s.put_orthogonal(replace(active,marker_visible=False));ui.changed()
    w.controller.select_cell(0);ui.selected_point(1)
    assert not s.orthogonal().marker_visible and not cpr.markers(0)
    before=s.annotations;source=w.imaging.loaded_dataset
    w.imaging.loaded_dataset=lambda dataset_id:None if dataset_id==path.source.image_id else source(dataset_id)
    try:ui.selected_point(2);assert s.annotations==before
    finally:w.imaging.loaded_dataset=source


def test_point_updates_coalesce_and_reject_stale_results(cpr_scene,app):
    from piriview.vascular.reconstruction import Reconstructor
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    saved_cpr=cpr.results[0];old=cpr.requests[1];old_result=cpr.results[1][1]
    entered,release=Event(),Event();calls=[];engine=Reconstructor()
    def compute(requests):
        calls.append(requests)
        if len(calls)==1:entered.set();release.wait(5)
        return engine(requests)
    cpr.worker.compute=compute
    try:
        ui.selected_point(0);wait(app,entered.is_set)
        ui.selected_point(1);ui.selected_point(2)
        cpr.deliver([(old,old_result,'')]);assert cpr.results[1][0]!=cpr.wanted[1]
    finally:release.set()
    ready(app,cpr,1)
    assert cpr.results[1][1].position_mm==pytest.approx(control_point_arc_mm(path,2))
    assert len(calls)==2 and all(r.view.kind=='orthogonal' for call in calls for r in call)
    assert cpr.results[0] is saved_cpr


def test_selected_position_normal_project_save_reopen(cpr_scene,app,tmp_path,monkeypatch):
    from piriview.ui.main_window import MainWindow
    from piriview.ui.vascular.presenter import VascularPresenter
    from test_viewer_workspaces import choose
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    ui.selected_point(2);expected=ui.service.annotations;target=tmp_path/'point-position.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(target),''));assert w.project_actions.save()
    fresh=MainWindow();fresh.show()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(target),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();choose(fresh,'vascular');settle(app)
        restored=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,restored.cpr,0,1)
        assert restored.service.annotations==expected and not restored.service.dirty
    finally:fresh.controller.vascular.restore();fresh.controller.notify_vascular_changed();fresh.close();fresh.deleteLater();app.processEvents()


@pytest.mark.parametrize('method',['original','centripetal-catmull-rom-v1','chaikin-v1'])
def test_original_cell_and_saved_position_use_same_ordered_point(cpr_scene,app,method):
    w,ui,cpr,path=cpr_scene;s=ui.service
    s.update(smooth=method!='original',smoothing_method=method if method!='original' else 'chaikin-v1')
    path=s.get();active=s.new_orthogonal(position_mm=0);ui.changed();w.controller.select_cell(0)
    s.mark_saved();count=len(s._undo)
    ui.path_section.toggle.setChecked(True);ui.points_toggle.setChecked(True);settle(app)
    rect=ui.points.visualItemRect(ui.points.item(1))
    QTest.mouseClick(ui.points.viewport(),Qt.MouseButton.LeftButton,pos=rect.center());settle(app)
    assert s.orthogonal(active.view_id).position_mm==pytest.approx(control_point_arc_mm(path,1))
    np.testing.assert_allclose(w.navigation.crosshair().patient_point,path.points[1])
    assert len(s._undo)==count+1
    QTest.mouseClick(ui.points.viewport(),Qt.MouseButton.LeftButton,pos=rect.center());settle(app)
    assert len(s._undo)==count+1
    cpr.move_saved(active.view_id,0.)
    QTest.mouseClick(ui.points.viewport(),Qt.MouseButton.LeftButton,pos=rect.center());settle(app)
    assert s.orthogonal(active.view_id).position_mm==pytest.approx(control_point_arc_mm(path,1))
    assert len(s._undo)==count+3


def test_incompatible_active_original_still_moves_compatible_saved_target(cpr_scene,app,tmp_path):
    from test_file_import import open_images,write_nifti
    w,ui,cpr,path=cpr_scene;s=ui.service
    active=s.new_orthogonal(position_mm=0)
    d=open_images(w.controller,[write_nifti(tmp_path/'other.nii',np.zeros((8,8,8),np.float32),np.eye(4))]).descriptors[0]
    w.controller.assign_series_to_cell(d.dataset_id,cell_id=0);w.controller.select_cell(0)
    s.select(path.path_id);ui.refresh();before=w.navigation.workspace_snapshot()['cells']
    ui.selected_point(1)
    assert s.orthogonal(active.view_id).position_mm==pytest.approx(control_point_arc_mm(path,1))
    assert w.navigation.workspace_snapshot()['cells']==before and ui.notice.isHidden()


def test_selected_occluded_anchor_updates_saved_arc_without_false_projected_marker(cpr_scene,app,tmp_path):
    from test_file_import import write_nifti,open_images
    from piriview.vascular.models import PathSource
    w,ui,cpr,path=cpr_scene;s=ui.service
    affine=np.diag([-1.,-1.,1.,1.]);affine[:3,3]=(15,15,-5)
    d=open_images(w.controller,[write_nifti(tmp_path/'overlap.nii',np.ones((45,31,31),np.float32),affine)]).descriptors[0]
    source=PathSource.from_dataset(w.imaging.loaded_dataset(d.dataset_id))
    path=replace(path,source=source,points=((0.,0.,0.),(0.,0.,10.),(0.,0.,20.),(7.,-6.,24.),(0.,-6.,20.),(0.,-6.,0.)))
    s.put(path);s.select(path.path_id);ui.changed()
    w.controller.select_cell(0);cpr.show('projected');cpr.change(0,fov_mm=10);ready(app,cpr,0)
    active=s.new_orthogonal(position_mm=0);ui.changed();cached=cpr.results[0]
    ui.selected_point(1)
    assert s.orthogonal(active.view_id).position_mm==pytest.approx(10.)
    assert cpr.marker_pixel(0,10.) is None and not cpr.markers(0)
    assert cpr.results[0] is cached
