"""Shared scalable symbols. Explicit action names; no font/emoji dependencies."""
from functools import lru_cache
from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QIcon, QIconEngine, QPainter, QPixmap, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QToolButton


_PATHS = {
    "path": '<path d="m3 18 5-12 8 10 5-12"/><circle cx="3" cy="18" r="2"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="16" r="2"/><circle cx="21" cy="4" r="2"/>',
    "curve": '<path d="M3 18C9-9 14 32 21 4"/><circle cx="3" cy="18" r="2"/><circle cx="21" cy="4" r="2"/>',
    "workspace": '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M2 8h20M14 8v13M5 12h6m-6 4h6m6-4h2m-2 4h2"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m-2 0h4"/><circle cx="12" cy="7" r=".7"/>',
    "brush": '<path d="m10 14 9-11 3 3-11 9M10 14c-6-3-4 6-8 7 7 2 12-1 9-6Z"/>',
    "eraser": '<path d="m3 14 11-11 8 8-10 10H9ZM7 10l8 8m-3 3h10"/>',
    "color": '<circle cx="12" cy="12" r="9"/><circle cx="8" cy="8" r="1"/><circle cx="16" cy="8" r="1"/><circle cx="7" cy="14" r="1"/><path d="M19 17h-7v4"/>',
    "elements": '<circle cx="6" cy="6" r="3"/><circle cx="17" cy="9" r="4"/><circle cx="8" cy="18" r="4"/>',
    "text": '<rect x="2" y="3" width="20" height="18" rx="2"/><path d="M7 8h10m-5 0v9m-3 0h6"/>',
    "arrow": '<path d="M4 20 20 4M10 4h10v10"/>',
    "cursor_value": '<path d="m3 3 10 8-5 1-2 5Z M14 15h7m-7 5h7"/><circle cx="18" cy="7" r="3"/>',
    "theme": '<circle cx="12" cy="12" r="7"/><path d="M12 5a7 7 0 0 0 0 14Z" fill="currentColor"/><path d="M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/>',
    "edit_contour": '<path d="m5 5 14 2-3 12-12-3Z"/><rect x="3" y="3" width="4" height="4"/><rect x="17" y="5" width="4" height="4"/><rect x="14" y="17" width="4" height="4"/><rect x="2" y="14" width="4" height="4"/>',
    "magnetic": '<path d="M4 3v10a8 8 0 0 0 16 0V3h-5v10a3 3 0 0 1-6 0V3ZM4 7h5m6 0h5"/>',
    "smart": '<path d="M4 6c5-7 16-3 17 5 1 8-14 13-18 5Z" stroke-dasharray="2 2"/><circle cx="11" cy="12" r="3"/><path d="M11 6v3m0 6v3M5 12h3m6 0h3"/>',
    "circle": '<circle cx="12" cy="12" r="9"/><path d="M12 12h9"/><circle cx="12" cy="12" r="1"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="10" ry="6"/><path d="M12 6v12M2 12h20" stroke-dasharray="2 2"/>',
    "polygon": '<path d="m4 4 14-1 3 13-12 5-6-8Z"/><circle cx="4" cy="4" r="2"/><circle cx="21" cy="16" r="2"/>',
    "freehand": '<path d="M5 5c-5 4-3 14 3 15 3 2 3-5 8-3 7 2 7-7 2-10-3 2-4-8-8-3Z"/>',
    "up": '<path d="m6 15 6-6 6 6"/>',
    "left": '<path d="m15 6-6 6 6 6"/>',
    "right": '<path d="m9 6 6 6-6 6"/>',
    "edit": '<path d="m4 16 12-12 4 4-12 12H4zM13 7l4 4"/>',
    'select': '<path d="m5 2 14 12-7 1-4 7Z"/>',
    'undo': '<path d="M3 10h11a7 7 0 0 1 0 14M3 10l6-6m-6 6 6 6"/>',
    'redo': '<path d="M21 10H10a7 7 0 0 0 0 14m11-14-6-6m6 6-6 6"/>',
    'layout_single': '<rect x="3" y="3" width="18" height="18" rx="1"/>',
    'layout_pair': '<rect x="3" y="3" width="18" height="18" rx="1"/><path d="M12 3v18"/>',
    'layout_four': '<rect x="3" y="3" width="18" height="18" rx="1"/><path d="M13 3v18m0-12h8m-8 6h8"/>',
    'layout_three': '<rect x="3" y="3" width="18" height="18" rx="1"/><path d="M12 3v18m0-9h9"/>',
    'axial': '<path d="m3 12 9-5 9 5-9 5Zm9-10v5m0 10v5"/>',
    'coronal': '<rect x="5" y="3" width="14" height="18"/><path d="M2 12h3m14 0h3"/>',
    'sagittal': '<path d="m9 3 6 3v15l-6-3ZM2 12h7m6 0h7"/>',
    'locator': '<rect x="3" y="3" width="18" height="18"/><path d="m3 17 18-10M12 3v18"/>',
    'slab': '<path d="m3 8 9-5 9 5-9 5ZM3 12l9 5 9-5M3 16l9 5 9-5"/>',
    'down': '<path d="m6 9 6 6 6-6"/>',
    'panel': '<rect x="3" y="3" width="18" height="18"/><path d="M15 3v18m-8-12 3 3-3 3"/>',
    'oblique': '<path d="m3 14 13-9 5 5-13 9ZM12 2v20M2 12h20"/>',
    'save': '<path d="M3 3h15l3 3v15H3ZM7 3v6h10V3M7 21v-8h10v8"/>',
    'screenshot': '<rect x="3" y="6" width="18" height="14" rx="2"/><path d="m8 6 2-3h4l2 3"/><circle cx="12" cy="13" r="4"/>',
    'preferences': '<path d="M4 5h16M4 12h16M4 19h16"/><circle cx="8" cy="5" r="2" fill="currentColor"/><circle cx="16" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="19" r="2" fill="currentColor"/>',
    'close': '<path d="m5 5 14 14M5 19 19 5"/>',
    'fit': '<path d="M9 3H3v6m12-6h6v6M3 15v6h6m6 0h6v-6"/><rect x="7" y="7" width="10" height="10" rx="1"/>',
    'zoom_in': '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6M7 10h6m-3-3v6"/>',
    'zoom_out': '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6M7 10h6"/>',
    'pan': '<path d="M12 2v20M2 12h20M8 6l4-4 4 4M8 18l4 4 4-4M6 8l-4 4 4 4m12-8 4 4-4 4"/>',
    'view': '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 12h18M12 3v18"/>',
    'pet': '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 17v-4m5 4V9m5 8V5"/>',
    'curtain': '<rect x="3" y="3" width="18" height="18" rx="1"/><path d="M12 2v20M6 6h3M6 10h3M6 14h3M6 18h3"/>',
    'window': '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 0 0 18Z" fill="currentColor"/>',
    'crosshair': '<circle cx="12" cy="12" r="6"/><path d="M12 1v8m0 6v8M1 12h8m6 0h8"/>',
    'segment': '<path d="M5 5c5-5 15-2 15 6 3 6-6 11-11 9-8 0-9-10-4-15Z" stroke-dasharray="3 2"/>',
    'fusion': '<rect x="2" y="2" width="13" height="13" rx="2"/><rect x="9" y="9" width="13" height="13" rx="2"/>',
    'measure': '<path d="m3 16 13-13 5 5L8 21Z M7 12l3 3m1-7 3 3m1-7 3 3"/>',
    'stats': '<path d="M3 2v19h19M7 17v-6m5 6V6m5 11V3"/>',
    'batch': '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 8h2m4 0h5M7 12h2m4 0h5m-11 5 2 2 4-4"/>',
    'assignment': '<rect x="4" y="4" width="16" height="18" rx="2"/><path d="M9 4V2h6v2M7 10l2 2 3-4m2 2h3M7 17l2 2 3-4m2 2h3"/>',
    '3d': '<path d="m12 2 9 5v10l-9 5-9-5V7Zm0 10 9-5M12 12 3 7m9 5v10"/>',
    'ai': '<path d="m12 2 3 7 7 3-7 3-3 7-3-7-7-3 7-3Z"/>',
    'link': '<path d="m9 15 6-6m-7 3-2 2a4 4 0 0 0 6 6l2-2m-4-12 2-2a4 4 0 0 1 6 6l-2 2"/>',
    'reset': '<path d="M4 10a8 8 0 1 1 1 8M4 3v7h7"/>',
    'flip': '<path d="M12 3v18M3 8h6M3 8l3-3M3 8l3 3M21 16h-6M21 16l-3-3M21 16l-3 3"/>',
    'clear': '<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 9v8m4-8v8"/>',
    'check': '<path d="m3 12 6 6L21 5"/>',
    'open': '<path d="M2 19V5h7l3 3h10l-3 11ZM2 19l4-8h16"/>',
    'expand': '<path d="M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6M3 3l6 6m6 6 6 6M21 3l-6 6M3 21l6-6"/>',
    'add': '<path d="M12 3v18M3 12h18"/>',
    'remove': '<path d="M3 12h18"/>',
    'copy': '<rect x="8" y="8" width="13" height="13" rx="1"/><path d="M16 8V3H3v13h5"/>',
    'combine': '<path d="M3 6h6l3 5 3-5h6M3 18h6l3-5 3 5h6"/><circle cx="12" cy="12" r="2"/>',
    'preview': '<path d="M2 12c5-10 15-10 20 0-5 10-15 10-20 0Z"/><circle cx="12" cy="12" r="3"/>',
    'user': '<circle cx="12" cy="8" r="4"/><path d="M4 22c0-5 3-8 8-8s8 3 8 8"/>',
    'login': '<path d="M10 4H4v16h6M14 8l4 4-4 4m-8-4h12"/>',
    'logout': '<path d="M14 4h6v16h-6M10 8l-4 4 4 4m8-4H6"/>',
    'eye': '<path d="M2 12c5-8 15-8 20 0-5 8-15 8-20 0Z"/><circle cx="12" cy="12" r="3"/>',
    'eye_off': '<path d="M3 3l18 18M2 12c2-3 4-5 7-6m5 0c3 1 6 3 8 6-1 2-3 4-5 5m-4 2c-5 0-8-3-11-7m7-3a4 4 0 0 0 6 6"/>',
    'rotate': '<path d="M20 8V3l-2 2a9 9 0 1 0 2 12M20 3h-5"/>',
    'video': '<rect x="2" y="5" width="14" height="14" rx="2"/><path d="m16 10 6-3v10l-6-3Z"/>',
}


