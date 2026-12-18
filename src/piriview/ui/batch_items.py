"""Thin two-pane Batch proposal review; all preparation stays with app owners."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox, QPushButton,
    QSplitter, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget)

from piriview.app.batch_items import BatchItemsSession
from piriview.app.importing import ImportRole
from piriview.app.controller import ViewerController
from piriview.imaging.file_loader import OPEN_FILTER
from piriview.navigation.service import NavigationService
from piriview.ui.background import run_batch_task, run_import_task
from piriview.ui.icons import set_button_icon
from piriview.ui.import_dialog import ImportPreviewDialog, GeometryReviewDialog
from piriview.ui.fusion_window import FusionWindow


def action(layout, text, icon, callback):
    button = QPushButton(text)
    button.setAccessibleName(text)
    button.setToolTip(text)
    set_button_icon(button, icon)
    button.clicked.connect(lambda checked=False: callback())
    layout.addWidget(button)
    return button


class BatchItemsDialog(QDialog):
    def __init__(self, batch, scan, parent=None):
        super().__init__(parent)
        self.session = BatchItemsSession(batch, scan)
        self.setWindowTitle('Add Items — new Batch cases')
        self.resize(1200, 720)
        root = QVBoxLayout(self)
        note = QLabel('Resolve roles and references, then Add ready. Patient/group IDs are suggested from the primary '
            'image; edit them later through Rename. To extend a saved case, use its item actions.')
        note.setWordWrap(True); root.addWidget(note)
        split = QSplitter()
        source_pane = QWidget()
        source_layout = QVBoxLayout(source_pane)
        source_buttons = QHBoxLayout()
        action(source_buttons, 'Add source files…', 'add', self.add_files)
        action(source_buttons, 'Add source folder…', 'add', self.add_folder)
        source_layout.addLayout(source_buttons)
        source_layout.addWidget(QLabel('Select two image rows with Ctrl-click to propose a fusion pair.'))
        self.sources = QTableWidget(0, 3)
        self.sources.setHorizontalHeaderLabels(('Logical source', 'Role', 'Primary reference'))
        self.sources.setAccessibleName('Logical sources')
        self.sources.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sources.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.sources.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.sources.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.sources.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.sources.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        source_layout.addWidget(self.sources)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(('Proposed item / source', 'Relationship', 'Geometry / review', 'Status'))
        self.tree.setAccessibleName('Proposed Batch items')
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 130)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        split.addWidget(source_pane); split.addWidget(self.tree)
        split.setSizes((500, 700))
        root.addWidget(split, 1)
        row = QHBoxLayout()
        action(row, 'Previous', 'left', lambda: self.step(-1))
        action(row, 'Preview and confirm', 'check', self.preview)
        action(row, 'Review geometry…', 'edit', self.geometry)
        action(row, 'Pair selected images / Configure fusion…', 'edit', self.fusion)
        action(row, 'Skip', 'right', lambda: self.step(1))
        action(row, 'Separate', 'remove', self.separate)
        root.addLayout(row)
        self.summary = QLabel(); self.summary.setWordWrap(True); root.addWidget(self.summary)
        self.explanation = QLabel()
        self.explanation.setAccessibleName('Selected item status explanation')
        self.explanation.setTextFormat(Qt.TextFormat.PlainText)
        self.explanation.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.explanation.setWordWrap(True)
        self.explanation.setMinimumHeight(48)
        root.addWidget(self.explanation)
        row = QHBoxLayout()
        self.add_button = action(row, 'Add ready', 'add', self.add_ready)
        self.add_button.setProperty('batchAddReady', True)
        action(row, 'Retry failed only', 'reset', self.retry)
        action(row, 'Cancel / Close', 'close', self.reject)
        root.addLayout(row)
        self.tree.itemChanged.connect(self.rename)
        self.tree.currentItemChanged.connect(lambda *_: self.update_explanation())
        self.refresh()

    def attempt(self, operation):
        try:
            operation()
        except Exception as error:
            QMessageBox.warning(self, 'Batch Items', str(error))
        self.refresh()

    def add_sources(self, paths):
        if not paths:
            return
        self.attempt(lambda: self.session.add_sources(run_import_task(self,
            'Scanning additional logical sources…',
            lambda: self.session.imports.batch.discover_additions(paths))))

    def add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Add image or segmentation files', '', OPEN_FILTER)
        self.add_sources(paths)

    def add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'Add image or segmentation folder')
        self.add_sources([folder] if folder else [])

    def refresh(self):
        selected = self.proposal()
        self.tree.blockSignals(True)
        self.tree.clear()
        candidates = {c.key: c for c in self.session.imports.scan.candidates}
        proposals = self.session.proposals()
        for proposal in proposals:
            node = QTreeWidgetItem((proposal.name, 'Fusion' if len(proposal.images) == 2 else
                'Image' if proposal.images else 'Segmentation only', proposal.detail, proposal.status))
            node.setData(0, Qt.ItemDataRole.UserRole, proposal.key)
            node.setToolTip(0, proposal.name)
            node.setToolTip(2, proposal.detail)
            node.setToolTip(3, proposal.detail)
            node.setFlags(node.flags() | Qt.ItemFlag.ItemIsEditable)
            self.tree.addTopLevelItem(node)
            for identity in proposal.sources:
                choice = self.session.imports.choice(identity)
                target = candidates.get(choice.target_id)
                relationship = choice.role.value if choice.role == ImportRole.IMAGE else (
                    'Reference: ' + target.name if target else 'Native grid' if choice.target_id == '' else 'Unresolved reference')
                message = self.session.imports.message(identity)
                if 'review required' in message:
                    step = ('confirmed in proposal preview' if proposal.key in self.session.previewed
                        else 'click Preview and confirm')
                    message = message.replace('review required', step)
                child = QTreeWidgetItem((candidates[identity].name, relationship,
                    message, ''))
                child.setToolTip(0, candidates[identity].summary)
                child.setToolTip(1, relationship)
                child.setToolTip(2, message)
                node.addChild(child)
            node.setExpanded(True)
            if selected and selected.key == proposal.key:
                self.tree.setCurrentItem(node)
        if self.tree.currentItem() is None and proposals:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.tree.blockSignals(False)
        pending = [c for c in candidates.values() if c.key not in self.session.committed]
        self.sources.setRowCount(0)
        self.sources.setRowCount(len(pending))
        for row, candidate in enumerate(pending):
            item = QTableWidgetItem(f'{candidate.name} [{candidate.descriptor.modality}]')
            item.setToolTip(candidate.summary); item.setData(Qt.ItemDataRole.UserRole, candidate.key)
            self.sources.setItem(row, 0, item)
            choice = self.session.imports.choice(candidate.key)
            role = QComboBox(); role.setAccessibleName('Source role: ' + candidate.name)
            if candidate.key in self.session.unresolved_roles:
                role.addItem('Choose role…', None)
            for value in ImportRole:
                role.addItem(value.value, value)
            if candidate.key not in self.session.unresolved_roles:
                role.setCurrentIndex(role.findData(choice.role))
            role.currentIndexChanged.connect(lambda index, box=role, key=candidate.key:
                self.attempt(lambda: self.session.set_role(key, box.itemData(index))) if box.itemData(index) else None)
            self.sources.setCellWidget(row, 1, role)
            reference = QComboBox(); reference.setAccessibleName('Primary reference: ' + candidate.name)
            reference.addItem('Choose reference…', None)
            reference.addItem('Standalone / native grid', '')
            for image in self.session.imports.image_candidates():
                if image.key != candidate.key and image.key not in self.session.committed:
                    reference.addItem(image.name, image.key)
            reference.setCurrentIndex(max(0, reference.findData(choice.target_id)))
            reference.setEnabled(choice.role == ImportRole.SEGMENTATION)
            reference.currentIndexChanged.connect(lambda index, box=reference, key=candidate.key:
                self.attempt(lambda: self.session.set_reference(key, box.itemData(index))))
            self.sources.setCellWidget(row, 2, reference)
        ready = sum(p.status == 'Ready' for p in proposals)
        committed = len(set(self.session.committed.values()))
        self.summary.setText(f'{ready} Ready · {len(proposals) - ready} Error · {committed} added. '
            'Error means review is required or an Add ready attempt failed; no item is added until it is Ready.')
        self.add_button.setText(f'Add ready ({ready})' if ready else 'Add ready')
        self.add_button.setToolTip(f'Add {ready} independently saved item(s)' if ready else
            'Finish the listed review steps before adding an item')
        self.add_button.setEnabled(ready > 0)
        self.update_explanation()

    def update_explanation(self):
        proposal = self.proposal()
        if proposal is None:
            self.explanation.setText('Select a proposed item on the right to see why it is Ready or Error.')
        elif proposal.status == 'Error':
            self.explanation.setText(f'{proposal.name} — action needed: {proposal.detail}')
        else:
            self.explanation.setText(f'{proposal.name} — Ready. Click Add ready to add this item as Saved.')

    def proposal(self):
        node = self.tree.currentItem()
        if node is None:
            return None
        while node.parent() is not None:
            node = node.parent()
        key = node.data(0, Qt.ItemDataRole.UserRole)
        return next((p for p in self.session.proposals() if p.key == key), None)

    def rename(self, node, column):
        if node.parent() is None and column == 0:
            self.session.names[node.data(0, Qt.ItemDataRole.UserRole)] = node.text(0)
            self.update_explanation()
        else:
            self.refresh()

    def step(self, delta):
        node = self.tree.currentItem()
        if node is None:
            return
        while node.parent(): node = node.parent()
        index = self.tree.indexOfTopLevelItem(node) + delta
        if 0 <= index < self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(index))

    def preview(self):
        def operation():
            proposal = self.proposal()
            if proposal is None: return
            controller = ViewerController(NavigationService(), user=self.session.batch.viewer.current_user)
            try:
                _, prepared = run_import_task(self, 'Preparing proposal preview…', lambda: self.session.prepare(proposal, controller=controller))
                dialog = ImportPreviewDialog(controller, prepared, self)
                dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Confirm proposal')
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    self.session.confirm_preview(proposal)
                dialog.deleteLater()
            finally:
                controller.clear_workspace()
        self.attempt(operation)

    def geometry(self):
        def operation():
            row = self.sources.currentRow()
            if row < 0: return
            identity = self.sources.item(row, 0).data(Qt.ItemDataRole.UserRole)
            from piriview.app.controller import ViewerController
            from piriview.navigation.service import NavigationService
            controller = ViewerController(NavigationService(), user=self.session.batch.viewer.current_user)
            dialog = GeometryReviewDialog(controller, self.session.imports, identity, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.session.set_geometry(identity, dialog.decision)
            dialog.deleteLater()
        self.attempt(operation)

    def fusion(self):
        def operation():
            proposal = self.proposal()
            selected = [self.sources.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in self.sources.selectionModel().selectedRows()]
            if len(selected) == 2 and (proposal is None or set(selected) != set(proposal.images)):
                candidates = {item.key: item for item in self.session.imports.image_candidates()}
                bases = [identity for identity in selected if identity in candidates
                    and identity not in self.session.unresolved_roles
                    and candidates[identity].descriptor.modality == 'CT']
                if not bases:
                    raise ValueError('The current fusion editor requires a CT Base; select two image rows')
                choices = [f'{candidates[key].name} — {key}' for key in bases]
                name, accepted = QInputDialog.getItem(self, 'Select fusion Base',
                    'CT Base image', choices, 0, False)
                if not accepted:
                    return
                base = bases[choices.index(name)]
                self.session.pair_images(base, next(key for key in selected if key != base))
                self.refresh()
                proposal = next(p for p in self.session.proposals() if p.key == base)
                self.tree.setCurrentItem(next(self.tree.topLevelItem(index)
                    for index in range(self.tree.topLevelItemCount())
                    if self.tree.topLevelItem(index).data(0, Qt.ItemDataRole.UserRole) == base))
            if proposal is None or len(proposal.images) != 2:
                raise ValueError('Select a proposed fusion pair on the right, or two image rows on the left')
            controller = ViewerController(NavigationService(), user=self.session.batch.viewer.current_user)
            try:
                _, prepared = run_import_task(self, 'Preparing fusion draft…', lambda: self.session.prepare(proposal, controller=controller))
                controller.commit_import(prepared)
                dialog = FusionWindow(controller, self)
                dialog.ct_combo.setCurrentIndex(dialog.ct_combo.findData(proposal.images[0]))
                dialog.pet_combo.setCurrentIndex(dialog.pet_combo.findData(proposal.images[1]))
                if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_descriptor:
                    self.session.confirm_fusion(proposal, controller, dialog.result_descriptor)
                    self.step(1)
                dialog.deleteLater()
            finally:
                controller.clear_workspace()
        self.attempt(operation)

    def separate(self):
        proposal = self.proposal()
        if proposal: self.session.separate(proposal)
        self.refresh()

    def add_ready(self):
        added = ()
        def operation():
            nonlocal added
            added, failed = run_batch_task(self, 'Adding independently validated items…',
                lambda cancel: self.session.add_ready(cancel=cancel))
            self.report_failures(added, failed)
        self.attempt(operation)
        if added and not self.session.proposals():
            self.accept()

    def report_failures(self, added, failed):
        if failed:
            names = {proposal.key: proposal.name for proposal in self.session.proposals()}
            details = '\n'.join(f'{names.get(key, key)}: {reason}' for key, reason in failed[:3])
            remainder = f'\n… and {len(failed) - 3} more.' if len(failed) > 3 else ''
            QMessageBox.warning(self, 'Add Items',
                f'{len(added)} added; {len(failed)} could not be added. '
                f'The successful items are saved. Correct the failed items and retry.\n{details}{remainder}')

    def retry(self):
        failed = self.session.retry_failed()
        self.refresh()
        added = ()
        def operation():
            nonlocal added
            added, errors = run_batch_task(self, 'Retrying failed items only…',
                lambda cancel: self.session.add_ready(cancel=cancel, only=failed))
            self.report_failures(added, errors)
        self.attempt(operation)
        if added and not self.session.proposals():
            self.accept()
