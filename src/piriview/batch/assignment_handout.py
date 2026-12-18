"""Complete, recipient-bound Assignment handouts and local reviewer work.

The ZIP transports existing ProjectSerializer documents and exact original image
bytes. It never extracts an untrusted archive by member path.
"""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile
from uuid import uuid4, uuid5, UUID

from piriview.batch.models import normalized_invitation_email
from piriview.batch.package_io import (MAX_PACKAGE_BYTES, MAX_PACKAGE_FILES,
    MAX_PACKAGE_MANIFEST, _copy_verified, _package_path, _read_json,
    _reject_links, _safe_filename, _safe_relative, _write_new)
from piriview.batch.storage import atomic_write, check_cancel, mutation_lock
from piriview.core.provenance import Attribution, UserIdentity
from piriview.core.workspace import WorkspacePresentation
from piriview.navigation.service import NavigationService
from piriview.project.model import ProjectDocument
from piriview.project.serializer import ProjectSerializer
from piriview.project.sources import SourceResolver, hash_file
from piriview.segmentation.arrays import chunks
from piriview.three_d.models import SceneState
from piriview.quantification.history import AnalysisArchive


SUFFIX = '.piriassignment'
FORMAT = 'PiriView Assignment'
SCHEMA = 1
MAX_MANIFEST = min(MAX_PACKAGE_MANIFEST, 16 * 1024**2)
_ID = r'[0-9a-f]{32}'
_SHA = r'[0-9a-f]{64}'
_ROLES = {'editable', 'reference'}


def _json(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       allow_nan=False, separators=(',', ':')) + '\n').encode('utf-8')


def _uuid(value):
    try:
        if str(UUID(value)) != value:
            raise ValueError
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError('Assignment requires an exact global account identity') from error


def _file(path, relative, kind, cancel=None):
    _reject_links(path)
    if not path.is_file():
        raise ValueError('Assignment input is not a regular file')
    size = path.stat().st_size
    if size > MAX_PACKAGE_BYTES:
        raise ValueError('Assignment file exceeds package size limit')
    return dict(path=relative, size=size, sha256=hash_file(path, cancel), kind=kind)


def _mask_hash(mask):
    digest = sha256()
    for block in chunks(mask.values):
        digest.update(memoryview(block).cast('B'))
    return digest.hexdigest()


def _clean_document(document, mask_ids):
    """Project-owned mask codec, with assignment-excluded measurement/analysis state."""
    navigation = NavigationService()
    navigation.select_cell(0)
    return replace(document, masks=tuple(m for m in document.masks
                                         if m.segmentation_id in mask_ids),
        measurements=(), analyses=AnalysisArchive(), three_d_scene=SceneState(),
        navigation=navigation.workspace_snapshot(), ui_state=WorkspacePresentation(), workspace_state=None,
        segment_selection=None)


@dataclass(frozen=True)
class MissingSegmentations(Exception):
    by_segmentation: dict[str, tuple[str, ...]]

    def __str__(self):
        return 'Selected segmentations missing: ' + '; '.join(
            f'{name}: {", ".join(cases)}' for name, cases in self.by_segmentation.items())


@dataclass(frozen=True)
class Handout:
    path: Path
    manifest: dict


def assignment_mode(path):
    """Read only the bounded mode hint; callers must then fully validate the package."""
    path = Path(path).expanduser().absolute()
    _reject_links(path)
    try:
        with zipfile.ZipFile(path) as archive:
            entries = [info for info in archive.infolist() if info.filename == 'manifest.json']
            if len(entries) != 1 or entries[0].file_size > MAX_MANIFEST:
                raise ValueError('Invalid Assignment manifest')
            manifest = json.loads(archive.read(entries[0]), object_pairs_hook=_unique_object,
                                  parse_constant=_invalid_constant)
            if not isinstance(manifest, dict) or manifest.get('format') != FORMAT:
                raise ValueError('Not a PiriView Assignment package')
            mode = manifest.get('mode')
            if mode not in ('handout', 'return'):
                raise ValueError('Unsupported Assignment package mode')
            return mode
    except (OSError, KeyError, UnicodeError, zipfile.BadZipFile, json.JSONDecodeError) as error:
        raise ValueError('Cannot read Assignment package') from error


def _preflight(store, assignment, roles, missing_choice):
    if not isinstance(roles, dict) or any(not isinstance(k, str) or v not in _ROLES
                                            for k, v in roles.items()):
        raise ValueError('Choose Editable assignment or Reference only for each supplied segmentation')
    selected = {}
    missing = {name: [] for name in roles}
    missing_ids = set()
    for case_id in assignment.case_ids:
        case = store.catalogue.case(case_id)
        if not case.current:
            raise ValueError(f'{case.name}: save the case before creating a handout')
        document, resolver = store.read_case(case_id)
        if resolver.unresolved():
            raise ValueError(f'{case.name}: original source missing or changed')
        by_name = {}
        for mask in document.masks:
            by_name.setdefault(mask.name, []).append(mask)
        chosen = []
        for name, role in roles.items():
            found = by_name.get(name, ())
            if len(found) > 1:
                raise ValueError(f'{case.name}: duplicate segmentation name {name!r}; rename before handout')
            if not found:
                missing[name].append(case.name)
                missing_ids.add(case_id)
            else:
                chosen.append((found[0], role))
        selected[case_id] = (case, document, resolver, chosen)
    missing = {name: tuple(cases) for name, cases in missing.items() if cases}
    if missing and missing_choice not in ('remove_cases', 'proceed'):
        raise MissingSegmentations(missing)
    if missing_choice == 'remove_cases':
        selected = {cid: item for cid, item in selected.items() if cid not in missing_ids}
        if not selected:
            raise ValueError('Removing missing cases would leave an empty handout')
    return selected, missing


