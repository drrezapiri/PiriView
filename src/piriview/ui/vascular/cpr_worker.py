"""One running reconstruction batch, one replaceable pending batch, GUI delivery."""
from queue import Queue, Empty
from threading import Event
from PySide6.QtCore import QObject, QTimer, QRunnable, QThreadPool, Signal, Qt
from piriview.core.cancellation import cancellation_scope, ComputationCancelled
from piriview.vascular.reconstruction import Reconstructor


class _Job(QRunnable):
    def __init__(self, requests, results, compute, cancel, notify):
        super().__init__()
        self.requests, self.results, self.compute, self.cancel = requests, results, compute, cancel
        self.notify = notify

    def run(self):
        try:
            with cancellation_scope(self.cancel.is_set):
                outputs = self.compute(self.requests)
        except ComputationCancelled:
            outputs = []
        except Exception as error:
            outputs = [(r, None, str(error)) for r in self.requests]
        self.results.put((self.cancel, outputs))
        try:self.notify()
        except RuntimeError:pass  # The accepted close already destroyed the QObject.


class CprWorker(QObject):
    completed = Signal()

    def __init__(self, deliver, parent, compute=None):
        super().__init__(parent)
        self.completed.connect(self.drain, Qt.ConnectionType.QueuedConnection)
        self.deliver = deliver
        self.compute = compute or Reconstructor()
        self.results = Queue()
        self.current = self.pending = None
        self.cancel = None
        self.closed = False
        self.valid_requests = None
        self.timer = QTimer(self)
        self.timer.setInterval(5)
        self.timer.timeout.connect(self.drain)

    def retain(self, requests):
        """Invalidate immediately at input time, before any dispatch coalescing."""
        keys = {(r.key,r.display_stride) for r in requests}
        self.valid_requests = keys
        if self.current and any((r.key,r.display_stride) not in keys for r in self.current):
            self.cancel.set()
        if self.pending and any((r.key,r.display_stride) not in keys for r in self.pending):
            self.pending = None

    @property
    def obsolete(self):
        return self.cancel is not None and self.cancel.is_set()

    def submit(self, requests):
        if self.closed:return
        requests = tuple(requests)
        if self.current is not None:
            self.pending = requests or None
        elif requests:
            self.current, self.cancel = requests, Event()
            QThreadPool.globalInstance().start(_Job(requests, self.results, self.compute, self.cancel, self.completed.emit))
            self.timer.start()

    def discard_pending(self):
        self.pending = None
        if self.cancel is not None:self.cancel.set()

    def drain(self):
        try:cancel, outputs = self.results.get_nowait()
        except Empty:return
        self.current = None
        self.cancel = None
        self.timer.stop()
        pending, self.pending = self.pending, None
        if not cancel.is_set() and not self.closed:self.deliver(outputs)
        # Delivery may schedule the next batch. Do not overwrite it with an
        # older pending snapshot, or launch a second concurrent numerical job.
        if pending and self.current is None:
            pending=tuple(r for r in pending if self.valid_requests is None or
                          (r.key,r.display_stride) in self.valid_requests)
            self.submit(pending)

    def stop(self):
        self.closed = True
        self.discard_pending()
        self.timer.stop()
        self.current = None
        self.valid_requests = set()
        self.results = Queue()  # In-flight jobs retain only their abandoned queue.
