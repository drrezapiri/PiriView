"""Real cells, coalesced slabs, normal saving and palette lifecycle accordion."""
from dataclasses import replace
import json
import zipfile
import pytest
from PySide6.QtWidgets import QFileDialog,QMessageBox
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from piriview.ui.vascular.presenter import VascularPresenter
from piriview.vascular.slab import SlabSettings,automatic_thickness
from test_import_ui import app as app,viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene,ready,show
from test_viewer_workspaces import choose


def select_slab(cpr,mode):
    control=cpr.slab_controls
    control.mode.setCurrentIndex(control.mode.findData(mode))


def test_slab_controls_auto_manual_independence_and_projected_memory(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    assert not any(s.toggle.isChecked() for s in ui.accordion.sections)
    show(w,cpr,app,0,'straightened');ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True)
    controls=cpr.slab_controls
    assert controls.mode.currentData()=='thin' and controls.thickness.isHidden()
    data=w.imaging.loaded_dataset(path.source.image_id);source=data.volume
    before=ui.service.view(0)
    select_slab(cpr,'mip');ready(app,cpr,0)
    assert not controls.thickness.isHidden() and 'Automatic' in controls.readout.text()
    assert cpr.results[0][1].reslice.slab.thickness_mm==automatic_thickness(path.source)
    controls.slider.setValue(800);ready(app,cpr,0)
    assert ui.service.view(0).slab.thickness_mm==8 and controls.exact.value()==8
    controls.exact.setValue(8.25);ready(app,cpr,0)
    assert controls.slider.value()==825 and '8.25 mm' in controls.readout.text()
    view=ui.service.view(0)
    assert view.fov_mm==before.fov_mm and view.transform==before.transform
    w.controller.select_cell(1);cpr.show('stretched');ready(app,cpr,1)
    assert ui.service.view(1).slab==SlabSettings()
    select_slab(cpr,'average');controls.exact.setValue(12);ready(app,cpr,1)
    assert ui.service.view(0).slab==view.slab and ui.service.view(1).slab.thickness_mm==12
    w.controller.select_cell(0);app.processEvents()
    cpr.mode.setCurrentIndex(cpr.mode.findData('projected'));ready(app,cpr,0)
    assert cpr.results[0][1].reslice.slab is None
    assert controls.mode.currentData()=='thin' and not controls.mode.isEnabled() and controls.note.text()
    assert ui.service.view(0).slab==view.slab
    cpr.mode.setCurrentIndex(cpr.mode.findData('stretched'));ready(app,cpr,0)
    assert cpr.results[0][1].reslice.slab.mode=='mip' and controls.exact.value()==8.25
    select_slab(cpr,'thin');ready(app,cpr,0)
    assert controls.thickness.isHidden() and ui.service.view(0).slab.thickness_mm==8.25
    assert ui.service.view(0).slab.last_thick_mode=='mip'
    select_slab(cpr,'minip');ready(app,cpr,0)
    controls.auto.click();ready(app,cpr,0)
    assert ui.service.view(0).slab.thickness_mm is None
    show(w,cpr,app,2,'orthogonal')
    assert cpr.results[2][1].reslice.slab is None and ui.service.view(2).slab==SlabSettings()
    assert w.imaging.loaded_dataset(path.source.image_id).volume is source


def test_slider_one_undo_live_updates_display_only_cache_and_stale_results(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True);select_slab(cpr,'mip');ready(app,cpr,0)
    controls=cpr.slab_controls;before=ui.service.annotations
    controls.slider.sliderPressed.emit()
    for value in (800,1000,1200):
        controls.slider.setValue(value);ready(app,cpr,0)
        assert ui.service.editing is not None and cpr.results[0][1].reslice.slab.thickness_mm==value/100
    stale=cpr.requests[0];old=cpr.results[0][1]
    controls.slider.sliderReleased.emit()
    ui.service.undo();ui.changed();ready(app,cpr,0)
    assert ui.service.annotations==before
    current=cpr.results[0]
    cpr.deliver([(stale,old,'obsolete failure')]);assert cpr.results[0] is current and not cpr.failed
    key=cpr.wanted[0];result=cpr.results[0]
    cpr.adapters[0].set_window(80,600)
    ui.service.select(path.path_id)
    saved=ui.service.new_orthogonal();ui.service.put_orthogonal(replace(saved,marker_color='#123abc',marker_visible=False));ui.changed()
    for section in ui.accordion.sections:section.toggle.setChecked(True)
    QTest.qWait(100);app.processEvents()
    assert cpr.wanted[0]==key and cpr.results[0] is result


