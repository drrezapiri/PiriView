"""Asynchronous preview delivery and a thumbnail-only series-list delegate."""
from threading import Event
from queue import Queue, Empty

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QRectF, QSize, Qt, Signal, QTimer, Slot, QPointF
from PySide6.QtGui import QColor, QImage, QPen, QPolygonF
from PySide6.QtWidgets import QStyledItemDelegate, QStyle

from piriview.app.series_thumbnails import render_thumbnail


COUNT_ROLE = Qt.ItemDataRole.UserRole + 2
PREVIEW_ROLE = Qt.ItemDataRole.UserRole + 3
MODALITY_ROLE = Qt.ItemDataRole.UserRole + 4
GROUP_ROLE = Qt.ItemDataRole.UserRole + 6
PARENT_ROLE = Qt.ItemDataRole.UserRole + 7
SEGMENTATION_ROLE = Qt.ItemDataRole.UserRole + 8
ANCHOR_ROLE = Qt.ItemDataRole.UserRole + 9
CAPTION_ROLE = Qt.ItemDataRole.UserRole + 10
MASKED_ROLE = Qt.ItemDataRole.UserRole + 11
EXPANDED_ROLE = Qt.ItemDataRole.UserRole + 12


class _Batch(QRunnable):
    def __init__(self, requests, cancelled, results):
        super().__init__()
        self.requests, self.cancelled, self.results = requests, cancelled, results

    def run(self):
        try:
            for request in self.requests:
                if self.cancelled.is_set():
                    break
                try:
                    result, error = render_thumbnail(request), ""
                except Exception as exc:
                    result, error = None, f"Preview unavailable: {exc}"
                if not self.cancelled.is_set():
                    self.results.put((request, result, error))
        finally:
            self.results.put(None)


class ThumbnailQueue(QObject):
    ready = Signal(str, object, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._generation = 0
        self._cancelled = Event()
        self._cache = {}
        self._results = None
        self._timer = QTimer(self)
        self._timer.setInterval(20)
        self._timer.timeout.connect(self._drain)

    def cancel(self):
        self._cancelled.set()
        self._generation += 1
        self._timer.stop()
        self._results = None

    def request(self, requests):
        self.cancel()
        self._cancelled = Event()
        ids = {request.descriptor.dataset_id for request in requests}
        self._cache = {key: value for key, value in self._cache.items() if key in ids}
        pending = []
        for request in requests:
            cached = self._cache.get(request.descriptor.dataset_id)
            if cached is not None and cached[0] == request.revision:
                self.ready.emit(request.descriptor.dataset_id, cached[1], cached[2])
            else:
                pending.append(request)
        if pending:
            # Workers retain plain Python results only. They neither emit through
            # nor destroy a GUI-thread QObject when their QRunnable is released.
            # Closing this owner can safely delete its timer while a decode ends.
            self._results = Queue()
            QThreadPool.globalInstance().start(_Batch(tuple(pending), self._cancelled, self._results))
            self._timer.start()

    @Slot()
    def _drain(self):
        generation, results = self._generation, self._results
        while results is not None and generation == self._generation:
            try:
                item = results.get_nowait()
            except Empty:
                break
            if item is None:
                self._timer.stop()
                self._results = None
                break
            self._receive(generation, *item)

    def _receive(self, generation, request, result, error):
        if generation != self._generation:
            return
        preview = None
        if result is not None:
            rgb = result.rgb
            image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888).copy()
            preview = (image, result.pixel_spacing)
        self._cache[request.descriptor.dataset_id] = (request.revision, preview, error)
        self.ready.emit(request.descriptor.dataset_id, preview, error)


class ThumbnailDelegate(QStyledItemDelegate):
    """Upper three quarters image, lower quarter slice-count caption."""
    def sizeHint(self, option, index):
        if index.data(SEGMENTATION_ROLE):return QSize(160,48)
        return QSize(160, 164) if index.data(Qt.ItemDataRole.UserRole) else super().sizeHint(option, index)

    @staticmethod
    def regions(rect):
        tile = QRectF(rect).adjusted(6, 4, -6, -4)
        image = QRectF(tile.x(), tile.y(), tile.width(), tile.height() * .75)
        caption = QRectF(tile.x(), image.bottom(), tile.width(), tile.height() * .25)
        return tile, image, caption

    def paint(self, painter, option, index):
        if index.data(SEGMENTATION_ROLE):
            painter.save()
            rect=QRectF(option.rect).adjusted(20,3,-6,-3)
            painter.fillRect(rect,QColor('#203950' if option.state&QStyle.StateFlag.State_Selected else '#172330'))
            painter.setPen(QColor('#edf3fa'))
            painter.drawText(rect.adjusted(5,0,-5,0),Qt.AlignmentFlag.AlignVCenter,
                painter.fontMetrics().elidedText('Copied segmentation',Qt.TextElideMode.ElideRight,int(rect.width()-10)))
            painter.restore();return
        if not index.data(Qt.ItemDataRole.UserRole):
            return super().paint(painter, option, index)
        painter.save()
        tile, image_rect, caption = self.regions(option.rect)
        if index.data(PARENT_ROLE):
            tile.adjust(14,0,0,0);image_rect.adjust(14,0,0,0);caption.adjust(14,0,0,0)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.fillRect(tile, QColor("black"))
        preview = index.data(PREVIEW_ROLE)
        if preview is not None:
            image, spacing = preview
            width, height = image.width() * spacing[1], image.height() * spacing[0]
            scale = min(image_rect.width() / width, image_rect.height() / height)
            target = QRectF(0, 0, width * scale, height * scale)
            target.moveCenter(image_rect.center())
            painter.setRenderHint(painter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(target, image)
        else:
            painter.setPen(QColor("#a7b5c8"))
            painter.drawText(image_rect, Qt.AlignmentFlag.AlignCenter, "Preview unavailable" if index.data(Qt.ItemDataRole.UserRole + 5) else "Loading preview…")
        painter.fillRect(caption, QColor("#203950" if selected else "#172330"))
        painter.setPen(QColor("#edf3fa"))
        count = index.data(COUNT_ROLE)
        text=f"{index.data(MODALITY_ROLE) or 'Image'} · {count} {'slice' if count == 1 else 'slices'}"
        name=index.data(CAPTION_ROLE)
        if name:
            top=QRectF(caption);top.setHeight(caption.height()/2)
            painter.drawText(top,Qt.AlignmentFlag.AlignCenter,
                painter.fontMetrics().elidedText(name,Qt.TextElideMode.ElideRight,max(1,int(top.width()-8))))
            caption.setTop(top.bottom())
        painter.drawText(caption, Qt.AlignmentFlag.AlignCenter,text)
        painter.setPen(QPen(QColor("#4aa3df" if selected else "#354458"), 2 if selected else 1))
        painter.drawRect(tile.adjusted(1, 1, -1, -1))
        if index.data(GROUP_ROLE):
            x,y=option.rect.left()+10,option.rect.top()+8
            painter.fillRect(QRectF(x-2,y-2,20,20),QColor('#172330'))
            painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor('#edf3fa'))
            points=([(x+2,y+4),(x+14,y+4),(x+8,y+12)] if index.data(EXPANDED_ROLE)
                    else [(x+4,y+2),(x+12,y+8),(x+4,y+14)])
            painter.drawPolygon(QPolygonF([QPointF(a,b) for a,b in points]))
        painter.restore()
