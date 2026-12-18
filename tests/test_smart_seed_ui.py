"""Real seed gestures, reviewable drafts, recomputation and cancellation."""
import numpy as np
import pytest
from PySide6.QtCore import Qt, QTimer, QThread
from PySide6.QtTest import QTest
from piriview.ui.background import _EffectProgress
from test_segment_editing_ui import segment_viewer, roi_viewer, viewer, app
from test_measurement_ui import pixel_position


def configure(w, auto=True, compact=False):
    p = w.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData('semi_auto'))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('seeded3d'))
    p.seed_threshold_mode.setCurrentIndex(int(auto))
    p.seed_growth_mode.setCurrentIndex(int(compact))
    p.grow_volume.setValue(.1)
    return p


def click_seed(w):
    p = w.segment_controls
    p.seed_button.click()
    QTest.mouseClick(w.viewports[2], Qt.MouseButton.LeftButton,
                    pos=pixel_position(w.viewports[2], 10, 10))


def test_real_smart_click_preview_adjust_same_seed_accept_and_undo(app, segment_viewer):
    w = segment_viewer; c = w.controller; s = c.segmentation
    p = configure(w)
    before = len(s._undo)
    click_seed(w)
    smart = w.segment_presenter.smart_seed
    seed = smart.seed
    assert seed is not None, p.effect_summary.text()
    assert s.stroke is not None and not s.stroke.computing
    assert not s.label()[0].values.any() and len(s._undo) == before
    assert s.display_map(s.label()[0]).values.any()
    assert p.smart_accept.isEnabled() and 'estimated' in p.seed_estimate.text()
    p.threshold_minimum.setValue(p.threshold_minimum.value() - 1)
    QTest.qWait(300)
    assert smart.seed == seed and smart.override_threshold
    assert s.stroke is not None, p.effect_summary.text()
    p.smart_accept.click()
    assert s.stroke is None and smart.seed is None
    assert s.label()[0].values.any() and len(s._undo) == before + 1
    committed = s.label()[0].values.copy()
    p.undo_button.click(); assert not s.label()[0].values.any()
    p.redo_button.click(); np.testing.assert_array_equal(s.label()[0].values, committed)


@pytest.mark.parametrize('action', ['cancel', 'escape', 'switch'])
def test_unaccepted_smart_preview_is_discarded(app, segment_viewer, action):
    w = segment_viewer; s = w.controller.segmentation; p = configure(w)
    before = len(s._undo)
    click_seed(w)
    assert s.stroke is not None
    if action == 'cancel': p.smart_cancel.click()
    elif action == 'escape':
        w.viewports[2].setFocus(); app.processEvents()
        QTest.keyClick(w.viewports[2], Qt.Key.Key_Escape)
    else: p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('brush'))
    app.processEvents()
    assert s.stroke is None and not s.label()[0].values.any() and len(s._undo) == before
    assert w.segment_presenter.smart_seed.seed is None
    if action == 'switch':
        assert not p.smart_seed_widget.isVisible() and not p.seed_button.isChecked()


def test_modes_independent_and_compact_parameters_recompute(app, segment_viewer):
    w = segment_viewer; p = configure(w, auto=False, compact=True)
    p.threshold_minimum.setValue(-1e9); p.threshold_maximum.setValue(1e9)
    assert p.seed_shape_strength.isVisible() and not hasattr(p, "seed_size_override")
    click_seed(w)
    smart = w.segment_presenter.smart_seed; seed = smart.seed
    assert seed is not None, p.effect_summary.text()
    p.seed_shape_strength.setValue(.8)
    QTest.qWait(300)
    assert smart.seed == seed and w.controller.segmentation.stroke is not None
    p.seed_growth_mode.setCurrentIndex(0)
    assert smart.enabled  # Manual + Free also supports preview.
    assert not p.seed_shape_strength.isVisible()
    p.seed_preview.setChecked(False)
    assert not smart.enabled and w.controller.segmentation.stroke is None


def test_smart_worker_cancel_processes_events_and_keeps_owner_atomic(app, segment_viewer, monkeypatch):
    from piriview.segmentation import effects
    w = segment_viewer; p = configure(w); s = w.controller.segmentation
    threads, ticks = [], []
    def work(request):
        assert request.smart_seed.auto_threshold
        threads.append(QThread.currentThread())
        assert request.cancel_event.wait(5), 'GUI did not process cancellation'
        effects.check_cancel(request.cancel_event)
    monkeypatch.setattr(effects, 'calculate_effect', work)
    def cancel():
        progress = w.findChild(_EffectProgress)
        assert progress is not None
        ticks.append(True); progress.cancel_button.click()
    QTimer.singleShot(30, cancel)
    click_seed(w)
    assert ticks and threads[0] != app.thread()
    assert s.stroke is None and not s.label()[0].values.any()
    assert 'cancelled' in p.effect_summary.text().lower()
    assert not p.smart_accept.isEnabled()


