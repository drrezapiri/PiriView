import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pydicom.uid import generate_uid

from piriview.core.slab import SlabMode, SlabSettings
from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair
from test_phase6_ui import pixel_position
from test_scroll_sync_ui import wheel, image_center_color


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    ids = write_sync_pair(tmp_path, enhanced_pet=True, pet_options={"frame_uid": generate_uid()})
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id, dataset_id in enumerate((*ids, *ids)):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
    window.controller.set_series_coordinate_link(window.controller.coordinate_link_options(0)[0], True)
    window.controller.select_cell(0)
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


def test_controls_apply_to_presented_cell_retain_thickness_and_off_restores_pixels(app, viewer):
    form = viewer.slab_controls
    assert form.mode_combo.currentData() == SlabMode.OFF
    assert not form.thickness_spin.isEnabled()
    before = viewer.navigation.state(1).snapshot()
    color = image_center_color(viewer.viewports[0])
    form.mode_combo.setCurrentIndex(form.mode_combo.findData(SlabMode.MIP))
    form.thickness_spin.setFocus()
    form.thickness_spin.lineEdit().selectAll()
    QTest.keyClicks(form.thickness_spin.lineEdit(), "6.0")
    QTest.keyClick(form.thickness_spin, Qt.Key.Key_Return)
    app.processEvents()
    assert viewer.navigation.slab_settings(0) == SlabSettings(SlabMode.MIP, 6)
    assert viewer.navigation.state(1).snapshot() == before
    assert image_center_color(viewer.viewports[0]) != color
    assert "MIP 6 mm" in viewer.viewports[0].slab_label.text()
    assert "centre plane" in viewer.viewports[0].slab_label.toolTip()
    viewer.controller.select_cell(1)
    assert form.mode_combo.currentData() == SlabMode.OFF
    form.mode_combo.setCurrentIndex(form.mode_combo.findData(SlabMode.AVERAGE))
    assert viewer.navigation.slab_settings(1) == SlabSettings(SlabMode.AVERAGE, 10)
    viewer.controller.select_cell(0)
    assert form.thickness_spin.value() == 6 and form.mode_combo.currentData() == SlabMode.MIP
    form.mode_combo.setCurrentIndex(form.mode_combo.findData(SlabMode.OFF))
    assert form.thickness_spin.value() == 6
    assert image_center_color(viewer.viewports[0]) == color
    assert viewer.viewports[0].slab_label.text() == ""
    assert viewer.navigation.slab_settings(1).mode == SlabMode.AVERAGE


@pytest.mark.parametrize("layout", list(CollageLayout))
def test_wheel_sync_renders_each_slab_and_preserves_hidden_cells_in_every_layout(app, viewer, layout):
    settings = (SlabSettings(SlabMode.MIP, 4), SlabSettings(SlabMode.MINIP, 8),
                SlabSettings(SlabMode.AVERAGE, 2), SlabSettings())
    for cell in range(4):
        viewer.controller.set_slab(cell, settings[cell])
        viewer.scroll_sync_controls.member_boxes[cell].click()
    viewer.scroll_sync_controls.toggle.click()
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(layout))
    app.processEvents()
    before = viewer.navigation.snapshot()
    wheel(viewer.viewports[0], 2)
    app.processEvents()
    assert viewer.navigation.state(0).slice_index == 6
    assert "MIP 4 mm" in viewer.viewports[0].slab_label.text()
    for cell in range(4):
        assert viewer.navigation.slab_settings(cell) == settings[cell]
        if cell not in layout.cell_ids:
            assert viewer.navigation.state(cell).snapshot() == before["cells"][cell]
        elif cell == 1:
            assert viewer.navigation.state(cell).slice_index == 3
            assert "MinIP 8 mm" in viewer.viewports[cell].slab_label.text()
    if layout != CollageLayout.SINGLE:
        wheel(viewer.viewports[1], -2)
        app.processEvents()
        assert viewer.navigation.state(0).slice_index == 2
        assert viewer.navigation.state(1).slice_index == 1
        assert viewer.controller.active_cell_id() == 0


def test_crosshair_and_locators_remain_centre_based_while_slab_is_enabled(app, viewer):
    viewer.controller.set_orientation(1, "coronal")
    viewer.controller.set_slab(0, SlabSettings(SlabMode.MIP, 8))
    viewer.controller.set_slab(1, SlabSettings(SlabMode.AVERAGE, 8))
    viewer.crosshair_tool_button.setChecked(True)
    viewer.locator_checkbox.setChecked(True)
    app.processEvents()
    QTest.mouseClick(viewer.viewports[0], Qt.MouseButton.LeftButton,
                     pos=pixel_position(viewer.viewports[0], 2, 6))
    app.processEvents()
    assert viewer.navigation.crosshair().patient_point == pytest.approx((6, 2, 4), abs=.05)
    assert viewer.navigation.state(1).slice_index == 1
    assert viewer.viewports[1].image_label._overlay.locator is not None
    assert viewer.viewports[1].image_label._overlay.crosshair is not None
    rect = viewer.viewports[0].image_label.geometry()
    viewer.controller.set_slab(0, SlabSettings(SlabMode.MINIP, 1000))
    app.processEvents()
    assert viewer.viewports[0].image_label.geometry() == rect
    assert "clipped" in viewer.viewports[0].slab_label.text()
    viewer.controller.set_series_coordinate_link(viewer.controller.coordinate_link_options(0)[0], False)
    assert viewer.viewports[1].image_label._overlay.locator is None
    assert viewer.viewports[1].image_label._overlay.crosshair is None
    assert viewer.navigation.slab_settings(1).mode == SlabMode.AVERAGE


def test_tools_remain_accessible_in_short_window_without_growing_viewer(app, viewer):
    viewer.resize(1280, 650)
    app.processEvents()
    assert viewer.height() == 650
    viewer.viewer_toolbar.open_panel("display")
    scroll = viewer.viewer_toolbar.panels["display"].scroll
    scroll.ensureWidgetVisible(viewer.wl_reset_button)
    app.processEvents()
    position = viewer.wl_reset_button.mapTo(scroll.viewport(), viewer.wl_reset_button.rect().center())
    assert scroll.viewport().rect().contains(position)
    viewer.navigation.clear_cell(0)
    viewer.controller.select_cell(0)
    assert not viewer.slab_controls.isEnabled()
