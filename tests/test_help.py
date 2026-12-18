"""Offline Help, version, provenance and external navigation."""
import socket
import tomllib
from pathlib import Path

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

import piriview
from piriview.ui import help as help_ui
from piriview.ui.theme import application_theme


@pytest.fixture
def local_window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    def unexpected(*args):
        pytest.fail("Offline Help attempted a network or desktop request")
    monkeypatch.setattr(socket, "getaddrinfo", unexpected)
    monkeypatch.setattr(socket.socket, "connect", unexpected)
    monkeypatch.setattr(help_ui.QDesktopServices, "openUrl", unexpected)
    window = QMainWindow()
    window.resize(400, 300)
    window.show()
    yield window
    window.close()
    app.processEvents()


def test_menu_and_issue_consent(local_window, monkeypatch):
    menu = help_ui.add_help_menu(local_window)
    actions = {a.text(): a for a in menu.actions() if not a.isSeparator()}
    assert list(actions) == ["User Guide", "Frequently Asked Questions", "GitHub Repository",
                             "Report an Issue", "Cite PiriView", "License",
                             "Third-Party Notices", "About PiriView"]
    opened = []
    monkeypatch.setattr(help_ui.HelpDialog, "exec", lambda self: opened.append(self.page))
    monkeypatch.setattr(help_ui.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    warnings = []
    def cancel(parent, title, text, buttons, default):
        assert default == QMessageBox.StandardButton.Cancel
        warnings.append(text)
        return default
    monkeypatch.setattr(QMessageBox, "warning", cancel)
    for action in actions.values():
        action.trigger()
    assert opened == ["docs/USER_GUIDE.md", "FAQ.md", "https://github.com/drrezapiri/PiriView",
                      "CITATION.cff", "LICENSE", "THIRD_PARTY_NOTICES.md", "about"]
    for phrase in ("patient data", "identifiable screenshots", "credentials",
                   "sensitive project files", "security vulnerabilities", "private reporting",
                   "GitHub private vulnerability reporting when enabled", "ordinary bugs"):
        assert phrase in warnings[0]
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: QMessageBox.StandardButton.Open)
    actions["Report an Issue"].trigger()
    assert opened[-1] == "https://github.com/drrezapiri/PiriView/issues/new"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_local_documents_and_about(local_window, theme):
    manager = application_theme()
    previous = manager.choice
    manager.apply(theme)
    try:
        dialog = help_ui.HelpDialog(local_window, "about")
        dialog.show()
        QApplication.processEvents()
        assert local_window.screen().availableGeometry().contains(dialog.frameGeometry())
        text = dialog.reader.toPlainText()
        assert help_ui.DISCLAIMER in text
        assert "Copyright © 2026 Reza Piri" in text
        assert "GPL-3.0-only" in text
        assert "Version " + piriview.__version__ in text
        assert "logo" in dialog.reader.toHtml()
        for key in help_ui.PAGES:
            if key != "about":
                dialog.show_page(key)
                assert dialog.reader.toPlainText().strip()
                assert "Could not load" not in dialog.reader.toPlainText()
        dialog.show_page(help_ui.GUIDE)
        dialog.follow_link(QUrl("../FAQ.md"))
        assert "Can I work offline?" in dialog.reader.toPlainText()
        dialog.back.click()
        assert dialog.page == help_ui.GUIDE
        dialog.search.setText("Vascular Workspace")
        dialog.find_next()
        assert dialog.reader.textCursor().selectedText() == "Vascular Workspace"
        dialog.show_page(help_ui.NOTICES)
        dialog.follow_link(QUrl("licenses/Apache-2.0.txt"))
        assert "Apache License" in dialog.reader.toPlainText()
        dialog.show_page("LICENSE")
        assert "GNU GENERAL PUBLIC LICENSE" in dialog.reader.toPlainText()
        dialog.close()
    finally:
        manager.apply(previous)


def test_installed_version_and_citation(local_window, monkeypatch):
    version = help_ui.application_version()
    root = Path(__file__).resolve().parents[1]
    assert version == piriview.__version__ == tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    assert f'version: "{version}"' in help_ui.read_page(help_ui.CITATION)
    monkeypatch.setattr(help_ui.metadata, "version", lambda name: "test-build")
    dialog = help_ui.HelpDialog(local_window, "about")
    assert "Version test-build" in dialog.reader.toPlainText()
    dialog.follow_link(QUrl("CITATION.cff"))
    copied = []
    monkeypatch.setattr(type(QApplication.clipboard()), "setText", lambda self, text: copied.append(text))
    dialog.copy.click()
    assert copied == ["Piri R. PiriView (version test-build) [Software]. https://github.com/drrezapiri/PiriView"]


def test_resource_failure_and_recovery(local_window, monkeypatch):
    with pytest.raises(FileNotFoundError):
        help_ui.read_page("../LICENSE")
    with monkeypatch.context() as patch:
        def missing(key):
            raise FileNotFoundError(key)
        patch.setattr(help_ui, "read_page", missing)
        dialog = help_ui.HelpDialog(local_window, "FAQ.md")
        assert "Could not load Frequently Asked Questions" in dialog.reader.toPlainText()
    dialog.show_page("LICENSE")
    assert "GNU GENERAL PUBLIC LICENSE" in dialog.reader.toPlainText()


def test_security_routes_and_inactive_fallback(local_window):
    policy = help_ui.read_page("SECURITY.md")
    assert help_ui.ISSUES in policy
    assert help_ui.REPOSITORY + "/security/advisories" in policy
    assert "If the button is absent, keep the details private" in policy
    assert "Report a vulnerability" in policy
    for page in ("FAQ.md", help_ui.GUIDE, "CONTRIBUTING.md", "SECURITY.md"):
        assert "GitHub private vulnerability reporting" in help_ui.read_page(page)


def test_installed_branding_integrity():
    from hashlib import sha256
    from importlib.resources import files
    from PySide6.QtGui import QImage
    from piriview.ui.login import BACKGROUND_NAME
    from piriview.ui.splash import SPLASH_NAME

    assets = files("piriview").joinpath("assets")
    for name, size, digest in (
        (BACKGROUND_NAME, (1040, 620), "fbc07970ef04f64a04080b5518721bde060e1789b22bac1ec751dba2d5e37a49"),
        (SPLASH_NAME, (1448, 1086), "d4a395dfdc42805b810401d60dd9e64a9949db337b41ecfc1614ff7befc8706d"),
    ):
        data = assets.joinpath(name).read_bytes()
        assert sha256(data).hexdigest() == digest
        image = QImage.fromData(data)
        assert not image.isNull()
        assert (image.width(), image.height()) == size
