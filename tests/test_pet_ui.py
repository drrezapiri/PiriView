import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from piriview.core.display import PetColormap, PetDisplay
from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from piriview.ui.viewport import ViewportWidget
from test_collage_ui import click_tolerance
from test_mpr_dicom import write_spatial_series
from test_pet_loading import write_pet_series
from test_phase6_ui import pixel_position
from test_scroll_sync_ui import image_center_color, wheel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    pet_id = write_pet_series(tmp_path / "pet")
    ct_id = write_spatial_series(tmp_path / "ct")
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id in (0, 1, 2):
        window.controller.assign_series_to_cell(pet_id, cell_id=cell_id)
    window.controller.assign_series_to_cell(ct_id, cell_id=3)
    window.controller.set_orientation(2, "coronal")
    window.controller.select_cell(0)
    window.show()
    QTest.qWait(20)
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def enter_range(controls, low, high):
    for edit, text in ((controls.minimum_edit, low), (controls.maximum_edit, high)):
        edit.setFocus()
        edit.selectAll()
        QTest.keyClicks(edit, text)
    QTest.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)


def test_actual_pet_controls_update_only_addressed_image_and_reset_preserves_colormap(app, viewer):
    controls = viewer.pet_controls
    viewer.viewer_toolbar.open_panel("display")
    app.processEvents()
    assert controls.isVisible() and controls.isEnabled()
    assert controls.units_label.text() == "Source units: Bq/mL"
    assert not viewer.wl_preset_combo.isVisible()
    assert controls.colormap_combo.currentData() == PetColormap.HOT
    default = viewer.navigation.pet_display(0)
    peer = viewer.navigation.state(1).snapshot()
    color = image_center_color(viewer.viewports[0])
    peer_color = image_center_color(viewer.viewports[1])
    events = []
    viewer.controller.subscribe(events.append)
    enter_range(controls, "0", "2e1")
    assert viewer.navigation.pet_display(0) == PetDisplay(0, 20)
    assert len(events) == 1 and events[0].cell_id == 0
    assert viewer.navigation.state(1).snapshot() == peer
    assert image_center_color(viewer.viewports[1]) == peer_color
    assert image_center_color(viewer.viewports[0]) != color
    controls.colormap_combo.setCurrentIndex(controls.colormap_combo.findData(PetColormap.GRAYSCALE))
    color = image_center_color(viewer.viewports[0])
    assert color.red() == color.green() == color.blue()
    assert "Bq/mL" in viewer.viewports[0].display_label.text()
    assert "Grayscale" in viewer.statusBar().currentMessage()
    controls.reset_button.click()
    restored = viewer.navigation.pet_display(0)
    assert (restored.minimum, restored.maximum) == (default.minimum, default.maximum)
    assert restored.colormap == PetColormap.GRAYSCALE


@pytest.mark.parametrize("low,high", [("2", "1"), ("nan", "3"), ("0", "inf"), ("bad", "4")])
def test_invalid_ui_range_keeps_nav_and_image_unchanged(viewer, low, high):
    before = viewer.navigation.snapshot()
    image = viewer.viewports[0].image_label.pixmap().toImage()
    enter_range(viewer.pet_controls, low, high)
    assert "finite numbers" in viewer.pet_controls.error_label.text()
    assert viewer.navigation.snapshot() == before
    assert viewer.viewports[0].image_label.pixmap().toImage() == image


def test_controls_follow_active_cell_and_round_trip_tiny_ranges_without_clamping(viewer):
    controls = viewer.pet_controls
    viewer.controller.set_pet_display_range(1, 1e-10, 2e-10)
    viewer.controller.set_pet_colormap(1, PetColormap.INVERSE_GRAY)
    viewer.controller.select_cell(1)
    assert float(controls.minimum_edit.text()) == 1e-10
    assert float(controls.maximum_edit.text()) == 2e-10
    controls.apply_button.click()
    assert viewer.navigation.pet_display(1) == PetDisplay(1e-10, 2e-10, PetColormap.INVERSE_GRAY)
    viewer.controller.select_cell(3)
    viewer.viewer_toolbar.open_panel("display")
    assert viewer.wl_preset_combo.isVisible() and viewer.wl_preset_combo.isEnabled()
    assert not controls.isVisible() and not controls.isEnabled()
    viewer.wl_preset_combo.setCurrentText("Lung")
    viewer.wl_preset_combo.textActivated.emit("Lung")
    assert viewer.controller.window_level_for_cell(3) == (-600, 1500)
    viewer.controller.select_cell(1)
    assert controls.colormap_combo.currentData() == PetColormap.INVERSE_GRAY


