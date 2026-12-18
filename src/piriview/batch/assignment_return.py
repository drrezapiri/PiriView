"""Compact Ready-only return packages; no source image payload or source Batch writes."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile
from uuid import uuid4

from piriview.batch.assignment_handout import (FORMAT, MAX_MANIFEST, SUFFIX,
    _ID, _SHA, _file, _json, _package_path, _reject_links, _safe_relative, _uuid)
from piriview.batch.package_io import MAX_PACKAGE_BYTES, MAX_PACKAGE_FILES, _write_new
from piriview.batch.storage import check_cancel
from piriview.project.serializer import ProjectSerializer
from piriview.project.sources import hash_file


RETURN_SCHEMA = 2


@dataclass(frozen=True)
class ReturnPackage:
    path: Path
    manifest: dict


def prepare_return(workspace, case_ids, destination, cancel=None):
    """Reserve per-case revisions before no-replacement publication."""
    selected = tuple(case_ids)
    if not selected or len(selected) != len(set(selected)) or not set(selected) <= set(workspace.ready_case_ids()):
        raise ValueError('Select one or more Ready assignment cases only')
    destination = Path(destination).expanduser().absolute()
    if destination.suffix.lower() != SUFFIX or destination.exists() or not destination.parent.is_dir():
        raise ValueError('Choose a new .piriassignment return file in an existing folder')
    _reject_links(destination)
    if destination.is_relative_to(workspace.root):
        raise ValueError('Choose a return destination outside the managed assignment work')
    layer, handout = workspace._layer()
    cases = []
    with tempfile.TemporaryDirectory(prefix='.assignment-return-', dir=destination.parent) as temp:
        stage = Path(temp)
        files = []
        for cid in workspace.case_ids:
            if cid not in selected:
                continue
            check_cancel(cancel)
            _, _, entry = workspace._entry(cid)
            work = workspace.index['work'][cid]
            original = _package_path(workspace.root, work['file'])
            document = ProjectSerializer.load(original)
            if (set(work['mask_ids']) != {m.segmentation_id for m in document.masks}
                    or {s.sha256 for s in document.sources} != {s['sha256'] for s in entry['sources']}):
                raise ValueError('Reviewer case changed; reopen and save before returning')
            relative = f'cases/{cid}.piriview'
            target = _package_path(stage, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            with original.open('rb') as source, target.open('xb') as output:
                while block := source.read(4 * 1024**2):
                    check_cancel(cancel); output.write(block)
                output.flush(); os.fsync(output.fileno())
            if hash_file(original) != hash_file(target):
                raise ValueError('Reviewer work changed while preparing the return')
            files.append(_file(target, relative, 'case', cancel))
            cases.append(dict(case_id=cid, name=entry['name'],
                return_revision=workspace.index['returns'].get(cid, 0) + 1,
                handout_revision=workspace.revision,
                source_checkpoint_id=entry['checkpoint_id'],
                source_checkpoint_sha256=entry['checkpoint_sha256'],
                image_bindings=entry['image_bindings'], sources=entry['sources'],
                baseline_fields=entry['fields'], fields=work['fields'],
                comments=work['comments'], mask_ids=work['mask_ids'],
                provenance={mid: work['provenance'][mid] for mid in work['mask_ids']}))
        if len(files) > MAX_PACKAGE_FILES or sum(f['size'] for f in files) > MAX_PACKAGE_BYTES:
            raise ValueError('Return exceeds package bounds')
        manifest = dict(format=FORMAT, schema_version=RETURN_SCHEMA, mode='return',
            return_id=uuid4().hex, assignment_id=workspace.index['assignment_id'],
            source_project_id=workspace.index['source_project_id'],
            reviewer_id=workspace.user.user_id, reviewer_name=workspace.user.username,
            handout_manifest_sha256=handout['manifest_sha256'], cases=cases,
            files=files, privacy_notice='Contains Reviewer annotations. Not encrypted.')
        manifest['manifest_sha256'] = sha256(_json(manifest)).hexdigest()
        raw = _json(manifest)
        if len(raw) > MAX_MANIFEST:
            raise ValueError('Return manifest exceeds package bounds')
        _write_new(stage / 'manifest.json', raw)
        temporary = stage / 'return.tmp'
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED,
                             compresslevel=3, allowZip64=True) as archive:
            for item in files:
                archive.write(_package_path(stage, item['path']), item['path'])
            archive.write(stage / 'manifest.json', 'manifest.json')
        inspect_return(temporary, cancel)
        check_cancel(cancel)
        # Revision reservation is durable before publishing an externally visible file.
        reservations = dict(workspace.index['returns'])
        for case in cases:
            reservations[case['case_id']] = case['return_revision']
        workspace._write_index(dict(workspace.index, schema_version=3, returns=reservations))
        try:
            os.link(temporary, destination)
        except OSError:
            if destination.exists():
                raise FileExistsError('Return destination already exists')
            raise
    return ReturnPackage(destination, manifest)


def inspect_return(path, cancel=None):
    """Strict bounded inventory and scientific payload verification, read-only."""
    path = Path(path).expanduser().absolute()
    _reject_links(path)
    if path.suffix.lower() not in (SUFFIX, '.tmp') or not path.is_file():
        raise ValueError('Choose a .piriassignment return')
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if not 2 <= len(infos) <= MAX_PACKAGE_FILES + 1:
                raise ValueError('Invalid return member count')
            names, total = set(), 0
            for info in infos:
                name = _safe_relative(info.filename).as_posix()
                folded = name.casefold()
                if (folded in names or info.is_dir() or info.flag_bits & 1
                        or info.file_size < 0 or info.file_size > MAX_PACKAGE_BYTES
                        or info.external_attr >> 16 & 0o170000 == 0o120000):
                    raise ValueError('Unsafe or duplicate return member')
                names.add(folded); total += info.file_size
            if total > MAX_PACKAGE_BYTES or 'manifest.json' not in names:
                raise ValueError('Return exceeds package bounds')
            info = archive.getinfo('manifest.json')
            if info.file_size > MAX_MANIFEST:
                raise ValueError('Return manifest is too large')
            manifest = json.loads(archive.read(info), object_pairs_hook=_unique,
                                  parse_constant=_invalid_constant)
            keys = {'format', 'schema_version', 'mode', 'return_id', 'assignment_id',
                    'source_project_id', 'reviewer_id', 'reviewer_name',
                    'handout_manifest_sha256', 'cases', 'files', 'privacy_notice',
                    'manifest_sha256'}
            if (not isinstance(manifest, dict) or set(manifest) != keys
                    or manifest['format'] != FORMAT or manifest['schema_version'] != RETURN_SCHEMA
                    or manifest['mode'] != 'return'
                    or any(not re.fullmatch(_ID, manifest[k]) for k in
                           ('return_id', 'assignment_id', 'source_project_id'))
                    or any(not re.fullmatch(_SHA, manifest[k]) for k in
                           ('handout_manifest_sha256', 'manifest_sha256'))
                    or manifest['privacy_notice'] != 'Contains Reviewer annotations. Not encrypted.'
                    or not isinstance(manifest['reviewer_name'], str)
                    or len(manifest['reviewer_name']) > 256):
                raise ValueError('Unsupported or invalid return manifest')
            _uuid(manifest['reviewer_id'])
            unsigned = dict(manifest); unsigned.pop('manifest_sha256')
            if sha256(_json(unsigned)).hexdigest() != manifest['manifest_sha256']:
                raise ValueError('Return manifest hash mismatch')
            cases, files = manifest['cases'], manifest['files']
            if (not isinstance(cases, list) or not cases or not isinstance(files, list)
                    or len(cases) != len(files) or len(cases) != len(infos) - 1
                    or len({c.get('case_id') for c in cases if isinstance(c, dict)}) != len(cases)):
                raise ValueError('Invalid return case inventory')
            paths = set()
            for item in files:
                if (not isinstance(item, dict) or set(item) != {'path', 'size', 'sha256', 'kind'}
                        or item['kind'] != 'case' or type(item['size']) is not int or item['size'] < 0
                        or not isinstance(item['sha256'], str) or not re.fullmatch(_SHA, item['sha256'])):
                    raise ValueError('Invalid return file record')
                relative = _safe_relative(item['path']).as_posix()
                if relative in paths or not re.fullmatch(rf'cases/{_ID}\.piriview', relative):
                    raise ValueError('Unexpected return file')
                paths.add(relative)
                member = archive.getinfo(relative)
                if member.file_size != item['size']:
                    raise ValueError('Return file size changed')
                digest = sha256()
                with archive.open(member) as stream:
                    while block := stream.read(4 * 1024**2):
                        check_cancel(cancel); digest.update(block)
                if digest.hexdigest() != item['sha256']:
                    raise ValueError('Return file hash changed')
            if {p.casefold() for p in paths} | {'manifest.json'} != names:
                raise ValueError('Unexpected return payload')
            for case in cases:
                required = {'case_id', 'name', 'return_revision', 'handout_revision',
                    'source_checkpoint_id', 'source_checkpoint_sha256', 'image_bindings',
                    'sources', 'baseline_fields', 'fields', 'comments', 'mask_ids', 'provenance'}
                if (not isinstance(case, dict) or set(case) != required
                        or not re.fullmatch(_ID, case['case_id'])
                        or type(case['return_revision']) is not int or case['return_revision'] < 1
                        or type(case['handout_revision']) is not int or case['handout_revision'] < 1
                        or not re.fullmatch(_ID, case['source_checkpoint_id'])
                        or not re.fullmatch(_SHA, case['source_checkpoint_sha256'])
                        or not isinstance(case['name'], str) or len(case['name']) > 256
                        or any(not isinstance(case[key], list) for key in
                               ('image_bindings', 'sources', 'baseline_fields', 'fields', 'comments', 'mask_ids'))
                        or not isinstance(case['provenance'], dict)
                        or len(case['mask_ids']) != len(set(case['mask_ids']))
                        or set(case['provenance']) != set(case['mask_ids'])
                        or f'cases/{case["case_id"]}.piriview' not in paths):
                    raise ValueError('Invalid returned case evidence')
            return ReturnPackage(path, manifest)
    except (OSError, KeyError, TypeError, AttributeError, UnicodeError,
            json.JSONDecodeError, zipfile.BadZipFile, EOFError) as error:
        raise ValueError(f'Invalid Assignment return: {error}') from error


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate return JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('Invalid return numeric constant: ' + value)
