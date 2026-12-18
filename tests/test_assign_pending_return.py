"""A verified pending-handout return accepts its source invitation atomically."""
from dataclasses import asdict, replace
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

from piriview.batch.assignment_gather import gather_return, review_return
from piriview.batch.assignment_handout import export_handout, open_handout
from piriview.batch.assignment_return import prepare_return
from piriview.batch.models import CaseFieldDefinition, Member
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution, UserIdentity
from piriview.ui.batch_assignments import AssignmentManagementWindow, ReturnedAssignmentDialog
from piriview.ui.batch_workspace import ProjectTeamDialog
from piriview.ui.main_window import MainWindow
from test_assign_b import assigned


def pending_return(tmp_path):
    store, cases, _ = assigned(tmp_path, 1)
    cid = cases[0].case_id
    field = CaseFieldDefinition(uuid4().hex, 'Age', 'scalar', 'years')
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)))
    invitation = store.add_pending_recipient('Invited Reviewer', 'Invited@Example.org')
    store.allocate_cases((cid,), (('pending', invitation.invitation_id),))
    handout = export_handout(store, ('pending', invitation.invitation_id),
        tmp_path / 'Email-handout.piriassignment', {'Manual segments': 'editable'})
    reviewer = UserIdentity(str(uuid4()), 'Registered Reviewer')
    workspace = open_handout(handout.path, reviewer,
        verify_pending=lambda: (reviewer, invitation.email))
    document, _ = workspace.case_document(cid)
    workspace.save_case(cid, document, fields=[dict(field_id=field.field_id, value=53,
        recorded_by=asdict(Attribution.capture(reviewer)))], new_comments=('Returned finding',))
    workspace.mark_ready(cid)
    returned = prepare_return(workspace, (cid,), tmp_path / 'Email-return.piriassignment')
    return store, cid, invitation, reviewer, workspace, returned


def test_pending_return_accepts_same_assignment_and_refreshes_both_rosters(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, workspace, returned = pending_return(tmp_path)
    admin = store.user
    original = store.catalogue.assignment_for('pending', invitation.invitation_id)
    before, lookups, errors = store.path.read_bytes(), [], []

    def resolve(email):
        lookups.append(email)
        return reviewer

    def accept_review(dialog):
        assert dialog.review.pending_claim.reviewer == reviewer
        assert store.path.read_bytes() == before
        assert not store.permits('read', user=reviewer)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ReturnedAssignmentDialog, 'exec', accept_review)
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))
    manager = AssignmentManagementWindow(store, resolve_account=resolve)
    try:
        revision = store.catalogue.revision
        manager.import_return(returned.path)
        assert not errors and lookups == [invitation.email, invitation.email]
        assert store.user == admin and store.catalogue.revision == revision + 1
        bound = store.catalogue.assignment_for('account', reviewer.user_id)
        assert bound.assignment_id == original.assignment_id
        assert bound.case_ids == original.case_ids and bound.revision == original.revision + 1
        assert store.catalogue.assignment_for('pending', invitation.invitation_id) is None
        accepted = next(i for i in store.catalogue.invitations if i.invitation_id == invitation.invitation_id)
        assert accepted.accepted_by.user_id == reviewer.user_id
        assert accepted.created_by == invitation.created_by
        assert store.permits('read', user=reviewer, case_id=cid)
        assert len(store.read_case(cid)[0].masks) == 2
        assert store.catalogue.case(cid).current.fields[0].value == 53
        assert store.catalogue.case(cid).comments[-1].body == 'Returned finding'
        assert store.catalogue.return_receipts[0].assignment_id == original.assignment_id
        assert all(manager.recipients.item(row, 4).text() == '—'
                   for row in range(manager.recipients.rowCount()))
        reopened = BatchStore.open(store.path, user=admin)
        team = ProjectTeamDialog(reopened.catalogue, ())
        assert reviewer in team.users and team.pending_table.rowCount() == 0
        team.close()
        # Bound returns subsequently work offline, with the original lineage.
        digest = store.digest
        gather_return(store, returned.path)
        assert store.digest == digest
        update = export_handout(store, ('account', reviewer.user_id),
            tmp_path / 'Account-update.piriassignment', {'Manual segments': 'editable'})
        updated = open_handout(update.path, reviewer, workspace_path=workspace.root)
        assert updated.revision == 2
        assert updated.index['work'][cid]['comments'][0]['body'] == 'Returned finding'
    finally:
        manager.close()