@pytest.mark.parametrize("mode", list(CollageLayout))
def test_rgb_crosshair_mapping_and_first_modality_selection_do_not_shift_image(app, viewer, mode):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
    viewer.resize(1460, 910)
    QTest.qWait(20)
    viewer.controller.select_cell(3 if mode == CollageLayout.GRID else 0)
    viewer.crosshair_tool_button.setChecked(True)
    app.processEvents()
    cell_id = 2 if mode in {CollageLayout.GRID, CollageLayout.ONE_PLUS_TWO} else 0
    viewport = viewer.viewports[cell_id]
    frame = viewer.controller.viewport_frame(cell_id)
    expected = viewer.imaging.patient_from_pixel(frame.dataset_id, frame.orientation, frame.slice_index, 1, 2)
    rect = viewport.image_label.image_rect()
    position = viewport.mapToGlobal(pixel_position(viewport, 1, 2))
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pixel_position(viewport, 1, 2))
    app.processEvents()
    assert viewer.navigation.crosshair().patient_point == pytest.approx(expected, abs=click_tolerance(viewport, frame))
    assert viewport.image_label.image_rect() == rect
    assert viewport.mapToGlobal(pixel_position(viewport, 1, 2)) == position
    assert not viewer.viewer_toolbar.panels["display"].isVisible()
    viewer.viewer_toolbar.open_panel("display")
    assert viewer.pet_controls.isVisible()


def test_sync_wheel_and_layout_roundtrip_keep_independent_rgb_settings(viewer):
    viewer.controller.set_pet_display_range(1, 1, 9)
    viewer.controller.set_pet_colormap(1, PetColormap.RAINBOW)
    displays = [viewer.navigation.pet_display(i) for i in range(3)]
    for cell_id in (0, 1):
        viewer.scroll_sync_controls.member_boxes[cell_id].click()
    viewer.scroll_sync_controls.toggle.click()
    wheel(viewer.viewports[0], 1)
    assert [viewer.navigation.state(i).slice_index for i in (0, 1)] == [2, 2]
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.SINGLE))
    wheel(viewer.viewports[0], -1)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.GRID))
    QTest.qWait(10)
    assert [viewer.navigation.state(i).slice_index for i in (0, 1)] == [1, 2]
    assert [viewer.navigation.pet_display(i) for i in range(3)] == displays
    assert "Rainbow" in viewer.viewports[1].display_label.text()
    assert "Hot" in viewer.viewports[0].display_label.text()


def test_catalog_clear_disables_pet_form_and_rgb_canvas(viewer, tmp_path):
    viewer.controller.open_dicom_folder(tmp_path)
    assert not viewer.pet_controls.isEnabled()
    assert viewer.pet_controls.minimum_edit.text() == ""
    assert all(view.image_label.pixmap().isNull() for view in viewer.viewports)


def test_rgb_buffer_lifetime_and_aspect_spacing(app):
    viewport = ViewportWidget(0)
    viewport.resize(400, 300)
    pixels = np.zeros((3, 5, 3), dtype=np.uint8)
    pixels[:] = [200, 40, 10]
    viewport.set_rgb_image(pixels, pixel_spacing=(2, .5))
    pixels[:] = 0  # Qt must own its copied RGB data
    viewport.show()
    QTest.qWait(10)
    color = image_center_color(viewport)
    assert (color.red(), color.green(), color.blue()) == (200, 40, 10)
    rect = viewport.image_label.image_rect()
    assert rect.width() / rect.height() == pytest.approx(2.5 / 6, rel=.02)
    viewport.close()
