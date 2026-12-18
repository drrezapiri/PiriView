"""Public entry points, local ownership and opt-in collaboration, without a backend."""
import json
from pathlib import Path
import socket
from uuid import uuid4

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from piriview import main as entry
from piriview.authentication.local import local_identity
from piriview.authentication.online import OnlineAuthenticationService, SessionState
from piriview.authentication.provider import AccountProvider
from piriview.batch.models import Definition, Member, PendingInvitation
from piriview.batch.portable_project import check_copy_access
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution, UserIdentity
from piriview.ai.engine_installation import LocalNNUNetInstallation
from test_online_auth import FakeClient, MemoryTokens
from test_project_ui import populate


def provider(letter="x"):
    return AccountProvider(letter * 20, "sb_" + "publishable_" + "A" * 24)


def service(path, operator, client):
    return OnlineAuthenticationService(SessionState(path / "state.json"), MemoryTokens(),
                                       client=client, provider=operator)


def batch(path, user):
    return BatchStore.create(path, Definition(uuid4().hex, "Demo", Attribution.capture(user)), user=user)


@pytest.mark.parametrize("configured", [False, True])
def test_local_start_save_reopen_without_network(tmp_path, monkeypatch, configured):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / "edition"
    root.mkdir()
    if configured:
        (root / "account.json").write_text(json.dumps(vars(provider())))
    def forbidden(*args, **kwargs):
        pytest.fail("Local startup touched a network or credential service")
    for obj, name in [(socket, "getaddrinfo"), (socket.socket, "connect"),
                      (entry, "KeyringTokenStore"), (AccountProvider, "client")]:
        monkeypatch.setattr(obj, name, forbidden)
    app.setQuitOnLastWindowClosed(False)
    coordinator = entry.ApplicationCoordinator(app, root)
    assert coordinator.start()
    app.processEvents()
    window = coordinator.window
    try:
        assert window.isVisible() and coordinator.authentication is None
        assert window.controller.current_user == local_identity(root / "local")
        assert window.controller.current_user.device_local
        assert window.legacy_migrate is window.invitation_claim is window.verify_pending_assignment is None
        assert "no account" in window.viewer_status.user_label.text()
        assert window.ai_runtime.root.is_relative_to(root / "local")
        assert window.ai_registry.root.is_relative_to(root / "local")
        install = LocalNNUNetInstallation(window.ai_runtime, "local_nnunet")
        assert install.default_directory.is_relative_to(root / "local")
        populate(window, tmp_path / "generated.nii")
        target = tmp_path / "workspace.piriview"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(target), ""))
        assert window.project_actions.save()
        doc, _ = window.controller.read_project(target)
        assert doc.project_provenance.created_by.user_id == coordinator.local_user.user_id
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(target), ""))
        monkeypatch.setattr(window.project_actions, "_review", lambda *a: QMessageBox.StandardButton.Discard)
        window.project_actions.open()
        assert window.controller.projects.provenance == doc.project_provenance
        assert not (root / "accounts").exists()
        assert not (root / "auth").exists()
    finally:
        window._departure_reviewed = True
        window.close()
        app.setQuitOnLastWindowClosed(False)


def test_device_identity_does_not_trust_project_or_replace_damaged_seed(tmp_path):
    local = local_identity(tmp_path / "one")
    assert local_identity(tmp_path / "one") == local
    assert local_identity(tmp_path / "two").user_id != local.user_id
    seed = tmp_path / "one" / "identity.seed"
    seed.write_text("invalid")
    with pytest.raises(ValueError):
        local_identity(tmp_path / "one")
    assert seed.read_text() == "invalid"


def test_device_only_owns_its_local_batch(tmp_path):
    local = local_identity(tmp_path / "one")
    store = batch(tmp_path / "own.piribatch", local)
    assert BatchStore.open(store.path, user=local).permits("admin")
    check_copy_access(store.catalogue, local)
    with pytest.raises(ValueError, match="permission denied"):
        BatchStore.open(store.path, user=local_identity(tmp_path / "two"))
    with pytest.raises(ValueError, match="signed-in"):
        store.update_members(())


def test_device_cannot_open_claim_remap_or_adopt_protected_batch(tmp_path):
    local = local_identity(tmp_path / "device")
    owner = UserIdentity(str(uuid4()), local.username)
    store = batch(tmp_path / "protected.piribatch", owner)
    store.update_members((Member(local, ("administrator",)),))
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match="permission denied"):
        BatchStore.open(store.path, user=local)
    assert not store.permits("admin", user=local)
    with pytest.raises(ValueError):
        check_copy_access(store.catalogue, local)
    with pytest.raises(ValueError):
        store.claim_invitation(local, lambda: (local, "demo@example.org"))
    assert store.path.read_bytes() == before


