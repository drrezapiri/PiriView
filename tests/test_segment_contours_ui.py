"""Real mouse key drawing, recall/edit, interpolation and palette separation."""
from time import monotonic
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from test_segment_editing_ui import app, viewer, roi_viewer, segment_viewer
from test_measurement_ui import pixel_position
from test_fusion_ui import move


def settle(w, app):
    worker = w.segment_presenter.contours.worker
    deadline = monotonic()+8
    while worker.current is not None or worker.pending is not None:
        app.processEvents(); QTest.qWait(10)
        assert monotonic() < deadline, "Magnetic worker did not finish"
    app.processEvents()


def select_tool(w):
    p = w.segment_controls
    p.mode_combo.setCurrentIndex(p.mode_combo.findData("semi_auto"))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData("magnetic"))
    p.contours.edge.setValue(0); p.contours.smooth.setValue(0); p.contours.margin.setValue(1)
    return p.contours


def draw(w, app, index):
    c = w.controller; v = w.viewports[2]; p = w.segment_controls.contours
    c.set_slice(2, index); p.draw.click(); app.processEvents()
    assert w.segment_presenter.mode == "magnetic_draw"
    for row, col in ((4, 4), (4, 12), (12, 12), (12, 4)):
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, row, col))
        settle(w, app)
    assert len(c.segmentation.contour_draft.anchors) == 4
    p.close.click(); settle(w, app)
    assert c.segmentation.contour_draft is None, p.summary.text()


def test_draw_scroll_recall_edit_apply_and_undo(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = select_tool(w); v = w.viewports[2]
    assert p.isVisible() and not w.segment_controls.threshold_widget.isVisible()
    draw(w, app, 2); draw(w, app, 6)
    assert p.keys.count() == 2 and not c.segmentation.label()[0].values.any()
    assert not c.measurements.records()
    p.previous.click(); app.processEvents()
    assert c.navigation.state(2).slice_index == 2
    assert v.image_label.contour_overlays
    p.edit.click(); app.processEvents()
    start, end = pixel_position(v, 4, 4), pixel_position(v, 3, 4)
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=start)
    move(v, end)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=end)
    settle(w, app)
    assert c.segmentation.contour_draft is None, p.summary.text()
    before = len(c.segmentation._undo)
    p.apply.click(); app.processEvents()
    assert c.segmentation.stroke is None and len(c.segmentation._undo) == before+1
    actual = c.segmentation.label()[0].values.copy()
    assert actual.any()
    c.set_slice(2, 4); app.processEvents()
    np.testing.assert_array_equal(c.segmentation.label()[0].values, actual)
    w.segment_controls.undo_button.click()
    assert not c.segmentation.label()[0].values.any()
    assert len(c.segmentation.label()[1].key_contours) == 2
    w.segment_controls.redo_button.click()
    np.testing.assert_array_equal(c.segmentation.label()[0].values, actual)


def test_cancel_draft_and_switch_tools_keep_saved_keys(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = select_tool(w); v = w.viewports[2]
    draw(w, app, 2)
    p.draw.click(); app.processEvents()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, 5, 5)); settle(w, app)
    c.set_slice(2, 3); app.processEvents()
    assert c.segmentation.contour_draft is None
    assert len(c.segmentation.label()[1].key_contours) == 1
    w.segment_controls.effect_tool_combo.setCurrentIndex(0); app.processEvents()
    assert not v.segment_contour_mode and not v.image_label.contour_overlays
    assert not c.segmentation.label()[0].values.any()
    assert w.segment_presenter.contours.worker.pending is None


def test_pending_result_after_cancel_cannot_recreate_key(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = select_tool(w); v = w.viewports[2]
    p.draw.click()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, 4, 4))
    p.cancel.click(); app.processEvents(); QTest.qWait(100); app.processEvents()
    assert c.segmentation.contour_draft is None
    assert not c.segmentation.label()[1].key_contours


@pytest.mark.parametrize("zoom_steps", [-2, 0, 2])
def test_click_start_closes_key_at_screen_distance_and_is_one_undo(app, segment_viewer, zoom_steps):
    w = segment_viewer; c = w.controller; p = select_tool(w); v = w.viewports[2]
    c.change_view(2, "zoom", steps=zoom_steps)
    p.draw.click(); app.processEvents()
    before = len(c.segmentation._undo)
    for row, col in ((8, 8), (8, 16), (16, 16), (16, 8)):
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, row, col))
        settle(w, app)
    assert len(c.segmentation.contour_draft.anchors) == 4
    start = pixel_position(v, 8, 8) + QPoint(10, 0)
    move(v, start); settle(w, app)
    assert c.segmentation.contour_draft is not None  # Hover does not close.
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=start); settle(w, app)
    assert c.segmentation.contour_draft is None, p.summary.text()
    assert not p.draw.isChecked()
    assert len(c.segmentation.label()[1].key_contours[0].anchors) == 4
    assert len(c.segmentation._undo) == before + 1
    assert not c.segmentation.label()[0].values.any()
    w.segment_controls.undo_button.click()
    assert not c.segmentation.label()[1].key_contours
    w.segment_controls.redo_button.click()
    assert len(c.segmentation.label()[1].key_contours) == 1


def test_click_start_with_two_anchors_keeps_draft_editable(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = select_tool(w); v = w.viewports[2]
    p.draw.click(); app.processEvents()
    for row, col in ((4, 4), (4, 12), (4, 4)):
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, row, col))
        settle(w, app)
    assert len(c.segmentation.contour_draft.anchors) == 2
    assert "three anchors" in p.summary.text()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, 12, 12)); settle(w, app)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, 4, 4)); settle(w, app)
    assert c.segmentation.contour_draft is None, p.summary.text()
    assert len(c.segmentation.label()[1].key_contours[0].anchors) == 3


def test_image_refinement_controls_apply_once_and_retain_keys(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = select_tool(w)
    assert not p.refine.isChecked() and not p.refinement_settings.isVisible()
    draw(w, app, 2); draw(w, app, 6)
    keys = c.segmentation.label()[1].key_contours
    p.refine.click(); app.processEvents()
    assert p.refinement_settings.isVisible()
    p.displacement.setValue(1.5)
    before = len(c.segmentation._undo)
    p.apply.click(); app.processEvents()
    assert c.segmentation.stroke is None
    assert len(c.segmentation._undo) == before+1
    assert c.segmentation.label()[1].key_contours == keys
    assert 'Applied' in p.summary.text()
    values = c.segmentation.label()[0].values.copy()
    c.set_slice(2, 4); app.processEvents()
    np.testing.assert_array_equal(c.segmentation.label()[0].values, values)
    w.segment_controls.undo_button.click()
    assert not c.segmentation.label()[0].values.any()
    assert c.segmentation.label()[1].key_contours == keys
