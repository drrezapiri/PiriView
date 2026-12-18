"""Shared options for project/case native image and segmentation export."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from piriview.ui.icons import set_button_icon


class ProjectExportDialog(QDialog):
    def __init__(self, parent=None, *, selected_count=None, total_count=None, capture=None, available=None):
        super().__init__(parent)
        self.setWindowTitle('Export images and segmentations')
        self.resize(640, 570 if capture is not None else 310)
        layout = QVBoxLayout(self)
        hint = QLabel('One folder per case, with separate original-value NIfTI images, multiclass segmentations, '
            'label JSON and association/review metadata. Native grids are preserved; no resampling. '
            'Provenance may contain identifiers. Existing folders are never replaced.')
        hint.setWordWrap(True); layout.addWidget(hint)
        self.tree = None
        if capture is not None:
            if available is None:
                from piriview.project.exporting import available_image_ids
                available = available_image_ids(capture.imaging)
            self._build_selection(layout, capture, available)
        form = QFormLayout(); layout.addLayout(form)
        self.scope = QComboBox()
        if total_count is not None:
            if selected_count:
                self.scope.addItem(f'Selected cases ({selected_count})', 'selected')
            self.scope.addItem(f'All project cases ({total_count})', 'all')
            form.addRow('Cases', self.scope)
        self.destination = QLineEdit()
        self.destination.setAccessibleName('New export folder')
        form.addRow('New export folder', self.destination)
        browse = QPushButton('Choose new folder…'); set_button_icon(browse, 'open')
        browse.setToolTip('Choose the name of a new export folder under an existing directory')
        browse.setAccessibleName('Choose new export folder')
        browse.clicked.connect(self.choose); form.addRow('', browse)
        self.names = QCheckBox('Include case, patient/group, image, segmentation and label names')
        self.names.setToolTip('Use series, segmentation and label names in exported filenames and metadata.')
        self.binary = QCheckBox('Also export one binary mask per label')
        layout.addWidget(self.names); layout.addWidget(self.binary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.export_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.export_button.setText('Export')
        set_button_icon(buttons.button(QDialogButtonBox.StandardButton.Save), 'save')
        set_button_icon(buttons.button(QDialogButtonBox.StandardButton.Cancel), 'close')
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if self.tree is not None:
            self.tree.itemChanged.connect(self._update_count)
            self._update_count()

    def _build_selection(self, layout, capture, available):
        self.rows = {'image_ids': {}, 'segmentation_ids': {}}
        actions = QHBoxLayout()
        for title, kinds in (('All', tuple(self.rows)), ('Images only', ('image_ids',)),
                             ('Segmentations only', ('segmentation_ids',)), ('Clear', ())):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, kinds=kinds: self._select(kinds))
            actions.addWidget(button)
        layout.addLayout(actions)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName('Image series and associated segmentations')
        self.tree.setUniformRowHeights(True)
        layout.addWidget(self.tree, 1)
        names = {}
        groups = {}
        for descriptor in capture.imaging.descriptors:
            identity = descriptor.dataset_id
            name = ' — '.join(filter(None, (descriptor.modality, descriptor.description))) or identity
            names[identity] = name
            if identity in available:
                group = QTreeWidgetItem(self.tree, [name])
                group.setToolTip(0, identity)
                groups[identity] = group
                self._choice(group, 'Export image NIfTI', 'image_ids', identity)
        unavailable = None
        for mask in capture.masks:
            members = [a.target_dataset_id for a in mask.image_associations]
            parent_id = mask.target_dataset_id
            if parent_id not in members or parent_id not in groups:
                parent_id = next((identity for identity in members if identity in groups), None)
            group = groups.get(parent_id)
            if group is None:
                if unavailable is None:
                    unavailable = QTreeWidgetItem(self.tree, ['Associated series unavailable'])
                group = unavailable
            others = [names.get(identity, identity) for identity in members if identity != parent_id]
            text = mask.name or mask.segmentation_id
            if others:
                prefix = ' · Also associated with ' if parent_id else ' · Associated with '
                text += prefix + ', '.join(others)
            self._choice(group, text, 'segmentation_ids', mask.segmentation_id)
        self.tree.expandAll()
        self.count = QLabel()
        layout.addWidget(self.count)

    def _choice(self, group, text, kind, identity):
        item = QTreeWidgetItem(group, [text])
        item.setCheckState(0, Qt.CheckState.Checked)
        item.setToolTip(0, text + '\n' + identity)
        self.rows[kind][identity] = item

    def _select(self, kinds):
        self.tree.blockSignals(True)
        try:
            for kind, items in self.rows.items():
                state = Qt.CheckState.Checked if kind in kinds else Qt.CheckState.Unchecked
                for item in items.values():
                    item.setCheckState(0, state)
        finally:
            self.tree.blockSignals(False)
        self._update_count()

    def _selection(self):
        return {kind: frozenset(key for key, item in items.items() if item.checkState(0) == Qt.CheckState.Checked)
                for kind, items in self.rows.items()}

    def _update_count(self):
        selected = self._selection()
        images, masks = len(selected['image_ids']), len(selected['segmentation_ids'])
        self.count.setText(f'Selected images: {images}   Segmentations: {masks}')
        self.export_button.setEnabled(bool(images or masks))

    def choose(self):
        path, _ = QFileDialog.getSaveFileName(self, 'New export folder', 'Image-segmentation-export',
                                             'Export folder (*)', options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.destination.setText(path)

    def options(self):
        if not self.destination.text().strip():
            raise ValueError('Choose a new export folder')
        options = dict(include_names=self.names.isChecked(), binary_masks=self.binary.isChecked())
        if self.tree is not None:
            selected = self._selection()
            if not any(selected.values()):
                raise ValueError('Choose at least one image or segmentation to export')
            options.update(selected)
        return self.destination.text().strip(), options
