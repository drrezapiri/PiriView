import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from pydicom.uid import generate_uid

from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair
from test_phase6_ui import pixel_position
from test_scroll_sync_ui import wheel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    ids = write_sync_pair(tmp_path, enhanced_pet=True, pet_options={"frame_uid": generate_uid()})
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id, (dataset_id, orientation) in enumerate(zip((*ids, *ids), ("axial", "coronal", "sagittal", "axial"))):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        window.controller.set_orientation(cell_id, orientation)
    window.controller.select_cell(0)
    window.controller.set_series_coordinate_link(window.controller.coordinate_link_options(0)[0], True)
    window.controller.apply_ct_window_preset(0, "Lung")
    window.controller.set_pet_display_range(1, .1, 2)
    window.crosshair_tool_button.setChecked(True)
    window.locator_checkbox.setChecked(True)
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("mode", list(CollageLayout))
def test_actual_click_and_drag_link_pet_ct_in_every_layout_without_scroll_membership(app, viewer, mode):
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
    app.processEvents()
    assert not viewer.navigation.scroll_sync().enabled
    assert viewer.navigation.scroll_sync().cell_ids == ()
    before = viewer.navigation.snapshot()
    viewport = viewer.viewports[0]
    point = pixel_position(viewport, 2, 6)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=point)
    app.processEvents()
    assert viewer.navigation.crosshair().patient_point == pytest.approx((6, 2, 4), abs=.05)
    if mode != CollageLayout.SINGLE:
        assert viewer.navigation.state(1).slice_index == 1
        overlay = viewer.viewports[1].image_label._overlay
        assert overlay.crosshair == pytest.approx((2, 3), abs=.05)
        assert overlay.locator is not None and overlay.assumed_alignment
        assert "alignment assumed" in viewer.viewports[1].image_label.toolTip()
        start, end = pixel_position(viewport, 2, 6), pixel_position(viewport, 6, 2)
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        QApplication.sendEvent(viewport, QMouseEvent(
            QMouseEvent.Type.MouseMove, QPointF(end), QPointF(viewport.mapToGlobal(end)),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
        assert viewer.navigation.state(1).slice_index == 3
        assert viewer.viewports[1].image_label._overlay.crosshair == pytest.approx((2, 1), abs=.05)
    for cell_id in range(4):
        if cell_id not in mode.cell_ids:
            assert viewer.navigation.state(cell_id).snapshot() == before["cells"][cell_id]
            assert viewer.viewports[cell_id].image_label._overlay.crosshair is None
    assert viewer.controller.window_level_for_cell(0) == (-600, 1500)
    assert viewer.navigation.state(1).pet_min == .1


def test_link_removal_refreshes_painted_overlays_and_toggle_filters_annotations(app, viewer):
    QTest.mouseClick(viewer.viewports[0], Qt.MouseButton.LeftButton, pos=pixel_position(viewer.viewports[0], 2, 6))
    assert viewer.viewports[1].image_label._overlay.assumed_alignment
    before = viewer.navigation.snapshot()
    viewer.controller.set_series_coordinate_link(viewer.controller.coordinate_link_options(0)[0], False)
    app.processEvents()
    target = viewer.viewports[1].image_label
    assert target._overlay.crosshair is None and target._overlay.locator is None
    assert target.toolTip() == ""
    assert viewer.navigation.snapshot() == before
    assert viewer.viewports[0].image_label._overlay.crosshair is not None
    viewer.controller.set_series_coordinate_link(viewer.controller.coordinate_link_options(0)[0], True)
    assert target._overlay.crosshair is not None and target._overlay.locator is not None
    viewer.locator_checkbox.setChecked(False)
    assert target._overlay.locator is None and target._overlay.assumed_alignment
    viewer.crosshair_tool_button.setChecked(False)
    assert target._overlay.crosshair is None and not target._overlay.assumed_alignment
    assert target.toolTip() == ""


def test_hovered_locator_tracks_plane_without_moving_other_view_and_parallel_planes_have_no_line(app, viewer):
    QTest.mouseClick(viewer.viewports[0], Qt.MouseButton.LeftButton, pos=pixel_position(viewer.viewports[0], 2, 6))
    peer = viewer.navigation.state(1).snapshot()
    wheel(viewer.viewports[0], 1)
    app.processEvents()
    assert viewer.navigation.state(1).snapshot() == peer
    overlay = viewer.viewports[1].image_label._overlay
    assert overlay.locator is not None and overlay.locator.label == "CT Axial"
    assert viewer.viewports[0].image_label._overlay.crosshair is None
    # Another axial PET view has no unique locator line even though its series is linked.
    assert viewer.viewports[3].image_label._overlay.locator is None


def test_coverage_rejection_is_visible_in_status_bar(app, tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"frame_uid": generate_uid(), "shape": (3, 3, 3), "origin": (2, 2, 2)})
    window = MainWindow()
    try:
        window.controller.open_dicom_folder(tmp_path)
        for cell_id, dataset_id in enumerate(ids):
            window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        window.controller.set_series_coordinate_link(window.controller.coordinate_link_options(0)[0], True)
        before = window.navigation.state(1).snapshot()
        window.controller.select_crosshair(0, 0, 0)
        assert "Crosshair skipped View 2: Selected point is outside target coverage" in window.statusBar().currentMessage()
        assert window.navigation.state(1).snapshot() == before
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()
