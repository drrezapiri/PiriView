"""ASSIGN-A: durable multi-recipient allocation and AUTH-C migration."""
from dataclasses import replace
import json
import os
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QItemSelectionModel
from PySide6.QtWidgets import QApplication

from piriview.batch.models import Assignment, Member, PendingInvitation, decode, encode
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution, UserIdentity
from piriview.ui.batch_assignments import AssignmentManagementWindow, assignee_tooltip
from piriview.ui.main_window import MainWindow
from test_batch import register, setup_batch


def account(name):
    return UserIdentity(str(uuid4()), name)


def test_assignee_tooltip_escapes_reviewer_markup():
    assert assignee_tooltip(('<img src="file:///private">',)) == (
        '<span>&lt;img src=&quot;file:///private&quot;&gt;</span>')


def team(tmp_path):
    owner = setup_batch(tmp_path)
    store = owner.batch.store
    cases = tuple(register(owner, tmp_path, i) for i in range(3))
    anna, john = account('Anna'), account('John')
    store.update_members((Member(anna, ('reviewer',)), Member(john, ('reviewer',))))
    return owner, store, cases, anna, john


def test_many_to_many_persistent_identity_and_projection(tmp_path):
    _, store, cases, anna, john = team(tmp_path)
    first, second, third = (c.case_id for c in cases)
    store.allocate_cases((first, second), (('account', anna.user_id), ('account', john.user_id)))
    assigned = store.catalogue.assignments_for_case(first)
    assert len(assigned) == 2 and {a.recipient_id for a in assigned} == {anna.user_id, john.user_id}
    assert store.catalogue.case(first).reviewer_id is None
    anna_id = store.catalogue.assignment_for('account', anna.user_id).assignment_id
    before = store.path.read_bytes()
    store.allocate_cases((first,), (('account', anna.user_id),))
    assert store.path.read_bytes() == before  # duplicate allocation is idempotent
    store.allocate_cases((third,), (('account', anna.user_id),))
    assert store.catalogue.assignment_for('account', anna.user_id).assignment_id == anna_id
    store.allocate_cases((first,), (('account', john.user_id),), mode='remove')
    assert store.catalogue.case(first).reviewer_id == anna.user_id
    assert store.catalogue.assignee_summary(first) == 'Anna'
    assert len(store.catalogue.assignment_for('account', john.user_id).case_ids) == 1
    store.allocate_cases((second,), (('account', john.user_id),), mode='remove')
    assert store.catalogue.assignment_for('account', john.user_id).case_ids == ()
    assert decode(store.path.read_bytes()) == store.catalogue


def test_multi_edit_rollback_permissions_and_removal_preserve_history(tmp_path, monkeypatch):
    _, store, cases, anna, john = team(tmp_path)
    case_ids = tuple(c.case_id for c in cases)
    original = store.path.read_bytes()
    monkeypatch.setattr('piriview.batch.storage.atomic_write', lambda *a: (_ for _ in ()).throw(OSError('disk')))
    with pytest.raises(OSError, match='disk'):
        store.allocate_cases(case_ids, (('account', anna.user_id), ('account', john.user_id)))
    assert store.path.read_bytes() == original and not store.catalogue.assignments
    monkeypatch.undo()
    store.allocate_cases(case_ids, (('account', anna.user_id), ('account', john.user_id)))
    history = tuple(c.checkpoints for c in store.catalogue.cases)
    assert all(store.permits('edit', user=anna, case_id=cid) for cid in case_ids)
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(store.path, user=anna).allocate_cases(case_ids, ())
    store.update_members((Member(john, ('reviewer',)),))
    assert not any(store.permits('read', user=anna, case_id=cid) for cid in case_ids)
    assert tuple(c.checkpoints for c in store.catalogue.cases) == history
    assert store.catalogue.assignment_for('account', anna.user_id).case_ids == ()
    assert len(store.catalogue.assignment_for('account', john.user_id).case_ids) == 3


