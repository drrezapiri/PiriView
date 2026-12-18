"""Deterministic AUTH-AB account and UI contracts; never contact Supabase."""
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import httpx
import pytest
from PySide6.QtWidgets import QApplication, QDialog

from piriview.authentication.online import (
    INVALID_CREDENTIALS, OnlineAuthenticationService, ProfileRequired,
    SessionState, normalize_username,
)
from piriview.ui.login import LoginDialog, login_background_path


class MemoryTokens:
    def __init__(self):
        self.value = None
        self.proof_key = None
    def get(self):
        return self.value
    def put(self, access, refresh):
        self.value = (access, refresh)
    def clear(self):
        self.value = None
    def offline_key(self):
        return self.proof_key
    def put_offline_key(self, key):
        self.proof_key = key


class FakeClient:
    def __init__(self):
        self.auth = self
        self.functions = self
        self.user_id = str(uuid4())
        self.email_confirmed = True
        self.request = None
        self.response = NS(session=NS(access_token='access-secret', refresh_token='refresh-secret'))
        self.data = {'id': self.user_id, 'username': 'Demo', 'display_name': 'Demo User'}
        self.failure = None
        self.missing_profile = False
        self.lookup = {}
        self._lookup_candidate = None
    def sign_up(self, data):
        self.request = ('signup', data)
    def verify_otp(self, data):
        self.request = ('otp', data)
        return self.response
    def resend(self, data):
        self.request = ('resend', data)
    def sign_in_with_password(self, data):
        self.request = ('email', data)
        if self.failure:
            raise self.failure
        return self.response
    def invoke(self, name, data):
        self.request = (name, data)
        if self.failure:
            raise self.failure
        return {'access_token': 'access-secret', 'refresh_token': 'refresh-secret'}
    def set_session(self, access, refresh):
        self.request = ('session', (access, refresh))
        if self.failure:
            raise self.failure
        return self.response
    def get_user(self, access):
        return NS(user=NS(id=self.user_id, email='demo@example.org',
                          email_confirmed_at='2026-09-26' if self.email_confirmed else None))
    def table(self, name):
        assert name == 'profiles'
        return self
    def rpc(self, name, params):
        assert name == 'resolve_team_account' and set(params) == {'candidate'}
        self._lookup_candidate = params['candidate'].casefold()
        return self
    def select(self, columns):
        assert columns == 'id,username,display_name'
        return self
    def eq(self, key, value):
        assert key == 'id' and value == self.user_id
        return self
    def single(self):
        return self
    def execute(self):
        if self._lookup_candidate is not None:
            candidate, self._lookup_candidate = self._lookup_candidate, None
            self.request = ('team_lookup', candidate)
            if self.failure:
                raise self.failure
            return NS(data=self.lookup.get(candidate, []))
        return NS(data=[] if self.missing_profile else self.data)
    def insert(self, data):
        self.data = data
        self.missing_profile = False
        self.request = ('complete', data)
        return self
    def reset_password_email(self, email):
        self.request = ('recover', email)
    def update_user(self, data):
        self.request = ('update', data)
    def sign_out(self):
        self.request = ('signout', None)


@pytest.fixture
def context(tmp_path):
    client, tokens = FakeClient(), MemoryTokens()
    state = SessionState(tmp_path / 'auth' / 'online_state.json')
    return OnlineAuthenticationService(state, tokens, client), client, tokens, state


def test_new_install_has_no_offline_bypass(context):
    service, _, _, _ = context
    assert not service.offline_eligible and service.current_user is None
    with pytest.raises(ValueError, match='First authentication requires'):
        service.work_offline()


def test_fabricated_or_copied_cache_cannot_enable_offline(context):
    service, client, tokens, state = context
    service.sign_in('demo@example.org', 'secret')
    assert service.offline_eligible
    tokens.proof_key = None
    assert not service.offline_eligible
    with pytest.raises(ValueError, match='First authentication requires'):
        service.work_offline()
    tokens.proof_key = '00' * 32
    assert not service.offline_eligible


def test_username_normalization_and_server_uniqueness_contract():
    assert normalize_username('  DeMo ') == 'demo'
    for invalid in ('', 'a@b', 'a\nb'):
        with pytest.raises(ValueError):
            normalize_username(invalid)
    sql = (Path(__file__).parents[1] / 'supabase/migrations/202609260001_profiles.sql').read_text()
    assert 'unique index profiles_username_normalized_unique' in sql
    assert 'lower(btrim(username))' in sql and 'enable row level security' in sql


