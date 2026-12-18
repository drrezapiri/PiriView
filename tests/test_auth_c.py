"""AUTH-C: verified global identities, atomic project binding and exact import matches."""
from dataclasses import replace
import json
import os
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtWidgets import QApplication, QInputDialog, QLabel, QMessageBox

from piriview.authentication.service import AccountStore, AuthenticationService
from piriview.authentication.online import KnownProfiles, OnlineAuthenticationService, SessionState
from piriview.batch.models import Definition, Member, PendingInvitation, decode, encode
from piriview.batch.portable_project import export_project, import_project, map_import_team
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution, ProjectProvenance, UserIdentity
from piriview.ui.batch_transfer import PortableProjectUsersDialog
from piriview.ui.batch_workspace import ProjectTeamDialog, CaseAssignmentDialog
from piriview.main import ApplicationCoordinator
from test_online_auth import FakeClient, MemoryTokens
from test_batch import activate, checkpoint, register, setup_batch


def accounts(tmp_path):
    auth = AuthenticationService(AccountStore(tmp_path / 'auth' / 'users.json'))
    local = auth.create_user('Old Account', 'old secret password')
    auth.logout()
    return auth, local


def global_user(name='New Account'):
    return UserIdentity(str(uuid4()), name)


def test_exact_password_proof_does_not_create_local_login_or_mutate_file(tmp_path):
    auth, local = accounts(tmp_path)
    before = auth.store.path.read_bytes()
    assert auth.verify_legacy_id(local.user_id, 'bad password') is None
    assert auth.verify_legacy_id(local.user_id, 'old secret password') == local
    assert auth.verify_legacy_id('local:other', 'old secret password') is None
    assert auth.current_user is None and auth.store.path.read_bytes() == before


def test_migration_dialog_cancel_wrong_password_and_explicit_binding(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    auth, local = accounts(tmp_path)
    online = global_user(local.username)
    store = BatchStore.create(tmp_path / 'legacy.piribatch',
        Definition(uuid4().hex, 'Legacy', Attribution.capture(local)), user=local)
    coordinator = ApplicationCoordinator.__new__(ApplicationCoordinator)
    coordinator.authentication = SimpleNamespace(current_user=online)
    coordinator.legacy_accounts = auth
    coordinator.window = SimpleNamespace(controller=SimpleNamespace(current_user=online))
    monkeypatch.setattr(QInputDialog, 'getItem', lambda *a: (local.username, True))
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('old secret password', True))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Cancel)
    original = store.path.read_bytes()
    assert not coordinator._migrate_legacy_project(store.path, store.digest, store.catalogue)
    assert store.path.read_bytes() == original
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('wrong password', True))
    with pytest.raises(ValueError, match='password could not be verified'):
        coordinator._migrate_legacy_project(store.path, store.digest, store.catalogue)
    assert store.path.read_bytes() == original
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('old secret password', True))
    assert coordinator._migrate_legacy_project(store.path, store.digest, store.catalogue)
    assert BatchStore.open(store.path, user=online).permits('admin')


def test_owner_binding_moves_current_authorization_preserves_history(tmp_path):
    auth, local = accounts(tmp_path)
    online = global_user(local.username)  # identical visible name is irrelevant
    store = BatchStore.create(tmp_path / 'old.piribatch',
        Definition(uuid4().hex, 'Old', Attribution.capture(local)), user=local)
    old_owner = store.catalogue.definition.owner
    credential_bytes = auth.store.path.read_bytes()
    original = store.path.read_bytes()
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(store.path, user=online)
    with pytest.raises(ValueError, match='password could not be verified'):
        store.migrate_legacy_identity(local.user_id, online,
            lambda uid: auth.verify_legacy_id(uid, 'incorrect'))
    assert store.path.read_bytes() == original
    evidence = store.migrate_legacy_identity(local.user_id, online,
        lambda uid: auth.verify_legacy_id(uid, 'old secret password'))
    assert evidence.previous_owner == old_owner
    assert store.catalogue.definition.owner.user_id == online.user_id
    assert store.catalogue.identity_migrations == (evidence,)
    assert decode(store.path.read_bytes()) == store.catalogue
    assert BatchStore.open(store.path, user=online).permits('admin')
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(store.path, user=local)
    assert auth.store.path.read_bytes() == credential_bytes
    assert b'old secret password' not in store.path.read_bytes()
    assert b'hash_b64' not in store.path.read_bytes()


