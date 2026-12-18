"""AI-08: exact checkpoint inputs, isolated jobs and crash-safe reviewed adoption."""
from dataclasses import replace
import json
from threading import Event
import numpy as np
import pytest

from piriview.ai.runtime import RuntimeJobService
from piriview.ai.runtime import service as runtime_module
from piriview.batch import inference as jobs
from piriview.app import batch_inference as coordinator
from piriview.batch.storage import BatchStore, mutation_lock
from piriview.batch.statistics import StatisticsPlan, read_result, job_path as stats_path
from test_batch import setup_batch, register, activate, checkpoint
from test_ai_adoption import configured
from test_ai_prediction import PredictionProcess


class BatchProcess(PredictionProcess):
    requests = []
    def __init__(self, argv, cwd, env, **kwargs):
        super().__init__(argv, cwd, env, **kwargs)
        request = json.loads((cwd / 'request.json').read_text())
        type(self).requests.append(request)
        result = json.loads((cwd / 'result.json').read_text())
        if request['protocol'] == 4:
            prior = request['setup']
            result.update(setup_reused=bool(prior), setup_origin=prior['qualified_job_id'] if prior else None)
        (cwd / 'result.json').write_text(json.dumps(result))


@pytest.fixture
def batch(tmp_path, monkeypatch):
    c = setup_batch(tmp_path)
    cases = [register(c, tmp_path, i) for i in (1, 2, 3)]
    model_root = tmp_path / 'models'; model_root.mkdir()
    models, entry, workflows = configured(model_root)
    runtime = RuntimeJobService(tmp_path / 'runtime', c.current_user.user_id)
    interpreter = tmp_path / 'python.exe'; interpreter.write_bytes(b'test interpreter')
    runtime.configure(interpreter, trusted=True)
    BatchProcess.requests = []; BatchProcess.mode = 'success'; BatchProcess.hook = None; BatchProcess.stopped = False
    monkeypatch.setattr(runtime_module, 'OwnedProcess', BatchProcess)
    plan = jobs.InferencePlan('image', workflow_id='generic', workflow_revision=1)
    review = jobs.review_plan(plan, models, workflows)
    job = c.batch.create_inference_job(tuple(i.case_id for i in cases), plan, review, runtime.configuration(),
                                      trusted=True, hu_confirmed=True)
    yield c, cases, runtime, models, workflows, job
    runtime.shutdown()


def run(batch, **options):
    c, _, runtime, models, workflows, job = batch
    return c.batch.run_inference_job(job, runtime, models, workflows, **options)


def accept(batch, index=0):
    c, cases, _, _, _, job = batch
    pending, digest = coordinator.review_candidate(c.batch.store, job, cases[index].case_id)
    return c.batch.accept_inference_case(job, cases[index].case_id,
        reviewed_outputs=tuple(p.output_id for p in pending), expected_candidate_sha256=digest)


def test_batch_is_viewer_independent_and_setup_reused_with_new_predictions_only(batch):
    c, cases, runtime, _, _, job = batch
    before = c.project_stamp(); original = c.batch.store.digest
    record = run(batch)
    assert [r['status'] for r in record['cases']] == ['awaiting_review'] * 3, record
    assert c.project_stamp() == before and c.batch.store.digest == original
    assert [r['setup'] is not None for r in BatchProcess.requests] == [False, False, True, True, True, True]
    assert all(r['protocol'] == 4 for r in BatchProcess.requests)
    assert not runtime.pending_predictions(record['cases'][0]['run_id'])
    pending, digest = coordinator.review_candidate(c.batch.store, job, cases[0].case_id)
    assert [p.labels.values.shape for p in pending] == [(5, 4, 3), (1, 4, 3)]
    with pytest.raises(ValueError, match='every exact output'):
        c.batch.accept_inference_case(job, cases[0].case_id, reviewed_outputs=('volume',), expected_candidate_sha256=digest)
    accept(batch)
    case = c.batch.store.catalogue.case(cases[0].case_id)
    assert len(case.checkpoints) == 2 and case.workflow_state == 'saved'
    document, _ = c.batch.store.read_case(case.case_id)
    assert len(document.masks) == 3 and not np.any(document.masks[0].values)
    assert all(m.prediction_provenance and all(l.origin == 'ai_prediction' for l in m.labels) for m in document.masks[1:])
    assert c.project_stamp() == before
    requests = len(BatchProcess.requests)
    assert run(batch)['cases'][0]['status'] == 'accepted'
    assert len(BatchProcess.requests) == requests


