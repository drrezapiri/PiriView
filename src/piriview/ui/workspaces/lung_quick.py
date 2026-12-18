"""Compact transient percentage; segmentation and Statistics keep their owners."""
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel
from piriview.app import lung_quick
from piriview.segmentation.perfusion_fraction import calculate
from piriview.ui.vascular.tracking_worker import TrackingWorker


def count_job(source, request, cancel, progress):
    return calculate(source.snapshot, source.classes, cancel)


class LungQuickPerfusion(QWidget):
    def __init__(self, context, results, section, parent=None):
        super().__init__(parent)
        self.context, self.results, self.section = context, results, section
        self.active = False
        self.source = None
        self.worker = TrackingWorker(self.deliver, self, count_job)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(QLabel('Selected segmentation:'))
        self.name = QLabel('—')
        self.name.setWordWrap(True)
        layout.addWidget(self.name)
        result_row = QHBoxLayout()
        result_row.addWidget(QLabel('Perfusion defect:'))
        self.value = QLabel('—')
        self.value.setAccessibleName('Perfusion defect percentage')
        font = self.value.font(); font.setPointSizeF(font.pointSizeF() * 1.6)
        self.value.setFont(font)
        result_row.addWidget(self.value)
        layout.addLayout(result_row)
        self.message = QLabel('Select a perfusion segmentation.')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        note = QLabel('Volume fraction · details in Statistics')
        note.setWordWrap(True)
        note.setToolTip('Fraction of the selected two-label segmentation volume classified as perfusion defect. '
                        'This is not a direct measurement of blood flow or iodine reduction.')
        self.setToolTip(note.toolTip())
        layout.addWidget(note)
        section.toggle.toggled.connect(self.refresh)

    def invalidate(self):
        self.worker.cancel()
        self.source = None
        self.value.setText('—')

    def capture(self):
        return lung_quick.capture(self.context.controller, self.context.current_lung_fusion(), self.results.selected_id)

    def refresh(self, *_):
        if not self.active:
            self.invalidate(); self.name.setText('—'); return
        self.message.setVisible(bool(self.message.text()))
        c = self.context.controller
        selected = self.results.selected_id
        try: self.name.setText(c.segmentation.get(selected).name if selected else '—')
        except KeyError: self.name.setText('—')
        try:
            current = self.capture()
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            self.invalidate()
            self.message.setText('Quick result unavailable: ' + (str(error) or 'Select a perfusion segmentation.'))
            self.message.show()
            return
        if not self.section.toggle.isChecked():
            self.invalidate(); self.message.setText('Expand to calculate the selected result.'); return
        if self.source is not None and current.key == self.source.key:
            return
        self.invalidate()
        self.source = current
        self.message.setText('Calculating…')
        self.message.show()
        self.worker.submit(current, None)

    def deliver(self, generation, kind, value):
        if (not self.active or not self.section.toggle.isChecked() or self.source is None
                or generation != self.worker.generation):
            return
        try: current = self.capture()
        except (ValueError, KeyError, TypeError, AttributeError):
            self.refresh(); return
        if current.key != self.source.key:
            self.refresh(); return
        if kind == 'result':
            self.value.setText(f'{value.percent:.1f}%')
            self.message.setText('')
            self.message.hide()
        elif kind == 'error':
            self.value.setText('—')
            self.message.setText('Quick result unavailable: ' + (value or 'Calculation cancelled.'))
            self.message.show()

    def activate(self):
        self.active = True
        self.refresh()

    def deactivate(self):
        self.active = False
        self.invalidate()
        self.name.setText('—')

    def shutdown(self):
        self.deactivate()
        self.worker.stop()