def test_reviewer_binding_preserves_assignments_and_all_attribution(tmp_path):
    owner = setup_batch(tmp_path)
    reviewer_auth, legacy_reviewer = accounts(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    store.update_members((Member(legacy_reviewer, ('reviewer',)),))
    store.assign_cases((case.case_id,), reviewer_id=legacy_reviewer.user_id)
    historical = store.catalogue.cases[0]
    before_owner = store.catalogue.definition.owner
    global_reviewer = global_user('Another name')
    store.migrate_legacy_identity(legacy_reviewer.user_id, global_reviewer,
        lambda uid: reviewer_auth.verify_legacy_id(uid, 'old secret password'))
    assert store.catalogue.definition.owner == before_owner
    assert store.catalogue.members == (Member(global_reviewer, ('reviewer',)),)
    assert store.catalogue.case(case.case_id).reviewer_id == global_reviewer.user_id
    assert store.catalogue.case(case.case_id).checkpoints == historical.checkpoints
    assert not store.permits('admin', user=global_reviewer)
    assert store.permits('edit', user=global_reviewer, case_id=case.case_id)
    assert not store.permits('edit', user=global_user(), case_id=case.case_id)
    assert not store.permits('read', user=legacy_reviewer, case_id=case.case_id)
    assert store.catalogue.identity_migrations[0].assigned_case_ids == (case.case_id,)
    assert store.catalogue.case(case.case_id).current.saved_by.user_id != global_reviewer.user_id


def test_new_global_batch_and_future_history_after_owner_migration(tmp_path):
    online = global_user()
    fresh = BatchStore.create(tmp_path / 'new.piribatch',
        Definition(uuid4().hex, 'New', Attribution.capture(online)), user=online)
    assert fresh.catalogue.definition.owner.user_id == online.user_id
    assert fresh.permits('admin')
    local_owner = setup_batch(tmp_path)
    case = register(local_owner, tmp_path, 1)
    store = local_owner.batch.store
    original_checkpoint = store.catalogue.case(case.case_id).current
    activate(local_owner, case)
    checkpoint(local_owner, notes='Second local checkpoint')
    local_owner.batch.end()
    original_owner = store.catalogue.definition.owner
    store.migrate_legacy_identity(local_owner.current_user.user_id, online,
        lambda source_id: local_owner.current_user if source_id == local_owner.current_user.user_id else None)
    assert store.permits('admin', user=online)
    comment = store.add_comment(case.case_id, 'New comment', user=online)
    review = store.review_case(case.case_id, 'ready', online)
    assert comment.recorded_by.user_id == review.reviews[-1].recorded_by.user_id == online.user_id
    restored = store.restore_checkpoint(case.case_id, original_checkpoint.file_id, user=online)
    assert restored.current.saved_by.user_id == online.user_id
    assert restored.checkpoints[0] == original_checkpoint
    assert store.catalogue.identity_migrations[0].previous_owner == original_owner


def test_cancel_failure_and_concurrent_change_leave_project_unmigrated(tmp_path, monkeypatch):
    auth, local = accounts(tmp_path)
    target = global_user()
    store = BatchStore.create(tmp_path / 'old.piribatch',
        Definition(uuid4().hex, 'Old', Attribution.capture(local)), user=local)
    original = store.path.read_bytes()
    # Cancelling before proof never calls migration.
    assert store.path.read_bytes() == original
    def disk_failure(*args):
        raise OSError('disk error')
    monkeypatch.setattr('piriview.batch.storage.atomic_write', disk_failure)
    with pytest.raises(OSError, match='disk error'):
        store.migrate_legacy_identity(local.user_id, target,
            lambda uid: auth.verify_legacy_id(uid, 'old secret password'))
    assert store.path.read_bytes() == original and store.catalogue.definition.owner.user_id == local.user_id
    monkeypatch.undo()
    stale = BatchStore.open(store.path)
    current = BatchStore.open(store.path, user=local)
    current.update_definition(replace(current.catalogue.definition, name='Changed'))
    changed = store.path.read_bytes()
    with pytest.raises(ValueError, match='another process'):
        stale.migrate_legacy_identity(local.user_id, target,
            lambda uid: auth.verify_legacy_id(uid, 'old secret password'))
    assert store.path.read_bytes() == changed


def test_legacy_format_downgrade_cannot_claim_binding(tmp_path):
    auth, local = accounts(tmp_path)
    target = global_user()
    store = BatchStore.create(tmp_path / 'old.piribatch',
        Definition(uuid4().hex, 'Old', Attribution.capture(local)), user=local)
    store.migrate_legacy_identity(local.user_id, target,
        lambda uid: auth.verify_legacy_id(uid, 'old secret password'))
    tampered = json.loads(encode(store.catalogue))
    tampered['schema_version'] = 7
    with pytest.raises(ValueError, match='Legacy catalogue cannot claim'):
        decode(json.dumps(tampered).encode())
    tampered['schema_version'] = 8
    tampered['identity_migrations'][0]['target']['user_id'] = 'local:fake'
    with pytest.raises(ValueError, match='identity migration'):
        decode(json.dumps(tampered).encode())


def test_known_verified_profiles_and_offline_identity(tmp_path):
    tokens = MemoryTokens()
    client = FakeClient()
    service = OnlineAuthenticationService(SessionState(tmp_path / 'auth' / 'state.json'), tokens, client)
    first = service.sign_in('demo@example.org', 'password')
    assert service.known_accounts() == (first,)
    service.sign_out()
    second_id = str(uuid4())
    client.user_id, client.data = second_id, dict(id=second_id, username='Second', display_name='Second User')
    second = service.sign_in('demo@example.org', 'password')
    assert {user.user_id for user in service.known_accounts()} == {first.user_id, second.user_id}
    assert service.work_offline() == second
    owned = BatchStore.create(tmp_path / 'offline.piribatch',
        Definition(uuid4().hex, 'Offline', Attribution.capture(second)), user=second)
    assert BatchStore.open(owned.path, user=service.work_offline()).permits('admin')
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(owned.path, user=first)
    directory = KnownProfiles(tmp_path / 'auth' / 'known_profiles.json')
    raw = directory.path.read_text()
    assert all(secret not in raw for secret in ('access-secret', 'refresh-secret', 'password'))
    directory.path.write_text(raw.replace('Second', 'Tampered'))
    with pytest.raises(ValueError, match='unavailable'):
        service.known_accounts()


def test_verify_second_account_keeps_owner_session_and_records_only_profile(tmp_path):
    tokens = MemoryTokens()
    owner_client, second_client = FakeClient(), FakeClient()
    second_client.data = dict(id=second_client.user_id, username='Second', display_name='Second User')
    service = OnlineAuthenticationService(SessionState(tmp_path / 'auth' / 'state.json'),
        tokens, owner_client, client_factory=lambda: second_client)
    owner = service.sign_in('owner@example.org', 'owner password')
    saved_tokens = tokens.get()
    second = service.verify_known_account('second@example.org', 'second password')
    assert second.user_id == second_client.user_id
    assert service.current_user == owner and tokens.get() == saved_tokens
    assert {user.user_id for user in service.known_accounts()} == {owner.user_id, second.user_id}
    assert second_client.request == ('email', {'email': 'second@example.org', 'password': 'second password'})
    stored = service.known_profiles.path.read_text()
    for secret in ('owner password', 'second password', 'access-secret', 'refresh-secret'):
        assert secret not in stored
    second_client.failure = ValueError('invalid')
    with pytest.raises(ValueError, match='Incorrect'):
        service.verify_known_account('unknown@example.org', 'wrong')
    assert service.current_user == owner and tokens.get() == saved_tokens
    service.work_offline()
    with pytest.raises(ValueError, match='Sign in online'):
        service.verify_known_account('second@example.org', 'second password')


def test_team_resolves_registered_account_without_password(tmp_path, monkeypatch):
    from piriview.ui import batch_workspace as ui
    from piriview.batch.models import Catalogue
    from piriview.ui.batch_workspace import ProjectTeamDialog
    QApplication.instance() or QApplication([])
    owner, second = global_user('Owner'), global_user('Second')
    catalogue = Catalogue(Definition(uuid4().hex, 'Team', Attribution.capture(owner)))
    lookups = []
    dialog = ProjectTeamDialog(catalogue, (owner,),
        resolve_account=lambda handle: (lookups.append(handle), second)[1], current_user=owner)
    assert dialog.table.rowCount() == 1 and dialog.empty_hint.isVisibleTo(dialog)
    assert dialog.users[0] == owner and not dialog.choices[0].isEnabled()
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('second@example.org', True))
    monkeypatch.setattr(QInputDialog, 'getItem', lambda *a: ('Reviewer', True))
    monkeypatch.setattr(ui, 'run_import_task', lambda parent, message, operation, **kwargs: operation())
    dialog.add_team_account()
    assert lookups == ['second@example.org']
    assert dialog.table.rowCount() == 2 and dialog.table.item(1, 0).text() == second.username
    assert not dialog.empty_hint.isVisibleTo(dialog)
    assert dialog.members() == (Member(second, ('reviewer',)),)
    assert all(second.user_id not in label.text() for label in dialog.findChildren(QLabel))
    third = global_user('Third')
    dialog.resolve_account = lambda _: third
    monkeypatch.setattr(QInputDialog, 'getItem', lambda *a: ('Administrator', True))
    dialog.add_team_account()
    assert dialog.members() == (Member(second, ('reviewer',)), Member(third, ('administrator',)))
    dialog.close()


