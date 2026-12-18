"""Actual Segment palette effects and AI-pair menu integration."""
import numpy as np
import pytest
from PySide6.QtCore import Qt, QTimer, QThread
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
from piriview.ui.segment_editing import TrainingExportDialog
from test_segment_editing_ui import segment_viewer, roi_viewer, viewer, app
from test_measurement_ui import pixel_position
from qt_events import hover


def test_slice_threshold_apply_undo_remove(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = w.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData("semi_auto"))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData("threshold"))
    p.threshold_minimum.setValue(-1e6); p.threshold_maximum.setValue(1e6)
    before = len(c.segmentation._undo)
    p.effect_apply_button.click(); app.processEvents()
    assert c.segmentation.stroke is None
    committed = c.segmentation.label()[0].values.copy()
    assert committed.any() and len(c.segmentation._undo) == before+1
    assert not p.brush_button.isChecked() and not w.viewports[2].segment_mode
    p.undo_button.click(); assert not c.segmentation.label()[0].values.any()
    p.redo_button.click(); np.testing.assert_array_equal(c.segmentation.label()[0].values, committed)
    p.effect_operation.setCurrentIndex(1)
    p.effect_apply_button.click()
    assert not c.segmentation.label()[0].values.any()


def test_applied_segmentation_survives_navigation_settings_tools_escape(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = w.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData("semi_auto"))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData("threshold"))
    p.effect_scope.setCurrentIndex(p.effect_scope.findData("volume"))
    p.effect_apply_button.click()
    committed = c.segmentation.label()[0].values.copy()
    assert committed.any()
    for action in (lambda: p.threshold_minimum.setValue(-999), lambda: c.set_slice(2, 3),
                   lambda: c.set_orientation(2, "coronal"), lambda: p.effect_tool_combo.setCurrentIndex(0),
                   lambda: w.tool_palettes.select("measure")):
        action(); app.processEvents()
        assert c.segmentation.stroke is None
        np.testing.assert_array_equal(c.segmentation.label()[0].values, committed)
    w.tool_palettes.select("segment")
    w.viewports[2].setFocus(); app.processEvents()
    QTest.keyClick(w.viewports[2], Qt.Key.Key_Escape)
    np.testing.assert_array_equal(c.segmentation.label()[0].values, committed)
    p.undo_button.click(); assert not c.segmentation.label()[0].values.any()


def test_training_export_menu_and_privacy_default(app, segment_viewer, tmp_path, monkeypatch):
    w = segment_viewer; p = w.segment_controls
    d = TrainingExportDialog(w)
    assert not d.names.isChecked()
    d.case_id.setText("../bad"); d.accept()
    assert d.result() != QDialog.DialogCode.Accepted and d.status.text()
    d.deleteLater()
    monkeypatch.setattr(TrainingExportDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    p.export_pair_full_action.trigger()
    assert (tmp_path / "case_001/case_001_image.nii.gz").exists()
    assert (tmp_path / "case_001/case_001_seg.nii.gz").exists()


def test_distinct_tools_volume_extent_and_range_reset(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = w.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData("semi_auto"))
    assert p.brush_widget.isVisible() and not p.effect_actions_widget.isVisible()
    p.brush_button.click()
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData("threshold"))
    assert not p.brush_button.isChecked() and not p.brush_widget.isVisible()
    assert p.threshold_scope_widget.isVisible() and not p.grow_widget.isVisible()
    p.threshold_minimum.setValue(-1e9); p.threshold_maximum.setValue(1e9)
    p.effect_scope.setCurrentIndex(p.effect_scope.findData("volume"))
    p.effect_apply_button.click()
    assert np.count_nonzero(c.segmentation.label()[0].values) == c.segmentation.label()[0].values.size
    p.undo_button.click()
    p.effect_scope.setCurrentIndex(p.effect_scope.findData("range"))
    assert c.segmentation.stroke is None and p.slice_range_widget.isVisible()
    p.slice_first.setValue(2); p.slice_last.setValue(3)
    p.effect_apply_button.click()
    _, _, _, dataset = c.segment_tools.source(2)
    axis = ("axial", "coronal", "sagittal").index(c.navigation.state(2).orientation)
    assert np.count_nonzero(c.segmentation.label()[0].values) == 2*dataset.volume.size//dataset.shape[axis]
    c.set_orientation(2, "sagittal")
    assert p.slice_first.value() == 1 and p.slice_last.value() == dataset.shape[2]
    assert "Sagittal source slices" in p.slice_range_hint.text()


