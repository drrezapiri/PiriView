"""Immutable dataset snapshots over exact batch checkpoints."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np

from piriview.ai.contracts import (CaseRecord, ContentReference, DatasetSnapshot,
    SplitAssignment, TargetCompleteness, TargetRecord, TargetRole, decode_record,
    encode_record)
from piriview.ai.contracts.common import canonical_json
from piriview.ai.execution.geometry import content_digest, geometry_digest
from piriview.batch.models import Binding, definition_digest
from piriview.batch.storage import check_cancel, mutation_lock, source_bindings
from piriview.core.provenance import Attribution, UserIdentity
from piriview.imaging.models import LoadedImageDataset
from piriview.project.measurements import encode_measurements
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import prepare_workspace
from piriview.project.sources import hash_file


SNAPSHOT_SUFFIX = '.piridataset.json'
MAX_SNAPSHOT_CASES = 1000


@dataclass(frozen=True)
class DatasetCaseSelection:
    case_id: str
    completeness: TargetCompleteness = TargetCompleteness.UNSPECIFIED
    role: TargetRole = TargetRole.REFERENCE
    field_ids: tuple[str, ...] = ()
    image_ids: tuple[str, ...] | None = None
    segmentation_ids: tuple[str, ...] | None = None

    def __post_init__(self):
        if not isinstance(self.case_id, str) or not re.fullmatch(r'[0-9a-f]{32}', self.case_id):
            raise ValueError('Invalid selected case identity')
        if not isinstance(self.completeness, TargetCompleteness) or not isinstance(self.role, TargetRole):
            raise ValueError('Choose an annotation completeness and target role for every case')
        for values in (self.image_ids, self.segmentation_ids):
            if values is not None and (type(values) is not tuple or len(set(values)) != len(values)
                    or any(not isinstance(v, str) or not v for v in values)):
                raise ValueError('Select distinct image/segmentation identities')
        if type(self.field_ids) is not tuple or len(set(self.field_ids)) != len(self.field_ids):
            raise ValueError('Select distinct case fields')


@dataclass(frozen=True)
class DatasetCaseMatch:
    left_case_id: str
    right_case_id: str


@dataclass(frozen=True)
class DatasetMatchResult:
    """Exact source-identity matching only; metric comparison remains AI-11."""
    matches: tuple[DatasetCaseMatch, ...]
    left_only: tuple[str, ...]
    right_only: tuple[str, ...]
    incompatible: tuple[str, ...]


def _identifier(prefix, value):
    """Stable private identifier; raw patient/group text never enters the snapshot."""
    return f'{prefix}-{sha256(value.encode("utf-8")).hexdigest()[:24]}'


def suggested_dataset_id(name, project_id):
    base = re.sub(r'[^a-z0-9._-]+', '-', str(name).casefold()).strip('._-') or 'dataset'
    base = base[:88].rstrip('._-') or 'dataset'
    return f'{base}-{project_id[:8]}'


def _image_affine(dataset):
    geometry = dataset.mpr_geometry
    if not isinstance(dataset, LoadedImageDataset) or geometry is None:
        raise ValueError('Dataset snapshots require scalar images with a regular physical grid')
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    affine[:3, 3] = geometry.origin
    return affine


def segmentation_evidence(masks):
    details = []
    for mask in masks:
        details.append({
            'segmentation_id': mask.segmentation_id,
            'content_sha256': content_digest(mask.values),
            'geometry_sha256': geometry_digest(mask.values.shape, mask.affine),
            'associations': [asdict(item) for item in mask.image_associations],
            'labels': [{'value': label.value, 'name': label.name, 'origin': label.origin,
                        'created_by': asdict(label.created_by),
                        'last_edited_by': None if label.last_edited_by is None else asdict(label.last_edited_by)}
                       for label in mask.labels],
        })
    return details


def _case_content(case, checkpoint, document, prepared, selection, *, unified=False):
    if not case.bindings and not unified:
        raise ValueError(f'{case.name}: segmentation-only cases are unsupported by the current Dataset format; '
                         'it requires a saved image input. Use case export to retain native segmentations.')
    channels = {binding.dataset_id: binding.channel_id for binding in case.bindings}
    if source_bindings(document, channels) != case.bindings:
        raise ValueError(f'{case.name}: checkpoint source pairing no longer matches the case catalogue')
    inputs, input_details, source_grids = {}, [], {}
    for binding in case.bindings:
        dataset = prepared.imaging.loaded_dataset(binding.dataset_id)
        if dataset is None:
            dataset = prepared.imaging.load_series(binding.dataset_id)
        geometry_sha = geometry_digest(dataset.shape, _image_affine(dataset))
        source_grids[binding.dataset_id] = (tuple(dataset.shape), _image_affine(dataset))
        key = _identifier('channel', binding.channel_id)
        reference_id = _identifier('input', case.case_id + '\0' + binding.channel_id)
        inputs[key] = ContentReference(reference_id, binding.content_id, geometry_sha)
        input_details.append({
            'channel_id': binding.channel_id,
            'dataset_id': binding.dataset_id,
            'content_sha256': binding.content_id,
            'geometry_sha256': geometry_sha,
            'study_id': binding.study_id,
            'series_id': binding.series_id,
        })

    source_ids = {binding.dataset_id for binding in case.bindings}
    maps = tuple(mask for mask in document.masks
                 if any(association.target_dataset_id in source_ids for association in mask.image_associations))
    if unified:
        maps = document.masks
    if len(maps) != len(document.masks):
        raise ValueError(f'{case.name}: the current Dataset format cannot represent segmentations without '
                         'a saved image association; no segmentation was omitted or exported.')
    positive = any(np.any(mask.values != 0) for mask in maps)
    partial_prediction = any(mask.prediction_provenance is not None
                             and mask.prediction_provenance.slice_index is not None for mask in maps)
    partial_grid = bool(source_ids) and any(not any(
        tuple(mask.values.shape) == source_grids[a.target_dataset_id][0]
        and np.allclose(mask.affine, source_grids[a.target_dataset_id][1], rtol=0, atol=1e-5)
        for a in mask.image_associations if a.target_dataset_id in source_grids) for mask in maps)
    # Evidence can establish absence/limited coverage, never anatomical completeness.
    if selection.completeness is TargetCompleteness.UNSPECIFIED:
        if not maps:
            selection = replace(selection, completeness=TargetCompleteness.MISSING)
        elif partial_prediction or partial_grid:
            selection = replace(selection, completeness=TargetCompleteness.PARTIAL)
    if (partial_prediction or partial_grid) and selection.completeness in (
            TargetCompleteness.COMPLETE_POSITIVE, TargetCompleteness.COMPLETE_NEGATIVE):
        raise ValueError(f'{case.name}: a single-slice or non-whole-grid annotation has partial coverage; '
                         'unannotated slices cannot be declared complete or negative')
    if selection.completeness is TargetCompleteness.COMPLETE_POSITIVE and not positive:
        raise ValueError(f'{case.name}: “Complete — target present” requires at least one non-background label')
    if selection.completeness is TargetCompleteness.COMPLETE_NEGATIVE and positive:
        raise ValueError(f'{case.name}: “Complete — no target present” conflicts with non-background labels')
    if selection.completeness is TargetCompleteness.MISSING and positive:
        raise ValueError(f'{case.name}: “Missing — no annotation” conflicts with non-background labels')
    if selection.completeness is TargetCompleteness.PARTIAL and not maps:
        raise ValueError(f'{case.name}: a partial annotation requires an associated segmentation')
    has_ai_origin = any(mask.prediction_provenance is not None or
                        any(label.origin == 'ai_prediction' for label in mask.labels) for mask in maps)
    if has_ai_origin and selection.role is TargetRole.REFERENCE:
        raise ValueError(f'{case.name}: an AI-origin annotation cannot silently become a reference; '
                         'choose Reviewed correction or Prediction only')
    from piriview.batch.geometry import (audit_project_document,
        require_geometry_ready)
    geometry = audit_project_document(case.case_id, checkpoint.file_id,
        checkpoint.sha256, document, prepared, required_image_ids=source_ids)
    require_geometry_ready(geometry, 'dataset preparation')

    mask_details = segmentation_evidence(maps)
    measurements = encode_measurements(document.measurements)
    measurement_sha = sha256(json.dumps(measurements, ensure_ascii=False, sort_keys=True,
                                         separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    checkpoint_index = next(index for index, item in enumerate(case.checkpoints) if item.file_id == checkpoint.file_id) + 1
    if selection.completeness is TargetCompleteness.MISSING:
        target = TargetRecord(None, None, selection.role, selection.completeness, None)
    else:
        coverage = ('partial_annotation' if selection.completeness is TargetCompleteness.PARTIAL
                    else 'completeness_not_declared' if selection.completeness is TargetCompleteness.UNSPECIFIED
                    else 'whole_declared_task_input')
        target = TargetRecord(_identifier('target', case.case_id + '\0' + checkpoint.file_id),
                              checkpoint_index, selection.role, selection.completeness, coverage)
    group = _identifier('group', case.patient_id) if case.patient_id.strip() else None
    record = CaseRecord(_identifier('case', case.case_id), group,
                        inputs, {'labels': target})
    detail = {
        'batch_case_id': case.case_id,
        'case_name': case.name,
        'checkpoint_file_id': checkpoint.file_id,
        'checkpoint_sha256': checkpoint.sha256,
        'checkpoint_saved_by': asdict(checkpoint.saved_by),
        'workflow_state': case.workflow_state,
        'review_record_ids': [review.review_id for review in case.reviews
                              if review.checkpoint_file_id == checkpoint.file_id],
        'inputs': input_details,
        'segmentations': mask_details,
        'measurement_count': len(document.measurements),
        'measurements_sha256': measurement_sha,
        'annotation_notes': checkpoint.notes,
        'annotation_limitations': checkpoint.coverage,
        'target_role': selection.role.value,
        'target_completeness': selection.completeness.value,
        'geometry_readiness': geometry.readiness.value,
        'geometry_associations': [item.to_record() for item in geometry.associations],
    }
    return record, detail


def _publish_new(path, raw):
    path = Path(path).expanduser().resolve()
    if not path.parent.is_dir():
        raise FileNotFoundError('Choose an existing folder for the dataset snapshot')
    with mutation_lock(path.with_name(path.name + '.lock')):
        if path.exists() or path.is_symlink():
            raise FileExistsError('Choose a new dataset snapshot file; snapshots are immutable')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(prefix='.piridataset-', suffix='.tmp', dir=path.parent,
                                             delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            if path.exists() or path.is_symlink():
                raise FileExistsError('This dataset snapshot appeared while it was being prepared')
            os.rename(temporary, path)
            temporary = None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return path


def verify_snapshot_content(snapshot):
    """Validate the snapshot's self-identity without resolving external files."""
    if not isinstance(snapshot, DatasetSnapshot):
        raise ValueError('This file is not a PiriView dataset snapshot')
    metadata = snapshot.metadata
    body = {'dataset_id': snapshot.dataset_id, 'revision': snapshot.revision,
            'cases': [record.to_dict() for record in snapshot.cases], 'metadata': metadata}
    if sha256(canonical_json(body)).hexdigest() != snapshot.content_sha256:
        raise ValueError('Dataset snapshot content identity does not match its frozen records')
    return snapshot


