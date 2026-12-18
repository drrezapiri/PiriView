import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from pydicom.uid import generate_uid

from piriview.ui.collage import CollageLayout
from piriview.ui.coordinate_links import CoordinateLinksDialog
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair
from test_scroll_sync_ui import wheel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("mode", list(CollageLayout))
def test_ui_link_then_hover_scroll_preserves_hidden_views_and_display(app, tmp_path, monkeypatch, mode):
    ids = write_sync_pair(tmp_path, enhanced_pet=True, pet_options={"frame_uid": generate_uid()})
    window = MainWindow()
    dialogs = []

    def create_link(dialog):
        dialogs.append(dialog)
        assert dialog.target_combo.currentData().target_cell_id == 1
        assert not dialog.link_button.isEnabled()
        dialog.confirm_box.click()
        assert dialog.link_button.isEnabled()
        before = window.navigation.snapshot()
        dialog.link_button.click()
        assert window.navigation.snapshot() == before
        assert dialog.remove_button.isEnabled()
        assert "alignment assumed" in dialog.status_label.text()
        assert not dialog.link_button.isEnabled()
        return 0

    monkeypatch.setattr(CoordinateLinksDialog, "exec", create_link)
    try:
        window.controller.open_dicom_folder(tmp_path)
        for cell_id, dataset_id in enumerate((*ids, *ids)):
            window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
            window.scroll_sync_controls.member_boxes[cell_id].click()
        window.scroll_sync_controls.toggle.click()
        window.controller.select_cell(0)
        window.controller.apply_ct_window_preset(0, "Lung")
        window.controller.set_pet_display_range(1, .1, 2)
        window.show()
        app.processEvents()
        window.scroll_sync_controls.coordinate_link_button.click()
        assert len(dialogs) == 1
        assert window.imaging.coordinate_link(*ids) is not None
        assert "alignment assumed" in window.scroll_sync_controls.help_label.toolTip()
        window.layout_buttons.setCurrentIndex(window.layout_buttons.findData(mode))
        app.processEvents()
        before = window.navigation.snapshot()
        selected = mode.cell_ids[-1]
        window.controller.select_cell(selected)
        events = []
        window.controller.subscribe(events.append)
        wheel(window.viewports[0], 2)
        app.processEvents()
        assert len(events) == 1 and events[0].topic == "navigation_changed"
        assert window.controller.active_cell_id() == selected
        assert window.navigation.state(0).slice_index == 6
        if mode != CollageLayout.SINGLE:
            assert window.navigation.state(1).slice_index == 3
            assert "User-linked coordinates" in window.scroll_sync_controls.member_boxes[0].toolTip()
        else:
            assert not window.scroll_sync_controls.coordinate_link_button.isEnabled()
        for cell_id in range(4):
            if cell_id not in mode.cell_ids:
                assert window.navigation.state(cell_id).snapshot() == before["cells"][cell_id]
        assert window.controller.window_level_for_cell(0) == (-600, 1500)
        assert window.navigation.state(1).pet_min == .1
        assert window.imaging.coordinate_link(*ids) is not None
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_pair_change_requires_new_declaration_and_remove_restores_rejection(app, tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"frame_uid": generate_uid()})
    window = MainWindow()
    try:
        window.controller.open_dicom_folder(tmp_path)
        for cell_id, dataset_id in enumerate((ids[0], ids[1], ids[1])):
            window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        window.controller.select_cell(0)
        dialog = CoordinateLinksDialog(window.controller.coordinate_link_options(0), window)

        def apply(option, enabled):
            window.controller.set_series_coordinate_link(option, enabled)
            dialog.set_options(window.controller.coordinate_link_options(0))

        dialog.link_requested.connect(apply)
        dialog.show()
        app.processEvents()
        assert dialog.width() <= dialog.screen().availableGeometry().width()
        dialog.confirm_box.click()
        dialog.target_combo.setCurrentIndex(1)
        assert not dialog.confirm_box.isChecked()
        assert not dialog.link_button.isEnabled()
        dialog.confirm_box.click()
        dialog.link_button.click()
        assert window.imaging.coordinate_link(*ids) is not None
        assert dialog.target_combo.currentData().target_cell_id == 2
        dialog.remove_button.click()
        assert window.imaging.coordinate_link(*ids) is None
        assert not dialog.link_button.isEnabled()
        assert "Frames of reference differ" in window.imaging.cross_series_slice_match(
            ids[0], "axial", 4, ids[1], "axial").reason.value
        dialog.close()
        dialog.deleteLater()
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def test_closing_unconfirmed_dialog_does_not_create_link(app, tmp_path, monkeypatch):
    ids = write_sync_pair(tmp_path, pet_options={"frame_uid": generate_uid()})
    window = MainWindow()
    try:
        window.controller.open_dicom_folder(tmp_path)
        for cell_id, dataset_id in enumerate(ids):
            window.controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        window.controller.select_cell(0)

        def close_dialog(dialog):
            assert not dialog.link_button.isEnabled()
            dialog.reject()
            return 0

        monkeypatch.setattr(CoordinateLinksDialog, "exec", close_dialog)
        before = window.navigation.snapshot()
        window.scroll_sync_controls.coordinate_link_button.click()
        assert window.navigation.snapshot() == before
        assert window.imaging.coordinate_link(*ids) is None
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()
