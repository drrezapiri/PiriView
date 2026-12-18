"""ASSIGN-D manual feedback: dirty presentation, fields, and package access."""
from dataclasses import asdict, replace
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QDialog, QMessageBox

from piriview.batch.assignment_handout import (
    export_handout, open_handout, open_handout_for_admin)
from piriview.batch.assignment_gather import gather_return, review_return
from piriview.batch.assignment_return import prepare_return
from piriview.batch.models import CaseFieldDefinition, Member
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution, UserIdentity
from piriview.ui.assignment_workspace import AssignmentWorkspaceDialog
from piriview.ui.batch_assignments import AssignmentManagementWindow, ReturnedAssignmentDialog
from piriview.ui.batch_workspace import NODE_ROLE
from piriview.ui.main_window import MainWindow
from test_assign_b import assigned


def account(name):
    return UserIdentity(str(uuid4()), name)


def test_admin_can_skip_unassigned_case_then_gather_it_without_reassigning(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 2)
    ids = tuple(case.case_id for case in cases)
    store.allocate_cases(ids, (('account', reviewer.user_id),))
    field = CaseFieldDefinition(uuid4().hex, 'Age', 'scalar', 'years')
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    handout = export_handout(store, ('account', reviewer.user_id),
        tmp_path / 'Unassign-handout.piriassignment', {'Manual segments': 'editable'})
    workspace = open_handout(handout.path, reviewer)
    store.allocate_cases((ids[0],), (('account', reviewer.user_id),), mode='remove')
    for cid in ids:
        document, _ = workspace.case_document(cid)
        workspace.save_case(cid, document, fields=[dict(field_id=field.field_id, value=47,
            recorded_by=asdict(Attribution.capture(reviewer)))], new_comments=('Returned note',))
        workspace.mark_ready(cid)
    returned = prepare_return(workspace, ids, tmp_path / 'Unassigned-return.piriassignment')
    # A field conflict in the skipped case must not block gathering the other one.
    store.set_case_fields(ids[0], {field.field_id: 60}, user=store.user,
        expected_checkpoint=store.catalogue.case(ids[0]).current.file_id)
    review = review_return(store, returned.path)
    assert [case.currently_assigned for case in review.cases] == [False, True]
    before = store.catalogue.case(ids[0])
    assignment = store.catalogue.assignment_for('account', reviewer.user_id)
    digest = store.digest
    gather_return(store, returned.path, case_ids=())
    assert store.digest == digest
    gather_return(store, returned.path, case_ids=(ids[1],))
    assert store.catalogue.case(ids[0]) == before
    assert {receipt.case_id for receipt in store.catalogue.return_receipts} == {ids[1]}
    assert {record.case_id for record in store.catalogue.gathers} == {ids[1]}
    assert store.catalogue.case(ids[1]).comments[-1].body == 'Returned note'
    assert store.catalogue.case(ids[1]).current.fields[0].value == 47
    gather_return(store, returned.path, case_ids=(ids[0],),
        field_choices={(ids[0], field.field_id): 'reviewer'})
    assert len(store.read_case(ids[0])[0].masks) == 2
    assert store.catalogue.case(ids[0]).comments[-1].body == 'Returned note'
    assert store.catalogue.case(ids[0]).current.fields[0].value == 47
    assert store.catalogue.assignment_for('account', reviewer.user_id) == assignment
    assert not store.permits('read', user=reviewer, case_id=ids[0])
    digest = store.digest
    gather_return(store, returned.path, case_ids=(ids[0],))
    assert store.digest == digest  # Re-import is still idempotent.


@pytest.mark.parametrize('skip', (False, True))
def test_return_import_allows_removed_reviewer_and_honours_whole_case_choice(tmp_path, monkeypatch, skip):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    cid = cases[0].case_id
    handout = export_handout(store, ('account', reviewer.user_id),
        tmp_path / 'Former-handout.piriassignment', {'Manual segments': 'editable'})
    workspace = open_handout(handout.path, reviewer)
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document, new_comments=('Former Reviewer note',))
    workspace.mark_ready(cid)
    store.update_members(())
    returned = prepare_return(workspace, (cid,), tmp_path / 'Former-return.piriassignment')
    before = store.path.read_bytes()
    assert not store.permits('read', user=reviewer)
    errors = []

    def review_dialog(dialog):
        assert not dialog.review.reviewer_current
        assert 'Not currently assigned' in dialog.tree.topLevelItem(0).text(1)
        control = dialog.case_controls[cid]
        assert control.currentText() == 'Include case'
        if skip:
            control.setCurrentIndex(control.findData(False))
            assert dialog.selected_cases() == ()
            assert all(not choice.isEnabled() for choice in dialog.mask_controls.values())
            assert dialog.decisions() == ({}, {})
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ReturnedAssignmentDialog, 'exec', review_dialog)
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))
    manager = AssignmentManagementWindow(store)
    try:
        manager.import_return(returned.path)
        assert not errors
        if skip:
            assert store.path.read_bytes() == before
        else:
            assert len(store.catalogue.return_receipts) == 1
            assert store.catalogue.case(cid).comments[-1].body == 'Former Reviewer note'
            assert len(store.read_case(cid)[0].masks) == 2
            reopened = BatchStore.open(store.path, user=store.user)
            assert reopened.catalogue.return_receipts == store.catalogue.return_receipts
        assert store.catalogue.members == ()
        assert store.catalogue.assignment_for('account', reviewer.user_id).case_ids == ()
        assert not store.permits('read', user=reviewer)
    finally:
        manager.close()


