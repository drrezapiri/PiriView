"""VASC-08 correction: physical navigation, overlays and real palette geometry."""
from dataclasses import replace
import hashlib
import json
import zipfile
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPoint,QPointF
from PySide6.QtGui import QWheelEvent,QColor
from PySide6.QtWidgets import QApplication,QLabel,QColorDialog,QFileDialog,QMessageBox
from PySide6.QtTest import QTest
from test_import_ui import app as app,viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene,ready,show
from piriview.vascular.views import VesselView
from piriview.vascular.models import VascularAnnotations
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from piriview.vascular.overlays import path_indicator
from test_vascular_surfaces import overlap_scene


def settle(app):
    QTest.qWait(80);app.processEvents()


def scroll(widget,steps):
    event=QWheelEvent(QPointF(5,5),QPointF(widget.mapToGlobal(QPoint(5,5))),QPoint(),QPoint(0,steps*120),
        Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(widget,event)


@pytest.mark.parametrize('orientation',['axial','coronal','sagittal','oblique'])
def test_control_point_selection_navigates_lps_preserves_orientation_and_data(cpr_scene,app,orientation):
    from piriview.app.oblique import ObliqueWorkspace
    w,ui,cpr,path=cpr_scene;cell=0
    if orientation=='oblique':
        oblique=ObliqueWorkspace(w.controller,0);oblique.set_angles((17,11,0));oblique.commit(0,0)
    else:w.controller.set_orientation(cell,orientation)
    ui.service.mark_saved();before=ui.service.annotations
    planes=tuple(w.navigation.state(i).orientation for i in range(1,4))
    state=w.navigation.state(cell);oblique=state.oblique
    ui.path_section.toggle.setChecked(True);ui.points_toggle.setChecked(True);settle(app)
    index=2;point=path.points[index]
    expected=w.imaging.linked_nearest_slice(path.source.image_id,path.source.image_id,orientation,point,oblique)
    rect=ui.points.visualItemRect(ui.points.item(index))
    QTest.mouseClick(ui.points.viewport(),Qt.MouseButton.LeftButton,pos=rect.center());settle(app)
    assert ui.service.selected_point==index and ui.service.annotations==before and not ui.service.dirty
    assert w.navigation.state(cell).orientation==orientation and w.navigation.state(cell).oblique==oblique
    assert w.navigation.state(cell).slice_index==expected
    np.testing.assert_allclose(w.navigation.crosshair().patient_point,point,atol=1e-12)
    assert tuple(w.navigation.state(i).orientation for i in range(1,4))==planes
    for i in range(1,4):
        peer=w.navigation.state(i)
        assert peer.slice_index==w.imaging.linked_nearest_slice(path.source.image_id,path.source.image_id,peer.orientation,point,peer.oblique)
    assert ui.notice.isHidden()


@pytest.mark.parametrize('kind',['straightened','stretched','projected','orthogonal'])
def test_selected_point_never_replaces_derived_cell(cpr_scene,app,kind):
    w,ui,cpr,path=cpr_scene;w.controller.select_cell(0);cpr.show(kind);ready(app,cpr,0)
    ui.service.mark_saved();before=ui.service.annotations;adapter=cpr.adapters[0];result=cpr.results[0]
    ui.selected_point(1)
    assert ui.service.selected_point==1
    if kind=='orthogonal':
        from piriview.vascular.point_navigation import control_point_arc_mm
        assert ui.service.orthogonal().position_mm==pytest.approx(control_point_arc_mm(path,1))
        assert ui.service.dirty and ui.notice.isHidden()
    else:
        assert ui.service.annotations==before and not ui.service.dirty
        assert 'original image' in ui.notice.text() and not ui.notice.isHidden()
    assert cpr.adapters[0] is adapter and cpr.results[0] is result


def test_incompatible_original_cell_does_not_navigate(cpr_scene,app,tmp_path):
    from test_file_import import write_nifti,open_images
    w,ui,cpr,path=cpr_scene
    other=open_images(w.controller,[write_nifti(tmp_path/'other.nii',np.zeros((12,12,12),np.float32),np.eye(4))]).descriptors[0]
    w.controller.assign_series_to_cell(other.dataset_id,cell_id=0);w.controller.select_cell(0)
    ui.service.select(path.path_id);ui.refresh();before=w.navigation.state(0).slice_index
    ui.selected_point(1)
    assert ui.service.selected_point==1 and w.navigation.state(0).slice_index==before
    assert 'compatible' in ui.notice.text()


@pytest.mark.parametrize('kind',['straightened','stretched','projected','orthogonal'])
def test_per_cell_pathline_overlay_only_and_orthogonal_definition_independence(cpr_scene,app,kind):
    w,ui,cpr,path=cpr_scene
    source=w.imaging.loaded_dataset(path.source.image_id);digest=hashlib.sha256(source.volume).digest()
    w.controller.select_cell(0);cpr.show(kind);ready(app,cpr,0)
    show(w,cpr,app,1,'straightened');w.controller.select_cell(0);app.processEvents()
    cached=dict(cpr.results);keys=dict(cpr.wanted);saved=ui.service.annotations.orthogonals
    pixels=cpr.pathline_pixels(0);assert pixels
    if kind=='orthogonal':
        rows,cols=cached[0][1].reslice.values.shape
        assert pixels==((((rows-1)/2,(cols-1)/2),),)
    elif kind=='straightened':assert all(p[1]==(len(cached[0][1].reslice.column_mm)-1)/2 for p in pixels[0])
    else:
        mapping=cached[0][1].reslice.mapping
        assert any(mapping.pixel(s) is not None for s in mapping.geometry.arc_mm)
        if kind=='stretched':assert np.ptp([p[1] for line in pixels for p in line])>1
    markers=cpr.markers(1);orientation=cpr.orientation_lines(0)
    button=cpr.orthogonal_pathline if kind=='orthogonal' else cpr.cpr_pathline
    button.click();settle(app)
    assert not ui.service.view(0).show_pathline and ui.service.view(1).show_pathline
    assert not cpr.pathline_pixels(0) and cpr.wanted==keys
    assert all(cpr.results[cell] is result for cell,result in cached.items())
    assert ui.service.annotations.orthogonals==saved and cpr.markers(1)==markers and cpr.orientation_lines(0)==orientation
    if kind=='orthogonal':
        cpr.step(0,1);ready(app,cpr,0)
        assert not ui.service.view(0).show_pathline
    else:
        ui.service.update(visible=False);ui.changed();assert ui.service.view(0).show_pathline is False
    assert hashlib.sha256(source.volume).digest()==digest and ui.service.get().points==path.points


def test_projected_pathline_respects_hidden_and_ambiguous_arcs():
    data,path=overlap_scene()
    view=VesselView(0,'projected',path.path_id,path.source.image_id,fov_mm=10)
    result=Reconstructor().calculate(ReconstructionRequest(path.case_id,view,path,data))
    lines=path_indicator(result);mapping=result.reslice.mapping
    assert lines and mapping.pixel(10.) is None
    for line in lines:
        for row,col in line:
            i,j=int(round(row)),int(round(col))
            assert not mapping.ambiguous[i,j] and np.isfinite(mapping.arc_map[i,j])
        assert all(np.linalg.norm(np.array(a)-b)<=2 for a,b in zip(line,line[1:]))


@pytest.mark.parametrize('width',[250,300,420])
def test_nine_points_compact_sizing_wheel_and_exclusive_accordion(cpr_scene,app,tmp_path,width):
    w,ui,cpr,path=cpr_scene;g=w.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    ui.service.update(points=tuple(g.patient_point(3+i*1.5,8+i*.4,8+i*.3) for i in range(9)))
    ui.changed();assert ui.paths.count()==1 and ui.points.count()==9
    assert len(ui.accordion.sections)==4 and not hasattr(ui,'advanced_section')
    assert not any('New Path to draw' in label.text() or 'Select a control point to insert after' in label.text() for label in ui.panel.findChildren(QLabel))
    w.tool_palettes.setFixedWidth(width);w.resize(1100,500)
    preferences=w.controller.preferences.current;page=w.tool_palettes.pages['workspace']
    try:
        for theme in ('light','dark'):
            w.controller.set_user_preferences(replace(preferences,theme=theme))
            for section in ui.accordion.sections:
                section.toggle.setChecked(True);ui.points_toggle.setChecked(True);settle(app)
                assert sum(s.toggle.isChecked() for s in ui.accordion.sections)==1
                if section is ui.path_section:
                    # One path / nine points: no expansive instruction-label gaps.
                    first=ui.path_section.toggle;lists=ui.paths
                    assert lists.mapTo(ui.panel,QPoint()).y()-(first.mapTo(ui.panel,QPoint()).y()+first.height())<12
                    assert ui.paths.height()>=5*ui.paths.sizeHintForRow(0)
                    assert ui.points.verticalScrollBar().maximum()>0
                    assert page.verticalScrollBar().maximum()>0
                    bar=page.verticalScrollBar();bar.setValue(0)
                    scroll(ui.points_toggle,-1);settle(app);assert bar.value()>0
                    for button in (ui.undo_button,ui.redo_button):
                        page.ensureWidgetVisible(button);settle(app)
                        assert button.visibleRegion().contains(button.rect().center())
                    assert ui.panel.grab().save(str(tmp_path/f'nine-points-{width}-{theme}.png'))
            # Inner list scrolls, then hands off at its limit to the outer owner.
            ui.path_section.toggle.setChecked(True)
            for i in range(8):ui.service.put(replace(ui.service.get(),path_id=f'list-{i}',name=f'Path {i}'))
            ui.changed();settle(app)
            inner=ui.paths.verticalScrollBar();outer=page.verticalScrollBar()
            assert inner.maximum()>0
            outer.setValue(0);inner.setValue(0);scroll(ui.paths.viewport(),-1);settle(app)
            assert inner.value()>0 and outer.value()==0
            inner.setValue(inner.maximum());scroll(ui.paths.viewport(),-1);settle(app);assert outer.value()>0
            # Spinboxes/sliders consume no reconstruction settings on palette wheel.
            w.controller.select_cell(0);cpr.show('straightened');ready(app,cpr,0)
            ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True);cpr.rotation_section.toggle.setChecked(True)
            cpr.slab_controls.mode.setCurrentIndex(cpr.slab_controls.mode.findData('mip'));ready(app,cpr,0)
            cpr.slab_controls.advanced.toggle.setChecked(True);settle(app)
            before=ui.service.annotations;outer.setValue(0);scroll(cpr.angle_entry,-1);settle(app)
            assert outer.value()>0 and ui.service.annotations==before
            for extra in tuple(ui.service.annotations.paths):
                if extra.path_id!=path.path_id:ui.service.select(extra.path_id);ui.service.delete()
            ui.service.select(path.path_id);ui.changed()
    finally:w.controller.set_user_preferences(preferences);w.tool_palettes.setMinimumWidth(240);w.tool_palettes.setMaximumWidth(16777215)


