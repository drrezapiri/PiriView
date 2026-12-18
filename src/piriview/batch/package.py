"""Portable AI-07D dataset packages and legacy paired-export inspection."""
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

import numpy as np

from piriview.batch.dataset import load_dataset_snapshot, verify_dataset_snapshot
from piriview.batch.package_io import (MAX_PACKAGE_MANIFEST, MAX_PACKAGE_FILES, MAX_PACKAGE_BYTES,
    _read_json, _safe_relative, _package_path, _safe_filename, _copy_verified, _write_new, _inventory)
from piriview.batch.storage import check_cancel
from piriview.core.provenance import Attribution, UserIdentity, attribution_from_dict
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import prepare_workspace
from piriview.project.sources import SourceResolver, hash_file
from piriview.segmentation.training_export import validate_case_id


PACKAGE_FORMAT = 'PiriView portable dataset'
PACKAGE_SCHEMA_VERSION = 3
PACKAGE_SUFFIX = '.piridataset'
PACKAGE_MANIFEST = 'manifest.json'
PACKAGE_SNAPSHOT = 'dataset.piridataset.json'
LEGACY_PACKAGE_MANIFEST = 'package.json'
LEGACY_PACKAGE_SNAPSHOT = 'snapshot.piridataset.json'
MAX_DATASET_SNAPSHOT = 64 * 1024**2


@dataclass(frozen=True)
class PortableDatasetCase:
    snapshot_case_id: str
    batch_case_id: str
    checkpoint_path: Path
    source_paths: tuple[tuple[str, Path], ...]


@dataclass(frozen=True)
class PortableDatasetPackage:
    root: Path
    snapshot_path: Path
    snapshot: object
    cases: tuple[PortableDatasetCase, ...]
    schema_version: int | None = None
    manifest_sha256: str | None = None


@dataclass(frozen=True)
class PairedTrainingImport:
    manifest_path: Path
    case_id: str
    image_path: Path
    segmentation_path: Path
    labels_path: Path


def _plain_json(value):
    """Thaw strict contract mapping proxies/tuples for portable JSON."""
    if isinstance(value, Mapping):
        return {key: _plain_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_json(item) for item in value]
    return value


def export_dataset_package(snapshot_path, store, destination, user, cancel=None):
    """Copy one verified frozen snapshot, checkpoints and originals atomically."""
    if not isinstance(user, UserIdentity):
        raise ValueError('Portable dataset export requires an authenticated user')
    selected_snapshot = Path(snapshot_path).expanduser()
    if selected_snapshot.is_symlink():
        raise ValueError('Choose a regular PiriView dataset snapshot file')
    snapshot_path = selected_snapshot.resolve()
    snapshot = verify_dataset_snapshot(snapshot_path, store)
    store.verify_current()
    initial_catalogue = store.digest
    for detail in snapshot.metadata['cases']:
        store.require('export', user=user, case_id=detail['batch_case_id'])
    locations = []
    for detail in snapshot.metadata['cases']:
        checkpoint = store.checkpoint_path(detail['batch_case_id'], detail['checkpoint_file_id'])
        document = ProjectSerializer.load(checkpoint)
        resolver = store.resolve_checkpoint_sources(document, checkpoint)
        if resolver.resolve():
            raise ValueError('An original image is missing or changed')
        locations.append((checkpoint, dict(resolver.paths)))
    def verify_access():
        store.verify_current()
        if store.digest != initial_catalogue:
            raise ValueError('Batch Workspace changed during export; retry')
        for detail in snapshot.metadata['cases']:
            store.require('export', user=user, case_id=detail['batch_case_id'])
    from piriview.batch.storage import mutation_lock
    with mutation_lock(store.lock_path):
        return publish_dataset_package(snapshot, locations, destination, user,
                                       cancel=cancel, before_publish=verify_access)