def test_unassigned_return_still_requires_source_identity_and_administrator(tmp_path):
    from test_assign_c import _rewrite_package
    from piriview.batch.assignment_handout import _json
    from hashlib import sha256
    import json

    store, cases, reviewer = assigned(tmp_path, 1)
    cid = cases[0].case_id
    handout = export_handout(store, ('account', reviewer.user_id),
        tmp_path / 'Source-handout.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document); workspace.mark_ready(cid)
    returned = prepare_return(workspace, (cid,), tmp_path / 'Source-return.piriassignment')
    store.allocate_cases((cid,), (('account', reviewer.user_id),), mode='remove')
    before = store.path.read_bytes()
    admin = store.user
    store.user = reviewer
    with pytest.raises(ValueError, match='permission denied'):
        gather_return(store, returned.path, case_ids=(cid,))
    store.user = admin
    with pytest.raises(ValueError, match='Select cases'):
        gather_return(store, returned.path, case_ids=(uuid4().hex,))
    for field, value, message in (
            ('reviewer_id', str(uuid4()), 'Reviewer identity'),
            ('source_project_id', uuid4().hex, 'another Batch project')):
        def change(name, raw):
            if name == 'manifest.json':
                data = json.loads(raw); data[field] = value
                data.pop('manifest_sha256')
                data['manifest_sha256'] = sha256(_json(data)).hexdigest()
                return name, _json(data)
            return name, raw

        invalid = tmp_path / (field + '.piriassignment')
        _rewrite_package(returned.path, invalid, change)
        with pytest.raises(ValueError, match=message):
            review_return(store, invalid)
    assert store.path.read_bytes() == before


def test_registration_status_refresh_does_not_accept_or_reassign_invitation(tmp_path):
    app = QApplication.instance() or QApplication([])
    store, cases, _ = assigned(tmp_path, 1)
    pending = store.add_pending_recipient('Future Reviewer', 'future@example.org')
    store.allocate_cases((cases[0].case_id,), (('pending', pending.invitation_id),))
    reviewer = account('Registered Reviewer')
    admin = store.user
    registered, looked_up = {}, []

    def resolve(email):
        looked_up.append(email)
        return registered.get(email)

    before = store.path.read_bytes()
    dialog = AssignmentManagementWindow(store, resolve_account=resolve)
    try:
        row = dialog.recipients.rowCount() - 1
        dialog.recipients.selectRow(row)
        dialog.show()
        app.processEvents()
        assert looked_up == [pending.email]
        assert dialog.recipients.item(row, 1).text() == 'No verified account'
        # Registration and verified email are returned by the existing AUTH-C lookup.
        registered[pending.email] = reviewer
        dialog.accounts_button.click()
        assert dialog.recipients.item(row, 1).text() == 'Verified account'
        assert reviewer.username in dialog.recipients.item(row, 1).toolTip()
        assert dialog.recipients.item(row, 4).text() == 'Awaiting acceptance'
        assert dialog.selected_recipients() == (('pending', pending.invitation_id),)
        assert '(invited)' in dialog.cases.item(0, 1).toolTip()
        assert store.path.read_bytes() == before
        assert not store.permits('read', user=reviewer)
        store.claim_invitation(reviewer, lambda: (reviewer, pending.email))
        store.user = admin
        dialog.refresh_accounts()
        assert all(dialog.recipients.item(r, 4).text() == '—'
                   for r in range(dialog.recipients.rowCount()))
        assert store.catalogue.assignment_for('account', reviewer.user_id) is not None
        assert '(invited)' not in dialog.cases.item(0, 1).toolTip()
    finally:
        dialog.close()


def test_account_lookup_failure_clears_status_without_changing_access(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, _ = assigned(tmp_path, 1)
    pending = store.add_pending_recipient('Future Reviewer', 'future@example.org')
    reviewer = account('Future Reviewer')
    before = store.path.read_bytes()
    dialog = AssignmentManagementWindow(store, resolve_account=lambda email: reviewer)
    try:
        dialog.refresh_accounts()
        row = dialog.recipients.rowCount() - 1
        assert dialog.recipients.item(row, 1).text() == 'Verified account'

        def offline(email):
            raise ValueError('Sign in online')

        dialog.resolve_account = offline
        dialog.refresh_accounts()
        assert dialog.recipients.item(row, 1).text() == 'Account status not checked'
        assert 'unavailable' in dialog.account_notice.text()
        assert store.path.read_bytes() == before
        assert not store.permits('read', user=reviewer)
    finally:
        dialog.close()


def test_no_empty_batch_field_group(tmp_path):
    QApplication.instance() or QApplication([])
    store, cases, _ = assigned(tmp_path, 1)
    window = MainWindow(user=store.user)
    try:
        window.controller.batch.attach(store)
        store = window.controller.batch.store
        window.batch_actions.show()
        root = window.batch_actions.dialog.table.topLevelItem(0)
        assert all(root.child(i).data(0, NODE_ROLE) != 'case_fields'
                   for i in range(root.childCount()))
        field = CaseFieldDefinition(uuid4().hex, 'Age', 'scalar', 'years')
        store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
        window.batch_actions.refresh()
        root = window.batch_actions.dialog.table.topLevelItem(0)
        groups = [root.child(i) for i in range(root.childCount())
                  if root.child(i).data(0, NODE_ROLE) == 'case_fields']
        assert len(groups) == 1 and groups[0].childCount() == 1
        assert groups[0].child(0).text(0) == 'Age: Unset'
    finally:
        window.close()


def test_unsaved_survives_failed_save_then_navigation_saves(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 2)
    store.allocate_cases((cases[1].case_id,), (('account', reviewer.user_id),))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Dirty.piriassignment', {})
    workspace = open_handout(handout.path, reviewer)
    window = MainWindow(user=reviewer)
    dialog = AssignmentWorkspaceDialog(window, workspace)
    window.assignment_dialog = dialog
    try:
        dialog.open_case()
        window.controller.assign_series_to_cell(window.controller.series_catalog()[0].dataset_id, cell_id=0)
        window.controller.segment_tools.new_segmentation(0, 'Reviewer mask')
        cid = dialog.case_id
        assert dialog.case_state(cid) == 'unsaved'
        assert window.assignment_palette.state.text().endswith('Unsaved')
        with monkeypatch.context() as patch:
            patch.setattr(workspace, 'save_case', lambda *a, **k: (_ for _ in ()).throw(OSError('disk full')))
            patch.setattr(QMessageBox, 'warning', lambda *a: None)
            assert not dialog.save()
        assert dialog.case_state(cid) == 'unsaved'
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Save)
        window.assignment_palette.move(1)
        assert dialog.case_id == cases[1].case_id
        assert dialog.case_state(cid) == 'saved'
        restored, _ = workspace.case_document(cid)
        assert any(mask.name == 'Reviewer mask' for mask in restored.masks)
    finally:
        dialog.opened_stamp = window.controller.segmentation.revision
        dialog.close(); window.close()


def test_admin_inspection_uses_current_project_roles_and_never_claims_handout(tmp_path):
    store, cases, reviewer = assigned(tmp_path, 1)
    admin, outsider = account('Other Administrator'), account('Other Reviewer')
    store.update_members((*store.catalogue.members, Member(admin, ('administrator',)),
                          Member(outsider, ('reviewer',))))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Inspect.piriassignment', {'Manual segments': 'editable'})
    workspace = open_handout(handout.path, reviewer)
    before = (workspace.root / 'index.json').read_bytes()
    for user in (store.user, admin):
        inspection = open_handout_for_admin(handout.path, user, store)
        root = inspection.root
        try:
            document, resolver = inspection.case_document(cases[0].case_id)
            assert inspection.read_only and not resolver.unresolved()
            assert inspection.ready_case_ids() == ()
            with pytest.raises(ValueError, match='read-only'):
                inspection.save_case(cases[0].case_id, document)
            assert (workspace.root / 'index.json').read_bytes() == before
        finally:
            inspection.close()
        assert not root.exists()
    for user in (reviewer, outsider, account('Unrelated Administrator')):
        with pytest.raises(ValueError, match='permission denied'):
            open_handout_for_admin(handout.path, user, store)
    with pytest.raises(ValueError, match='another account'):
        open_handout(handout.path, outsider)
    inspection = open_handout_for_admin(handout.path, admin, store)
    try:
        store.update_members((Member(reviewer, ('reviewer',)),))
        with pytest.raises(ValueError, match='permission denied'):
            inspection.case_document(cases[0].case_id)
    finally:
        inspection.close()


@pytest.mark.parametrize('actor', ('owner', 'administrator', 'other_reviewer'))
def test_file_open_handout_as_admin_locks_masks_and_cleans_up(tmp_path, monkeypatch, actor):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    admin, other_reviewer = account('Other Administrator'), account('Other Reviewer')
    store.update_members((*store.catalogue.members, Member(admin, ('administrator',)),
                          Member(other_reviewer, ('reviewer',))))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Inspect-ui.piriassignment', {'Manual segments': 'editable'})
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **k: (str(handout.path), ''))
    errors = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))
    window = MainWindow(user={'owner': store.user, 'administrator': admin,
                              'other_reviewer': other_reviewer}[actor])
    try:
        window.controller.batch.attach(store)
        window._open_assignment_handout()
        if actor == 'other_reviewer':
            assert errors and window.assignment_dialog is None
            return
        assert not errors
        dialog = window.assignment_dialog
        assert dialog.workspace.read_only
        root = dialog.workspace.root
        dialog.open_case()
        assert window.controller.series_catalog()
        assert all(window.controller.segmentation.is_read_only_mask(mask.segmentation_id)
                   for mask in window.controller.segmentation.maps())
        assert not window.assignment_palette.save_button.isEnabled()
        assert not window.assignment_palette.prepare_button.isEnabled()
        dialog.close()
        assert not root.exists() and window.segment_controls.isEnabled()
    finally:
        window.close()