def export_handout(store, recipient, destination, roles, *, missing_choice=None, cancel=None):
    """Publish one full current assignment; a reserved revision is never reused."""
    store.require('admin')
    destination = Path(destination).expanduser().absolute()
    if destination.suffix.lower() != SUFFIX or destination.exists() or not destination.parent.is_dir():
        raise ValueError('Choose a new .piriassignment file in an existing folder')
    _reject_links(destination)
    if destination.is_relative_to(store.data_root):
        raise ValueError('Choose a handout destination outside the Batch managed folder')
    if not isinstance(recipient, tuple) or len(recipient) != 2:
        raise ValueError('Select one current assignment recipient')
    assignment = store.catalogue.assignment_for(*recipient)
    if assignment is None or not assignment.case_ids:
        raise ValueError('The recipient has no currently assigned cases')
    if recipient[0] == 'account':
        _uuid(recipient[1])
        if not any(
                m.user.user_id == recipient[1] and m.roles == ('reviewer',)
                for m in store.catalogue.members):
            raise ValueError('Handouts require a current Reviewer account')
        binding = dict(kind='account', user_id=recipient[1])
    else:
        invitation = next((i for i in store.catalogue.invitations
                           if i.invitation_id == recipient[1] and i.accepted_by is None
                           and i.role == 'reviewer'), None)
        if invitation is None:
            raise ValueError('Handouts require a current pending Reviewer')
        binding = dict(kind='pending', invitation_id=invitation.invitation_id,
                       email=invitation.email)
    selected, missing = _preflight(store, assignment, roles, missing_choice)
    catalogue_pin = store.digest
    with tempfile.TemporaryDirectory(prefix='.piriassignment-', dir=destination.parent) as temp:
        stage = Path(temp)
        cases, files, sources = [], [], {}
        for case_id, (case, document, resolver, masks) in selected.items():
            check_cancel(cancel)
            rel = f'cases/{case_id}.piriview'
            projected = _clean_document(document, {m.segmentation_id for m, _ in masks})
            ProjectSerializer.save(projected, _package_path(stage, rel))
            files.append(_file(_package_path(stage, rel), rel, 'case', cancel))
            for source in projected.sources:
                key = (source.sha256, source.size)
                if key not in sources:
                    target = f'sources/{source.sha256}-{source.size}/{_safe_filename(source.path)}'
                    sources[key] = (target, Path(resolver.paths[source.key]), source)
            cases.append(dict(case_id=case_id, name=case.name,
                checkpoint_id=case.current.file_id, checkpoint_sha256=case.current.sha256,
                image_bindings=[asdict(b) for b in case.bindings],
                sources=[dict(key=s.key, size=s.size, sha256=s.sha256)
                         for s in projected.sources],
                segmentations=[dict(segmentation_id=m.segmentation_id, name=m.name, role=role,
                    sha256=_mask_hash(m)) for m, role in masks],
                fields=[asdict(v) for v in case.current.fields],
                field_ids=list(case.case_field_ids),
                comments=[asdict(v) for v in case.comments],
                missing=[name for name in roles if name not in {m.name for m, _ in masks}]))
        for target, source, expected in sources.values():
            check_cancel(cancel)
            _copy_verified(source, _package_path(stage, target), expected.size,
                           expected.sha256, cancel)
            files.append(_file(_package_path(stage, target), target, 'source', cancel))
        if len(files) > MAX_PACKAGE_FILES or sum(f['size'] for f in files) > MAX_PACKAGE_BYTES:
            raise ValueError('Assignment exceeds package bounds')
        # No patient pixels or source-side credentials enter the metadata ledger.
        store.verify_current()
        if store.digest != catalogue_pin:
            raise ValueError('Batch assignment changed while preparing the handout')
        ledger = store.data_root / 'assignments' / assignment.assignment_id / 'handout.json'
        with mutation_lock(store.lock_path):
            store.verify_current(); store.require('admin')
            current = store.catalogue.assignment_for(*recipient)
            if store.digest != catalogue_pin or current != assignment:
                raise ValueError('Assignment changed; create the handout again')
            for case_id, (case, document, resolver, masks) in selected.items():
                if hash_file(store.case_path(case_id), cancel) != case.current.sha256:
                    raise ValueError(f'{case.name}: source checkpoint changed; retry handout')
            for target, source, expected in sources.values():
                if source.stat().st_size != expected.size or hash_file(source, cancel) != expected.sha256:
                    raise ValueError('Original medical image changed; retry handout')
            prior = _read_json(ledger, MAX_MANIFEST, 'handout revision') if ledger.exists() else None
            if prior is not None and (set(prior) != {'assignment_id', 'reserved'}
                    or prior['assignment_id'] != assignment.assignment_id
                    or type(prior['reserved']) is not int or prior['reserved'] < 1):
                raise ValueError('Invalid handout revision ledger')
            revision = (prior['reserved'] if prior else 0) + 1
            manifest = dict(format=FORMAT, schema_version=SCHEMA, mode='handout',
                assignment_id=assignment.assignment_id, handout_revision=revision,
                source_project_id=store.catalogue.definition.project_id,
                recipient=binding, definition=asdict(store.catalogue.definition),
                case_ids=list(selected), cases=cases, files=files,
                exceptions=missing if missing_choice == 'proceed' else {},
                privacy_notice='Contains original medical images. Not encrypted.')
            manifest['manifest_sha256'] = sha256(_json(manifest)).hexdigest()
            raw = _json(manifest)
            if len(raw) > MAX_MANIFEST:
                raise ValueError('Assignment manifest exceeds the size limit')
            _write_new(stage / 'manifest.json', raw)
            temp_zip = stage / 'handout.tmp'
            with zipfile.ZipFile(temp_zip, 'w', compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=3, allowZip64=True) as archive:
                for item in files:
                    archive.write(_package_path(stage, item['path']), item['path'])
                archive.write(stage / 'manifest.json', 'manifest.json')
            inspect_handout(temp_zip, cancel)
            # Reserve before publication: a failed/cancelled publish may skip a
            # revision, but can never issue two distinct handouts with one revision.
            check_cancel(cancel)
            _reject_links(ledger)
            ledger.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(ledger, _json(dict(assignment_id=assignment.assignment_id,
                                            reserved=revision)))
            try:
                os.link(temp_zip, destination)  # atomic no-replacement on same filesystem
            except OSError:
                if destination.exists():
                    raise FileExistsError('Handout destination already exists')
                raise
    return Handout(destination, manifest)