def load_dataset_snapshot(path):
    selected = Path(path).expanduser()
    if selected.is_symlink():
        raise ValueError('Choose a regular PiriView dataset snapshot file')
    path = selected.resolve()
    if not path.is_file():
        raise ValueError('Choose a regular PiriView dataset snapshot file')
    return verify_snapshot_content(decode_record(path.read_bytes()))


def _input_signature(case):
    return tuple(sorted((key, item.sha256, item.geometry_sha256)
                        for key, item in case.inputs.items()))


def match_dataset_snapshots(left, right):
    """Match cases by stable identity, then unique exact input content/geometry."""
    left, right = verify_snapshot_content(left), verify_snapshot_content(right)
    left_by_id = {case.case_id: case for case in left.cases}
    right_by_id = {case.case_id: case for case in right.cases}
    matches, incompatible = [], []
    used_left, used_right = set(), set()
    for case_id in sorted(set(left_by_id).intersection(right_by_id)):
        if _input_signature(left_by_id[case_id]) == _input_signature(right_by_id[case_id]):
            matches.append(DatasetCaseMatch(case_id, case_id))
            used_left.add(case_id); used_right.add(case_id)
        else:
            incompatible.append(case_id)
            used_left.add(case_id); used_right.add(case_id)

    def unique_by_signature(cases, used, label):
        result = {}
        for case in cases:
            if case.case_id in used:
                continue
            signature = _input_signature(case)
            if not signature:
                continue  # no image content is available to establish cross-case identity
            if signature in result:
                raise ValueError(f'{label} snapshot has ambiguous cases with the same input content and geometry')
            result[signature] = case.case_id
        return result

    left_signatures = unique_by_signature(left.cases, used_left, 'First')
    right_signatures = unique_by_signature(right.cases, used_right, 'Second')
    for signature in sorted(set(left_signatures).intersection(right_signatures)):
        left_id, right_id = left_signatures[signature], right_signatures[signature]
        matches.append(DatasetCaseMatch(left_id, right_id))
        used_left.add(left_id); used_right.add(right_id)
    return DatasetMatchResult(tuple(matches),
        tuple(case.case_id for case in left.cases if case.case_id not in used_left),
        tuple(case.case_id for case in right.cases if case.case_id not in used_right),
        tuple(incompatible))


