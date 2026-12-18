"""Thin GUI-owned delivery timer; numerical workers never hold QObjects."""
from PySide6.QtCore import QObject, QTimer, Signal


class StatisticsWorker(QObject):
    changed = Signal(object)

    def __init__(self, service, parent=None):
        super().__init__(parent)
        self.service = service
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self._drain)
        self._closed = False

    def submit(self, bindings, user, *, selection_generation=0, new_snapshot=False):
        run_id = self.service.submit(bindings, user, selection_generation=selection_generation, new_snapshot=new_snapshot)
        self.timer.start()
        return run_id

    def _drain(self):
        for status in self.service.poll():
            if not self._closed:
                self.changed.emit(status)
        if not self.service.busy:
            self.timer.stop()

    def close(self):
        self._closed = True
        self.service.close()
        if self.service.busy:
            self.timer.start()
        else:
            self.timer.stop()