def test_unregistered_email_is_pending_and_username_is_not_reservable(tmp_path, monkeypatch):
    from piriview.ui import batch_workspace as ui
    from piriview.batch.models import Catalogue
    QApplication.instance() or QApplication([])
    owner = global_user('Owner')
    catalogue = Catalogue(Definition(uuid4().hex, 'Team', Attribution.capture(owner)))
    dialog = ProjectTeamDialog(catalogue, (owner,), resolve_account=lambda _: None, current_user=owner)
    monkeypatch.setattr(ui, 'run_import_task', lambda parent, message, operation, **kwargs: operation())
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('future@example.org', True))
    monkeypatch.setattr(QInputDialog, 'getItem', lambda *a: ('Reviewer', True))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    dialog.add_team_account()
    assert dialog.table.rowCount() == 1 and dialog.pending_table.rowCount() == 1
    invitation, = dialog.invitations()
    assert invitation.email == 'future@example.org' and invitation.accepted_by is None
    assert dialog.members() == ()
    store = BatchStore.create(tmp_path / 'team.piribatch', catalogue.definition, user=owner)
    store.update_members(dialog.members(), invitations=dialog.invitations())
    assert not store.permits('read', user=global_user('Future'))
    assert decode(store.path.read_bytes()).invitations == (invitation,)
    warnings = []
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: warnings.append(a[-1]))
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a: ('future_username', True))
    dialog.add_team_account()
    assert 'not registered' in warnings[-1]
    assert dialog.pending_table.rowCount() == 1
    dialog.close()