@pytest.mark.parametrize('auto',[False,True])
@pytest.mark.parametrize('compact',[False,True])
def test_multiple_editable_seeds_one_preview_accept_and_global_undo(app,segment_viewer,auto,compact):
    w=segment_viewer;c=w.controller;s=c.segmentation;p=configure(w,auto,compact)
    p.threshold_minimum.setValue(-1e9);p.threshold_maximum.setValue(1e9)
    p.grow_volume.setValue(1.)
    before=len(s._undo)
    click_seed(w)
    QTest.mouseClick(w.viewports[2],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[2],12,12))
    smart=w.segment_presenter.smart_seed
    assert len(smart.seeds)==2,p.effect_summary.text()
    assert p.seed_list.count()==2 and not s.label()[0].values.any() and len(s._undo)==before
    assert 'Preview:' in p.effect_summary.text() and 'Applied:' not in p.effect_summary.text()
    p.seed_list.setCurrentRow(0);p.seed_remove.click();QTest.qWait(300)
    assert len(smart.seeds)==1 and s.stroke is not None
    assert len(s._undo)==before
    w.segment_presenter.shortcut('Ctrl+Z')
    assert not smart.seeds and s.stroke is None and len(s._undo)==before
    assert 'Preview: 0' in p.effect_summary.text()
    # Still armed: add a fresh seed, then accept the entire edit.
    QTest.mouseClick(w.viewports[2],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[2],10,10))
    assert s.stroke is not None,p.effect_summary.text()
    p.smart_accept.click()
    assert s.label()[0].values.any() and len(s._undo)==before+1
    assert 'Applied:' in p.effect_summary.text() and 'mL' in p.effect_summary.text()
    p.undo_button.click();assert not s.label()[0].values.any()


def test_brush_recalculates_every_seed_and_per_seed_corrections(app,segment_viewer):
    w=segment_viewer;p=configure(w);p.grow_volume.setValue(1.)
    click_seed(w)
    QTest.mouseClick(w.viewports[2],Qt.MouseButton.LeftButton,pos=pixel_position(w.viewports[2],15,15))
    smart=w.segment_presenter.smart_seed;seeds=[s.voxel for s in smart.seeds];previous=smart.estimates
    assert len(seeds)==2 and previous[0][1]!=previous[1][1]
    p.seed_list.setCurrentRow(0);p.threshold_minimum.setValue(p.threshold_minimum.value()-1);QTest.qWait(300)
    assert smart.seeds[0].correction is not None and smart.seeds[1].correction is None
    p.diameter.setValue(4.);QTest.qWait(300)
    assert [s.voxel for s in smart.seeds]==seeds and not smart.override_threshold
    assert all(a[1]!=b[1] for a,b in zip(previous,smart.estimates))
    assert w.controller.user_preferences().segment_brush_diameter_mm==4.
    assert not w.controller.segmentation.label()[0].values.any()
    assert p.brush_size_widget.isVisible() and not p.brush_widget.isVisible()
    # Parameter refresh/navigation cannot silently change the selected modes.
    w.segment_presenter.refresh()
    assert p.seed_threshold_mode.currentData() and p.seed_preview.isChecked()


@pytest.mark.parametrize('auto,compact',[(False,False),(True,False),(False,True),(True,True)])
def test_immediate_apply_and_saved_modes(app,segment_viewer,auto,compact):
    w=segment_viewer;s=w.controller.segmentation;p=configure(w,auto,compact)
    p.threshold_minimum.setValue(-1e9);p.threshold_maximum.setValue(1e9)
    p.seed_preview.setChecked(False)
    before=len(s._undo);click_seed(w)
    assert s.stroke is None and s.label()[0].values.any(),p.effect_summary.text()
    assert len(s._undo)==before+1 and not w.segment_presenter.smart_seed.seeds
    pref=w.controller.user_preferences()
    assert pref.seed_threshold_mode==('adaptive' if auto else 'manual')
    assert pref.seed_growth_mode==('compact' if compact else 'free')
    assert pref.seed_preview is False
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('brush'))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('seeded3d'))
    assert bool(p.seed_threshold_mode.currentData())==auto and bool(p.seed_growth_mode.currentData())==compact


def test_invalid_correction_can_be_repaired_without_new_seed(app,segment_viewer):
    w=segment_viewer;p=configure(w);click_seed(w)
    smart=w.segment_presenter.smart_seed;seed=smart.seed
    p.threshold_minimum.setValue(p.threshold_maximum.value()+1);QTest.qWait(300)
    assert smart.seed==seed and smart.failed and not p.smart_accept.isEnabled()
    p.threshold_minimum.setValue(-1e9);p.threshold_maximum.setValue(1e9);QTest.qWait(300)
    assert smart.seed==seed and p.smart_accept.isEnabled() and not smart.failed
    assert not w.controller.segmentation.label()[0].values.any()
