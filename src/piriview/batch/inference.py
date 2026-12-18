"""Durable AI-08 run references under BatchStore, not another case catalogue.

Unreviewed candidates are private run artifacts. Only explicit acceptance appends
an immutable case checkpoint. A preallocated checkpoint identity closes the
catalogue-commit/journal-write crash window without adopting an output twice.
"""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import os
import shutil
from pathlib import Path
import tempfile
from uuid import UUID, uuid4

import numpy as np

from piriview import __version__
from piriview.ai.contracts import strict_json_loads
from piriview.ai.runtime.prediction import PendingPrediction
from piriview.batch.models import identity, digest as check_digest
from piriview.batch.storage import atomic_write
from piriview.core.provenance import Attribution, attribution_from_dict
from piriview.project.sources import hash_file

MAX_JSON = 8 * 1024**2
STATES = {'pending', 'running', 'awaiting_review', 'accepted', 'failed', 'cancelled', 'changed', 'rejected'}


@dataclass(frozen=True)
class InferencePlan:
    channel: str
    device: str = 'cpu'
    install_id: str = ''
    component_id: str = ''
    workflow_id: str = ''
    workflow_revision: int = 0
    destination: str = 'new_predictions'
    replacement: str = 'never'

    def __post_init__(self):
        for key in ('channel', 'device', 'install_id', 'component_id', 'workflow_id'):
            value = getattr(self, key)
            if type(value) is not str or len(value) > 256:
                raise ValueError('Invalid batch inference selection')
        if not self.channel.strip() or self.device not in {'cpu', *(f'cuda:{i}' for i in range(16))}:
            raise ValueError('Choose an explicit CT source channel and device')
        if type(self.workflow_revision) is not int:
            raise ValueError('Select one saved workflow revision')
        if self.workflow_id:
            if self.install_id or self.component_id or self.workflow_revision < 1:
                raise ValueError('Select one workflow, not a mixture of model settings')
        elif not self.install_id or not self.component_id or self.workflow_revision:
            raise ValueError('Select one saved workflow or 3D model component')
        if self.destination != 'new_predictions' or self.replacement != 'never':
            raise ValueError('Batch outputs must be new predictions; replacement is not supported')

    @classmethod
    def from_record(cls, value):
        if type(value) is not dict or set(value) != set(cls.__dataclass_fields__):
            raise ValueError('Invalid inference plan')
        return cls(**value)


def review_plan(plan, models, workflows):
    from piriview.ai.runtime.qualification import review_model
    from piriview.ai.runtime.workflow import review_workflow
    review = (review_workflow(workflows, plan.workflow_id, plan.workflow_revision) if plan.workflow_id
              else review_model(models, plan.install_id, plan.component_id))
    validate_review(plan, review)
    return review


def validate_review(plan, review):
    from piriview.ai.runtime.qualification import ModelReview
    from piriview.ai.runtime.workflow import WorkflowReview
    if plan.workflow_id:
        if not isinstance(review, WorkflowReview) or (review.workflow_id, review.revision) != (plan.workflow_id, plan.workflow_revision):
            raise ValueError('Workflow review does not match the explicit batch plan')
        workflow = review.description['workflow']
        for node in workflow['nodes']:
            value = node.get('parameters', {}).get('manual_slice_override')
            if isinstance(value, str) and value.startswith('$'):
                value = workflow['parameters'][value[1:]]['value']
            if value is not None:
                raise ValueError('Manual captured slice overrides require per-case review; they cannot be broadcast across a batch')
    else:
        if not isinstance(review, ModelReview) or (review.install_id, review.component_id) != (plan.install_id, plan.component_id):
            raise ValueError('Model review does not match the explicit batch plan')
        component = review.description['component']
        if component['inputs'][0]['spatial_dimensions'] == 2 or component['adapter'].get('representation_mode') == 'selected_slices':
            raise ValueError('Standalone 2D inference needs a per-case slice selection; use a saved automatic slice-selection workflow')


