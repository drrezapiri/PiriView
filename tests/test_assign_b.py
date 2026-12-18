"""ASSIGN-B handout transport, recipient binding and revision-safe work."""
from dataclasses import replace
import json
from pathlib import Path
from uuid import uuid4
import zipfile

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import Qt

from piriview.batch.assignment_handout import (MissingSegmentations,
    export_handout, inspect_handout, open_handout)
from piriview.batch.models import Member
from piriview.core.provenance import UserIdentity
from piriview.project.sources import SourceResolver
from piriview.ui.assignment_workspace import AssignmentWorkspaceDialog
from piriview.ui.main_window import MainWindow
from test_batch import setup_batch, register, activate, checkpoint
from test_segment_editing import stroke
from test_batch_d_structure import fused_case
from test_fusion import fusion_pair


def account(name):
    return UserIdentity(str(uuid4()), name)


def assigned(tmp_path, count=2):
    c = setup_batch(tmp_path)
    cases = [register(c, tmp_path, i) for i in range(count)]
    reviewer = account('Reviewer')
    store = c.batch.store
    store.update_members((Member(reviewer, ('reviewer',)),))
    store.allocate_cases((cases[0].case_id,), (('account', reviewer.user_id),))
    return store, cases, reviewer


def test_full_handout_recipient_and_self_contained_sources(tmp_path):
    store, cases, reviewer = assigned(tmp_path)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'First.piriassignment',
                             {'Manual segments': 'editable'})
    assert handout.manifest['case_ids'] == [cases[0].case_id]
    assert {f['kind'] for f in handout.manifest['files']} == {'case', 'source'}
    with zipfile.ZipFile(handout.path) as archive:
        assert not any(word in ' '.join(archive.namelist()).lower()
                       for word in ('token', 'password', 'secret', 'otp'))
    with pytest.raises(ValueError, match='another account'):
        open_handout(handout.path, account('Wrong'))
    (tmp_path / 'case-0.nii').rename(tmp_path / 'case-0.hidden')
    workspace = open_handout(handout.path, reviewer)
    document, resolver = workspace.case_document(cases[0].case_id)
    assert not resolver.unresolved()
    assert len(document.masks) == 1 and document.masks[0].created_by.user_id == reviewer.user_id
    assert len(workspace.case_ids) == 1 and cases[1].case_id not in workspace.case_ids


def test_pending_requires_verified_email_then_same_uuid_offline(tmp_path):
    store, cases, _ = assigned(tmp_path, 1)
    pending = store.add_pending_recipient('Pat', 'pat@example.org')
    store.allocate_cases((cases[0].case_id,), (('pending', pending.invitation_id),))
    handout = export_handout(store, ('pending', pending.invitation_id),
                             tmp_path / 'Pending.piriassignment', {})
    pat = account('Pat')
    with pytest.raises(ValueError, match='online'):
        open_handout(handout.path, pat)
    with pytest.raises(ValueError, match='does not match'):
        open_handout(handout.path, pat, verify_pending=lambda: (pat, 'other@example.org'))
    workspace = open_handout(handout.path, pat,
                             verify_pending=lambda: (pat, 'PAT@example.org'))
    assert open_handout(handout.path, pat).root == workspace.root
    with pytest.raises(ValueError, match='another account'):
        open_handout(handout.path, account('Different'), workspace_path=workspace.root)


def test_missing_supplied_segmentation_is_explicit_preflight(tmp_path):
    store, cases, reviewer = assigned(tmp_path)
    # Only one case has the selected name, exercising per-case mapping.
    source = store.case_path(cases[1].case_id)
    # The importer names blank target masks identically, so use a missing name.
    destination = tmp_path / 'Missing.piriassignment'
    with pytest.raises(MissingSegmentations) as found:
        export_handout(store, ('account', reviewer.user_id), destination,
                       {'Absent mask': 'reference'})
    assert found.value.by_segmentation == {'Absent mask': ('Case 0',)}
    assert not destination.exists()
    handout = export_handout(store, ('account', reviewer.user_id), destination,
                             {'Absent mask': 'reference'}, missing_choice='proceed')
    assert handout.manifest['cases'][0]['missing'] == ['Absent mask']


