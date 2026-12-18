import os,time
from pathlib import Path
from threading import Event
import numpy as np
import pytest
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from test_import_ui import app,viewer
from test_lung_masking_ui import scene,mask_button
from test_lung_workspace import lung
from test_viewer_workspaces import choose
from piriview.ui.mask_volume import MaskVolumeDialog
from piriview.ui.workspaces.lung_segmentation import LungSegmentation
from piriview.app import lung_perfusion
from piriview.segmentation import perfusion
from piriview.segmentation.service import sample_labels


def wait_for(app,predicate):
    end=time.monotonic()+8
    while time.monotonic()<end and not predicate():app.processEvents();QTest.qWait(10)
    assert predicate()


def loaded(viewer,app,tmp_path,monkeypatch):
    scene(viewer,tmp_path,monkeypatch)
    def execute(dialog):
        dialog.select_all(True);dialog.create_volume();assert dialog.result_id
        return 0
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click()
    ui=viewer.workspace_manager.context_area.currentWidget().findChild(LungSegmentation)
    wait_for(app,lambda:ui.generate.isEnabled())
    return ui


def test_range_slider_drag_flash_and_active_slice_preview(viewer,app,tmp_path,monkeypatch):
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    assert ui.range==perfusion.intensity_range(ui.source,Event())
    c=viewer.controller
    before=c.segmentation.maps();revision=c.segmentation.revision
    ui.preview.click()
    c.set_slice(0,3)
    wait_for(app,lambda:ui.image is not None)
    for value in (200000,500000,800000):
        # sliderDown represents an ongoing drag: valueChanged must run before release.
        ui.slider.setSliderDown(True);ui.slider.setSliderPosition(value)
        wait_for(app,lambda:ui.image is not None)
        assert ui.cutoff.value()==pytest.approx(ui.range[0]+(ui.range[1]-ui.range[0])*value/1000000)
        for row,col in np.argwhere(np.isfinite(ui.samples)&(ui.samples<=ui.cutoff.value())):
            color=ui.image.pixelColor(int(col),int(row))
            assert (color.red(),color.green(),color.blue(),color.alpha())==(255,255,0,190)
    ui.slider.setSliderDown(False)
    assert ui.flash.interval()==250
    ui.toggle_flash();assert not ui.highlight
    ui.toggle_flash();assert ui.highlight
    assert c.segmentation.revision==revision and c.segmentation.maps()==before
    for cell in (1,2,0):
        c.select_cell(cell);c.set_slice(cell,1)
        wait_for(app,lambda:ui.image is not None and ui.target[0]==cell)
        for i,v in enumerate(viewer.viewports):
            assert ('lung-perfusion' in v.image_label.annotation_layers)==(i==cell)
        result=perfusion.generate(ui.source,ui.cutoff.value(),Event())
        _,plane,shape,mapping=ui.target
        labels=sample_labels(result,mapping.plane(plane),shape)
        np.testing.assert_array_equal(np.isfinite(ui.samples)&(ui.samples<=ui.cutoff.value()),labels==1)
    ui.preview.click();assert all('lung-perfusion' not in v.image_label.annotation_layers for v in viewer.viewports)
    assert not ui.flash.isActive()


def test_generation_normal_palette_editing_and_workspace_invalidation(viewer,app,tmp_path,monkeypatch):
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    c=viewer.controller;original=ui.source.mask
    ui.cutoff.setValue(sum(ui.range)/2)
    ui.generate.click();app.processEvents()
    identity=c.segmentation.selected[0]
    assert identity!=original.segmentation_id
    item=c.segmentation.get(identity)
    assert [l.name for l in item.labels]==['Perfusion defect','Normal perfusion']
    assert c.segmentation.get(original.segmentation_id) is original
    for cell in range(3):assert identity in {o[0] for o in c.segmentation_options(cell)}
    # Ordinary label visibility/locking and shared history retain authority.
    c.set_segment_visible(0,identity,2,False)
    assert not c.segmentation.label((identity,2))[1].visible
    c.set_segment_visible(0,identity,2,True)
    c.segmentation.select((identity,2))
    assert c.segmentation.selected==(identity,2)
    ui.preview.click();wait_for(app,lambda:ui.image is not None)
    choose(viewer,'standard')
    assert not ui.flash.isActive() and not ui.preview.isChecked()
    assert all('lung-perfusion' not in v.image_label.annotation_layers for v in viewer.viewports)
    choose(viewer,'lung');wait_for(app,lambda:ui.generate.isEnabled())
    assert not ui.preview.isChecked()


