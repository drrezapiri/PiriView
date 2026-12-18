"""Offline working-project transfer; the Batch catalogue remains authoritative."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from uuid import uuid4

from piriview import __version__
from piriview.batch.models import MAX_JSON, Member, decode, encode
from piriview.batch.package_io import (MAX_PACKAGE_MANIFEST, MAX_PACKAGE_FILES,
    MAX_PACKAGE_BYTES, _copy_verified, _inventory, _package_path, _read_json,
    _reject_links, _safe_filename, _safe_relative, _write_new)
from piriview.batch.sources import SOURCE_FOLDER, SOURCE_INDEX
from piriview.batch.storage import BatchStore, check_cancel, mutation_lock, source_bindings
from piriview.core.provenance import Attribution, UserIdentity, attribution_from_dict
from piriview.project.serializer import ProjectSerializer
from piriview.project.sources import hash_file

SUFFIX = '.piribatchproject'
FORMAT = 'PiriView portable Batch project'
CATALOGUE = 'project/project.piribatch'
MANAGED = 'project/managed/'
PRIVACY_NOTICE = ('This portable project copies original medical images and project history. '
                  'It is not anonymized.')
COPY_NOTICE = ('Portable project copies are not synchronized. If both copies are edited '
               'independently, PiriView does not currently merge them.')
_ID = r'[0-9a-f]{32}'
_SHA = r'[0-9a-f]{64}'


@dataclass(frozen=True)
class PortableBatchProject:
    root: Path
    manifest: dict
    catalogue: object


def _json(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       indent=2) + '\n').encode('utf-8')


def _managed_kind(relative):
    """Only files owned by current Batch checkpoint/job/transfer owners."""
    if re.fullmatch(rf'{_ID}/{_ID}\.piriview', relative):
        return 'checkpoint'
    if re.fullmatch(rf'assignments/{_ID}/handout\.json', relative):
        return 'handout_revision'
    if re.fullmatch(rf'statistics/{_ID}/(?:job|{_ID})\.json', relative):
        return 'statistics'
    if (re.fullmatch(rf'inference/{_ID}/job\.json', relative)
            or re.fullmatch(rf'inference/{_ID}/{_ID}/{_ID}/(?:outputs\.json|[0-9]+\.npy)', relative)):
        return 'inference'
    if re.fullmatch(rf'_transfers/{_ID}/(?:source\.piribatch|manifest\.json|import\.json)', relative):
        return 'transfer_evidence'
    return None


def _managed_files(store, cancel=None):
    """Include retained orphan checkpoints; never traverse unrelated trees."""
    root = store.data_root
    _reject_links(root)
    if not root.exists():
        return {}
    result = {}
    for child in root.iterdir():
        check_cancel(cancel)
        if not (re.fullmatch(_ID, child.name) or child.name in
                ('statistics', 'inference', '_transfers', 'assignments')):
            continue
        _reject_links(child)
        if not child.is_dir():
            raise ValueError('Invalid managed Batch directory: ' + child.name)
        for entry in _inventory(child, cancel):
            relative = child.name + '/' + entry
            kind = _managed_kind(relative)
            if kind:
                result[relative] = kind
                if len(result) > MAX_PACKAGE_FILES:
                    raise ValueError('Portable project exceeds the supported file count')
    return result


def _file_record(path, relative, kind, cancel=None):
    _reject_links(path)
    if not path.is_file():
        raise ValueError('Portable project requires regular files: ' + relative)
    size = path.stat().st_size
    if size > MAX_PACKAGE_BYTES:
        raise ValueError('Portable project exceeds the supported size')
    return dict(path=relative, size=size, sha256=hash_file(path, cancel), kind=kind)


def _limits(files):
    if len(files) > MAX_PACKAGE_FILES or sum(f['size'] for f in files) > MAX_PACKAGE_BYTES:
        raise ValueError('Portable project exceeds the supported file count or size')


def _checkpoint_records(catalogue):
    return {f'{c.case_id}/{cp.file_id}.piriview': (c, cp)
            for c in catalogue.cases for cp in c.checkpoints}


def _checkpoint_document(path, relative, records):
    document = ProjectSerializer.load(path)
    if relative in records:
        case, cp = records[relative]
        if source_bindings(document, {b.dataset_id: b.channel_id for b in cp.bindings}) != cp.bindings:
            raise ValueError(f'{case.name}: checkpoint source bindings changed ({cp.file_id})')
    return document


def _publish_folder(staged, destination):
    """Atomic no-replacement publication on the supported Windows/Linux hosts."""
    _reject_links(destination)
    if os.name == 'nt':
        os.rename(staged, destination)  # Windows rename never replaces a directory.
    else:
        import ctypes
        import sys
        if not sys.platform.startswith('linux'):
            raise OSError('Atomic portable folder publication requires Windows or Linux')
        libc = ctypes.CDLL(None, use_errno=True)
        rename = getattr(libc, 'renameat2', None)
        if rename is None:
            raise OSError('This filesystem does not support atomic no-replacement publication')
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        if rename(-100, os.fsencode(staged), -100, os.fsencode(destination), 1):
            number = ctypes.get_errno()
            raise OSError(number, os.strerror(number), str(destination))


def export_project(store, destination, user, cancel=None):
    """Publish exact saved catalogue/history and every required original byte."""
    if not isinstance(user, UserIdentity):
        raise ValueError('Portable export requires an authenticated user')
    store.verify_current(); store.require('admin', user=user)
    destination = Path(destination).expanduser().absolute()
    _reject_links(destination)
    if destination.exists():
        raise FileExistsError('Choose a new portable project folder')
    if not destination.parent.is_dir() or destination.is_relative_to(store.data_root.parent):
        raise ValueError('Choose an existing destination outside the Batch managed folder')
    raw = store.catalogue_bytes()
    catalogue = decode(raw)
    files = [_file_record(store.path, CATALOGUE, 'catalogue', cancel)]
    if files[0]['sha256'] != store.digest:
        raise ValueError('Batch changed before export')
    managed = _managed_files(store, cancel)
    records = _checkpoint_records(catalogue)
    if not set(records) <= set(managed):
        missing = next(iter(set(records) - set(managed)))
        case, cp = records[missing]
        raise ValueError(f'{case.name}: retained checkpoint is missing ({cp.file_id})')
    sources = {}
    total_bytes = files[0]['size']
    locations = {CATALOGUE: store.path}
    for relative, kind in sorted(managed.items()):
        check_cancel(cancel)
        path = _package_path(store.data_root, relative)
        item = _file_record(path, MANAGED + relative, kind, cancel)
        if relative in records and item['sha256'] != records[relative][1].sha256:
            raise ValueError('Retained checkpoint changed: ' + relative)
        files.append(item); locations[item['path']] = path
        total_bytes += item['size']
        if len(files) + len(sources) > MAX_PACKAGE_FILES or total_bytes > MAX_PACKAGE_BYTES:
            raise ValueError('Portable project exceeds the supported file count or size')
        if kind != 'checkpoint':
            continue
        document = _checkpoint_document(path, relative, records)
        resolver = store.resolve_checkpoint_sources(document, path, cancel=cancel)
        if resolver.unresolved():
            case_name = records[relative][0].name if relative in records else relative
            raise ValueError(f'{case_name}: original source missing or changed for retained checkpoint {path.stem}')
        for source in document.sources:
            key = source.sha256, source.size
            if key not in sources:
                target = f'sources/{source.sha256}-{source.size}/{_safe_filename(source.path)}'
                sources[key] = dict(path=target, size=source.size, sha256=source.sha256, kind='original_source')
                locations[target] = Path(resolver.paths[source.key])
                total_bytes += source.size
                if len(files) + len(sources) > MAX_PACKAGE_FILES or total_bytes > MAX_PACKAGE_BYTES:
                    raise ValueError('Portable project exceeds the supported file count or size')
    files.extend(sources.values()); _limits(files)
    manifest = dict(format=FORMAT, schema_version=1, project_id=catalogue.definition.project_id,
        source_catalogue_sha256=files[0]['sha256'], source_owner=asdict(catalogue.definition.owner),
        exported_by=asdict(Attribution.capture(user)), application_version=__version__,
        privacy_notice=PRIVACY_NOTICE, copy_notice=COPY_NOTICE, files=files)
    manifest['manifest_sha256'] = sha256(_json(manifest)).hexdigest()
    manifest_raw = _json(manifest)
    if len(manifest_raw) > MAX_PACKAGE_MANIFEST:
        raise ValueError('Portable project manifest exceeds the 16 MiB limit')
    with tempfile.TemporaryDirectory(prefix='.piribatchproject-', dir=destination.parent) as temporary:
        stage = Path(temporary) / 'package'; stage.mkdir()
        for item in files:
            check_cancel(cancel)
            _copy_verified(locations[item['path']], _package_path(stage, item['path']),
                           item['size'], item['sha256'], cancel)
        _write_new(stage / 'manifest.json', manifest_raw)
        open_portable_project(stage, cancel)
        # Journals can change without a catalogue revision. Recheck every owned file.
        with mutation_lock(store.lock_path):
            if _managed_files(store, cancel) != managed:
                raise ValueError('Managed Batch inventory changed during export; retry')
            for item in files:
                current = _file_record(locations[item['path']], item['path'], item['kind'], cancel)
                if current != item:
                    raise ValueError('Batch state changed during export; retry')
            store.verify_current(); store.require('admin', user=user); check_cancel(cancel)
            _publish_folder(stage, destination)
    return PortableBatchProject(destination, manifest, catalogue)


def open_portable_project(path, cancel=None):
    """Fail closed on unsupported schemas, incomplete evidence or corrupt bytes."""
    root = Path(path).expanduser().absolute()
    _reject_links(root)
    if not root.is_dir():
        raise ValueError('Choose a portable Batch project folder')
    manifest = _read_json(root / 'manifest.json', MAX_PACKAGE_MANIFEST, 'portable Batch project manifest')
    required = {'format', 'schema_version', 'project_id', 'source_catalogue_sha256',
        'source_owner', 'exported_by', 'application_version', 'privacy_notice', 'copy_notice',
        'files', 'manifest_sha256'}
    if (set(manifest) != required or manifest['format'] != FORMAT
            or type(manifest['schema_version']) is not int or manifest['schema_version'] != 1
            or manifest['privacy_notice'] != PRIVACY_NOTICE or manifest['copy_notice'] != COPY_NOTICE
            or type(manifest['application_version']) is not str
            or not 1 <= len(manifest['application_version']) <= 128):
        raise ValueError('Unsupported or malformed portable Batch project manifest')
    checksum = dict(manifest); checksum.pop('manifest_sha256')
    if manifest['manifest_sha256'] != sha256(_json(checksum)).hexdigest():
        raise ValueError('Portable project manifest changed or is corrupt')
    attribution_from_dict(manifest['exported_by'])
    attribution_from_dict(manifest['source_owner'])
    files = manifest['files']
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_PACKAGE_FILES:
        raise ValueError('Invalid portable project file inventory')
    paths, sources, casefolded = {}, {}, set()
    for item in files:
        check_cancel(cancel)
        if (not isinstance(item, dict) or set(item) != {'path', 'size', 'sha256', 'kind'}
                or type(item['size']) is not int or item['size'] < 0
                or not isinstance(item['sha256'], str) or not re.fullmatch(_SHA, item['sha256'])):
            raise ValueError('Invalid portable project file record')
        relative = _safe_relative(item['path']).as_posix()
        kind = ('catalogue' if relative == CATALOGUE else
                _managed_kind(relative[len(MANAGED):]) if relative.startswith(MANAGED) else
                'original_source' if re.fullmatch(rf'sources/{_SHA}-[0-9]+/[^/]+', relative) else None)
        if kind is None or item['kind'] != kind or relative.casefold() in casefolded:
            raise ValueError('Unexpected or duplicate portable project file path')
        paths[relative] = item; casefolded.add(relative.casefold())
        if kind == 'original_source':
            key = item['sha256'], item['size']
            if key in sources or PurePosixPath(relative).parts[1] != f'{key[0]}-{key[1]}':
                raise ValueError('Invalid or duplicate original source identity')
            sources[key] = relative
    _limits(files)
    if CATALOGUE not in paths or _inventory(root, cancel) != set(paths) | {'manifest.json'}:
        raise ValueError('Portable project contains missing or unexpected files')
    for relative, item in paths.items():
        path = _package_path(root, relative)
        if path.stat().st_size != item['size']:
            raise ValueError('Portable project file changed or is corrupt: ' + relative)
        actual = _file_record(path, relative, item['kind'], cancel)
        if actual != item:
            raise ValueError('Portable project file changed or is corrupt: ' + relative)
    catalogue_path = _package_path(root, CATALOGUE)
    if catalogue_path.stat().st_size > MAX_JSON:
        raise ValueError('Portable Batch catalogue exceeds its supported limit')
    catalogue = decode(catalogue_path.read_bytes())
    if (catalogue.definition.project_id != manifest['project_id']
            or asdict(catalogue.definition.owner) != manifest['source_owner']
            or paths[CATALOGUE]['sha256'] != manifest['source_catalogue_sha256']):
        raise ValueError('Portable project catalogue identity changed')
    records = _checkpoint_records(catalogue)
    for relative, (case, cp) in records.items():
        if paths.get(MANAGED + relative, {}).get('sha256') != cp.sha256:
            raise ValueError(f'{case.name}: retained checkpoint missing or changed ({cp.file_id})')
    required_sources = set()
    for relative, item in paths.items():
        if item['kind'] != 'checkpoint':
            continue
        check_cancel(cancel)
        document = _checkpoint_document(_package_path(root, relative), relative[len(MANAGED):], records)
        for source in document.sources:
            key = source.sha256, source.size
            if key not in sources:
                raise ValueError('Original source missing for retained checkpoint: ' + relative)
            required_sources.add(key)
    if required_sources != set(sources):
        raise ValueError('Portable project contains unreferenced original files')
    return PortableBatchProject(root, manifest, catalogue)


def check_copy_access(catalogue, user):
    """A portable copy must never turn a protected project into local admin access."""
    if user.device_local and (catalogue.definition.owner.user_id != user.user_id
            or catalogue.members or catalogue.invitations or catalogue.identity_migrations):
        raise ValueError("This copy requires the original local profile.")
    if not user.device_local:
        from uuid import UUID
        try:
            scoped = UUID(user.user_id).version == 8
        except ValueError:
            scoped = False
        # The independent account client always yields service-scoped UUIDs.
        # A transfer may create a new copy only for a project administrator.
        if scoped and catalogue.definition.owner.user_id != user.user_id and not any(
                m.user.user_id == user.user_id and m.roles == ("administrator",)
                for m in catalogue.members):
            raise ValueError("Only a project administrator may import a protected copy.")


def map_import_team(catalogue, user, user_mapping=None, local_profiles=()):
    """Resolve explicit source IDs against the receiving authentication directory."""
    if not isinstance(user, UserIdentity):
        raise ValueError('Portable import requires an authenticated PiriView account')
    if not isinstance(local_profiles, (tuple, list)) or len(local_profiles) > 1001:
        raise ValueError('Invalid known account directory')
    profiles = {}
    for profile in local_profiles:
        if not isinstance(profile, UserIdentity) or profile.user_id in profiles:
            raise ValueError('Invalid or duplicate known account')
        profiles[profile.user_id] = profile
    if user.user_id in profiles and profiles[user.user_id] != user:
        raise ValueError('Importing account changed; reopen the import dialog')
    profiles[user.user_id] = user
    source = {member.user.user_id: member for member in catalogue.members}
    mapping = {} if user_mapping is None else user_mapping
    if not isinstance(mapping, dict) or not set(mapping) <= set(source):
        raise ValueError('User mapping contains an unknown exported team member')
    members, reviewers = {}, {}
    for source_id, target_id in mapping.items():
        if target_id is None:
            continue
        if not isinstance(target_id, str) or target_id not in profiles:
            raise ValueError('Choose a PiriView account known on this computer for each mapped user')
        member = source[source_id]
        if target_id == user.user_id:
            if member.roles == ('reviewer',):
                raise ValueError('The importing owner is an Administrator; choose another account for a Reviewer')
            reviewers[source_id] = user.user_id
            continue
        target = Member(profiles[target_id], member.roles)
        if target_id in members and members[target_id].roles != target.roles:
            raise ValueError('An account cannot receive both Administrator and Reviewer roles')
        members[target_id] = target
        reviewers[source_id] = target_id
    return tuple(members.values()), reviewers


def import_project(package_path, destination, user, cancel=None, *, user_mapping=None,
                   local_profiles=(), expected_catalogue_sha256=None):
    """Stage both normal Batch paths, localize active ACL, publish catalogue last."""
    if not isinstance(user, UserIdentity):
        raise ValueError('Portable import requires an authenticated PiriView account')
    destination = Path(destination).expanduser().absolute()
    _reject_links(destination)
    sibling = destination.with_name(destination.name + '.cases')
    _reject_links(sibling)
    if destination.suffix.lower() != '.piribatch' or not destination.parent.is_dir():
        raise ValueError('Choose a .piribatch file in an existing local folder')
    if destination.exists() or sibling.exists():
        raise FileExistsError('Choose a new destination; Batch project and managed folder must both be absent')
    package = open_portable_project(package_path, cancel)
    check_copy_access(package.catalogue, user)
    if destination.is_relative_to(package.root):
        raise ValueError('Import outside the portable package folder')
    if (expected_catalogue_sha256 is not None
            and package.manifest['source_catalogue_sha256'] != expected_catalogue_sha256):
        raise ValueError('Portable project changed after user matching; reopen the import dialog')
    members, reviewers = map_import_team(package.catalogue, user, user_mapping, local_profiles)
    from piriview.batch.models import with_allocations
    # Pending recipients belong to the sender's local copy. Merge any explicit
    # many-to-one account mapping into one recipient assignment on the new copy.
    mapped_assignments = {}
    for assignment in package.catalogue.assignments:
        if assignment.recipient_kind != 'account':
            continue
        target = (user.user_id if assignment.recipient_id ==
                  package.catalogue.definition.owner.user_id else reviewers.get(assignment.recipient_id))
        if target is None:
            continue
        previous = mapped_assignments.get(target)
        mapped_assignments[target] = (replace(assignment, recipient_id=target)
            if previous is None else replace(previous,
                case_ids=tuple(dict.fromkeys((*previous.case_ids, *assignment.case_ids))),
                revision=previous.revision + 1))
    catalogue = with_allocations(package.catalogue, tuple(mapped_assignments.values()),
        definition=replace(package.catalogue.definition, owner=Attribution.capture(user)),
        members=members,
        invitations=tuple(item for item in package.catalogue.invitations
                          if item.accepted_by is not None))
    published = False
    reserved = False
    with tempfile.TemporaryDirectory(prefix='.piribatch-import-', dir=destination.parent) as temporary:
        stage_path = Path(temporary) / destination.name
        _write_new(stage_path, encode(catalogue))
        store = BatchStore.open(stage_path, user=user)
        store.data_root.mkdir(parents=True)
        source_files = []
        for item in package.manifest['files']:
            check_cancel(cancel)
            relative = item['path']
            if relative == CATALOGUE:
                continue
            if item['kind'] == 'original_source':
                relative = SOURCE_FOLDER + '/' + relative.removeprefix('sources/')
                source_files.append({k: relative if k == 'path' else item[k] for k in ('path', 'size', 'sha256')})
            else:
                relative = relative[len(MANAGED):]
            _copy_verified(_package_path(package.root, item['path']), _package_path(store.data_root, relative),
                           item['size'], item['sha256'], cancel)
        _write_new(store.data_root / SOURCE_INDEX, _json(dict(format='PiriView managed Batch sources',
            schema_version=1, project_id=catalogue.definition.project_id, files=source_files)))
        evidence = store.data_root / '_transfers' / uuid4().hex
        original = next(item for item in package.manifest['files'] if item['path'] == CATALOGUE)
        _copy_verified(package.root / CATALOGUE, evidence / 'source.piribatch',
                       original['size'], original['sha256'], cancel)
        _write_new(evidence / 'manifest.json', _json(package.manifest))
        _write_new(evidence / 'import.json', _json(dict(format='PiriView Batch project import', schema_version=1,
            project_id=catalogue.definition.project_id, source_catalogue_sha256=original['sha256'],
            source_owner=package.manifest['source_owner'], exported_by=package.manifest['exported_by'],
            imported_by=asdict(Attribution.capture(user)), copy_notice=COPY_NOTICE,
            user_mapping={m.user.user_id: (user_mapping or {}).get(m.user.user_id)
                          for m in package.catalogue.members})))
        # Exercise the normal owner/resolver contract before either public path exists.
        if catalogue.cases:
            _, resolver = store.read_case(catalogue.cases[0].case_id)
            if resolver.resolve():
                raise ValueError('Staged imported sources could not be resolved')
        # Revalidate metadata as well as copied payloads against concurrent edits.
        current = _read_json(package.root / 'manifest.json', MAX_PACKAGE_MANIFEST, 'portable Batch project manifest')
        if current != package.manifest or _inventory(package.root, cancel) != {
                item['path'] for item in package.manifest['files']} | {'manifest.json'}:
            raise ValueError('Portable project changed during import')
        check_cancel(cancel)
        try:
            sibling.mkdir()  # exclusive reservation; never replace another managed tree
            reserved = True
            _publish_folder(store.data_root, sibling / catalogue.definition.project_id)
            check_cancel(cancel)
            # Same-filesystem hard link is an atomic, exclusive catalogue commit point.
            os.link(stage_path, destination)
            published = True
        finally:
            if reserved and not published:
                shutil.rmtree(sibling)
    return BatchStore(destination, catalogue, sha256(encode(catalogue)).hexdigest(), user)