def test_recovery_after_catalogue_commit_before_journal_write_does_not_duplicate(batch, monkeypatch):
    c, cases, _, _, _, job = batch
    run(batch)
    original = jobs.write_job
    def interrupted(path, record):
        if record['cases'][0]['status'] == 'accepted': raise OSError('Simulated crash after commit')
        original(path, record)
    monkeypatch.setattr(jobs, 'write_job', interrupted)
    with pytest.raises(OSError, match='crash'): accept(batch)
    assert len(c.batch.store.catalogue.case(cases[0].case_id).checkpoints) == 2
    monkeypatch.setattr(jobs, 'write_job', original)
    c.batch.attach(BatchStore.open(c.batch.store.path, user=c.current_user))
    count = len(BatchProcess.requests)
    assert run(batch)['cases'][0]['status'] == 'accepted'
    assert len(BatchProcess.requests) == count
    assert len(c.batch.store.catalogue.case(cases[0].case_id).checkpoints) == 2


def test_failure_isolation_and_explicit_case_retry(batch):
    _, cases, _, _, _, _ = batch
    calls = []
    def hook():
        calls.append(1)
        BatchProcess.mode = 'crash' if len(calls) == 3 else 'success'
    BatchProcess.hook = hook
    record = run(batch)
    assert [r['status'] for r in record['cases']] == ['awaiting_review', 'failed', 'awaiting_review'], record
    assert BatchProcess.requests[3]['setup'] is None  # Worker failure discarded the whole shared qualification.
    BatchProcess.hook = None
    record = run(batch, case_ids=(cases[1].case_id,))
    assert all(r['status'] == 'awaiting_review' for r in record['cases'])


def test_cancel_stops_worker_and_resume_retains_completed_outputs(batch):
    cancel = Event()
    def progress(value, text):
        if '2/3' in text: cancel.set()
    record = run(batch, cancel=cancel, progress=progress)
    assert record['cases'][0]['status'] == 'awaiting_review'
    assert record['cases'][1]['status'] == 'cancelled'
    run_id = record['cases'][0]['run_id']
    resumed = run(batch)
    assert resumed['cases'][0]['run_id'] == run_id
    assert all(r['status'] == 'awaiting_review' for r in resumed['cases'])


def test_changed_case_and_corrupt_candidate_never_overwrite_annotations(batch):
    c, cases, _, _, _, job = batch
    run(batch)
    activate(c, cases[0]); checkpoint(c, notes='Manual work after inference'); c.batch.end()
    with pytest.raises(ValueError, match='changed'): accept(batch)
    row = jobs.read_job(c.batch.store, job)['cases'][1]
    file = jobs.candidate_path(jobs.job_path(c.batch.store, job), row) / '0.npy'
    file.write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='labels changed'): accept(batch, 1)
    record = run(batch)
    assert [r['status'] for r in record['cases']] == ['changed', 'failed', 'awaiting_review']
    assert len(c.batch.store.catalogue.case(cases[1].case_id).checkpoints) == 1


