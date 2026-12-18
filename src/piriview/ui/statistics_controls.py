"""Compact presentation controls for Statistics setup."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QToolButton, QMenu, QWidgetAction,
    QListWidget, QListWidgetItem, QSizePolicy)


class Section(QWidget):
    toggled = Signal(bool)

    def __init__(self, title, expanded=True, parent=None):
        super().__init__(parent)
        self.title, self.summary = title, ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.header = QToolButton()
        self.header.setCheckable(True)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.header.setAccessibleName(title)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(3, 2, 3, 4)
        self.body_layout.setSpacing(4)
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        self.header.toggled.connect(self._toggle)
        self.header.setChecked(expanded)
        self._toggle(expanded)

    def _toggle(self, expanded):
        self.body.setVisible(expanded)
        self.header.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.set_summary(self.summary)
        self.toggled.emit(expanded)

    def set_summary(self, summary):
        self.summary = summary
        text = self.title + (' · ' + summary if summary else '')
        self.header.setText(text)
        self.header.setToolTip(text + '\nExpand or collapse')


class RegionSelector(QToolButton):
    changed = Signal()

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setAccessibleName(title)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(26)
        menu = QMenu(self)
        self.items = QListWidget()
        self.items.setMinimumSize(240, 140)
        self.items.setMaximumHeight(280)
        self.items.setAccessibleName(title)
        action = QWidgetAction(menu)
        action.setDefaultWidget(self.items)
        menu.addAction(action)
        self.setMenu(menu)
        self.items.itemChanged.connect(self._changed)
        self._changed()

    def set_choices(self, choices, selected=()):
        self.items.blockSignals(True)
        self.items.clear()
        for identity, title in choices:
            item = QListWidgetItem(title)
            item.setData(Qt.ItemDataRole.UserRole, identity)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if identity in selected else Qt.CheckState.Unchecked)
            self.items.addItem(item)
        self.items.blockSignals(False)
        self._summary()

    def selected(self):
        return tuple(self.items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.items.count())
                     if self.items.item(i).checkState() == Qt.CheckState.Checked)

    def _summary(self):
        names = [self.items.item(i).text() for i in range(self.items.count())
                 if self.items.item(i).checkState() == Qt.CheckState.Checked]
        short = names[0].split(' · ')[-1] if names else 'None'
        self.setText(short + (f' +{len(names)-1}' if len(names) > 1 else ''))
        self.setToolTip('\n'.join(names) if names else 'Select one or more regions')

    def _changed(self):
        self._summary()
        self.changed.emit()