def test_standalone_entry_cannot_open_managed_checkpoint(tmp_path):
    from piriview.app.controller import ViewerController
    for folder in ("project.piribatch.cases", "copy.piribatchproject", ".piriassignments"):
        with pytest.raises(ValueError, match="authorized Batch"):
            ViewerController._standalone_path(tmp_path / folder / "a.piriview")


def test_account_subject_and_email_invitation_are_service_bound(tmp_path):
    client = FakeClient()
    a = service(tmp_path / "a", provider(), client)
    b = service(tmp_path / "b", provider("y"), client)
    one = a.sign_in("demo@example.org", "dummy")
    two = b.sign_in("demo@example.org", "dummy")
    assert len({client.user_id, one.user_id, two.user_id}) == 3
    assert a.known_accounts() == (one,)
    assert a.work_offline() == one
    with pytest.raises(ValueError):
        a.verified_invitation_recipient()
    assert a.restore() == "online"
    store = batch(tmp_path / "shared.piribatch", one)
    with pytest.raises(ValueError, match="permission denied"):
        BatchStore.open(store.path, user=two)
    check_copy_access(store.catalogue, one)
    with pytest.raises(ValueError, match="project administrator"):
        check_copy_access(store.catalogue, two)
    store.update_members((), invitations=(PendingInvitation(
        uuid4().hex, "demo@example.org", "reviewer", Attribution.capture(one)),))
    with pytest.raises(ValueError, match="another account service"):
        store.claim_invitation(two, b.verified_invitation_recipient)
    peer = service(tmp_path / "peer", provider(), FakeClient())
    recipient = peer.sign_in("demo@example.org", "dummy")
    store.claim_invitation(recipient, peer.verified_invitation_recipient)
    assert BatchStore.open(store.path, user=recipient).permits("read")
    assert not store.permits("admin", user=recipient)
    with pytest.raises(ValueError, match="project administrator"):
        check_copy_access(store.catalogue, recipient)
    assert store.catalogue.definition.owner.user_id == one.user_id
    a.sign_out()
    assert not a.offline_eligible


def test_inert_template_and_strict_settings(tmp_path):
    with pytest.raises(ValueError):
        AccountProvider.read(Path(__file__).parents[1] / "account.example.json")
    path = tmp_path / "account.json"
    valid = vars(provider())
    path.write_text(json.dumps(valid))
    assert AccountProvider.read(path) == provider()
    for change in ({"project": "https://example.org"}, {"publishable_key": "privileged"},
                   {"url": "https://example.org"}, {"project": "x/" * 10}):
        path.write_text(json.dumps({**valid, **change}))
        with pytest.raises(ValueError):
            AccountProvider.read(path)


def test_identity_switch_closes_runtime_and_returns_to_local(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    c = entry.ApplicationCoordinator(app, tmp_path)
    c._open_local()
    local_root = c.window.ai_runtime.root
    a = service(tmp_path / "test", provider(), FakeClient())
    account = a.sign_in("demo@example.org", "dummy")
    def enter():
        c.authentication = a
        assert c._open_account(account)
    monkeypatch.setattr(c, "_enter_accounts", enter)
    c._logout()
    assert c.window.controller.current_user == account
    assert c.window.ai_runtime.root != local_root
    assert c.window.ai_runtime.profile_id == account.user_id
    c._logout()
    assert c.window.controller.current_user == c.local_user
    assert c.window.ai_runtime.root == local_root
    assert not a.offline_eligible
    c.window.close()
    app.setQuitOnLastWindowClosed(False)


def test_previous_offline_state_cannot_follow_a_replaced_session(tmp_path):
    auth = service(tmp_path, provider(), FakeClient())
    account = auth.sign_in("demo@example.org", "dummy")
    assert auth.work_offline() == account
    saved = auth.tokens.get()
    auth.tokens.put("replacement", "different")
    assert not auth.offline_eligible
    with pytest.raises(ValueError):
        auth.work_offline()
    auth.tokens.put(*saved)
    assert auth.offline_eligible
    other = OnlineAuthenticationService(auth.state, auth.tokens, client=FakeClient(),
                                        provider=provider("z"))
    assert not other.offline_eligible
    auth.sign_out()
    assert not auth.offline_eligible
