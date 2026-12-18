"""Deterministic Qt input delivery for offscreen Windows interaction tests."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication


def hover(widget, point):
    # QTest.mouseMove routes through the platform cursor. The offscreen Windows
    # plugin can suppress that notification (especially after window disposal).
    # Deliver the same no-button event through QApplication, never mutate cursor
    # state or invoke the product handler directly.
    QApplication.sendEvent(widget, QMouseEvent(
        QMouseEvent.Type.MouseMove, QPointF(point), QPointF(widget.mapToGlobal(point)),
        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