def test_statistics_reuses_accepted_output_associations(batch, tmp_path):
    c, cases, _, _, _, job = batch
    run(batch); accept(batch)
    name = coordinator.statistics_selection(c.batch.store, job, (cases[0].case_id,), 'volume')
    plan = StatisticsPlan(('image',), ('target',), segmentation_name=name, metric_ids=('region_count', 'mean'))
    stats = c.batch.create_statistics_job((cases[0].case_id,), plan)
    record = c.batch.run_statistics_job(stats)
    assert record['cases'][0]['status'] == 'succeeded', record
    result = read_result(stats_path(c.batch.store, stats), record['cases'][0])
    assert next(m.value for m in result.metrics if m.metric_id == 'region_count') == 60
    c.batch.export_statistics_job(stats, tmp_path / 'predictions.zip', 'csv_zip')
    with pytest.raises(ValueError, match='accepted'):
        coordinator.statistics_selection(c.batch.store, job, (cases[1].case_id,), 'volume')


def test_batch_lease_ignores_viewer_barrier_but_excludes_other_jobs(batch):
    _, _, runtime, _, _, _ = batch
    with runtime.batch_session(runtime.configuration()) as epoch:
        runtime.invalidate_predictions()
        assert runtime._valid_epoch(epoch)
        with pytest.raises(runtime_module.RuntimeError, match='reserved'): runtime.submit('diagnostic.echo')
        with pytest.raises(runtime_module.RuntimeError): runtime.configure(runtime.jobs_root / 'none.exe', trusted=True)
    assert not runtime._valid_epoch(epoch)


def test_changed_original_source_isolated_before_runtime_launch(batch, tmp_path):
    c, _, _, _, _, _ = batch
    path = tmp_path / 'case-2.nii'; path.write_bytes(path.read_bytes() + b'changed')
    record = run(batch)
    assert [r['status'] for r in record['cases']] == ['awaiting_review', 'failed', 'awaiting_review']
    assert 'changed' in record['cases'][1]['reason']
    assert len(BatchProcess.requests) == 4


def test_original_change_during_worker_prevents_durable_candidate(batch, tmp_path):
    path = tmp_path / 'case-1.nii'
    def change():
        BatchProcess.hook = None
        path.write_bytes(path.read_bytes() + b'changed during inference')
    BatchProcess.hook = change
    record = run(batch)
    assert record['cases'][0]['status'] == 'failed'
    assert not record['cases'][0]['candidate_sha256']
    assert all(r['status'] == 'awaiting_review' for r in record['cases'][1:])


def test_missing_explicit_mapping_is_per_case_failure_without_viewer_fallback(batch):
    c, cases, runtime, models, workflows, _ = batch
    plan = jobs.InferencePlan('missing-channel', workflow_id='generic', workflow_revision=1)
    job = c.batch.create_inference_job((cases[0].case_id,), plan, jobs.review_plan(plan, models, workflows),
                                      runtime.configuration(), trusted=True, hu_confirmed=True)
    record = c.batch.run_inference_job(job, runtime, models, workflows)
    assert record['cases'][0]['status'] == 'failed' and 'channel' in record['cases'][0]['reason']
    assert not BatchProcess.requests


def test_changed_runtime_requires_new_review_and_recovery_needs_no_models(batch, tmp_path):
    c, cases, runtime, models, workflows, job = batch
    run(batch)
    changed = tmp_path / 'changed.exe'; changed.write_bytes(b'changed runtime')
    runtime.configure(changed, trusted=True)
    with pytest.raises(ValueError, match='changed'): run(batch)
    runtime.shutdown()
    # Reading/accepting validated durable outputs is independent of model installs/runtime.
    models.root.rename(tmp_path / 'removed-models')
    accept(batch)
    assert len(c.batch.store.catalogue.case(cases[0].case_id).checkpoints) == 2


