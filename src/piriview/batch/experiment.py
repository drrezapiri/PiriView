"""Reviewed experiment preparation over AI-07 snapshots; no training execution."""
from hashlib import sha256
from pathlib import Path
import platform
from uuid import uuid4

import numpy as np

from piriview import __version__
from piriview.ai.contracts import TrainingExperiment, decode_record, encode_record
from piriview.ai.experiments.dataset import ExperimentDataset
from piriview.ai.experiments.preparation import _semantic_digest
from piriview.ai.contracts.common import canonical_json, thaw_json
from piriview.ai.contracts.dataset import TargetCompleteness, TargetRole, SplitAssignment
from piriview.ai.contracts.experiment import Initialization, InitializationMode
from piriview.ai.contracts.preparation import COMPLETE, ExperimentOptions
from piriview.ai.execution.geometry import content_digest, geometry_digest
from piriview.batch.dataset import (DatasetCaseSelection, _case_content, _image_affine,
    _publish_new, verify_dataset_snapshot)
from piriview.batch.package import MAX_DATASET_SNAPSHOT, open_dataset_package
from piriview.batch.storage import check_cancel, mutation_lock
from piriview.core.provenance import Attribution
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import prepare_workspace
from piriview.project.sources import hash_file


EXPERIMENT_SUFFIX = '.piriexperiment.json'
MAX_EXPERIMENT_BYTES = 16 * 1024**2


def fingerprint(value):
    return sha256(canonical_json(value)).hexdigest()


def open_experiment_dataset(path, store, cancel=None):
    """Retain the existing catalogue's permission and checkpoint authority."""
    store.verify_current()
    path = Path(path).expanduser()
    if path.is_symlink():
        raise ValueError('Choose a regular dataset snapshot or portable dataset folder')
    path = path.resolve()
    if path.is_dir():
        package = open_dataset_package(path, cancel)
        snapshot = package.snapshot
        locations = tuple((case.checkpoint_path, case.source_paths) for case in package.cases)
        retention = 'copied_originals'
    else:
        if not path.is_file() or path.stat().st_size > MAX_DATASET_SNAPSHOT:
            raise ValueError('Invalid or oversized dataset snapshot')
        snapshot = verify_dataset_snapshot(path, store)
        locations = tuple((store.checkpoint_path(d['batch_case_id'], d['checkpoint_file_id']), ())
                          for d in snapshot.metadata['cases'])
        retention = 'reference_reverify_before_every_use'
    if any(not record.inputs or record.patient_group_id is None or detail.get('selection', {}).get('projected')
           for record, detail in zip(snapshot.cases, snapshot.metadata['cases'])):
        raise ValueError('Experiment intake requires whole image cases with known patient groups; this Dataset remains valid for future TRAIN intake')
    if snapshot.metadata.get('batch_project_id') != store.catalogue.definition.project_id:
        raise ValueError('Open the dataset’s original Batch Workspace; import external image/segmentation pairs as cases first')
    for detail in snapshot.metadata['cases']:
        check_cancel(cancel)
        case = store.catalogue.case(detail['batch_case_id'])
        if case is None:
            raise ValueError('A frozen case is no longer in this Batch Workspace')
        store.require('export', case_id=case.case_id)
        if not any((cp.file_id, cp.sha256) == (detail['checkpoint_file_id'], detail['checkpoint_sha256'])
                   for cp in case.checkpoints):
            raise ValueError('Dataset checkpoint is not owned by this case')
        reviews = tuple(review for review in case.reviews if review.checkpoint_file_id == detail['checkpoint_file_id'])
        if not any(review.action in ('ready', 'finalized', 'legacy_ready', 'legacy_approved')
                   for review in reviews):
            raise ValueError('Dataset checkpoint has no historical review evidence')
    return ExperimentDataset(path, snapshot, locations, retention)