def test_pending_email_claim_requires_verified_recipient_and_is_atomic(tmp_path, monkeypatch):
    owner, recipient, wrong = global_user('Owner'), global_user('Recipient'), global_user('Wrong')
    store = BatchStore.create(tmp_path / 'invited.piribatch',
        Definition(uuid4().hex, 'Invited', Attribution.capture(owner)), user=owner)
    pending = PendingInvitation(uuid4().hex, 'person@example.org', 'administrator',
        Attribution.capture(owner))
    store.update_members((), invitations=(pending,))
    original = store.path.read_bytes()
    with pytest.raises(ValueError, match='matches this verified email'):
        store.claim_invitation(recipient, lambda: (recipient, 'other@example.org'))
    with pytest.raises(ValueError, match='could not be verified'):
        store.claim_invitation(recipient, lambda: (wrong, 'person@example.org'))
    assert store.path.read_bytes() == original
    def disk_failure(*args):
        raise OSError('disk error')
    with monkeypatch.context() as patch:
        patch.setattr('piriview.batch.storage.atomic_write', disk_failure)
        with pytest.raises(OSError, match='disk error'):
            store.claim_invitation(recipient, lambda: (recipient, 'PERSON@example.org'))
    assert store.path.read_bytes() == original
    accepted = store.claim_invitation(recipient, lambda: (recipient, 'PERSON@example.org'))
    assert accepted.accepted_by.user_id == recipient.user_id
    assert store.catalogue.members == (Member(recipient, ('administrator',)),)
    assert BatchStore.open(store.path, user=recipient).permits('admin')
    with pytest.raises(ValueError, match='No pending invitation'):
        store.claim_invitation(wrong, lambda: (wrong, 'person@example.org'))
    admin_store = BatchStore.open(store.path, user=owner)
    admin_store.update_members(())
    assert admin_store.catalogue.invitations == (accepted,)
    with pytest.raises(ValueError, match='history cannot be changed'):
        admin_store.update_members((), invitations=())