@pytest.mark.parametrize('outcome',['cancel','stale','workspace'])
def test_generation_failure_has_no_publication(viewer,app,tmp_path,monkeypatch,outcome):
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    before=len(viewer.controller.segmentation.maps())
    def operation(parent,message,compute,**kwargs):
        cancel=Event()
        if outcome=='cancel':cancel.set()
        result=compute(cancel,lambda *args:None)
        if outcome=='stale':viewer.controller.segmentation.select((ui.source.mask.segmentation_id,ui.source.label_values[0]))
        if outcome=='workspace':choose(viewer,'standard')
        return result
    monkeypatch.setattr('piriview.ui.workspaces.lung_segmentation.run_batch_task',operation)
    ui.generate.click()
    assert len(viewer.controller.segmentation.maps())==before
    assert ui.message.text()


def test_disabled_before_mask_and_ui_capture(viewer,app,tmp_path,monkeypatch):
    panel=lung(viewer);ui=panel.findChild(LungSegmentation)
    assert not ui.generate.isEnabled() and 'masked Fusion' in ui.message.text()
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    from piriview.ui.vascular.section import ToolSection
    panel=viewer.workspace_manager.context_area.currentWidget()
    next(s for s in panel.findChildren(ToolSection) if s.toggle.text()=='Segmentation').toggle.click()
    viewer.resize(1280,800);app.processEvents()
    assert ui.slider.hasTracking() and ui.generate.isVisible()
    assert ui.generate.width()>=ui.generate.minimumSizeHint().width()
    ui.cutoff.setValue(ui.range[1])
    ui.preview.click()
    try:wait_for(app,lambda:ui.image is not None)
    except AssertionError:
        pytest.fail(str((ui.message.text(),ui.active,ui.valid(),ui.target,ui.preview.isChecked(),viewer.controller.active_cell_id())))
    root=Path(os.environ.get('LUNG_SCREENSHOT_DIR',tmp_path));root.mkdir(exist_ok=True)
    viewer.grab().save(str(root/f'lung03-{os.environ.get("QT_SCALE_FACTOR","1")}.png'))
    assert viewer.height()<=800


def test_preview_uses_slice_worker_only_and_discards_stale_work(viewer,app,tmp_path,monkeypatch):
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    started,release=Event(),Event()
    original=ui.preview_worker.compute
    def slow(source,target,cancel,progress):
        started.set()
        assert release.wait(5)
        return original(source,target,cancel,progress)
    ui.preview_worker.compute=slow
    monkeypatch.setattr(perfusion,'generate',lambda *args:pytest.fail('Preview attempted 3D generation'))
    monkeypatch.setattr(perfusion,'intensity_range',lambda *args:pytest.fail('Preview repeated 3D range scan'))
    ui.preview.click()
    try:
        wait_for(app,started.is_set)
        viewer.controller.select_cell(2);viewer.controller.set_slice(2,1)
        assert ui.image is None
        ui.slider.setValue(1000000)
    finally:release.set()
    wait_for(app,lambda:ui.image is not None and ui.target[0]==2)
    ui.flash.stop();ui.highlight=True
    assert 'lung-perfusion' not in viewer.viewports[0].image_label.annotation_layers
    viewer.workspace_presentations.load_fusion(ui.source.fusion_id)
    app.processEvents()
    # Reassignment clears the previous overlay synchronously before debounced work.
    assert ui.image is None
    choose(viewer,'standard')
    assert not ui.flash.isActive()


def test_range_failure_can_retry_same_source_and_pending_edit_blocks_generation(viewer,app,tmp_path,monkeypatch):
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    identity=ui.source.fusion_id
    ui.range_ready(0,'error','Synthetic memory failure')
    assert not ui.generate.isEnabled() and ui.source is None
    viewer.workspace_presentations.load_fusion(identity)
    wait_for(app,lambda:ui.generate.isEnabled())
    before=len(viewer.controller.segmentation.maps())
    monkeypatch.setattr(viewer.controller,'require_presentation_transition',lambda:(_ for _ in ()).throw(ValueError('Finish current edit')))
    ui.generate.click()
    assert len(viewer.controller.segmentation.maps())==before


def test_uninterrupted_drag_updates_before_release(viewer,app,tmp_path,monkeypatch):
    from PySide6.QtCore import QTimer
    ui=loaded(viewer,app,tmp_path,monkeypatch)
    ui.preview.click();wait_for(app,lambda:ui.image is not None)
    during=[];original=ui.paint_samples
    def paint():
        during.append(ui.slider.isSliderDown());original()
    monkeypatch.setattr(ui,'paint_samples',paint)
    timer=QTimer(ui);timer.setInterval(5)
    timer.timeout.connect(lambda:ui.slider.setSliderPosition((ui.slider.sliderPosition()+10000)%1000000))
    ui.slider.setSliderDown(True);timer.start()
    try:QTest.qWait(180)
    finally:timer.stop();ui.slider.setSliderDown(False)
    assert sum(during)>=2  # Updates happened during continuous input, not only on release.