def require_cases(store, case_ids, *, edit=True):
    store.verify_current()
    for case_id in case_ids:
        store.require('read', case_id=case_id)
        if edit:
            store.require('edit', case_id=case_id)


def job_root(store):
    path = store.data_root / 'inference'
    base = store.path.parent.resolve()
    for part in (store.data_root.parent, store.data_root, path):
        if part.is_symlink() or not part.resolve().is_relative_to(base):
            raise ValueError('Inference path escapes the selected Batch Workspace')
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_path(store, job_id):
    identity(job_id)
    root = job_root(store)
    path = root / job_id
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Inference directory cannot be a symbolic link')
    return path


def candidate_path(path, row):
    identity(row['case_id']); identity(row['candidate_id'])
    for part in (path / row['case_id'], path / row['case_id'] / row['candidate_id']):
        if part.is_symlink() or not part.resolve().is_relative_to(path.resolve()):
            raise ValueError('Unsafe inference candidate directory')
    return part


def write_job(path, record):
    raw = json.dumps(record, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if len(raw) > MAX_JSON:
        raise ValueError('Inference journal exceeds metadata limit')
    atomic_write(path / 'job.json', raw)


def create_job(store, case_ids, plan, review, engine, *, trusted=False, hu_confirmed=False,
               scientific_acknowledged=False):
    if not isinstance(plan, InferencePlan) or not 1 <= len(case_ids) <= 128 or len(set(case_ids)) != len(case_ids):
        raise ValueError('Select 1–128 distinct cases and an explicit inference plan')
    if trusted is not True or hu_confirmed is not True or not engine:
        raise ValueError('Review and trust the exact model/runtime and confirm every selected channel is CT/HU')
    validate_review(plan, review)
    if (type(engine) is not dict or set(engine) != {'profile_id', 'interpreter', 'executable_sha', 'consent_at'}
            or engine['profile_id'] != store.user.user_id):
        raise ValueError('Reviewed runtime must belong to the initiating user')
    if plan.workflow_id and review.description['workflow']['policies'].get('scientific_warning') and scientific_acknowledged is not True:
        raise ValueError('Acknowledge the workflow scientific warning')
    require_cases(store, case_ids)
    job_id = uuid4().hex
    path = job_path(store, job_id); path.mkdir()
    record = dict(format='PiriView batch inference', schema_version=1, job_id=job_id,
        project_id=store.catalogue.definition.project_id, software_version=__version__,
        created_by=asdict(Attribution.capture(store.user)), plan=asdict(plan),
        review_sha256=review.sha256, engine=engine, scientific_acknowledged=scientific_acknowledged,
        cases=[dict(case_id=c.case_id, case_name=c.name, checkpoint_file_id=c.current.file_id,
                    checkpoint_sha256=c.current.sha256, candidate_id=uuid4().hex,
                    output_checkpoint_id=uuid4().hex, status='pending', reason='',
                    run_id='', candidate_sha256='', output_ids=[], output_map_ids=[])
               for c in (store.catalogue.case(i) for i in case_ids)])
    write_job(path, record)
    return job_id


def read_json(path):
    if path.is_symlink() or path.stat().st_size > MAX_JSON:
        raise ValueError('Unsafe or oversized inference metadata')
    return strict_json_loads(path.read_bytes())


def read_job(store, job_id, *, case_ids=None):
    record = read_json(job_path(store, job_id) / 'job.json')
    if (type(record) is not dict or set(record) != {'format', 'schema_version', 'job_id', 'project_id',
            'software_version', 'created_by', 'plan', 'review_sha256', 'engine', 'scientific_acknowledged', 'cases'}
            or record['format'] != 'PiriView batch inference' or record['schema_version'] != 1
            or record['job_id'] != job_id or record['project_id'] != store.catalogue.definition.project_id):
        raise ValueError('Inference journal belongs to another project or unsupported format')
    InferencePlan.from_record(record['plan']); attribution_from_dict(record['created_by'])
    check_digest(record['review_sha256'])
    if type(record['scientific_acknowledged']) is not bool or type(record['engine']) is not dict:
        raise ValueError('Invalid inference consent record')
    if type(record['software_version']) is not str or len(record['software_version']) > 128:
        raise ValueError('Invalid inference software version')
    rows = record['cases']
    if type(rows) is not list or not 1 <= len(rows) <= 128:
        raise ValueError('Invalid inference case list')
    for row in rows:
        if type(row) is not dict or set(row) != {'case_id', 'case_name', 'checkpoint_file_id', 'checkpoint_sha256',
                'candidate_id', 'output_checkpoint_id', 'status', 'reason', 'run_id', 'candidate_sha256', 'output_ids', 'output_map_ids'}:
            raise ValueError('Invalid inference case record')
        for key in ('case_id', 'checkpoint_file_id', 'candidate_id', 'output_checkpoint_id'):
            identity(row[key])
        check_digest(row['checkpoint_sha256'])
        if row['candidate_sha256']: check_digest(row['candidate_sha256'])
        if row['run_id']: UUID(row['run_id'])
        if row['status'] not in STATES or any(type(row[k]) is not str or len(row[k]) > 4096 for k in ('case_name', 'reason')):
            raise ValueError('Invalid inference status')
        for key in ('output_ids', 'output_map_ids'):
            if (type(row[key]) is not list or len(row[key]) > 16 or len(set(row[key])) != len(row[key])
                    or any(type(v) is not str or not v or len(v) > 256 for v in row[key])):
                raise ValueError('Invalid inference output association')
    if len({r['case_id'] for r in rows}) != len(rows):
        raise ValueError('Duplicate inference case')
    row_ids = tuple(r['case_id'] for r in rows)
    selected = row_ids if case_ids is None else tuple(case_ids)
    if not selected or len(set(selected)) != len(selected) or not set(selected) <= set(row_ids):
        raise ValueError('Inference case selection must belong to this saved run')
    require_cases(store, selected, edit=False)
    return record


def list_jobs(store):
    store.require('read')
    records = []
    for path in job_root(store).iterdir():
        if path.is_dir() and not path.is_symlink():
            try: records.append(read_job(store, path.name))
            except (ValueError, OSError, KeyError, TypeError): continue
    return tuple(sorted(records, key=lambda r: r['created_by']['recorded_at'], reverse=True))


def save_candidate(path, row, pending):
    if not pending or len(pending) > 16 or len({p.output_id for p in pending}) != len(pending):
        raise ValueError('Missing, excessive or duplicated prediction outputs')
    target = candidate_path(path, row); target.mkdir(parents=True, exist_ok=True)
    from piriview.segmentation.service import SegmentationService
    required = sum(p.labels.values.nbytes for p in pending)
    if required > SegmentationService.HISTORY_BYTES:
        raise ValueError('Combined predictions exceed the existing 256 MiB atomic acceptance budget')
    if shutil.disk_usage(target).free < required + 256 * 1024**2:
        raise ValueError('Insufficient disk space for durable prediction outputs')
    outputs = []
    for index, item in enumerate(pending):
        if item.job_id != row['run_id']:
            raise ValueError('Prediction belongs to another runtime job')
        label_path = target / f'{index}.npy'
        if label_path.is_symlink(): raise ValueError('Unsafe candidate output file')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=target, suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                np.save(stream, item.labels.values, allow_pickle=False)
                stream.flush(); os.fsync(stream.fileno())
            os.replace(temporary, label_path)
        finally:
            if temporary: temporary.unlink(missing_ok=True)
        outputs.append(dict(output_id=item.output_id, sha256=hash_file(label_path),
            slice_index=item.source.slice_index, evidence_json=item.evidence_json,
            run_evidence_json=item.run_evidence_json, initiated_by=asdict(item.initiated_by),
            source_content_sha256=item.source_content_sha256, source_geometry_sha256=item.source_geometry_sha256))
    manifest = dict(case_id=row['case_id'], checkpoint_sha256=row['checkpoint_sha256'],
                    run_id=row['run_id'], outputs=outputs)
    raw = json.dumps(manifest, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    if len(raw) > MAX_JSON: raise ValueError('Candidate evidence exceeds metadata limit')
    atomic_write(target / 'outputs.json', raw)
    row.update(candidate_sha256=hashlib.sha256(raw).hexdigest(), output_ids=[p.output_id for p in pending],
               status='awaiting_review', reason='Inspect every output and coverage before append-only acceptance')


def load_candidate(path, row, source):
    from piriview.ai.execution.geometry import content_digest, geometry_digest
    target = candidate_path(path, row)
    manifest = target / 'outputs.json'
    value = read_json(manifest)
    if not row['candidate_sha256'] or hash_file(manifest) != row['candidate_sha256']:
        raise ValueError('Candidate evidence changed or was not durably completed')
    if (set(value) != {'case_id', 'checkpoint_sha256', 'run_id', 'outputs'}
            or any(value[k] != row[k] for k in ('case_id', 'checkpoint_sha256', 'run_id'))
            or type(value['outputs']) is not list or not 1 <= len(value['outputs']) <= 16
            or [v['output_id'] for v in value['outputs']] != row['output_ids']):
        raise ValueError('Candidate output association differs from the selected case')
    snapshot = source.snapshot
    content = content_digest(snapshot.values)
    geometry = geometry_digest(snapshot.values.shape, np.asarray(snapshot.affine).reshape(4, 4))
    result = []
    for index, item in enumerate(value['outputs']):
        if (item['source_content_sha256'], item['source_geometry_sha256']) != (content, geometry):
            raise ValueError('Candidate no longer matches original case values/geometry')
        scoped = replace(source, slice_index=item['slice_index'])
        evidence = strict_json_loads(item['evidence_json'])
        component = evidence['model']['component']; scoped.validate(component)
        label_path = target / f'{index}.npy'
        shape = scoped.spatial().values.shape
        if (label_path.is_symlink() or label_path.stat().st_size > int(np.prod(shape)) * 2 + 4096
                or hash_file(label_path) != item['sha256']):
            raise ValueError('Candidate labels changed or exceed their native-grid bound')
        values = np.load(label_path, allow_pickle=False, mmap_mode='r')
        if values.dtype != np.uint16 or values.shape != shape:
            raise ValueError('Candidate dtype or source coverage changed')
        labels = scoped.spatial().with_labels(values, [v['value'] for v in component['outputs'][0]['labels']],
                       require_foreground=component['empty_prediction_policy'] == 'failure')
        # Reconcile the durable transport with AI-01's original result, not just
        # the journal's status or a matching filename.
        from piriview.ai.contracts import RunRequest, RunResult
        run = strict_json_loads(item['run_evidence_json'])
        request = RunRequest.from_dict(run['run_request'])
        result_record = RunResult.from_dict(run['run_result'])
        output = next((o for o in result_record.outputs if o.port == item['output_id']), None)
        if (request.run_id != row['run_id'] or result_record.run_id != row['run_id'] or result_record.status != 'succeeded'
                or len(request.inputs) != 1 or request.inputs[0].source_id != snapshot.owner_id
                or request.inputs[0].content_sha256 != content or request.inputs[0].geometry_sha256 != geometry
                or output is None or output.content_sha256 != content_digest(labels.values)
                or output.geometry_sha256 != geometry_digest(labels.values.shape, labels.affine)
                or output.coverage != labels.coverage):
            raise ValueError('Candidate differs from its original run/input/output association')
        result.append(PendingPrediction(row['run_id'], source.epoch, scoped, labels, item['evidence_json'],
            item['output_id'], attribution_from_dict(item['initiated_by']), content, geometry, item['run_evidence_json']))
    return tuple(result)


def output_name(record, output_id):
    # Stable and unique across runs; shared by acceptance and STAT-12 selection.
    return f'AI {record["job_id"]} · {output_id}'
