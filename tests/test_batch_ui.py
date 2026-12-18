"""Batch menu, sequential manual case editing and lifecycle without an AI runtime."""
from dataclasses import replace
from uuid import uuid4
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QDialog, QFileDialog, QLineEdit, QMessageBox
import numpy as np
import pytest

from piriview.app.importing import ImportRole
from piriview.app.batch import DirectCaseSpec
from piriview.batch.storage import BatchStore
from piriview.batch.models import CaseFieldDefinition
from piriview.ui.batch_workspace import (AssociatedCaseDialog, DatasetSnapshotDialog,
    Form)
from test_batch import setup_batch, register
from test_import_ui import app, viewer
from test_file_import import write_nifti
from test_segment_editing import stroke


def populate_batch(viewer, tmp_path):
    initial = setup_batch(tmp_path)
    viewer.controller.batch.attach(initial.batch.store)
    cases = [register(viewer.controller, tmp_path, i, presentation=viewer.project_presentation()) for i in range(3)]
    return cases


def test_case_field_tree_shows_recorded_author(viewer, tmp_path):
    cases = populate_batch(viewer, tmp_path)
    store = viewer.controller.batch.store
    field = CaseFieldDefinition(uuid4().hex, 'Score', 'scalar', 'mm')
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    case = store.catalogue.case(cases[0].case_id)
    store.set_case_fields(case.case_id, {field.field_id: 5},
        user=viewer.controller.current_user, expected_checkpoint=case.current.file_id)
    viewer.batch_actions.show()
    tree = viewer.batch_actions.dialog.table
    root = next(tree.topLevelItem(index) for index in range(tree.topLevelItemCount())
                if tree.topLevelItem(index).data(0, Qt.ItemDataRole.UserRole) == case.case_id)
    group = next(root.child(index) for index in range(root.childCount())
                 if root.child(index).text(0) == 'Case Fields')
    field_item = group.child(0)
    assert field_item.text(0) == f'Score: 5 mm · by {viewer.controller.current_user.username}'
    assert 'Recorded by ' + viewer.controller.current_user.username in field_item.toolTip(0)


def test_manual_navigation_ctrl_s_is_noop_and_resume_end(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    assert viewer.ai_runtime is None
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    actions.show()
    assert actions.dialog.table.rowCount() == 3
    assert actions.start(cases[0].case_id)
    assert viewer.tool_palettes.current_key() == 'batch'
    assert viewer.project_presentation().palette == 'segment'
    assert not actions.previous.isEnabled() and actions.next.isEnabled()
    assert viewer.controller.segmentation.maps()[0].labels[0].name == 'Target A'
    checkpoint_slice = viewer.navigation.state(0).slice_index
    slice_count = viewer.navigation.context(0)['slice_count']
    inspection_slice = (checkpoint_slice + 1) % slice_count
    checkpoint_id = actions.batch.store.catalogue.case(cases[0].case_id).current.file_id
    viewer.controller.set_slice(0, inspection_slice)
    assert viewer.project_actions.save()  # Ctrl+S route
    assert actions.batch.store.catalogue.case(cases[0].case_id).current.file_id == checkpoint_id
    assert actions.move(1)
    assert actions.move(-1)
    assert viewer.navigation.state(0).slice_index == checkpoint_slice
    assert actions.end()
    assert not viewer.controller.batch.active
    assert viewer.controller.projects.path is None
    assert actions.dialog.isVisible()
    assert actions.start(viewer.controller.batch.store.catalogue.resume_case_id)
    assert viewer.navigation.state(0).slice_index == checkpoint_slice
    assert actions.end()


def test_workspace_can_hide_and_continue_active_case_without_ending(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[1].case_id)
    actions.show()
    assert actions.dialog.continue_button.isEnabled()
    actions.dialog.continue_editing()
    assert not actions.dialog.isVisible()
    assert actions.batch.active_case_id == cases[1].case_id
    actions.show()
    actions.dialog.start()
    assert not actions.dialog.isVisible()
    assert actions.batch.active_case_id == cases[0].case_id
    assert actions.end()


def test_failed_save_blocks_next_close_and_sign_out(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    choices = iter((QMessageBox.StandardButton.Save, QMessageBox.StandardButton.Cancel) * 3)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args:
        QMessageBox.StandardButton.Discard if args[1] == 'Start Batch Review' else next(choices))
    assert actions.start(cases[0].case_id)
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: warnings.append(args[-1]))
    def fail(*args, **kwargs):
        raise OSError('disk full')
    monkeypatch.setattr(actions.batch, 'save', fail)
    stroke(viewer.controller, [(1., 1.)])
    app.processEvents()
    before = viewer.controller.project_stamp()
    assert not actions.move(1)
    event = QCloseEvent()
    viewer.closeEvent(event)
    assert not event.isAccepted()
    signouts = []
    viewer.logout_requested.connect(lambda: signouts.append(True))
    viewer.request_logout()
    assert not signouts
    assert viewer.controller.batch.active_case_id == cases[0].case_id
    assert viewer.controller.project_stamp() == before
    assert len(warnings) == 3
    actions.batch.end()  # release only the disposable test fixture


