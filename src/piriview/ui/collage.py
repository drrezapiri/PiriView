"""Reusable viewport presentation; no navigation or image state lives here."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from .viewport import ViewportWidget
from piriview.core.workspace import CollageLayout, WorkspacePresentation


class CollageWorkspace(QWidget):
    """Arrange stable cells, remembering divider sizes for each layout shape."""

    def __init__(self, viewports: list[ViewportWidget], parent=None):
        super().__init__(parent)
        if tuple(view.cell_id for view in viewports) != (0, 1, 2, 3):
            raise ValueError("Collage needs four stable viewport cells")
        self._viewports = tuple(viewports)
        self._mode: CollageLayout | None = None
        self._splitters: list[QSplitter] = []
        self._divider_sizes: dict[CollageLayout, tuple[tuple[int, ...], ...]] = {}
        self._maximized_cell_id: int | None = None
        self._restore_mode: CollageLayout | None = None
        self._host = QVBoxLayout(self)
        self.set_layout(CollageLayout.GRID)

    @property
    def mode(self) -> CollageLayout:
        assert self._mode is not None
        return self._mode

    def reset_layout(self) -> None:
        self._divider_sizes.clear()
        self._mode = None
        self.set_layout(CollageLayout.GRID)

    def presentation(self) -> dict:
        sizes = dict(self._divider_sizes)
        sizes[self.mode] = tuple(tuple(s.sizes()) for s in self._splitters)
        return {"layout": self.mode.value, "maximized_cell_id": self._maximized_cell_id,
                "restore_layout": self._restore_mode.value if self._restore_mode else None,
                "dividers": {key.value: value for key, value in sizes.items()}}

    def restore_presentation(self, state: WorkspacePresentation) -> None:
        # Validation belongs to the typed presentation model; no cell payloads move.
        self._mode = None
        self._divider_sizes = {CollageLayout(key): tuple(tuple(v) for v in sizes)
                               for key, sizes in state.dividers.items()}
        self._maximized_cell_id = state.maximized_cell_id
        self._restore_mode = CollageLayout(state.restore_layout) if state.restore_layout else None
        self._arrange(CollageLayout(state.layout), state.maximized_cell_id or 0)

    @property
    def visible_cell_ids(self) -> tuple[int, ...]:
        return (self._maximized_cell_id,) if self._maximized_cell_id is not None else self.mode.cell_ids

    @property
    def maximized_cell_id(self) -> int | None:
        return self._maximized_cell_id

    def toggle_maximized(self, cell_id: int) -> bool:
        if cell_id not in self.visible_cell_ids:
            return False
        if self._maximized_cell_id is not None:
            self.set_layout(self._restore_mode)
        elif self.mode != CollageLayout.SINGLE:
            previous = self.mode
            self._arrange(CollageLayout.SINGLE, single_cell_id=cell_id)
            self._restore_mode = previous
            self._maximized_cell_id = cell_id
        else:
            return False
        return True

    def _split(self, orientation: Qt.Orientation, *children: QWidget) -> QSplitter:
        splitter = QSplitter(orientation, self)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)
        for index, child in enumerate(children):
            splitter.addWidget(child)
            child.show()
            splitter.setStretchFactor(index, 1)
        splitter.setSizes([600] * len(children))
        self._splitters.append(splitter)
        return splitter

    def set_layout(self, mode: CollageLayout) -> None:
        if not isinstance(mode, CollageLayout):
            raise ValueError("Unknown collage layout")
        if mode == self._mode and self._maximized_cell_id is None:
            return
        self._maximized_cell_id = None
        self._restore_mode = None
        self._arrange(mode)

    def _arrange(self, mode: CollageLayout, single_cell_id: int = 0) -> None:
        if self._mode is not None:
            self._divider_sizes[self._mode] = tuple(tuple(s.sizes()) for s in self._splitters)

        # Detach frames before disposing their old splitter parents. Reparenting
        # keeps the exact widgets/pixmaps and hideEvent cancels unfinished drags.
        for view in self._viewports:
            view.hide()
            view.setParent(self)
        while self._host.count():
            item = self._host.takeAt(0)
            root = item.widget()
            if isinstance(root, QSplitter):
                root.hide()
                root.deleteLater()
        self._splitters = []

        first, second, third, fourth = self._viewports
        if mode == CollageLayout.SINGLE:
            root = self._viewports[single_cell_id]
        elif mode == CollageLayout.PAIR:
            root = self._split(Qt.Orientation.Horizontal, first, second)
        elif mode == CollageLayout.ONE_PLUS_TWO:
            right = self._split(Qt.Orientation.Vertical, second, third)
            root = self._split(Qt.Orientation.Horizontal, first, right)
        elif mode == CollageLayout.ONE_PLUS_THREE:
            right = self._split(Qt.Orientation.Vertical, second, third, fourth)
            root = self._split(Qt.Orientation.Horizontal, first, right)
            root.setSizes([800,400])
        else:
            top = self._split(Qt.Orientation.Horizontal, first, second)
            bottom = self._split(Qt.Orientation.Horizontal, third, fourth)
            root = self._split(Qt.Orientation.Vertical, top, bottom)

        self._host.addWidget(root, 1)
        self._mode = mode
        root.show()
        for cell_id in ((single_cell_id,) if mode == CollageLayout.SINGLE else mode.cell_ids):
            self._viewports[cell_id].show()
        self._host.activate()
        for splitter, sizes in reversed(tuple(zip(self._splitters, self._divider_sizes.get(mode, ())))):
            splitter.setSizes(list(sizes))
