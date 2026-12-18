"""VASC-07 UI: real surfaces, guarded inverse navigation and normal saving."""
from dataclasses import replace
import json
import zipfile
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPoint,QPointF
from PySide6.QtGui import QColor,QWheelEvent
from PySide6.QtWidgets import QApplication,QColorDialog,QFileDialog,QMessageBox
from PySide6.QtTest import QTest
from piriview.vascular.views import CPR_MODES
from piriview.vascular.cpr import arc_length_mm
from piriview.ui.collage import CollageLayout
from piriview.ui.vascular.presenter import VascularPresenter
from test_import_ui import app as app,viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene,ready,show,wheel
from test_vascular_advanced_ui import move
from test_vascular_ui import pixel
from test_viewer_workspaces import choose


def switch(cpr,app,cell,mode):
    cpr.controller.select_cell(cell)
    cpr.mode.setCurrentIndex(cpr.mode.findData(mode));ready(app,cpr,cell)


def test_three_modes_share_cell_source_and_saved_views_with_independent_angles(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    catalog=tuple(w.controller.series_catalog());widgets=tuple(w.viewports)
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    saved_ids=tuple(o.view_id for o in ui.service.annotations.orthogonals)
    angles={'straightened':11.25,'stretched':38.75,'projected':79.5}
    images=[]
    for mode in CPR_MODES:
        switch(cpr,app,0,mode);cpr.angle_entry.setValue(angles[mode]);ready(app,cpr,0)
        images.append(cpr.results[0][1].reslice.values.copy())
        assert ui.service.view(0).kind==mode and mode.title()+' CPR' in w.viewports[0].info_label.text()
        assert tuple(o.view_id for o in ui.service.annotations.orthogonals)==saved_ids
    assert len({image.shape for image in images})>1
    for mode in CPR_MODES:
        switch(cpr,app,0,mode)
        assert ui.service.view(0).rotation_deg==angles[mode] and cpr.angle_entry.value()==angles[mode]
    assert tuple(w.controller.series_catalog())==catalog and tuple(w.viewports)==widgets


@pytest.mark.parametrize('mode',CPR_MODES)
def test_fine_coarse_wheel_precise_slider_reset_and_other_cell_independence(cpr_scene,app,mode):
    w,ui,cpr,path=cpr_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'straightened')
    switch(cpr,app,0,mode)
    wheel(w.viewports[0],1);ready(app,cpr,0);assert ui.service.view(0).rotation_deg==1
    event=QWheelEvent(QPointF(50,50),QPointF(w.viewports[0].mapToGlobal(QPoint(50,50))),QPoint(),QPoint(0,120),
        Qt.MouseButton.NoButton,Qt.KeyboardModifier.ShiftModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(w.viewports[0],event);ready(app,cpr,0)
    assert ui.service.view(0).rotation_deg==6 and ui.service.view(1).rotation_deg==0
    cpr.angle_entry.setValue(359.25);ready(app,cpr,0);wheel(w.viewports[0],1);ready(app,cpr,0)
    assert ui.service.view(0).rotation_deg==pytest.approx(.25)
    cpr.angle_slider.setValue(23);ready(app,cpr,0);assert cpr.angle_entry.value()==23
    cpr.angle_reset.click();ready(app,cpr,0);assert ui.service.view(0).rotation_deg==0
    event=QWheelEvent(QPointF(50,50),QPointF(w.viewports[0].mapToGlobal(QPoint(50,50))),QPoint(),QPoint(0,120),
        Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
    QApplication.sendEvent(w.viewports[0],event)
    assert ui.service.view(0).zoom!=1 and ui.service.view(0).rotation_deg==0


@pytest.mark.parametrize('mode',['stretched','projected'])
def test_marker_drag_uses_surface_mapping_with_live_orthogonal_updates(cpr_scene,app,mode):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened');switch(cpr,app,0,mode)
    length=arc_length_mm(path)
    a=ui.service.new_orthogonal(position_mm=.2*length);b=ui.service.new_orthogonal(position_mm=.85*length)
    ui.service.assign_view(a.for_cell(1));ui.service.select_orthogonal(b.view_id);ui.changed();ready(app,cpr,1)
    canvas=w.viewports[0];start=cpr.marker_pixel(0,a.position_mm);target=cpr.marker_pixel(0,.6*length)
    assert start is not None and target is not None
    before=ui.service.annotations
    QTest.mousePress(canvas,Qt.MouseButton.LeftButton,pos=pixel(canvas,*start))
    assert cpr.drag is not None
    move(canvas,pixel(canvas,*target));ready(app,cpr,1)
    assert ui.service.orthogonal(a.view_id).position_mm==pytest.approx(.6*length,abs=1.)
    assert cpr.results[1][1].position_mm==ui.service.orthogonal(a.view_id).position_mm
    assert ui.service.selected_orthogonal_id==b.view_id and ui.service.orthogonal(b.view_id).position_mm==b.position_mm
    QTest.mouseRelease(canvas,Qt.MouseButton.LeftButton,pos=pixel(canvas,*target))
    ui.service.undo();ui.changed();assert ui.service.annotations==before


def test_custom_color_picker_cancel_and_independent_hidden_orthogonal_fov(cpr_scene,app,monkeypatch):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    a=ui.service.new_orthogonal();ui.changed();result=cpr.results[0]
    monkeypatch.setattr(QColorDialog,'getColor',lambda *args:QColor('#123abc'))
    cpr.color.click()
    assert ui.service.orthogonal(a.view_id).marker_color=='#123abc'
    assert '#123abc' in cpr.color.toolTip() and cpr.results[0] is result
    baseline=ui.service.annotations
    monkeypatch.setattr(QColorDialog,'getColor',lambda *args:QColor())
    cpr.color.click();assert ui.service.annotations==baseline
    cpr.orthogonal_fov_buttons['more'].click()
    assert ui.service.orthogonal(a.view_id).fov_mm is not None and cpr.results[0] is result
    assert set(cpr.adapters)=={0}
    saved_fov=ui.service.orthogonal(a.view_id).fov_mm
    cpr.buttons['more'].click();ready(app,cpr,0)
    assert ui.service.orthogonal(a.view_id).fov_mm==saved_fov
    cpr.orthogonal_fov_buttons['automatic'].click();assert ui.service.orthogonal(a.view_id).fov_mm is None


def test_save_reopen_all_modes_angles_and_custom_color(cpr_scene,app,tmp_path,monkeypatch):
    from piriview.ui.main_window import MainWindow
    w,ui,cpr,path=cpr_scene
    for cell,mode in enumerate(CPR_MODES):
        w.controller.select_cell(cell);cpr.show(mode);ready(app,cpr,cell)
        cpr.set_angle(13.5+cell*15);ready(app,cpr,cell)
    saved=ui.service.new_orthogonal(position_mm=4)
    ui.service.put_orthogonal(replace(saved,marker_color='#4455cc',marker_visible=False));ui.changed()
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE))
    target=tmp_path/'modes.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(target),''))
    assert w.project_actions.save();expected=ui.service.annotations
    with zipfile.ZipFile(target) as z:
        data=json.loads(z.read('manifest.json'))
        assert data['project_format_version']==46 and data['vascular_annotations']['schema_version']==10
        assert not any('pixel' in k for k in data['vascular_annotations'])
    fresh=MainWindow();fresh.show();app.processEvents()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(target),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();choose(fresh,'vascular');app.processEvents()
        restored=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,restored.cpr,0,1,2)
        assert restored.service.annotations==expected and not restored.service.dirty
        assert fresh.workspace.mode==CollageLayout.ONE_PLUS_THREE
    finally:
        fresh.controller.vascular.restore();fresh.controller.notify_vascular_changed()
        fresh.close();fresh.deleteLater();app.processEvents()


