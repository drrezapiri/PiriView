import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSplitter

from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from test_mpr_dicom import write_spatial_series
from test_phase6_ui import pixel_position
from test_scroll_sync_ui import wheel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    first = write_spatial_series(tmp_path / "first")
    other = write_spatial_series(tmp_path / "other")
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id, orientation in enumerate(("axial", "coronal", "sagittal", "axial")):
        window.controller.assign_series_to_cell(other if cell_id == 3 else first, cell_id=cell_id)
        window.controller.set_orientation(cell_id, orientation)
        window.controller.set_slice(cell_id, cell_id % 2)
        window.controller.apply_ct_window_preset(cell_id, ("Soft Tissue", "Lung", "Bone", "Brain")[cell_id])
    window.controller.select_cell(3)
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def switch(window, app, mode):
    window.layout_buttons.setCurrentIndex(window.layout_buttons.findData(mode))
    QTest.qWait(10)  # let nested Qt layouts deliver their posted resize events


def rectangles(window):
    # Nested splitter-local positions must be compared in the same coordinates.
    return {view.cell_id: (view.mapTo(window.workspace, QPoint()), view.size())
            for view in window.viewports if view.isVisible()}


@pytest.mark.parametrize("initial", list(CollageLayout))
def test_every_layout_transition_preserves_widgets_payloads_and_updates_active_controls(app, viewer, initial):
    widgets = tuple(viewer.viewports)
    states = viewer.navigation.snapshot()["cells"]
    switch(viewer, app, initial)
    transitions = [mode for target in CollageLayout for mode in (initial, target, initial, target)]
    for target in transitions:
        previous_active = viewer.controller.active_cell_id()
        switch(viewer, app, target)
        assert tuple(viewer.viewports) == widgets
        assert viewer.navigation.snapshot()["cells"] == states
        assert tuple(i for i, v in enumerate(widgets) if v.isVisible()) == target.cell_ids
        assert viewer.navigation.visible_cell_ids() == target.cell_ids
        expected_active = previous_active if previous_active in target.cell_ids else 0
        assert viewer.controller.active_cell_id() == expected_active
        assert viewer.orientation_buttons.currentData() == viewer.navigation.state(expected_active).orientation
        assert viewer.wl_preset_combo.currentText() == ("Soft Tissue", "Lung", "Bone", "Brain")[expected_active]
        assert tuple(i for i, box in enumerate(viewer.scroll_sync_controls.member_boxes)
                     if not box.isHidden()) == target.cell_ids
        rects = rectangles(viewer)
        if len(rects) > 1:
            assert rects[0][0].x() < rects[1][0].x()
            assert rects[0][0].y() == rects[1][0].y()
        if target == CollageLayout.ONE_PLUS_TWO:
            assert rects[1][0].x() == rects[2][0].x()
            assert rects[1][0].y() < rects[2][0].y()
            assert rects[0][1].height() > rects[1][1].height() + rects[2][1].height()
        if target == CollageLayout.GRID:
            assert rects[0][0].y() < rects[2][0].y() == rects[3][0].y()


def test_sync_controls_and_actual_wheel_only_link_visible_views_without_reveal_jump(app, viewer):
    viewer.controller.set_orientation(1, "axial")
    viewer.controller.set_slice(0, 0)
    viewer.controller.set_slice(1, 1)
    controls = viewer.scroll_sync_controls
    controls.member_boxes[0].click()
    controls.member_boxes[1].click()
    controls.toggle.click()
    switch(viewer, app, CollageLayout.SINGLE)
    assert "One view visible" in controls.help_label.text()
    assert controls.member_boxes[1].isChecked() and not controls.member_boxes[1].isEnabled()
    wheel(viewer.viewports[0], 2)
    assert [viewer.navigation.state(i).slice_index for i in (0, 1)] == [2, 1]
    switch(viewer, app, CollageLayout.PAIR)
    assert controls.member_boxes[1].isChecked() and controls.member_boxes[1].isEnabled()
    assert "2 views linked" in controls.help_label.text()
    assert [viewer.navigation.state(i).slice_index for i in (0, 1)] == [2, 1]
    wheel(viewer.viewports[0], 1)
    assert [viewer.navigation.state(i).slice_index for i in (0, 1)] == [2, 2]
    assert "3/3" in viewer.viewports[1].plane_label.text()
    assert viewer.wl_preset_combo.currentText() == "Soft Tissue"