@pytest.mark.parametrize('role', ('reviewer',))
def test_pending_case_assignment_binds_only_after_verified_acceptance(tmp_path, role):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    pending = PendingInvitation(uuid4().hex, 'future@example.org', role,
                                Attribution.capture(owner.current_user))
    store.update_members((), invitations=(pending,))
    dialog = CaseAssignmentDialog(store.catalogue, (case,))
    option = 'invitation:' + pending.invitation_id
    dialog.choice.setCurrentIndex(dialog.choice.findData(option))
    assert dialog.assignments() == {'pending_invitation_id': pending.invitation_id}
    store.assign_cases((case.case_id,), **dialog.assignments())
    dialog.close()
    assigned = BatchStore.open(store.path, user=owner.current_user)
    assert assigned.catalogue.case(case.case_id).pending_assignee_invitation_id == pending.invitation_id
    assert assigned.catalogue.case(case.case_id).reviewer_id is None
    recipient = global_user('Future')
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(store.path, user=recipient)
    with pytest.raises(ValueError, match='matches this verified email'):
        assigned.claim_invitation(recipient, lambda: (recipient, 'someone@example.org'))
    assigned.claim_invitation(recipient, lambda: (recipient, 'FUTURE@example.org'))
    claimed = BatchStore.open(store.path, user=recipient)
    assert claimed.catalogue.case(case.case_id).reviewer_id == recipient.user_id
    assert claimed.catalogue.case(case.case_id).pending_assignee_invitation_id is None
    assert claimed.catalogue.members == (Member(recipient, (role,)),)
    assert claimed.permits('read', case_id=case.case_id)


def test_pending_assignment_clears_when_invitation_removed(tmp_path, monkeypatch):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    pending = PendingInvitation(uuid4().hex, 'future@example.org', 'reviewer',
                                Attribution.capture(owner.current_user))
    store.update_members((), invitations=(pending,))
    store.assign_cases((case.case_id,), pending_invitation_id=pending.invitation_id)
    dialog = ProjectTeamDialog(store.catalogue, (owner.current_user,))
    dialog.pending_table.selectRow(0)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Cancel)
    dialog.remove_pending()
    assert dialog.invitations() == (pending,)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    dialog.remove_pending()
    assert dialog.invitations() == ()
    store.update_members(dialog.members(), invitations=dialog.invitations())
    assert store.catalogue.case(case.case_id).pending_assignee_invitation_id is None
    assert store.catalogue.case(case.case_id).reviewer_id is None
    dialog.close()