def _member_kind(relative):
    if re.fullmatch(rf'cases/{_ID}\.piriview', relative):
        return 'case'
    if re.fullmatch(rf'sources/{_SHA}-[0-9]+/[^/]+', relative):
        return 'source'
    return None


def inspect_handout(path, cancel=None):
    """Verify the complete bounded archive without extracting a member."""
    path = Path(path).expanduser().absolute()
    _reject_links(path)
    if path.suffix.lower() not in (SUFFIX, '.tmp') or not path.is_file():
        raise ValueError('Choose a .piriassignment handout')
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if not 2 <= len(infos) <= MAX_PACKAGE_FILES + 1:
                raise ValueError('Invalid assignment member count')
            names, total = set(), 0
            for info in infos:
                check_cancel(cancel)
                name = _safe_relative(info.filename).as_posix()
                folded = name.casefold()
                if (folded in names or info.is_dir() or info.flag_bits & 1
                        or info.file_size < 0 or info.compress_size < 0
                        or info.file_size > MAX_PACKAGE_BYTES
                        or info.external_attr >> 16 & 0o170000 == 0o120000):
                    raise ValueError('Unsafe or duplicate assignment member')
                names.add(folded); total += info.file_size
                if total > MAX_PACKAGE_BYTES:
                    raise ValueError('Assignment exceeds package size limit')
            entry = archive.getinfo('manifest.json')
            if entry.file_size > MAX_MANIFEST:
                raise ValueError('Assignment manifest is too large')
            manifest = json.loads(archive.read(entry), object_pairs_hook=_unique_object,
                                  parse_constant=_invalid_constant)
            required = {'format', 'schema_version', 'mode', 'assignment_id',
                        'handout_revision', 'source_project_id', 'recipient',
                        'definition', 'case_ids', 'cases', 'files', 'exceptions',
                        'privacy_notice', 'manifest_sha256'}
            if (not isinstance(manifest, dict) or set(manifest) != required
                    or manifest['format'] != FORMAT or manifest['schema_version'] != SCHEMA
                    or manifest['mode'] != 'handout'
                    or not re.fullmatch(_ID, manifest['assignment_id'])
                    or not re.fullmatch(_ID, manifest['source_project_id'])
                    or type(manifest['handout_revision']) is not int
                    or manifest['handout_revision'] < 1
                    or manifest['privacy_notice'] != 'Contains original medical images. Not encrypted.'):
                raise ValueError('Unsupported or invalid Assignment manifest')
            definition = manifest['definition']
            if (not isinstance(definition, dict) or
                    definition.get('project_id') != manifest['source_project_id']
                    or not isinstance(definition.get('name'), str)
                    or not isinstance(definition.get('case_fields'), list)):
                raise ValueError('Assignment source project does not match its definition')
            unsigned = dict(manifest); unsigned.pop('manifest_sha256')
            if manifest['manifest_sha256'] != sha256(_json(unsigned)).hexdigest():
                raise ValueError('Assignment manifest hash mismatch')
            binding = manifest['recipient']
            if not isinstance(binding, dict) or binding.get('kind') == 'account':
                if not isinstance(binding, dict) or set(binding) != {'kind', 'user_id'}:
                    raise ValueError('Invalid recipient binding')
                _uuid(binding['user_id'])
            elif (set(binding) != {'kind', 'invitation_id', 'email'}
                  or binding['kind'] != 'pending'
                  or not re.fullmatch(_ID, binding['invitation_id'])
                  or normalized_invitation_email(binding['email']) != binding['email']):
                raise ValueError('Invalid pending recipient binding')
            files = manifest['files']
            if not isinstance(files, list) or len(files) != len(infos) - 1:
                raise ValueError('Incomplete assignment inventory')
            records = {}
            for item in files:
                if (not isinstance(item, dict) or set(item) != {'path', 'size', 'sha256', 'kind'}
                        or type(item['size']) is not int or item['size'] < 0
                        or not isinstance(item['sha256'], str)
                        or not re.fullmatch(_SHA, item['sha256'])):
                    raise ValueError('Invalid assignment inventory record')
                rel = _safe_relative(item['path']).as_posix()
                if rel in records or item['kind'] != _member_kind(rel):
                    raise ValueError('Unexpected or duplicate assignment file')
                records[rel] = item
            if {n.casefold() for n in records} | {'manifest.json'} != names:
                raise ValueError('Missing or unexpected assignment files')
            cases = manifest['cases']; ids = manifest['case_ids']
            if (not isinstance(cases, list) or not cases or not isinstance(ids, list)
                    or len(ids) != len(cases) or len(ids) != len(set(ids))
                    or any(not re.fullmatch(_ID, cid) for cid in ids)
                    or {c.get('case_id') for c in cases if isinstance(c, dict)} != set(ids)
                    or {f'cases/{cid}.piriview' for cid in ids}
                       != {p for p, item in records.items() if item['kind'] == 'case'}):
                raise ValueError('Invalid assigned case inventory')
            for relative, item in records.items():
                info = archive.getinfo(relative)
                if info.file_size != item['size']:
                    raise ValueError('Assignment member size mismatch')
                digest = sha256()
                with archive.open(info) as member:
                    while block := member.read(4 * 1024**2):
                        check_cancel(cancel); digest.update(block)
                if digest.hexdigest() != item['sha256']:
                    raise ValueError('Assignment member hash mismatch')
            used_sources = set()
            for record in cases:
                if (not isinstance(record, dict) or record.get('case_id') not in ids
                        or not isinstance(record.get('sources'), list)
                        or not isinstance(record.get('segmentations'), list)
                        or not isinstance(record.get('fields'), list)
                        or not isinstance(record.get('comments'), list)
                        or not isinstance(record.get('field_ids'), list)
                        or not isinstance(record.get('missing'), list)):
                    raise ValueError('Invalid assignment case record')
                if len(record['segmentations']) != len({m.get('segmentation_id')
                        for m in record['segmentations'] if isinstance(m, dict)}):
                    raise ValueError('Duplicate supplied segmentation')
                for source in record['sources']:
                    match = [p for p, item in records.items() if item['kind'] == 'source'
                             and (item['sha256'], item['size']) == (source.get('sha256'), source.get('size'))]
                    if len(match) != 1:
                        raise ValueError('Missing or ambiguous case image')
                    used_sources.add(match[0])
            if used_sources != {p for p, item in records.items() if item['kind'] == 'source'}:
                raise ValueError('Unused assignment source')
            return Handout(path, manifest)
    except (OSError, KeyError, TypeError, AttributeError, UnicodeError, json.JSONDecodeError,
            zipfile.BadZipFile, EOFError) as error:
        raise ValueError(f'Invalid Assignment handout: {error}') from error


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('Invalid JSON constant')