def propose_partitions(snapshot, seed, *, excluded=(), external=()):
    """Stable patient-group partitioning, independent of case order and Python RNG."""
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError('Choose a valid integer seed')
    known = {case.case_id for case in snapshot.cases}
    excluded, external = set(excluded), set(external)
    if excluded & external or (excluded | external) - known:
        raise ValueError('Invalid excluded/external case selection')
    included = [case for case in snapshot.cases if case.case_id not in excluded]
    if any(not case.patient_group_id for case in included):
        raise ValueError('Unknown patient grouping blocks leakage-safe splitting')
    held = {case.patient_group_id for case in included if case.case_id in external}
    groups = {case.patient_group_id for case in included} - held
    if len(groups) < 3:
        raise ValueError('At least three independent non-external patient groups are required for train/validation/test')
    groups = sorted(groups, key=lambda group: (fingerprint([seed, group]), group))
    n = max(1, int(len(groups) * .15))
    assignments = {group: ('validation' if i < n else 'test' if i < 2*n else 'train')
                   for i, group in enumerate(groups)}
    assignments.update({group: 'external' for group in held})
    return {case.case_id: ('excluded' if case.case_id in excluded else assignments[case.patient_group_id])
            for case in snapshot.cases}


def preparation_environment(runtime_configuration=None):
    """Pin observed preparation environment, not an unperformed backend qualification."""
    return dict(application=__version__, python=platform.python_version(),
                platform=platform.platform(), numpy=np.__version__,
                runtime_configuration_sha256=fingerprint(runtime_configuration),
                backend_status='not_qualified_for_training')


def _target_evidence(record, detail, selection, recipe, document, prepared, case):
    target = record.targets.get('labels')
    if target is None or target.completeness is TargetCompleteness.MISSING:
        raise ValueError('Missing annotations must be explicitly excluded, never treated as background')
    if target.role is TargetRole.PREDICTION:
        raise ValueError('Predictions cannot be training references; explicitly review a correction first')
    reviews = tuple(review for review in case.reviews if review.checkpoint_file_id == detail['checkpoint_file_id'])
    if target.role is TargetRole.REVIEWED_CORRECTION and not any(
            review.action in ('ready', 'finalized', 'legacy_approved') for review in reviews):
        raise ValueError('Reviewed corrections require approval of this exact checkpoint')
    mask = next((m for m in document.masks if m.segmentation_id == selection.segmentation_id), None)
    if mask is None or not any(m['segmentation_id'] == mask.segmentation_id for m in detail['segmentations']):
        raise ValueError('Choose an associated segmentation frozen in this snapshot')
    ai_origin = mask.prediction_provenance is not None or any(label.origin == 'ai_prediction' for label in mask.labels)
    if ai_origin and target.role is not TargetRole.REVIEWED_CORRECTION:
        raise ValueError('An AI-origin segmentation is not a reviewed reference')
    by_channel = {item['channel_id']: item for item in detail['inputs']}
    if any(channel not in by_channel for channel in recipe.channels):
        raise ValueError('Every case must provide every explicitly mapped recipe channel')
    images = []
    for channel in recipe.channels:
        dataset_id = by_channel[channel]['dataset_id']
        image = prepared.imaging.loaded_dataset(dataset_id) or prepared.imaging.load_series(dataset_id)
        images.append(image)
    primary = images[0]
    affine, shape = _image_affine(primary), tuple(primary.shape)
    for image in images[1:]:
        if tuple(image.shape) != shape or not np.allclose(_image_affine(image), affine, rtol=0, atol=1e-5):
            raise ValueError('Ordered channels must share the exact native physical grid; resampling is not implicit')
    if not any(a.target_dataset_id == primary.dataset_id for a in mask.image_associations):
        raise ValueError('The reference segmentation must be explicitly associated with the first recipe channel')
    full_grid = tuple(mask.values.shape) == shape and np.allclose(mask.affine, affine, rtol=0, atol=1e-5)
    if recipe.dimensionality == '3d':
        if selection.slice_index is not None or selection.slice_completeness or selection.slice_reviewed:
            raise ValueError('3D tasks cannot contain per-case 2D coverage declarations')
        if target.completeness.value not in COMPLETE or not full_grid or (
                mask.prediction_provenance is not None and mask.prediction_provenance.slice_index is not None):
            raise ValueError('3D tasks require complete whole-grid targets; partial slices/ROIs cannot be widened')
        values, completeness = mask.values, target.completeness.value
        coverage = {'kind': 'whole_native_volume', 'shape': list(shape)}
    else:
        z = selection.slice_index
        if z is None or z >= shape[0] or not selection.slice_reviewed or selection.slice_completeness not in COMPLETE:
            raise ValueError('Review a valid, complete native axial slice separately for this case')
        slice_affine = affine.copy()
        slice_affine[:3, 3] = (affine @ np.array([0, 0, z, 1]))[:3]
        single_plane = (tuple(mask.values.shape) == (1, *shape[1:])
                        and np.allclose(mask.affine, slice_affine, rtol=0, atol=1e-5))
        provenance = mask.prediction_provenance
        if provenance is not None and provenance.slice_index is not None and provenance.slice_index != z:
            raise ValueError('The chosen slice lies outside this annotation’s captured plane')
        if not full_grid and not single_plane:
            raise ValueError('2D coverage must span the exact selected native plane, not a cropped ROI or different grid')
        values = mask.values[z] if full_grid else mask.values[0]
        completeness = selection.slice_completeness
        coverage = {'kind': 'native_axial_slice', 'slice_index': z, 'shape': list(values.shape),
                    'whole_plane_reviewed': True}
    names = {}
    for label in mask.labels:
        if label.name in names:
            raise ValueError('Ambiguous duplicate label names in selected segmentation')
        names[label.name] = label.value
    if any(name not in names for name in recipe.labels):
        raise ValueError('Every recipe label needs an explicit matching name in the selected segmentation')
    mapped = {names[name]: index for index, name in enumerate(recipe.labels, 1)}
    observed = set(int(v) for v in np.unique(values)) - {0}
    if observed - set(mapped):
        raise ValueError('Unmapped foreground labels cannot silently become background')
    positive = bool(observed)
    if positive != (completeness == 'complete_positive'):
        raise ValueError('Target presence conflicts with the selected task’s positive/negative declaration')
    label_counts = {name: int(np.count_nonzero(values == names[name])) for name in recipe.labels}
    image_evidence = []
    for channel, image in zip(recipe.channels, images):
        # Decoded identity catches duplicates stored with different compression/metadata.
        data = image.volume
        image_evidence.append(dict(channel=channel, source_sha256=by_channel[channel]['content_sha256'],
                                   decoded_sha256=_semantic_digest(data),
                                   geometry_sha256=geometry_digest(image.shape, _image_affine(image)),
                                   decoded_bytes=int(data.nbytes)))
    return dict(segmentation_id=mask.segmentation_id, role=target.role.value,
                source_completeness=target.completeness.value, task_completeness=completeness,
                coverage=coverage, labels=[dict(name=name, source_value=names[name], output_value=i)
                                         for i, name in enumerate(recipe.labels, 1)],
                label_voxels=label_counts, target_sha256=content_digest(values),
                semantic_target_sha256=_semantic_digest(values, mapped),
                annotation_sha256=content_digest(mask.values),
                annotation_geometry_sha256=geometry_digest(mask.values.shape, mask.affine),
                annotation_revision=target.annotation_revision, inputs=image_evidence,
                decoded_target_bytes=int(values.size * 2))