def create_dataset_snapshot(store, selections, user, path, dataset_id, name='', cancel=None, *,
                            unified=False, documents=None):
    """Freeze exact reviewed case checkpoints without copying patient arrays."""
    selections = tuple(selections)
    if not 1 <= len(selections) <= MAX_SNAPSHOT_CASES:
        raise ValueError(f'Select between 1 and {MAX_SNAPSHOT_CASES} cases')
    if len({selection.case_id for selection in selections}) != len(selections):
        raise ValueError('A case can appear only once in a dataset snapshot')
    if not isinstance(user, UserIdentity):
        raise ValueError('Dataset snapshot requires an authenticated user')
    store.verify_current()
    initial_digest = store.digest
    cases = {case.case_id: case for case in store.catalogue.cases}
    records, details = [], []
    for selection in selections:
        check_cancel(cancel)
        case = cases.get(selection.case_id)
        if case is None:
            raise ValueError('A selected case is no longer in this Batch Workspace')
        store.require('export', user=user, case_id=case.case_id)
        if not unified or case.workflow_state in ('ready', 'finalized'):
            store.require_current_requirements(case)
        if not unified and case.workflow_state not in ('ready', 'finalized'):
            raise ValueError(f'{case.name}: approve or finalize the current checkpoint before creating a dataset snapshot')
        if not unified and not case.patient_id.strip():
            raise ValueError(f'{case.name}: enter a Patient / group ID before freezing a leakage-safe dataset')
        checkpoint = case.current
        if not unified and not any(review.checkpoint_file_id == checkpoint.file_id and review.action in
                   ('ready', 'finalized', 'legacy_approved')
                   for review in case.reviews):
            raise ValueError(f'{case.name}: the current checkpoint has not been explicitly approved')
        checkpoint_path = store.checkpoint_path(case.case_id, checkpoint.file_id)
        if hash_file(checkpoint_path) != checkpoint.sha256:
            raise ValueError(f'{case.name}: finalized checkpoint is missing or changed')
        document = ProjectSerializer.load(checkpoint_path)
        resolver = store.resolve_checkpoint_sources(document, checkpoint_path)
        if resolver.resolve():
            raise ValueError(f'{case.name}: locate missing or changed original images before freezing the snapshot')
        original_case, original_checkpoint = case, checkpoint
        selection_record = None
        if unified:
            from piriview.batch.dataset_selection import select_document
            document, bindings, selection_record = select_document(document, case.bindings, selection)
            if selection_record['projected']:
                if documents is None:
                    raise ValueError('Dataset subset publication needs a private staging folder')
                checkpoint_path = Path(documents) / (case.case_id + '.piriview')
                ProjectSerializer.save(document, checkpoint_path)
                checkpoint = replace(checkpoint, sha256=hash_file(checkpoint_path), bindings=bindings)
                case = replace(case, bindings=bindings,
                    checkpoints=case.checkpoints[:-1] + (checkpoint,),
                    segmentation_ids=tuple(m.segmentation_id for m in document.masks),
                    target_map_id=case.target_map_id if any(m.segmentation_id == case.target_map_id for m in document.masks) else '',
                    fusion_pair=case.fusion_pair if len(bindings) == 2 else None)
        prepared = prepare_workspace(document, resolver)
        record, detail = _case_content(case, checkpoint, document, prepared, selection, unified=unified)
        if unified:
            detail.update(selection=selection_record, source_checkpoint_sha256=original_checkpoint.sha256,
                batch_project_id=store.catalogue.definition.project_id,
                comments=[asdict(c) for c in original_case.comments],
                review_history=[asdict(r) for r in original_case.reviews],
                checkpoint_history=[dict(file_id=cp.file_id, sha256=cp.sha256, saved_by=asdict(cp.saved_by),
                    payload_included=cp.file_id == original_checkpoint.file_id and not selection_record['projected'])
                    for cp in original_case.checkpoints])
        definitions = {field.field_id: field for field in store.catalogue.definition.case_fields}
        if any(field_id not in definitions or field_id not in case.case_field_ids
               for field_id in selection.field_ids):
            raise ValueError(f'{case.name}: selected case field is not assigned to this case')
        current_values = {field.field_id: field for field in checkpoint.fields}
        detail['case_fields'] = [
            {'field_id': field_id, 'name': definitions[field_id].name,
             'kind': definitions[field_id].kind, 'unit': definitions[field_id].unit,
             **({'categories': list(definitions[field_id].categories)} if unified else {}),
             'value': current_values[field_id].value if field_id in current_values else None,
             'recorded_by': asdict(current_values[field_id].recorded_by) if field_id in current_values else None}
            for field_id in selection.field_ids]
        records.append(record); details.append(detail)
    check_cancel(cancel)
    store.verify_current()
    if store.digest != initial_digest:
        raise ValueError('Batch Workspace changed while preparing the dataset snapshot; retry')
    metadata = {
        'name': str(name or dataset_id),
        'source_policy': 'reference',
        'batch_project_id': store.catalogue.definition.project_id,
        'batch_definition_sha256': definition_digest(store.catalogue.definition),
        'batch_catalogue_sha256_at_creation': initial_digest,
        'partition_status': 'unassigned',
        'cases': details,
    }
    body = {'dataset_id': dataset_id, 'revision': 1,
            'cases': [record.to_dict() for record in records], 'metadata': metadata}
    attribution = Attribution.capture(user)
    snapshot = DatasetSnapshot(dataset_id, 1, attribution.recorded_at,
        attribution, tuple(records), SplitAssignment((), (), ()),
        sha256(canonical_json(body)).hexdigest(), metadata,
        required_features=('batch_dataset_v4',) if unified else ())
    # Round-trip through the strict public contract before publication.
    raw = encode_record(snapshot)
    snapshot = decode_record(raw)
    with mutation_lock(store.lock_path):
        store.verify_current()
        if store.digest != initial_digest:
            raise ValueError('Batch Workspace changed while preparing the dataset snapshot; retry')
        destination = _publish_new(path, raw)
    return destination, snapshot