class SymbolEngine(QIconEngine):
    """Resolve chrome colors at paint time, including already-open dialogs."""
    def __init__(self, name, color=None):
        super().__init__()
        self.name, self.color = name, color

    def clone(self):
        return SymbolEngine(self.name, self.color)

    def paint(self, painter, rect, mode, state):
        palette = QApplication.palette()
        group = QPalette.ColorGroup.Disabled if mode == QIcon.Mode.Disabled else QPalette.ColorGroup.Active
        role = QPalette.ColorRole.HighlightedText if state == QIcon.State.On or mode == QIcon.Mode.Selected else QPalette.ColorRole.ButtonText
        color = self.color or palette.color(group, role).name()
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
               f'fill="none" stroke="{color}" color="{color}" stroke-width="1.7" '
               'stroke-linecap="round" stroke-linejoin="round">' + _PATHS[self.name] + '</svg>')
        QSvgRenderer(QByteArray(svg.encode())).render(painter, rect)

    def pixmap(self, size, mode, state):
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, pixmap.rect(), mode, state)
        painter.end()
        return pixmap


@lru_cache(maxsize=100)
def symbol_icon(name: str, color: str | None = None) -> QIcon:
    if name not in _PATHS:
        raise KeyError(name)
    return QIcon(SymbolEngine(name, color))


def set_button_icon(button, name, *, icon_only=False, light=False):
    button.setIcon(symbol_icon(name, '#dbe4ef' if light else None))
    button.setIconSize(QSize(18, 18))
    button.setAccessibleName(button.text().replace('&', ''))
    if not button.toolTip():
        button.setToolTip(button.text())
    if isinstance(button, QToolButton):
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if icon_only else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