def test_new_and_register_dialogs_with_explicit_channels(viewer, tmp_path, monkeypatch):
    actions = viewer.batch_actions
    actions.show()
    def fill(dialog):
        for field in dialog.findChildren(QLineEdit):
            if field.accessibleName() == 'Project name':
                field.setText('Manual study')
            if field.accessibleName() == 'Case name':
                field.setText('Reviewed case')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', fill)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(tmp_path / 'manual.piribatch'), ''))
    actions.dialog.new()
    from test_project_ui import populate
    populate(viewer, tmp_path / 'image.nii')
    actions.dialog.add()
    case = actions.batch.store.catalogue.cases[0]
    assert case.name == 'Reviewed case'
    assert case.bindings[0].channel_id == 'image'
    assert actions.dialog.table.topLevelItem(0).text(4) == 'Saved'
    assert not actions.dialog.start_button.icon().isNull()
    assert actions.dialog.add_button.toolTip() and actions.dialog.add_button.accessibleName()


def test_missing_next_source_does_not_replace_case(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    from piriview.ui.project_actions import SourceRecoveryDialog
    monkeypatch.setattr(SourceRecoveryDialog, 'exec', lambda self: QDialog.DialogCode.Rejected)
    (tmp_path / 'case-1.nii').rename(tmp_path / 'moved.nii')
    before = viewer.controller.project_stamp()
    assert not actions.move(1)
    assert viewer.controller.batch.active_case_id == cases[0].case_id
    assert viewer.controller.project_stamp() == before
    assert actions.end()


def test_navigation_only_end_resumes_case_without_new_checkpoint(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[1].case_id)
    assert actions.save_state.text() == 'Saved'
    checkpoint_slice = viewer.navigation.state(0).slice_index
    slice_count = viewer.navigation.context(0)['slice_count']
    inspection_slice = (checkpoint_slice + 1) % slice_count
    checkpoint_id = actions.batch.store.catalogue.case(cases[1].case_id).current.file_id
    viewer.controller.set_slice(0, inspection_slice)
    app.processEvents()
    assert actions.save_state.text() == 'Saved'
    assert actions.end()
    path = actions.batch.store.path
    reopened = BatchStore.open(path)
    assert reopened.catalogue.resume_case_id == cases[1].case_id
    assert reopened.catalogue.case(cases[1].case_id).current.file_id == checkpoint_id
    actions.batch.attach(reopened)
    actions.show()
    assert cases[1].name in actions.dialog.resume_button.text()
    actions.dialog.resume()
    assert actions.batch.active_case_id == cases[1].case_id
    assert viewer.navigation.state(0).slice_index == checkpoint_slice
    assert actions.end()


def test_unified_add_cases_rename_remove_and_review_controls(viewer, tmp_path, monkeypatch):
    initial = setup_batch(tmp_path)
    viewer.controller.batch.attach(initial.batch.store)
    actions = viewer.batch_actions
    actions.show()
    assert not hasattr(actions.dialog, 'add_files_button')
    assert not hasattr(actions.dialog, 'add_folder_button')
    assert actions.dialog.add_associated_button.text() == 'Add items…'
    assert [action.text() for action in actions.dialog.add_cases_menu.actions()] == [
        'Add files…', 'Add folder…', 'Add image + segmentation…']
    paths = [write_nifti(tmp_path / f'bulk-{i}.nii', np.full((3, 4, 5), i, dtype=np.int16)) for i in range(2)]
    scan = viewer.controller.scan_import(paths)
    specs = tuple(DirectCaseSpec(item.key, name) for item, name in
                  zip(scan.candidates, ('First named case', 'Second named case')))
    viewer.controller.batch.add_direct_cases(scan, specs)
    actions.dialog.refresh()
    assert [case.name for case in actions.batch.store.catalogue.cases] == ['First named case', 'Second named case']
    actions.dialog.table.selectRow(0)
    def edit_case(dialog):
        for field in dialog.findChildren(QLineEdit):
            if field.accessibleName() == 'Case name':
                field.setText('Renamed in batch')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(Form, 'exec', edit_case)
    actions.dialog.rename()
    assert actions.batch.store.catalogue.cases[0].name == 'Renamed in batch'
    monkeypatch.setattr(Form, 'exec', lambda dialog: QDialog.DialogCode.Accepted)
    for row in range(2):
        actions.dialog.table.topLevelItem(row).setCheckState(0, Qt.CheckState.Checked)
    actions.dialog.review('ready')
    assert [case.status for case in actions.batch.store.catalogue.cases] == ['Ready', 'Ready']
    assert len(actions.dialog.selected_ids()) == 2
    actions.dialog.review('finalized')
    assert [case.status for case in actions.batch.store.catalogue.cases] == ['Finalized', 'Finalized']
    assert len(actions.dialog.selected_ids()) == 2
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    actions.dialog.remove()
    assert not actions.batch.store.catalogue.cases


def test_add_cases_menu_routes_to_existing_import_flows(viewer, tmp_path, monkeypatch):
    initial = setup_batch(tmp_path)
    viewer.controller.batch.attach(initial.batch.store)
    actions = viewer.batch_actions
    actions.show()
    routed = []
    monkeypatch.setattr(actions.dialog, 'add_files', lambda: routed.append('files'))
    monkeypatch.setattr(actions.dialog, 'add_folder', lambda: routed.append('folder'))
    monkeypatch.setattr(actions.dialog, 'add_associated', lambda: routed.append('associated'))
    actions.dialog.add_files_action.trigger()
    actions.dialog.add_folder_action.trigger()
    actions.dialog.add_associated_action.trigger()
    assert routed == ['files', 'folder', 'associated']


def test_geometry_audit_summary_and_problem_queue_filter(viewer, app, tmp_path):
    initial = setup_batch(tmp_path)
    viewer.controller.batch.attach(initial.batch.store)
    from test_batch_geometry import _capture_case, _unresolved
    exact = _capture_case(viewer.controller, tmp_path, 0)
    problem = _capture_case(viewer.controller, tmp_path, 1, _unresolved)
    unknown = _capture_case(viewer.controller, tmp_path, 2)
    actions = viewer.batch_actions
    actions.show()
    for row in (0, 1):
        actions.dialog.table.topLevelItem(row).setCheckState(0, Qt.CheckState.Checked)
    actions.dialog.audit_geometry()
    app.processEvents()
    assert 'Geometry review required' in actions.dialog.geometry_summary.text()
    assert actions.dialog.selected_ids() == (problem.case_id,)
    actions.dialog.geometry_problems_only.setChecked(True)
    app.processEvents()
    assert actions.dialog.table.isRowHidden(0)
    assert not actions.dialog.table.isRowHidden(1)
    assert not actions.dialog.table.isRowHidden(2)


def test_unsaved_segmentation_is_visible_and_saved_before_next(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args:
        QMessageBox.StandardButton.Discard if args[1] == 'Start Batch Review'
        else QMessageBox.StandardButton.Save)
    assert actions.start(cases[0].case_id)
    stroke(viewer.controller, [(1., 1.)])
    app.processEvents()
    expected = viewer.controller.segmentation.maps()[0].values.copy()
    assert np.any(expected)
    assert actions.save_state.text() == 'Unsaved changes'
    assert actions.move(1)
    assert actions.move(-1)
    np.testing.assert_array_equal(viewer.controller.segmentation.maps()[0].values, expected)
    assert actions.save_state.text() == 'Saved'
    assert actions.end()


def test_batch_navigation_uses_review_only_right_palette_and_preserves_maximized_window(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    actions.refresh()
    navigator = actions.case_navigator
    palette = viewer.tool_palettes
    assert palette.buttons['batch'].isHidden()
    assert palette.pages['batch'].widget() is actions.review_palette
    assert actions.case_navigator.parent() is actions.review_palette
    assert actions.previous.parent() is actions.review_palette
    assert actions.save_button.parent() is actions.review_palette
    assert actions.case_values_button.parent() is actions.review_palette
    assert navigator.list.count() == 3
    assert 'Saved' in navigator.list.item(0).text()
    viewer.showMaximized()
    app.processEvents()
    assert viewer.isMaximized()
    assert not palette.buttons['batch'].isVisible()
    assert actions.start(cases[0].case_id)
    app.processEvents()
    assert palette.buttons['batch'].isVisible()
    assert palette.current_key() == 'batch'
    assert navigator.isVisible()
    assert viewer.project_presentation().palette != 'batch'
    assert 'batch' not in viewer.project_presentation().palette_scrolls
    palette.select('segment')
    assert palette.current_key() == 'segment'
    assert actions.batch.active_case_id == cases[0].case_id
    assert palette.buttons['batch'].isVisible()
    palette.select('batch')
    navigator.list.itemActivated.emit(navigator.list.item(1))
    app.processEvents()
    assert actions.batch.active_case_id == cases[1].case_id
    assert palette.current_key() == 'batch'
    assert viewer.isMaximized()
    assert '▶' in navigator.list.currentItem().text()
    assert actions.end()
    assert actions.dialog.isVisible()
    assert palette.buttons['batch'].isHidden()
    assert palette.current_key() == 'segment'


def test_finalize_button_saves_active_edits_and_binds_checkpoint(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(Form, 'exec', lambda dialog: QDialog.DialogCode.Accepted)
    assert actions.start(cases[0].case_id)
    stroke(viewer.controller, [(1., 1.)])
    app.processEvents()
    assert actions.save_state.text() == 'Unsaved changes'
    assert actions.finalize()
    finalized = actions.batch.store.catalogue.case(cases[0].case_id)
    assert finalized.status == 'Ready'
    assert finalized.reviews[-1].checkpoint_file_id == finalized.current.file_id
    assert actions.save_state.text() == 'Saved'
    assert not actions.finalize_button.isEnabled()
    assert actions.end()


def test_add_items_dialog_adds_reviewed_mask_without_replacing_viewer(viewer, tmp_path, monkeypatch):
    from piriview.ui.batch_items import BatchItemsDialog
    from piriview.ui.import_dialog import ImportPreviewDialog
    initial = setup_batch(tmp_path, labels=())
    viewer.controller.batch.attach(initial.batch.store)
    actions = viewer.batch_actions
    actions.show()
    image = write_nifti(tmp_path / 'Pair-1_CT.nii')
    mask = write_nifti(tmp_path / 'Pair-1_mask.nii', np.ones((3, 4, 5), dtype=np.uint8))
    stamp = viewer.controller.project_stamp()

    def review(dialog):
        assert dialog.sources.rowCount() == 2
        candidates = dialog.session.imports.scan.candidates
        image = next(c for c in candidates if '_CT' in c.name)
        mask = next(c for c in candidates if '_mask' in c.name)
        dialog.session.set_role(mask.key, ImportRole.SEGMENTATION)
        dialog.session.set_reference(mask.key, image.key)
        proposal, = dialog.session.proposals()
        dialog.session.names[proposal.key] = 'Imported pair'
        dialog.refresh()
        assert dialog.tree.topLevelItem(0).childCount() == 2
        assert dialog.tree.topLevelItem(0).text(3) == 'Error'
        dialog.preview()
        assert dialog.tree.topLevelItem(0).text(3) == 'Ready'
        dialog.add_ready()
        assert not dialog.session.proposals()
        return QDialog.DialogCode.Rejected  # Close does not undo independently added items.

    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *args: ([str(image), str(mask)], ''))
    monkeypatch.setattr(ImportPreviewDialog, 'exec', lambda _: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(BatchItemsDialog, 'exec', review)
    actions.dialog.add_associated()
    assert viewer.controller.project_stamp() == stamp
    case, = actions.batch.store.catalogue.cases
    assert case.name == 'Imported pair' and case.status == 'Saved'
    assert actions.start(case.case_id)
    assert any(mask.source_path for mask in viewer.controller.segmentation.maps())
    assert actions.end()


def test_add_items_ready_image_needs_no_mandatory_preview(viewer, tmp_path, monkeypatch):
    from piriview.ui.batch_items import BatchItemsDialog
    initial = setup_batch(tmp_path, labels=())
    viewer.controller.batch.attach(initial.batch.store)
    actions = viewer.batch_actions
    actions.show()
    image = write_nifti(tmp_path / 'Image-only.nii')

    def review(dialog):
        proposal, = dialog.session.proposals()
        assert proposal.status == 'Ready'
        dialog.session.names[proposal.key] = 'Image only'
        dialog.add_ready()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *args: ([str(image)], ''))
    monkeypatch.setattr(BatchItemsDialog, 'exec', review)
    actions.dialog.add_files()
    case, = actions.batch.store.catalogue.cases
    assert case.name == 'Image only'
    assert actions.start(case.case_id)
    assert len(viewer.controller.series_catalog()) == 1
    assert viewer.navigation.state(0).assigned
    assert actions.end()


@pytest.mark.parametrize('cancel_second', (False, True))
def test_multiple_pairs_preview_one_at_a_time_and_commit_ready_only(viewer, tmp_path, monkeypatch, cancel_second):
    from piriview.ui.batch_items import BatchItemsDialog
    from piriview.ui.import_dialog import ImportPreviewDialog
    initial = setup_batch(tmp_path, labels=())
    viewer.controller.batch.attach(initial.batch.store)
    actions = viewer.batch_actions
    actions.show()
    paths = []
    for number in (1, 2):
        paths.extend((write_nifti(tmp_path / f'Pair{number}_image.nii',
                                  np.arange(60, dtype=np.int16).reshape(3, 4, 5) + number),
                      write_nifti(tmp_path / f'Pair{number}_mask.nii',
                                  np.full((3, 4, 5), number, dtype=np.uint8))))
    previews = []
    def preview(dialog):
        assert len(dialog.session.sources) == 1
        previews.append(dialog.windowTitle())
        return QDialog.DialogCode.Rejected if cancel_second and len(previews) == 2 else QDialog.DialogCode.Accepted
    def review(dialog):
        candidates = dialog.session.imports.scan.candidates
        for mask in candidates:
            if '_mask' in mask.name:
                image = next(c for c in candidates if c.name == f'Pair{mask.name[4]}_image.nii')
                dialog.session.set_role(mask.key, ImportRole.SEGMENTATION)
                dialog.session.set_reference(mask.key, image.key)
        dialog.refresh()
        for index in range(2):
            dialog.tree.setCurrentItem(dialog.tree.topLevelItem(index))
            dialog.preview()
        dialog.add_ready()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QFileDialog, 'getOpenFileNames', lambda *args: ([str(p) for p in paths], ''))
    monkeypatch.setattr(ImportPreviewDialog, 'exec', preview)
    monkeypatch.setattr(BatchItemsDialog, 'exec', review)
    actions.dialog.add_files()
    assert len(previews) == 2
    assert len(actions.batch.store.catalogue.cases) == (1 if cancel_second else 2)


def test_closing_batch_workspace_hides_manager_without_ending_session(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[1].case_id)
    viewer.controller.set_slice(0, 2)
    actions.show()
    event = QCloseEvent()
    actions.dialog.closeEvent(event)
    app.processEvents()
    assert event.isAccepted()
    assert actions.batch.active
    assert actions.batch.store is not None
    assert viewer.controller.series_catalog()
    assert not actions.dialog.isVisible()
    assert actions.close_session()
    assert actions.batch.store is None


def test_explicit_close_session_is_blocked_when_checkpoint_save_fails(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: None)
    assert actions.start(cases[0].case_id)
    stroke(viewer.controller, [(1., 1.)])
    app.processEvents()
    monkeypatch.setattr(actions.batch, 'save', lambda *args, **kwargs: (_ for _ in ()).throw(OSError('disk full')))
    choices = iter((QMessageBox.StandardButton.Save, QMessageBox.StandardButton.Cancel))
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: next(choices))
    assert not actions.close_session()
    assert actions.batch.active_case_id == cases[0].case_id
    assert actions.batch.store is not None
    assert viewer.controller.series_catalog()
    actions.batch.end()