def verify_dataset_snapshot(path, store):
    """Verify exact historical checkpoints and external source bytes after later edits."""
    snapshot = load_dataset_snapshot(path)
    metadata = snapshot.metadata
    if metadata.get('source_policy') != 'reference' or metadata.get('batch_project_id') != store.catalogue.definition.project_id:
        raise ValueError('Dataset snapshot belongs to another Batch Workspace or unsupported retention policy')
    details = metadata.get('cases')
    if not isinstance(details, tuple) or len(details) != len(snapshot.cases):
        raise ValueError('Dataset snapshot case evidence is incomplete')
    for detail in details:
        case_id, file_id = detail.get('batch_case_id'), detail.get('checkpoint_file_id')
        path = store.checkpoint_path(case_id, file_id)
        if hash_file(path) != detail.get('checkpoint_sha256'):
            raise ValueError('A frozen case checkpoint is missing or changed')
        document = ProjectSerializer.load(path)
        expected = tuple(Binding(item['channel_id'], item['dataset_id'], item['content_sha256'],
                                 item.get('study_id', ''), item.get('series_id', ''))
                         for item in detail['inputs'])
        if source_bindings(document, {item.dataset_id: item.channel_id for item in expected}) != expected:
            raise ValueError('A frozen checkpoint no longer contains the recorded image pairing')
        resolver = store.resolve_checkpoint_sources(document, path)
        if resolver.resolve():
            raise ValueError('A referenced original image is missing or changed')
    return snapshot
