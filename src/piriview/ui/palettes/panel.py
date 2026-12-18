"""One palette selector with reusable pages and independent scroll positions."""

from piriview.ui.icons import set_button_icon
from piriview.ui.flow_layout import FlowLayout
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QLabel, QScrollArea,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)


class ToolPalettePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(240)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.target_label = QLabel("Selected cell: View 1")
        layout.addWidget(self.target_label)
        selector_frame = QFrame()
        selector_frame.setObjectName("paletteSelector")
        self.selector = FlowLayout(selector_frame, margin=4, spacing=4)
        self.selector.setContentsMargins(4, 5, 4, 7)
        self.selector.setSpacing(6)
        layout.addWidget(selector_frame)
        self.stack = QStackedWidget()
        self.stack.setMinimumSize(0, 0)
        layout.addWidget(self.stack, 1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        self.pages = {}
        self._regular_key = "segment"
        self._contextual_keys = set()
        self._contextual_return = {}

    def sizeHint(self):
        # Page contents must never move the canvas under an incoming image click.
        return QSize(300, 500)

    def add_palette(self, key, title, widget):
        if key in self.pages:
            raise ValueError(f"Palette already registered: {key}")
        button = QToolButton()
        button.setText(title)
        set_button_icon(button, key, icon_only=True)
        button.setFixedSize(42, 42)
        button.setIconSize(QSize(26, 26))
        button.setProperty("paletteButton", True)
        button.setCheckable(True)
        button.setToolTip(f"Open {title} palette")
        button.clicked.connect(lambda checked=False: self.select(key))
        index = len(self.pages)
        self.selector.addWidget(button)
        self.group.addButton(button)
        self.buttons[key] = button
        scroll = QScrollArea()
        scroll.setObjectName(f"palette_{key}")
        scroll.setMinimumSize(0, 0)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setWidget(widget)
        self.pages[key] = scroll
        self.stack.addWidget(scroll)
        if index == 0:
            self.select(key)

    def add_contextual_palette(self, key, title, widget):
        """Window-local content participates in the existing palette system."""
        self.add_palette(key, title, widget)
        self._contextual_keys.add(key)
        self.set_contextual_palette_available(key, False)

    def set_contextual_palette_available(self, key, available):
        if key not in self._contextual_keys:
            raise KeyError(f"Not a contextual palette: {key}")
        if not available and self.current_key() == key:
            previous = self._contextual_return.get(key, self._regular_key)
            if previous not in self.buttons or self.buttons[previous].isHidden():
                previous = self._regular_key
            self.select(previous)
        self.buttons[key].setVisible(bool(available))

    def add_pending_palette(self, key, title, description):
        page = QWidget()
        layout = QVBoxLayout(page)
        heading = QLabel(f"{title} — planned")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        heading.setToolTip(description)
        layout.addStretch(1)
        self.add_palette(key, title, page)
        self.buttons[key].setToolTip(f"{title}: tools have not been implemented yet")

    def select(self, key):
        if key in ({"batch"} | self._contextual_keys) and self.buttons[key].isHidden():
            return
        if key in self._contextual_keys and self.current_key() != key:
            self._contextual_return[key] = self.current_key()
        self.stack.setCurrentWidget(self.pages[key])
        self.buttons[key].setChecked(True)
        self.stack.setAccessibleName(self.buttons[key].text() + " palette")
        if key not in ({"batch", "assignment"} | self._contextual_keys):
            self._regular_key = key

    def set_batch_review_active(self, active):
        if "batch" not in self.buttons:
            return
        if not active and self.current_key() == "batch":
            self.show_regular_palette()
        self.buttons["batch"].setVisible(bool(active))

    def set_assignment_active(self, active):
        if "assignment" not in self.buttons:
            return
        if not active and self.current_key() == "assignment":
            self.show_regular_palette()
        self.buttons["assignment"].setVisible(bool(active))

    def show_regular_palette(self):
        self.select(self._regular_key)

    def current_key(self):
        return next(key for key, page in self.pages.items() if page is self.stack.currentWidget())

    def scroll_area(self, key):
        return self.pages[key]

    def set_target(self, cell_id):
        self.target_label.setText("Select a cell" if cell_id is None else f"Selected cell: View {cell_id + 1}")

    def reset(self):
        for page in self.pages.values():
            page.verticalScrollBar().setValue(0)
            page.horizontalScrollBar().setValue(0)
        self.select("segment")

    def presentation(self):
        # Live review and contextual workspace UI never become project palette IDs.
        transient = {"batch", "assignment"} | self._contextual_keys
        return {"palette": self._regular_key if self.current_key() in transient else self.current_key(),
                "palette_scrolls": {
                    key: (page.horizontalScrollBar().value(), page.verticalScrollBar().value())
                    for key, page in self.pages.items() if key not in transient}}

    def restore_presentation(self, state):
        # Explicit presentation migration: former View/Fusion pages are now
        # transient toolbar panels. Their cell settings still restore through Nav2.
        restored = "segment" if state.palette in ("view", "fusion") else state.palette
        if self.current_key() in self._contextual_keys:
            # Restore the project's ordinary choice without dismissing local tools.
            self._regular_key = restored
            previous = self._contextual_return.get(self.current_key())
            if previous not in ("batch", "assignment") or self.buttons[previous].isHidden():
                self._contextual_return[self.current_key()] = restored
        elif self.current_key() not in ("batch", "assignment") or (
                self.buttons["batch"].isHidden() and self.buttons["assignment"].isHidden()):
            self.select(restored)
        for key, page in self.pages.items():
            if key in self._contextual_keys:
                continue
            x, y = state.palette_scrolls.get(key, (0, 0))
            page.horizontalScrollBar().setValue(x)
            page.verticalScrollBar().setValue(y)
