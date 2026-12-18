"""Actual FusionWindow CT pair creation, failed retry and saved alignment editing."""

import numpy as np
import pytest
from pydicom.uid import generate_uid
from PySide6.QtWidgets import QApplication

from piriview.ui.fusion_window import FusionWindow
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize('different_frames', [False, True])
def test_ct_window_confirm_failure_retry_render_and_edit(app, tmp_path, different_frames):
    options = {'modality': 'CT'}
    if different_frames:
        options['frame_uid'] = generate_uid()
    ids = write_sync_pair(tmp_path, pet_options=options)
    window = MainWindow()
    dialog = edit = None
    try:
        c = window.controller
        c.open_dicom_folder(tmp_path)
        for cell, identity in enumerate(ids):
            c.assign_series_to_cell(identity, cell_id=cell)
        window.show()
        dialog = FusionWindow(c, window)
        dialog.show()
        app.processEvents()
        assert dialog._ready
        # Select explicit sources: both are CT and either catalog order is valid.
        dialog.ct_combo.setCurrentIndex(dialog.ct_combo.findData(ids[0]))
        dialog.pet_combo.setCurrentIndex(dialog.pet_combo.findData(ids[1]))
        assert not dialog.commit_button.isEnabled()
        dialog.manual_box.click()
        dialog.translations[0].setValue(.5)
        dialog.rotations[2].setValue(12)
        dialog._refresh()
        preview = dialog.workspace.preview(0).overlay
        mapping = dialog.workspace.mapping
        before = (c.imaging.catalog_revision, c.imaging.alignment_revision, c.imaging.series())
        def veto():
            raise ValueError('Synthetic catalog veto')
        c.imaging.add_catalog_barrier(veto)
        dialog.confirm.click()
        dialog.commit_button.click()
        assert 'Synthetic catalog veto' in dialog.status.text()
        assert dialog.result_descriptor is None and dialog.isVisible()
        assert c.imaging.coordinate_link(*ids) is None
        assert (c.imaging.catalog_revision, c.imaging.alignment_revision, c.imaging.series()) == before
        dialog.workspace.step(0, 1)
        dialog.workspace.step(0, -1)
        dialog._refresh()
        assert 'Sources or alignment changed' not in dialog.status.text()
        c.imaging.remove_catalog_barrier(veto)
        dialog.commit_button.click()
        recipe = dialog.result_descriptor
        assert recipe is not None
        assert c.imaging.coordinate_transform(ids[1], ids[0]) == mapping
        c.assign_series_to_cell(recipe.dataset_id, cell_id=2)
        c.set_slice(2, 4)
        np.testing.assert_allclose(c.viewport_frame(2).overlay_pixels, preview, equal_nan=True)
        edit = FusionWindow(c, window, existing_id=recipe.dataset_id)
        assert edit.workspace.mapping == mapping
        assert not edit.ct_combo.isEnabled() and not edit.pet_combo.isEnabled()
        edit.translations[2].setValue(.5)
        expected = edit.workspace.preview(0).overlay
        edit.confirm.click()
        edit.commit_button.click()
        assert edit.result_descriptor == recipe
        np.testing.assert_allclose(c.viewport_frame(2).overlay_pixels, expected, equal_nan=True)
    finally:
        for widget in (edit, dialog, window):
            if widget is not None:
                widget.close()
                widget.deleteLater()
        app.processEvents()