def test_signup_verification_and_state_never_persist_credentials(context):
    service, client, tokens, state = context
    service.sign_up('Demo User', 'Demo', 'demo@example.org', 'private password')
    assert client.request == ('signup', {'email': 'demo@example.org', 'password': 'private password',
        'options': {'data': {'username': 'Demo', 'display_name': 'Demo User'}}})
    assert not service.offline_eligible
    service.resend_verification()
    assert client.request == ('resend', {'type': 'signup', 'email': 'demo@example.org'})
    assert service.verify_signup('123456').user_id == client.user_id
    assert client.request == ('otp', {'email': 'demo@example.org', 'token': '123456', 'type': 'email'})
    assert service.offline_eligible and tokens.value == ('access-secret', 'refresh-secret')
    content = state.path.read_text()
    for secret in ('private password', '123456', 'access-secret', 'refresh-secret'):
        assert secret not in content
    assert json.loads(content)['verified_profile']['user_id'] == client.user_id


def test_email_username_login_and_generic_failures(context):
    service, client, _, _ = context
    service.sign_in('demo@example.org', 'secret')
    assert client.request == ('email', {'email': 'demo@example.org', 'password': 'secret'})
    service.sign_in('  DeMo  ', 'secret')
    assert client.request == ('session', ('access-secret', 'refresh-secret'))
    client.failure = ValueError('private backend detail')
    with pytest.raises(ValueError, match=INVALID_CREDENTIALS):
        service.sign_in('missing', 'bad')


def test_unverified_auth_does_not_enable_offline(context):
    service, client, tokens, _ = context
    client.email_confirmed = False
    with pytest.raises(ValueError, match='Verify your email'):
        service.sign_in('demo@example.org', 'secret')
    assert tokens.get() is None and not service.offline_eligible


def test_pre_migration_verified_account_completes_profile(context):
    service, client, tokens, _ = context
    client.missing_profile = True
    with pytest.raises(ProfileRequired):
        service.sign_in('demo@example.org', 'secret')
    assert not service.offline_eligible and tokens.get() is None
    identity = service.complete_profile('Demo User', 'Demo')
    assert identity.user_id == client.user_id
    assert client.request == ('complete', {'id': client.user_id, 'username': 'Demo',
                                         'display_name': 'Demo User'})
    assert service.offline_eligible


def test_restore_offline_network_failure_and_signout(context):
    service, client, tokens, _ = context
    assert service.restore() == 'login'
    service.sign_in('demo@example.org', 'secret')
    assert service.restore() == 'online'
    client.failure = httpx.ConnectError('network down')
    assert service.restore() == 'unavailable'
    assert service.work_offline().user_id == client.user_id
    service.sign_out()
    assert tokens.get() is None and service.current_user is None
    assert not service.offline_eligible
    with pytest.raises(ValueError):
        service.work_offline()


def test_invalid_session_clears_vault_and_shows_login(context):
    service, client, tokens, _ = context
    tokens.put('expired', 'invalid')
    client.failure = ValueError('invalid refresh token')
    assert service.restore() == 'login' and tokens.get() is None


def test_recovery_otp_and_password_update(context):
    service, client, tokens, _ = context
    service.request_recovery('demo@example.org')
    assert client.request == ('recover', 'demo@example.org')
    service.reset_password('654321', 'a new password')
    assert client.request == ('update', {'password': 'a new password'})
    assert service.current_user is None and tokens.get() is None
    assert service.sign_in('demo@example.org', 'a new password').user_id == client.user_id


def test_login_background_and_offline_button_visibility(context):
    app = QApplication.instance() or QApplication([])
    service, client, _, _ = context
    dialog = LoginDialog(service, 'PiriView test')
    dialog.show(); app.processEvents()
    assert login_background_path() and not dialog.background._source.isNull()
    assert not dialog.offline_button.isVisible()
    assert all(client.user_id not in w.text() for w in dialog.findChildren(__import__('PySide6.QtWidgets', fromlist=['QLabel']).QLabel))
    dialog.close()
    service.sign_in('demo@example.org', 'secret')
    dialog = LoginDialog(service, 'PiriView test')
    dialog.show(); app.processEvents()
    assert dialog.offline_button.isVisible()
    dialog.close()


def test_legacy_batch_unlock_keeps_exact_local_id_then_restores_online(tmp_path):
    from piriview.app.controller import ViewerController
    from piriview.batch.models import Definition
    from piriview.batch.storage import BatchStore
    from piriview.core.provenance import Attribution, UserIdentity
    from piriview.navigation.service import NavigationService

    local = UserIdentity('local:legacy-owner', 'Old owner')
    online = UserIdentity(str(uuid4()), 'New account')
    path = tmp_path / 'old.piribatch'
    BatchStore.create(path, Definition(uuid4().hex, 'Old', Attribution.capture(local)), user=local)
    viewer = ViewerController(NavigationService(), user=online)
    with pytest.raises(ValueError, match='permission denied'):
        viewer.batch.open(path)
    viewer.batch.begin_legacy_project(local)
    store = viewer.batch.open(path)
    viewer.batch.attach(store)
    assert viewer.current_user == local and viewer.batch.store.permits('admin')
    viewer.batch.detach()
    assert viewer.current_user == online and viewer.batch.store is None
    with pytest.raises(ValueError, match='permission denied'):
        BatchStore.open(path, user=online)


