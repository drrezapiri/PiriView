"""Application chrome colors. Medical canvases and overlay colors stay independent."""
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


class ThemeManager(QObject):
    changed = Signal()

    @property
    def is_dark(self):
        return bool(self._dark)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.choice = "system"
        self._dark = None
        QApplication.instance().setStyle("Fusion")
        QApplication.instance().styleHints().colorSchemeChanged.connect(self._system_changed)

    def _system_changed(self, _scheme):
        if self.choice == "system":
            self.apply(self.choice)

    def apply(self, choice):
        self.choice = choice
        app = QApplication.instance()
        dark = choice == "dark" or (choice == "system" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        if self._dark == dark:
            return
        self._dark = dark
        colors = (dict(window="#252b33", base="#171d24", alternate="#2e3743", text="#edf1f7",
                       muted="#a3aebc", border="#596676", hover="#374658", accent="#296b9f") if dark else
                  dict(window="#eff2f6", base="#ffffff", alternate="#e4eaf1", text="#202c3c",
                       muted="#627082", border="#9ba7b5", hover="#d4e6f6", accent="#23699c"))
        palette = QPalette()
        for role, color in ((QPalette.ColorRole.Window, colors["window"]),
                (QPalette.ColorRole.Base, colors["base"]), (QPalette.ColorRole.AlternateBase, colors["alternate"]),
                (QPalette.ColorRole.Button, colors["window"]), (QPalette.ColorRole.WindowText, colors["text"]),
                (QPalette.ColorRole.Text, colors["text"]), (QPalette.ColorRole.ButtonText, colors["text"]),
                (QPalette.ColorRole.ToolTipBase, colors["base"]), (QPalette.ColorRole.ToolTipText, colors["text"]),
                (QPalette.ColorRole.Highlight, colors["accent"]), (QPalette.ColorRole.HighlightedText, "#ffffff"),
                (QPalette.ColorRole.Link, "#75c0ff" if dark else "#155b93"),
                (QPalette.ColorRole.Light, "#78899e" if dark else "#ffffff"),
                (QPalette.ColorRole.Midlight, colors["alternate"]),
                (QPalette.ColorRole.Mid, colors["border"]),
                (QPalette.ColorRole.Dark, colors["border"]),
                (QPalette.ColorRole.Shadow, "#10151b" if dark else "#627082"),
                (QPalette.ColorRole.BrightText, "#ffffff"),
                (QPalette.ColorRole.PlaceholderText, colors["muted"])):
            palette.setColor(role, QColor(color))
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
            palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors["muted"]))
        app.setPalette(palette)
        app.setStyleSheet("""
            QToolTip { color: %(text)s; background: %(base)s; border: 1px solid %(border)s; padding: 5px; }
            QMenu, QMenuBar { color: %(text)s; background: %(window)s; }
            QMenu::item:selected, QMenuBar::item:selected { background: %(accent)s; color: white; }
            QToolButton, QPushButton { border: 1px solid %(border)s; border-radius: 3px; padding: 4px 6px; }
            QToolButton:hover, QPushButton:hover { background: %(hover)s; }
            QToolButton:checked, QPushButton:checked { background: %(accent)s; color: white; border-color: %(accent)s; }
            QToolButton:disabled, QPushButton:disabled { color: %(muted)s; }
            QToolButton:checked:disabled, QPushButton:checked:disabled { background: %(alternate)s; border-color: %(border)s; }
            QPushButton[batchAddReady="true"]:enabled { background: %(accent)s; color: white; border-color: %(accent)s; font-weight: 600; }
            QPushButton[batchAddReady="true"]:disabled { background: %(alternate)s; border-color: %(border)s; }
            QLineEdit, QComboBox, QTreeWidget, QListWidget, QTableWidget,
            QTextEdit, QPlainTextEdit {
                background: %(base)s; color: %(text)s; border: 1px solid %(border)s; border-radius: 2px; }
            QLineEdit, QComboBox { padding: 4px; }
            QLineEdit:focus, QComboBox:focus { border-color: %(accent)s; }
            QComboBox QAbstractItemView { background: %(base)s; color: %(text)s; selection-background-color: %(accent)s; selection-color: white; }
            QHeaderView::section { background: %(alternate)s; color: %(text)s; border: 1px solid %(border)s; padding: 4px; }
            QGroupBox { border: 1px solid %(border)s; border-radius: 3px; margin-top: 10px; padding-top: 8px; }
            QGroupBox::title { subcontrol-origin: margin; left: 8px; }
            QFrame#toolbarGroup { border: 1px solid %(border)s; border-radius: 3px; }
            QFrame#toolbarGroup QToolButton { border: 0; border-radius: 0; padding: 5px; }
            QFrame#toolbarGroup QToolButton[panelOpen="true"] { background: %(accent)s; color: white; }
            QFrame#idBar { background: %(alternate)s; border-bottom: 1px solid %(border)s; }
            QFrame#attachedPanel { background: %(window)s; border: 1px solid %(border)s; }
            QFrame#attachedPanel QLabel, QFrame#idBar QLabel { background: transparent; border: 0; }
            QFrame#paletteSelector { background: %(alternate)s; border-bottom: 2px solid %(border)s; border-radius: 5px; }
            QToolButton[paletteButton="true"] { border-width: 2px; border-radius: 6px; padding: 5px; }
            QSplitter::handle { background: %(border)s; }
            QLabel[muted="true"] { color: %(muted)s; }
            QToolButton[fusion="true"] { border-bottom: 2px solid #9572c1; }
        """ % colors)
        self.changed.emit()


def application_theme():
    app = QApplication.instance()
    manager = app.findChild(ThemeManager)
    if manager is None:
        manager = ThemeManager(app)
    return manager