def test_vasc06_archive_migrates_straightened_without_mode_conversion(cpr_scene,app,tmp_path):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened');cpr.set_angle(34.5);ready(app,cpr,0)
    saved=ui.service.new_orthogonal();ui.changed()
    target=tmp_path/'old36.piriview';w.controller.save_project(w.controller.capture_project(w.project_presentation()),target)
    with zipfile.ZipFile(target) as z:members={name:z.read(name) for name in z.namelist()}
    data=json.loads(members['manifest.json']);data['project_format_version']=36
    data.pop('workspace_state')
    data['vascular_annotations']['schema_version']=3
    for view in data['vascular_annotations']['views']:view.pop('mode_angles')
    members['manifest.json']=json.dumps(data).encode()
    with zipfile.ZipFile(target,'w') as z:
        for name,value in members.items():z.writestr(name,value)
    document,resolver=w.controller.read_project(target)
    prepared=w.controller.prepare_project(document,resolver)
    w.controller.commit_project(prepared,target,w.controller.project_stamp(),_reviewed=True)
    assert w.workspace_manager.active_id == 'standard'
    choose(w,'vascular');ready(app,cpr,0)
    assert ui.service.view(0).kind=='straightened' and ui.service.view(0).rotation_deg==34.5
    assert ui.service.view(0).mode_angles==(34.5,0.,0.)
    assert ui.service.orthogonal(saved.view_id) is not None and not ui.service.dirty