def test_revision_update_preserves_work_and_requires_removal_choice(tmp_path):
    store, cases, reviewer = assigned(tmp_path)
    first = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'R1.piriassignment',
                           {'Manual segments': 'editable'})
    workspace = open_handout(first.path, reviewer)
    document, _ = workspace.case_document(cases[0].case_id)
    workspace.save_case(cases[0].case_id, document, new_comments=('Reviewer note',))
    store.allocate_cases((cases[1].case_id,), (('account', reviewer.user_id),))
    second = export_handout(store, ('account', reviewer.user_id),
                            tmp_path / 'R2.piriassignment',
                            {'Manual segments': 'editable'})
    assert second.manifest['handout_revision'] == 2
    updated = open_handout(second.path, reviewer, workspace_path=workspace.root)
    assert len(updated.case_ids) == 2
    assert updated.index['work'][cases[0].case_id]['comments'][0]['body'] == 'Reviewer note'
    store.allocate_cases((cases[0].case_id,), (('account', reviewer.user_id),), mode='remove')
    third = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'R3.piriassignment', {})
    with pytest.raises(ValueError, match='confirm removal'):
        open_handout(third.path, reviewer, workspace_path=workspace.root)
    assert open_handout(second.path, reviewer, workspace_path=workspace.root).revision == 2
    final = open_handout(third.path, reviewer, workspace_path=workspace.root,
                         choices={cases[0].case_id: 'remove'})
    assert final.case_ids == (cases[1].case_id,) and not final.index['work']


def test_new_filename_reopens_same_assignment_workspace(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    (tmp_path / 'Downloads').mkdir()
    (tmp_path / 'Updates').mkdir()
    first = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'Downloads' / 'Initial.piriassignment', {})
    base = tmp_path / 'ReviewerWorkspaces'
    workspace = open_handout(first.path, reviewer, workspace_base=base)
    document, _ = workspace.case_document(cases[0].case_id)
    workspace.save_case(cases[0].case_id, document, new_comments=('Keep this',))
    second = export_handout(store, ('account', reviewer.user_id),
                            tmp_path / 'Updates' / 'Revised.piriassignment', {})
    reopened = open_handout(second.path, reviewer, workspace_base=base)
    assert reopened.root == workspace.root
    assert reopened.revision == 2
    assert reopened.index['work'][cases[0].case_id]['comments'][0]['body'] == 'Keep this'
    assert len(list(base.rglob('index.json'))) == 1


def test_corrupt_archive_and_unexpected_member_never_publish_workspace(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'R1.piriassignment', {})
    bad = tmp_path / 'Bad.piriassignment'
    with zipfile.ZipFile(handout.path) as original, zipfile.ZipFile(bad, 'w') as output:
        for name in original.namelist():
            raw = original.read(name)
            if name.startswith('sources/'):
                raw += b'changed'
            output.writestr(name, raw)
    with pytest.raises(ValueError, match='size mismatch'):
        open_handout(bad, reviewer)
    assert not (tmp_path / '.piriassignments').exists()
    traversal = tmp_path / 'Traversal.piriassignment'
    with zipfile.ZipFile(handout.path) as original, zipfile.ZipFile(traversal, 'w') as output:
        for name in original.namelist():
            output.writestr(name, original.read(name))
        output.writestr('../outside', b'bad')
    with pytest.raises(ValueError, match='unsafe path'):
        inspect_handout(traversal)


def test_reference_stays_read_only_and_reviewer_added_mask_has_origin(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Reference.piriassignment',
                             {'Manual segments': 'reference'})
    workspace = open_handout(handout.path, reviewer)
    document, _ = workspace.case_document(cases[0].case_id)
    original = document.masks[0]
    assert all(label.locked for label in original.labels)
    changed = original.values.copy(); changed[0, 0, 0] = 1
    with pytest.raises(ValueError, match='Reference-only'):
        workspace.save_case(cases[0].case_id,
                            replace(document, masks=(replace(original, values=changed),)))
    reviewer_mask = replace(original, segmentation_id='seg:' + uuid4().hex,
                            name='My new segmentation', created_by=original.created_by)
    workspace.save_case(cases[0].case_id,
                        replace(document, masks=(original, reviewer_mask)),
                        new_comments=('My comment',))
    reopened = open_handout(handout.path, reviewer)
    restored, _ = reopened.case_document(cases[0].case_id)
    assert len(restored.masks) == 2
    assert reopened.index['work'][cases[0].case_id]['provenance'][
        reviewer_mask.segmentation_id]['kind'] == 'reviewer_added'
    assert reopened.index['work'][cases[0].case_id]['comments'][0]['body'] == 'My comment'