def test_pending_name_role_and_verified_claim_preserve_assignment_id(tmp_path):
    owner, store, cases, _, _ = team(tmp_path)
    with pytest.raises(ValueError, match='name'):
        store.add_pending_recipient('', 'future@example.org')
    pending = store.add_pending_recipient('Future Reviewer', 'Future@Example.org')
    assert pending.email == 'future@example.org' and pending.role == 'reviewer'
    store.allocate_cases((cases[0].case_id,), (('pending', pending.invitation_id),))
    old = store.catalogue.assignment_for('pending', pending.invitation_id)
    assert store.catalogue.assignee_summary(cases[0].case_id) == 'Future Reviewer (invited)'
    recipient = account('Verified account')
    store.claim_invitation(recipient, lambda: (recipient, pending.email))
    current = store.catalogue.assignment_for('account', recipient.user_id)
    assert current.assignment_id == old.assignment_id
    assert current.case_ids == old.case_ids
    assert store.permits('edit', user=recipient, case_id=cases[0].case_id)
    assert not store.permits('admin', user=recipient)
    assert store.catalogue.case(cases[0].case_id).current.saved_by.user_id != recipient.user_id


def test_new_pending_administrator_allocation_rejected(tmp_path):
    owner, store, cases, _, _ = team(tmp_path)
    pending = PendingInvitation(uuid4().hex, 'admin@example.org', 'administrator',
                                Attribution.capture(owner.current_user))
    store.update_members(store.catalogue.members, invitations=(pending,))
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match='pending Reviewer'):
        store.allocate_cases((cases[0].case_id,), (('pending', pending.invitation_id),))
    assert store.path.read_bytes() == before


def test_allocation_never_matches_display_name_or_email(tmp_path):
    _, store, cases, anna, _ = team(tmp_path)
    for recipient in (('account', anna.username), ('account', 'anna@example.org'),
                      ('pending', 'future@example.org')):
        with pytest.raises(ValueError):
            store.allocate_cases((cases[0].case_id,), (recipient,))
    assert not store.catalogue.assignments


def test_schema10_migration_preserves_singular_and_pending_admin(tmp_path):
    owner, store, cases, anna, _ = team(tmp_path)
    pending = PendingInvitation(uuid4().hex, 'old-admin@example.org', 'administrator',
                                Attribution.capture(owner.current_user))
    store.update_members(store.catalogue.members, invitations=(pending,))
    store.assign_cases((cases[0].case_id,), reviewer_id=anna.user_id)
    before_history = tuple(c.checkpoints for c in store.catalogue.cases)
    raw = json.loads(encode(store.catalogue))
    raw['schema_version'] = 10
    raw.pop('assignments')
    raw['cases'][1]['pending_assignee_invitation_id'] = pending.invitation_id
    for invitation in raw['invitations']:
        invitation.pop('name')
    store.path.write_text(json.dumps(raw))
    migrated = BatchStore.open(store.path, user=owner.current_user)
    assert migrated.legacy_schema == 10
    assert migrated.catalogue.assignment_for('account', anna.user_id).case_ids == (cases[0].case_id,)
    assert migrated.catalogue.assignment_for('pending', pending.invitation_id).case_ids == (cases[1].case_id,)
    assert migrated.catalogue.assignments_for_case(cases[2].case_id) == ()
    assert tuple(c.checkpoints for c in migrated.catalogue.cases) == before_history
    with pytest.raises(ValueError, match='pending Reviewer'):
        migrated.allocate_cases((cases[2].case_id,), (('pending', pending.invitation_id),),
                                upgrade_legacy=True)
    migrated.allocate_cases((cases[2].case_id,), (('account', anna.user_id),),
                            upgrade_legacy=True)
    assert (store.path.with_name(store.path.name + '.schema10.bak')).exists()
    assert migrated.catalogue.assignment_for('pending', pending.invitation_id).case_ids == (cases[1].case_id,)
    assert tuple(c.checkpoints for c in migrated.catalogue.cases) == before_history


def test_schema10_migration_failure_keeps_original_bytes(tmp_path, monkeypatch):
    owner, store, cases, anna, _ = team(tmp_path)
    store.assign_cases((cases[0].case_id,), reviewer_id=anna.user_id)
    raw = json.loads(encode(store.catalogue))
    raw['schema_version'] = 10
    raw.pop('assignments')
    original = (json.dumps(raw) + '\n').encode()
    store.path.write_bytes(original)
    migrated = BatchStore.open(store.path, user=owner.current_user)
    historical = migrated.catalogue.case(cases[0].case_id).checkpoints
    monkeypatch.setattr('piriview.batch.storage.atomic_write',
        lambda *a: (_ for _ in ()).throw(OSError('interrupted write')))
    with pytest.raises(OSError, match='interrupted'):
        migrated.allocate_cases((cases[1].case_id,), (('account', anna.user_id),),
                                upgrade_legacy=True)
    assert store.path.read_bytes() == original
    assert migrated.legacy_schema == 10
    assert migrated.catalogue.case(cases[0].case_id).checkpoints == historical