@pytest.mark.parametrize('coplanar',[False,True])
def test_projected_overlap_never_navigates_to_an_obscured_or_ambiguous_branch(cpr_scene,app,coplanar):
    w,ui,cpr,path=cpr_scene
    source=w.imaging.loaded_dataset(path.source.image_id);origin=np.asarray(source.mpr_geometry.patient_point(2,12,12))
    depth=0 if coplanar else -3
    points=tuple(tuple(origin+v) for v in ((0,0,0),(0,0,20),(3,depth,23),(0,depth,20),(0,depth,0)))
    ui.service.update(points=points);ui.changed();path=ui.service.get()
    w.controller.select_cell(0);cpr.show('projected');ready(app,cpr,0)
    saved=ui.service.new_orthogonal(position_mm=10.);ui.changed()
    assert cpr.marker_pixel(0,10.) is None # Never draw a selectable marker for the back/ambiguous section.
    result=cpr.results[0][1].reslice
    row=float(np.interp(10.,result.row_mm,np.arange(len(result.row_mm))))
    col=float(np.interp(0.,result.column_mm,np.arange(len(result.column_mm))))
    before=ui.service.orthogonal(saved.view_id).position_mm
    cpr.click(0,(row,col))
    if coplanar:
        assert ui.service.orthogonal(saved.view_id).position_mm==before
        assert 'unambiguous' in cpr.status.text()
    else:assert ui.service.orthogonal(saved.view_id).position_mm>arc_length_mm(path)-20


