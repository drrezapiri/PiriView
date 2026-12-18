"""Offscreen Qt interaction tests; CI runs these with the Windows Qt runtime."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from piriview.ui.main_window import MainWindow
from piriview.ui.viewport import ViewportWidget
from test_mpr_dicom import write_spatial_series


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_orientation_selection_wheel_drag_and_active_control_sync(app, tmp_path):
    dataset_id = write_spatial_series(tmp_path)
    window = MainWindow()
    try:
        window.show()
        window.controller.open_dicom_folder(tmp_path)
        window.controller.assign_series_to_cell(dataset_id, cell_id=0)
        window.controller.assign_series_to_cell(dataset_id, cell_id=1)
        window.controller.select_cell(1)
        app.processEvents()
        window.orientation_buttons.setCurrentIndex(window.orientation_buttons.findData("coronal"))
        assert window.controller.viewport_frame(1).orientation == "coronal"
        assert window.controller.viewport_frame(0).orientation == "axial"
        window.wl_preset_combo.setCurrentText("Lung")
        window.wl_preset_combo.textActivated.emit("Lung")
        assert window.controller.window_level_for_cell(1) == (-600, 1500)

        # Hover-scroll targets that viewport even while a different cell is selected.
        window.controller.select_cell(0)
        before = window.navigation.state(0).snapshot()
        viewport = window.viewports[1]
        event = QWheelEvent(QPointF(50, 50), QPointF(viewport.mapToGlobal(QPoint(50, 50))),
                            QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)
        assert window.controller.viewport_frame(1).slice_index == 3
        assert window.navigation.state(0).snapshot() == before
        assert window.orientation_buttons.currentData() == "axial"

        # Actual left-button events exercise viewport activation and W/L drag routing.
        window.wl_tool_button.setChecked(True)
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))
        QApplication.sendEvent(viewport, QMouseEvent(
            QMouseEvent.Type.MouseMove, QPointF(60, 55),
            QPointF(viewport.mapToGlobal(QPoint(60, 55))), Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        ))
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=QPoint(60, 55))
        assert window.controller.active_cell_id() == 1
        assert window.orientation_buttons.currentData() == "coronal"
        assert window.controller.window_level_for_cell(1) == (-610, 1520)
        assert window.controller.window_level_for_cell(0) == (40, 400)
        window.orientation_buttons.setCurrentIndex(window.orientation_buttons.findData("sagittal"))
        window.orientation_buttons.setCurrentIndex(window.orientation_buttons.findData("coronal"))
        assert window.controller.viewport_frame(1).slice_index == 3
        window.wl_reset_button.click()
        assert window.controller.window_level_for_cell(1) == (40, 400)
        QTest.mouseClick(window.viewports[3], Qt.MouseButton.LeftButton)
        assert not window.orientation_buttons.isEnabled()
        assert not window.wl_tool_button.isEnabled()
        assert not window.navigation.state(3).assigned
        window.controller.open_dicom_folder(tmp_path)
        assert not window.orientation_buttons.isEnabled()
    finally:
        window.close()


def test_viewport_fits_physical_aspect_after_resizing(app):
    viewport = ViewportWidget(0)
    try:
        viewport.resize(500, 400)
        viewport.show()
        app.processEvents()
        viewport.set_grayscale_image(np.zeros((3, 5), dtype=np.uint8), pixel_spacing=(4, 0.5))
        app.processEvents()
        for size in ((500, 400), (800, 550)):
            viewport.resize(*size)
            app.processEvents()
            pixmap = viewport.image_label.image_rect()
            assert pixmap.width() / pixmap.height() == pytest.approx(2.5 / 12, abs=0.01)
            assert pixmap.width() <= viewport.image_label.width()
            assert pixmap.height() <= viewport.image_label.height()
    finally:
        viewport.close()


def test_missing_geometry_disables_only_reformats_with_visible_reason(app, tmp_path):
    import pydicom

    dataset_id = write_spatial_series(tmp_path)
    for path in tmp_path.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        del ds.PixelSpacing
        ds.save_as(path, enforce_file_format=True)
    window = MainWindow()
    try:
        window.controller.open_dicom_folder(tmp_path)
        window.controller.assign_series_to_cell(dataset_id, cell_id=0)
        assert window.orientation_buttons.isEnabled()
        assert window.orientation_buttons.buttons[0].isEnabled()
        assert not window.orientation_buttons.buttons[1].isEnabled()
        assert not window.orientation_buttons.buttons[2].isEnabled()
        assert "PixelSpacing" in window.orientation_buttons.toolTip()
        assert window.wl_tool_button.isEnabled()
    finally:
        window.close()
