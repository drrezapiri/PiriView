"""Cooperative cancellation, one running job, latest-only queue and GUI delivery."""

from queue import Queue, Empty
from threading import Event
from PySide6.QtCore import QObject, QTimer, QRunnable, QThreadPool
from piriview.vascular.tracking import track
from piriview.core.cancellation import cancellation_scope


class _Job(QRunnable):
    def __init__(self, generation, volume, request, cancel, queue, compute):
        super().__init__()
        self.arguments = generation, volume, request, cancel, queue, compute

    def run(self):
        generation, volume, request, cancel, queue, compute = self.arguments
        try:
            with cancellation_scope(cancel.is_set):
                result = compute(
                    volume,
                    request,
                    cancel,
                    lambda message: queue.put((generation, "progress", message)),
                )
            queue.put((generation, "result", result))
        except Exception as error:
            queue.put((generation, "error", str(error)))
        finally:
            queue.put((generation, "done", None))


class TrackingWorker(QObject):
    def __init__(self, deliver, parent, compute=None):
        super().__init__(parent)
        self.deliver, self.compute = deliver, compute or track
        self.queue = Queue()
        self.generation = 0
        self.current = None
        self.pending = None
        self.closed = False
        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self.drain)

    def submit(self, volume, request):
        self.cancel()
        self.pending = self.generation, volume, request
        self._start()
        return self.generation

    def _start(self):
        if self.closed or self.current is not None or self.pending is None:
            return
        generation, volume, request = self.pending
        self.pending = None
        cancel = Event()
        self.current = generation, cancel
        QThreadPool.globalInstance().start(
            _Job(generation, volume, request, cancel, self.queue, self.compute)
        )
        self.timer.start()

    def cancel(self):
        self.generation += 1
        self.pending = None
        if self.current:
            self.current[1].set()

    def drain(self):
        for _ in range(128):
            try:
                generation, kind, value = self.queue.get_nowait()
            except Empty:
                break
            if kind == "done" and self.current and generation == self.current[0]:
                self.current = None
                self._start()
            elif generation == self.generation and not self.closed:
                self.deliver(generation, kind, value)
        if self.current is None and self.pending is None:
            self.timer.stop()

    def stop(self):
        self.cancel()
        self.closed = True
        self.timer.stop()
