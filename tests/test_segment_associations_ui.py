import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from dataclasses import replace
import pytest
from pydicom.uid import generate_uid
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from piriview.app.importing import ImportChoice, ImportRole
from piriview.ui.import_dialog import ImportReviewDialog, ImportPreviewDialog
from piriview.ui.segment_associations import AssociationDialog, LabelSelectionDialog
from piriview.segmentation.models import SegmentAssociation
from test_import_ui import app, viewer
from test_segment_associations import setup_pair, align
from test_file_import import write_nifti, open_images
from sync_fixtures import write_sync_pair
from piriview.imaging.transforms import RigidTransform
import numpy as np


def test_open_associations_labels_existing_picker_and_preview(app, viewer, tmp_path, monkeypatch):
    old = open_images(viewer.controller, [write_nifti(tmp_path / 'old.nii')]).descriptors[0].dataset_id
    write_sync_pair(tmp_path / 'pair')
    path = write_nifti(tmp_path / 'mask.nii', np.ones((9, 9, 9), dtype=np.int16), np.diag([-1., -1, 1, 1]))
    scan = viewer.controller.scan_import([tmp_path / 'pair', path])
    ct = next(i for i in scan.candidates if i.descriptor.modality == 'CT')
    pet = next(i for i in scan.candidates if i.descriptor.modality == 'PT')
    mask = next(i for i in scan.candidates if i.file_volume is not None)
    dialog = ImportReviewDialog(viewer.controller, scan, viewer)
    row = next(i for i, item in enumerate(scan.candidates) if item.key == mask.key)
    dialog.session.set_role(mask.key, ImportRole.SEGMENTATION)
    dialog.session.set_target(mask.key, ct.key)
    dialog._refresh_choices()
    before = viewer.navigation.snapshot()
    def choose_labels(window):
        window._set_all(Qt.CheckState.Unchecked)
        window.list.item(0).setCheckState(Qt.CheckState.Checked)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(LabelSelectionDialog, 'exec', choose_labels)
    def choose_images(window):
        assert old not in window.rows
        assert window.rows[ct.key][0].isChecked()
        assert not window.rows[pet.key][0].isChecked()
        window.add_existing_button.click()
        assert old in window.rows and not window.rows[old][0].isChecked()
        window.rows[pet.key][0].setChecked(True)
        window.rows[pet.key][1].click()
        window.reviewed.setChecked(True)
        window._accept()
        return window.result()
    monkeypatch.setattr(AssociationDialog, 'exec', choose_images)
    dialog.associate_buttons[row].click()
    assert dialog.choices()[row].associations == (SegmentAssociation(pet.key),)
    assert viewer.navigation.snapshot() == before
    assert len(viewer.controller.series_catalog()) == 1
    dialog.reviewed.setChecked(True)
    prepared = viewer.controller.prepare_import(scan, dialog.choices(), replace_workspace=False)
    preview = ImportPreviewDialog(viewer.controller, prepared, viewer)
    preview.series_combo.setCurrentIndex(preview.series_combo.findData(pet.key))
    assert preview.session.frame(0).label_planes
    assert preview.session.frame(0).pet_display is not None
    assert 'Ready' in preview.association_status.toPlainText()
    preview.deleteLater()
    dialog.deleteLater()


def install_pending_mask(viewer, tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={'frame_uid': generate_uid()})
    viewer.controller.open_dicom_folder(tmp_path)
    for cell, identity in enumerate(ids):
        viewer.controller.assign_series_to_cell(identity, cell_id=cell)
    viewer.controller.select_cell(0)
    values = np.zeros((9, 9, 9), dtype=np.int16)
    values[2:7, 2:7, :] = 7
    values[3:5, 3:5, :] = 42
    scan = viewer.controller.scan_import([write_nifti(tmp_path / 'mask.nii', values, np.diag([-1., -1, 1, 1]))])
    choice = ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, ids[0], True)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, (choice,), replace_workspace=False))
    viewer.tool_palettes.select('segment')
    return ids


def test_live_editor_cancel_apply_label_subset_and_alignment_refresh(app, viewer, tmp_path, monkeypatch):
    ids = install_pending_mask(viewer, tmp_path)
    item = viewer.controller.segmentation.maps()[0]
    viewer.segment_controls.tree.setCurrentItem(viewer.segment_controls.tree.topLevelItem(0).child(0))
    before = viewer.navigation.snapshot()
    monkeypatch.setattr(AssociationDialog, 'exec', lambda dialog: QDialog.DialogCode.Rejected)
    viewer.segment_controls.associations_button.click()
    assert viewer.controller.segmentation.maps()[0].image_associations == item.image_associations
    def choose(window):
        assert 'Pending' in window.table.item(1, 3).text()
        window.rows[ids[1]][0].setChecked(True)
        window.rows[ids[1]][2] = (42,)
        window.reviewed.setChecked(True)
        window._accept()
        return window.result()
    monkeypatch.setattr(AssociationDialog, 'exec', choose)
    viewer.segment_controls.associations_button.click()
    assert viewer.navigation.snapshot() == before
    assert viewer.controller.segmentation.maps()[0].values is item.values
    viewer.controller.select_cell(1)
    app.processEvents()
    root = viewer.segment_controls.tree.topLevelItem(0)
    assert 'pending alignment' in root.text(0)
    assert root.childCount() == 1 and root.child(0).text(0).startswith('42:')
    assert not viewer.controller.viewport_frame(1).label_planes
    unaligned = viewer.viewports[1].image_label.pixmap().toImage()
    option = viewer.controller.coordinate_link_options(1)[0]
    viewer.controller.set_series_coordinate_link(option, True)
    app.processEvents()
    assert 'pending' not in viewer.segment_controls.tree.topLevelItem(0).text(0)
    assert viewer.controller.viewport_frame(1).label_planes
    assert viewer.viewports[1].image_label.pixmap().toImage() != unaligned
    viewer.controller.set_series_coordinate_link(viewer.controller.coordinate_link_options(1)[0], False)
    app.processEvents()
    assert not viewer.controller.viewport_frame(1).label_planes
    assert viewer.viewports[1].image_label.pixmap().toImage() == unaligned


def test_live_preview_is_discardable_and_unassociated_masks_remain_manageable(app, viewer, tmp_path, monkeypatch):
    ids = install_pending_mask(viewer, tmp_path)
    before = viewer.navigation.snapshot()
    maps = viewer.controller.segmentation.maps()
    def inspect_preview(window):
        assert window.session.frame(0) is not None
        assert viewer.controller.segmentation.maps()[0] is maps[0]
        assert viewer.navigation.snapshot() == before
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(ImportPreviewDialog, 'exec', inspect_preview)
    def choose(window):
        window.preview_button.click()
        for check, _, _ in window.rows.values():
            check.setChecked(False)
        window.reviewed.setChecked(True)
        window._accept()
        return window.result()
    monkeypatch.setattr(AssociationDialog, 'exec', choose)
    viewer.segment_controls.associations_button.click()
    assert viewer.navigation.snapshot() == before
    assert not viewer.controller.segmentation.maps()[0].image_associations
    assert viewer.segment_controls.associations_button.isEnabled()
    assert not viewer.segment_controls.tree.isVisible()
    assert len(viewer.controller.segmentation_catalog()) == 1