def test_pending_assignment_rejects_fabricated_target_and_schema_downgrade(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    original = store.path.read_bytes()
    with pytest.raises(ValueError, match='active invitation'):
        store.assign_cases((case.case_id,), pending_invitation_id=uuid4().hex)
    assert store.path.read_bytes() == original
    pending = PendingInvitation(uuid4().hex, 'future@example.org', 'reviewer',
                                Attribution.capture(owner.current_user))
    store.update_members((), invitations=(pending,))
    with pytest.raises(ValueError, match='both an account and a pending assignee'):
        store.assign_cases((case.case_id,), reviewer_id=owner.current_user.user_id,
                           pending_invitation_id=pending.invitation_id)
    store.assign_cases((case.case_id,), pending_invitation_id=pending.invitation_id)
    raw = json.loads(encode(store.catalogue))
    raw['schema_version'] = 9
    with pytest.raises(ValueError, match='Legacy catalogue cannot claim assignments'):
        decode(json.dumps(raw).encode())


def test_online_recipient_proof_rechecks_confirmed_email(tmp_path):
    tokens, client = MemoryTokens(), FakeClient()
    service = OnlineAuthenticationService(SessionState(tmp_path / 'auth' / 'state.json'), tokens, client)
    signed_in = service.sign_in('demo@example.org', 'password')
    assert service.verified_invitation_recipient() == (signed_in, 'demo@example.org')
    client.email_confirmed = False
    with pytest.raises(ValueError, match='verified email'):
        service.verified_invitation_recipient()
    client.email_confirmed = True
    service.work_offline()
    with pytest.raises(ValueError, match='Sign in online'):
        service.verified_invitation_recipient()


def test_exact_account_lookup_is_online_and_returns_only_registered_uuid(tmp_path):
    tokens, client = MemoryTokens(), FakeClient()
    service = OnlineAuthenticationService(SessionState(tmp_path / 'auth' / 'state.json'), tokens, client)
    with pytest.raises(ValueError, match='Sign in online'):
        service.resolve_team_account('recipient@example.org')
    service.sign_in('demo@example.org', 'password')
    other = global_user('Recipient')
    client.lookup['recipient@example.org'] = [dict(
        user_id=other.user_id, username=other.username, display_name='Recipient Name')]
    assert service.resolve_team_account('recipient@example.org') == other
    assert client.request == ('team_lookup', 'recipient@example.org')
    assert service.resolve_team_account('unregistered@example.org') is None
    client.lookup['ambiguous'] = [dict(user_id=other.user_id, username='Recipient', display_name='One'),
                                  dict(user_id=global_user().user_id, username='Other', display_name='Two')]
    with pytest.raises(ValueError, match='ambiguous'):
        service.resolve_team_account('ambiguous')
    service.work_offline()
    with pytest.raises(ValueError, match='Sign in online'):
        service.resolve_team_account('Recipient')


def test_invitation_cannot_be_claimed_from_schema_eight(tmp_path):
    owner = global_user('Owner')
    store = BatchStore.create(tmp_path / 'schema.piribatch',
        Definition(uuid4().hex, 'Team', Attribution.capture(owner)), user=owner)
    pending = PendingInvitation(uuid4().hex, 'future@example.org', 'reviewer', Attribution.capture(owner))
    store.update_members((), invitations=(pending,))
    raw = json.loads(encode(store.catalogue))
    raw['schema_version'] = 8
    with pytest.raises(ValueError, match='Legacy catalogue cannot claim invitations'):
        decode(json.dumps(raw).encode())


def test_project_open_invitation_asks_recipient_and_binds_verified_account(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    owner = global_user('Owner')
    store = BatchStore.create(tmp_path / 'accept.piribatch',
        Definition(uuid4().hex, 'Invited', Attribution.capture(owner)), user=owner)
    pending = PendingInvitation(uuid4().hex, 'demo@example.org', 'reviewer', Attribution.capture(owner))
    store.update_members((), invitations=(pending,))
    service = OnlineAuthenticationService(SessionState(tmp_path / 'auth' / 'state.json'),
        MemoryTokens(), FakeClient())
    recipient = service.sign_in('demo@example.org', 'password')
    coordinator = ApplicationCoordinator.__new__(ApplicationCoordinator)
    coordinator.authentication = service
    coordinator.window = SimpleNamespace(controller=SimpleNamespace(current_user=recipient))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Cancel)
    original = store.path.read_bytes()
    assert coordinator._claim_project_invitation(store.path, store.digest, store.catalogue) == 'cancel'
    assert store.path.read_bytes() == original
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    assert coordinator._claim_project_invitation(store.path, store.digest, store.catalogue) == 'claimed'
    assert BatchStore.open(store.path, user=recipient).permits('read')
    assert not BatchStore.open(store.path, user=recipient).visible_cases()


def test_pending_invitation_not_active_on_portable_import(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    pending = PendingInvitation(uuid4().hex, 'future@example.org', 'reviewer',
                                Attribution.capture(owner.current_user))
    store.update_members((), invitations=(pending,))
    store.assign_cases((case.case_id,), pending_invitation_id=pending.invitation_id)
    package = export_project(store, tmp_path / 'Invite.piribatchproject', owner.current_user)
    recipient = global_user('Importer')
    imported = import_project(package.root, tmp_path / 'imported.piribatch', recipient)
    assert imported.catalogue.invitations == ()
    assert imported.catalogue.case(case.case_id).pending_assignee_invitation_id is None
    assert imported.catalogue.case(case.case_id).reviewer_id is None
    assert decode((package.root / 'project/project.piribatch').read_bytes()).invitations == (pending,)
    assert decode((package.root / 'project/project.piribatch').read_bytes()).case(
        case.case_id).pending_assignee_invitation_id == pending.invitation_id


def test_portable_import_maps_creator_and_administrator_case_assignments(tmp_path):
    sender = setup_batch(tmp_path)
    creator_case = register(sender, tmp_path, 0)
    admin_case = register(sender, tmp_path, 1)
    store = sender.batch.store
    administrator = global_user('Administrator')
    store.update_members((Member(administrator, ('administrator',)),))
    store.assign_cases((creator_case.case_id,), reviewer_id=sender.current_user.user_id)
    store.assign_cases((admin_case.case_id,), reviewer_id=administrator.user_id)
    package = export_project(store, tmp_path / 'Assigned.piribatchproject', sender.current_user)
    importer, mapped_admin = global_user('Importer'), global_user('Mapped Administrator')
    imported = import_project(package.root, tmp_path / 'AssignedImport.piribatch', importer,
        user_mapping={administrator.user_id: mapped_admin.user_id},
        local_profiles=(mapped_admin,))
    assert imported.catalogue.case(creator_case.case_id).reviewer_id == importer.user_id
    assert imported.catalogue.case(admin_case.case_id).reviewer_id == mapped_admin.user_id
    assert imported.catalogue.members == (Member(mapped_admin, ('administrator',)),)


def test_portable_exact_uuid_suggested_only_for_verified_global_account(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    owner = global_user('Importer')
    source_owner = global_user('Source owner')
    reviewer = global_user('Exported name')
    legacy = UserIdentity('local:oldreviewer', reviewer.username)
    source = Definition(uuid4().hex, 'Portable', Attribution.capture(source_owner))
    from piriview.batch.models import Catalogue
    catalogue = Catalogue(source, members=(Member(reviewer, ('reviewer',)), Member(legacy, ('reviewer',))))
    receiving = UserIdentity(reviewer.user_id, 'Verified newer name')
    dialog = PortableProjectUsersDialog(catalogue, owner, (owner, receiving))
    assert dialog.choices[0].currentData() == receiving.user_id
    assert dialog.choices[1].currentData() == ''
    dialog.choices[1].setCurrentIndex(1)  # explicitly unassigned
    mapped = dialog.user_mapping()
    members, assignments = map_import_team(catalogue, owner, mapped, (owner, receiving))
    assert members == (Member(receiving, ('reviewer',)),) and assignments == {reviewer.user_id: reviewer.user_id}
    assert legacy.user_id not in mapped.values()
    visible = [item.text() for item in dialog.findChildren(QLabel)]
    visible += [choice.itemText(i) for choice in dialog.choices for i in range(choice.count())]
    assert all(identity.user_id not in text for text in visible
               for identity in (owner, reviewer, receiving))
    dialog.close()
    team = ProjectTeamDialog(catalogue, (owner, receiving))
    assert legacy in tuple(m.user for m in team.unresolved_members)
    assert legacy in team.users
    assert not team.choices[team.users.index(legacy)].isEnabled()
    team.table.selectRow(team.users.index(legacy))
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    team.remove_member()
    assert all(member.user != legacy for member in team.members())
    assert all(owner.user_id not in item.text() for item in
               (team.table.item(row, 0) for row in range(team.table.rowCount())))
    assert all(owner.user_id not in label.text() for label in team.findChildren(QLabel))
    team.close()


def test_portable_global_uuid_explicit_mapping_retains_history_and_secrets_out(tmp_path):
    sender = setup_batch(tmp_path)
    case = register(sender, tmp_path, 0)
    store = sender.batch.store
    old_checkpoint = store.catalogue.case(case.case_id).current
    reviewer = global_user('Reviewer')
    old_reviewer = UserIdentity('local:old-source', reviewer.username)
    store.update_members((Member(old_reviewer, ('reviewer',)),))
    store.assign_cases((case.case_id,), reviewer_id=old_reviewer.user_id)
    owner = global_user('Sender')
    store.migrate_legacy_identity(sender.current_user.user_id, owner,
        lambda uid: sender.current_user if uid == sender.current_user.user_id else None)
    store.migrate_legacy_identity(old_reviewer.user_id, reviewer,
        lambda uid: old_reviewer if uid == old_reviewer.user_id else None)
    package = export_project(store, tmp_path / 'Source.piribatchproject', owner)
    imported_owner = global_user('Importer')
    imported = import_project(package.root, tmp_path / 'Imported.piribatch', imported_owner,
        user_mapping={reviewer.user_id: reviewer.user_id},
        local_profiles=(reviewer,),
        expected_catalogue_sha256=package.manifest['source_catalogue_sha256'])
    assert imported.catalogue.definition.owner.user_id == imported_owner.user_id
    assert imported.catalogue.members == (Member(reviewer, ('reviewer',)),)
    assert imported.catalogue.case(case.case_id).reviewer_id == reviewer.user_id
    assert imported.catalogue.case(case.case_id).current == old_checkpoint
    assert imported.catalogue.identity_migrations == store.catalogue.identity_migrations
    assert not imported.permits('read', user=owner)
    assert imported.permits('read', user=reviewer, case_id=case.case_id)
    payload = (package.root / 'project/project.piribatch').read_bytes()
    assert b'password' not in payload and b'access_token' not in payload
    assert b'refresh_token' not in payload and b'hash_b64' not in payload


def test_standard_project_provenance_uses_global_saver_without_rewriting_creator():
    local = UserIdentity('local:creator', 'Creator')
    global_identity = global_user()
    old = ProjectProvenance.first_save(local)
    updated = old.saved_by(global_identity)
    assert updated.created_by == old.created_by
    assert updated.last_saved_by.user_id == global_identity.user_id
