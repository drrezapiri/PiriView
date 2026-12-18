"""Small selected-result export UI; shared workers own all numerical IO."""
from pathlib import Path

from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QCheckBox,
    QComboBox, QDialogButtonBox, QFileDialog, QMessageBox, QWidget, QInputDialog)

from piriview.project.masked_export import capture_masked_package, export_masked_package
from piriview.ui.background import run_batch_task


class MaskedExportDialog(QDialog):
    def __init__(self, snapshot, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Export masked result')
        self.resize(430, 220)
        layout = QVBoxLayout(self)
        title = QLabel(snapshot.name)
        title.setWordWrap(True)
        layout.addWidget(title)
        hint = QLabel('Standard: one ZIP with numerical images, copied segmentation and a manifest. '
                      'NaN samples remain excluded; real zero remains valid.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        state = 'current copied segmentation' if snapshot.segmentation is not None else 'original creation segmentation (the editable copy is unavailable)'
        message = QLabel('Includes the '+state+'. The manifest identifies the original mask applied to the images.')
        message.setWordWrap(True)
        layout.addWidget(message)
        self.advanced = QCheckBox('Advanced export')
        layout.addWidget(self.advanced)
        self.options = QWidget()
        options = QVBoxLayout(self.options)
        options.setContentsMargins(0, 0, 0, 0)
        self.validity = QCheckBox('Include explicit validity NIfTI maps')
        options.addWidget(self.validity)
        self.format = QComboBox()
        self.format.addItems(['ZIP package', 'Unpacked folder'])
        options.addWidget(self.format)
        provenance = QLabel('Includes full available provenance and relationship metadata.')
        provenance.setWordWrap(True)
        options.addWidget(provenance)
        layout.addWidget(self.options)
        self.options.hide()
        self.advanced.toggled.connect(self.options.setVisible)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def show_masked_export(controller, dataset_id, parent=None):
    try:
        controller.batch.require_inactive()
        snapshot = capture_masked_package(controller.imaging, controller.segmentation, dataset_id)
        dialog = MaskedExportDialog(snapshot, parent)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            advanced = dialog.advanced.isChecked()
            validity = advanced and dialog.validity.isChecked()
            unpacked = advanced and dialog.format.currentIndex() == 1
        finally:
            dialog.deleteLater()
        if unpacked:
            folder = QFileDialog.getExistingDirectory(parent, 'Choose parent folder for a new masked-result folder')
            if not folder:
                return
            name, accepted = QInputDialog.getText(parent, 'New export folder', 'Folder name', text='Masked-result')
            if not accepted:
                return
            if not name.strip() or name in ('.', '..') or any(c in name for c in '/\\'):
                raise ValueError('Choose a simple new folder name')
            destination = Path(folder)/name.strip()
        else:
            filename, _ = QFileDialog.getSaveFileName(parent, 'Export masked result — choose a new filename',
                'Masked-result.zip', 'ZIP package (*.zip)')
            if not filename:
                return
            destination = Path(filename)
            if not destination.suffix:
                destination = destination.with_suffix('.zip')
        run_batch_task(parent, 'Preparing numerical package…',
            lambda cancel, progress: export_masked_package(snapshot, destination, cancel,
                advanced=advanced, validity=validity, unpacked=unpacked, progress=progress),
            with_progress=True, title='Export masked result')
        QMessageBox.information(parent, 'Export masked result', f'Exported to:\n{destination}')
    except Exception as error:
        QMessageBox.warning(parent, 'Export masked result', str(error))