def test_admin_inspection_rejects_other_project_and_does_not_claim_pending(tmp_path):
    store, cases, _ = assigned(tmp_path, 1)
    pending = store.add_pending_recipient('Pending Reviewer', 'pending@example.org')
    store.allocate_cases((cases[0].case_id,), (('pending', pending.invitation_id),))
    handout = export_handout(store, ('pending', pending.invitation_id),
                             tmp_path / 'Pending-inspect.piriassignment', {})
    before = store.path.read_bytes()
    inspection = open_handout_for_admin(handout.path, store.user, store)
    inspection.close()
    assert store.path.read_bytes() == before
    assert not (tmp_path / '.piriassignments').exists()
    other_path = tmp_path / 'other'; other_path.mkdir()
    other, _, _ = assigned(other_path, 1)
    with pytest.raises(ValueError, match='another Batch project'):
        open_handout_for_admin(handout.path, other.user, other)


@pytest.mark.parametrize('actor', ('owner', 'administrator', 'reviewer'))
def test_file_open_return_routes_only_project_admins_to_review(tmp_path, monkeypatch, actor):
    QApplication.instance() or QApplication([])
    store, cases, reviewer = assigned(tmp_path, 1)
    admin = account('Other Administrator')
    store.update_members((*store.catalogue.members, Member(admin, ('administrator',))))
    handout = export_handout(store, ('account', reviewer.user_id),
                             tmp_path / 'Source.piriassignment', {'Manual segments': 'editable'})
    workspace = open_handout(handout.path, reviewer)
    cid = cases[0].case_id
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document); workspace.mark_ready(cid)
    returned = prepare_return(workspace, (cid,), tmp_path / 'Returned.piriassignment')
    files = iter((returned.path, store.path))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **k: (str(next(files)), ''))
    reviewed, errors = [], []
    monkeypatch.setattr(ReturnedAssignmentDialog, 'exec',
        lambda dialog: reviewed.append(dialog.review) or QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
    window = MainWindow(user={'owner': store.user, 'administrator': admin, 'reviewer': reviewer}[actor])
    try:
        window._open_assignment_handout()
        assert len(reviewed) == (0 if actor == 'reviewer' else 1)
        assert bool(errors) == (actor == 'reviewer')
        if reviewed:
            assert reviewed[0].cases[0].record['case_id'] == cid
            assert len(window.controller.batch.store.catalogue.return_receipts) == 1
            assert len(window.controller.batch.store.read_case(cid)[0].masks) == 2
        restored = BatchStore.open(store.path, user=store.user)
        assert len(restored.catalogue.return_receipts) == (0 if actor == 'reviewer' else 1)
    finally:
        window.close()
