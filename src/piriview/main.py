from __future__ import annotations

import sys
import tempfile
import sqlite3
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QSplashScreen, QInputDialog, QLineEdit

from piriview.ui.main_window import MainWindow
from piriview.preferences import JsonPreferencesStore, PreferencesService
from piriview.authentication import AccountStore, AuthenticationService
from piriview.authentication.local import local_identity
from piriview.authentication.provider import AccountProvider
from piriview.authentication.online import OnlineAuthenticationService, SessionState, KeyringTokenStore
from piriview.ai.registry import LocalModelRegistry, RegistryError
from piriview.ai.runtime import RuntimeJobService
from piriview.ui.login import LoginDialog, AuthenticationTask
from piriview.ui.splash import splash_pixmap
from piriview.ui.help import application_version


class ApplicationCoordinator(QObject):
    """Start locally and enter an independently configured account on request."""

    def __init__(self, app, config):
        super().__init__()
        self.app = app
        self.root = Path(config)
        self.window = None
        self.authentication = None
        self.legacy_accounts = AuthenticationService(AccountStore(self.root / "auth" / "users.json"))
        self.local_user = local_identity(self.root / "local")

    def _profile(self, config):
        self.config = config
        self.preferences = PreferencesService(JsonPreferencesStore(config / "preferences.json"))
        self.ai_registry = None
        self.ai_registry_warning = ""
        try:
            self.ai_registry = LocalModelRegistry(config)
            self.ai_registry.recover()
        except (OSError, RegistryError, ValueError, sqlite3.Error) as error:
            self.ai_registry_warning = f"AI model registry unavailable: {error}"

    def start(self):
        self.app.setQuitOnLastWindowClosed(False)
        QTimer.singleShot(0, self._open_local)
        return True

    def _open_local(self):
        self.authentication = None
        self._profile(self.root / "local")
        if not self._open_viewer(self.local_user):
            self.app.quit()

    def _connect(self):
        path = self.root / "account.json"
        if not path.is_file():
            QMessageBox.information(self.window, "Optional collaboration",
                f"Local tools work without an account. To enable sign-in, configure {path} "
                "using account.example.json and your independent service.")
            return
        try:
            self._provider = AccountProvider.read(path)
        except (ValueError, OSError):
            QMessageBox.warning(self.window, "Optional collaboration",
                                "Check the project reference and publishable key in account.json.")
            return
        # The usual workspace, Batch and AI departure checks run before switching.
        self.window.request_logout()

    def _enter_accounts(self):
        provider = self._provider
        directory = self.root / "accounts" / provider.namespace
        try:
            self.authentication = OnlineAuthenticationService(
                SessionState(directory / "online_state.json"), KeyringTokenStore(directory),
                provider=provider)
            self._startup_task = AuthenticationTask(self.authentication.restore, self)
            self._startup_task.completed.connect(self._restored)
            self._startup_task.start()
            return
        except Exception:
            QMessageBox.warning(None, "Optional collaboration",
                                "The account service could not start. Returning to local mode.")
        self._open_local()

    def _restored(self, result, error):
        self._startup_task.deleteLater()
        self._startup_task = None
        if result == "online":
            opened = self._open_account(self.authentication.current_user)
        else:
            opened = self._show_login(network_unavailable=result == "unavailable")
        if not opened:
            self._open_local()

    def _show_login(self, *, network_unavailable=False):
        self.app.setQuitOnLastWindowClosed(False)
        try:
            dialog = LoginDialog(self.authentication, f"PiriView {application_version()}")
        except (RuntimeError, OSError) as error:
            QMessageBox.critical(None, "PiriView account error", str(error))
            return False
        if network_unavailable:
            dialog._message("Cannot check the saved session. Check your connection, or work offline.")
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        user = dialog.authenticated_user
        dialog.deleteLater()
        if not accepted or user is None:
            return False
        return self._open_account(user)

    def _open_account(self, user):
        if user is None or user != self.authentication.current_user:
            return False
        self._profile(self.root / "accounts" / self.authentication.provider.namespace / user.user_id)
        return self._open_viewer(user)

    def _open_viewer(self, user):
        try:
            pixmap = splash_pixmap(self.app.primaryScreen())
        except RuntimeError as error:
            QMessageBox.critical(None, "PiriView splash", str(error))
            return False
        splash = QSplashScreen(pixmap)
        splash.show()
        self.app.processEvents()
        runtime = None
        runtime_warning = ""
        try:
            runtime = RuntimeJobService(self.config, user.user_id)
        except (OSError, RegistryError, ValueError, sqlite3.Error) as error:
            runtime_warning = f"AI runtime diagnostics unavailable: {error}"
        auth = self.authentication
        local = auth is None
        if local and user != self.local_user:
            raise ValueError("The local session cannot open an account identity.")
        self.window = MainWindow(self.preferences, user, ai_registry=self.ai_registry, ai_runtime=runtime,
            local_profiles=(lambda: (user,)) if local else lambda: auth.known_accounts(),
            resolve_team_account=None if local else lambda handle: auth.resolve_team_account(handle),
            legacy_migrate=None if local else self._migrate_legacy_project,
            invitation_claim=None if local else self._claim_project_invitation,
            verify_pending_assignment=None if local else auth.verified_invitation_recipient,
            assignment_workspace_root=self.config / ".piriassignments",
            runtime_factory=lambda user_id: RuntimeJobService(self.config, user_id),
            connect_account=self._connect if local else None)
        self.window.logout_requested.connect(self._logout)
        self.window.show()
        splash.finish(self.window)
        splash.deleteLater()
        self.app.setQuitOnLastWindowClosed(True)
        if self.ai_registry_warning:
            self.window.statusBar().showMessage(self.ai_registry_warning)
        elif runtime_warning:
            self.window.statusBar().showMessage(runtime_warning)
        return True

    def _claim_project_invitation(self, path, expected_digest, catalogue):
        """Offer a pending email invitation only to its signed-in recipient."""
        from piriview.batch.models import normalized_invitation_email
        profile = self.authentication.current_profile
        online = self.authentication.current_user
        if (profile is None or self.authentication.offline or online is None
                or online != self.window.controller.current_user):
            return 'none'
        email = normalized_invitation_email(profile.email.strip())
        matches = [i for i in catalogue.invitations if i.email == email and i.accepted_by is None]
        if not matches:
            return 'none'
        invitation = matches[0]
        if QMessageBox.question(self.window, 'Accept project invitation?',
                f'The project Administrator invited your verified email as {invitation.role.title()}. '
                'Accept this role for your PiriView account? The project will record your account identity.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return 'cancel'
        from piriview.batch.storage import BatchStore
        store = BatchStore.open(path)
        if store.digest != expected_digest:
            raise ValueError('The project changed while accepting the invitation; reopen it.')
        store.claim_invitation(online, self.authentication.verified_invitation_recipient)
        return 'claimed'

    def _migrate_legacy_project(self, path, expected_digest, catalogue):
        """Collect explicit consent and prove one exact old ID for this project."""
        online = self.authentication.current_user
        if getattr(self.authentication, "offline", False) or online is None or online != self.window.controller.current_user:
            raise ValueError('Sign in to your PiriView account before migrating a project')
        candidates = {catalogue.definition.owner.user_id}
        candidates.update(member.user.user_id for member in catalogue.members)
        profiles = [p for p in self.legacy_accounts.local_profiles()
                    if p.user_id in candidates and p.user_id.startswith("local:") and not p.device_local]
        if not profiles:
            raise ValueError('Legacy project access is unresolved. The old local credential record is unavailable on this computer.')
        names = [p.username for p in profiles]
        if len({name.casefold() for name in names}) != len(names):
            raise ValueError('Legacy profile names are ambiguous; migration cannot proceed safely.')
        name, accepted = QInputDialog.getItem(
            self.window, 'Migrate legacy project', 'Choose the old profile you own:',
            names, 0, False)
        if not accepted:
            return False
        selected = next(p for p in profiles if p.username == name)
        password, accepted = QInputDialog.getText(
            self.window, 'Migrate legacy project', 'Old local profile password:',
            QLineEdit.EchoMode.Password)
        if not accepted:
            return False
        if QMessageBox.question(self.window, 'Bind project identity?',
                'Bind the selected old profile to your signed-in PiriView account for this project? '
                'Current project roles and assignments will move to your account. '
                'Earlier authorship will remain unchanged.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return False
        from piriview.batch.storage import BatchStore
        store = BatchStore.open(path)
        if store.digest != expected_digest:
            raise ValueError('The project changed during migration; reopen it before trying again.')
        store.migrate_legacy_identity(selected.user_id, online,
            lambda source_id: self.legacy_accounts.verify_legacy_id(source_id, password))
        return True

    def _logout(self):
        previous = self.window
        if previous is not None and not previous.stop_ai_jobs():
            return
        self.app.setQuitOnLastWindowClosed(False)
        if previous is not None:
            previous.statistics_worker.close()
        self.window = None
        switching_to_account = self.authentication is None
        if not switching_to_account:
            self.authentication.sign_out()
        self.legacy_accounts.logout()
        if previous is not None:
            previous.ai_palette.shutdown()
            previous.hide()
            previous.deleteLater()
        if switching_to_account:
            self._enter_accounts()
        else:
            self._open_local()


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    # QStandardPaths uses these two stable names for existing profiles.
    app.setOrganizationName("PiriView Community")
    app.setApplicationName("PiriView Community")
    app.setApplicationDisplayName("PiriView")
    config = Path(
        QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppConfigLocation
        )
    )
    scratch = Path(QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.CacheLocation)) / "temporary"
    scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
    tempfile.tempdir = str(scratch)
    try:
        coordinator = ApplicationCoordinator(app, config)
    except (OSError, ValueError) as error:
        QMessageBox.critical(None, "PiriView local profile", str(error))
        return 1
    if not coordinator.start():
        return 0
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
