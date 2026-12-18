"""Checkpoint orchestration over AI-06, BatchStore and STAT-12's existing owners."""
from dataclasses import replace
from threading import Event
from time import sleep

from piriview import __version__
from piriview.ai.execution.adoption import prepare_adoption
from piriview.ai.runtime.prediction import PredictionInput
from piriview.ai.runtime.service import RuntimeError as AIRuntimeError
from piriview.batch import inference as jobs
from piriview.batch.geometry import audit_project_document, require_geometry_ready
from piriview.batch.storage import mutation_lock
from piriview.core.provenance import Attribution
from piriview.project.service import prepare_workspace


def prepare_case(store, row, plan, epoch):
    jobs.require_cases(store, (row['case_id'],))
    case = store.catalogue.case(row['case_id'])
    if (case.current.file_id, case.current.sha256) != (row['checkpoint_file_id'], row['checkpoint_sha256']):
        raise ValueError('Case checkpoint changed; start a new run for its current inputs')
    document, resolver = store.read_case(case.case_id)
    prepared = prepare_workspace(document, resolver)
    require_geometry_ready(audit_project_document(case.case_id, case.current.file_id, case.current.sha256,
        document, prepared, required_image_ids={b.dataset_id for b in case.bindings}), 'batch inference')
    matches = [b.dataset_id for b in case.bindings if b.channel_id == plan.channel]
    if len(matches) != 1:
        raise ValueError('Missing or ambiguous explicit CT source channel: ' + plan.channel)
    modality = prepared.imaging.series_by_id(matches[0]).modality.upper()
    if modality not in {'', 'CT', 'IMAGE', 'OT', 'UNKNOWN'}:
        raise ValueError('The mapped source declares ' + modality + ', not CT; HU confirmation cannot override its modality')
    source = PredictionInput(prepared.imaging.acquire_quantitative_snapshot(matches[0], prepared.imaging.catalog_revision),
                             epoch, hu_confirmed=True)
    return prepared, source


def reconcile_accepted(store, record, row):
    """Catalogue publication, not a journal status flag, is acceptance authority."""
    store.verify_current()
    case = store.catalogue.case(row['case_id'])
    checkpoint = next((cp for cp in case.checkpoints if cp.file_id == row['output_checkpoint_id']), None)
    if checkpoint is None:
        if row['status'] == 'accepted':
            raise ValueError('Accepted checkpoint is missing; recovery cannot restart this case')
        return False
    document, resolver = store.read_checkpoint(case.case_id, checkpoint.file_id)
    if resolver.resolve(): raise ValueError('Accepted output original images are missing or changed')
    maps = [m for m in document.masks if m.prediction_provenance and m.prediction_provenance.run_id == row['run_id']]
    if (not maps or {m.prediction_provenance.output_id for m in maps} != set(row['output_ids'])
            or len(maps) != len(row['output_ids'])
            or any(m.name != jobs.output_name(record, m.prediction_provenance.output_id) for m in maps)):
        raise ValueError('Committed checkpoint does not match this inference run and output set')
    channel = jobs.InferencePlan.from_record(record['plan']).channel
    source_ids = [b.dataset_id for b in checkpoint.bindings if b.channel_id == channel]
    if len(source_ids) != 1 or any(m.target_dataset_id != source_ids[0] for m in maps):
        raise ValueError('Committed predictions have the wrong source association')
    row.update(status='accepted', reason='Reviewed predictions retained; no replacement or re-execution',
               output_map_ids=[m.segmentation_id for m in maps])
    return True


