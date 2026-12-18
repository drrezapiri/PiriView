"""Compact Dataset versions and provenance views; no scientific state ownership."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)
from piriview.ui.background import run_batch_task


def provenance_text(snapshot, index):
    detail = snapshot.metadata['cases'][index]
    record = snapshot.cases[index]
    lines = [detail['case_name'], f"Dataset: {snapshot.dataset_id} · v{snapshot.revision}",
             f"State: {detail['workflow_state']}", f"Group: {record.patient_group_id or 'Unavailable'}",
             f"Source Batch case: {detail['batch_case_id']}",
             f"Source checkpoint: {detail['checkpoint_file_id']}",
             f"SHA-256: {detail.get('source_checkpoint_sha256', detail['checkpoint_sha256'])}",
             f"Images: {len(detail['inputs'])} · Segmentations: {len(detail['segmentations'])}",
             f"Annotation: {detail['target_completeness']} · {detail['target_role']}"]
    if detail.get('selection', {}).get('projected'):
        lines.append('Selected-content checkpoint SHA-256: ' + detail['checkpoint_sha256'])
    lines += ['', 'Quantitative images']
    for source in detail['inputs']:
        lines.append(f"{source['channel_id']} · {source['dataset_id']}\n  SHA-256: {source['content_sha256']}")
    lines += ['', 'Separate segmentations']
    for mask in detail['segmentations']:
        labels = ', '.join(f"{label['value']}: {label['name']}" for label in mask['labels'])
        lines.append(f"{mask['segmentation_id']} · {labels}\n  Native geometry SHA-256: {mask['geometry_sha256']}")
    lines += ['', 'Case Fields']
    for f in detail.get('case_fields', ()):
        value = 'Unset' if f['value'] is None else str(f['value'])
        lines.append(f"{f['name']} ({f['kind']}): {value} {f['unit']}")
        if f.get('categories'):
            lines.append('Vocabulary: ' + ', '.join(f['categories']))
        if f.get('recorded_by'):
            a = f['recorded_by']; lines.append(f"  {a['username']} · {a['recorded_at']}")
    if not detail.get('case_fields'):
        lines.append('Unavailable / none included')
    lines += ['', 'Saved notes', detail.get('annotation_notes', '') or 'None',
              'Completeness / limitations', detail.get('annotation_limitations', '') or 'None',
              '', 'Shared comments']
    for c in detail.get('comments', ()):
        a = c['recorded_by']; lines.append(f"{a['username'] or 'Unknown'} · {a['recorded_at']}\n{c['body']}")
    if 'comments' not in detail:
        lines.append('Unavailable in this legacy Dataset')
    lines += ['', 'Review history']
    for r in detail.get('review_history', ()):
        a = r['recorded_by']
        lines.append(f"{r['action']} · {a['username'] or 'Unknown'} · {a['recorded_at']}\n"
                     f"Checkpoint {r['checkpoint_file_id']}\n{r['note']}")
    if 'review_history' not in detail:
        lines.append('Unavailable in this legacy Dataset')
    if detail.get('checkpoint_history'):
        lines += ['', 'Historical checkpoint references (payloads are not all included)']
        lines += [f"{c['file_id']} · {c['sha256']}" for c in detail['checkpoint_history']]
    return '\n'.join(lines)


def inspect_snapshot(snapshot, parent):
    dialog = QDialog(parent); dialog.setWindowTitle('Dataset content and provenance'); dialog.resize(950, 650)
    layout = QVBoxLayout(dialog)
    label = QLabel(f"{snapshot.metadata.get('name', snapshot.dataset_id)} · v{snapshot.revision}")
    label.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(label)
    tree = QTreeWidget(); tree.setHeaderLabels(('Case', 'State', 'Images', 'Segmentations'))
    for i, d in enumerate(snapshot.metadata['cases']):
        item = QTreeWidgetItem([d['case_name'], d['workflow_state'], str(len(d['inputs'])), str(len(d['segmentations']))])
        item.setData(0, Qt.ItemDataRole.UserRole, i); tree.addTopLevelItem(item)
    details = QPlainTextEdit(); details.setReadOnly(True)
    tree.currentItemChanged.connect(lambda item, old: details.setPlainText(
        provenance_text(snapshot, item.data(0, Qt.ItemDataRole.UserRole))) if item else None)
    layout.addWidget(tree); layout.addWidget(details, 1)
    if tree.topLevelItemCount(): tree.setCurrentItem(tree.topLevelItem(0))
    close = QPushButton('Close'); close.clicked.connect(dialog.accept); layout.addWidget(close)
    try: dialog.exec()
    finally: dialog.deleteLater()


def inspect_package(package, parent):
    inspect_snapshot(package.snapshot, parent)


class DatasetVersionsDialog(QDialog):
    def __init__(self, workspace, dataset):
        super().__init__(workspace)
        self.workspace, self.dataset = workspace, dataset
        self.setWindowTitle('Dataset versions'); self.resize(900, 620)
        layout = QVBoxLayout(self)
        self.title = QLabel(); self.title.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(self.title)
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(('Version / case', 'State', 'Cases / selected content'))
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setAccessibleName('Published Dataset versions and editable Draft membership')
        layout.addWidget(self.tree, 1)
        self.status = QLabel(); self.status.setWordWrap(True); self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.controls = {}
        for labels in ((('Inspect version…', self.inspect), ('New Draft', self.new_draft), ('Clone version…', self.clone), ('Publish Draft', self.publish)),
                       (('Add checked Batch content…', self.add), ('Remove selected Draft cases', self.remove_cases),
                        ('Discard Draft…', self.discard), ('Remove version…', self.remove_version))):
            row = QHBoxLayout()
            for text, slot in labels:
                button = QPushButton(text); button.setAccessibleName(text); button.clicked.connect(slot)
                row.addWidget(button); self.controls[text] = button
            layout.addLayout(row)
        close = QPushButton('Close'); close.clicked.connect(self.accept); layout.addWidget(close)
        self.refresh()

    def refresh(self):
        index = self.dataset.read(); draft = self.dataset.draft()
        self.title.setText(index['name'] + ' · Portable')
        self.tree.clear()
        for v in index['versions']:
            item = QTreeWidgetItem([f"v{v['revision']}", 'Published', str(v['case_count'])])
            item.setData(0, Qt.ItemDataRole.UserRole, ('version', v['revision']))
            self.tree.addTopLevelItem(item)
        if draft:
            root = QTreeWidgetItem(['Draft', 'Auto-saved', str(len(draft['cases']))]); self.tree.addTopLevelItem(root)
            for entry in draft['cases']:
                selection = entry.get('selection')
                content = 'Pinned published case'
                if selection:
                    evidence = entry['content']
                    content = ('Whole case · ' if evidence['whole_case'] else '') + (
                        f"{len(evidence['images'])} image(s), {len(evidence['segmentations'])} segmentation(s), "
                        f"{len(evidence['fields'])} field(s); {len(evidence['required_images'])} required image(s)")
                child = QTreeWidgetItem([entry.get('case_name', entry['case_id']), 'Draft', content])
                if selection:
                    child.setToolTip(2, 'Selected images: ' + ', '.join(evidence['images']) +
                        '\nSelected segmentations: ' + ', '.join(evidence['segmentations']) +
                        '\nRequired images: ' + ', '.join(evidence['required_images']))
                child.setData(0, Qt.ItemDataRole.UserRole, ('case', entry['case_id'])); root.addChild(child)
            root.setExpanded(True)
        store = self.workspace.batch.store
        allowed = store is not None and store.permits('read')
        for name, button in self.controls.items():
            button.setEnabled(name == 'Inspect version…' or allowed)
        for name in ('Publish Draft', 'Add checked Batch content…', 'Remove selected Draft cases', 'Discard Draft…'):
            self.controls[name].setEnabled(allowed and draft is not None)
        self.controls['New Draft'].setEnabled(allowed and draft is None)
        self.controls['Clone version…'].setEnabled(allowed and draft is None and bool(index['versions']))
        self.status.setText('Draft changes save automatically. Publish creates a new immutable version.' if draft
                           else 'Select a published version to inspect or clone.')

    def selected(self, kind):
        values = [i.data(0, Qt.ItemDataRole.UserRole) for i in self.tree.selectedItems()]
        return tuple(v[1] for v in values if v and v[0] == kind)

    def version(self):
        versions = self.selected('version')
        if len(versions) != 1: raise ValueError('Select exactly one published version')
        return versions[0]

    def perform(self, operation, *args, **kwargs):
        if not self.workspace.prepare_dataset_session(): return
        try:
            result = run_batch_task(self, 'Verifying and updating Dataset…',
                lambda cancel: self.workspace.batch.edit_dataset(self.dataset, operation, *args,
                    **({**kwargs, 'cancel': cancel} if operation == 'publish' else kwargs)))
            self.refresh()
            return result
        except Exception as error:
            self.status.setText(str(error))
            self.workspace.actions.warn(error)

    def inspect(self):
        try:
            revision = self.version()
            package = run_batch_task(self, 'Verifying portable Dataset…', lambda cancel: self.dataset.open_version(revision, cancel))
            inspect_package(package, self)
        except Exception as error: self.workspace.actions.warn(error)

    def clone(self):
        try: self.perform('new_draft', self.version())
        except Exception as error: self.workspace.actions.warn(error)

    def new_draft(self):
        self.perform('new_draft')

    def add(self):
        try:
            selection = self.workspace.collect_dataset_selection()
            if selection: self.perform('add_cases', selection[2])
        except Exception as error: self.workspace.actions.warn(error)

    def remove_cases(self):
        ids = self.selected('case')
        if ids: self.perform('remove_cases', ids)

    def publish(self):
        if QMessageBox.question(self, 'Publish Dataset',
                'Publish this Draft as a new portable version, including the selected content and its required image dependencies?\n'
                'Original medical-image metadata may contain patient identifiers. This is not anonymization.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            self.perform('publish')

    def discard(self):
        if QMessageBox.question(self, 'Discard Dataset Draft', 'Discard the unpublished Draft?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            self.perform('discard')

    def remove_version(self):
        try:
            revision = self.version()
            if QMessageBox.question(self, 'Remove Dataset version',
                    f'Remove v{revision} and its copied files? Other versions remain intact.\n'
                    'Confirm that no external consumer needs this version; external references cannot be discovered here.',
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
                self.perform('remove_version', revision)
        except Exception as error: self.workspace.actions.warn(error)