def publish_dataset_package(snapshot, locations, destination, user, *, cancel=None, before_publish=lambda: None):
    """Single package writer for legacy export and versioned Dataset publication."""
    from piriview.ai.contracts import encode_record
    from piriview.batch.dataset import verify_snapshot_content
    verify_snapshot_content(snapshot)
    if not isinstance(user, UserIdentity) or len(locations) != len(snapshot.cases):
        raise ValueError('Invalid Dataset publisher or case inventory')
    selected_destination = Path(destination).expanduser()
    if selected_destination.exists() or selected_destination.is_symlink():
        raise FileExistsError('Choose a new portable dataset folder; packages are immutable')
    destination = selected_destination.resolve()
    from piriview.ai.experiments.document import companion_path, initial_record, record_bytes
    companion = companion_path(destination)
    if companion.exists() or companion.is_symlink():
        raise FileExistsError('Choose a new Dataset name; its experiment companion already exists')
    if not destination.parent.is_dir():
        raise FileNotFoundError('Choose an existing parent folder for the portable dataset')
    details = tuple(snapshot.metadata['cases'])
    if len(details) != len(snapshot.cases):
        raise ValueError('Dataset snapshot case evidence is incomplete')
    package_schema = (PACKAGE_SCHEMA_VERSION if all(
        detail.get('geometry_readiness') == 'Geometry ready'
        and isinstance(detail.get('geometry_associations'), (list, tuple))
        for detail in details) else 2)
    if 'batch_dataset_v4' in snapshot.required_features:
        package_schema = 4
    total_bytes, total_files = 0, 2
    with tempfile.TemporaryDirectory(prefix='.piridataset-', dir=destination.parent) as temporary:
        root = Path(temporary)
        files, cases = [], []

        def add_copy(source, relative, size, digest, kind):
            nonlocal total_bytes, total_files
            total_bytes += size; total_files += 1
            if total_files > MAX_PACKAGE_FILES or total_bytes > MAX_PACKAGE_BYTES:
                raise ValueError('Portable dataset exceeds the supported file count or size')
            target = _package_path(root, relative)
            _copy_verified(source, target, size, digest, cancel)
            files.append({'path': relative, 'size': size, 'sha256': digest, 'kind': kind})

        snapshot_raw = encode_record(snapshot)
        if len(snapshot_raw) > MAX_DATASET_SNAPSHOT:
            raise ValueError('Dataset snapshot exceeds the supported size')
        total_bytes += len(snapshot_raw)
        snapshot_sha = sha256(snapshot_raw).hexdigest()
        _write_new(root / PACKAGE_SNAPSHOT, snapshot_raw)
        files.append({'path': PACKAGE_SNAPSHOT, 'size': len(snapshot_raw),
                      'sha256': snapshot_sha, 'kind': 'dataset_snapshot'})

        for record, detail, location in zip(snapshot.cases, details, locations):
            check_cancel(cancel)
            batch_case_id = detail['batch_case_id']
            file_id = detail['checkpoint_file_id']
            checkpoint_sha = detail['checkpoint_sha256']
            checkpoint, located_sources = location
            checkpoint = Path(checkpoint)
            checkpoint_size = checkpoint.stat().st_size
            case_root = f'cases/{batch_case_id}'
            checkpoint_relative = f'{case_root}/checkpoint.piriview'
            add_copy(checkpoint, checkpoint_relative, checkpoint_size, checkpoint_sha, 'case_checkpoint')
            document = ProjectSerializer.load(checkpoint)
            resolver = SourceResolver(document.sources, checkpoint)
            for key, located in located_sources.items():
                resolver.locate(key, located)
            if resolver.resolve():
                raise ValueError(f'{detail["case_name"]}: an original image is missing or changed')
            source_records = []
            for index, source in enumerate(document.sources, 1):
                check_cancel(cancel)
                filename = _safe_filename(source.path)
                relative = f'{case_root}/originals/{index:03d}-{filename}'
                add_copy(resolver.paths[source.key], relative, source.size, source.sha256, 'original_source')
                source_records.append({'key': source.key, 'path': relative,
                                       'size': source.size, 'sha256': source.sha256})
            case_record_relative = f'{case_root}/case.json'
            case_record = {
                'format': 'PiriView portable dataset case',
                'schema_version': 3 if package_schema == 4 else 2 if package_schema == 3 else 1,
                'internal_case_id': batch_case_id,
                'snapshot_case_id': record.case_id,
                'case_name': detail['case_name'],
                'workflow_state': detail['workflow_state'],
                'target_role': detail['target_role'],
                'target_completeness': detail['target_completeness'],
                'checkpoint': 'checkpoint.piriview',
                'segmentation_storage': 'checkpoint.piriview',
                'originals': [dict(key=item['key'], path=PurePosixPath(item['path']).relative_to(case_root).as_posix(),
                                   size=item['size'], sha256=item['sha256'])
                              for item in source_records],
            }
            if package_schema >= 3:
                case_record.update(
                    geometry_readiness=detail['geometry_readiness'],
                    geometry_associations=_plain_json(detail['geometry_associations']))
            if package_schema == 4:
                case_record['provenance'] = _plain_json(detail)
            case_raw = (json.dumps(case_record, ensure_ascii=False, sort_keys=True,
                                   allow_nan=False, indent=2) + '\n').encode('utf-8')
            case_sha = sha256(case_raw).hexdigest()
            total_bytes += len(case_raw); total_files += 1
            if total_files > MAX_PACKAGE_FILES or total_bytes > MAX_PACKAGE_BYTES:
                raise ValueError('Portable dataset exceeds the supported file count or size')
            _write_new(_package_path(root, case_record_relative), case_raw)
            files.append({'path': case_record_relative, 'size': len(case_raw),
                          'sha256': case_sha, 'kind': 'case_record'})
            cases.append({'snapshot_case_id': record.case_id, 'batch_case_id': batch_case_id,
                          'checkpoint_file_id': file_id, 'checkpoint': checkpoint_relative,
                          'checkpoint_sha256': checkpoint_sha, 'case_record': case_record_relative,
                          'case_record_sha256': case_sha, 'sources': source_records})
        attribution = Attribution.capture(user)
        manifest = {
            'format': PACKAGE_FORMAT,
            'schema_version': package_schema,
            'dataset_id': snapshot.dataset_id,
            'dataset_revision': snapshot.revision,
            'dataset_content_sha256': snapshot.content_sha256,
            'dataset_snapshot': PACKAGE_SNAPSHOT,
            'dataset_snapshot_sha256': snapshot_sha,
            'exported_by': asdict(attribution),
            'source_policy': 'copied_originals',
            'case_count': len(cases),
            'cases': cases,
            'files': files,
            'privacy_notice': ('Original medical-image content and metadata are copied unchanged. '
                               'This package is not anonymized.'),
        }
        raw = (json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                          allow_nan=False, indent=2) + '\n').encode('utf-8')
        if len(raw) > MAX_PACKAGE_MANIFEST:
            raise ValueError('Portable dataset manifest exceeds the 16 MiB limit')
        _write_new(root / PACKAGE_MANIFEST, raw)
        check_cancel(cancel)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError('This portable dataset folder appeared during export')
        open_dataset_package(root, cancel)  # verify before the publication boundary
        check_cancel(cancel)
        before_publish()
        # Dataset publication creates only an empty experiment, never Batch-owned
        # training/split settings. The editable companion is outside the inventory.
        from piriview.ai.contracts.common import canonical_json
        companion_raw = record_bytes(initial_record(snapshot, sha256(canonical_json(manifest)).hexdigest(),
                                                    package_schema, attribution))
        handle = companion.open('xb')  # A pre-existing file is never replaced.
        try:
            with handle:
                handle.write(companion_raw); handle.flush(); os.fsync(handle.fileno())
            os.rename(root, destination)
        except BaseException:
            companion.unlink(missing_ok=True)
            raise
    return open_dataset_package(destination)


