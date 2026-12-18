import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication
from pydicom.uid import generate_uid

from piriview.core.display import PetColormap
from piriview.ui.collage import CollageLayout
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair
from test_scroll_sync_ui import wheel, image_center_color


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    ct_id, pet_id = write_sync_pair(tmp_path, enhanced_pet=True,
                                    pet_options={"study_uid": generate_uid()})
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell_id, dataset_id in enumerate((ct_id, pet_id, ct_id, pet_id)):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
    window.controller.set_pet_display_range(1, 0, 5)
    window.controller.set_pet_colormap(1, PetColormap.RAINBOW)
    window.controller.apply_ct_window_preset(0, "Lung")
    window.resize(1280, 800)
    window.show()
    app.processEvents()
    yield window
    window.close()
    window.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("mode", list(CollageLayout))
def test_actual_controls_and_hover_wheel_work_in_every_layout(app, viewer, mode):
    controls = viewer.scroll_sync_controls
    for box in controls.member_boxes:
        box.click()
    controls.toggle.click()
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
    app.processEvents()
    controller = viewer.controller
    controller.select_cell(mode.cell_ids[-1])
    before = viewer.navigation.snapshot()
    color = image_center_color(viewer.viewports[1])
    position = viewer.viewports[0].image_label.mapTo(viewer, QPoint())
    events = []
    controller.subscribe(events.append)
    wheel(viewer.viewports[0], 2)  # CT 4 -> 6 mm; PET 2 -> 3, not index 6
    app.processEvents()
    assert len(events) == 1 and events[0].topic == "navigation_changed"
    assert viewer.navigation.state(0).slice_index == 6
    assert controller.active_cell_id() == mode.cell_ids[-1]
    assert controller.window_level_for_cell(0) == (-600, 1500)
    assert viewer.navigation.state(1).pet_colormap == PetColormap.RAINBOW.value
    for cell_id in range(4):
        if cell_id not in mode.cell_ids:
            assert viewer.navigation.state(cell_id).snapshot() == before["cells"][cell_id]
    if mode != CollageLayout.SINGLE:
        assert viewer.navigation.state(1).slice_index == 3
        assert "4/5" in viewer.viewports[1].plane_label.text()
        assert image_center_color(viewer.viewports[1]) != color
        assert "PET/CT" in controls.member_boxes[0].toolTip()
        assert "views linked" in controls.help_label.text()
        assert viewer.viewports[0].image_label.mapTo(viewer, QPoint()) == position
        wheel(viewer.viewports[1], -2)  # PET 3 -> 1; CT returns to 2 mm
        assert viewer.navigation.state(0).slice_index == 2
    else:
        assert "One view visible" in controls.help_label.text()
    assert all(controls.member_boxes[i].isChecked() for i in range(4))


def test_coverage_failure_is_visible_and_feedback_does_not_shift_images(app, tmp_path):
    ct_id, pet_id = write_sync_pair(tmp_path, pet_options={"shape": (3, 5, 5), "origin": (0, 0, 2)})
    window = MainWindow()
    try:
        window.controller.open_dicom_folder(tmp_path)
        for cell_id, dataset_id in enumerate((ct_id, pet_id)):
            window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
            window.scroll_sync_controls.member_boxes[cell_id].click()
        window.scroll_sync_controls.toggle.click()
        window.resize(1280, 800)
        window.show()
        app.processEvents()
        point = window.viewports[0].image_label.mapTo(window, QPoint())
        peer = window.navigation.state(1).snapshot()
        wheel(window.viewports[0], 4)
        app.processEvents()
        assert window.navigation.state(1).snapshot() == peer
        assert "Sync skipped View 2" in window.statusBar().currentMessage()
        assert "outside target coverage" in window.statusBar().currentMessage()
        assert "outside target coverage" in window.scroll_sync_controls.member_boxes[0].toolTip()
        assert window.viewports[0].image_label.mapTo(window, QPoint()) == point
        wheel(window.viewports[0], -2)
        assert window.navigation.state(1).slice_index == 2
        assert "Sync skipped" not in window.statusBar().currentMessage()
    finally:
        window.close()


@pytest.mark.parametrize("different_study", [False, True])
def test_different_frames_explain_why_a_pet_ct_pair_cannot_link(app, tmp_path, different_study):
    options = {"frame_uid": generate_uid()}
    if different_study:
        options["study_uid"] = generate_uid()
    ids = write_sync_pair(tmp_path, pet_options=options)
    window = MainWindow()
    try:
        window.controller.open_dicom_folder(tmp_path)
        for cell_id, dataset_id in enumerate(ids):
            window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
            window.scroll_sync_controls.member_boxes[cell_id].click()
        window.scroll_sync_controls.toggle.click()
        assert "no matching pair" in window.scroll_sync_controls.help_label.toolTip()
        assert "Frames of reference differ" in window.scroll_sync_controls.help_label.toolTip()
    finally:
        window.close()
