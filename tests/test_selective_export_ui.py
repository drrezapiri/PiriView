"""Exercise independent selections and the real project menu/worker at both Qt scales."""
import json
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QPushButton

from piriview.project.exporting import available_image_ids
from piriview.ui.project_export import ProjectExportDialog
from test_import_ui import app, viewer, prepare_masks
from test_project import rich_workspace
from test_selective_export import two_masks


def click(dialog, title):
    next(b for b in dialog.findChildren(QPushButton) if b.text() == title).click()


def test_selector_groups_and_four_actions(two_masks, app, tmp_path):
    c, ids, _, view = two_masks
    capture = c.capture_project(view)
    dialog = ProjectExportDialog(capture=capture, available=available_image_ids(capture.imaging))
    dialog.show()
    app.processEvents()
    dialog.destination.setText(str(tmp_path/'output'))
    images = dialog.rows['image_ids']
    masks = dialog.rows['segmentation_ids']
    shared = masks['seg:synthetic']
    assert shared.parent() is images[ids[0]].parent()
    assert masks['seg:second'].parent() is images[ids[1]].parent()
    assert c.imaging.series_by_id(ids[1]).modality in shared.text(0)
    assert set(images) == set(ids) and len(masks) == 2
    assert dialog.options()[1]['segmentation_ids'] == set(masks)
    click(dialog, 'Images only')
    assert dialog.options()[1]['image_ids'] == set(images) and not dialog.options()[1]['segmentation_ids']
    click(dialog, 'Segmentations only')
    assert dialog.options()[1]['segmentation_ids'] == set(masks) and not dialog.options()[1]['image_ids']
    click(dialog, 'Clear')
    assert not dialog.export_button.isEnabled()
    click(dialog, 'All')
    images[ids[0]].setCheckState(0, Qt.CheckState.Unchecked)
    masks['seg:second'].setCheckState(0, Qt.CheckState.Unchecked)
    assert dialog.options()[1]['image_ids'] == {ids[1]} and dialog.options()[1]['segmentation_ids'] == {'seg:synthetic'}
    assert dialog.export_button.isEnabled() and dialog.count.text() == 'Selected images: 1   Segmentations: 1'
    assert dialog.tree.viewport().isVisible()
    dialog.close()
    # Source unavailable on disk: still offer the independent committed mask.
    Path(c.imaging.series_by_id(ids[0]).instances[0].path).unlink()
    unavailable = ProjectExportDialog(capture=capture, available=available_image_ids(capture.imaging))
    assert ids[0] not in unavailable.rows['image_ids']
    shared = unavailable.rows['segmentation_ids']['seg:synthetic']
    assert shared.parent() is unavailable.rows['image_ids'][ids[1]].parent()
    assert c.imaging.series_by_id(ids[0]).description in shared.text(0)
    batch_dialog = ProjectExportDialog(selected_count=2, total_count=4)
    batch_dialog.destination.setText('batch')
    assert batch_dialog.scope.currentData() == 'selected'
    assert batch_dialog.options() == ('batch', dict(include_names=False, binary_masks=False))
    for widget in (dialog, unavailable, batch_dialog):
        widget.deleteLater()


@pytest.mark.parametrize('names', (False, True))
def test_menu_exports_only_checked_mask(app, viewer, tmp_path, monkeypatch, names):
    c = viewer.controller
    scan, choices = prepare_masks(viewer, tmp_path)
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=True))
    target = tmp_path/'only-mask'

    def select(dialog):
        dialog.destination.setText(str(target))
        click(dialog, 'Segmentations only')
        dialog.binary.setChecked(True)
        dialog.names.setChecked(names)
        return dialog.DialogCode.Accepted

    monkeypatch.setattr(ProjectExportDialog, 'exec', select)
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: None)
    viewer.project_actions.export_action.trigger()
    case = target/'case_001'
    manifest = json.loads((case/'case_manifest.json').read_text())
    assert not manifest['images']
    row, = manifest['segmentations']
    stem = 'seg' if names else 'segmentation_001'
    assert row['file'] == f'segmentations/{stem}.nii.gz'
    assert (case/row['file']).is_file() and not (case/'images').exists()
    assert row['reference_image'] is None and row['binary_masks']
    assert row['reference_dataset_id'] == c.segmentation.maps()[0].target_dataset_id


def test_large_selection_scrolls_and_absent_anchor_is_visible(two_masks, app):
    from dataclasses import replace
    c, _, _, view = two_masks
    capture = c.capture_project(view)
    masks = tuple(replace(capture.masks[0], segmentation_id=f'seg:{i}', name=f'Mask {i}',
                          target_dataset_id='absent-reference', associations=None) for i in range(120))
    dialog = ProjectExportDialog(capture=replace(capture, masks=masks), available=available_image_ids(capture.imaging))
    dialog.resize(500, 440)
    dialog.show()
    app.processEvents()
    last = dialog.rows['segmentation_ids']['seg:119']
    assert last.parent().text(0) == 'Associated series unavailable'
    assert 'absent-reference' in last.text(0)
    assert dialog.tree.verticalScrollBar().maximum() > 0
    dialog.tree.scrollToItem(last)
    assert dialog.tree.visualItemRect(last).intersects(dialog.tree.viewport().rect())
    assert dialog.count.isVisible() and dialog.export_button.isVisible()
    dialog.close()
    dialog.deleteLater()


def test_coordinate_anchor_without_membership_does_not_own_row(two_masks, app):
    from dataclasses import replace
    c, ids, _, view = two_masks
    capture = c.capture_project(view)
    shared = capture.masks[0]
    moved = replace(shared, associations=(shared.image_associations[1],))
    detached = replace(capture.masks[1], associations=())
    dialog = ProjectExportDialog(capture=replace(capture, masks=(moved, detached)), available=set(ids))
    images, masks = dialog.rows['image_ids'], dialog.rows['segmentation_ids']
    assert masks[moved.segmentation_id].parent() is images[ids[1]].parent()
    assert images[ids[0]].parent().childCount() == 1
    assert masks[detached.segmentation_id].parent().text(0) == 'Associated series unavailable'
    assert len(masks) == 2
    dialog.deleteLater()
