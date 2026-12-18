"""Real pointer workflows for continuous Smart additions and new annotations."""
from dataclasses import replace
import pytest
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog
from piriview.ui.measurement_text import MeasurementTextDialog
from piriview.ui.measurement_overlay import screen_geometry
from piriview.ui.theme import application_theme
from test_roi_ui import app, viewer, roi_viewer
from test_measurement_ui import pixel_position, drag
from test_assisted_roi_ui import wait_guidance
from test_assisted_rois import OPTIONS


def test_smart_add_stays_armed_across_preview_seeds_apply_cancel_and_undo(app, roi_viewer):
    w = roi_viewer
    panel, view, c = w.measurement_presenter, w.viewports[2], w.controller
    panel.roi_buttons['smart'].click()
    panel.options.set_value(replace(OPTIONS, minimum_tolerance=0))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 5, 5))
    wait_guidance(panel)
    identity = c.measurements.draft.annotation_id
    panel.add_smart_button.click()
    assert panel.smart_add_row.isVisible() and 'Adding to' in panel.smart_add_label.text()
    for point in ((10, 10), (15, 15)):
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, *point))
        assert panel.add_smart_button.isChecked()  # Including during computation.
        wait_guidance(panel)
        assert c.measurements.draft.annotation_id == identity
    assert len(c.measurements.candidate().analysis.additions) == 2
    panel.apply_roi_button.click()
    original = c.measurements.records()[0]
    assert original.annotation_id == identity and panel.add_smart_button.isChecked()
    for point in ((20, 20), (24, 24)):
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, *point))
        wait_guidance(panel)
        panel.apply_roi_button.click()
        assert panel.add_smart_button.isChecked() and len(c.measurements.records()) == 1
    assert len(c.measurements.records()[0].analysis.additions) == 4
    panel.undo_button.click()
    assert len(c.measurements.records()[0].analysis.additions) == 3
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 28, 28))
    wait_guidance(panel)
    panel.cancel_roi_button.click()
    assert panel.add_smart_button.isChecked() and c.measurements.draft is None
    panel.edit_contour_button.click()
    assert not panel.add_smart_button.isChecked() and panel.edit_contour_button.isChecked()
    panel.roi_buttons['circle'].click()
    assert not panel.edit_contour_button.isVisible()
    assert not panel.smart_add_row.isVisible()


def test_smart_limit_is_reviewable_and_add_can_continue_after_raising_it(app, roi_viewer):
    from test_assisted_rois import full_mask
    w = roi_viewer
    panel, view, c = w.measurement_presenter, w.viewports[2], w.controller
    panel.roi_buttons['smart'].click()
    panel.options.set_value(replace(OPTIONS, minimum_tolerance=10000, maximum_area_mm2=20))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 10, 10))
    wait_guidance(panel)
    assert panel.apply_roi_button.isEnabled() and 'Area limited' in panel.status.text()
    assert full_mask(c.measurements.candidate()).sum() == 20
    panel.apply_roi_button.click()
    original = c.measurements.records()[0]
    panel.add_smart_button.click()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 22, 22))
    wait_guidance(panel)
    assert 'Maximum area reached' in panel.status.text() and panel.add_smart_button.isChecked()
    assert c.measurements.candidate() == original
    panel.options.controls['maximum_area_mm2'].setValue(.3)
    wait_guidance(panel)
    assert panel.add_smart_button.isChecked() and panel.apply_roi_button.isEnabled()
    assert full_mask(c.measurements.candidate()).sum() == 30
    panel.apply_roi_button.click()
    assert len(c.measurements.records()) == 1
    panel.undo_button.click()
    assert c.measurements.records() == (original,)


def test_text_dialog_cancel_creation_movement_and_arrow_tip(app, roi_viewer, monkeypatch):
    w = roi_viewer
    panel, view, c = w.measurement_presenter, w.viewports[2], w.controller
    panel.annotation_buttons['text'].click()
    monkeypatch.setattr(MeasurementTextDialog, 'exec', lambda d: QDialog.DialogCode.Rejected)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 8, 8))
    assert not c.measurements.records() and not c.measurements.can_undo
    def accept(dialog):
        dialog.note.setPlainText('Follow-up here')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(MeasurementTextDialog, 'exec', accept)
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 8, 8))
    text = c.measurements.records()[0]
    overlay = view.image_label.measurement_overlays[0]
    _, _, label = screen_geometry(view.image_label, overlay)
    start = (label.center()+QPointF(view.image_label.pos())).toPoint()
    drag(view, start, start+QPointF(30, 15).toPoint())
    assert c.measurements.records()[0].points != text.points
    panel.undo_button.click()
    assert c.measurements.records() == (text,)
    panel.annotation_buttons['arrow'].click()
    drag(view, pixel_position(view, 20, 5), pixel_position(view, 24, 15))
    arrow = c.measurements.records()[1]
    assert arrow.kind == 'arrow' and arrow.annotation_id != text.annotation_id
    assert arrow.plane.geometry.pixel_coordinates(arrow.points[1])[:2] == pytest.approx((24, 15), abs=.1)


def test_cursor_status_toggle_theme_and_stationary_pointer_after_slice(app, roi_viewer):
    w = roi_viewer
    status, view, c = w.viewer_status, w.viewports[2], w.controller
    QTest.mouseMove(view, pixel_position(view, 10, 10))
    app.processEvents()
    assert 'Row 11, Col 11' in status.label.text()
    before = c.navigation.workspace_snapshot()
    panel = w.measurement_presenter
    mode = panel.mode
    panel.cursor_value_button.click()
    app.processEvents()
    assert panel.mode == mode and panel.cursor_value_button.isVisible()
    assert view.image_label.cursor_value is not None
    assert c.user_preferences().cursor_value_overlay
    dark = application_theme().is_dark
    status.theme_button.click()
    assert application_theme().is_dark != dark
    assert c.navigation.workspace_snapshot() == before
    label = status.label.text()
    c.set_slice(2, 0)
    app.processEvents()
    assert status.label.text() != label
    c.change_view(2, 'zoom', steps=2)
    app.processEvents()
    position = status.pointer[1]-QPointF(view.image_label.pos())
    row, col = view.image_label.widget_to_image(position)
    import math
    assert f'Row {math.floor(row+.5)+1}, Col {math.floor(col+.5)+1}' in status.label.text()
    panel.cursor_value_button.click()
    app.processEvents()
    assert view.image_label.cursor_value is None and 'Row ' in status.label.text()
    QTest.mouseMove(w.series_list, w.series_list.rect().center())
    app.processEvents()
    assert status.label.text() == 'Cursor —'
