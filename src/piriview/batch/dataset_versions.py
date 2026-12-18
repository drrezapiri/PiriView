"""Dataset authoring lifecycle; Batch owns cases, package owns portable bytes.

Published versions are ordinary self-contained packages. A single atomic JSON
Draft records explicit membership, never another image or segmentation store.
"""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import os
import shutil
import tempfile
from uuid import uuid4

from piriview.ai.contracts import (DatasetSnapshot, SplitAssignment, TargetCompleteness,
                                   TargetRole, decode_record, encode_record)
from piriview.ai.contracts.common import canonical_json, record_identifier
from piriview.ai.experiments.document import companion_path
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot
from piriview.batch.dataset_selection import select_document
from piriview.batch.models import (CaseComment, CaseFieldDefinition, CaseFieldValue,
                                   ReviewRecord, identity, digest, definition_digest)
from piriview.batch.package import (_read_json, _plain_json, _package_path,
    open_dataset_package, publish_dataset_package, MAX_PACKAGE_MANIFEST)
from piriview.batch.storage import atomic_write, mutation_lock, check_cancel
from piriview.core.provenance import Attribution, attribution_from_dict
from piriview.project.serializer import ProjectSerializer

FORMAT = 'PiriView Dataset versions'
MAX_VERSIONS = 1000


def _raw(record):
    return canonical_json(record) + b'\n'


def _fingerprint(value):
    return sha256(_raw(asdict(value))).hexdigest()


def validate_provenance(detail):
    """Validate catalogue-only evidence without converting identities into ACL."""
    d = _plain_json(detail)
    for key in ('batch_case_id', 'batch_project_id', 'checkpoint_file_id'):
        identity(d[key])
    digest(d['source_checkpoint_sha256'])
    history = {}
    for cp in d['checkpoint_history']:
        identity(cp['file_id']); digest(cp['sha256']); attribution_from_dict(cp['saved_by'])
        if cp['file_id'] in history or type(cp['payload_included']) is not bool:
            raise ValueError('Invalid Dataset checkpoint history')
        history[cp['file_id']] = cp
    if history.get(d['checkpoint_file_id'], {}).get('sha256') != d['source_checkpoint_sha256']:
        raise ValueError('Dataset source checkpoint evidence is missing')
    seen = set()
    for r in d['review_history']:
        review = ReviewRecord(**{**r, 'recorded_by': attribution_from_dict(r['recorded_by'])})
        if review.review_id in seen or review.checkpoint_file_id not in history:
            raise ValueError('Dataset review history has duplicate or unresolved checkpoint references')
        seen.add(review.review_id)
    seen = set()
    for c in d['comments']:
        comment = CaseComment(**{**c, 'recorded_by': attribution_from_dict(c['recorded_by'])})
        if comment.comment_id in seen:
            raise ValueError('Duplicate Dataset comment')
        seen.add(comment.comment_id)
    seen = set()
    for field in d['case_fields']:
        definition = CaseFieldDefinition(field['field_id'], field['name'], field['kind'],
                                        field['unit'], tuple(field['categories']))
        if definition.field_id in seen:
            raise ValueError('Duplicate Dataset field')
        seen.add(definition.field_id)
        value = field['value']
        if value is None:
            if field['recorded_by'] is not None:
                raise ValueError('Unset field cannot invent value attribution')
        else:
            CaseFieldValue(definition.field_id, value, attribution_from_dict(field['recorded_by']))
            if (definition.kind == 'category' and value not in definition.categories
                    or definition.kind == 'scalar' and type(value) not in (int, float)
                    or definition.kind == 'text' and not isinstance(value, str)):
                raise ValueError('Dataset field value differs from its typed schema')
    if set(d['selection']['fields']) != seen:
        raise ValueError('Dataset field selection differs from its values')
    if d['workflow_state'] not in ('saved', 'ready', 'finalized'):
        raise ValueError('Invalid Dataset workflow provenance')


