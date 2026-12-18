"""Local profile security and the login/logout presentation contract."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QDialog, QLabel

from piriview import __version__
from piriview.authentication import AccountStore, AuthenticationService
from piriview.core.provenance import UserIdentity
from piriview.ui.login import LoginDialog, login_background_path
from piriview.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_account_store_hashes_password_and_preserves_stable_identity(tmp_path):
    path = tmp_path / "accounts.json"
    service = AuthenticationService(AccountStore(path))
    created = service.create_user("Dr Demo", "correct horse")
    payload = json.loads(path.read_text(encoding="utf-8"))
    record = payload["users"]["dr demo"]
    assert "correct horse" not in path.read_text(encoding="utf-8")
    assert record["password_scheme"] == "pbkdf2_hmac_sha256"
    assert record["iterations"] >= 600_000 and record["user_id"] == created.user_id
    assert not service.authenticate("Dr Demo", "wrong password")
    restored = service.authenticate("  dr demo ", "correct horse")
    assert restored == created and service.current_user == created
    payload["users"]["dr demo"]["iterations"] = 10**12
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert service.authenticate("Dr Demo", "correct horse") is None
    payload["users"]["dr demo"]["iterations"] = 600_000
    path.write_text(json.dumps(payload), encoding="utf-8")
    service.logout()
    assert service.current_user is None and service.last_username() == "Dr Demo"
    if os.name != "nt":
        assert path.stat().st_mode & 0o077 == 0


def test_accounts_reject_duplicates_short_passwords_and_invalid_schema(tmp_path):
    service = AuthenticationService(AccountStore(tmp_path / "accounts.json"))
    with pytest.raises(ValueError, match="at least 8"):
        service.create_user("Alice", "short")
    service.create_user("Alice", "long enough")
    with pytest.raises(ValueError, match="already exists"):
        service.create_user(" alice ", "another long password")
    (tmp_path / "accounts.json").write_text('{"schema_version": 99}', encoding="utf-8")
    with pytest.raises(RuntimeError, match="invalid or uses an unsupported"):
        service.has_users()


def test_local_profile_directory_contains_only_enabled_public_identities(tmp_path):
    service = AuthenticationService(AccountStore(tmp_path / 'accounts.json'))
    alice = service.create_user('Alice', 'password-a')
    bob = service.create_user('Bob', 'password-b')
    assert service.local_profiles() == (alice, bob)
    payload = service.store.load()
    payload['users']['bob']['enabled'] = False
    service.store.save(payload)
    assert service.local_profiles() == (alice,)
    assert not hasattr(service.local_profiles()[0], 'password_hash')


def test_login_uses_supplied_art_and_right_side_card(app):
    class OnlineStub:
        offline_eligible = False
    dialog = LoginDialog(OnlineStub(), f"PiriView {__version__}")
    dialog.show()
    app.processEvents()
    assert login_background_path() is not None and not dialog.background._source.isNull()
    assert dialog.card.mapTo(dialog, QPoint()).x() > dialog.width() // 2
    assert not dialog.offline_button.isVisible()
    assert dialog.primary_button.text() == "Sign in"
    assert dialog.findChild(QLabel, "loginVersion").text() == f"PiriView {__version__}"
    dialog.close()


def test_username_and_logout_are_visible_in_viewer_chrome(app):
    window = MainWindow(user=UserIdentity("local:test-user", "Mina"))
    window.show()
    app.processEvents()
    assert window.viewer_status.user_label.text() == "Signed in: Mina"
    emitted = []
    window.logout_requested.connect(lambda: emitted.append(True))
    window.viewer_status.logout_button.click()
    assert emitted == [True]
    window.close()