def test_accordion_real_palette_workspace_and_refresh_transitions(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;sections=ui.accordion.sections
    assert not any(s.toggle.isChecked() for s in sections)
    ui.service.mark_saved();annotations=ui.service.annotations
    for section in sections:
        section.toggle.setChecked(True)
        assert [s.toggle.isChecked() for s in sections].count(True)==1
        ui.refresh();w.controller.select_cell(1);app.processEvents()
        assert section.toggle.isChecked()
        section.toggle.setChecked(False);assert not any(s.toggle.isChecked() for s in sections)
    ui.path_section.toggle.setChecked(True);ui.points_toggle.setChecked(True)
    assert ui.path_section.toggle.isChecked()
    ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True);cpr.rotation_section.toggle.setChecked(True)
    cpr.slab_controls.advanced.toggle.setChecked(True)
    assert cpr.cpr_section.toggle.isChecked()
    w.tool_palettes.select('segment');w.tool_palettes.select('workspace');app.processEvents()
    assert not any(s.toggle.isChecked() for s in sections)
    ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True)
    w.tool_palettes.hide();app.processEvents();w.tool_palettes.show();app.processEvents()
    assert not any(s.toggle.isChecked() for s in sections)
    ui.path_section.toggle.setChecked(True);choose(w,'standard');choose(w,'vascular');app.processEvents()
    assert not any(s.toggle.isChecked() for s in sections)
    w.tool_palettes.select('segment');ui.refresh();assert w.tool_palettes.current_key()=='segment'
    choose(w,'standard');choose(w,'vascular');app.processEvents()
    assert w.tool_palettes.current_key()=='segment'
    assert ui.service.annotations==annotations and not ui.service.dirty


@pytest.mark.parametrize('kind',['straightened','stretched'])
def test_marker_center_mapping_unchanged_and_failed_slab_recovers(cpr_scene,app,kind,tmp_path):
    from test_vascular_views_ui import wait
    w,ui,cpr,path=cpr_scene;w.controller.select_cell(0);cpr.show(kind);ready(app,cpr,0)
    saved=ui.service.new_orthogonal(position_mm=3.);ui.changed();app.processEvents()
    point=cpr.marker_pixel(0,3.);marker=cpr.markers(0)
    fov=ui.service.view(0).fov_mm;transform=ui.service.view(0).transform
    for mode in ('mip','minip','average','thin'):
        cpr.change(0,slab=SlabSettings(mode,8));ready(app,cpr,0)
        assert cpr.marker_pixel(0,3.)==point and cpr.markers(0)==marker
        assert ui.service.orthogonal(saved.view_id).position_mm==3.
        assert ui.service.view(0).fov_mm==fov and ui.service.view(0).transform==transform
        if mode=='mip':
            ui.views_section.toggle.setChecked(True);cpr.cpr_section.toggle.setChecked(True)
            cpr.rotation_section.toggle.setChecked(True);cpr.slab_controls.advanced.toggle.setChecked(True)
            QTest.qWait(50);assert w.grab().save(str(tmp_path/f'{kind}-slab.png'))
    old=cpr.results[0];compute=cpr.worker.compute
    cpr.worker.compute=lambda requests:[(r,None,'Synthetic slab error') for r in requests]
    cpr.change(0,slab=SlabSettings('mip',9));wait(app,lambda:bool(cpr.failed))
    assert cpr.results[0] is old and ui.service.view(0).slab.thickness_mm==9
    assert 'Unavailable' in w.viewports[0].plane_label.text()
    cpr.worker.compute=compute;cpr.change(0,slab=SlabSettings('mip',10));ready(app,cpr,0)
    assert not cpr.failed and cpr.results[0][1].reslice.slab.thickness_mm==10
    cached=cpr.results[0]
    choose(w,'standard');choose(w,'vascular');app.processEvents()
    assert cpr.results[0] is cached


