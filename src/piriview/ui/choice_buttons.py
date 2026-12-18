"""Exclusive, directly visible alternatives using one presentation selection."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QToolButton, QWidget
from piriview.ui.icons import set_button_icon


class ChoiceButtons(QWidget):
    currentIndexChanged = Signal(int)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self.options = tuple(options)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        for index, (label, value, icon, short) in enumerate(self.options):
            button = QToolButton()
            button.setText(short or label)
            button.setToolTip(label)
            button.setCheckable(True)
            set_button_icon(button, icon, icon_only=not short)
            button.setAccessibleName(label)
            button.setMinimumSize(30, 30)
            self.group.addButton(button, index)
            self.buttons.append(button)
            row.addWidget(button)
        self.group.idClicked.connect(self.currentIndexChanged)
        self.buttons[0].setChecked(True)

    def count(self):
        return len(self.options)

    def currentData(self):
        return self.itemData(self.group.checkedId())

    def itemData(self, index):
        return self.options[index][1] if 0 <= index < self.count() else None

    def findData(self, value):
        return next((i for i, item in enumerate(self.options) if item[1] == value), -1)

    def setCurrentIndex(self, index):
        if index == -1:
            self.group.setExclusive(False)
            for button in self.buttons:
                button.setChecked(False)
            self.group.setExclusive(True)
            return
        if 0 <= index < self.count() and index != self.group.checkedId():
            self.buttons[index].setChecked(True)
            self.currentIndexChanged.emit(index)

    def set_option_enabled(self, index, enabled):
        self.buttons[index].setEnabled(enabled)