def review_experiment(path, store, options, environment, cancel=None):
    """Return a content-backed review; publication re-runs this exact validation."""
    # Strict JSON roundtrip also freezes caller-owned input collections.
    import json
    options = ExperimentOptions.from_dict(json.loads(canonical_json(options.to_dict())))
    dataset = open_experiment_dataset(path, store, cancel)
    initial = store.digest
    snapshot = dataset.snapshot
    selected = {item.case_id: item for item in options.cases}
    if set(selected) != {case.case_id for case in snapshot.cases}:
        raise ValueError('Account for every snapshot case, including explicit exclusions')
    output = Path(options.output_directory).expanduser()
    if not output.is_absolute() or output.exists() or output.is_symlink() or not output.parent.is_dir():
        raise ValueError('Choose a new, absolute training output directory under an existing folder; replacement is never allowed')
    if dataset.path.is_dir() and output.resolve().is_relative_to(dataset.path):
        raise ValueError('Training output must remain outside the immutable portable dataset')
    partitions, evidence, seen = {}, [], {}
    summary = {name: dict(cases=0, patients=0, complete_positive=0, complete_negative=0,
                         partial=0, missing=0, label_positive_cases={label: 0 for label in options.recipe.labels})
               for name in ('train', 'validation', 'test', 'external', 'excluded')}
    source_bytes, decoded_bytes, max_case_bytes = 0, 0, 0
    for record, detail, (checkpoint_path, overrides) in zip(snapshot.cases, snapshot.metadata['cases'], dataset.locations):
        check_cancel(cancel)
        selection = selected[record.case_id]
        if not record.patient_group_id:
            raise ValueError('Unknown patient grouping blocks experiment preparation')
        if selection.partition != 'excluded':
            previous = partitions.setdefault(record.patient_group_id, selection.partition)
            if previous != selection.partition:
                raise ValueError('Related studies must stay together; patient group leakage across partitions')
        case = store.catalogue.case(detail['batch_case_id'])
        cp = next(cp for cp in case.checkpoints if cp.file_id == detail['checkpoint_file_id'])
        if hash_file(checkpoint_path) != cp.sha256:
            raise ValueError('A frozen checkpoint changed before review')
        document = ProjectSerializer.load(checkpoint_path)
        resolver = store.resolve_checkpoint_sources(document, checkpoint_path)
        for key, source_path in overrides:
            resolver.locate(key, source_path)
        if resolver.resolve():
            raise ValueError('A frozen source is missing or changed')
        prepared = prepare_workspace(document, resolver)
        target = record.targets.get('labels')
        if target is None:
            raise ValueError('Snapshot has no segmentation target schema')
        actual_record, actual = _case_content(case, cp, document, prepared,
            DatasetCaseSelection(case.case_id, target.completeness, target.role))
        if actual_record != record or any(canonical_json(actual[key]) != canonical_json(detail.get(key))
                for key in ('inputs', 'segmentations', 'geometry_readiness', 'geometry_associations')):
            raise ValueError('Snapshot content/geometry/target evidence does not match its owned checkpoint')
        row = dict(case_id=record.case_id, patient_group_id=record.patient_group_id,
                   checkpoint_sha256=cp.sha256, partition=selection.partition,
                   checkpoint_review_ids=[review.review_id for review in case.reviews if review.checkpoint_file_id == cp.file_id],
                   exclusion_reason=selection.exclusion_reason,
                   source_completeness=target.completeness.value)
        stats = summary[selection.partition]
        stats['cases'] += 1
        if selection.partition == 'excluded':
            stats[target.completeness.value] += 1
        else:
            try:
                row.update(_target_evidence(record, detail, selection, options.recipe, document, prepared, case))
            except ValueError as error:
                raise ValueError(f'{detail["case_name"]}: {error}') from error
            stats[row['task_completeness']] += 1
            for label, count in row['label_voxels'].items():
                stats['label_positive_cases'][label] += bool(count)
            duplicate_keys = [('image', item['decoded_sha256']) for item in row['inputs']]
            # All-background masks are naturally identical across independent negative cases.
            # Non-empty annotations are conservatively blocked even if copied onto a new image.
            if row['task_completeness'] == 'complete_positive':
                duplicate_keys += [('annotation', row['semantic_target_sha256'])]
            for key in duplicate_keys:
                previous = seen.setdefault(key, selection.partition)
                if previous != selection.partition:
                    raise ValueError('Duplicate decoded image or non-empty annotation content crosses partitions')
            case_bytes = sum(item['decoded_bytes'] for item in row['inputs']) + row['decoded_target_bytes']
            decoded_bytes += case_bytes
            max_case_bytes = max(max_case_bytes, case_bytes)
            source_bytes += sum(source.size for source in document.sources)
        evidence.append(row)
        if hash_file(checkpoint_path) != cp.sha256:
            raise ValueError('A frozen checkpoint changed during experiment review')
        del prepared, document
    for name, stats in summary.items():
        stats['patients'] = len({row['patient_group_id'] for row in evidence if row['partition'] == name})
    if any(summary[name]['patients'] == 0 for name in ('train', 'validation', 'test')):
        raise ValueError('Training, validation and held-out test must each contain independent patient groups')
    if any(summary['train']['label_positive_cases'][label] == 0 for label in options.recipe.labels):
        raise ValueError('Every foreground label needs a positive training example')
    split = SplitAssignment(*(tuple(sorted(group for group, partition in partitions.items() if partition == name))
                              for name in ('train', 'validation', 'test')))
    split_record = dict(split.to_dict(), external_groups=sorted(group for group, name in partitions.items() if name == 'external'))
    warnings = ['Preparation only: the selected engine must qualify the backend/device and enforce training-only fitting/augmentation.',
                'Resource figures are uncompressed data lower bounds, not training RAM/VRAM or run-time predictions.',
                'Identical empty masks are permitted for independently grouped complete-negative cases.']
    if dataset.retention != 'copied_originals':
        warnings.append('Reference mode: original files must remain available and unchanged; a checksum does not retain their bytes.')
    if any(stats['partial'] or stats['missing'] for stats in summary.values()):
        warnings.append('Missing/partial excluded targets remain explicit and are never converted to background.')
    if any(summary[name]['cases'] and not summary[name]['complete_positive'] for name in ('validation', 'test', 'external')):
        warnings.append('A held-out partition has no positive target examples; review whether it is useful for evaluation.')
    store.verify_current()
    if store.digest != initial:
        raise ValueError('Batch Workspace changed during experiment review; review again')
    review = dict(schema_version=1, dataset_path=str(dataset.path), dataset_sha256=fingerprint(snapshot.to_dict()),
                  dataset_content_sha256=snapshot.content_sha256, retention=dataset.retention,
                  options=options.to_dict(), split=split_record, cases=evidence, summary=summary,
                  environment=environment, initialization=Initialization(InitializationMode.SCRATCH, None, None).to_dict(),
                  fit_partition='train', augmentation_partition='train', test_access='evaluation_only_after_model_selection',
                  external_access='evaluation_only', backend_generation='blocked_until_AI10_adapter_validation',
                  output_policy='new_directory_never_replace',
                  resources=dict(source_bytes=source_bytes, decoded_dataset_bytes_lower_bound=decoded_bytes,
                                 largest_case_bytes_lower_bound=max_case_bytes, training_memory_estimate=None), warnings=warnings)
    # Freeze nested values; callers cannot accidentally mutate a displayed review.
    from piriview.ai.contracts.common import freeze_json
    return freeze_json(review, '/review')