def test_color_button_cancel_lists_five_rows_empty_full_and_overflow(cpr_scene,app,monkeypatch):
    w,ui,cpr,path=cpr_scene;ui.views_section.toggle.setChecked(True);cpr.orthogonal_section.toggle.setChecked(True);settle(app)
    empty=cpr.orthogonal_list.height();assert empty>5*cpr.orthogonal_list.fontMetrics().height()
    assert not cpr.color.isEnabled()
    for i in range(5):cpr.new_saved()
    settle(app);assert cpr.orthogonal_list.height()==empty and cpr.orthogonal_list.verticalScrollBar().maximum()==0
    cpr.new_saved();settle(app);assert cpr.orthogonal_list.verticalScrollBar().maximum()>0
    ui.service.mark_saved();before=ui.service.annotations
    calls=[]
    monkeypatch.setattr(QColorDialog,'getColor',lambda *args:(calls.append(args) or QColor()))
    cpr.color.click();assert calls and ui.service.annotations==before and not ui.service.dirty
    monkeypatch.setattr(QColorDialog,'getColor',lambda *args:QColor('#2468ac'))
    cpr.color.click();assert ui.service.orthogonal().marker_color=='#2468ac' and '#2468ac' in cpr.color.toolTip()
    ui.service.undo();ui.changed();assert ui.service.annotations==before
    for path in tuple(ui.service.annotations.paths):ui.service.select(path.path_id);ui.service.delete()
    ui.changed();assert ui.paths.count()==0 and ui.paths.height()==empty


