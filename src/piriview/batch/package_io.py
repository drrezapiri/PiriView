"""Shared bounded file operations for Batch portable artifacts."""
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata

from piriview.batch.storage import check_cancel
from piriview.project.sources import source_name

MAX_PACKAGE_MANIFEST = 16 * 1024**2
MAX_PACKAGE_FILES = 100000
MAX_PACKAGE_BYTES = 4 * 1024**4


def _reject_links(path):
    """Reject POSIX links and Windows reparse points, including junctions."""
    path = Path(path).absolute()
    for part in (path, *path.parents):
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('Portable paths cannot contain symbolic links or junctions')


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError(f'Invalid JSON numeric constant: {value}')


def _read_json(path, maximum, label):
    try:
        path = Path(path)
        _reject_links(path)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
            raise ValueError(f'Invalid or oversized {label}')
        value = json.loads(path.read_bytes(), object_pairs_hook=_unique_object,
                           parse_constant=_invalid_constant)
        if not isinstance(value, dict):
            raise ValueError(f'{label.capitalize()} must contain a JSON object')
        return value
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f'Cannot read {label}: {error}') from error


def _safe_relative(value):
    if (not isinstance(value, str) or not value or len(value) > 4096
            or '\\' in value or '\x00' in value
            or unicodedata.normalize('NFC', value) != value):
        raise ValueError('Dataset package contains an unsafe path')
    relative = PurePosixPath(value)
    if (not relative.parts or relative.is_absolute() or relative.as_posix() != value
            or any(part in ('', '.', '..') or ':' in part or part.endswith((' ', '.'))
                   or any(ord(c) < 32 or c in '<>"|?*' for c in part)
                   or part.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL',
                       *(f'COM{i}' for i in range(1, 10)), *(f'LPT{i}' for i in range(1, 10))}
                   for part in relative.parts)):
        raise ValueError('Dataset package contains an unsafe path')
    return relative


def _package_path(root, relative):
    relative = _safe_relative(relative)
    candidate = root.joinpath(*relative.parts)
    _reject_links(candidate)
    resolved_root, resolved = root.resolve(), candidate.resolve()
    if not resolved.is_relative_to(resolved_root):
        raise ValueError('Dataset package path escapes its selected folder')
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError('Dataset packages cannot contain symbolic links')
    return candidate


def _safe_filename(value):
    name = re.sub(r'[^A-Za-z0-9._-]+', '_', source_name(value)).strip('._')
    return (name[:120].rstrip('._') or 'source.bin')


def _copy_verified(source, destination, expected_size, expected_sha256, cancel):
    source = Path(source)
    _reject_links(source)
    _reject_links(destination)
    before = source.stat()
    if not source.is_file() or before.st_size != expected_size:
        raise ValueError('A dataset source changed before it could be copied')
    destination.parent.mkdir(parents=True, exist_ok=True)
    digest, copied = sha256(), 0
    with source.open('rb') as incoming, destination.open('xb') as outgoing:
        while True:
            check_cancel(cancel)
            block = incoming.read(4 * 1024**2)
            if not block:
                break
            if copied + len(block) > expected_size:
                raise ValueError('A portable source grew while it was being copied')
            outgoing.write(block)
            digest.update(block)
            copied += len(block)
        outgoing.flush()
        os.fsync(outgoing.fileno())
    after = source.stat()
    if (copied != expected_size or digest.hexdigest() != expected_sha256
            or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
        raise ValueError('A dataset source changed while it was being copied')


def _write_new(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def _inventory(root, cancel=None):
    _reject_links(root)
    result = set()
    directory_count = 0
    def fail(error):
        raise error
    for current, directories, filenames in os.walk(root, onerror=fail):
        check_cancel(cancel)
        base = Path(current)
        directory_count += len(directories)
        if directory_count > MAX_PACKAGE_FILES:
            raise ValueError('Portable package exceeds the supported directory count')
        for name in directories:
            _reject_links(base / name)
        for filename in filenames:
            path = base / filename
            _reject_links(path)
            if path.is_symlink() or not path.is_file():
                raise ValueError('Dataset packages must contain regular files only')
            result.add(path.relative_to(root).as_posix())
            if len(result) > MAX_PACKAGE_FILES + 1:
                raise ValueError('Portable dataset exceeds the supported file count')
    return result