@pytest.mark.parametrize('action', ('cancel', 'skip', 'stage_failure', 'write_failure'))
def test_pending_return_does_not_claim_on_cancel_skip_or_failure(tmp_path, monkeypatch, action):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    before = store.path.read_bytes()
    checkpoints = set(store.data_root.rglob('*.piriview'))
    resolve = lambda email: reviewer
    if action in ('cancel', 'skip'):
        def choose(dialog):
            if action == 'cancel':
                return QDialog.DialogCode.Rejected
            choice = dialog.case_controls[cid]
            choice.setCurrentIndex(choice.findData(False))
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(ReturnedAssignmentDialog, 'exec', choose)
        monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
        errors = []
        monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))
        manager = AssignmentManagementWindow(store, resolve_account=resolve)
        try:
            manager.import_return(returned.path)
            assert not errors
        finally:
            manager.close()
    elif action == 'stage_failure':
        with pytest.raises(ValueError, match='Injected'):
            gather_return(store, returned.path, resolve_account=resolve, fail_at='publish')
    else:
        def fail_write(*args):
            raise OSError('disk full')

        monkeypatch.setattr('piriview.batch.storage.atomic_write', fail_write)
        with pytest.raises(OSError, match='disk full'):
            gather_return(store, returned.path, resolve_account=resolve)
    assert store.path.read_bytes() == before
    assert set(store.data_root.rglob('*.piriview')) == checkpoints
    assert not store.permits('read', user=reviewer)
    assert store.catalogue.assignment_for('pending', invitation.invitation_id) is not None


@pytest.mark.parametrize('failure', ('offline', 'unregistered', 'wrong_uuid', 'no_resolver', 'revoked'))
def test_pending_return_requires_live_exact_email_identity(tmp_path, failure):
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    looked_up = []

    def resolve(email):
        looked_up.append(email)
        if failure == 'offline':
            raise ValueError('Sign in online')
        if failure == 'unregistered':
            return None
        return UserIdentity(str(uuid4()), reviewer.username)  # Same name is not proof.

    if failure == 'revoked':
        store.update_members(store.catalogue.members, invitations=())
    before = store.path.read_bytes()
    with pytest.raises(ValueError):
        gather_return(store, returned.path,
            resolve_account=None if failure == 'no_resolver' else resolve)
    assert store.path.read_bytes() == before
    assert not store.permits('read', user=reviewer)
    assert looked_up == ([] if failure in ('revoked', 'no_resolver') else [invitation.email])


def test_pending_return_rechecks_identity_and_pins_reviewed_package(tmp_path):
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    review = review_return(store, returned.path, resolve_account=lambda email: reviewer)
    before = store.path.read_bytes()
    wrong = UserIdentity(str(uuid4()), reviewer.username)
    with pytest.raises(ValueError, match='does not match'):
        gather_return(store, returned.path, resolve_account=lambda email: wrong,
            expected_digest=store.digest, expected_return_sha256=review.sha256)
    with pytest.raises(ValueError, match='changed during review'):
        gather_return(store, returned.path, resolve_account=lambda email: reviewer,
            expected_return_sha256='0' * 64)
    assert store.path.read_bytes() == before


def test_pending_unassigned_return_accepts_account_without_restoring_allocation(tmp_path):
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    store.allocate_cases((cid,), (('pending', invitation.invitation_id),), mode='remove')
    gather_return(store, returned.path, resolve_account=lambda email: reviewer)
    assert store.catalogue.assignment_for('account', reviewer.user_id).case_ids == ()
    assert not store.permits('read', user=reviewer, case_id=cid)
    assert store.catalogue.return_receipts[0].case_id == cid


@pytest.mark.parametrize('existing', ('member', 'separate_assignment', 'administrator'))
def test_pending_return_preserves_existing_member_and_assignment_history(tmp_path, existing):
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    role = 'administrator' if existing == 'administrator' else 'reviewer'
    store.update_members((*store.catalogue.members, Member(reviewer, (role,))))
    if existing == 'separate_assignment':
        store.allocate_cases((cid,), (('account', reviewer.user_id),))
    before = store.path.read_bytes()
    if existing == 'member':
        gather_return(store, returned.path, resolve_account=lambda email: reviewer)
        assert len([m for m in store.catalogue.members if m.user.user_id == reviewer.user_id]) == 1
    else:
        with pytest.raises(ValueError, match='separate assignment|different project role'):
            gather_return(store, returned.path, resolve_account=lambda email: reviewer)
        assert store.path.read_bytes() == before


def test_file_open_pending_return_passes_verified_account_resolver(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    files = iter((returned.path, store.path))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **k: (str(next(files)), ''))
    monkeypatch.setattr(ReturnedAssignmentDialog, 'exec', lambda dialog: QDialog.DialogCode.Accepted)
    errors, looked_up = [], []
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))

    def resolve(email):
        looked_up.append(email)
        return reviewer

    window = MainWindow(user=store.user, resolve_team_account=resolve)
    try:
        window._open_assignment_handout()
        assert not errors and looked_up == [invitation.email, invitation.email]
        assert window.controller.batch.store.catalogue.assignment_for('account', reviewer.user_id)
        assert len(window.controller.batch.store.catalogue.return_receipts) == 1
    finally:
        window.close()


