"""Product display names are independent of stable storage and upgrade keys."""
from pathlib import Path
import runpy
import tempfile

import pytest
from PySide6.QtWidgets import QApplication

from piriview import main, __version__
from piriview.ui.login import LoginDialog
from piriview.ui.help import application_version, read_page, GUIDE

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "packaging/windows"


def test_display_identity_preserves_profile(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    previous = app.organizationName(), app.applicationName(), app.applicationDisplayName()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(main.QStandardPaths, "writableLocation", lambda _: str(tmp_path))
    monkeypatch.setattr(main.ApplicationCoordinator, "__init__", lambda self, *args: main.QObject.__init__(self))
    monkeypatch.setattr(main.ApplicationCoordinator, "start", lambda self: False)
    try:
        assert main.main() == 0
        assert app.organizationName() == app.applicationName() == "PiriView Community"
        assert app.applicationDisplayName() == "PiriView"
        login = LoginDialog(type("Offline", (), {"offline_eligible": False})(), application_version())
        assert login.windowTitle() == "PiriView — Sign in"
        login.close()
    finally:
        app.setOrganizationName(previous[0])
        app.setApplicationName(previous[1])
        app.setApplicationDisplayName(previous[2])


@pytest.mark.parametrize("kind", ["nsis", "inno"])
def test_wizard_identity_and_filename(tmp_path, kind):
    build = runpy.run_path(str(DIST / "build.py"))
    payload = tmp_path / "payload"
    payload.mkdir()
    info = {"version": __version__, "revision": "a" * 40}
    setup = build["configure"](tmp_path, payload, info, kind)
    assert setup.name == "PiriView-Setup.exe" and not setup.exists()
    ext = "iss" if kind == "inno" else "nsh"
    meta = (tmp_path / ("metadata." + ext)).read_text("utf-8-sig")
    assert __version__ in meta and 'PiriView-Setup' in meta
    recipe = (tmp_path / ("setup.iss" if kind == "inno" else "setup.nsi")).read_text("utf-8-sig")
    assert "PiriViewCommunity_is1" in recipe and r"Programs\PiriView Community" in recipe
    assert "Shortcuts.ps1" in recipe and "PiriViewCommunityDesktop" in recipe
    assert (tmp_path / "identity" / ("community-" + kind + ".id")).read_text() == info["revision"]
    if kind == "nsis":
        assert 'Name "${TITLE}"' in recipe and '!define TITLE "PiriView"' in recipe
        assert 'Caption "PiriView Setup"' in recipe and 'UninstallCaption "Uninstall PiriView"' in recipe
        assert '"DisplayVersion" "${VERSION}"' in recipe
    else:
        setup_section = recipe.split("[Setup]", 1)[1].split("[Tasks]", 1)[0]
        keys = [line.partition("=")[0].strip().lower() for line in setup_section.splitlines()
                if "=" in line and not line.lstrip().startswith(";")]
        assert len(keys) == len(set(keys)), "Duplicate Inno Setup directive"
        for field in ("AppName", "AppVerName", "UninstallDisplayName"):
            assert field + "=PiriView" in recipe.splitlines()
        assert "AppId=PiriViewCommunity" in recipe and "AppVersion={#PVVersion}" in recipe


def test_shortcuts_validation_and_display_resources():
    links = (DIST / "Shortcuts.ps1").read_text()
    assert "$link.TargetPath -ne $Target" in links and "$link.Arguments -ne $Parameters" in links
    assert "$old.TargetPath -eq $launcher" in links and "Set-MenuLinks 'PiriView'" in links
    assert "'PiriView.lnk'" in links and "$oldName = 'PiriView Community'" in links
    assert "Shortcuts.ps1" in (DIST / "assemble.py").read_text()
    assert "PiriView-Setup.exe" in (DIST / "Build.ps1").read_text()
    validator = (DIST / "Validate-Installed-PiriView.ps1").read_text()
    assert "PiriViewCommunity_is1" in validator and r"PiriView Community\Diagnostics" in validator
    assert r"PiriView\PiriView.lnk" in (DIST / "Test-Lifecycle.ps1").read_text()
    for file in ("launcher.c", "launcher.rc"):
        assert "PiriView Community" not in (DIST / file).read_text()
    for page in ("FAQ.md", GUIDE, "docs/INSTALLATION.md", "docs/ACCOUNTS.md"):
        assert "PiriView Community" not in read_page(page)
    assert "PiriView-Setup.exe" in read_page("docs/INSTALLATION.md")