def test_close_session_restores_prior_viewer_workspace(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    prior_ids = tuple(item.dataset_id for item in viewer.controller.series_catalog())
    prior_navigation = viewer.navigation.workspace_snapshot()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    assert tuple(item.dataset_id for item in viewer.controller.series_catalog()) != prior_ids
    assert actions.close_session()
    assert actions.batch.store is None
    assert tuple(item.dataset_id for item in viewer.controller.series_catalog()) == prior_ids
    assert viewer.navigation.workspace_snapshot() == prior_navigation


def test_dirty_navigation_cancel_discard_and_last_case_returns_to_manager(viewer, app, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    stroke(viewer.controller, [(1., 1.)]); app.processEvents()
    edited = viewer.controller.segmentation.maps()[0].values.copy()
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Cancel)
    assert not actions.move(1)
    np.testing.assert_array_equal(viewer.controller.segmentation.maps()[0].values, edited)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert actions.move(1)
    assert actions.move(-1)
    assert not np.any(viewer.controller.segmentation.maps()[0].values)
    assert actions.start(cases[-1].case_id)
    assert actions.next.text() == 'Return to Batch Workspace'
    assert actions.move(1)
    assert not actions.batch.active and actions.batch.store is not None
    assert actions.dialog.isVisible()


def test_review_order_is_draft_until_saved_and_sort_does_not_change_it(viewer, tmp_path):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    actions.show()
    saved = tuple(case.case_id for case in actions.batch.store.catalogue.cases)
    actions.dialog.table.setCurrentItem(actions.dialog.table.topLevelItem(0))
    actions.dialog.reorder(1)
    assert tuple(case.case_id for case in actions.batch.store.catalogue.cases) == saved
    assert actions.dialog._draft_order[:2] == (saved[1], saved[0])
    actions.dialog.table.sortItems(4, Qt.SortOrder.DescendingOrder)
    assert tuple(case.case_id for case in actions.batch.store.catalogue.cases) == saved
    actions.dialog.save_order()
    assert tuple(case.case_id for case in actions.batch.store.catalogue.cases)[:2] == (saved[1], saved[0])


@pytest.mark.parametrize('state', ('ready', 'finalized'))
def test_administrator_can_return_approved_case_to_saved_from_review(viewer, tmp_path, monkeypatch, state):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    actions.batch.store.review_case(cases[0].case_id, 'ready', viewer.controller.current_user)
    if state == 'finalized':
        actions.batch.store.review_case(cases[0].case_id, 'finalized', viewer.controller.current_user)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(Form, 'exec', lambda dialog: QDialog.DialogCode.Accepted)
    assert actions.start(cases[0].case_id)
    before = actions.batch.store.catalogue.case(cases[0].case_id)
    assert actions.return_saved_button.isVisible() and actions.return_saved_button.isEnabled()
    assert not actions.finalize_button.isVisible()
    assert actions.return_saved()
    after = actions.batch.store.catalogue.case(cases[0].case_id)
    assert after.status == 'Saved'
    assert after.current == before.current
    assert after.checkpoints == before.checkpoints
    assert len(after.reviews) == len(before.reviews) + 1


def test_dataset_snapshot_ui_does_not_require_per_case_completeness(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    actions.batch.store.review_cases(tuple(case.case_id for case in cases[:2]), 'ready',
                                      viewer.controller.current_user)
    actions.show()
    for row in range(2):
        actions.dialog.table.topLevelItem(row).setCheckState(0, Qt.CheckState.Checked)
    assert actions.dialog.snapshot_button.isEnabled()
    destination = tmp_path / 'ui-snapshot.piridataset.json'

    def accept_snapshot(dialog):
        assert dialog.table.horizontalHeaderItem(2).text() == 'Target role'
        assert not hasattr(dialog, 'completeness')
        dialog.confirmed.setChecked(True)
        dialog._values = dialog.values()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(DatasetSnapshotDialog, 'exec', accept_snapshot)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(destination), ''))
    actions.dialog.snapshot()
    assert destination.is_file()


def test_dataset_ui_creates_draft_then_publishes_without_external_snapshot(viewer, tmp_path, monkeypatch):
    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    actions.batch.store.review_cases(tuple(case.case_id for case in cases[:2]), 'ready',
                                      viewer.controller.current_user)
    actions.show()
    for row in range(2):
        actions.dialog.table.topLevelItem(row).setCheckState(0, Qt.CheckState.Checked)
    assert actions.dialog.portable_button.isEnabled()
    destination = tmp_path / 'ui-portable.piridataset'

    def accept_snapshot(dialog):
        dialog.confirmed.setChecked(True)
        dialog._values = dialog.values()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(DatasetSnapshotDialog, 'exec', accept_snapshot)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(destination), ''))
    from piriview.ui.batch_datasets import DatasetVersionsDialog
    def publish(dialog):
        assert dialog.dataset.draft() and not dialog.dataset.read()['versions']
        dialog.perform('publish')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(DatasetVersionsDialog, 'exec', publish)
    actions.dialog.create_portable()
    assert (destination / 'manifest.json').is_file()
    assert (destination / 'versions/v001/dataset.piridataset.json').is_file()
    assert not (destination / 'draft.json').exists()
