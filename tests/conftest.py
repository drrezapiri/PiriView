"""Release requested Qt deletions at the same lifetime boundary as GUI tests."""

import sys

import pytest


@pytest.fixture(autouse=True)
def drain_requested_qt_deletions():
    widgets = sys.modules.get("PySide6.QtWidgets")
    app = widgets.QApplication.instance() if widgets else None
    existing = set(app.topLevelWidgets()) if app else set()
    yield
    # Keep headless imports headless. Manual processEvents loops do not process
    # DeferredDelete as QApplication.exec does. Retained closed fixture windows
    # otherwise accumulate and make global theme polishing quadratic.
    widgets = sys.modules.get("PySide6.QtWidgets")
    if widgets is None or widgets.QApplication.instance() is None:
        return
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # Closing a QWidget only hides it. Several older fixtures use
    # close() without deleteLater(); their C++ children otherwise survive until
    # QApplication exits and every later stylesheet change polishes them again.
    # Higher-scope fixture windows exist before this fixture and stay untouched.
    from shiboken6 import isValid
    app = widgets.QApplication.instance()
    roots = [window for window in app.topLevelWidgets()
             if isValid(window) and window not in existing and window.parentWidget() is None]
    for window in roots:
        # Closing one root may synchronously delete an attached/transient root.
        if isValid(window):
            assert window.close(), "Test-owned window refused teardown"
            if isValid(window):
                window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any(isValid(window) for window in roots), "Test-owned Qt windows leaked"
