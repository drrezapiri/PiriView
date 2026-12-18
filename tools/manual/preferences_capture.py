"""Capture the three preferences pages with fresh in-memory application defaults."""
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication
from piriview.preferences.models import ApplicationPreferences
from piriview.ui.preferences_dialog import PreferencesDialog
from piriview.ui.theme import application_theme


def photograph(destination):
    destination.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    application_theme().apply('dark')
    page = PreferencesDialog(ApplicationPreferences(), lambda draft: None)
    page.resize(565, 615)
    page.show()
    for i, name in enumerate(('display', 'measurements', 'statistics')):
        page.tabs.setCurrentIndex(i)
        app.processEvents()
        page.grab().save(str(destination / ('prefs-' + name + '.png')))
    page.reject()


if __name__ == '__main__':
    photograph(Path(sys.argv[1]))