def open_dataset_package(path, cancel=None):
    """Import and fully verify a portable package without mutating a Batch Workspace."""
    selected = Path(path).expanduser()
    if selected.is_symlink():
        raise ValueError('Choose a portable PiriView dataset folder')
    root = selected.resolve()
    if not root.is_dir():
        raise ValueError('Choose a portable PiriView dataset folder')
    if (root / PACKAGE_MANIFEST).is_file():
        manifest_name = PACKAGE_MANIFEST
    elif (root / LEGACY_PACKAGE_MANIFEST).is_file():
        manifest_name = LEGACY_PACKAGE_MANIFEST
    else:
        raise ValueError('Portable dataset manifest is missing')
    manifest = _read_json(root / manifest_name, MAX_PACKAGE_MANIFEST, 'portable dataset manifest')
    required = {'format', 'schema_version', 'dataset_id', 'dataset_revision',
                'dataset_content_sha256', 'dataset_snapshot', 'dataset_snapshot_sha256',
                'exported_by', 'source_policy', 'case_count', 'cases', 'files', 'privacy_notice'}
    if manifest.get('format') == 'PiriView Dataset versions':
        from piriview.batch.dataset_versions import DatasetVersions
        return DatasetVersions(root).open_version(cancel=cancel)
    schema = manifest.get('schema_version')
    if set(manifest) != required or manifest['format'] != PACKAGE_FORMAT or schema not in (1, 2, 3, 4):
        raise ValueError('Unsupported or malformed portable dataset manifest')
    if (not isinstance(manifest['dataset_id'], str) or not manifest['dataset_id']
            or type(manifest['dataset_revision']) is not int or manifest['dataset_revision'] < 1
            or not isinstance(manifest['dataset_content_sha256'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', manifest['dataset_content_sha256'])
            or not isinstance(manifest['dataset_snapshot_sha256'], str)
            or not re.fullmatch(r'[0-9a-f]{64}', manifest['dataset_snapshot_sha256'])
            or not isinstance(manifest['privacy_notice'], str) or not manifest['privacy_notice'].strip()):
        raise ValueError('Malformed portable dataset identity or privacy record')
    attribution_from_dict(manifest['exported_by'])
    if manifest['source_policy'] != 'copied_originals':
        raise ValueError('Unsupported portable dataset source policy')
    files = manifest['files']
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_PACKAGE_FILES:
        raise ValueError('Invalid portable dataset file inventory')
    paths, total = {}, 0
    for item in files:
        if (not isinstance(item, dict) or set(item) != {'path', 'size', 'sha256', 'kind'}
                or type(item['size']) is not int or item['size'] < 0
                or not isinstance(item['sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', item['sha256'])
                or item['kind'] not in ('dataset_snapshot', 'case_checkpoint', 'original_source', 'case_record')
                or schema == 1 and item['kind'] == 'case_record'):
            raise ValueError('Invalid portable dataset file record')
        relative = _safe_relative(item['path']).as_posix()
        if relative in paths:
            raise ValueError('Duplicate portable dataset file path')
        paths[relative] = item
        total += item['size']
        if total > MAX_PACKAGE_BYTES:
            raise ValueError('Portable dataset exceeds the supported size')
    expected_files = set(paths) | {manifest_name}
    if _inventory(root) != expected_files:
        raise ValueError('Portable dataset contains missing or unexpected files')
    for relative, item in paths.items():
        check_cancel(cancel)
        candidate = _package_path(root, relative)
        if candidate.stat().st_size != item['size'] or hash_file(candidate) != item['sha256']:
            raise ValueError(f'Portable dataset file is missing or changed: {relative}')
    snapshot_relative = _safe_relative(manifest['dataset_snapshot']).as_posix()
    snapshot_item = paths.get(snapshot_relative)
    if (snapshot_item is None or snapshot_item['kind'] != 'dataset_snapshot'
            or snapshot_item['sha256'] != manifest['dataset_snapshot_sha256']):
        raise ValueError('Portable dataset snapshot binding is invalid')
    snapshot_path = _package_path(root, snapshot_relative)
    snapshot = load_dataset_snapshot(snapshot_path)
    if ((snapshot.dataset_id, snapshot.revision, snapshot.content_sha256) !=
            (manifest['dataset_id'], manifest['dataset_revision'], manifest['dataset_content_sha256'])):
        raise ValueError('Portable package identifies a different dataset snapshot')
    if (schema == 4) != ('batch_dataset_v4' in snapshot.required_features):
        raise ValueError('Dataset package schema differs from its required snapshot features')
    if snapshot.metadata.get('source_policy') != 'reference':
        raise ValueError('Portable package contains an unsupported dataset snapshot policy')
    cases = manifest['cases']
    if (not isinstance(cases, list) or type(manifest['case_count']) is not int
            or manifest['case_count'] != len(cases) or len(cases) != len(snapshot.cases)):
        raise ValueError('Portable dataset case inventory is incomplete')
    details = tuple(snapshot.metadata.get('cases', ()))
    if len(details) != len(cases):
        raise ValueError('Dataset snapshot case evidence is incomplete')
    results, seen_snapshot, seen_batch = [], set(), set()
    used_paths = {snapshot_relative}
    for record, detail, item in zip(snapshot.cases, details, cases):
        check_cancel(cancel)
        if not isinstance(detail, Mapping):
            raise ValueError('Dataset snapshot case evidence is malformed')
        required_case = {'snapshot_case_id', 'batch_case_id', 'checkpoint_file_id',
                         'checkpoint', 'checkpoint_sha256', 'sources'}
        if schema >= 2:
            required_case |= {'case_record', 'case_record_sha256'}
        if (not isinstance(item, dict) or set(item) != required_case
                or not all(isinstance(item[key], str) for key in
                           ('snapshot_case_id', 'batch_case_id', 'checkpoint_file_id',
                            'checkpoint', 'checkpoint_sha256'))
                or not re.fullmatch(r'[0-9a-f]{64}', item['checkpoint_sha256'])
                or schema >= 2 and (not isinstance(item['case_record'], str)
                    or not isinstance(item['case_record_sha256'], str)
                    or not re.fullmatch(r'[0-9a-f]{64}', item['case_record_sha256']))):
            raise ValueError('Invalid portable dataset case record')
        if (item['snapshot_case_id'] != record.case_id or
                item['batch_case_id'] != detail.get('batch_case_id') or
                item['checkpoint_file_id'] != detail.get('checkpoint_file_id') or
                item['checkpoint_sha256'] != detail.get('checkpoint_sha256')):
            raise ValueError('Portable case does not match its frozen snapshot evidence')
        if item['snapshot_case_id'] in seen_snapshot or item['batch_case_id'] in seen_batch:
            raise ValueError('Duplicate portable dataset case')
        seen_snapshot.add(item['snapshot_case_id']); seen_batch.add(item['batch_case_id'])
        checkpoint_relative = _safe_relative(item['checkpoint']).as_posix()
        checkpoint_file = paths.get(checkpoint_relative)
        if (checkpoint_file is None or checkpoint_file['kind'] != 'case_checkpoint'
                or checkpoint_file['sha256'] != item['checkpoint_sha256']):
            raise ValueError('Portable case checkpoint binding is invalid')
        checkpoint = _package_path(root, checkpoint_relative)
        used_paths.add(checkpoint_relative)
        if schema >= 2:
            case_record_relative = _safe_relative(item['case_record']).as_posix()
            case_file = paths.get(case_record_relative)
            if (case_file is None or case_file['kind'] != 'case_record'
                    or case_file['sha256'] != item['case_record_sha256']):
                raise ValueError('Portable case record binding is invalid')
            case_record = _read_json(_package_path(root, case_record_relative),
                                     MAX_PACKAGE_MANIFEST, 'portable case record')
            required_record = {'format', 'schema_version', 'internal_case_id',
                               'snapshot_case_id', 'case_name', 'workflow_state',
                               'target_role', 'target_completeness', 'checkpoint',
                               'segmentation_storage', 'originals'}
            if schema >= 3:
                required_record |= {'geometry_readiness', 'geometry_associations'}
            if schema == 4:
                required_record.add('provenance')
                if case_record.get('provenance') != _plain_json(detail):
                    raise ValueError('Dataset case provenance differs from the immutable snapshot')
                from piriview.batch.dataset_versions import validate_provenance
                validate_provenance(detail)
            if (set(case_record) != required_record
                    or case_record['format'] != 'PiriView portable dataset case'
                    or case_record['schema_version'] != (3 if schema == 4 else 2 if schema == 3 else 1)
                    or case_record['internal_case_id'] != item['batch_case_id']
                    or case_record['snapshot_case_id'] != item['snapshot_case_id']
                    or case_record['checkpoint'] != PurePosixPath(checkpoint_relative).name
                    or case_record['segmentation_storage'] != case_record['checkpoint']
                    or not isinstance(case_record['case_name'], str)
                    or not isinstance(case_record['workflow_state'], str)
                    or not isinstance(case_record['target_role'], str)
                    or not isinstance(case_record['target_completeness'], str)
                    or not isinstance(case_record['originals'], list)
                    or schema >= 3 and (
                        case_record['geometry_readiness'] != 'Geometry ready'
                        or not isinstance(case_record['geometry_associations'], list))):
                raise ValueError('Portable case record is malformed or identifies another case')
            used_paths.add(case_record_relative)
        document = ProjectSerializer.load(checkpoint)
        sources = item['sources']
        if not isinstance(sources, list) or len(sources) != len(document.sources):
            raise ValueError('Portable case source inventory is incomplete')
        by_key = {}
        for source in sources:
            if (not isinstance(source, dict) or set(source) != {'key', 'path', 'size', 'sha256'}
                    or not isinstance(source['key'], str) or not source['key']
                    or not isinstance(source['path'], str)
                    or type(source['size']) is not int or source['size'] < 0
                    or not isinstance(source['sha256'], str)
                    or not re.fullmatch(r'[0-9a-f]{64}', source['sha256'])
                    or source['key'] in by_key):
                raise ValueError('Invalid or duplicate portable case source')
            relative = _safe_relative(source['path']).as_posix()
            file_record = paths.get(relative)
            if (file_record is None or file_record['kind'] != 'original_source'
                    or (file_record['size'], file_record['sha256']) != (source['size'], source['sha256'])):
                raise ValueError('Portable case source binding is invalid')
            by_key[source['key']] = (source, _package_path(root, relative))
            used_paths.add(relative)
        if schema >= 2:
            expected_originals = [dict(key=source['key'],
                                       path=PurePosixPath(source['path']).relative_to(
                                           f'cases/{item["batch_case_id"]}').as_posix(),
                                       size=source['size'], sha256=source['sha256'])
                                  for source in sources]
            if case_record['originals'] != expected_originals:
                raise ValueError('Portable case record source inventory does not match its manifest')
        resolver = SourceResolver(document.sources, checkpoint)
        for source in document.sources:
            package_source = by_key.get(source.key)
            if (package_source is None or (source.size, source.sha256) !=
                    (package_source[0]['size'], package_source[0]['sha256'])):
                raise ValueError('Portable source does not match the saved checkpoint')
            resolver.locate(source.key, package_source[1])
        prepared = prepare_workspace(document, resolver)
        if schema == 4:
            from piriview.batch.dataset import segmentation_evidence, _image_affine, _identifier
            from piriview.batch.storage import source_bindings
            from piriview.batch.models import Binding
            from piriview.ai.execution.geometry import geometry_digest
            expected_bindings = tuple(Binding(d['channel_id'], d['dataset_id'], d['content_sha256'],
                d['study_id'], d['series_id']) for d in detail['inputs'])
            if (source_bindings(document, {b.dataset_id: b.channel_id for b in expected_bindings}) != expected_bindings
                    or segmentation_evidence(document.masks) != _plain_json(detail['segmentations'])):
                raise ValueError('Dataset scientific content differs from its checkpoint')
            if set(record.inputs) != {_identifier('channel', b.channel_id) for b in expected_bindings}:
                raise ValueError('Dataset input channels differ from its checkpoint')
            for b, d in zip(expected_bindings, detail['inputs']):
                image = prepared.imaging.loaded_dataset(b.dataset_id) or prepared.imaging.load_series(b.dataset_id)
                ref = record.inputs[_identifier('channel', b.channel_id)]
                if ((ref.sha256, ref.geometry_sha256) != (b.content_id, d['geometry_sha256'])
                        or d['geometry_sha256'] != geometry_digest(image.shape, _image_affine(image))):
                    raise ValueError('Dataset quantitative input differs from its checkpoint')
            selected = detail['selection']
            if (set(selected['images']) | set(selected['required_images']) != {b.dataset_id for b in expected_bindings}
                    or set(selected['segmentations']) != {m.segmentation_id for m in document.masks}):
                raise ValueError('Dataset selection differs from its copied content')
        if schema >= 3:
            geometry_records = detail.get('geometry_associations')
            if (detail.get('geometry_readiness') != 'Geometry ready'
                    or not isinstance(geometry_records, (list, tuple))
                    or case_record['geometry_readiness'] != detail['geometry_readiness']
                    or case_record['geometry_associations'] != _plain_json(geometry_records)):
                raise ValueError('Portable repaired-geometry evidence is incomplete or inconsistent')
            from piriview.batch.geometry import audit_project_document
            required_images = {entry.get('dataset_id') for entry in detail.get('inputs', ())
                               if isinstance(entry, Mapping)}
            audited = audit_project_document(item['batch_case_id'],
                item['checkpoint_file_id'], item['checkpoint_sha256'], document,
                prepared, required_image_ids=required_images)
            if (audited.readiness.value != detail['geometry_readiness']
                    or [entry.to_record() for entry in audited.associations] !=
                       _plain_json(geometry_records)):
                raise ValueError('Portable repaired-geometry evidence does not match its checkpoint')
        results.append(PortableDatasetCase(record.case_id, item['batch_case_id'], checkpoint,
                                            tuple((key, value[1]) for key, value in by_key.items())))
    if used_paths != set(paths):
        raise ValueError('Portable dataset file inventory contains unreferenced files')
    from piriview.ai.contracts.common import canonical_json
    return PortableDatasetPackage(root, snapshot_path, snapshot, tuple(results),
                                  schema, sha256(canonical_json(manifest)).hexdigest())


def read_paired_training_manifest(path):
    """Validate the dev47 paired NIfTI manifest before normal reviewed import."""
    selected = Path(path).expanduser()
    if selected.is_symlink():
        raise ValueError('Choose a regular paired training manifest')
    manifest_path = selected.resolve()
    manifest = _read_json(manifest_path, 1024**2, 'paired training manifest')
    required = {'format', 'schema_version', 'application_version', 'case_id', 'image',
                'segmentation', 'labels', 'shape_xyz', 'affine_ras_mm', 'value_policy',
                'units', 'privacy', 'segment_names_included', 'sha256'}
    if set(manifest) != required or manifest['format'] != 'PiriView training pair' or manifest['schema_version'] != 1:
        raise ValueError('Unsupported or malformed PiriView training-pair manifest')
    case_id = validate_case_id(manifest['case_id'])
    root = manifest_path.parent
    referenced = {}
    for field in ('image', 'segmentation', 'labels'):
        relative = _safe_relative(manifest[field]).as_posix()
        if relative in referenced:
            raise ValueError('Paired training manifest reuses one file for different roles')
        referenced[relative] = _package_path(root, relative)
    digests = manifest['sha256']
    if not isinstance(digests, dict) or set(digests) != set(referenced):
        raise ValueError('Paired training manifest checksum inventory is incomplete')
    for relative, candidate in referenced.items():
        expected = digests[relative]
        if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError('Paired training manifest contains an invalid checksum')
        if not candidate.is_file() or hash_file(candidate) != expected:
            raise ValueError(f'Paired training file is missing or changed: {relative}')
    shape = manifest['shape_xyz']
    affine = manifest['affine_ras_mm']
    if (not isinstance(shape, list) or len(shape) != 3 or any(type(value) is not int or value <= 0 for value in shape)
            or not isinstance(affine, list) or len(affine) != 4
            or any(not isinstance(row, list) or len(row) != 4 for row in affine)):
        raise ValueError('Paired training manifest contains invalid geometry')
    affine_array = np.asarray(affine, dtype=float)
    if not np.isfinite(affine_array).all() or abs(np.linalg.det(affine_array[:3, :3])) < 1e-12:
        raise ValueError('Paired training manifest contains invalid geometry')
    import nibabel as nib
    image = nib.load(referenced[manifest['image']], keep_file_open=False)
    segmentation = nib.load(referenced[manifest['segmentation']], keep_file_open=False)
    if (list(image.shape) != shape or list(segmentation.shape) != shape
            or not np.allclose(image.affine, affine_array, rtol=0, atol=1e-5)
            or not np.allclose(segmentation.affine, affine_array, rtol=0, atol=1e-5)
            or np.dtype(segmentation.get_data_dtype()).kind not in 'iu'):
        raise ValueError('Paired training files do not match the declared image/segmentation geometry')
    labels = _read_json(referenced[manifest['labels']], 1024**2, 'paired training label map')
    if labels.get('format') != 'PiriView training labels' or labels.get('schema_version') != 1:
        raise ValueError('Unsupported paired training label map')
    segments = labels.get('segments')
    if (not isinstance(segments, list) or not segments
            or any(not isinstance(item, dict) or type(item.get('label')) is not int
                   or item['label'] <= 0 for item in segments)
            or len({item['label'] for item in segments}) != len(segments)):
        raise ValueError('Paired training label map contains invalid or duplicate labels')
    return PairedTrainingImport(manifest_path, case_id, referenced[manifest['image']],
                                referenced[manifest['segmentation']], referenced[manifest['labels']])


def discover_paired_imports(paths, cancel=None):
    """Recognize paired manifests during normal file/folder intake, before any write."""
    selected, direct = {}, set()
    for value in paths:
        path = Path(value).expanduser()
        if path.is_symlink():
            raise ValueError('Choose original files/folders, not symbolic links')
        if path.is_dir():
            if (path / PACKAGE_SNAPSHOT).is_file():
                raise ValueError('This is a portable dataset. Open it through AI experiment → Open portable dataset')
            for item in path.rglob('*'):
                check_cancel(cancel)
                if item.is_file() and not item.is_symlink():
                    selected[str(item.resolve())] = item.resolve()
                if len(selected) > MAX_PACKAGE_FILES:
                    raise ValueError('Import folder exceeds the supported file count')
        else:
            path = path.resolve()
            selected[str(path)] = path
            direct.add(path)
    pairs, claimed = [], set()
    for path in sorted(selected.values()):
        check_cancel(cancel)
        if path.suffix.lower() != '.json' or (path not in direct and not path.name.endswith('_manifest.json')):
            continue
        payload = _read_json(path, 1024**2, 'import manifest')
        if payload.get('format') == 'PiriView training pair':
            pair = read_paired_training_manifest(path)
            references = {pair.image_path, pair.segmentation_path, pair.labels_path}
            if claimed & references:
                raise ValueError('Paired manifests reuse source files; import each reviewed pair separately')
            pairs.append(pair)
            claimed.update(references | {path})
        elif path in direct:
            raise ValueError('Choose image/segmentation files or a PiriView paired manifest; open datasets in AI experiment')
    return tuple(pairs), tuple(path for path in selected.values() if path not in claimed and path.suffix.lower() != '.json')