def test_checkpoint_lock_failed_acceptance_and_cancel_leave_recoverable_pending(batch):
    c, cases, _, _, _, job = batch
    run(batch)
    with mutation_lock(c.batch.store.lock_path):
        with pytest.raises(ValueError, match='Another local process'): accept(batch)
    cancel = Event(); cancel.set()
    row = jobs.read_job(c.batch.store, job)['cases'][0]
    with pytest.raises(ValueError, match='cancelled'):
        c.batch.accept_inference_case(job, cases[0].case_id, reviewed_outputs=row['output_ids'],
            expected_candidate_sha256=row['candidate_sha256'], cancel=cancel)
    assert jobs.read_job(c.batch.store, job)['cases'][0]['status'] == 'awaiting_review'
    accept(batch)
    assert len(c.batch.store.catalogue.case(cases[0].case_id).checkpoints) == 2


def test_crash_before_checkpoint_catalogue_publication_recovers_same_reserved_identity(batch, monkeypatch):
    c, cases, _, _, _, job = batch
    run(batch)
    original = c.batch.store._publish
    monkeypatch.setattr(c.batch.store, '_publish', lambda _: (_ for _ in ()).throw(OSError('before commit')))
    with pytest.raises(OSError, match='before commit'): accept(batch)
    assert len(c.batch.store.catalogue.case(cases[0].case_id).checkpoints) == 1
    monkeypatch.setattr(c.batch.store, '_publish', original)
    accept(batch)
    row = jobs.read_job(c.batch.store, job)['cases'][0]
    assert c.batch.store.catalogue.case(cases[0].case_id).current.file_id == row['output_checkpoint_id']


def test_permissions_rechecked_at_review_acceptance_and_stale_catalogue(batch):
    from piriview.batch.models import Member
    from test_batch_permissions import ANNOTATOR, REVIEWER
    c, cases, _, _, _, job = batch
    run(batch)
    store = c.batch.store
    store.update_members((Member(REVIEWER, ('reviewer',)),))
    store.assign_cases((cases[0].case_id,), reviewer_id=REVIEWER.user_id)
    with pytest.raises(ValueError, match='permission'):
        BatchStore.open(store.path, user=ANNOTATOR)
    reviewer = BatchStore.open(store.path, user=REVIEWER)
    with pytest.raises(ValueError, match='permission'):
        coordinator.review_candidate(reviewer, job, cases[1].case_id)
    pending, digest = coordinator.review_candidate(reviewer, job, cases[0].case_id)
    store.assign_cases((cases[0].case_id,), reviewer_id=None)
    with pytest.raises(ValueError, match='changed'):
        coordinator.accept_candidate(reviewer, job, cases[0].case_id, reviewed_outputs=('volume', 'slice'), expected_candidate_sha256=digest)
    reviewer = BatchStore.open(store.path, user=REVIEWER)
    with pytest.raises(ValueError, match='permission'):
        coordinator.accept_candidate(reviewer, job, cases[0].case_id, reviewed_outputs=('volume', 'slice'), expected_candidate_sha256=digest)


def test_manual_slice_overrides_and_standalone_2d_are_not_broadcast(batch):
    c, cases, runtime, models, workflows, _ = batch
    base = jobs.InferencePlan('image', workflow_id='generic', workflow_revision=1)
    review = jobs.review_plan(base, models, workflows)
    data = review.description
    node = next(n for n in data['workflow']['nodes'] if n['operation'] == 'geometry.select_label_slice')
    node['parameters']['manual_slice_override'] = 2
    with pytest.raises(ValueError, match='per-case'):
        jobs.validate_review(base, replace(review, description_json=json.dumps(data)))
    model = dict(review.models)['second']
    plan = jobs.InferencePlan('image', install_id=model.install_id, component_id=model.component_id)
    with pytest.raises(ValueError, match='per-case'):
        c.batch.create_inference_job((cases[0].case_id,), plan, model, runtime.configuration(), trusted=True, hu_confirmed=True)