def freeze_experiment(path, store, review, environment, *, confirmed=False, cancel=None):
    if confirmed is not True:
        raise ValueError('Explicitly approve the reviewed experiment before freezing it')
    options = ExperimentOptions.from_dict(thaw_json(review['options']))
    initial = store.digest
    checked = review_experiment(review['dataset_path'], store, options, environment, cancel)
    if fingerprint(checked) != fingerprint(review):
        raise ValueError('Experiment inputs, settings or environment changed since review; review again')
    attribution = Attribution.capture(store.user)
    experiment = TrainingExperiment(str(uuid4()), attribution.recorded_at, attribution,
        checked['dataset_sha256'], fingerprint(checked['split']), fingerprint(checked['options']['recipe']),
        fingerprint(checked['environment']), Initialization(InitializationMode.SCRATCH, None, None), checked)
    raw = encode_record(experiment)
    if len(raw) > MAX_EXPERIMENT_BYTES:
        raise ValueError('Experiment exceeds the supported size')
    destination = Path(path).expanduser()
    if destination.is_symlink() or not str(destination).endswith(EXPERIMENT_SUFFIX):
        raise ValueError('Choose a new .piriexperiment.json file')
    if destination.resolve().is_relative_to(Path(options.output_directory).resolve()):
        raise ValueError('Keep the experiment record outside the future training output directory')
    source = Path(review['dataset_path'])
    if source.is_dir() and destination.resolve().is_relative_to(source):
        raise ValueError('Keep experiment records outside the immutable portable dataset')
    check_cancel(cancel)
    with mutation_lock(store.lock_path):
        store.verify_current()
        if store.digest != initial:
            raise ValueError('Batch Workspace changed before experiment publication; review again')
        _publish_new(destination, raw)
    return destination.resolve(), decode_record(raw)


def verify_experiment(path, store, environment, cancel=None):
    """Required before future use; never trusts saved summaries or mutable file refs."""
    path = Path(path).expanduser()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_EXPERIMENT_BYTES:
        raise ValueError('Invalid or oversized experiment file')
    experiment = decode_record(path.read_bytes())
    if not isinstance(experiment, TrainingExperiment) or experiment.parameters.get('schema_version') != 1:
        raise ValueError('Unsupported prepared experiment')
    frozen = experiment.parameters
    options = ExperimentOptions.from_dict(thaw_json(frozen['options']))
    checked = review_experiment(frozen['dataset_path'], store, options, environment, cancel)
    if (fingerprint(checked) != fingerprint(frozen)
            or experiment.dataset_sha256 != checked['dataset_sha256']
            or experiment.split_sha256 != fingerprint(checked['split'])
            or experiment.recipe_sha256 != fingerprint(checked['options']['recipe'])
            or experiment.runtime_sha256 != fingerprint(checked['environment'])
            or experiment.initialization.to_dict() != checked['initialization']):
        raise ValueError('Frozen experiment no longer matches its content, settings or preparation environment')
    return experiment