@pytest.mark.parametrize("kind", ["seeded", "seeded3d"])
def test_real_seed_click_adds_again_and_undoes_one_click(app, segment_viewer, kind):
    w = segment_viewer; c = w.controller; p = w.segment_controls; v = w.viewports[2]
    p.mode_combo.setCurrentIndex(p.mode_combo.findData("semi_auto"))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData(kind))
    p.threshold_minimum.setValue(-1e9); p.threshold_maximum.setValue(1e9)
    p.grow_area.setValue(.1); p.grow_volume.setValue(.1)
    assert p.grow_widget.isVisible() and not p.brush_widget.isVisible()
    assert p.threshold_scope_widget.isVisible() == (kind == "seeded3d")
    assert not p.effect_apply_button.isVisible()
    assert p.grow_connectivity.currentData() == (6 if kind == "seeded3d" else 4)
    if kind == "seeded3d": p.seed_preview.setChecked(False)
    p.seed_button.click()
    pos = pixel_position(v, 10, 10)
    hover(v, pixel_position(v, 9, 9)); app.processEvents()
    hover(v, pos); app.processEvents()
    assert v.image_label.smart_seed_cursor is not None and v.image_label.brush_cursor is None
    nav = c.navigation.workspace_snapshot()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pos)
    first = c.segmentation.label()[0].values.copy()
    assert first.any(), p.status.text()
    assert c.segmentation.stroke is None and "Growth limit reached" in p.effect_summary.text()
    assert c.navigation.workspace_snapshot() == nav and not c.measurements.records()
    before = len(c.segmentation._undo)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pos)
    second = c.segmentation.label()[0].values.copy()
    assert np.count_nonzero(second) == 2*np.count_nonzero(first)
    assert len(c.segmentation._undo) == before+1
    p.undo_button.click(); np.testing.assert_array_equal(c.segmentation.label()[0].values, first)
    p.redo_button.click(); np.testing.assert_array_equal(c.segmentation.label()[0].values, second)
    p.grow_connectivity.setCurrentIndex(1)
    assert p.grow_contacts.maximum() == (26 if kind == "seeded3d" else 8)
    p.grow_contacts.setValue(p.grow_contacts.maximum()); p.grow_connectivity.setCurrentIndex(0)
    assert p.grow_contacts.value() == (6 if kind == "seeded3d" else 4)
    w.wl_tool_button.setChecked(True)
    assert not v.segment_mode and not p.seed_button.isChecked()


def test_effect_worker_cancellation_keeps_gui_responsive_and_owner_unchanged(app, segment_viewer, monkeypatch):
    from piriview.segmentation import effects
    from piriview.ui.background import _EffectProgress
    w = segment_viewer; c = w.controller; p = w.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData("semi_auto"))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData("threshold"))
    worker_threads = []
    def work(request):
        worker_threads.append(QThread.currentThread())
        assert request.cancel_event.wait(5), "GUI did not process Cancel"
        effects.check_cancel(request.cancel_event)
    monkeypatch.setattr(effects, "calculate_effect", work)
    ticks = []
    def cancel():
        progress = w.findChild(_EffectProgress)
        assert progress is not None
        ticks.append(True)
        progress.cancel_button.click()
    QTimer.singleShot(30, cancel)
    p.effect_apply_button.click()
    assert ticks and worker_threads[0] != app.thread()
    assert c.segmentation.stroke is None and not c.segmentation.label()[0].values.any()
    assert "cancelled" in p.effect_summary.text()
    assert p.effect_apply_button.isEnabled()
