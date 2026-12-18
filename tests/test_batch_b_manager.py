"""Focused BATCH-B manager hierarchy, selection and workflow presentation tests."""
from dataclasses import replace
from hashlib import sha256
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from piriview.batch.storage import (BatchCaseOutline, BatchLabelOutline,
    BatchRoiOutline, BatchSegmentationOutline)
from piriview.batch.models import Member
from piriview.core.provenance import UserIdentity
from piriview.ui.batch_workspace import Form
from test_batch import setup_batch, register
from test_import_ui import app, viewer


def _cases(viewer, tmp_path):
    controller = setup_batch(tmp_path)
    viewer.controller.batch.attach(controller.batch.store)
    return tuple(register(viewer.controller, tmp_path, index,
                          presentation=viewer.project_presentation()) for index in range(3))


def test_manager_tree_search_filters_sort_and_checkbox_selection(viewer, app, tmp_path, monkeypatch):
    cases = _cases(viewer, tmp_path)
    store = viewer.controller.batch.store
    outlines = {
        cases[0].case_id: BatchCaseOutline((
            BatchSegmentationOutline('seg-a', 'Primary mask', (
                BatchLabelOutline(1, 'Tumour', (220, 20, 60), True),
                BatchLabelOutline(4, 'Node', (30, 120, 240), False))),
            BatchSegmentationOutline('seg-b', 'Second mask', (
                BatchLabelOutline(2, 'Organ', (10, 200, 80), False),))),
            (BatchRoiOutline('roi-a', 'Response ROI', 'ellipse'),)),
        cases[1].case_id: BatchCaseOutline((), ()),
        cases[2].case_id: BatchCaseOutline((
            BatchSegmentationOutline('seg-only', 'Standalone mask', (
                BatchLabelOutline(7, 'Standalone label', (150, 80, 20), False),)),), ()),
    }
    monkeypatch.setattr(store, 'case_outline', lambda case_id: outlines[case_id])
    reviewer = UserIdentity('local:batch-b-reviewer', 'Batch B Reviewer')
    store.update_members((Member(reviewer, ('reviewer',)),))
    store.assign_cases((cases[1].case_id,), reviewer_id=reviewer.user_id)
    store.review_case(cases[1].case_id, 'ready', viewer.controller.current_user)
    store.review_case(cases[2].case_id, 'finalized', viewer.controller.current_user)
    current = store.catalogue.cases
    base = current[1].bindings[0]
    fusion_bindings = (base, replace(base, channel_id='overlay',
        dataset_id=base.dataset_id + '-overlay',
        content_id=sha256((base.content_id + '-overlay').encode()).hexdigest()))
    fusion = replace(current[1], bindings=fusion_bindings,
        checkpoints=tuple(replace(cp, bindings=fusion_bindings) for cp in current[1].checkpoints),
        fusion_pair=(base.dataset_id, base.dataset_id + '-overlay'))
    segmentation_only = replace(current[2], bindings=(), fusion_pair=None,
        checkpoints=tuple(replace(cp, bindings=()) for cp in current[2].checkpoints))
    store.catalogue = replace(store.catalogue, cases=(current[0], fusion, segmentation_only))
    order = tuple(case.case_id for case in store.catalogue.cases)

    actions = viewer.batch_actions
    actions.show(); app.processEvents()
    tree = actions.dialog.table
    assert [tree.headerItem().text(column) for column in range(tree.columnCount())] == [
        'Item name', 'Type', 'Segmentations', 'ROIs', 'State', 'Assigned to']
    root = next(tree.topLevelItem(row) for row in range(tree.topLevelItemCount())
                if tree.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole) == cases[0].case_id)
    assert not root.isExpanded()
    assert root.text(1) == 'Image + segmentation' and root.text(2) == '2' and root.text(3) == '1'
    segmentations = [root.child(index) for index in range(root.childCount())
                     if root.child(index).data(0, Qt.ItemDataRole.UserRole + 1) == 'segmentation']
    assert [item.text(0) for item in segmentations] == ['Primary mask', 'Second mask']
    label = segmentations[0].child(0)
    assert label.text(0) == '1 — Tumour' and label.text(1) == 'Label · Locked'
    assert 'RGB (220, 20, 60)' in label.toolTip(0)
    assert any(root.child(index).text(0) == 'Response ROI' for index in range(root.childCount()))
    assert not store.catalogue.case(cases[0].case_id).case_field_ids
    assert all(root.child(index).data(0, Qt.ItemDataRole.UserRole + 1) != 'case_fields'
               for index in range(root.childCount()))
    fusion_root = next(tree.topLevelItem(row) for row in range(tree.topLevelItemCount())
                       if tree.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole) == cases[1].case_id)
    assert fusion_root.text(1) == 'Fusion'
    assert [fusion_root.child(index).text(1) for index in range(2)] == ['Fusion source', 'Fusion source']
    segmentation_root = next(tree.topLevelItem(row) for row in range(tree.topLevelItemCount())
                             if tree.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole) == cases[2].case_id)
    assert segmentation_root.text(1) == 'Segmentation only'

    label.setCheckState(0, Qt.CheckState.Checked)
    assert segmentations[0].checkState(0) == Qt.CheckState.PartiallyChecked
    assert root.checkState(0) == Qt.CheckState.PartiallyChecked
    assert cases[0].case_id not in actions.dialog.selected_ids()
    assert any(node_type == 'label' and object_id == 'seg-a:1'
               for _, node_type, object_id in actions.dialog.selected_objects())

    first = outlines[cases[0].case_id]
    primary = first.segmentations[0]
    outlines[cases[0].case_id] = replace(first, segmentations=(replace(primary,
        labels=primary.labels + (BatchLabelOutline(9, 'New label', (90, 90, 90), False),)),
        first.segmentations[1]))
    actions.dialog._outline_cache.clear(); actions.dialog.refresh()
    tree = actions.dialog.table
    root = next(tree.topLevelItem(row) for row in range(tree.topLevelItemCount())
                if tree.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole) == cases[0].case_id)
    primary_item = next(root.child(index) for index in range(root.childCount())
                        if root.child(index).text(0) == 'Primary mask')
    assert primary_item.checkState(0) == Qt.CheckState.PartiallyChecked
    assert primary_item.child(primary_item.childCount() - 1).text(0) == '9 — New label'
    assert primary_item.child(primary_item.childCount() - 1).checkState(0) == Qt.CheckState.Unchecked

    for query in ('Patient 0', 'Primary mask', 'Tumour', 'Response ROI'):
        actions.dialog.search.setText(query); app.processEvents()
        assert not root.isHidden()
        assert sum(not tree.topLevelItem(row).isHidden() for row in range(tree.topLevelItemCount())) == 1
    actions.dialog.select_all_filtered()
    assert actions.dialog.selected_ids() == (cases[0].case_id,)
    actions.dialog.select_entire_batch()
    assert actions.dialog.selected_ids() == tuple(case.case_id for case in cases)

    actions.dialog.search.clear()
    actions.dialog.state_filter.setCurrentIndex(actions.dialog.state_filter.findData('Ready'))
    app.processEvents()
    assert [tree.topLevelItem(row).text(4) for row in range(tree.topLevelItemCount())
            if not tree.topLevelItem(row).isHidden()] == ['Ready']
    actions.dialog.state_filter.setCurrentIndex(0)
    actions.dialog.type_filter.setCurrentIndex(actions.dialog.type_filter.findData('Image + segmentation'))
    app.processEvents()
    assert sum(not tree.topLevelItem(row).isHidden() for row in range(tree.topLevelItemCount())) == 1
    actions.dialog.type_filter.setCurrentIndex(0)
    actions.dialog.reviewer_filter.setCurrentIndex(actions.dialog.reviewer_filter.findData(reviewer.user_id))
    app.processEvents()
    assert [tree.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole)
            for row in range(tree.topLevelItemCount()) if not tree.topLevelItem(row).isHidden()] == [cases[1].case_id]
    actions.dialog.reviewer_filter.setCurrentIndex(0)
    tree.setSortingEnabled(True); tree.sortItems(4, Qt.SortOrder.AscendingOrder)
    assert [tree.topLevelItem(row).text(4) for row in range(tree.topLevelItemCount())] == [
        'Saved', 'Ready', 'Finalized']
    assert tuple(case.case_id for case in store.catalogue.cases) == order

    started = []
    monkeypatch.setattr(actions, 'start', lambda case_id: started.append(case_id) or True)
    actions.dialog._activate_item(primary_item.child(0))
    assert started == [cases[0].case_id]


def test_admin_return_to_saved_uses_workflow_without_checkpoint(viewer, tmp_path, monkeypatch):
    cases = _cases(viewer, tmp_path)
    store = viewer.controller.batch.store
    ready = store.review_case(cases[0].case_id, 'ready', viewer.controller.current_user)
    checkpoint_count = len(ready.checkpoints)
    actions = viewer.batch_actions
    actions.show()
    root = next(actions.dialog.table.topLevelItem(row)
                for row in range(actions.dialog.table.topLevelItemCount())
                if actions.dialog.table.topLevelItem(row).data(0, Qt.ItemDataRole.UserRole) == ready.case_id)
    root.setCheckState(0, Qt.CheckState.Checked)
    assert actions.dialog.changes_button.isVisible() and actions.dialog.changes_button.isEnabled()
    monkeypatch.setattr(Form, 'exec', lambda dialog: QDialog.DialogCode.Accepted)
    assert actions.dialog.review('return_saved')
    returned = store.catalogue.case(ready.case_id)
    assert returned.workflow_state == 'saved'
    assert len(returned.checkpoints) == checkpoint_count
    assert returned.reviews[-1].action == 'return_saved'
