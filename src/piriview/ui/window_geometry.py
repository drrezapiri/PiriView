"""Screen-local application window restoration (Qt logical pixels)."""
from PySide6.QtWidgets import QApplication


def restore_window_size(window, saved_size, *, preserve_window=False):
    """Restore a normal window without importing another monitor's bounds."""
    if preserve_window or window.isMaximized() or window.isFullScreen():
        return
    screen = window.screen() or QApplication.primaryScreen()
    if screen is None:
        return  # No authoritative desktop bounds yet.
    available = screen.availableGeometry()
    if available.isEmpty():
        return
    # QWidget sizes exclude native decorations; availableGeometry includes the
    # usable frame area and already accounts for scaling and taskbars.
    frame, client = window.frameGeometry(), window.geometry()
    border_width = max(0, frame.width() - client.width())
    border_height = max(0, frame.height() - client.height())
    window.resize(min(saved_size[0], max(1, available.width() - border_width)),
                  min(saved_size[1], max(1, available.height() - border_height)))
    frame = window.frameGeometry()
    x = max(available.left(), min(frame.x(), available.right() - frame.width() + 1))
    y = max(available.top(), min(frame.y(), available.bottom() - frame.height() + 1))
    # Top-level QWidget.move uses the frame's top-left, unlike geometry().
    if (x, y) != (frame.x(), frame.y()):
        window.move(x, y)
