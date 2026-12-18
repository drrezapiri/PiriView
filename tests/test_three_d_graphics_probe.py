"""Unsupported Windows graphics must report before VTK's native factory runs."""
import json
import pytest
from PySide6 import QtGui
from test_import_ui import app
from piriview.three_d.graphics_probe import desktop_context
from piriview.three_d import diagnostic, graphics_probe


@pytest.mark.parametrize('created', [False, True])
def test_failed_or_old_desktop_context_is_unavailable(app, monkeypatch, created):
    class OldContext:
        def setFormat(self, value):
            pass
        def create(self):
            return created
        def isValid(self):
            return created
        def isOpenGLES(self):
            return False
        def format(self):
            result = QtGui.QSurfaceFormat()
            result.setVersion(1, 1)
            return result
    monkeypatch.setattr(QtGui, 'QOpenGLContext', OldContext)
    kept_app, reason = desktop_context()
    assert kept_app is app and 'OpenGL 3.2' in reason
    assert ('1.1' in reason) == created


def test_windows_unavailable_writes_report_without_entering_vtk(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostic.sys, 'platform', 'win32')
    monkeypatch.setattr(graphics_probe, 'desktop_context', lambda: (None, 'No OpenGL 3.2'))
    def must_not_render(*args):
        pytest.fail('VTK must not be entered after failed graphics preflight')
    monkeypatch.setattr(diagnostic, 'check_rendering', must_not_render)
    assert diagnostic.main(['--check', '--output', str(tmp_path)]) == 2
    report = json.loads((tmp_path/'report.json').read_text())
    assert report['status'] == 'unavailable'
    assert report['stage'] == 'desktop_opengl_preflight'