def test_accordion_narrow_undo_redo_buttons_are_clickable(cpr_scene,app):
    w,ui,cpr,path=cpr_scene
    ui.service.update(name='Clickable history');ui.changed();expected=ui.service.annotations
    w.tool_palettes.setFixedWidth(275);w.resize(1150,650)
    ui.path_section.toggle.setChecked(True);ui.points_toggle.setChecked(False)
    QTest.qWait(100);app.processEvents()
    page=w.tool_palettes.pages['workspace']
    try:
        for button in (ui.undo_button,ui.redo_button):
            page.ensureWidgetVisible(button,0,0);app.processEvents()
            assert button.isEnabled() and button.visibleRegion().contains(button.rect().center())
            assert page.viewport().rect().contains(button.mapTo(page.viewport(),button.rect().center()))
            QTest.mouseClick(button,Qt.MouseButton.LeftButton);app.processEvents()
            assert (ui.service.annotations!=expected if button is ui.undo_button else ui.service.annotations==expected)
    finally:
        w.tool_palettes.setMinimumWidth(240);w.tool_palettes.setMaximumWidth(16777215)


def test_save_reopen_remembered_projected_slab_and_vasc07_migration(cpr_scene,app,tmp_path,monkeypatch):
    from piriview.ui.main_window import MainWindow
    w,ui,cpr,path=cpr_scene;show(w,cpr,app,0,'straightened')
    cpr.change(0,slab=SlabSettings('mip',8));ready(app,cpr,0)
    cpr.mode.setCurrentIndex(cpr.mode.findData('projected'));ready(app,cpr,0)
    w.controller.select_cell(1);cpr.show('stretched');ready(app,cpr,1)
    cpr.change(1,slab=SlabSettings('average'));ready(app,cpr,1)
    target=tmp_path/'slabs.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(target),''))
    assert w.project_actions.save();expected=ui.service.annotations
    with zipfile.ZipFile(target) as z:members={name:z.read(name) for name in z.namelist()}
    payload=json.loads(members['manifest.json'])
    assert payload['project_format_version']==46 and payload['vascular_annotations']['schema_version']==10
    assert payload['vascular_annotations']['views'][0]['slab']['thickness_mm']==8
    assert not any('slab' in name for name in members if name!='manifest.json')
    fresh=MainWindow();fresh.show();app.processEvents()
    try:
        monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(target),''))
        monkeypatch.setattr(fresh.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Open)
        fresh.project_actions.open();choose(fresh,'vascular');app.processEvents()
        restored=fresh.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
        ready(app,restored.cpr,0,1)
        assert restored.service.annotations==expected and restored.cpr.results[0][1].reslice.slab is None
        assert not restored.service.dirty and not any(s.toggle.isChecked() for s in restored.accordion.sections)
    finally:
        fresh.controller.vascular.restore();fresh.controller.notify_vascular_changed();fresh.close();fresh.deleteLater();app.processEvents()
    payload.pop('workspace_state')
    payload['project_format_version']=37;payload['vascular_annotations']['schema_version']=4
    members['manifest.json']=json.dumps(payload).encode()
    legacy=tmp_path/'old37.piriview'
    with zipfile.ZipFile(legacy,'w') as z:
        for name,value in members.items():z.writestr(name,value)
    document,_=w.controller.read_project(legacy)
    assert all(v.slab.mode=='thin' for v in document.vascular_annotations.views)
