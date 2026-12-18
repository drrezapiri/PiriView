"""Presentation-only controls for the navigation-owned scrolling sync group."""

from piriview.ui.icons import set_button_icon
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget

from piriview.navigation.models import ScrollSyncState


class SyncControls(QWidget):
    enabled_changed = Signal(bool)
    member_changed = Signal(int, bool)
    coordinate_link_requested = Signal()

    def __init__(self, cell_count: int, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # The master control lives on the toolbar; membership stays in this panel.
        self.toggle = QToolButton()
        self.toggle.setText("Sync scrolling")
        self.toggle.setCheckable(True)
        self.toggle.setMinimumSize(30, 30)
        set_button_icon(self.toggle, "link", icon_only=True)
        self.toggle.setToolTip(
            "Link included views in the same orientation: exact slices for one series, "
            "or physical positions for PET/CT and approved Fusion sources. Display settings stay independent."
        )
        self.toggle.toggled.connect(self.enabled_changed.emit)
        header = QHBoxLayout()
        self.coordinate_link_button = QPushButton("Coordinate links…")
        set_button_icon(self.coordinate_link_button, "link")
        self.coordinate_link_button.setToolTip("Series coordinate link: link a known aligned PET/CT pair with different frame IDs, or remove its link. Review CT/iodine alignment in the Fusion window.")
        self.coordinate_link_button.clicked.connect(self.coordinate_link_requested.emit)
        header.addWidget(self.coordinate_link_button)
        layout.addLayout(header)
        members = QGridLayout()
        self.member_boxes: list[QCheckBox] = []
        for cell_id in range(cell_count):
            box = QCheckBox(f"View {cell_id + 1}")
            box.toggled.connect(lambda included, target=cell_id: self.member_changed.emit(target, included))
            self.member_boxes.append(box)
            members.addWidget(box, cell_id, 0)
        layout.addLayout(members)
        self.help_label = QLabel()
        self.help_label.setWordWrap(True)
        self.help_label.setMaximumWidth(280)
        layout.addWidget(self.help_label)

    def set_state(
        self, state: ScrollSyncState, available: tuple[int, ...], linked: tuple[int, ...],
        *, visible: tuple[int, ...], details: tuple[tuple[int, str], ...] = (),
        blocked_reason: str = "",
        coordinate_link_available: bool = False,
        user_linked: bool = False,
        names: dict | None = None,
    ) -> None:
        self.toggle.blockSignals(True)
        self.toggle.setChecked(state.enabled)
        self.toggle.blockSignals(False)
        self.coordinate_link_button.setEnabled(coordinate_link_available)
        descriptions = dict(details)
        for cell_id, box in enumerate(self.member_boxes):
            box.blockSignals(True)
            box.setChecked(cell_id in state.cell_ids)
            box.setVisible(cell_id in visible)
            box.setEnabled(cell_id in visible and cell_id in available)
            box.blockSignals(False)
            name = (names or {}).get(cell_id, "")
            box.setText(f"View {cell_id + 1}" + (f" · {name}" if name else ""))
            if cell_id not in available:
                box.setToolTip("Assign a series to include this view.")
            elif cell_id in descriptions:
                box.setToolTip(descriptions[cell_id])
            else:
                box.setToolTip("Include this view; matching views link when Sync is on.")
        if len(visible) < 2:
            text = "One view visible. Hidden views keep their state; expand the layout to link scrolling."
        elif not state.enabled:
            text = "Off. Select views, then enable Sync. Each view's display settings stay independent."
        elif linked:
            method = ("User-linked coordinates; alignment assumed." if user_linked else
                      "Same-series slices or physical positions for PET/CT and approved Fusion sources.")
            text = f"On: {len(linked)} views linked. {method} View tooltips show direction and coverage."
        else:
            text = "On: no matching pair. " + (blocked_reason or "Include two views in the same orientation.")
        self.help_label.setText("One view visible" if len(visible) < 2 else "Sync off" if not state.enabled else
                               f"{len(linked)} views linked" if linked else "No matching pair — review connections")
        self.help_label.setToolTip(text)
        self.toggle.setToolTip("Sync scrolling\n" + text)
