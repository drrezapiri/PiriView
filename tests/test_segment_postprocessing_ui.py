"""Actual Apply/Undo workflow and distinct compact post-processing controls."""
import numpy as np
from test_segment_editing_ui import app, viewer, roi_viewer, segment_viewer
from test_segment_editing import stroke


def test_postprocess_mode_apply_scroll_undo_and_control_units(app, segment_viewer):
    w = segment_viewer; c = w.controller; panel = w.segment_controls
    stroke(c, [(8., 8.)], cell=2)
    before = c.segmentation.label()[0].values.copy()
    panel.mode_combo.setCurrentIndex(panel.mode_combo.findData("postprocess")); app.processEvents()
    p = panel.postprocessing
    assert p.isVisible() and not panel.brush_widget.isVisible()
    assert not panel.threshold_widget.isVisible() and not panel.contours.isVisible()
    assert w.segment_presenter.mode == "none" and p.apply.isEnabled()
    p.operation.setCurrentIndex(p.operation.findData("dilate")); p.radius.setValue(3)
    p.apply.click(); app.processEvents()
    after = c.segmentation.label()[0].values.copy()
    assert np.count_nonzero(after) > np.count_nonzero(before), p.summary.text()
    assert c.segmentation.stroke is None and "Undo" in p.summary.text()
    c.set_slice(2, c.navigation.state(2).slice_index+1); app.processEvents()
    np.testing.assert_array_equal(c.segmentation.label()[0].values, after)
    panel.undo_button.click(); np.testing.assert_array_equal(c.segmentation.label()[0].values, before)
    p.operation.setCurrentIndex(p.operation.findData("fill_holes"))
    p.scope.setCurrentIndex(p.scope.findData("all_planes"))
    assert p.limit.suffix() == " mm²"
    p.scope.setCurrentIndex(p.scope.findData("volume")); assert p.limit.suffix() == " mm³"
    p.scope.setCurrentIndex(p.scope.findData("all_planes"))
    p.operation.setCurrentIndex(p.operation.findData("erode"))
    assert p.scope.currentData() == "volume"
    c.segmentation.update_label(c.segmentation.selected, locked=True); c.segment_tools.changed(); app.processEvents()
    assert not p.apply.isEnabled()


def test_postprocess_progress_queued_to_ui_and_cancel_acknowledged(app, segment_viewer):
    from threading import Event
    from types import SimpleNamespace
    import pytest
    from PySide6.QtCore import QThread, QTimer
    from PySide6.QtWidgets import QApplication
    from piriview.ui.background import run_effect_task, _EffectProgress
    from piriview.segmentation.processing_memory import report
    from piriview.segmentation.effects import check_cancel, EffectCancelled
    event=Event();seen=[]
    before=segment_viewer.controller.segmentation.label()[0].values.copy()
    def calculate(request):
        assert QThread.currentThread()!=app.thread()
        report(25,"Joining components across slab boundaries")
        if not event.wait(3):raise AssertionError("Qt cancellation did not arrive")
        check_cancel(event)
    timer=QTimer()
    def inspect():
        dialog=QApplication.activeModalWidget()
        if isinstance(dialog,_EffectProgress) and dialog.bar.value()==25:
            seen.append(dialog.message.text())
            timer.stop();dialog.cancel_button.click()
    timer.timeout.connect(inspect);timer.start(10)
    try:
        with pytest.raises(EffectCancelled):
            run_effect_task(segment_viewer,SimpleNamespace(cancel_event=event),calculate)
    finally:timer.stop()
    assert seen==["Joining components across slab boundaries"]
    np.testing.assert_array_equal(segment_viewer.controller.segmentation.label()[0].values,before)


def test_actual_final_preparation_stays_in_worker_and_cancels(app,segment_viewer,monkeypatch):
    import pytest
    from PySide6.QtCore import QThread,QTimer
    from PySide6.QtWidgets import QApplication
    from piriview.ui.background import run_effect_task,_EffectProgress
    from piriview.segmentation import result_preparation as preparation
    from piriview.segmentation.postprocessing import calculate_postprocess
    from piriview.segmentation.effects import check_cancel,EffectCancelled
    c=segment_viewer.controller
    stroke(c,[(8.,8.)],cell=2)
    original=c.segmentation.label()[0]
    job=c.segment_tools.prepare_postprocess(2,operation='dilate',radius_mm=3.)
    def final(*args,**kwargs):
        assert QThread.currentThread()!=app.thread()
        assert job.request.cancel_event.wait(3),'Qt final-phase Cancel did not arrive'
        check_cancel(job.request.cancel_event)
    monkeypatch.setattr(preparation,'immutable_patch',final)
    seen=[];timer=QTimer()
    def inspect():
        dialog=QApplication.activeModalWidget()
        if isinstance(dialog,_EffectProgress) and dialog.message.text()=='Preparing immutable result':
            seen.append(dialog.bar.value());timer.stop();dialog.cancel_button.click()
    timer.timeout.connect(inspect);timer.start(10)
    try:
        with pytest.raises(EffectCancelled):run_effect_task(segment_viewer,job.request,calculate_postprocess)
    finally:timer.stop();c.segmentation.cancel_stroke()
    assert seen==[92]
    assert c.segmentation.label()[0] is original