def test_reference_lock_cannot_be_toggled_or_edited_in_assignment_viewer(tmp_path):
    QApplication.instance() or QApplication([])
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    stroke(c, [(1., 1.)])
    checkpoint(c)
    c.batch.end()
    store = c.batch.store
    reviewer = account('Reviewer')
    store.update_members((Member(reviewer, ('reviewer',)),))
    store.allocate_cases((case.case_id,), (('account', reviewer.user_id),))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Locked.piriassignment',
                             {'Manual segments': 'reference'})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    try:
        window.show()
        dialog.open_case()
        QApplication.processEvents()
        mask = window.controller.segmentation.maps()[0]
        assert mask.labels, [(m.name, len(m.labels)) for m in window.controller.segmentation.maps()]
        window.controller.assign_series_to_cell(window.controller.series_catalog()[0].dataset_id, cell_id=0)
        QApplication.processEvents()
        assert window.controller.segmentation.is_read_only_mask(mask.segmentation_id)
        item = window.segment_controls.tree.topLevelItem(0).child(0)
        assert item.flags() & Qt.ItemFlag.ItemIsUserCheckable
        item.setCheckState(0, Qt.CheckState.Unchecked)
        assert item.checkState(0) == Qt.CheckState.Unchecked
        assert window.controller.segmentation.get(mask.segmentation_id).labels[0].visible
        item.setCheckState(0, Qt.CheckState.Checked)
        assert not window.segment_controls.new_label_button.isEnabled()
        item.setCheckState(1, Qt.CheckState.Unchecked)
        assert item.checkState(1) == Qt.CheckState.Checked
        with pytest.raises(ValueError, match='Reference-only'):
            window.controller.segmentation.update_label((mask.segmentation_id, mask.labels[0].value),
                                                         locked=False)
        with pytest.raises(ValueError, match='Reference-only'):
            window.controller.segmentation.create_segment(mask.target_dataset_id,
                mask.values.shape, mask.affine, 'Added inside reference', map_id=mask.segmentation_id)
        assert window.controller.segmentation.get(mask.segmentation_id).labels[0].locked
        assert dialog.save()
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def test_reviewer_ui_uses_existing_viewer_and_saves_case(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'UI.piriassignment',
                             {'Manual segments': 'editable'})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    try:
        dialog.open_case()
        assert dialog.case_id == cases[0].case_id
        assert window.controller.series_catalog()
        assert 'Draw on original images' in dialog.context.text()
        dialog.new_comments.append('Reviewer note')
        assert dialog.save()
        assert workspace.index['work'][cases[0].case_id]['comments'][0]['body'] == 'Reviewer note'
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def test_file_menu_opens_assignment_workspace_for_correct_account(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Open.piriassignment', {})
    from PySide6.QtWidgets import QFileDialog
    monkeypatch.setattr(QFileDialog, 'getOpenFileName',
                        lambda *args, **kwargs: (str(handout.path), ''))
    window = MainWindow(user=reviewer)
    try:
        window._open_assignment_handout()
        assert window.assignment_dialog.workspace.case_ids == (cases[0].case_id,)
        assert window.assignment_dialog.window is window
        assert window.assignment_dialog.isVisible()
        window.assignment_dialog.open_case()
        assert window.controller.series_catalog()
        window.assignment_dialog.close()
        assert not window.controller.series_catalog()
    finally:
        window.close()


def test_assignment_ready_is_local_durable_and_update_resets_changed_case(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    first = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'Ready-1.piriassignment', {})
    workspace = open_handout(first.path, reviewer)
    cid = cases[0].case_id
    assert workspace.case_state(cid) == 'saved' and workspace.ready_case_ids() == ()
    with pytest.raises(ValueError, match='Save reviewer work'):
        workspace.mark_ready(cid)
    doc, _ = workspace.case_document(cid)
    workspace.save_case(cid, doc)
    workspace.mark_ready(cid)
    assert workspace.ready_case_ids() == (cid,)
    assert open_handout(first.path, reviewer).case_state(cid) == 'ready'
    workspace.save_case(cid, doc, new_comments=('More work',))
    assert workspace.ready_case_ids() == ()
    workspace.mark_ready(cid)
    second = export_handout(store, ('account', reviewer.user_id),
                            tmp_path / 'Ready-2.piriassignment', {})
    unchanged = open_handout(second.path, reviewer, workspace_path=workspace.root)
    assert unchanged.ready_case_ids() == (cid,)
    store.update_definition(replace(store.catalogue.definition, instructions='Changed task'))
    third = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'Ready-3.piriassignment', {})
    changed = open_handout(third.path, reviewer, workspace_path=workspace.root)
    assert changed.case_state(cid) == 'saved' and changed.ready_case_ids() == ()