def test_mode_and_path_revision_reject_stale_results_and_rebuild_all_linked_modes(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    stale=cpr.requests[0];image=cpr.results[0][1]
    cpr.mode.setCurrentIndex(cpr.mode.findData('projected'))
    cpr.deliver([(stale,image,'')]);assert cpr.results[0][0]!=cpr.wanted[0]
    ready(app,cpr,0)
    for cell,mode in ((1,'stretched'),(2,'straightened')):
        w.controller.select_cell(cell);cpr.show(mode);ready(app,cpr,cell)
    keys=dict(cpr.wanted)
    points=list(path.points);points[1]=tuple(np.asarray(points[1])+np.array([.1,.1,0]))
    ui.service.update(points=tuple(points));ui.changed();ready(app,cpr,0,1,2)
    assert all(cpr.wanted[cell]!=key for cell,key in keys.items())
    original=tuple(w.viewports)
    for _ in range(3):choose(w,'standard');choose(w,'vascular');app.processEvents()
    assert tuple(w.viewports)==original and set(cpr.adapters)=={0,1,2}


def test_compact_sections_and_visual_modes_light_dark_narrow(cpr_scene,app,tmp_path):
    w,ui,cpr,path=cpr_scene
    w.resize(1500,950)
    for cell,mode in enumerate(CPR_MODES):
        w.controller.select_cell(cell);cpr.show(mode);ready(app,cpr,cell)
    saved=ui.service.new_orthogonal(position_mm=8);ui.service.assign_view(saved.for_cell(3));ui.changed();ready(app,cpr,3)
    w.layout_buttons.setCurrentIndex(w.layout_buttons.findData(CollageLayout.ONE_PLUS_THREE))
    ui.views_section.toggle.setChecked(True)
    cpr.cpr_section.toggle.setChecked(True);cpr.rotation_section.toggle.setChecked(True)
    preferences=w.controller.preferences.current
    try:
        for theme in ('light','dark'):
            w.controller.set_user_preferences(replace(preferences,theme=theme));QTest.qWait(100);app.processEvents()
            assert cpr.mode.height()>=cpr.mode.minimumSizeHint().height()
            assert not cpr.buttons['restore'].geometry().intersects(cpr.buttons['less'].geometry())
            assert ui.views_section.y()-(ui.path_section.y()+ui.path_section.height())<=6
            assert w.grab().save(str(tmp_path/('vasc07-'+theme+'.png')))
        w.resize(950,700);QTest.qWait(100);app.processEvents()
        assert w.grab().save(str(tmp_path/'vasc07-narrow.png'))
        ui.service.mark_saved()
        for section in ui.accordion.sections:section.toggle.setChecked(False)
        app.processEvents()
        assert not ui.service.dirty and ui.path_section.height()<45
    finally:w.controller.set_user_preferences(preferences)


@pytest.mark.parametrize('palette_width',[250,275,300,320,420])
def test_all_sections_individually_expanded_have_disjoint_controls_and_scrollable_content(cpr_scene,app,tmp_path,palette_width):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QToolButton,QComboBox,QLabel,QListWidget,QDoubleSpinBox,QSlider,QWidget
    w,ui,cpr,path=cpr_scene
    geometry=w.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    ui.service.update(points=tuple(geometry.patient_point(3+i*1.5,8+i*.4,8+i*.3) for i in range(9)))
    ui.changed();path=ui.service.get()
    assert len(path.points)==9 and ui.points.count()==9
    ui.edit_button.setChecked(True)
    for i in range(5):
        ui.service.put(replace(path,path_id=f"layout-{i}",name=f"Additional path {i}"))
        ui.service.new_orthogonal(position_mm=i)
    ui.changed()
    sections=ui.accordion.sections
    w.controller.select_cell(0);cpr.show('straightened');ready(app,cpr,0)
    from piriview.vascular.slab import SlabSettings
    cpr.change(0,slab=SlabSettings('mip',8));ready(app,cpr,0)
    cpr.rotation_section.toggle.setChecked(True)
    cpr.slab_controls.advanced.toggle.setChecked(True)
    ui.points_toggle.setChecked(True)
    for nested in (ui.manual_section,ui.tracking.section,cpr.cpr_section,cpr.orthogonal_section):
        nested.toggle.setChecked(True)
    w.tool_palettes.setFixedWidth(palette_width)
    preferences=w.controller.preferences.current
    try:
        for theme in ('light','dark'):
            w.controller.set_user_preferences(replace(preferences,theme=theme))
            for selected in sections:
              for height in (600,950):
                selected.toggle.setChecked(False);selected.toggle.setChecked(True)
                ui.points_toggle.setChecked(height==600)
                w.tool_palettes.setFixedWidth(420 if height==950 else palette_width)
                w.resize(1200,height);QTest.qWait(80);app.processEvents()
                # A theme/width transition posts nested height-for-width layout
                # requests. Drain that native cascade before inspecting final
                # rectangles; an intermediate parent allocation is not the
                # settled UI. Keep all overlap/visibility assertions below.
                from PySide6.QtCore import QCoreApplication, QEvent
                for _ in range(12):
                    QCoreApplication.sendPostedEvents(None,QEvent.Type.LayoutRequest)
                    app.processEvents()
                assert sum(s.toggle.isChecked() for s in sections)==1
                for section in sections:
                    if section is not selected:assert section.height()<=section.toggle.height()+4
                panel=ui.panel
                controls=[]
                for widget in panel.findChildren(QWidget):
                    if not isinstance(widget,(QToolButton,QComboBox,QLabel,QListWidget,QDoubleSpinBox,QSlider)):continue
                    if not widget.isVisibleTo(panel):continue
                    # Embedded spinbox buttons/scrollbars are owned by that control.
                    if any(isinstance(parent,(QListWidget,QDoubleSpinBox,QComboBox)) for parent in ancestors(widget,panel)):continue
                    rect=QRect(widget.mapTo(panel,QPoint(0,0)),widget.size())
                    assert rect.bottom()<panel.height(),(widget.accessibleName(),rect,panel.size())
                    assert widget.height()>=(widget.minimumHeight() if isinstance(widget,QListWidget) else min(widget.maximumHeight(),widget.minimumSizeHint().height())),(widget.accessibleName(),widget.size())
                    for other,other_rect in controls:
                        assert not rect.intersects(other_rect),(widget.accessibleName(),other.accessibleName(),rect,other_rect)
                    controls.append((widget,rect))
                page=w.tool_palettes.pages['workspace']
                # Native font/style metrics can fit the wide CPR section without
                # scrolling; overflow, not a particular window height, owns the range.
                assert (page.verticalScrollBar().maximum()>0)==(page.widget().height()>page.viewport().height())
                for widget,rect in controls:
                    page.ensureWidgetVisible(widget,0,0);app.processEvents()
                    assert page.viewport().rect().contains(widget.mapTo(page.viewport(),widget.rect().center()))
                    assert widget.visibleRegion().contains(widget.rect().center())
                for section in sections:
                    page.ensureWidgetVisible(section.toggle);QTest.qWait(10)
                    assert section.toggle.isVisible()
                assert ui.panel.grab().save(str(tmp_path/f'full-tools-{palette_width}-{theme}-{sections.index(selected)}.png'))
            assert w.grab().save(str(tmp_path/f'accordion-{palette_width}-{theme}.png'))
    finally:
        w.controller.set_user_preferences(preferences);w.tool_palettes.setMinimumWidth(240);w.tool_palettes.setMaximumWidth(16777215)


def ancestors(widget,root):
    parent=widget.parentWidget()
    while parent is not None and parent is not root:
        yield parent
        parent=parent.parentWidget()


def test_projected_failure_retains_last_surface_disables_mapping_and_recovers(cpr_scene,app):
    from test_vascular_views_ui import wait
    w,ui,cpr,path=cpr_scene
    w.controller.select_cell(0);cpr.show('projected');ready(app,cpr,0)
    previous=cpr.results[0];original=cpr.worker.compute
    cpr.worker.compute=lambda requests:[(r,None,'Synthetic covered-sample limit') for r in requests]
    cpr.change(0,rotation_deg=321)
    wait(app,lambda:cpr.failed.get(0)==cpr.wanted[0])
    failed=cpr.requests[0]
    assert cpr.results[0] is previous and 0 in cpr.adapters
    assert 'Projected CPR' in w.viewports[0].info_label.text()
    assert 'previous reconstruction' in w.viewports[0].plane_label.text()
    assert cpr.position_at(0,(3,3)) is None and not cpr.markers(0)
    assert ui.service.view(0).rotation_deg==321
    cpr.worker.compute=original
    cpr.change(0,rotation_deg=322);ready(app,cpr,0)
    current=cpr.results[0];status=cpr.status.text()
    cpr.deliver([(failed,None,'Stale failure')])
    assert cpr.results[0] is current and cpr.status.text()==status and 0 not in cpr.failed
    assert 'Unavailable' not in w.viewports[0].plane_label.text()


def test_failed_mode_switch_does_not_label_another_mode_as_projected(cpr_scene,app):
    from test_vascular_views_ui import wait
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    cpr.worker.compute=lambda requests:[(r,None,'Synthetic edge-on surface') for r in requests]
    cpr.mode.setCurrentIndex(cpr.mode.findData('projected'))
    wait(app,lambda:cpr.failed.get(0)==cpr.wanted[0])
    assert 0 in cpr.adapters and ui.service.view(0).kind=='projected'
    assert w.viewports[0].image_label.image_shape is None
    assert 'Projected CPR' in w.viewports[0].info_label.text()
    assert 'Unavailable' in w.viewports[0].plane_label.text()
    cpr.mode.setCurrentIndex(cpr.mode.findData('straightened'));ready(app,cpr,0)
    assert w.viewports[0].image_label.image_shape is not None


@pytest.mark.parametrize('mode',CPR_MODES)
def test_derived_canvas_preserves_physical_grid_aspect_and_fit(cpr_scene,app,mode):
    w,ui,cpr,path=cpr_scene;w.controller.select_cell(0);cpr.show(mode);ready(app,cpr,0)
    result=cpr.results[0][1];canvas=w.viewports[0].image_label
    spacing=(result.reslice.row_mm[1]-result.reslice.row_mm[0],result.reslice.column_mm[1]-result.reslice.column_mm[0])
    assert canvas.pixel_spacing==pytest.approx(spacing)
    for width,height in ((1200,700),(1500,950),(950,700)):
        w.resize(width,height);QTest.qWait(40);app.processEvents()
        a=canvas.image_to_widget(0,0);row=canvas.image_to_widget(1,0);column=canvas.image_to_widget(0,1)
        assert (row-a).manhattanLength()/spacing[0]==pytest.approx((column-a).manhattanLength()/spacing[1],rel=1e-9)
        rect=canvas.image_rect()
        assert rect.width()/rect.height()==pytest.approx(canvas.image_shape[1]*spacing[1]/(canvas.image_shape[0]*spacing[0]))


@pytest.mark.parametrize('palette_width',[275,290,305,320])
def test_screenshot_state_collapsed_points_keeps_undo_redo_visible(cpr_scene,app,tmp_path,palette_width):
    from piriview.ui.vascular.section import FlowRow
    from PySide6.QtCore import QRect
    w,ui,cpr,path=cpr_scene
    ui.service.select(None);ui.changed()
    assert ui.points.count()==0 and cpr.orthogonal_list.count()==0
    ui.points_toggle.setChecked(False)
    cpr.rotation_section.toggle.setChecked(False)
    ui.path_section.toggle.setChecked(True)
    preferences=w.controller.preferences.current
    try:
        for theme in ('dark','light'):
            w.controller.set_user_preferences(replace(preferences,theme=theme))
            for width in (500,palette_width,250,palette_width):
                w.tool_palettes.setFixedWidth(width);w.resize(1200,900);QTest.qWait(60);app.processEvents()
                for row in ui.panel.findChildren(FlowRow):
                    if not row.isVisible():continue
                    assert row.height()>=row.heightForWidth(row.width())
                    for index in range(row.flow.count()):
                        widget=row.flow.itemAt(index).widget()
                        assert row.rect().contains(widget.geometry()),(widget.text(),row.size(),widget.geometry())
                for button in (ui.undo_button,ui.redo_button):
                    bounds=QRect(button.mapTo(ui.panel,QPoint()),button.size())
                    following=QRect(ui.points_toggle.mapTo(ui.panel,QPoint()),ui.points_toggle.size())
                    assert bounds.bottom()<following.top()
                    page=w.tool_palettes.pages['workspace'];page.ensureWidgetVisible(button);app.processEvents()
                    assert button.visibleRegion().contains(button.rect().center())
            assert ui.panel.grab().save(str(tmp_path/f'screenshot-state-{palette_width}-{theme}.png'))
    finally:w.controller.set_user_preferences(preferences);w.tool_palettes.setMinimumWidth(240);w.tool_palettes.setMaximumWidth(16777215)