def _selection_record(selection):
    return {**asdict(selection), 'completeness': selection.completeness.value, 'role': selection.role.value}


def _selection(record):
    return DatasetCaseSelection(record['case_id'], TargetCompleteness(record['completeness']),
        TargetRole(record['role']), tuple(record['field_ids']),
        None if record['image_ids'] is None else tuple(record['image_ids']),
        None if record['segmentation_ids'] is None else tuple(record['segmentation_ids']))


class DatasetVersions:
    def __init__(self, root):
        self.root = Path(root).expanduser().absolute()
        self._safe()
        self.read()

    def _safe(self):
        if any(p.is_symlink() for p in (self.root, *self.root.parents)) or not self.root.is_dir():
            raise ValueError('Choose a regular Dataset folder without symbolic links')
        for name in ('manifest.json', 'draft.json', 'versions', '.dataset.lock'):
            _package_path(self.root, name)

    @classmethod
    def create(cls, root, store, selections, dataset_id, name):
        store.verify_current(); store.require('read')
        record_identifier(dataset_id, '/dataset_id')
        target = Path(root).expanduser().absolute()
        if target.exists() or target.is_symlink():
            raise FileExistsError('Choose a new Dataset folder')
        if any(p.is_symlink() for p in target.parents) or not target.parent.is_dir():
            raise ValueError('Choose a regular existing Dataset parent folder')
        with tempfile.TemporaryDirectory(prefix='.dataset-', dir=target.parent) as temporary:
            stage = Path(temporary) / 'dataset'; stage.mkdir(); (stage / 'versions').mkdir()
            record = dict(format=FORMAT, schema_version=1, dataset_id=dataset_id, name=str(name or dataset_id),
                last_revision=0, last_published_draft=None, versions=[])
            atomic_write(stage / 'manifest.json', _raw(record))
            result = cls(stage)
            result.new_draft(store)
            result.add_cases(store, selections)
            store.verify_current(); store.require('read')
            if target.exists():
                raise FileExistsError('Dataset destination appeared during creation')
            os.rename(stage, target)
        return cls(target)

    def read(self):
        self._safe()
        r = _read_json(self.root / 'manifest.json', MAX_PACKAGE_MANIFEST, 'Dataset versions')
        keys = {'format', 'schema_version', 'dataset_id', 'name', 'last_revision', 'last_published_draft', 'versions'}
        if (set(r) != keys or r['format'] != FORMAT or r['schema_version'] != 1
                or not isinstance(r['name'], str) or type(r['last_revision']) is not int
                or not 0 <= r['last_revision'] <= 999999 or not isinstance(r['versions'], list)
                or len(r['versions']) > MAX_VERSIONS):
            raise ValueError('Malformed Dataset version index')
        record_identifier(r['dataset_id'], '/dataset_id')
        if r['last_published_draft'] is not None:
            identity(r['last_published_draft'])
        seen = set()
        for v in r['versions']:
            if (set(v) != {'revision', 'content_sha256', 'case_count', 'published_by'}
                    or type(v['revision']) is not int or not 1 <= v['revision'] <= r['last_revision']
                    or v['revision'] in seen or type(v['case_count']) is not int or v['case_count'] < 1):
                raise ValueError('Invalid Dataset version record')
            digest(v['content_sha256']); attribution_from_dict(v['published_by']); seen.add(v['revision'])
        return r

    def draft(self):
        r = self.read()
        path = self.root / 'draft.json'
        if not path.exists():
            return None
        d = _read_json(path, MAX_PACKAGE_MANIFEST, 'Dataset draft')
        if set(d) != {'draft_id', 'created_by', 'cases'} or not isinstance(d['cases'], list) or len(d['cases']) > 1000:
            raise ValueError('Malformed Dataset draft')
        identity(d['draft_id']); attribution_from_dict(d['created_by'])
        if d['draft_id'] == r['last_published_draft']:
            return None  # recover an interrupted post-publication cleanup
        seen = set()
        for e in d['cases']:
            identity(e['case_id'])
            if e['case_id'] in seen:
                raise ValueError('A case can appear only once in a Dataset draft')
            seen.add(e['case_id'])
            if e.get('kind') == 'batch':
                if set(e) != {'kind', 'case_id', 'case_name', 'project_id', 'checkpoint_id', 'case_sha256', 'definition_sha256', 'selection', 'content'}:
                    raise ValueError('Invalid Batch Dataset draft entry')
                identity(e['project_id']); identity(e['checkpoint_id'])
                digest(e['case_sha256']); digest(e['definition_sha256']); _selection(e['selection'])
                if e['selection']['case_id'] != e['case_id']:
                    raise ValueError('Dataset selection belongs to another case')
            elif e.get('kind') == 'version':
                if set(e) != {'kind', 'case_id', 'case_name', 'revision', 'content_sha256'} or type(e['revision']) is not int or e['revision'] < 1:
                    raise ValueError('Invalid published Dataset draft entry')
                digest(e['content_sha256'])
            else:
                raise ValueError('Unsupported Dataset draft source')
            if not isinstance(e['case_name'], str):
                raise ValueError('Invalid Dataset case name')
        return d

    def _access(self, store):
        self._safe(); store.verify_current(); store.require('read')

    def _save_draft(self, draft, store):
        self._access(store)
        raw = _raw(draft)
        if len(raw) > MAX_PACKAGE_MANIFEST or len(draft['cases']) > 1000:
            raise ValueError('Dataset draft exceeds supported limits')
        atomic_write(self.root / 'draft.json', raw)

    def new_draft(self, store, revision=None):
        self._access(store)
        with mutation_lock(self.root / '.dataset.lock'):
            if self.draft() is not None:
                raise ValueError('This Dataset already has one Draft; edit or discard it first')
            entries = []
            if revision is not None:
                package = self.open_version(revision)
                self._package_access(store, package)
                entries = [dict(kind='version', case_id=c.batch_case_id, revision=revision,
                    case_name=package.snapshot.metadata['cases'][i]['case_name'],
                    content_sha256=package.snapshot.content_sha256) for i, c in enumerate(package.cases)]
            self._save_draft(dict(draft_id=uuid4().hex, created_by=asdict(Attribution.capture(store.user)), cases=entries), store)
        return self.draft()

    def add_cases(self, store, selections):
        self._access(store)
        with mutation_lock(self.root / '.dataset.lock'):
            d = self.draft()
            if d is None:
                raise ValueError('Clone a version or create a Dataset Draft first')
            existing = {e['case_id'] for e in d['cases']}
            for selection in selections:
                case = store.catalogue.case(selection.case_id)
                store.require('export', case_id=case.case_id)
                if case.case_id in existing:
                    raise ValueError('Remove the old draft case before adding its current revision')
                existing.add(case.case_id)
                if selection.image_ids is None and selection.segmentation_ids is None:
                    selection = replace(selection, field_ids=case.case_field_ids)
                document, _ = store.read_checkpoint(case.case_id, case.current.file_id)
                _, _, content = select_document(document, case.bindings, selection)
                if not set(selection.field_ids) <= set(case.case_field_ids):
                    raise ValueError('Selected fields do not belong to this case')
                d['cases'].append(dict(kind='batch', case_id=case.case_id, case_name=case.name,
                    project_id=store.catalogue.definition.project_id, checkpoint_id=case.current.file_id,
                    case_sha256=_fingerprint(case), definition_sha256=definition_digest(store.catalogue.definition),
                    selection=_selection_record(selection), content=content))
            self._save_draft(d, store)
        return self.draft()

    def remove_cases(self, store, case_ids):
        self._access(store)
        with mutation_lock(self.root / '.dataset.lock'):
            d = self.draft()
            if d is None or not set(case_ids) <= {e['case_id'] for e in d['cases']}:
                raise ValueError('Select existing Draft cases')
            d['cases'] = [e for e in d['cases'] if e['case_id'] not in case_ids]
            self._save_draft(d, store)
        return self.draft()

    def discard(self, store):
        self._access(store)
        with mutation_lock(self.root / '.dataset.lock'):
            self.draft()
            (self.root / 'draft.json').unlink(missing_ok=True)

    def open_version(self, revision=None, cancel=None):
        r = self.read()
        if not r['versions']:
            raise ValueError('Dataset has no published version; publish its Draft first')
        revision = max(v['revision'] for v in r['versions']) if revision is None else revision
        v = next((v for v in r['versions'] if v['revision'] == revision), None)
        if v is None:
            raise ValueError('Dataset version is missing')
        path = _package_path(self.root, f'versions/v{revision:03d}')
        # A version is a package, never another version index (prevents recursion).
        manifest = _read_json(path / 'manifest.json', MAX_PACKAGE_MANIFEST, 'Dataset package')
        if manifest.get('format') == FORMAT:
            raise ValueError('Nested Dataset version indexes are unsupported')
        package = open_dataset_package(path, cancel)
        if (package.snapshot.dataset_id, package.snapshot.revision, package.snapshot.content_sha256, len(package.cases)) != (
                r['dataset_id'], revision, v['content_sha256'], v['case_count']):
            raise ValueError('Dataset version differs from its published identity')
        return package

    def _package_access(self, store, package):
        self._access(store)
        for detail in package.snapshot.metadata['cases']:
            if detail.get('batch_project_id', package.snapshot.metadata.get('batch_project_id')) == store.catalogue.definition.project_id:
                store.require('export', case_id=detail['batch_case_id'])

    def _verify_entry(self, store, entry):
        self._access(store)
        case = store.catalogue.case(entry['case_id'])
        store.require('export', case_id=case.case_id)
        if (store.catalogue.definition.project_id != entry['project_id']
                or case.current.file_id != entry['checkpoint_id']
                or _fingerprint(case) != entry['case_sha256']
                or definition_digest(store.catalogue.definition) != entry['definition_sha256']):
            raise ValueError(f'{case.name}: source case or project changed; remove and add its current revision to the Draft')
        return case

    def publish(self, store, cancel=None):
        self._access(store)
        with mutation_lock(self.root / '.dataset.lock'):
            index = self.read(); d = self.draft()
            if d is None or not d['cases']:
                raise ValueError('Add at least one case to the Dataset Draft')
            if len(index['versions']) >= MAX_VERSIONS:
                raise ValueError('Dataset version limit reached')
            revision = index['last_revision'] + 1
            if revision > 999999:
                raise ValueError('Dataset revision limit reached')
            destination = _package_path(self.root, f'versions/v{revision:03d}')
            if destination.exists():
                raise FileExistsError('Unindexed version folder exists; inspect it before retrying publication')
            records, details, locations, packages = [], [], [], {}
            with tempfile.TemporaryDirectory(prefix='.publish-', dir=self.root) as temporary:
                stage = Path(temporary)
                for entry in d['cases']:
                    check_cancel(cancel)
                    if entry['kind'] == 'batch':
                        case = self._verify_entry(store, entry)
                        _, snapshot = create_dataset_snapshot(store, (_selection(entry['selection']),), store.user,
                            stage / (case.case_id + '.json'), index['dataset_id'], index['name'], cancel,
                            unified=True, documents=stage)
                        detail = _plain_json(snapshot.metadata['cases'][0])
                        if detail['selection'] != entry['content']:
                            raise ValueError('Draft content selection changed; remove and add the case again')
                        checkpoint = stage / (case.case_id + '.piriview') if detail['selection']['projected'] else store.case_path(case.case_id)
                        doc = ProjectSerializer.load(checkpoint); resolver = store.resolve_checkpoint_sources(doc, checkpoint)
                        if resolver.resolve():
                            raise ValueError('A selected original source is missing or changed')
                        records.append(snapshot.cases[0]); details.append(detail)
                        locations.append((checkpoint, dict(resolver.paths)))
                    else:
                        rev = entry['revision']
                        if rev not in packages:
                            packages[rev] = self.open_version(rev, cancel)
                        package = packages[rev]
                        self._package_access(store, package)
                        if package.snapshot.content_sha256 != entry['content_sha256']:
                            raise ValueError('Draft source Dataset version changed')
                        i = next(i for i, c in enumerate(package.cases) if c.batch_case_id == entry['case_id'])
                        records.append(package.snapshot.cases[i]); details.append(_plain_json(package.snapshot.metadata['cases'][i]))
                        item = package.cases[i]; locations.append((item.checkpoint_path, dict(item.source_paths)))
                attribution = Attribution.capture(store.user)
                metadata = dict(name=index['name'], source_policy='reference', partition_status='unassigned',
                    batch_project_id=store.catalogue.definition.project_id, cases=details,
                    publication=asdict(attribution), storage_policy='portable', draft_id=d['draft_id'],
                    lineage=[{key: entry[key] for key in (
                        ('kind', 'case_id', 'revision', 'content_sha256') if entry['kind'] == 'version' else
                        ('kind', 'case_id', 'project_id', 'checkpoint_id', 'case_sha256', 'definition_sha256'))}
                        for entry in d['cases']])
                body = dict(dataset_id=index['dataset_id'], revision=revision,
                            cases=[r.to_dict() for r in records], metadata=metadata)
                snapshot = decode_record(encode_record(DatasetSnapshot(index['dataset_id'], revision,
                    attribution.recorded_at, attribution, tuple(records), SplitAssignment((), (), ()),
                    sha256(canonical_json(body)).hexdigest(), metadata, required_features=('batch_dataset_v4',))))
                def recheck():
                    check_cancel(cancel); self._access(store)
                    for package in packages.values():
                        self._package_access(store, package)
                    for entry in d['cases']:
                        if entry['kind'] == 'batch':
                            case = self._verify_entry(store, entry)
                            document, resolver = store.read_checkpoint(case.case_id, case.current.file_id)
                            if resolver.resolve():
                                raise ValueError('An original source changed before Dataset publication')
                package = publish_dataset_package(snapshot, locations, stage / 'version', store.user,
                                                  cancel=cancel, before_publish=recheck)
                with mutation_lock(store.lock_path):
                    recheck()
                    companion = companion_path(destination)
                    if companion.exists() or companion.is_symlink():
                        raise FileExistsError('Dataset version experiment companion already exists')
                    os.rename(companion_path(package.root), companion)
                    try:
                        os.rename(package.root, destination)
                        index['versions'].append(dict(revision=revision, content_sha256=snapshot.content_sha256,
                            case_count=len(records), published_by=asdict(attribution)))
                        index.update(last_revision=revision, last_published_draft=d['draft_id'])
                        atomic_write(self.root / 'manifest.json', _raw(index))
                    except BaseException:
                        if destination.exists():
                            shutil.rmtree(destination)
                        companion.unlink(missing_ok=True)
                        raise
                try:
                    (self.root / 'draft.json').unlink(missing_ok=True)
                except OSError:
                    pass  # last_published_draft makes cleanup recoverable
            return self.open_version(revision)

    def remove_version(self, store, revision):
        self._access(store)
        with mutation_lock(self.root / '.dataset.lock'):
            d = self.draft()
            if d and any(e['kind'] == 'version' and e['revision'] == revision for e in d['cases']):
                raise ValueError('This version is referenced by the Dataset Draft')
            package = self.open_version(revision)
            self._package_access(store, package)
            index = self.read()
            self._access(store)
            trash = self.root / ('.removed-' + uuid4().hex)
            os.rename(package.root, trash)
            try:
                index['versions'] = [v for v in index['versions'] if v['revision'] != revision]
                atomic_write(self.root / 'manifest.json', _raw(index))
            except BaseException:
                os.rename(trash, package.root)
                raise
            shutil.rmtree(trash)
