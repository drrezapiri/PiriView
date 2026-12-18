import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider

from piriview.core.slab import SlabMode, SlabSettings
from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair
from test_scroll_sync_ui import wheel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"shape": (5, 7, 9)})
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell, dataset_id in enumerate((*ids, ids[0])):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell)
    window.controller.select_cell(0)
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("layout", list(CollageLayout))
def test_selected_cell_scrollbar_tracks_each_layout_and_does_not_move_unlinked_peers(app, viewer, layout):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(layout))
    target = 0 if layout == CollageLayout.SINGLE else 1
    viewer.controller.select_cell(target)
    app.processEvents()
    slider = viewer.slice_slider
    assert slider.isVisible() and slider.isEnabled()
    assert slider.maximum() == (8 if target == 0 else 4)
    before = viewer.navigation.snapshot()
    events = []
    viewer.controller.subscribe(events.append)
    slider.setFocus()
    QTest.keyClick(slider, Qt.Key.Key_End)
    assert viewer.navigation.state(target).slice_index == slider.maximum()
    assert len(events) == 1 and events[0].cell_id == target
    assert viewer.controller.active_cell_id() == target
    for cell in range(4):
        if cell != target:
            assert viewer.navigation.state(cell).snapshot() == before["cells"][cell]
    wheel(slider, -1)
    assert viewer.navigation.state(target).slice_index == slider.maximum() - 1


def test_slider_refreshes_after_mpr_wheel_crosshair_selection_and_catalog_reset(app, viewer, tmp_path):
    slider = viewer.viewports[1].slice_scrollbar
    events = []
    viewer.controller.subscribe(events.append)
    viewer.controller.select_cell(1)
    assert slider.maximum() == 4 and slider.value() == 2
    assert len(events) == 1  # UI readback does not emit navigation
    viewer.controller.set_orientation(1, "coronal")
    assert slider.maximum() == 6
    viewer.controller.select_crosshair(0, 6, 2)
    assert slider.value() == 3
    wheel(viewer.viewports[1], -1)
    assert slider.value() == 2
    wheel(viewer.viewports[0], 1)  # hovering another cell does not rebind the slider
    assert slider.value() == 2 and viewer.controller.active_cell_id() == 1
    viewer.controller.select_cell(3)
    assert not viewer.slice_slider.isEnabled() and viewer.slice_slider.maximum() == 0
    viewer.controller.select_cell(2)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.SINGLE))
    assert viewer.controller.active_cell_id() == 0 and viewer.slice_slider.value() == 5
    viewer.controller.open_dicom_folder(tmp_path)
    assert not slider.isEnabled() and slider.value() == 0 and slider.maximum() == 0


def test_slider_uses_existing_pet_ct_sync_with_independent_slabs_and_hidden_members(app, viewer):
    viewer.controller.set_slab(0, SlabSettings(SlabMode.MIP, 4))
    viewer.controller.set_slab(1, SlabSettings(SlabMode.AVERAGE, 8))
    viewer.controller.apply_ct_window_preset(0, "Lung")
    viewer.controller.set_pet_display_range(1, .1, 3)
    for cell in (0, 1, 2):
        viewer.controller.set_scroll_sync_member(cell, True)
    viewer.controller.set_scroll_sync_enabled(True)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.PAIR))
    hidden = viewer.navigation.state(2).snapshot()
    viewer.slice_slider.setValue(6)
    assert viewer.navigation.state(1).slice_index == 3
    viewer.controller.select_cell(1)
    viewer.slice_slider.setValue(1)
    assert viewer.navigation.state(0).slice_index == 2
    assert viewer.navigation.slab_settings(0) == SlabSettings(SlabMode.MIP, 4)
    assert viewer.navigation.slab_settings(1) == SlabSettings(SlabMode.AVERAGE, 8)
    assert viewer.controller.window_level_for_cell(0) == (-600, 1500)
    assert viewer.navigation.state(1).pet_max == 3
    assert viewer.navigation.state(2).snapshot() == hidden


def test_actual_thumb_drag_navigates_and_selection_change_cancels_old_drag(app, viewer):
    slider = viewer.slice_slider
    option = QStyleOptionSlider()
    slider.initStyleOption(option)
    handle = slider.style().subControlRect(QStyle.ComplexControl.CC_Slider, option,
                                           QStyle.SubControl.SC_SliderHandle, slider)
    start, end = handle.center(), QPoint(handle.center().x(), slider.height() - 15)
    QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=start)
    QApplication.sendEvent(slider, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(end), QPointF(slider.mapToGlobal(end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert viewer.navigation.state(0).slice_index > 4
    viewer.controller.select_cell(1)
    before = viewer.navigation.snapshot()
    new_end = QPoint(end.x(), 15)
    QApplication.sendEvent(slider, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(new_end), QPointF(slider.mapToGlobal(new_end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=new_end)
    assert viewer.navigation.snapshot() == before
    assert slider.value() == viewer.navigation.state(0).slice_index
    assert viewer.slice_slider is viewer.viewports[1].slice_scrollbar
    wheel(viewer.slice_slider, 1)
    assert viewer.navigation.state(1).slice_index == 3