def test_pathline_visibility_normal_project_roundtrip_and_schema5_migration(cpr_scene,app,tmp_path,monkeypatch):
    from piriview.ui.main_window import MainWindow
    from piriview.ui.vascular.presenter import VascularPresenter
    from test_viewer_workspaces import choose
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    cpr.change(0,show_pathline=False);cpr.change(1,show_pathline=False)
    expected=ui.service.annotations;target=tmp_path/'visibility.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(target),''));assert w.project_actions.save()
    with zipfile.ZipFile(target) as z:payload=json.loads(z.read('manifest.json'))
    assert payload['project_format_version']==46 and payload['vascular_annotations']['schema_version']==10
    fresh=MainWindow();fresh.show()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(target),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();choose(fresh,'vascular');settle(app)
        restored=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,restored.cpr,0,1)
        assert restored.service.annotations==expected and not restored.service.dirty
        assert not restored.cpr.pathline_pixels(0) and not restored.cpr.pathline_pixels(1)
    finally:fresh.controller.vascular.restore();fresh.controller.notify_vascular_changed();fresh.close();fresh.deleteLater();app.processEvents()
    legacy=expected.to_dict();legacy['schema_version']=5
    for view in legacy['views']:view.pop('show_pathline')
    restored=VascularAnnotations.from_dict(legacy)
    assert all(v.show_pathline for v in restored.views) and restored.paths==expected.paths
    assert all(v.slab==old.slab for v,old in zip(restored.views,expected.views))
