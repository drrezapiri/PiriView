"""Mouse-based regressions for nested dropdowns, seed footprints and contour editing."""
from dataclasses import replace
import pytest
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest
from piriview.ui.measurement_overlay import handle_points, measurement_hit
from test_roi_ui import app, viewer, roi_viewer
from test_measurement_ui import pixel_position
from test_assisted_roi_ui import wait_guidance
from test_assisted_rois import OPTIONS


def test_assisted_controls_and_edit_handles_follow_tool_and_selection(app, roi_viewer):
    w = roi_viewer
    panel, view, c = w.measurement_presenter, w.viewports[2], w.controller
    panel.roi_buttons['circle'].click()
    assert all(not b.isVisible() for b in (panel.options_button, panel.apply_roi_button, panel.cancel_roi_button, panel.add_smart_button))
    panel.roi_buttons['smart'].click()
    assert all(b.isVisible() for b in (panel.options_button, panel.apply_roi_button, panel.cancel_roi_button, panel.add_smart_button))
    assert not panel.close_roi_button.isVisible()
    panel.options.set_value(replace(OPTIONS, minimum_tolerance=0))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 6, 6))
    wait_guidance(panel)
    panel.apply_roi_button.click()
    original = c.measurements.records()[0]
    assert not handle_points(view.image_label, view.image_label.measurement_overlays[0])
    panel.edit_contour_button.click()
    assert handle_points(view.image_label, view.image_label.measurement_overlays[0])
    panel.edit_contour_button.click()
    assert not handle_points(view.image_label, view.image_label.measurement_overlays[0])
    panel.add_smart_button.click()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 20, 20))
    wait_guidance(panel)
    assert c.measurements.draft.ready and c.measurements.records() == (original,)
    panel.apply_roi_button.click()
    added = c.measurements.records()[0]
    assert added.annotation_id == original.annotation_id and added.extra_contours
    assert panel.list.count() == 1
    panel.undo_button.click()
    assert c.measurements.records() == (original,)
    panel.roi_buttons['circle'].click()
    assert not panel.options_panel.isVisible()
    assert not panel.options_button.isVisible()


def test_seed_outline_matches_physical_radius_and_zoom_and_cm2_conversion(app, roi_viewer):
    w = roi_viewer
    panel, view = w.measurement_presenter, w.viewports[2]
    panel.roi_buttons['smart'].click()
    panel.options.controls['seed_radius_mm'].setValue(3)
    panel.options.controls['maximum_area_mm2'].setValue(12.5)
    assert panel.options.value().maximum_area_mm2 == 1250
    assert w.controller.user_preferences().roi_assistance.maximum_area_mm2 == 1250
    QTest.mouseMove(view, pixel_position(view, 10, 10))
    app.processEvents()
    centre, radii = view.image_label.smart_seed_cursor
    assert centre == (10, 10)
    target = w.controller.measurement_tools.target(2)
    import numpy as np
    assert radii == pytest.approx(tuple(3/np.linalg.norm(v) for v in (target.plane.row_step, target.plane.column_step)))
    canvas = view.image_label
    before = abs(canvas.image_to_widget(10, 10+radii[1]).x()-canvas.image_to_widget(10, 10).x())
    w.controller.change_view(2, 'zoom', steps=2)
    after = abs(canvas.image_to_widget(10, 10+radii[1]).x()-canvas.image_to_widget(10, 10).x())
    assert after > before
    panel.roi_buttons['circle'].click()
    assert canvas.smart_seed_cursor is None


def test_window_preset_nested_popup_applies_on_first_click_outside_panel(app, roi_viewer):
    w = roi_viewer
    combo = w.wl_preset_combo
    display_panel = w.viewer_toolbar.panels['display']
    display_panel.open()
    app.processEvents()
    # Force the dropdown item below the parent panel's boundary. It is still
    # the panel's own descendant popup, not an outside dismissal click.
    display_panel.resize(display_panel.width(), 115)
    for name, expected in [('Lung', (-600, 1500)), ('Bone', (300, 2000)), ('Lung', (-600, 1500))]:
        QTest.mouseClick(combo, Qt.MouseButton.LeftButton)
        app.processEvents()
        index = combo.model().index(combo.findText(name), 0)
        rect = combo.view().visualRect(index)
        QTest.mouseMove(combo.view().viewport(), rect.center())
        QTest.qWait(30)
        QTest.mouseClick(combo.view().viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        app.processEvents()
        assert w.controller.window_level_for_cell(2) == expected
        assert display_panel.isVisible()
    display_panel.hide()
