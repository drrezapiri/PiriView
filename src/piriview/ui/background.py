"""Run blocking decode work while keeping the modal Qt progress UI responsive."""
from PySide6.QtCore import QThread, Qt, QObject, Signal
from shiboken6 import isValid
from PySide6.QtWidgets import QApplication, QProgressDialog, QDialog, QVBoxLayout, QLabel, QProgressBar, QPushButton


class _Task(QThread):
    def __init__(self, operation, parent):
        super().__init__(parent)
        self.operation = operation
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = self.operation()
        except Exception as error:
            self.error = error


def run_import_task(parent, message, operation, *, title="Open images", cancellable=False):
    if cancellable:
        def checked(cancel):
            from piriview.core.cancellation import check_cancel
            result = operation(cancel)
            check_cancel(cancel)
            return result
        return run_batch_task(parent, message, checked, title=title)
    progress = QProgressDialog(message, "", 0, 0, parent)
    progress.setCancelButton(None)
    progress.setWindowTitle(title)
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    progress.setMinimumDuration(0)
    task = _Task(operation, progress)
    task.finished.connect(progress.accept)
    task.start()
    progress.exec()
    task.wait()
    error, result = task.error, task.result
    task.deleteLater()
    progress.deleteLater()
    if error is not None:
        raise error
    return result


class _BatchProgressSignals(QObject):
    changed=Signal(float,str)


def run_batch_task(parent, message, operation, *, with_progress=False, title='Batch Workspace'):
    """Cancellation is acknowledged at safe IO/decode boundaries, never mid-write."""
    from threading import Event
    from piriview.ui.icons import set_button_icon
    cancel = Event()

    class Progress(QDialog):
        def reject(self):
            cancel.set()
            label.setText('Cancelling at the next safe boundary…')
            button.setEnabled(False)

    progress = Progress(parent)
    progress.setWindowTitle(title)
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    layout = QVBoxLayout(progress)
    label = QLabel(message)
    layout.addWidget(label)
    bar = QProgressBar()
    bar.setRange(0, 100 if with_progress else 0)
    layout.addWidget(bar)
    button = QPushButton('Cancel')
    set_button_icon(button, 'close')
    button.setToolTip('Cancel before publication; wait for the current file operation to finish')
    button.clicked.connect(progress.reject)
    layout.addWidget(button)
    signals=_BatchProgressSignals(progress)
    def update(value,text):
        if not cancel.is_set():
            bar.setValue(min(99,round(value*100)))
            label.setText(text)
    signals.changed.connect(update,Qt.ConnectionType.QueuedConnection)
    task = _Task(lambda: operation(cancel,signals.changed.emit) if with_progress else operation(cancel), progress)
    task.finished.connect(progress.accept)
    task.start()
    progress.exec()
    task.wait()
    error, result = task.error, task.result
    task.deleteLater()
    progress.deleteLater()
    if error is not None:
        raise error
    return result


class _EffectProgress(QDialog):
    def __init__(self, parent, cancel_event):
        super().__init__(parent)
        self.cancel_event = cancel_event
        self.setWindowTitle("Applying segment effect")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        layout = QVBoxLayout(self)
        self.message = QLabel("Calculating from original image values…")
        layout.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        layout.addWidget(self.bar)
        self.cancel_button = QPushButton("Cancel")
        from piriview.ui.icons import set_button_icon
        set_button_icon(self.cancel_button, "close")
        self.cancel_button.setAccessibleName("Cancel segment effect calculation")
        self.cancel_button.setToolTip("Cancel without changing the committed segmentation")
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.cancel_button)

    def reject(self):
        # Keep the GUI event loop alive until the worker acknowledges cancellation.
        self.cancel_event.set()
        self.message.setText("Cancelling; committed segmentation is unchanged…")
        self.cancel_button.setEnabled(False)


def run_effect_task(parent, request, calculate=None):
    from piriview.segmentation.effects import calculate_effect, check_cancel
    focus = QApplication.focusWidget()
    progress = _EffectProgress(parent, request.cancel_event)
    from piriview.segmentation.processing_memory import progress_callback
    signals = _BatchProgressSignals(progress)
    def update(value, message):
        if not request.cancel_event.is_set():
            progress.bar.setRange(0, 100)
            progress.bar.setValue(int(value))
            progress.message.setText(message)
    signals.changed.connect(update, Qt.ConnectionType.QueuedConnection)
    def operation():
        token = progress_callback.set(signals.changed.emit)
        try:
            return (calculate or calculate_effect)(request)
        finally:
            progress_callback.reset(token)
    task = _Task(operation, progress)
    task.finished.connect(progress.accept)
    task.start()
    progress.exec()
    task.wait()
    error, result = task.error, task.result
    task.deleteLater()
    progress.deleteLater()
    parent.activateWindow()
    if focus is not None and isValid(focus):
        focus.setFocus()
    check_cancel(request.cancel_event)
    if error is not None:
        raise error
    return result
