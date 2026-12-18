"""Application window bounds are independent of persisted collage maximization."""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect
from piriview.ui.window_geometry import restore_window_size
from test_import_ui import app, viewer
from test_project_ui import populate


class DesktopWindow:
    """Native frame model with decorations and arbitrary monitor coordinates."""
    def __init__(self, available, scale=1):
        self.available = available
        self.frame = QRect(2300, -300, 1600, 1000)
        self.calls = []
        self.scale = scale

    def screen(self):
        return SimpleNamespace(availableGeometry=lambda: self.available,
                               devicePixelRatio=lambda: self.scale)

    def isMaximized(self): return False
    def isFullScreen(self): return False
    def frameGeometry(self): return QRect(self.frame)
    def geometry(self): return self.frame.adjusted(8, 30, -8, -8)

    def resize(self, w, h):
        self.calls.append(('resize', w, h))
        self.frame.setWidth(w + 16)
        self.frame.setHeight(h + 38)

    def move(self, x, y):
        self.calls.append(('move', x, y))
        self.frame.moveTo(x, y)


@pytest.mark.parametrize('available,scale', [
    (QRect(0, 0, 1920, 1040), 1),
    (QRect(0, 0, 1280, 680), 1.5),
    (QRect(-1280, 40, 1280, 680), 1.5),
    (QRect(1920, 0, 1600, 860), 2),
])
def test_large_saved_window_fits_current_logical_monitor(available, scale):
    window = DesktopWindow(available, scale)
    restore_window_size(window, (3840, 2160))
    assert available.contains(window.frame)
    assert window.geometry().size().toTuple() == (available.width()-16, available.height()-38)


def test_normal_size_and_position_preserved_when_already_visible():
    window = DesktopWindow(QRect(0, 0, 1920, 1040))
    window.frame.moveTo(100, 100)
    restore_window_size(window, (1000, 700))
    assert window.geometry().size().toTuple() == (1000, 700)
    assert window.frame.topLeft().toTuple() == (100, 100)


@pytest.mark.parametrize('mode', ['maximized', 'fullscreen', 'preserve'])
def test_window_state_does_not_resize_or_move(mode):
    window = DesktopWindow(QRect(0, 0, 1280, 720))
    window.isMaximized = lambda: mode == 'maximized'
    window.isFullScreen = lambda: mode == 'fullscreen'
    restore_window_size(window, (3840, 2160), preserve_window=mode == 'preserve')
    assert window.calls == []


@pytest.mark.parametrize('mode', ['normal', 'maximized', 'fullscreen', 'preserve'])
def test_actual_project_reopen_respects_application_state(viewer, app, tmp_path, monkeypatch, mode):
    populate(viewer, tmp_path/'image.nii')
    viewer._toggle_cell_maximized(2)
    state = replace(viewer.project_presentation(), window_size=(3840, 2160))
    path = tmp_path/'large-monitor.piriview'
    c = viewer.controller
    c.save_project(c.capture_project(state), path)
    document, resolver = c.read_project(path)
    prepared = c.prepare_project(document, resolver)
    if mode == 'maximized': viewer.showMaximized()
    elif mode == 'fullscreen': viewer.showFullScreen()
    app.processEvents()
    before = viewer.frameGeometry()
    nav = viewer.navigation.workspace_snapshot()
    # A current monitor in logical pixels; no physical-pixel conversion is used.
    available = QRect(0, 0, 1400, 900)
    monkeypatch.setattr(viewer, 'screen', lambda: SimpleNamespace(availableGeometry=lambda: available))
    if mode == 'preserve':
        viewer._restore_project_presentation(document.ui_state, preserve_window=True)
    else:
        c.commit_project(prepared, path, c.project_stamp())
    app.processEvents()
    assert viewer.workspace.maximized_cell_id == 2
    assert viewer.navigation.workspace_snapshot() == nav
    if mode == 'normal':
        assert available.contains(viewer.frameGeometry())
        viewer.resize(1200, 800)  # No persistent maximum-size constraint.
        assert viewer.width() == 1200
    else:
        assert viewer.frameGeometry() == before
    if mode == 'maximized': assert viewer.isMaximized()
    if mode == 'fullscreen': assert viewer.isFullScreen()
