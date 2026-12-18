"""Exercise reviewed CT import and pair approval in both scaled UI jobs."""
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from piriview.ui.fusion_window import FusionWindow
from piriview.ui.import_dialog import ImportReviewDialog, ImportPreviewDialog
from test_import_ui import app, viewer
from test_nifti_fusion import pair
from test_project import save, reload_into
from test_file_import import controller


def test_review_nifti_pair_and_commit_material_overlay(app, viewer, tmp_path):
    paths = pair(tmp_path)
    c = viewer.controller
    scan = c.scan_import(paths)
    ct, overlay = [next(i.key for i in scan.candidates if i.descriptor.source_path == str(path)) for path in paths]
    review = ImportReviewDialog(c, scan, viewer)
    review.show()
    app.processEvents()
    assert not review.ct_checks[ct].isChecked()
    review.ct_checks[ct].click()
    review.reviewed.setChecked(True)
    seen = []
    def accept_preview():
        active = QApplication.activeModalWidget()
        if isinstance(active, ImportPreviewDialog):
            seen.append(True)
            active.accept()
        else:
            QTimer.singleShot(10, accept_preview)
    QTimer.singleShot(0, accept_preview)
    review.buttons.button(QDialogButtonBox.StandardButton.Ok).click()
    assert seen and review.prepared
    c.commit_import(review.prepared)
    window = FusionWindow(c, viewer, background_id=ct, overlay_id=overlay)
    window.show()
    app.processEvents()
    assert window.ct_combo.currentData() == ct
    assert window.pet_combo.currentData() == overlay
    assert 'candidate identity' in window.status.text() and not window.commit_button.isEnabled()
    window.fusion_controls.mode.setCurrentIndex(window.fusion_controls.mode.findData('diverging'))
    window.pet_controls.minimum_edit.setText('-12')
    window.pet_controls.maximum_edit.setText('20')
    window.pet_controls.apply_button.click()
    assert c.imaging.coordinate_transform(overlay, ct) is None
    window.confirm.click()
    window.commit_button.click()
    fused = window.result_descriptor
    assert fused.display.overlay_mode == 'diverging' and fused.pet_display.minimum == -12
    c.assign_series_to_cell(fused.dataset_id, cell_id=0)
    pixels = c.viewport_frame(0).overlay_pixels
    save(c, tmp_path/'saved.piriview')
    fresh = controller()
    reload_into(fresh, tmp_path/'saved.piriview')
    np.testing.assert_array_equal(fresh.viewport_frame(0).overlay_pixels, pixels)
    assert fresh.viewport_frame(0).fusion_display == fused.display
    review.deleteLater()
    window.deleteLater()
