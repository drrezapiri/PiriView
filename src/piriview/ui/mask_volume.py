"""Explicit series targeting; numerical work stays in imaging workers."""
from pathlib import Path
import shutil
from uuid import uuid4

from PySide6.QtCore import Qt, QStandardPaths, Signal
from PySide6.QtGui import QColor, QPixmap, QIcon
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QComboBox, QListWidget,
    QListWidgetItem, QLineEdit, QCheckBox, QPushButton, QHBoxLayout, QMessageBox)

from piriview.core.events import ViewerEvent
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.masked_volume import capture, prepare, staged_workspace, publish
from piriview.ui.background import run_batch_task
from piriview.ui.icons import set_button_icon


class MaskVolumeDialog(QDialog):
    # Emitted only after MASK-01 has published the numerical result and copied mask.
    result_created = Signal(str)

    def __init__(self, controller, target, parent=None):
        super().__init__(parent)
        self.controller, self.target = controller, target
        self.result_folder = None
        self.result_id = None
        self.setWindowTitle('Mask Volume')
        self.resize(420, 440)
        outer = QVBoxLayout(self)
        descriptor = controller.imaging.series_by_id(target)
        if descriptor is None:
            raise ValueError('Select an available image series in the series list')
        title = QLabel(f"{descriptor.description}\n{'Fusion (two numerical layers)' if isinstance(descriptor, FusionSeriesDescriptor) else 'Scalar image'}")
        title.setWordWrap(True)
        outer.addWidget(title)
        self.segments = QComboBox()
        reference = controller.imaging.reference_id(target)
        for mask in controller.segmentation.maps(reference):
            self.segments.addItem(mask.name, mask.segmentation_id)
        outer.addWidget(QLabel('Segmentation'))
        outer.addWidget(self.segments)
        self.labels = QListWidget()
        outer.addWidget(self.labels)
        choices = QHBoxLayout()
        for name, checked in [('Select All', True), ('Clear Selection', False)]:
            button = QPushButton(name)
            set_button_icon(button, 'check' if checked else 'clear')
            button.clicked.connect(lambda _, value=checked: self.select_all(value))
            choices.addWidget(button)
        outer.addLayout(choices)
        outer.addWidget(QLabel('Output series name'))
        self.name = QLineEdit(descriptor.description+' — Masked')
        outer.addWidget(self.name)
        self.crop = QCheckBox('Crop to selected region')
        self.crop.setChecked(True)
        outer.addWidget(self.crop)
        self.message = QLabel('Choose labels independently of their display visibility.')
        self.message.setWordWrap(True)
        outer.addWidget(self.message)
        actions = QHBoxLayout()
        self.create = QPushButton('Create')
        set_button_icon(self.create, 'add')
        self.create.clicked.connect(self.create_volume)
        self.export = QPushButton('Export result…')
        set_button_icon(self.export, 'save')
        self.export.setEnabled(False)
        self.export.clicked.connect(self.export_volume)
        cancel = QPushButton('Cancel / Close')
        set_button_icon(cancel, 'close')
        cancel.clicked.connect(self.reject)
        for b in [self.create, self.export, cancel]:
            actions.addWidget(b)
        outer.addLayout(actions)
        self.segments.currentIndexChanged.connect(self.refresh_labels)
        self.refresh_labels()
        if not self.segments.count():
            self.message.setText('No segmentation is associated with this series. Create or associate one in the Segmentation Palette first.')

    def refresh_labels(self):
        self.labels.clear()
        identity = self.segments.currentData()
        if identity:
            mask = self.controller.segmentation.get(identity)
            for label in mask.labels_for(self.controller.imaging.reference_id(self.target)):
                item = QListWidgetItem(label.name)
                swatch = QPixmap(16, 16); swatch.fill(QColor(*label.color))
                item.setIcon(QIcon(swatch))
                item.setData(Qt.ItemDataRole.UserRole, label.value)
                item.setCheckState(Qt.CheckState.Unchecked)
                self.labels.addItem(item)
        self.create.setEnabled(bool(self.labels.count()))

    def select_all(self, checked):
        for i in range(self.labels.count()):
            self.labels.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def create_volume(self):
        folder = None
        try:
            c = self.controller
            c.batch.require_inactive()
            values = tuple(self.labels.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.labels.count())
                           if self.labels.item(i).checkState() == Qt.CheckState.Checked)
            request = capture(c.imaging, c.segmentation, self.target, self.segments.currentData(),
                              values, self.name.text(), self.crop.isChecked())
            root = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))/'masked-volumes'
            root.mkdir(parents=True, exist_ok=True)
            folder = root/uuid4().hex
            def work(cancel, progress):
                prepare(request, folder, cancel, progress)
                from piriview.imaging.masked_volume import check_cancelled
                staged = staged_workspace(request, folder, cancel)
                check_cancelled(cancel)
                return staged
            staged = run_batch_task(self, 'Preparing masked numerical volumes…', work,
                                    with_progress=True, title='Mask Volume')
            publish(c.imaging, c.segmentation, request, staged)
            self.result_folder = folder
            self.result_id = staged.imaging.series()[-1].dataset_id
            self.export.setEnabled(True)
            c._emit(ViewerEvent(topic='workspace_imported', payload={'replaced': False, 'notices': ()}))
            self.message.setText('Created with an independent copy of the selected labels. Open the new series, or export the result.')
            self.result_created.emit(self.result_id)
        except Exception as error:
            if folder is not None and folder != self.result_folder:
                shutil.rmtree(folder, ignore_errors=True)
            self.message.setText('Not enough memory to create this volume. No series was published.'
                                 if isinstance(error, MemoryError) else str(error))

    def export_volume(self):
        from piriview.ui.masked_export import show_masked_export
        show_masked_export(self.controller,self.result_id,self)


def show_mask_volume(window, *, target=None, on_created=None):
    """Ordinary series-list action or an explicit contextual target, same dialog."""
    if target is None:
        target = window.series_list.selected_dataset_id()
    try:
        if not target:
            raise ValueError('Select an image or Fusion series in the series list first')
        window.viewer_toolbar.close_panels()
        dialog = MaskVolumeDialog(window.controller, target, window)
        if on_created is not None:
            def created(identity):
                try:
                    on_created(identity)
                except (ValueError, KeyError, OSError, RuntimeError, MemoryError) as error:
                    # The numerical result is already durable. A presentation
                    # failure must not roll it back or claim creation failed.
                    dialog.message.setText(f'Result created; views were not replaced: {error}')
            dialog.result_created.connect(created)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
    except (ValueError, KeyError) as error:
        QMessageBox.warning(window, 'Mask Volume', str(error))