def test_legacy_owner_allocation_survives_verified_identity_migration(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    source = owner.current_user
    store.assign_cases((case.case_id,), reviewer_id=source.user_id)
    target = account('Verified owner')
    history = store.catalogue.case(case.case_id).checkpoints
    assignment_id = store.catalogue.assignment_for('account', source.user_id).assignment_id
    store.migrate_legacy_identity(source.user_id, target, lambda _: source)
    assert store.catalogue.assignment_for('account', target.user_id).assignment_id == assignment_id
    assert store.catalogue.case(case.case_id).reviewer_id == target.user_id
    assert store.catalogue.case(case.case_id).checkpoints == history


def test_assignment_model_rejects_duplicate_or_non_uuid_new_identity(tmp_path):
    owner, store, cases, anna, _ = team(tmp_path)
    assignment = Assignment(uuid4().hex, 'account', anna.user_id,
                            (cases[0].case_id,), Attribution.capture(owner.current_user))
    with pytest.raises(ValueError, match='global assignment'):
        replace(assignment, recipient_id='anna@example.org')
    with pytest.raises(ValueError, match='Duplicate assignment case'):
        replace(assignment, case_ids=(cases[0].case_id, cases[0].case_id))
    with pytest.raises(ValueError, match='Duplicate assignment recipient'):
        replace(store.catalogue, assignments=(assignment, replace(assignment, assignment_id=uuid4().hex)))


def test_management_window_summary_and_no_visible_uuid(tmp_path):
    QApplication.instance() or QApplication([])
    _, store, cases, anna, john = team(tmp_path)
    pending = store.add_pending_recipient('Pat', 'pat@example.org')
    store.allocate_cases((cases[0].case_id,),
        (('account', anna.user_id), ('account', john.user_id), ('pending', pending.invitation_id)))
    dialog = AssignmentManagementWindow(store, initial_case_ids=(cases[0].case_id,))
    try:
        assert dialog.windowTitle() == 'Assignment Management'
        assert dialog.cases.item(0, 1).text() == 'Anna, John +1'
        assert dialog.cases.item(0, 1).toolTip() == '<span>Anna, John, Pat (invited)</span>'
        assert dialog.selected_cases() == (cases[0].case_id,)
        rendered = ' '.join(dialog.recipients.item(r, c).text()
            for r in range(dialog.recipients.rowCount())
            for c in range(dialog.recipients.columnCount()))
        assert 'Pat' in rendered and 'Account status not checked' in rendered
        assert all(uid not in rendered for uid in (anna.user_id, john.user_id, pending.invitation_id))
        index = dialog.recipients.model().index(1, 0)
        dialog.recipients.selectionModel().select(index,
            QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        dialog.change_allocation('add')
        assert store.catalogue.assignment_for('account', anna.user_id).case_ids == (cases[0].case_id,)
    finally:
        dialog.close()


def test_batch_entry_point_routes_to_management_and_reviewer_cannot_open(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    owner, store, cases, anna, _ = team(tmp_path)
    store.allocate_cases((cases[0].case_id,), (('account', anna.user_id),))
    with pytest.raises(ValueError, match='permission denied'):
        AssignmentManagementWindow(BatchStore.open(store.path, user=anna))
    opened = []
    monkeypatch.setattr(AssignmentManagementWindow, 'exec',
                        lambda dialog: opened.append(dialog.windowTitle()))
    window = MainWindow(user=owner.current_user)
    try:
        window.controller.batch.attach(BatchStore.open(store.path, user=owner.current_user))
        window.batch_actions.show()
        workspace = window.batch_actions.dialog
        assert workspace.assign_button.text() == 'Assignments…'
        assert not hasattr(workspace, 'team_button')
        assert not hasattr(workspace, 'assign_cases_button')
        workspace.assign()
        assert opened == ['Assignment Management']
        row = workspace.table.topLevelItem(0)
        assert row.text(5) == 'Anna'
        assert row.toolTip(5) == '<span>Anna</span>'
        assert anna.user_id not in row.text(5)
    finally:
        window.close()