def test_new_empty_segmentation_and_label_survive_assignment_save(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Blank.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    try:
        dialog.open_case()
        window.controller.assign_series_to_cell(window.controller.series_catalog()[0].dataset_id, cell_id=0)
        identity = window.controller.segment_tools.new_segmentation(0, 'Independent')
        blank = window.controller.segmentation.get(identity)
        assert blank.labels == () and blank.target_dataset_id == window.controller.series_catalog()[0].dataset_id
        tree_case = dialog.cases.topLevelItem(0)
        assert tree_case.text(1) == 'Unsaved'
        assert [(tree_case.child(i).text(0), tree_case.child(i).text(1))
                for i in range(tree_case.childCount())] == [('Independent', 'Reviewer-created')]
        assert dialog.save()
        assert dialog.cases.topLevelItem(0).text(1) == 'Saved'
        document, _ = workspace.case_document(cases[0].case_id)
        assert next(m for m in document.masks if m.segmentation_id == identity).labels == ()
        window.controller.segment_tools.new(0, 'Target', identity)
        assert dialog.save()
        restored, _ = open_handout(handout.path, reviewer).case_document(cases[0].case_id)
        added = next(m for m in restored.masks if m.segmentation_id == identity)
        assert [label.name for label in added.labels] == ['Target']
        assert dialog.cases.topLevelItem(0).child(0).child(0).text(0) == 'Target'
        assert workspace.index['work'][cases[0].case_id]['provenance'][identity]['kind'] == 'reviewer_added'
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def test_file_save_routes_to_assignment_and_edit_downgrades_ready(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Save-route.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    try:
        dialog.open_case()
        source = workspace.root / 'revision-1' / 'cases' / (cases[0].case_id + '.piriview')
        before = source.read_bytes()
        dialog.new_comments.append('Save through File')
        assert window.project_actions.save()
        assert source.read_bytes() == before
        assert dialog.mark_ready() and workspace.ready_case_ids() == (cases[0].case_id,)
        dialog.save = lambda: False
        assert not dialog.mark_ready()
        assert workspace.ready_case_ids() == (cases[0].case_id,)
        window.controller.assign_series_to_cell(window.controller.series_catalog()[0].dataset_id, cell_id=0)
        window.controller.segment_tools.new_segmentation(0, 'Later edit')
        assert workspace.case_state(cases[0].case_id) == 'saved'
        assert workspace.ready_case_ids() == ()
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def test_case_switch_cancel_and_save_use_one_dirty_owner(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 2)
    store.allocate_cases((cases[1].case_id,), (('account', reviewer.user_id),))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Switch.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    try:
        assert dialog.cases.topLevelItemCount() == 2
        dialog.open_case()
        first_id = dialog.case_id
        dialog.new_comments.append('Keep this')
        dialog.cases.selectRow(1)
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Cancel)
        dialog.open_case()
        assert dialog.case_id == first_id and dialog.new_comments == ['Keep this']
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Save)
        dialog.open_case()
        assert dialog.case_id != first_id
        assert workspace.index['work'][first_id]['comments'][0]['body'] == 'Keep this'
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def test_legacy_local_index_migrates_to_saved_without_changing_handout(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Old-index.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    path = workspace.root / 'index.json'
    old = dict(workspace.index)
    old['schema_version'] = 1
    old.pop('states')
    old.pop('returns')
    path.write_text(json.dumps(old))
    migrated = open_handout(handout.path, reviewer)
    assert migrated.case_state(cases[0].case_id) == 'saved'
    assert migrated.index['schema_version'] == 3
    document, _ = migrated.case_document(cases[0].case_id)
    migrated.save_case(cases[0].case_id, document)
    assert json.loads(path.read_text())['schema_version'] == 3
    assert inspect_handout(handout.path).manifest['schema_version'] == 1


@pytest.mark.parametrize('role', ('editable', 'reference'))
def test_updated_supplied_segmentation_preserves_work_or_refreshes_reference(tmp_path, role):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    store = c.batch.store
    reviewer = account('Reviewer')
    store.update_members((Member(reviewer, ('reviewer',)),))
    store.allocate_cases((case.case_id,), (('account', reviewer.user_id),))
    first = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'Before.piriassignment', {'Manual segments': role})
    work = open_handout(first.path, reviewer)
    old_doc, _ = work.case_document(case.case_id)
    work.save_case(case.case_id, old_doc, new_comments=('Preserve this',))
    activate(c, case)
    stroke(c, [(1., 1.)])
    checkpoint(c)
    c.batch.end()
    second = export_handout(store, ('account', reviewer.user_id),
                            tmp_path / 'After.piriassignment', {'Manual segments': role})
    updated = open_handout(second.path, reviewer, workspace_path=work.root)
    new_doc, _ = updated.case_document(case.case_id)
    assert updated.index['work'][case.case_id]['comments'][0]['body'] == 'Preserve this'
    if role == 'reference':
        assert np.any(new_doc.masks[0].values)
        assert new_doc.masks[0].segmentation_id == old_doc.masks[0].segmentation_id
    else:
        assert not np.any(new_doc.masks[0].values)
        assert new_doc.masks[0].segmentation_id == old_doc.masks[0].segmentation_id
        origin = updated.index['work'][case.case_id]['provenance'][new_doc.masks[0].segmentation_id]
        assert origin['handout_revision'] == 1
        alternate = open_handout(first.path, reviewer,
                                 workspace_path=tmp_path / 'ReplaceStart.work')
        old_again, _ = alternate.case_document(case.case_id)
        alternate.save_case(case.case_id, old_again, new_comments=('Keep comment',))
        replaced = open_handout(second.path, reviewer, workspace_path=alternate.root,
                                choices={case.case_id: 'replace_start'})
        fresh, _ = replaced.case_document(case.case_id)
        assert np.any(fresh.masks[0].values)
        assert replaced.index['work'][case.case_id]['comments'][0]['body'] == 'Keep comment'


