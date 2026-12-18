"""Dismissible settings panels anchored to their toolbar button, with bounded size."""
from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea, QToolButton, QVBoxLayout, QWidget
from piriview.ui.icons import set_button_icon


class AttachedPanel(QFrame):
    opening = Signal()

    def __init__(self, title, content, anchor, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("attachedPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        self.anchor = anchor
        self.anchor.setCheckable(True)
        self.base_title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 10)
        header = QHBoxLayout()
        self.title = QLabel(title)
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.title, 1)
        self.close_button = QToolButton()
        self.close_button.setText("Close settings")
        set_button_icon(self.close_button, "close", icon_only=True)
        self.close_button.clicked.connect(self.hide)
        header.addWidget(self.close_button)
        layout.addLayout(header)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(content)
        self.scroll.setMinimumSize(0, 0)
        layout.addWidget(self.scroll)
        self.anchor.clicked.connect(self.toggle)
        self.content = content

    def set_target(self, cell_id):
        self.title.setText(self.base_title + (f" · View {cell_id + 1}" if cell_id is not None else ""))

    def toggle(self):
        if self.isVisible():
            self.hide()
        else:
            self.open()

    def open(self):
        self.opening.emit()
        point = self.anchor.mapToGlobal(QPoint(0, self.anchor.height()))
        screen = QGuiApplication.screenAt(point) or self.anchor.screen()
        area = screen.availableGeometry()
        width = min(max(310, self.content.minimumSizeHint().width() + 38), area.width() - 12)
        wanted = self.content.sizeHint().height() + 66
        below = area.bottom() - point.y() - 6
        above = self.anchor.mapToGlobal(QPoint(0, 0)).y() - area.top() - 6
        use_below = below >= min(wanted, 230) or below >= above
        height = max(100, min(wanted, below if use_below else above, area.height() - 12))
        x = max(area.left() + 6, min(point.x(), area.right() - width - 6))
        y = point.y() if use_below else self.anchor.mapToGlobal(QPoint(0, 0)).y() - height
        y = max(area.top() + 6, min(y, area.bottom() - height - 6))
        self.setGeometry(x, y, width, height)
        self.show()
        QApplication.instance().installEventFilter(self)
        self.raise_()
        self.anchor.setChecked(True)
        self.anchor.setProperty("panelOpen", True)
        self.anchor.style().unpolish(self.anchor)
        self.anchor.style().polish(self.anchor)
        self.setFocus()

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        self.anchor.setChecked(False)
        self.anchor.setProperty("panelOpen", False)
        self.anchor.style().unpolish(self.anchor)
        self.anchor.style().polish(self.anchor)
        super().hideEvent(event)

    def eventFilter(self, watched, event):
        # Combo-box lists are separate native popup windows, sometimes outside
        # this frame. Their QObject ancestry still belongs to our content.
        owner = watched
        while owner is not None:
            if owner is self:
                return super().eventFilter(watched, event)
            owner = owner.parent()
        if (self.isVisible() and event.type() == QEvent.Type.MouseButtonPress
                and isinstance(watched, QWidget) and watched is not self
                and not self.isAncestorOf(watched)
                and not self.frameGeometry().contains(event.globalPosition().toPoint())):
            self.hide()
            # A dismissal click must not also navigate the underlying image.
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)