@pytest.mark.parametrize('owner_reopened', (False, True))
def test_refresh_button_reloads_accepted_recipient_without_reopening_dialog(tmp_path, monkeypatch, owner_reopened):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    errors, opened = [], []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: errors.append(a[-1]))

    def offline(email):
        raise ValueError('Account lookup is offline')

    window = MainWindow(user=store.user, resolve_team_account=offline)
    try:
        window.controller.batch.attach(store)
        window.batch_actions.show()

        def inspect_manager(dialog):
            opened.append(dialog)
            original_store = dialog.store
            row = next(r for r in range(dialog.recipients.rowCount())
                       if dialog.recipients.item(r, 4).text() == 'Awaiting acceptance')
            dialog.recipients.selectRow(row)
            dialog.cases.selectRow(0)
            # Another return-opening path accepts the invitation while this view has an older snapshot.
            latest = BatchStore.open(store.path, user=store.user)
            gather_return(latest, returned.path, resolve_account=lambda email: reviewer)
            before = store.path.read_bytes()
            if owner_reopened:
                window.controller.batch.attach(latest)
            dialog.accounts_button.click()
            assert dialog.store is window.controller.batch.store
            assert dialog.store is not original_store
            assert dialog.selected_recipients() == (('account', reviewer.user_id),)
            assert dialog.selected_cases() == (cid,)
            assert all(dialog.recipients.item(r, 4).text() == '—'
                       for r in range(dialog.recipients.rowCount()))
            assert '(invited)' not in dialog.cases.item(0, 1).toolTip()
            assert dialog.account_notice.text() == 'No outstanding project invitations.'
            assert store.path.read_bytes() == before  # Refresh itself is read-only.
            team = ProjectTeamDialog(window.controller.batch.store.catalogue, ())
            assert reviewer in team.users and not team.pending_invitations
            team.close()
            # The next edit uses the refreshed owner, so it cannot overwrite the accepted claim.
            dialog.change_allocation('remove')
            assert not dialog.store.catalogue.assignment_for('account', reviewer.user_id).case_ids
            assert next(i for i in dialog.store.catalogue.invitations
                        if i.invitation_id == invitation.invitation_id).accepted_by is not None
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(AssignmentManagementWindow, 'exec', inspect_manager)
        window.batch_actions.dialog.assign()
        assert len(opened) == 1 and not errors
    finally:
        window.close()


def test_refresh_does_not_discard_active_review_conflict_or_draft_fields(tmp_path):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    window = MainWindow(user=store.user)
    manager = None
    try:
        batch = window.controller.batch
        batch.attach(store)
        pinned = batch.store
        batch.active_case_id = cid
        batch.pending_case_fields['draft'] = 72
        manager = AssignmentManagementWindow(pinned,
            reload_store=lambda: batch.reload_catalogue(permission='admin'))
        latest = BatchStore.open(store.path, user=store.user)
        gather_return(latest, returned.path, resolve_account=lambda email: reviewer)
        manager.accounts_button.click()
        assert 'active Batch review' in manager.account_notice.text()
        assert batch.store is pinned and manager.store is pinned
        assert batch.pending_case_fields == {'draft': 72}
        with pytest.raises(ValueError, match='changed in another process'):
            pinned.verify_current()
    finally:
        window.controller.batch.active_case_id = None
        window.controller.batch.pending_case_fields.clear()
        if manager is not None:
            manager.close()
        window.close()


def test_refresh_rechecks_administrator_access_before_adopting_latest_project(tmp_path):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    administrator = UserIdentity(str(uuid4()), 'Other Administrator')
    store.update_members((*store.catalogue.members, Member(administrator, ('administrator',))))
    window = MainWindow(user=administrator)
    manager = None
    try:
        batch = window.controller.batch
        batch.attach(store)
        pinned = batch.store
        manager = AssignmentManagementWindow(pinned,
            reload_store=lambda: batch.reload_catalogue(permission='admin'))
        store.update_members(tuple(m for m in store.catalogue.members if m.user != administrator))
        before = store.path.read_bytes()
        manager.accounts_button.click()
        assert 'permission denied' in manager.account_notice.text()
        assert batch.store is pinned and manager.store is pinned
        assert store.path.read_bytes() == before
        with pytest.raises(ValueError, match='changed in another process'):
            pinned.verify_current()
    finally:
        if manager is not None:
            manager.close()
        window.close()


def test_refresh_does_not_switch_existing_management_window_to_another_project(tmp_path):
    QApplication.instance() or QApplication([])
    store, cid, invitation, reviewer, _, returned = pending_return(tmp_path)
    window = MainWindow(user=store.user)
    manager = None
    try:
        batch = window.controller.batch
        batch.attach(store)
        pinned = batch.store
        manager = AssignmentManagementWindow(pinned,
            reload_store=lambda: batch.reload_catalogue(permission='admin'))
        other = BatchStore.create(tmp_path / 'Other.piribatch',
            replace(store.catalogue.definition, project_id=uuid4().hex), user=store.user)
        batch.attach(other)
        manager.accounts_button.click()
        assert 'different project' in manager.account_notice.text()
        assert manager.store is pinned
        assert batch.store.catalogue.definition.project_id == other.catalogue.definition.project_id
    finally:
        if manager is not None:
            manager.close()
        window.close()
