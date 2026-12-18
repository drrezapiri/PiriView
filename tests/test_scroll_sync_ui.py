import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from piriview.navigation.models import ScrollSyncState
from piriview.ui.main_window import MainWindow
from test_mpr_dicom import write_spatial_series


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    dataset_id = write_spatial_series(tmp_path / "first")
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id in (0, 1, 2):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
    window.controller.set_orientation(2, "coronal")
    window.controller.set_slice(0, 1)
    window.controller.set_slice(1, 0)
    window.controller.apply_ct_window_preset(1, "Lung")
    window.controller.select_cell(2)
    window.show()
    app.processEvents()
    yield window, dataset_id
    window.close()


def wheel(viewport, steps):
    event = QWheelEvent(QPointF(50, 50), QPointF(viewport.mapToGlobal(QPoint(50, 50))),
                        QPoint(), QPoint(0, steps * 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(viewport, event)


def enable_pair(window):
    controls = window.scroll_sync_controls
    for cell_id in (0, 1):
        controls.member_boxes[cell_id].click()
    controls.toggle.click()


def image_center_color(viewport):
    image = viewport.image_label.pixmap().toImage()
    return image.pixelColor(image.width() // 2, image.height() // 2)


def test_actual_controls_and_hover_wheel_refresh_both_images_atomically(app, viewer):
    window, _ = viewer
    controls = window.scroll_sync_controls
    assert not controls.toggle.isChecked()
    assert not any(box.isChecked() for box in controls.member_boxes)
    assert not controls.member_boxes[3].isEnabled()
    before = window.navigation.snapshot()
    color_before = image_center_color(window.viewports[1])
    enable_pair(window)
    assert window.navigation.snapshot()["cells"] == before["cells"]
    assert "2 views linked" in controls.help_label.text().lower()
    events = []
    window.controller.subscribe(events.append)
    wheel(window.viewports[0], 1)  # cell 2 stays selected
    app.processEvents()
    assert len(events) == 1 and events[0].topic == "navigation_changed"
    assert [window.navigation.state(i).slice_index for i in (0, 1)] == [2, 2]
    assert all("3/3" in window.viewports[i].plane_label.text() for i in (0, 1))
    assert image_center_color(window.viewports[1]) != color_before
    assert window.controller.active_cell_id() == 2
    assert window.orientation_buttons.currentData() == "coronal"
    assert window.navigation.locator_source_cell_id() == 0
    assert window.navigation.state(2).snapshot() == before["cells"][2]
    assert window.controller.window_level_for_cell(0) == (40, 400)
    assert window.controller.window_level_for_cell(1) == (-600, 1500)
    wheel(window.viewports[1], -1)
    assert [window.navigation.state(i).slice_index for i in (0, 1)] == [1, 1]


def test_toggle_off_and_membership_changes_take_effect_on_next_scroll(viewer):
    window, _ = viewer
    controls = window.scroll_sync_controls
    enable_pair(window)
    controls.toggle.click()
    wheel(window.viewports[0], 1)
    assert window.navigation.state(1).slice_index == 0
    assert all(controls.member_boxes[i].isChecked() for i in (0, 1))
    controls.toggle.click()
    assert window.navigation.state(1).slice_index == 0
    wheel(window.viewports[0], 1)  # source at upper bound still aligns the peer
    assert window.navigation.state(1).slice_index == 2
    controls.member_boxes[1].click()
    assert "no matching pair" in controls.help_label.text().lower()
    wheel(window.viewports[1], -1)
    assert [window.navigation.state(i).slice_index for i in (0, 1)] == [2, 1]


def test_orientation_and_reassignment_refresh_membership_without_relocating_peers(viewer):
    window, dataset_id = viewer
    controls = window.scroll_sync_controls
    enable_pair(window)
    window.controller.select_cell(1)
    window.orientation_buttons.setCurrentIndex(window.orientation_buttons.findData("coronal"))
    assert controls.member_boxes[1].isChecked()
    assert "no matching pair" in controls.help_label.text().lower()
    wheel(window.viewports[0], 1)
    assert window.navigation.state(1).slice_index == 2
    window.orientation_buttons.setCurrentIndex(window.orientation_buttons.findData("axial"))
    assert "2 views linked" in controls.help_label.text().lower()
    assert window.navigation.state(1).slice_index == 0
    window.controller.assign_series_to_cell(dataset_id, cell_id=1)
    assert not controls.member_boxes[1].isChecked()
    assert controls.member_boxes[0].isChecked()
    assert controls.toggle.isChecked()


def test_wl_drag_and_crosshair_tool_do_not_change_sync_configuration(app, viewer):
    window, _ = viewer
    enable_pair(window)
    sync = window.navigation.scroll_sync()
    window.crosshair_tool_button.setChecked(True)
    window.controller.select_crosshair(0, 1, 2)
    point = window.navigation.crosshair()
    window.wl_tool_button.setChecked(True)
    viewport = window.viewports[1]
    before = window.controller.window_level_for_cell(0)
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))
    QApplication.sendEvent(viewport, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(60, 55), QPointF(viewport.mapToGlobal(QPoint(60, 55))),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
    ))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=QPoint(60, 55))
    assert window.controller.window_level_for_cell(1) == (-610, 1520)
    assert window.controller.window_level_for_cell(0) == before
    assert window.navigation.crosshair() == point
    assert window.navigation.scroll_sync() == sync


def test_catalog_replacement_clears_sync_controls(viewer, tmp_path):
    window, _ = viewer
    enable_pair(window)
    window.controller.open_dicom_folder(tmp_path)
    assert window.navigation.scroll_sync() == ScrollSyncState()
    controls = window.scroll_sync_controls
    assert not controls.toggle.isChecked()
    assert all(not box.isChecked() and not box.isEnabled() for box in controls.member_boxes)
