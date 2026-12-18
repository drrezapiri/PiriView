"""VASC-local sizing and wheel handoff to the existing palette scroll owner."""
from PySide6.QtCore import QEvent, QObject, QTimer, Qt, QSize
from PySide6.QtGui import QStandardItem, QStandardItemModel, QWheelEvent
from PySide6.QtWidgets import QGroupBox, QListWidget, QScrollArea, QStyleOptionViewItem, QWidget, QStyle, QStyledItemDelegate, QApplication, QSlider
from weakref import WeakSet


def outer_scroll(widget):
    parent=widget.parentWidget()
    while parent is not None:
        if isinstance(parent,QScrollArea):return parent
        parent=parent.parentWidget()


def scroll_palette(widget,event):
    scroll=outer_scroll(widget)
    if scroll is None:return False
    bar=scroll.verticalScrollBar()
    if not event.pixelDelta().isNull():
        # QScrollBar ignores pixel-only trackpad events on some Qt platforms.
        # Pixel deltas already carry the platform's natural-scroll direction.
        bar.setValue(bar.value()-event.pixelDelta().y())
        event.accept();return True
    # Let Qt accumulate high-resolution angular deltas and native scroll phases.
    # Rounding each event ourselves lost subpixel wheel steps while accepting them.
    forwarded=QWheelEvent(bar.mapFromGlobal(event.globalPosition().toPoint()).toPointF(),
        event.globalPosition(),event.pixelDelta(),event.angleDelta(),event.buttons(),
        event.modifiers(),event.phase(),event.inverted(),event.source(),event.device())
    QApplication.sendEvent(bar,forwarded)
    event.accept()
    return True  # Routed once, including fractional deltas pending in Qt.



class ListRowDelegate(QStyledItemDelegate):
    def sizeHint(self,option,index):
        size=super().sizeHint(option,index);view=self.parent()
        size.setHeight(max(size.height(),view.fontMetrics().height()+2,view.iconSize().height()+2))
        return size


class FiveRowList(QListWidget):
    """Stable capacity derived from a real styled item, including an empty list."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setItemDelegate(ListRowDelegate(self))
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._probe=QStandardItemModel(self)
        item=QStandardItem('Sample entry');item.setCheckable(True);self._probe.appendRow(item)
        self._size_rows()

    def _size_rows(self):
        icon=self.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize)
        self.setIconSize(QSize(icon,icon))
        option=QStyleOptionViewItem();self.initViewItemOption(option)
        option.font=self.font();option.fontMetrics=self.fontMetrics()
        index=self.model().index(0,0) if self.count() else self._probe.index(0,0)
        height=self.itemDelegate().sizeHint(option,index).height()
        self.setFixedHeight(5*(height+2*self.spacing())+2*self.frameWidth())

    def event(self,event):
        result=super().event(event)
        if hasattr(self,'_probe') and event.type() in (QEvent.Type.FontChange,QEvent.Type.StyleChange,QEvent.Type.Show):self._size_rows()
        return result

    def wheelEvent(self,event):
        bar=self.verticalScrollBar();delta=event.angleDelta().y() or event.pixelDelta().y()
        if (delta>0 and bar.value()==bar.minimum() or delta<0 and bar.value()==bar.maximum()) and scroll_palette(self,event):return
        super().wheelEvent(event)


class VisibilityList(FiveRowList):
    """Checking visibility does not change the independently selected annotation."""
    def mousePressEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if item is not None and event.button()==Qt.MouseButton.LeftButton:
            width=self.style().pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth)+8
            if event.position().x()<self.visualItemRect(item).left()+width and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked else Qt.CheckState.Checked)
                event.accept();return
        super().mousePressEvent(event)


class PaletteContent(QGroupBox):
    """Relay measured content height through the workspace stack, not a new scroll area."""
    def __init__(self,title,parent=None):
        super().__init__(title,parent)
        self._sizing=False
        self._timer=QTimer(self);self._timer.setSingleShot(True);self._timer.timeout.connect(self._measure)
        self._wheel=PaletteWheel(self)
        self._wheel.watch(self)

    def _measure(self):
        if self._sizing or self.layout() is None:return
        self._sizing=True
        try:
            layout=self.layout()
            height=max(self.minimumSizeHint().height(),layout.totalMinimumSize().height(),
                       layout.totalHeightForWidth(self.width()))
            if self.minimumHeight()!=height:self.setMinimumHeight(height);self.updateGeometry()
            self._wheel.watch(self)
        finally:self._sizing=False

    def event(self,event):
        result=super().event(event)
        if hasattr(self,'_timer') and event.type() in (QEvent.Type.LayoutRequest,QEvent.Type.Resize,QEvent.Type.Show):
            if not self._timer.isActive():self._timer.start(0)
        return result


class PaletteWheel(QObject):
    def __init__(self,parent):
        super().__init__(parent);self.watched=WeakSet()

    def watch(self,panel):
        # Scope is this VASC panel; image collage and other palettes are untouched.
        for child in [panel,*panel.findChildren(QWidget)]:
            owner=child
            while owner is not None and owner is not panel and not isinstance(owner,QListWidget):owner=owner.parentWidget()
            if isinstance(owner,QListWidget) or child.window() is not panel.window():continue
            if child not in self.watched:
                child.installEventFilter(self);self.watched.add(child)

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.ChildPolished,QEvent.Type.Show):
            # New/reparented controls must be covered before their first wheel,
            # independently of deferred height measurement or layout requests.
            self.watch(self.parent())
        if event.type()==QEvent.Type.Wheel:
            panel=self.parent()
            if watched.window() is not panel.window():return False  # Deliberate combo popup.
            if isinstance(watched,QSlider) and watched.isSliderDown():
                event.accept();return True  # Keep a live mouse drag stable.
            scroll_palette(watched,event);event.accept();return True
        return False