def _source_path(root, record, source):
    files = record['files']
    match = [f['path'] for f in files if f['kind'] == 'source'
             and (f['sha256'], f['size']) == (source.sha256, source.size)]
    if len(match) != 1:
        raise ValueError('Handout image identity is unavailable')
    return _package_path(root, match[0])


def _validated_case(root, manifest, entry):
    path = _package_path(root, f"cases/{entry['case_id']}.piriview")
    document = ProjectSerializer.load(path)
    if (len(document.sources) != len(entry['sources'])
            or {(s.key, s.size, s.sha256) for s in document.sources} !=
               {(s['key'], s['size'], s['sha256']) for s in entry['sources']}):
        raise ValueError('Handout project image evidence does not match its manifest')
    actual_masks = {m.segmentation_id: m for m in document.masks}
    if len(actual_masks) != len(entry['segmentations']) or set(actual_masks) != {
            m['segmentation_id'] for m in entry['segmentations']}:
        raise ValueError('Handout segmentation selection changed')
    for item in entry['segmentations']:
        mask = actual_masks[item['segmentation_id']]
        if (item['role'] not in _ROLES or item['name'] != mask.name
                or item['sha256'] != _mask_hash(mask)):
            raise ValueError('Handout segmentation evidence changed')
    resolver = SourceResolver(document.sources, path)
    for source in document.sources:
        resolver.locate(source.key, _source_path(root, manifest, source))
    from piriview.project.service import prepare_workspace
    prepare_workspace(document, resolver)  # geometry, decoder, mask and content checks
    return document, resolver


