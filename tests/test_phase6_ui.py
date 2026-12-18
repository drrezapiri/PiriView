import os
from math import ceil, floor

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from piriview.ui.main_window import MainWindow
from piriview.ui.image_canvas import ImageCanvas
from test_mpr_dicom import write_spatial_series


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    dataset_id = write_spatial_series(tmp_path / "first")
    other_id = write_spatial_series(tmp_path / "other")
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id, orientation in enumerate(("axial", "coronal", "sagittal")):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        window.controller.set_orientation(cell_id, orientation)
    window.controller.assign_series_to_cell(other_id, cell_id=3)
    window.controller.select_cell(0)
    window.show()
    app.processEvents()
    yield window
    window.close()


def pixel_position(viewport, row, column):
    return (viewport.image_label.image_to_widget(row, column) + QPointF(viewport.image_label.pos())).toPoint()


def test_click_and_drag_link_only_same_series_and_keep_wl_independent(app, viewer):
    viewer.wl_tool_button.setChecked(True)
    viewer.crosshair_tool_button.setChecked(True)
    assert not viewer.wl_tool_button.isChecked()
    viewport = viewer.viewports[0]
    other = viewer.navigation.state(3).snapshot()
    wl = [viewer.controller.window_level_for_cell(i) for i in range(4)]
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, 1, 3))
    assert viewer.navigation.crosshair().patient_point == pytest.approx((11.5, 22, 34), abs=0.04)
    assert [viewer.navigation.state(i).slice_index for i in range(3)] == [1, 1, 3]
    assert viewer.navigation.state(3).snapshot() == other
    assert [viewer.controller.window_level_for_cell(i) for i in range(4)] == wl

    start, end = pixel_position(viewport, 1, 3), pixel_position(viewport, 2, 1)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QApplication.sendEvent(viewport, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(end), QPointF(viewport.mapToGlobal(end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    assert viewer.navigation.crosshair().patient_point == pytest.approx((10.5, 24, 34), abs=0.04)
    assert [viewer.navigation.state(i).slice_index for i in range(3)] == [1, 2, 1]
    assert viewer.crosshair_clear_button.isEnabled()
    viewer.crosshair_clear_button.click()
    assert viewer.navigation.crosshair() is None
    assert not viewer.crosshair_clear_button.isEnabled()


@pytest.mark.parametrize("cell,row,column,expected", [
    (0, 2, 3, (11.5, 24, 34)),
    (1, 0, 3, (11.5, 24, 38)),
    (2, 2, 1, (11, 22, 30)),
])
def test_first_click_on_inactive_resized_plane_maps_the_visible_image(app, viewer, cell, row, column, expected):
    viewer.crosshair_tool_button.setChecked(True)
    viewer.resize(1500, 950)
    app.processEvents()
    viewport = viewer.viewports[cell]
    rect = viewport.image_label.image_rect()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, row, column))
    app.processEvents()
    assert viewer.navigation.crosshair().patient_point == pytest.approx(expected, abs=0.04)
    assert viewport.image_label.image_rect() == rect  # selection border cannot move image


def test_image_margins_do_not_place_a_crosshair_or_start_a_drag(app, viewer):
    viewer.crosshair_tool_button.setChecked(True)
    viewport = viewer.viewports[1]
    canvas = viewport.image_label
    point = QPoint(canvas.x() + 2, canvas.y() + canvas.height() // 2)
    assert canvas.widget_to_image(QPointF(point - canvas.pos())) is None
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=point)
    inside = pixel_position(viewport, 1, 2)
    QApplication.sendEvent(viewport, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(inside), QPointF(viewport.mapToGlobal(inside)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=inside)
    assert viewer.navigation.crosshair() is None


def test_locator_toggle_is_visual_and_wl_mode_does_not_relocate_point(app, viewer):
    before = viewer.navigation.snapshot()
    viewer.locator_checkbox.setChecked(True)
    app.processEvents()
    assert viewer.navigation.snapshot() == before
    viewer.crosshair_tool_button.setChecked(True)
    viewer.controller.select_crosshair(0, 1, 2)
    selection = viewer.navigation.crosshair()
    viewer.wl_tool_button.setChecked(True)
    assert not viewer.crosshair_tool_button.isChecked()
    assert viewer.locator_checkbox.isChecked()
    viewport = viewer.viewports[0]
    start = pixel_position(viewport, 1, 2)
    end = start + QPoint(10, 5)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QApplication.sendEvent(viewport, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(end), QPointF(viewport.mapToGlobal(end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    assert viewer.navigation.crosshair() == selection
    assert viewer.controller.window_level_for_cell(0) == (30, 420)
    assert viewer.controller.window_level_for_cell(1) == (40, 400)


@pytest.mark.parametrize("height", [790, 795, 800])
@pytest.mark.parametrize("transformed", [False, True])
def test_crosshair_overlay_is_actually_painted_at_image_point(app, viewer, height, transformed):
    # Different layouts put a thin antialiased line on integer/fractional pixels.
    viewer.resize(1280, height)
    if transformed:
        viewer.controller.change_view(0, "zoom", steps=3)
        viewer.controller.change_view(0, "pan", .02, -.03)
    viewer.crosshair_tool_button.setChecked(True)
    viewer.controller.select_crosshair(0, 1, 2)
    app.processEvents()
    canvas = viewer.viewports[0].image_label
    point = canvas.image_to_widget(1, 2)

    def arm_colors():
        image = canvas.grab().toImage()
        # Widget coordinates are logical; QImage.pixelColor indexes physical pixels.
        ratio = image.devicePixelRatio()
        # Sample every physical pixel, including both neighbors of a half pixel.
        return [image.pixelColor(x, y)
                for x in range(floor((point.x() + 8) * ratio), ceil((point.x() + 12) * ratio) + 1)
                for y in range(floor((point.y() - 2) * ratio), ceil((point.y() + 2) * ratio) + 1)]

    def is_yellow(color):
        # Antialiasing blends the yellow pen with grayscale; full intensity is not required.
        return color.red() > 100 and color.red() - color.blue() > 50 and color.green() - color.blue() > 40

    colors = arm_colors()
    assert any(is_yellow(color) for color in colors), sorted({color.name() for color in colors})
    viewer.controller.step_slice(0, 1)
    app.processEvents()
    assert not any(is_yellow(color) for color in arm_colors())


def test_high_dpi_pixmap_mapping_uses_logical_pixels(app):
    canvas = ImageCanvas()
    canvas.resize(300, 200)
    canvas.image_shape = (4, 5)
    pixmap = QPixmap(200, 100)
    pixmap.setDevicePixelRatio(2)
    canvas.setPixmap(pixmap)
    rect = canvas.image_rect()
    assert (rect.width(), rect.height()) == (100, 50)
    assert canvas.widget_to_image(canvas.image_to_widget(1.25, 2.5)) == pytest.approx((1.25, 2.5))
    assert canvas.widget_to_image(QPointF(0, 0)) is None


def test_catalog_replacement_clears_point_and_disables_empty_controls(app, viewer, tmp_path):
    viewer.crosshair_tool_button.setChecked(True)
    viewer.controller.select_crosshair(0, 1, 2)
    viewer.controller.open_dicom_folder(tmp_path / "first")
    assert viewer.navigation.crosshair() is None
    assert not viewer.crosshair_tool_button.isEnabled()
    assert not viewer.locator_checkbox.isEnabled()
    assert not viewer.crosshair_clear_button.isEnabled()