@pytest.mark.parametrize("mode", list(CollageLayout))
def test_click_mapping_and_image_proportions_after_layout_and_window_resize(app, viewer, mode):
    switch(viewer, app, mode)
    viewer.resize(1470, 910)
    viewer.crosshair_tool_button.setChecked(True)
    app.processEvents()
    hidden = {i: viewer.navigation.state(i).snapshot() for i in range(4) if i not in mode.cell_ids}
    for cell_id in mode.cell_ids:
        viewport = viewer.viewports[cell_id]
        frame = viewer.controller.viewport_frame(cell_id)
        row, column = 1, 2
        expected = viewer.imaging.patient_from_pixel(frame.dataset_id, frame.orientation, frame.slice_index, row, column)
        canvas = viewport.image_label
        rect = canvas.image_rect()
        expected_ratio = frame.pixels.shape[1] * frame.pixel_spacing[1] / (frame.pixels.shape[0] * frame.pixel_spacing[0])
        assert rect.width() / rect.height() == pytest.approx(expected_ratio, rel=0.02)
        assert canvas.widget_to_image(canvas.image_to_widget(row, column)) == pytest.approx((row, column))
        assert canvas.widget_to_image(QPointF(rect.left() - 1, rect.center().y())) is None
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, row, column))
        app.processEvents()
        assert viewer.navigation.crosshair().patient_point == pytest.approx(expected, abs=0.04)
        assert viewer.controller.active_cell_id() == cell_id
        assert canvas.image_rect() == rect
    assert all(viewer.navigation.state(i).snapshot() == state for i, state in hidden.items())


def drag_move(widget, point):
    QApplication.sendEvent(widget, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(point), QPointF(widget.mapToGlobal(point)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))


def click_tolerance(viewport, frame):
    # QTest clicks round to integer logical screen pixels. Bound the resulting
    # patient-space error by half a displayed pixel, including narrow panes.
    rect = viewport.image_label.image_rect()
    return 0.51 * max(frame.pixels.shape[0] * frame.pixel_spacing[0] / rect.height(),
                      frame.pixels.shape[1] * frame.pixel_spacing[1] / rect.width())


@pytest.mark.parametrize("tool", ["wl", "crosshair"])
def test_switching_layout_cancels_in_progress_drag_even_when_same_cell_stays_visible(app, viewer, tool):
    button = viewer.wl_tool_button if tool == "wl" else viewer.crosshair_tool_button
    button.setChecked(True)
    viewport = viewer.viewports[0]
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, 1, 2))
    switch(viewer, app, CollageLayout.SINGLE)
    before = viewer.navigation.snapshot()
    drag_move(viewport, pixel_position(viewport, 2, 3))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, 2, 3))
    assert viewer.navigation.snapshot() == before


def test_draggable_divider_sizes_are_remembered_and_mouse_mapping_follows_resize(app, viewer):
    switch(viewer, app, CollageLayout.ONE_PLUS_TWO)
    root = viewer.workspace.layout().itemAt(0).widget()
    assert isinstance(root, QSplitter)
    right = root.widget(1)
    assert isinstance(right, QSplitter)
    before = tuple(root.sizes())
    handle = root.handle(1)
    start = handle.rect().center()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
    drag_move(handle, start + QPoint(70, 0))
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=handle.rect().center())
    right.setSizes([180, 420])
    app.processEvents()
    saved = tuple(root.sizes()), tuple(right.sizes())
    assert saved[0] != before
    viewer.crosshair_tool_button.setChecked(True)
    viewport = viewer.viewports[1]
    frame = viewer.controller.viewport_frame(1)
    expected = viewer.imaging.patient_from_pixel(frame.dataset_id, frame.orientation, frame.slice_index, 1, 2)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, 1, 2))
    assert viewer.navigation.crosshair().patient_point == pytest.approx(expected, abs=click_tolerance(viewport, frame))
    switch(viewer, app, CollageLayout.SINGLE)
    switch(viewer, app, CollageLayout.ONE_PLUS_TWO)
    root = viewer.workspace.layout().itemAt(0).widget()
    assert tuple(root.sizes()) == pytest.approx(saved[0], abs=2)
    assert tuple(root.widget(1).sizes()) == pytest.approx(saved[1], abs=2)
