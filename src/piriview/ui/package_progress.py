"""One modal cancellable worker; completion belongs to successful GUI publication."""
from threading import Event
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QProgressBar,QPushButton
from piriview.ui.background import _Task,_BatchProgressSignals
from piriview.segmentation.effects import check_cancel
from piriview.ui.icons import set_button_icon


class PackageProgress(QDialog):
    def __init__(self,name,parent=None):
        super().__init__(parent)
        self.cancel=Event();self.error=None;self.result=None
        self.setWindowTitle('Applying Postprocessing Package')
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        layout=QVBoxLayout(self)
        self.name=QLabel('Applying: '+name);self.name.setWordWrap(True);layout.addWidget(self.name)
        self.status=QLabel('Preparing…');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.bar=QProgressBar();self.bar.setRange(0,0);layout.addWidget(self.bar)
        self.button=QPushButton('Cancel');set_button_icon(self.button,'close');layout.addWidget(self.button)
        self.button.clicked.connect(self.reject)

    def reject(self):
        self.cancel.set();self.button.setEnabled(False);self.status.setText('Cancelling… waiting for the worker.')

    def update_progress(self,value,message):
        if self.cancel.is_set():return
        self.status.setText(message)
        self.bar.setRange(0,0 if value<0 else 100)
        if value>=0:self.bar.setValue(min(99,round(value*100)))


def run_package_task(parent,name,calculate,publish):
    dialog=PackageProgress(name,parent)
    signals=_BatchProgressSignals(dialog)
    signals.changed.connect(dialog.update_progress,Qt.ConnectionType.QueuedConnection)
    task=_Task(lambda:calculate(dialog.cancel,signals.changed.emit),dialog)
    def finished():
        try:
            check_cancel(dialog.cancel)
            if task.error is not None:raise task.error
            dialog.status.setText('Publishing completed result…')
            publish(task.result)
            dialog.result=task.result
            dialog.bar.setRange(0,100);dialog.bar.setValue(100)
        except Exception as error:dialog.error=error
        dialog.accept()
    task.finished.connect(finished)
    task.start();dialog.exec();task.wait()
    result,error=dialog.result,dialog.error
    task.deleteLater();dialog.deleteLater()
    if error is not None:raise error
    return result
