"""One bounded guidance worker with coalesced hover requests and GUI delivery.

Workers own no QObjects/signals. A GUI-owned timer drains plain Python results;
closing the window safely discards outstanding work.
"""
from queue import Queue, Empty
from PySide6.QtCore import QObject, QTimer, QRunnable, QThreadPool
from piriview.measurements.assisted_drawing import compute_guidance


class _Job(QRunnable):
    def __init__(self, request, results, compute):
        super().__init__()
        self.request, self.results, self.compute = request, results, compute

    def run(self):
        try:
            result, error = self.compute(self.request), ""
        except Exception as exc:
            result, error = None, f"ROI guidance failed: {exc}"
        self.results.put((self.request, result, error))


class RoiWorker(QObject):
    def __init__(self, deliver, parent, compute=None):
        super().__init__(parent)
        self.deliver = deliver
        self.compute = compute
        self.current = self.pending = None
        self.results = Queue()
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self._drain)

    @property
    def locked(self):
        return any(r is not None and r.action != "hover" for r in (self.current, self.pending))

    def submit(self, request):
        if self.current is not None:
            self.pending = request
        else:
            self.current = request
            QThreadPool.globalInstance().start(_Job(request, self.results, self.compute or compute_guidance))
            self.timer.start()

    def stop(self):
        self.timer.stop()
        self.current = self.pending = None
        self.results = Queue()

    def _drain(self):
        try:
            request, result, error = self.results.get_nowait()
        except Empty:
            return
        self.current = None
        self.timer.stop()
        self.deliver(request, result, error)
        if self.pending is not None:
            pending, self.pending = self.pending, None
            self.submit(pending)