def test_new_online_provenance_uses_supabase_uuid(context, tmp_path):
    from piriview.core.provenance import ProjectProvenance
    service, client, _, _ = context
    user = service.sign_in('demo@example.org', 'secret')
    provenance = ProjectProvenance.first_save(user)
    assert provenance.created_by.user_id == client.user_id
    assert provenance.last_saved_by.user_id == client.user_id
    legacy = tmp_path / 'auth' / 'users.json'
    legacy.write_text('{"legacy":"untouched"}')
    service.sign_out()
    assert legacy.read_text() == '{"legacy":"untouched"}'


def test_auth_boundary_has_no_medical_upload_contract():
    root = Path(__file__).parents[1]
    online = (root / 'src/piriview/authentication/online.py').read_text()
    function = (root / 'supabase/functions/username-login/index.ts').read_text()
    assert not any(x in online for x in ('piriview.batch', 'piriview.imaging', 'piriview.project', 'DICOM', 'NIfTI'))
    assert not any(x in function for x in ('storage.upload', '.piribatch', 'pixel_data', 'segmentations'))
    assert 'SUPABASE_SECRET_KEYS' not in online


def test_legacy_runtime_switch_keeps_ai_owner_in_sync():
    from piriview.core.provenance import UserIdentity
    from piriview.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    class FakeRuntime:
        def __init__(self, user_id):
            self.profile_id = user_id
        def configuration(self):
            return None
        def invalidate_predictions(self):
            return None
    online = UserIdentity(str(uuid4()), 'Online')
    local = UserIdentity('local:existing', 'Legacy')
    window = MainWindow(user=online, ai_runtime=FakeRuntime(online.user_id),
                        runtime_factory=FakeRuntime)
    window.stop_ai_jobs = lambda: True
    assert window.switch_account_runtime(local.user_id)
    assert window.ai_runtime.profile_id == local.user_id
    assert window.ai_palette.runtime_service is window.ai_runtime
    assert window.switch_account_runtime(online.user_id)
    assert window.ai_runtime.profile_id == online.user_id
    window.close()


def test_supplied_splash_resolves_unchanged_and_scales_without_cropping():
    import hashlib
    from piriview.ui.splash import splash_asset_path, splash_pixmap
    app = QApplication.instance() or QApplication([])
    path = splash_asset_path()
    assert path is not None
    assert hashlib.sha256(path.read_bytes()).hexdigest() == (
        'd4a395dfdc42805b810401d60dd9e64a9949db337b41ecfc1614ff7befc8706d')
    scaled = splash_pixmap(app.primaryScreen())
    assert not scaled.isNull()
    assert scaled.width() <= 1448 and scaled.height() <= 1086
    assert abs(scaled.width() / scaled.height() - 1448 / 1086) < 0.01
    assert login_background_path().name == 'piriview_login_background_v307.png'


def test_splash_is_shown_before_viewer_construction(monkeypatch, tmp_path):
    from piriview import main as entry
    events = []
    viewer_options = {}

    class Splash:
        def __init__(self, pixmap):
            events.append('splash created')
        def show(self):
            events.append('splash shown')
        def finish(self, window):
            events.append('splash finished')
        def deleteLater(self):
            pass

    class Window:
        def __init__(self, *args, **kwargs):
            events.append('viewer created')
            viewer_options.update(kwargs)
            self.logout_requested = NS(connect=lambda callback: None)
        def show(self):
            events.append('viewer shown')

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(entry, 'QSplashScreen', Splash)
    monkeypatch.setattr(entry, 'MainWindow', Window)
    monkeypatch.setattr(entry, 'RuntimeJobService', lambda *args: object())
    coordinator = entry.ApplicationCoordinator.__new__(entry.ApplicationCoordinator)
    coordinator.app = app
    coordinator.config = tmp_path
    coordinator.preferences = object()
    coordinator.ai_registry = None
    coordinator.ai_registry_warning = ''
    coordinator.legacy_accounts = NS(local_profiles=lambda: ())
    verify_recipient = lambda: None
    coordinator.authentication = NS(verified_invitation_recipient=verify_recipient)
    user = NS(user_id=str(uuid4()))
    assert coordinator._open_viewer(user)
    assert viewer_options['verify_pending_assignment'] is verify_recipient
    assert viewer_options['assignment_workspace_root'] == tmp_path / '.piriassignments'
    assert events == ['splash created', 'splash shown', 'viewer created',
                      'viewer shown', 'splash finished']