def test_output_associations_reject_changed_manifest_and_symlink(batch, tmp_path):
    c, cases, _, _, _, job = batch
    run(batch)
    row = jobs.read_job(c.batch.store, job)['cases'][0]
    directory = jobs.candidate_path(jobs.job_path(c.batch.store, job), row)
    manifest = directory / 'outputs.json'
    raw = manifest.read_bytes()
    data = json.loads(raw); data['case_id'] = cases[1].case_id
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='evidence changed'): accept(batch)
    manifest.write_bytes(raw)
    if __import__('os').name != 'nt':
        original = directory / '0.npy'; moved = tmp_path / 'other.npy'; original.rename(moved); original.symlink_to(moved)
        with pytest.raises(ValueError, match='labels changed'): accept(batch)


def test_active_case_blocks_batch_commit_without_discarding_edits(batch):
    c, cases, _, _, _, _ = batch
    run(batch); activate(c, cases[0])
    with pytest.raises(ValueError, match='Save and End'): accept(batch)
    assert c.batch.active_case_id == cases[0].case_id


def test_prediction_outputs_cannot_be_declared_reference_without_existing_review_path(batch, tmp_path):
    from piriview.ai.contracts import TargetCompleteness, TargetRole
    from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot
    c, cases, _, _, _, _ = batch
    run(batch); accept(batch)
    c.batch.store.review_cases((cases[0].case_id,), 'ready', c.current_user, '', requirements_confirmed=True)
    with pytest.raises(ValueError, match='prediction|Prediction'):
        create_dataset_snapshot(c.batch.store, (DatasetCaseSelection(cases[0].case_id, TargetCompleteness.PARTIAL, TargetRole.REFERENCE),),
            c.current_user, tmp_path / 'forbidden.json', 'dataset:forbidden')


def test_output_review_requires_every_output_and_renders_native_slice(batch, tmp_path):
    from PySide6.QtWidgets import QApplication, QDialog
    from piriview.ui.batch_inference import BatchOutputReview
    app = QApplication.instance() or QApplication([])
    c, cases, _, _, _, job = batch
    run(batch)
    pending, _ = coordinator.review_candidate(c.batch.store, job, cases[0].case_id)
    dialog = BatchOutputReview(pending, 'Synthetic case')
    dialog.show(); app.processEvents()
    assert not dialog.accept_button.isEnabled()
    dialog.confirm.setChecked(True)
    assert not dialog.accept_button.isEnabled()
    dialog.output.setCurrentIndex(1); dialog.confirm.setChecked(True)
    assert dialog.accept_button.isEnabled() and dialog.slice.maximum() == 0
    assert 'single_slice' in dialog.legend.text()
    assert dialog.grab().save(str(tmp_path / 'batch-output-review.png'))
    dialog.accept(); assert dialog.result() == QDialog.DialogCode.Accepted
    dialog.deleteLater(); app.processEvents()


def test_batch_inference_dialog_uses_explicit_choices_and_saved_run_table(batch, tmp_path):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    from piriview.ui.batch_inference import BatchInferenceDialog
    app = QApplication.instance() or QApplication([])
    c, cases, runtime, models, workflows, _ = batch
    actions = SimpleNamespace(batch=c.batch, window=SimpleNamespace(ai_runtime=runtime, ai_registry=models,
                                ai_palette=SimpleNamespace(workflow_registry=workflows)))
    dialog = BatchInferenceDialog(actions, tuple(case.case_id for case in cases))
    dialog.show(); app.processEvents()
    assert dialog.channel.currentData() is None and dialog.choice.currentData() is None
    assert not dialog.run_button.isEnabled() and dialog.table.rowCount() == 3
    dialog.choice.setCurrentIndex(1); dialog.channel.setCurrentIndex(1)
    assert dialog.plan().channel == 'image'
    dialog.trust.setChecked(True); dialog.device.setCurrentIndex(1)
    assert not dialog.trust.isChecked() and not dialog.run_button.isEnabled()
    assert dialog.grab().save(str(tmp_path / 'batch-inference.png'))
    dialog.close(); dialog.deleteLater(); app.processEvents()
