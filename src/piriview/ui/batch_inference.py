"""AI task presentation inside the existing Batch Workspace."""
import json
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
    QFormLayout, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QSlider, QTableWidget, QTableWidgetItem, QVBoxLayout)

from piriview.app import batch_inference as coordinator
from piriview.batch import inference as jobs
from piriview.ui.ai_choices import segmentation_choices
from piriview.ui.background import run_batch_task, run_import_task
from piriview.ui.icons import set_button_icon
from piriview.ui.prediction_preview import draw_prediction_preview


def button(layout, text, icon, callback):
    item = QPushButton(text)
    set_button_icon(item, icon)
    item.setToolTip(text); item.setAccessibleName(text)
    item.clicked.connect(lambda checked=False: callback())
    layout.addWidget(item)
    return item


class BatchOutputReview(QDialog):
    def __init__(self, pending, case_name, parent=None):
        super().__init__(parent)
        self.pending = pending; self.reviewed = set()
        self.setWindowTitle('Review predictions · ' + case_name); self.resize(780, 650)
        layout = QVBoxLayout(self)
        note = QLabel('Inspect each output and its coverage. Acceptance creates NEW prediction segmentations in a NEW case checkpoint. Existing annotations are preserved; predictions are not reference labels.')
        note.setWordWrap(True); layout.addWidget(note)
        self.output = QComboBox()
        for p in pending: self.output.addItem(p.output_id + ' · ' + p.labels.coverage, p.output_id)
        layout.addWidget(self.output)
        self.preview = QLabel(); self.preview.setMinimumSize(320, 230)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter); layout.addWidget(self.preview, 1)
        self.slice = QSlider(Qt.Orientation.Horizontal); self.slice.setAccessibleName('Original axial preview slice')
        layout.addWidget(self.slice)
        self.legend = QLabel(); self.legend.setWordWrap(True); self.legend.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.legend)
        self.confirm = QCheckBox('I inspected this output, its source association and coverage.')
        layout.addWidget(self.confirm)
        row = QHBoxLayout(); layout.addLayout(row)
        self.accept_button = button(row, 'Accept all reviewed outputs as new predictions', 'check', self.accept)
        button(row, 'Keep pending', 'close', self.reject)
        self.output.currentIndexChanged.connect(self.changed)
        self.slice.valueChanged.connect(self.draw)
        self.confirm.toggled.connect(self.mark)
        self.changed()

    def changed(self, *_):
        self.confirm.blockSignals(True)
        self.confirm.setChecked(self.output.currentData() in self.reviewed)
        self.confirm.blockSignals(False)
        p = self.pending[self.output.currentIndex()]
        self.slice.setRange(0, p.labels.values.shape[0] - 1)
        self.slice.setValue(p.labels.values.shape[0] // 2)
        self.draw(); self.update_acceptance()

    def draw(self, *_):
        draw_prediction_preview(self.preview, self.legend, self.pending[self.output.currentIndex()], self.slice.value())

    def mark(self, checked):
        if checked: self.reviewed.add(self.output.currentData())
        else: self.reviewed.discard(self.output.currentData())
        self.update_acceptance()

    def update_acceptance(self):
        self.accept_button.setEnabled({p.output_id for p in self.pending} == self.reviewed)

    def accept(self):
        if {p.output_id for p in self.pending} == self.reviewed: super().accept()


class BatchInferenceDialog(QDialog):
    def __init__(self, actions, case_ids, parent=None):
        super().__init__(parent)
        self.actions = actions; self.batch = actions.batch; self.case_ids = tuple(case_ids)
        self.runtime = actions.window.ai_runtime; self.models = actions.window.ai_registry
        self.workflows = actions.window.ai_palette.workflow_registry
        self.review = self.engine = self.reviewed_plan = None
        self.setWindowTitle('Batch Workspace · AI inference'); self.resize(1000, 790)
        layout = QVBoxLayout(self)
        note = QLabel(f'{len(case_ids)} explicitly selected case(s). Uses saved checkpoints, independently of the viewer. One CT/HU channel; saved workflow or 3D model. 30 min/model stage, 16 GiB worker, 1 GiB stored and float32 input, subject to plan and available RAM. Model loading remains per worker.')
        note.setWordWrap(True); layout.addWidget(note)
        form = QFormLayout(); layout.addLayout(form)
        self.choice = QComboBox(); self.choice.addItem('Select a saved model or workflow…', None)
        if self.models:
            for choice in segmentation_choices(self.models, self.workflows):
                if not choice.two_d: self.choice.addItem(choice.title, choice)
        form.addRow('Model / workflow', self.choice)
        self.channel = QComboBox(); self.channel.addItem('Select the CT input channel role…', None)
        for name in dict.fromkeys(b.channel_id for i in case_ids for b in self.batch.store.catalogue.case(i).bindings):
            self.channel.addItem(name, name)
        form.addRow('CT input → case channel', self.channel)
        self.device = QComboBox(); self.device.addItem('CPU', 'cpu')
        for i in range(16): self.device.addItem(f'CUDA device {i}', f'cuda:{i}')
        form.addRow('Execution device', self.device)
        destination = QLabel('Each case → NEW prediction checkpoint; never replace images or annotations. Review is required before acceptance. Unreviewed outputs remain in this run’s managed folder.')
        destination.setWordWrap(True); form.addRow('Destination / replacement', destination)
        self.report = QPlainTextEdit(); self.report.setReadOnly(True); self.report.setMaximumHeight(120)
        self.report.setAccessibleName('Exact batch model and runtime review'); layout.addWidget(self.report)
        self.trust = QCheckBox('I trust these exact reviewed model files and this runtime (not a security sandbox).')
        self.hu = QCheckBox('I reviewed the selected cases: the mapped original channel is CT/HU in each case.')
        self.scientific = QCheckBox('I acknowledge any declared scientific warning and experimental use.')
        for control in (self.trust, self.hu, self.scientific): layout.addWidget(control)
        row = QHBoxLayout(); layout.addLayout(row)
        button(row, 'Review setup', 'check', self.prepare)
        self.run_button = button(row, 'Run selected cases', 'ai', self.run_new)
        button(row, 'Close', 'close', self.accept)
        for control in (self.choice, self.channel, self.device): control.currentIndexChanged.connect(self.invalidate)
        history = QHBoxLayout(); layout.addLayout(history)
        self.history = QComboBox(); history.addWidget(self.history, 1)
        button(history, 'Resume / retry selected rows', 'right', self.resume)
        self.history.currentIndexChanged.connect(self.show_job)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(('Case', 'Input checkpoint', 'Status', 'Outputs', 'Reason'))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.table, 1)
        outputs = QHBoxLayout(); layout.addLayout(outputs)
        button(outputs, 'Review one case…', 'check', self.review_case)
        button(outputs, 'Reject pending case', 'close', self.reject_case)
        self.stats_output = QComboBox(); outputs.addWidget(self.stats_output)
        button(outputs, 'Statistics on accepted predictions…', 'stats', self.statistics)
        self.message = QLabel(); self.message.setWordWrap(True); self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        self.invalidate(); self.refresh_jobs()

    def warn(self, error):
        QMessageBox.warning(self, 'Batch inference', str(error))

    def invalidate(self, *_):
        self.review = self.engine = self.reviewed_plan = None
        self.run_button.setEnabled(False)
        for control in (self.trust, self.hu, self.scientific): control.setChecked(False)
        self.report.setPlainText('Review the exact setup before confirming trust. Changing any choice requires a new review.')

    def plan(self):
        choice = self.choice.currentData(); channel = self.channel.currentData()
        if choice is None or channel is None: raise ValueError('Select a model/workflow and an explicit CT input channel role')
        if choice.workflow_reference:
            return jobs.InferencePlan(channel, self.device.currentData(), workflow_id=choice.workflow_reference[0], workflow_revision=choice.workflow_reference[1])
        return jobs.InferencePlan(channel, self.device.currentData(), choice.install_id, choice.component_id)

    def prepare(self):
        try:
            self.invalidate()
            if self.runtime is None or self.runtime.configuration() is None:
                raise ValueError('Configure and trust the AI engine in the existing AI palette first')
            plan = self.plan()
            review = run_import_task(self, 'Reviewing exact model/workflow artifacts…', lambda: jobs.review_plan(plan, self.models, self.workflows))
            self.reviewed_plan = plan; self.review = review; self.engine = self.runtime.configuration()
            self.report.setPlainText('Review SHA-256: ' + review.sha256 + '\nRuntime: ' + json.dumps(self.engine, indent=2) + '\n' + json.dumps(review.description, indent=2))
            self.run_button.setEnabled(True)
        except Exception as error: self.warn(error)

    def run_new(self):
        try:
            if self.review is None or self.plan() != self.reviewed_plan: raise ValueError('Review setup first')
            job_id = self.batch.create_inference_job(self.case_ids, self.reviewed_plan, self.review, self.engine,
                trusted=self.trust.isChecked(), hu_confirmed=self.hu.isChecked(), scientific_acknowledged=self.scientific.isChecked())
            self.execute(job_id)
        except Exception as error: self.warn(error)

    def execute(self, job_id, selected=None):
        try:
            if self.runtime is None: raise ValueError('Configure the AI engine before resuming inference')
            run_batch_task(self, 'Validating pinned cases…', lambda cancel, progress: self.batch.run_inference_job(
                job_id, self.runtime, self.models, self.workflows, cancel=cancel, progress=progress, case_ids=selected), with_progress=True)
        finally:
            self.refresh_jobs(job_id)

    def refresh_jobs(self, selected=None):
        self.history.blockSignals(True); self.history.clear()
        for record in self.batch.inference_jobs():
            self.history.addItem(record['created_by']['recorded_at'] + ' · ' + record['job_id'][:10], record)
        if selected:
            self.history.setCurrentIndex(next((i for i in range(self.history.count()) if self.history.itemData(i)['job_id'] == selected), 0))
        self.history.blockSignals(False); self.show_job()

    def show_job(self, *_):
        record = self.history.currentData(); self.table.setRowCount(0); self.stats_output.clear()
        if not record: return
        self.table.setRowCount(len(record['cases']))
        for r, case in enumerate(record['cases']):
            for column, value in enumerate((case['case_name'], case['checkpoint_file_id'][:10], case['status'], ', '.join(case['output_ids']), case['reason'])):
                item = QTableWidgetItem(value); item.setData(Qt.ItemDataRole.UserRole, case['case_id']); self.table.setItem(r, column, item)
        self.table.resizeColumnsToContents(); self.table.horizontalHeader().setStretchLastSection(True)
        for output in dict.fromkeys(o for r in record['cases'] for o in r['output_ids']): self.stats_output.addItem(output, output)
        plan = jobs.InferencePlan.from_record(record['plan'])
        self.message.setText(f'Saved run: channel {plan.channel} → CT; {plan.device}; review {record["review_sha256"][:16]}. Resume uses this saved configuration, not the setup controls above. No selected rows = all unfinished cases.\nRun folder: {jobs.job_path(self.batch.store, record["job_id"])}')

    def selected_rows(self, *, one=False):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        if one and len(rows) != 1: raise ValueError('Select exactly one saved-run case row')
        return tuple(self.table.item(i, 0).data(Qt.ItemDataRole.UserRole) for i in rows)

    def resume(self):
        try:
            record = self.history.currentData()
            if not record: raise ValueError('Select a saved run')
            if QMessageBox.question(self, 'Resume saved inference', 'Resume the displayed saved configuration and pinned checkpoints? Failed/interrupted cases restart. Completed and accepted outputs are not recomputed.', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes: return
            self.execute(record['job_id'], self.selected_rows() or None)
        except Exception as error: self.warn(error)

    def review_case(self):
        try:
            case_id, = self.selected_rows(one=True); record = self.history.currentData(); job_id = record['job_id']
            pending, digest = run_import_task(self, 'Validating saved predictions and original source…', lambda: coordinator.review_candidate(self.batch.store, job_id, case_id))
            dialog = BatchOutputReview(pending, self.batch.store.catalogue.case(case_id).name, self)
            try:
                if dialog.exec() == QDialog.DialogCode.Accepted:
                    run_batch_task(self, 'Appending reviewed prediction checkpoint…', lambda cancel: self.batch.accept_inference_case(
                        job_id, case_id, reviewed_outputs=tuple(dialog.reviewed), expected_candidate_sha256=digest, cancel=cancel))
            finally:
                dialog.pending = (); dialog.deleteLater()
            self.refresh_jobs(job_id); self.actions.refresh_case_navigator()
        except Exception as error: self.warn(error)

    def reject_case(self):
        try:
            case_id, = self.selected_rows(one=True); job_id = self.history.currentData()['job_id']
            if QMessageBox.question(self, 'Reject predictions', 'Mark these pending outputs rejected? Existing case checkpoints remain unchanged.', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes: return
            coordinator.reject_candidate(self.batch.store, job_id, case_id); self.refresh_jobs(job_id)
        except Exception as error: self.warn(error)

    def statistics(self):
        try:
            record = self.history.currentData(); case_ids = self.selected_rows()
            output_id = self.stats_output.currentData()
            name = coordinator.statistics_selection(self.batch.store, record['job_id'], case_ids, output_id)
            document, _ = self.batch.store.read_case(case_ids[0])
            mask = next(m for m in document.masks if m.name == name)
            from .batch_statistics import BatchStatisticsDialog
            dialog = BatchStatisticsDialog(self.actions, case_ids, self)
            dialog.segmentation.setText(name)
            dialog.labels.setPlainText('\n'.join(label.name for label in mask.labels))
            dialog.exec(); dialog.deleteLater()
        except Exception as error: self.warn(error)