def _extract_verified(handout, root, cancel=None):
    """Extract only manifest-declared regular members after full archive validation."""
    _reject_links(root)
    root.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(handout.path) as archive:
        for item in handout.manifest['files']:
            check_cancel(cancel)
            target = _package_path(root, item['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            digest, copied = sha256(), 0
            with archive.open(item['path']) as member, target.open('xb') as output:
                while block := member.read(4 * 1024**2):
                    check_cancel(cancel)
                    copied += len(block)
                    if copied > item['size']:
                        raise ValueError('Handout member grew during extraction')
                    output.write(block); digest.update(block)
                output.flush(); os.fsync(output.fileno())
            if copied != item['size'] or digest.hexdigest() != item['sha256']:
                raise ValueError('Handout member changed during extraction')
    for entry in handout.manifest['cases']:
        _validated_case(root, handout.manifest, entry)


def _load_index(path):
    index = _read_json(path, MAX_MANIFEST, 'reviewer assignment workspace')
    common = {'format', 'schema_version', 'assignment_id', 'source_project_id',
              'user_id', 'revision', 'manifest_sha256', 'cases', 'work'}
    version = index.get('schema_version')
    extras = {'states', 'returns'} if version == 3 else {'states'} if version == 2 else set()
    if (set(index) != (common | extras)
            or index['format'] != FORMAT or version not in (1, 2, 3)
            or type(index['revision']) is not int or index['revision'] < 1
            or not isinstance(index['cases'], list) or not isinstance(index['work'], dict)):
        raise ValueError('Invalid reviewer assignment workspace')
    _uuid(index['user_id'])
    if version == 1:
        index = dict(index, schema_version=2, states={})
    if version < 3:
        index = dict(index, schema_version=3, returns={})
    if (not isinstance(index['states'], dict) or not set(index['states']) <= set(index['cases'])
            or any(state not in ('saved', 'ready') for state in index['states'].values())
            or any(state == 'ready' and cid not in index['work'] for cid, state in index['states'].items())):
        raise ValueError('Invalid reviewer assignment case state')
    if (not isinstance(index['returns'], dict) or any(not re.fullmatch(_ID, cid) for cid in index['returns'])
            or any(type(value) is not int or value < 1 for value in index['returns'].values())):
        raise ValueError('Invalid reviewer return revisions')
    return index


class ReviewerWorkspace:
    """Reviewer-local authority; the source Batch project is never opened writable."""

    read_only = False

    def __init__(self, root, user, index):
        self.root, self.user, self.index = Path(root), user, index

    def close(self):
        """Durable Reviewer work remains available after its UI closes."""

    @property
    def revision(self):
        return self.index['revision']

    @property
    def case_ids(self):
        return tuple(self.index['cases'])

    def case_state(self, case_id):
        if case_id not in self.case_ids:
            raise ValueError('Case is outside the active assignment')
        return self.index['states'].get(case_id, 'saved')

    def ready_case_ids(self):
        """ASSIGN-C eligibility: only durably saved, locally Ready cases."""
        return tuple(cid for cid in self.case_ids if self.case_state(cid) == 'ready'
                     and cid in self.index['work'])

    def mark_ready(self, case_id):
        if case_id not in self.index['work']:
            raise ValueError('Save reviewer work before marking this case Ready')
        self._entry(case_id)
        states = dict(self.index['states'], **{case_id: 'ready'})
        self._write_index(dict(self.index, states=states, schema_version=3))

    def mark_saved(self, case_id):
        if self.case_state(case_id) == 'ready':
            self._write_index(dict(self.index, states=dict(self.index['states'], **{case_id: 'saved'}),
                                   schema_version=3))

    def _layer(self):
        root = self.root / f"revision-{self.revision}"
        manifest = _read_json(root / 'manifest.json', MAX_MANIFEST, 'assignment layer manifest')
        unsigned = dict(manifest); unsigned.pop('manifest_sha256', None)
        if (manifest.get('manifest_sha256') != self.index['manifest_sha256']
                or sha256(_json(unsigned)).hexdigest() != self.index['manifest_sha256']):
            raise ValueError('Assignment layer changed')
        return root, manifest

    def _entry(self, case_id):
        if case_id not in self.case_ids:
            raise ValueError('Case is outside the active assignment')
        root, manifest = self._layer()
        return root, manifest, next(c for c in manifest['cases'] if c['case_id'] == case_id)

    def case_document(self, case_id):
        """Compose source layer with owned work; references remain locked context."""
        root, manifest, entry = self._entry(case_id)
        source, resolver = _validated_case(root, manifest, entry)
        work = self.index['work'].get(case_id, {})
        owned = ()
        if work.get('file'):
            doc = ProjectSerializer.load(_package_path(self.root, work['file']))
            owned = tuple(m for m in doc.masks if m.segmentation_id in work['mask_ids'])
            if len(owned) != len(work['mask_ids']):
                raise ValueError('Reviewer-owned segmentation missing')
        existing = {m.segmentation_id: m for m in owned}
        added = list(owned)
        reference = []
        provenance = dict(work.get('provenance', {}))
        for supplied in entry['segmentations']:
            original = next(m for m in source.masks if m.segmentation_id == supplied['segmentation_id'])
            if supplied['role'] == 'reference':
                reference.append(replace(original, labels=tuple(replace(label, locked=True)
                                                                for label in original.labels)))
            else:
                old_copy = next((p for p in provenance.values()
                    if p.get('kind') == 'editable_copy' and p.get('source_name') == original.name
                    and p.get('case_id') == case_id), None)
                work_id = 'seg:' + uuid5(UUID(manifest['assignment_id']),
                    case_id + '\0' + original.segmentation_id).hex
                if work_id not in existing and old_copy is None:
                    copied = replace(original, segmentation_id=work_id,
                        created_by=Attribution.capture(self.user))
                    added.append(copied)
                    provenance[work_id] = dict(kind='editable_copy',
                        source_segmentation_id=original.segmentation_id,
                        source_name=original.name,
                        source_sha256=supplied['sha256'],
                        assignment_id=manifest['assignment_id'],
                        handout_revision=manifest['handout_revision'],
                        case_id=case_id, reviewer_id=self.user.user_id,
                        source_image_sha256=[s['sha256'] for s in entry['sources']])
        # A newly created copy is only persisted by explicit reviewer Save.
        self._open_provenance = provenance
        composite = replace(source, masks=tuple(reference + added), segment_selection=None)
        return composite, resolver

    def _write_index(self, index):
        with mutation_lock(self.root / 'work.lock'):
            disk = _load_index(self.root / 'index.json')
            if disk != self.index:
                raise ValueError('Reviewer workspace changed; reopen before saving')
            atomic_write(self.root / 'index.json', _json(index))
            self.index = index

    def save_case(self, case_id, document, *, fields=None, new_comments=()):
        """Save only reviewer-owned masks/fields/comments; reject source edits."""
        root, manifest, entry = self._entry(case_id)
        original, _ = _validated_case(root, manifest, entry)
        if not isinstance(document, ProjectDocument):
            raise ValueError('Save an existing PiriView case capture')
        if (sorted((s.size, s.sha256) for s in document.sources) !=
                sorted((s.size, s.sha256) for s in original.sources)
                or {s.descriptor.dataset_id for s in document.series} !=
                   {s.descriptor.dataset_id for s in original.series}):
            raise ValueError('Reviewer work cannot add or replace the supplied images')
        resolver = SourceResolver(document.sources, root / f"cases/{case_id}.piriview")
        for source in document.sources:
            resolver.locate(source.key, _source_path(root, manifest, source))
        from piriview.project.service import prepare_workspace
        prepare_workspace(document, resolver)
        base = {m.segmentation_id: m for m in original.masks}
        reference_ids = {item['segmentation_id'] for item in entry['segmentations']
                         if item['role'] == 'reference'}
        for ref_id in reference_ids:
            item = next((m for m in document.masks if m.segmentation_id == ref_id), None)
            expected = replace(base[ref_id], labels=tuple(replace(label, locked=True)
                                                          for label in base[ref_id].labels))
            if (item is None or _mask_hash(item) != _mask_hash(expected)
                    or item.name != expected.name or item.labels != expected.labels
                    or item.association != expected.association
                    or item.image_associations != expected.image_associations
                    or item.target_dataset_id != expected.target_dataset_id
                    or item.opacity != expected.opacity):
                raise ValueError('Reference-only segmentation cannot be edited or removed')
        source_ids = set(base)
        if any(m.segmentation_id in source_ids - reference_ids for m in document.masks):
            raise ValueError('Administrator segmentation cannot be edited directly')
        owned = tuple(m for m in document.masks if m.segmentation_id not in source_ids)
        previous = self.index['work'].get(case_id, {})
        provenance = dict(previous.get('provenance', {}))
        provenance.update(getattr(self, '_open_provenance', {}))
        for mask in owned:
            if not mask.segmentation_id.startswith('seg:'):
                raise ValueError('Invalid reviewer segmentation identity')
            provenance.setdefault(mask.segmentation_id, dict(kind='reviewer_added',
                assignment_id=manifest['assignment_id'],
                handout_revision=manifest['handout_revision'], case_id=case_id,
                reviewer_id=self.user.user_id,
                source_image_sha256=[s['sha256'] for s in entry['sources']]))
        if fields is None:
            fields = previous.get('fields', entry['fields'])
        definitions = {f['field_id']: f for f in manifest['definition']['case_fields']}
        if not isinstance(fields, list) or any(not isinstance(f, dict) or
                f.get('field_id') not in entry['field_ids'] or f['field_id'] not in definitions
                for f in fields):
            raise ValueError('Invalid reviewer field values')
        if len({f['field_id'] for f in fields}) != len(fields):
            raise ValueError('Duplicate reviewer field value')
        from piriview.batch.models import CaseFieldValue
        for item in fields:
            definition = definitions[item['field_id']]
            value = item.get('value')
            if (definition['kind'] == 'category' and value not in definition['categories']
                    or definition['kind'] == 'scalar' and type(value) not in (int, float)
                    or definition['kind'] == 'text' and not isinstance(value, str)):
                raise ValueError('Reviewer field value does not match the project schema')
            attribution = item.get('recorded_by')
            if not isinstance(attribution, dict) or set(attribution) != {
                    'user_id', 'username', 'recorded_at', 'origin'}:
                raise ValueError('Invalid reviewer field attribution')
            CaseFieldValue(item['field_id'], value, Attribution(**attribution))
        if not isinstance(new_comments, (tuple, list)) or any(
                not isinstance(comment, str) or not comment.strip() or len(comment) > 8000
                for comment in new_comments):
            raise ValueError('Invalid reviewer comment')
        comments = list(previous.get('comments', ()))
        for comment in new_comments:
            comments.append(dict(comment_id=uuid4().hex, body=comment.strip(),
                                 recorded_by=asdict(Attribution.capture(self.user))))
        work_file = f'work/{case_id}/{uuid4().hex}.piriview'
        target = _package_path(self.root, work_file)
        target.parent.mkdir(parents=True, exist_ok=True)
        snapshot = replace(document, masks=owned, measurements=(), analyses=AnalysisArchive(),
                           three_d_scene=SceneState(), segment_selection=None)
        ProjectSerializer.save(snapshot, target)
        updated_work = dict(self.index['work'])
        updated_work[case_id] = dict(file=work_file,
            mask_ids=[m.segmentation_id for m in owned], provenance=provenance,
            fields=fields, comments=comments)
        states = dict(self.index['states'], **{case_id: 'saved'})
        index = dict(self.index, work=updated_work, states=states, schema_version=3)
        try:
            self._write_index(index)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return target


class HandoutInspection(ReviewerWorkspace):
    """Temporary source-layer view authorized by the existing BatchStore ACL."""

    read_only = True

    def __init__(self, root, user, index, store, temporary):
        super().__init__(root, user, index)
        self.store, self._temporary = store, temporary

    def _layer(self):
        self.store.verify_current()
        self.store.require('admin', user=self.user)
        return super()._layer()

    def case_state(self, case_id):
        super().case_state(case_id)
        return 'inspection'

    def case_document(self, case_id):
        root, manifest, entry = self._entry(case_id)
        return _validated_case(root, manifest, entry)

    def save_case(self, *args, **kwargs):
        raise ValueError('Administrator handout inspection is read-only')

    def _write_index(self, index):
        raise ValueError('Administrator handout inspection is read-only')

    def close(self):
        self._temporary.cleanup()


def open_handout_for_admin(path, user, store, cancel=None):
    """Inspect a handout without claiming its recipient or changing Reviewer work."""
    if not isinstance(user, UserIdentity):
        raise ValueError('Sign in to inspect an assignment')
    store.verify_current()
    store.require('admin', user=user)
    handout = inspect_handout(path, cancel)
    manifest = handout.manifest
    if (manifest['source_project_id'] != store.catalogue.definition.project_id
            or not any(item.assignment_id == manifest['assignment_id']
                       for item in store.catalogue.assignments)):
        raise ValueError('Handout belongs to another Batch project')
    temporary = tempfile.TemporaryDirectory(prefix='.assignment-inspection-')
    root = Path(temporary.name)
    try:
        layer = root / f'revision-{manifest["handout_revision"]}'
        _extract_verified(handout, layer, cancel)
        _write_new(layer / 'manifest.json', _json(manifest))
        index = dict(revision=manifest['handout_revision'], cases=manifest['case_ids'],
                     manifest_sha256=manifest['manifest_sha256'], work={}, states={}, returns={})
        store.verify_current()
        store.require('admin', user=user)
        return HandoutInspection(root, user, index, store, temporary)
    except Exception:
        temporary.cleanup()
        raise


def open_handout(path, user, *, workspace_path=None, workspace_base=None, verify_pending=None,
                 choices=None, cancel=None):
    """Claim/open/update a handout atomically under an authenticated identity.

    `choices` maps case IDs to explicit `remove`, `replace_image`, `keep_work`,
    or `replace_start` decisions where destructive/conflicting updates occur.
    """
    handout = inspect_handout(path, cancel)
    if not isinstance(user, UserIdentity):
        raise ValueError('Sign in to open an assignment')
    _uuid(user.user_id)
    manifest = handout.manifest
    base = (Path(workspace_base).expanduser().absolute() if workspace_base is not None
            else handout.path.parent / '.piriassignments')
    root = (Path(workspace_path).expanduser().absolute() if workspace_path is not None
            else base / manifest['source_project_id'] / manifest['assignment_id'])
    _reject_links(root)
    binding = manifest['recipient']
    if binding['kind'] == 'account' and binding['user_id'] != user.user_id:
        raise ValueError('This assignment belongs to another account')
    exists = root.exists()
    index = _load_index(root / 'index.json') if exists else None
    if index is not None and (index['assignment_id'] != manifest['assignment_id']
            or index['source_project_id'] != manifest['source_project_id']
            or index['user_id'] != user.user_id):
        raise ValueError('This local assignment belongs to another account or project')
    if binding['kind'] == 'pending' and index is None:
        from piriview.core.provenance import require_same_service
        require_same_service(user, manifest["definition"]["owner"]["user_id"])
        if not callable(verify_pending):
            raise ValueError('Sign in online and verify the intended email before claiming this assignment')
        verified = verify_pending()
        if (not isinstance(verified, tuple) or len(verified) != 2 or verified[0] != user
                or normalized_invitation_email(verified[1].strip()) != binding['email']):
            raise ValueError('Verified account email does not match the pending recipient')
    if index is not None and manifest['handout_revision'] < index['revision']:
        raise ValueError('An older handout cannot replace a newer assignment workspace')
    if index is not None and manifest['handout_revision'] == index['revision']:
        if manifest['manifest_sha256'] != index['manifest_sha256']:
            raise ValueError('Another handout used this assignment revision')
        layer = root / f"revision-{index['revision']}"
        if not layer.is_dir():
            raise ValueError('The local assignment layer is missing')
        return ReviewerWorkspace(root, user, index)
    previous = {}
    if index is not None:
        _, prior = ReviewerWorkspace(root, user, index)._layer()
        old_cases = {c['case_id']: c for c in prior['cases']}
        new_cases = {c['case_id']: c for c in manifest['cases']}
        choices = choices or {}
        for case_id in set(old_cases) - set(new_cases):
            if case_id in index['work'] and choices.get(case_id) != 'remove':
                raise ValueError('Assignment update will remove a case with reviewer work; confirm removal')
        for case_id in set(old_cases) & set(new_cases):
            old, new = old_cases[case_id], new_cases[case_id]
            changed_image = (old['sources'] != new['sources'] or
                             old['image_bindings'] != new['image_bindings'])
            if changed_image and case_id in index['work']:
                if choices.get(case_id) == 'keep_work':
                    raise ValueError('Keeping the current assignment version; update cancelled')
                if choices.get(case_id) != 'replace_image':
                    raise ValueError('Source image changed; confirm replacement and deletion of reviewer work')
            if not changed_image and case_id in index['work']:
                old_editable = {m['segmentation_id']: m['sha256'] for m in old['segmentations']
                                if m['role'] == 'editable'}
                new_editable = {m['segmentation_id']: m['sha256'] for m in new['segmentations']
                                if m['role'] == 'editable'}
                if old_editable != new_editable and choices.get(case_id) == 'replace_start':
                    # Drop only derived copies; reviewer-added masks stay in work.
                    work = dict(index['work'][case_id])
                    derived = {mid for mid, p in work.get('provenance', {}).items()
                               if p.get('kind') == 'editable_copy'}
                    work['mask_ids'] = [mid for mid in work.get('mask_ids', ()) if mid not in derived]
                    work['provenance'] = {mid: p for mid, p in work.get('provenance', {}).items()
                                          if mid not in derived}
                    previous[case_id] = work
                else:
                    previous[case_id] = index['work'][case_id]
            elif not changed_image and case_id in index['work']:
                previous[case_id] = index['work'][case_id]
    revision = manifest['handout_revision']
    if not exists:
        _reject_links(root.parent)
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.assignment-work-', dir=root.parent) as temp:
            stage = Path(temp) / 'workspace'; stage.mkdir()
            layer = stage / f'revision-{revision}'
            _extract_verified(handout, layer, cancel)
            _write_new(layer / 'manifest.json', _json(manifest))
            new_index = dict(format=FORMAT, schema_version=3,
                assignment_id=manifest['assignment_id'],
                source_project_id=manifest['source_project_id'], user_id=user.user_id,
                revision=revision, manifest_sha256=manifest['manifest_sha256'],
                cases=manifest['case_ids'], work={}, states={}, returns={})
            _write_new(stage / 'index.json', _json(new_index))
            os.rename(stage, root)
        return ReviewerWorkspace(root, user, new_index)
    layer = root / f'revision-{revision}'
    if layer.exists():
        raise ValueError('Conflicting assignment revision folder')
    with mutation_lock(root / 'work.lock'):
        if _load_index(root / 'index.json') != index:
            raise ValueError('Assignment changed during update; reopen it')
        with tempfile.TemporaryDirectory(prefix='.assignment-update-', dir=root) as temp:
            stage = Path(temp) / 'layer'
            _extract_verified(handout, stage, cancel)
            _write_new(stage / 'manifest.json', _json(manifest))
            os.rename(stage, layer)
        unchanged = {cid: index['states'].get(cid, 'saved') for cid in previous
                     if prior['definition'] == manifest['definition']
                     and cid in old_cases and cid in new_cases and old_cases[cid] == new_cases[cid]
                     and previous[cid] == index['work'].get(cid)}
        new_index = dict(index, schema_version=3, revision=revision,
            manifest_sha256=manifest['manifest_sha256'], cases=manifest['case_ids'],
            work=previous, states=unchanged, returns=index['returns'])
        atomic_write(root / 'index.json', _json(new_index))
    return ReviewerWorkspace(root, user, new_index)