def test_replace_start_preserves_separately_created_reviewer_mask(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    case_id = cases[0].case_id
    first = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'Editable.piriassignment',
                           {'Manual segments': 'editable'})
    workspace = open_handout(first.path, reviewer)
    document, _ = workspace.case_document(case_id)
    copied = document.masks[0]
    values = copied.values.copy(); values[0, 0, 0] = 1
    edited = replace(copied, values=values)
    new_mask = replace(copied, segmentation_id='seg:' + uuid4().hex,
                       name='Reviewer new mask')
    workspace.save_case(case_id, replace(document, masks=(edited, new_mask)),
                        new_comments=('Keep reviewer comment',))
    second = export_handout(store, ('account', reviewer.user_id),
                            tmp_path / 'Reference.piriassignment',
                            {'Manual segments': 'reference'})
    updated = open_handout(second.path, reviewer, workspace_path=workspace.root,
                           choices={case_id: 'replace_start'})
    reopened, _ = updated.case_document(case_id)
    assert new_mask.segmentation_id in {m.segmentation_id for m in reopened.masks}
    assert updated.index['work'][case_id]['comments'][0]['body'] == 'Keep reviewer comment'


def test_changed_source_image_blocks_reuse_until_explicit_delete(fusion_pair, tmp_path):
    c, ids, _ = fusion_pair
    original, fused = fused_case(c, ids, tmp_path)
    store = c.batch.store
    reviewer = account('Reviewer')
    store.update_members((Member(reviewer, ('reviewer',)),))
    store.allocate_cases((fused.case_id,), (('account', reviewer.user_id),))
    store.restore_checkpoint(fused.case_id, original.current.file_id, user=c.current_user)
    first = export_handout(store, ('account', reviewer.user_id),
                           tmp_path / 'BeforeImage.piriassignment', {})
    workspace = open_handout(first.path, reviewer)
    document, _ = workspace.case_document(fused.case_id)
    workspace.save_case(fused.case_id, document, new_comments=('My work',))
    store.restore_checkpoint(fused.case_id, fused.current.file_id, user=c.current_user)
    second = export_handout(store, ('account', reviewer.user_id),
                            tmp_path / 'AfterImage.piriassignment', {})
    with pytest.raises(ValueError, match='Source image changed'):
        open_handout(second.path, reviewer, workspace_path=workspace.root)
    assert open_handout(first.path, reviewer, workspace_path=workspace.root).revision == 1
    changed = open_handout(second.path, reviewer, workspace_path=workspace.root,
                           choices={fused.case_id: 'replace_image'})
    assert changed.revision == 2 and fused.case_id not in changed.index['work']
