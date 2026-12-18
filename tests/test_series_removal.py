"""Series removal through the catalogue, project and actual Series menu."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from test_file_import import controller, open_images, write_nifti
from test_project import rich_workspace, save, reload_into
from test_selective_export import read_case, two_masks


def test_shared_reference_reanchor_and_project(two_masks, tmp_path):
    c, ids, fusion, ui = two_masks
    shared, exclusive = c.segmentation.maps()
    mapping = c.imaging.image_coordinate_mapping(*ids).transform
    original = Path(c.imaging.series_by_id(ids[0]).instances[0].path)
    contents = original.read_bytes()
    c.navigation.switch_presentation('lung')
    c.assign_series_to_cell(ids[0], cell_id=0)
    c.navigation.switch_presentation('viewer')
    plan = c.plan_series_removal(ids[0])
    assert len(plan.affected_cells) == 4
    assert plan.shared_masks[0].segmentation_id == shared.segmentation_id
    c.remove_series(plan)
    assert c.imaging.series() == (c.imaging.series_by_id(ids[1]),)
    assert [c.viewport_frame(i) is None for i in range(4)] == [True,False,True,True]
    assert c.navigation.visible_cell_ids() == (2,)
    c.navigation.switch_presentation('lung')
    assert c.viewport_frame(0) is None
    c.navigation.switch_presentation('viewer')
    moved = c.segmentation.get(shared.segmentation_id)
    assert moved.values is shared.values and moved.labels == shared.labels
    assert moved.image_associations == shared.image_associations[1:]
    xyz = shared.affine @ [1,2,3,1]
    expected = np.reshape(mapping.rotation,(3,3)) @ xyz[:3] + mapping.translation
    np.testing.assert_allclose((moved.affine @ [1,2,3,1])[:3], expected)
    assert c.segmentation.get(exclusive.segmentation_id) is exclusive
    ui = replace(ui, selected_series_id=None)
    saved = tmp_path/'removed.piriview'
    save(c, saved, ui)
    fresh = controller()
    reload_into(fresh, saved)
    _, manifest = read_case(fresh.capture_project(ui), tmp_path/'export')
    assert {i['dataset_id'] for i in manifest['images']} == {ids[1]}
    assert len(manifest['segmentations']) == 2
    assert original.read_bytes() == contents


def test_exclusive_and_last_image(two_masks,tmp_path):
    c, ids, fusion, ui = two_masks
    shared, exclusive = c.segmentation.maps()
    c.remove_series(c.plan_series_removal(fusion.dataset_id))
    assert len(c.imaging.series()) == 2
    c.remove_series(c.plan_series_removal(ids[1]))
    assert c.segmentation.maps() == (c.segmentation.get(shared.segmentation_id),)
    c.remove_series(c.plan_series_removal(ids[0]))
    assert not c.segmentation.maps() and not c.imaging.series()
    assert all(c.viewport_frame(i) is None for i in range(4))
    saved = tmp_path/'empty.piriview'
    save(c, saved, replace(ui, selected_series_id=None))
    restored = controller()
    reload_into(restored, saved)
    assert not restored.imaging.series() and not restored.segmentation.maps()


def test_stale_and_protected(two_masks):
    c, ids, _, _ = two_masks
    plan = c.plan_series_removal(ids[1])
    c.set_visible_cells((0,1,2,3))
    with pytest.raises(ValueError, match='changed'):
        c.remove_series(plan)
    mask = c.segmentation.maps()[1]
    locked = replace(mask, labels=tuple(replace(l,locked=True) for l in mask.labels))
    c.segmentation.commit((locked,), replace_workspace=True)
    with pytest.raises(ValueError, match='Unlock'):
        c.plan_series_removal(ids[1])
    c.measurements.begin_transaction()
    with pytest.raises(ValueError, match='annotation'):
        c.plan_series_removal(ids[0])
    assert len(c.imaging.series()) == 3



def test_barrier_and_missing_transform_preserve_everything(two_masks, monkeypatch):
    from types import SimpleNamespace
    c, ids, _, _ = two_masks
    stamp = c.project_stamp()
    plan = c.plan_series_removal(ids[1])
    def busy():
        raise ValueError('prediction active')
    c.imaging.add_catalog_barrier(busy)
    with pytest.raises(ValueError, match='prediction active'):
        c.remove_series(plan)
    assert c.project_stamp() == stamp
    c.imaging.remove_catalog_barrier(busy)
    monkeypatch.setattr(c.imaging, 'image_coordinate_mapping', lambda *_: SimpleNamespace(transform=None))
    with pytest.raises(ValueError, match='coordinate reference'):
        c.plan_series_removal(ids[0])
    assert c.project_stamp() == stamp
    c.segmentation.set_read_only_masks([c.segmentation.maps()[1].segmentation_id])
    with pytest.raises(ValueError, match='Reference-only'):
        c.plan_series_removal(ids[1])


from test_import_ui import app, viewer


def test_series_menu_cancel_then_remove_clicked_row(app, viewer, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QMenu, QMessageBox
    paths = [write_nifti(tmp_path/f'{n}.nii') for n in ('left','right')]
    open_images(viewer.controller, paths)
    widget = viewer.series_list
    target = widget.item(1)
    identity = target.data(Qt.ItemDataRole.UserRole)
    widget.setCurrentItem(widget.item(0))
    from PySide6.QtTest import QTest
    def choose():
        menu = app.activePopupWidget()
        action = next(a for a in menu.actions() if a.text() == 'Remove series…')
        QTimer.singleShot(0, click)
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())
    for confirm in (False, True):
        def click():
            box = app.activeModalWidget()
            assert isinstance(box,QMessageBox) and 'Original source files stay on disk.' in box.text()
            assert box.defaultButton() == box.button(QMessageBox.StandardButton.Cancel)
            button = next(b for b in box.buttons() if b.text() == 'Remove series') if confirm else box.defaultButton()
            button.click()
        QTimer.singleShot(0, choose)
        widget.customContextMenuRequested.emit(widget.visualItemRect(target).center())
        assert (viewer.controller.imaging.series_by_id(identity) is None) == confirm
    assert widget.count() == 1 and all(p.is_file() for p in paths)



def test_annotation_history_never_resurrects_removed_source(rich_workspace):
    from test_measurements import annotation
    c, ids, _, _ = rich_workspace
    keep = replace(annotation('keep'), source_id=ids[0])
    gone = replace(annotation('gone'), source_id=ids[1])
    c.measurements.restore((keep,gone))
    c.measurements.edit_text('keep','Renamed','original note')
    c.measurements.delete('gone')
    c.measurements.undo()
    c.remove_series(c.plan_series_removal(ids[1]))
    assert c.measurements.get('keep').name == 'Renamed' and c.measurements.get('gone') is None
    c.measurements.undo()
    assert c.measurements.records() == (keep,)
    c.measurements.redo()
    assert c.measurements.get('keep').name == 'Renamed' and c.measurements.get('gone') is None
