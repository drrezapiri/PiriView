"""Online account entry using the original PiriView login background."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import QRect, Qt, QThread, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget, QStackedWidget,
)

from piriview.authentication.online import OnlineAuthenticationService, ProfileRequired
from piriview.ui.icons import set_button_icon


BACKGROUND_NAME = "piriview_login_background_v307.png"


def login_background_path() -> Path | None:
    """Resolve source, wheel and PyInstaller layouts without a working-directory dependency."""
    roots = []
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        roots.extend((Path(bundle) / "piriview" / "assets", Path(bundle) / "assets"))
    roots.append(Path(__file__).resolve().parent.parent / "assets")
    executable = Path(getattr(sys, "executable", "") or ".")
    roots.append(executable.resolve().parent / "assets")
    for root in roots:
        candidate = root / BACKGROUND_NAME
        if candidate.is_file():
            return candidate
    return None


class LoginBackground(QWidget):
    """Paint the supplied artwork edge-to-edge, preserving its aspect ratio."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("loginBackground")
        path = login_background_path()
        self.background_path = path
        self._source = QPixmap(str(path)) if path is not None else QPixmap()
        self._scaled = QPixmap()

    def _refresh(self) -> None:
        if self._source.isNull() or self.width() < 1 or self.height() < 1:
            self._scaled = QPixmap()
            return
        self._scaled = self._source.scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )

    def resizeEvent(self, event) -> None:
        self._refresh()
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if self._scaled.isNull():
            self._refresh()
        if self._scaled.isNull():
            painter.fillRect(self.rect(), Qt.GlobalColor.black)
            return
        x = max(0, (self._scaled.width() - self.width()) // 2)
        y = max(0, (self._scaled.height() - self.height()) // 2)
        painter.drawPixmap(self.rect(), self._scaled, QRect(x, y, self.width(), self.height()))


class AuthenticationTask(QThread):
    completed = Signal(object, object)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            self.completed.emit(self.operation(), None)
        except Exception as error:
            self.completed.emit(None, error)


class CurrentPageStack(QStackedWidget):
    """Let the card fit the visible form instead of a hidden longer form."""

    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()


class LoginDialog(QDialog):
    """Account screens; all network calls run outside the Qt GUI thread."""

    def __init__(self, authentication: OnlineAuthenticationService, app_version: str, parent=None):
        super().__init__(parent)
        self.authentication = authentication
        self.authenticated_user = None
        self.task = None
        self.mode = "sign_in"
        self.setObjectName("PiriViewLoginDialog")
        self.setWindowTitle("PiriView — Sign in")
        self.setModal(True)
        self.resize(1080, 720)
        self.setMinimumSize(900, 700)
        shell = QVBoxLayout(self)
        shell.setContentsMargins(0, 0, 0, 0)
        self.background = LoginBackground(self)
        shell.addWidget(self.background)
        overlay = QHBoxLayout(self.background)
        overlay.setContentsMargins(42, 24, 42, 24)
        overlay.addStretch(3)
        panel = QWidget(self.background)
        panel.setObjectName("loginPanel")
        panel.setMinimumWidth(380)
        panel.setMaximumWidth(455)
        panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.addStretch(1)
        self.card = QFrame(panel)
        self.card.setObjectName("loginCard")
        card = QVBoxLayout(self.card)
        card.setContentsMargins(32, 16, 32, 16)
        card.setSpacing(5)
        eyebrow = QLabel("PIRIVIEW ACCOUNT")
        eyebrow.setObjectName("loginEyebrow")
        card.addWidget(eyebrow)
        self.title = QLabel()
        self.title.setObjectName("loginTitle")
        card.addWidget(self.title)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("loginSubtitle")
        self.subtitle.setWordWrap(True)
        card.addWidget(self.subtitle)
        version = QLabel(app_version)
        version.setObjectName("loginVersion")
        card.addWidget(version)
        self.pages = CurrentPageStack()
        card.addWidget(self.pages)
        self.fields = {}
        for name, specs in (
            ("sign_in", (("identifier", "Email or username", False), ("password", "Password", True))),
            ("create", (("display_name", "Display name", False), ("username", "Username", False),
                        ("email", "Email", False), ("new_password", "Password", True),
                        ("confirm", "Confirm password", True))),
            ("verify", (("code", "Verification code", False),)),
            ("forgot", (("recovery_email", "Email", False),)),
            ("reset", (("recovery_code", "Recovery code", False),
                       ("reset_password", "New password", True),
                       ("reset_confirm", "Confirm new password", True))),
            ("complete", (("complete_name", "Display name", False),
                          ("complete_username", "Username", False))),
        ):
            page = QWidget()
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 4, 0, 4)
            layout.setSpacing(4)
            for key, label, secret in specs:
                label_widget = QLabel(label)
                label_widget.setObjectName("loginFieldLabel")
                layout.addWidget(label_widget)
                if secret:
                    row = QHBoxLayout()
                    edit = QLineEdit()
                    edit.setEchoMode(QLineEdit.EchoMode.Password)
                    row.addWidget(edit)
                    toggle = QToolButton()
                    toggle.setCheckable(True)
                    toggle.setToolTip("Show password")
                    toggle.setAccessibleName("Show password")
                    set_button_icon(toggle, "eye", icon_only=True, light=True)
                    toggle.toggled.connect(lambda checked, field=edit: field.setEchoMode(
                        QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
                    row.addWidget(toggle)
                    layout.addLayout(row)
                else:
                    edit = QLineEdit()
                    layout.addWidget(edit)
                edit.setObjectName("login_" + key)
                edit.setAccessibleName(label)
                edit.returnPressed.connect(self._submit)
                self.fields[key] = edit
            self.pages.addWidget(page)
        self.message = QLabel()
        self.message.setObjectName("loginMessage")
        self.message.setWordWrap(True)
        card.addWidget(self.message)
        self.primary_button = QPushButton()
        self.primary_button.setObjectName("loginPrimary")
        self.primary_button.setDefault(True)
        set_button_icon(self.primary_button, "login", light=True)
        self.primary_button.clicked.connect(self._submit)
        card.addWidget(self.primary_button)
        self.secondary = QPushButton()
        self.secondary.setObjectName("loginMode")
        self.secondary.clicked.connect(self._secondary)
        card.addWidget(self.secondary)
        self.tertiary = QPushButton()
        self.tertiary.setObjectName("loginMode")
        self.tertiary.clicked.connect(self._tertiary)
        card.addWidget(self.tertiary)
        self.offline_button = QPushButton("Work offline")
        self.offline_button.setObjectName("loginMode")
        self.offline_button.setToolTip("Use the last verified account on this installation")
        self.offline_button.setAccessibleName("Work offline")
        set_button_icon(self.offline_button, "user", light=True)
        self.offline_button.clicked.connect(self._offline)
        card.addWidget(self.offline_button)
        self.exit_button = QPushButton("Exit")
        self.exit_button.setObjectName("loginExit")
        set_button_icon(self.exit_button, "close", light=True)
        self.exit_button.clicked.connect(self.reject)
        card.addWidget(self.exit_button)
        privacy = QLabel("Only account details are used for online authentication. Medical data stays local.")
        privacy.setObjectName("loginPrivacy")
        privacy.setWordWrap(True)
        card.addWidget(privacy)
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(44)
        shadow.setOffset(0, 10)
        shadow.setColor(Qt.GlobalColor.black)
        self.card.setGraphicsEffect(shadow)
        column.addWidget(self.card)
        column.addStretch(1)
        overlay.addWidget(panel, 2)
        self.setStyleSheet(self._style())
        self._mode("sign_in")

    def _mode(self, mode):
        self.mode = mode
        index = {"sign_in": 0, "create": 1, "verify": 2, "forgot": 3,
                 "reset": 4, "complete": 5}[mode]
        self.pages.setCurrentIndex(index)
        self.pages.updateGeometry()
        title, detail, action, second, third = {
            "sign_in": ("Welcome back", "Sign in to your medical imaging workspace.", "Sign in", "Create account", "Forgot password"),
            "create": ("Create account", "Verify your email with the code we send.", "Create account", "Back to sign in", ""),
            "verify": ("Verify your email", "Enter the code from your PiriView email.", "Verify", "Resend code", "Back to sign in"),
            "forgot": ("Reset password", "Enter your email to receive a recovery code.", "Send recovery code", "Back to sign in", ""),
            "reset": ("New password", "Enter the recovery code and your new password.", "Set password", "Back to sign in", ""),
            "complete": ("Complete account", "Your verified account needs a display name and username.", "Save profile", "Back to sign in", ""),
        }[mode]
        self.title.setText(title)
        self.subtitle.setText(detail)
        self.primary_button.setText(action)
        self.secondary.setText(second)
        self.tertiary.setText(third)
        self.secondary.setVisible(bool(second))
        self.tertiary.setVisible(bool(third))
        self.offline_button.setVisible(mode == "sign_in" and self.authentication.offline_eligible)
        self.message.clear()
        self.message.hide()

    def _secondary(self):
        if self.mode == "sign_in":
            self._mode("create")
        elif self.mode == "verify":
            self._run(self.authentication.resend_verification,
                      lambda _: self._message("A new verification code was requested."))
        else:
            if self.mode == "complete":
                self.authentication.cancel_profile()
            self._mode("sign_in")

    def _tertiary(self):
        self._mode("forgot" if self.mode == "sign_in" else "sign_in")

    def _message(self, value):
        self.message.setText(value)
        self.message.setVisible(bool(value))

    def _run(self, operation, success):
        if self.task is not None:
            return
        self.primary_button.setEnabled(False)
        self.secondary.setEnabled(False)
        self.tertiary.setEnabled(False)
        self.exit_button.setEnabled(False)
        self.task = AuthenticationTask(operation, self)
        def done(result, error):
            self.primary_button.setEnabled(True)
            self.secondary.setEnabled(True)
            self.tertiary.setEnabled(True)
            self.exit_button.setEnabled(True)
            task, self.task = self.task, None
            task.deleteLater()
            for key in ("password", "new_password", "confirm", "reset_password", "reset_confirm"):
                self.fields[key].clear()
            if error is not None:
                if isinstance(error, ProfileRequired):
                    self._mode("complete")
                    return
                message = (str(error) if isinstance(error, ValueError) else
                           "The account request could not be completed. Please try again.")
                if (not self.authentication.offline_eligible
                        and "Cannot reach PiriView accounts" in message):
                    message += " First authentication requires an internet connection."
                self._message(message)
            else:
                success(result)
        self.task.completed.connect(done)
        self.task.start()

    def reject(self):
        if self.task is None:
            super().reject()

    def _finish(self, user):
        self.authenticated_user = user
        self.accept()

    def _offline(self):
        try:
            self._finish(self.authentication.work_offline())
        except ValueError as error:
            self._message(str(error))

    def _submit(self):
        f = lambda key: self.fields[key].text()
        try:
            if self.mode == "sign_in":
                self._run(lambda: self.authentication.sign_in(f("identifier"), f("password")), self._finish)
            elif self.mode == "create":
                if f("new_password") != f("confirm"):
                    raise ValueError("Passwords do not match.")
                self._run(lambda: self.authentication.sign_up(f("display_name"), f("username"),
                    f("email"), f("new_password")), lambda _: self._mode("verify"))
            elif self.mode == "verify":
                self._run(lambda: self.authentication.verify_signup(f("code")), self._finish)
            elif self.mode == "forgot":
                self._run(lambda: self.authentication.request_recovery(f("recovery_email")),
                    lambda _: (self._mode("reset"), self._message("If that account exists, a recovery code was sent.")))
            elif self.mode == "reset":
                if f("reset_password") != f("reset_confirm"):
                    raise ValueError("Passwords do not match.")
                self._run(lambda: self.authentication.reset_password(f("recovery_code"),
                    f("reset_password")), lambda _: (
                        self.fields["recovery_code"].clear(),
                        self._mode("sign_in"),
                        self._message("Password changed. Sign in with your new password.")))
            elif self.mode == "complete":
                self._run(lambda: self.authentication.complete_profile(f("complete_name"),
                    f("complete_username")), self._finish)
        except ValueError as error:
            self._message(str(error))

    @staticmethod
    def _style() -> str:
        return """
        QDialog#PiriViewLoginDialog { background: #020a13; }
        QWidget#loginPanel { background: transparent; }
        QFrame#loginCard {
            background-color: rgba(4, 18, 33, 222);
            border: 1px solid rgba(85, 183, 255, 150);
            border-radius: 20px;
        }
        QLabel { background: transparent; color: #edf7ff; }
        QLabel#loginEyebrow { color: #54c9ff; font-size: 12px; font-weight: 700; letter-spacing: 2px; }
        QLabel#loginTitle { color: white; font-size: 30px; font-weight: 700; }
        QLabel#loginSubtitle { color: #bed2e5; font-size: 15px; }
        QLabel#loginVersion, QLabel#loginPrivacy { color: #7898b3; font-size: 12px; }
        QLabel#loginFieldLabel { color: #eaf4fc; font-size: 14px; font-weight: 600; padding-top: 3px; }
        QLabel#loginMessage { color: #ffb8b8; font-size: 13px; }
        QLineEdit {
            min-height: 39px; padding: 0 12px; color: #f7fbff; font-size: 15px;
            background-color: rgba(7, 30, 52, 205);
            border: 1px solid rgba(118, 165, 204, 155); border-radius: 8px;
            selection-background-color: #168ee8;
        }
        QLineEdit:hover { border-color: rgba(115, 199, 255, 205); }
        QLineEdit:focus { border: 1px solid #43b5ff; background-color: rgba(8, 37, 63, 225); }
        QToolButton {
            min-width: 39px; min-height: 39px; border-radius: 8px;
            border: 1px solid rgba(118, 165, 204, 155); background: rgba(7, 30, 52, 205);
        }
        QToolButton:hover, QToolButton:checked { border-color: #43b5ff; background: rgba(18, 73, 112, 225); }
        QPushButton { min-height: 34px; padding: 0 10px; border-radius: 8px; font-size: 15px; }
        QPushButton#loginPrimary {
            min-height: 43px; color: white; font-size: 15px; font-weight: 700;
            border: 1px solid #68c7ff;
            background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #168ee8,stop:1 #06a9cf);
        }
        QPushButton#loginPrimary:hover { border-color: white; background: #1aa8ef; }
        QPushButton#loginPrimary:pressed { background: #087bbb; }
        QPushButton#loginMode, QPushButton#loginExit {
            color: #b8cee0; border: none; background: transparent;
        }
        QPushButton#loginMode:hover, QPushButton#loginExit:hover { color: white; background: rgba(255,255,255,18); }
        """