def execute_job(store, job_id, runtime, models, workflows, *, cancel=None, progress=None, case_ids=None):
    """Serial coordinator, not an execution engine. Each case uses RuntimeJobService."""
    cancel = cancel if cancel is not None else Event()
    path = jobs.job_path(store, job_id)
    with mutation_lock(path / 'run.lock'):
        record = jobs.read_job(store, job_id)
        if record['software_version'] != __version__:
            raise ValueError('Resume with the original software version or create a new reviewed run')
        plan = jobs.InferencePlan.from_record(record['plan'])
        review = jobs.review_plan(plan, models, workflows)
        if review.sha256 != record['review_sha256'] or runtime.configuration() != record['engine']:
            raise ValueError('Reviewed model/workflow/runtime changed; create a new reviewed run')
        rows = record['cases']
        chosen = set(case_ids) if case_ids is not None else {r['case_id'] for r in rows}
        if not chosen or not chosen <= {r['case_id'] for r in rows}:
            raise ValueError('Retry selection must belong to this saved run')
        jobs.require_cases(store, tuple(chosen))
        with runtime.batch_session(record['engine']) as epoch:
            for index, row in enumerate(rows):
                if row['case_id'] not in chosen: continue
                if cancel.is_set(): break
                def report(stage):
                    if progress: progress(index / len(rows), f'{index+1}/{len(rows)} · {row["case_name"]} · {stage}')
                prepared = source = pending = None
                active_id = None
                try:
                    report('validating checkpoint and permissions')
                    jobs.require_cases(store, (row['case_id'],))
                    if reconcile_accepted(store, record, row):
                        jobs.write_job(path, record); continue
                    if row['status'] == 'rejected': continue
                    prepared, source = prepare_case(store, row, plan, epoch)
                    if row['candidate_sha256']:
                        pending = jobs.load_candidate(path, row, source)
                        row.update(status='awaiting_review', reason='Durable outputs recovered; review before accepting')
                        jobs.write_job(path, record); continue
                    row.update(status='running', reason='Preparing original checkpoint inputs')
                    jobs.write_job(path, record)
                    kwargs = dict(device=plan.device, trusted=True, expected_config=record['engine'],
                                  initiated_by=Attribution.capture(store.user), project_id=store.catalogue.definition.project_id)
                    if plan.workflow_id:
                        active_id = runtime.submit_workflow(workflows, review, source,
                            scientific_acknowledged=record['scientific_acknowledged'], **kwargs)
                    else:
                        active_id = runtime.submit_prediction(models, review, source, **kwargs)
                    row['run_id'] = active_id; jobs.write_job(path, record)
                    last = None
                    while True:
                        runtime.require_confirmed_owner()
                        if cancel.is_set(): runtime.cancel(active_id)
                        status = next((j for j in runtime.jobs() if j.job_id == active_id), None)
                        if status is None: raise ValueError('Runtime job disappeared before a durable outcome')
                        if status.state != last:
                            last = status.state
                            row['reason'] = status.message
                            jobs.write_job(path, record); report(status.state + ': ' + status.message)
                        if status.state not in {'queued', 'preparing', 'running', 'validating', 'cancelling'}: break
                        sleep(.05)
                    if cancel.is_set() or status.state == 'cancelled':
                        row.update(status='cancelled', reason='Cancelled; completed case outputs retained')
                        jobs.write_job(path, record); break
                    if status.state != 'succeeded': raise ValueError(status.message)
                    pending = runtime.pending_predictions(active_id)
                    # A case may change in another process while the worker runs.
                    jobs.require_cases(store, (row['case_id'],))
                    document, resolver = store.read_case(row['case_id'])
                    if resolver.resolve():
                        raise ValueError('Original case source changed during inference; output was not retained')
                    del document, resolver
                    jobs.save_candidate(path, row, pending)
                    jobs.write_job(path, record)
                except (ValueError, OSError, RuntimeError, AIRuntimeError, MemoryError) as error:
                    changed = store.catalogue.case(row['case_id']).current.sha256 != row['checkpoint_sha256']
                    row.update(status='changed' if changed else 'failed', reason=(str(error) or 'Working memory limit exceeded')[:4096])
                    jobs.write_job(path, record)
                finally:
                    if active_id: runtime.discard_prediction(active_id)
                    del prepared, source, pending
                report(row['status'])
        if progress: progress(1., 'Inference stopped; inspect saved per-case outcomes')
        return record


def review_candidate(store, job_id, case_id):
    record = jobs.read_job(store, job_id, case_ids=(case_id,))
    row = next(r for r in record['cases'] if r['case_id'] == case_id)
    if reconcile_accepted(store, record, row): raise ValueError('Outputs already accepted; open the case checkpoint')
    if row['status'] != 'awaiting_review': raise ValueError('This case has no completed outputs awaiting review')
    _, source = prepare_case(store, row, jobs.InferencePlan.from_record(record['plan']), -1)
    return jobs.load_candidate(jobs.job_path(store, job_id), row, source), row['candidate_sha256']


def accept_candidate(store, job_id, case_id, *, reviewed_outputs, expected_candidate_sha256, cancel=None):
    path = jobs.job_path(store, job_id)
    with mutation_lock(path / 'run.lock'):
        record = jobs.read_job(store, job_id, case_ids=(case_id,))
        row = next(r for r in record['cases'] if r['case_id'] == case_id)
        jobs.require_cases(store, (case_id,))
        if reconcile_accepted(store, record, row):
            jobs.write_job(path, record); return record
        if (row['status'] != 'awaiting_review' or not row['output_ids']
                or set(reviewed_outputs) != set(row['output_ids'])
                or expected_candidate_sha256 != row['candidate_sha256']):
            raise ValueError('Inspect every exact output and its coverage before accepting')
        _, source = prepare_case(store, row, jobs.InferencePlan.from_record(record['plan']), -1)
        pending = jobs.load_candidate(path, row, source)
        adoption = prepare_adoption(pending, Attribution.capture(store.user), 0)
        maps = tuple(replace(m, name=jobs.output_name(record, m.prediction_provenance.output_id)) for m in adoption.maps)
        store.append_predictions(case_id, row['checkpoint_file_id'], row['checkpoint_sha256'],
                                 row['output_checkpoint_id'], maps, cancel=cancel)
        reconcile_accepted(store, record, row)
        jobs.write_job(path, record)
        return record


def reject_candidate(store, job_id, case_id):
    path = jobs.job_path(store, job_id)
    with mutation_lock(path / 'run.lock'):
        record = jobs.read_job(store, job_id, case_ids=(case_id,))
        row = next(r for r in record['cases'] if r['case_id'] == case_id)
        jobs.require_cases(store, (case_id,))
        if reconcile_accepted(store, record, row): raise ValueError('Accepted checkpoints cannot be discarded')
        row.update(status='rejected', reason='User rejected these outputs; a new run is required to infer again')
        jobs.write_job(path, record)


def statistics_selection(store, job_id, case_ids, output_id):
    """Exact prediction association for the unchanged STAT-12 plan/service."""
    case_ids = tuple(case_ids)
    chosen = set(case_ids)
    record = jobs.read_job(store, job_id, case_ids=case_ids)
    if not chosen or not chosen <= {r['case_id'] for r in record['cases']}:
        raise ValueError('Select cases from this inference run')
    for row in record['cases']:
        if row['case_id'] not in chosen: continue
        if not reconcile_accepted(store, record, row) or output_id not in row['output_ids']:
            raise ValueError('Statistics requires the explicitly accepted prediction output in every selected case')
        if store.catalogue.case(row['case_id']).current.file_id != row['output_checkpoint_id']:
            raise ValueError('Case changed after prediction acceptance; use Statistics with its current explicit inputs')
    return jobs.output_name(record, output_id)
