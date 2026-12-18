"""Atomic, versioned ZIP/JSON/NPY storage. No pickle or archive extraction."""
import json
import math
import os
from pathlib import Path
import tempfile
import zipfile
import numpy as np
from piriview.project.codec import from_manifest, to_manifest
from piriview.project.migrations import migrate_project_dict
from piriview.segmentation.arrays import chunks, label_dtype

MAX_MANIFEST = 128 * 1024**2
MAX_MASK = 2 * 1024**3
MAX_MASKS = 8 * 1024**3
MAX_COUNT = 4096


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key')
        result[key] = value
    return result


def _constant(value):
    raise ValueError(f'Invalid JSON numeric constant: {value}')


def _storage_dtype(mask):
    if mask.values.dtype.kind not in 'iu':
        raise ValueError('Embedded masks require integer values')
    # Prediction content digests include dtype. Keep their original encoding;
    # never rewrite immutable AI provenance just to obtain smaller storage.
    if mask.prediction_provenance is not None:
        return mask.values.dtype
    values = mask.values
    return label_dtype([int(values.min()), int(values.max()), *(label.value for label in mask.labels)])


def checked_mask_dtypes(masks):
    """Validate the existing count and lossless storage limits before writing."""
    mask_count = len(masks)
    if mask_count > MAX_COUNT:
        raise ValueError(f'Workspace mask count {mask_count} exceeds allowed {MAX_COUNT}')
    dtypes = tuple(_storage_dtype(mask) for mask in masks)
    mask_sizes = tuple(mask.values.size * dtype.itemsize for mask, dtype in zip(masks, dtypes))
    total_mask_size = sum(mask_sizes)
    for index, mask_size in enumerate(mask_sizes):
        if mask_size > MAX_MASK:
            raise ValueError(f'Workspace mask {index} size {mask_size} bytes exceeds allowed {MAX_MASK} bytes')
    if total_mask_size > MAX_MASKS:
        raise ValueError(f'Workspace total mask size {total_mask_size} bytes exceeds allowed {MAX_MASKS} bytes')
    return dtypes


class ProjectSerializer:
    @staticmethod
    def save(project, path):
        destination = Path(path).expanduser().resolve()
        if any(destination == Path(s.path).expanduser().resolve() for s in project.sources):
            raise ValueError('A project cannot overwrite an image source')
        dtypes = checked_mask_dtypes(project.masks)
        manifest = json.dumps(to_manifest(project, mask_dtypes=dtypes), allow_nan=False, ensure_ascii=False).encode('utf-8')
        manifest_size = len(manifest)
        if manifest_size > MAX_MANIFEST:
            raise ValueError(f'Workspace manifest size {manifest_size} bytes exceeds allowed {MAX_MANIFEST} bytes')
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(prefix='.piriview-', suffix='.tmp', dir=destination.parent, delete=False) as handle:
                temporary = Path(handle.name)
                with zipfile.ZipFile(handle, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
                    archive.writestr('manifest.json', manifest)
                    for i, mask in enumerate(project.masks):
                        with archive.open(f'masks/{i}.npy', 'w', force_zip64=True) as member:
                            dtype = dtypes[i]
                            np.lib.format.write_array_header_1_0(member, dict(
                                descr=np.lib.format.dtype_to_descr(dtype), fortran_order=False,
                                shape=mask.values.shape))
                            for block in chunks(mask.values, dtype):
                                member.write(memoryview(block).cast('B'))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        return destination

    @staticmethod
    def load(path):
        source = Path(path).expanduser().resolve()
        if not zipfile.is_zipfile(source):
            if source.stat().st_size <= MAX_MANIFEST:
                try:
                    migrate_project_dict(json.loads(source.read_text(encoding='utf-8')))
                except (UnicodeError, json.JSONDecodeError):
                    pass
            raise ValueError('This is not a PiriView workspace archive (.piriview)')
        try:
            with zipfile.ZipFile(source) as archive:
                names = archive.namelist()
                if len(names) > MAX_COUNT + 1 or len(set(names)) != len(names):
                    raise ValueError('Invalid archive member list')
                if archive.getinfo('manifest.json').file_size > MAX_MANIFEST:
                    raise ValueError('Workspace manifest is too large')
                payload = migrate_project_dict(json.loads(archive.read('manifest.json'),
                    object_pairs_hook=_unique_object, parse_constant=_constant))
                masks = payload['masks']
                if not isinstance(masks, list) or len(masks) > MAX_COUNT:
                    raise ValueError('Invalid embedded mask list')
                expected = {'manifest.json'} | {f'masks/{i}.npy' for i in range(len(masks))}
                if set(names) != expected:
                    raise ValueError('Missing or unexpected archive members')
                total = 0
                arrays = {}
                for name in sorted(expected - {'manifest.json'}):
                    info = archive.getinfo(name)
                    if info.file_size > MAX_MASK + 65536:
                        raise ValueError('Embedded mask exceeds size limit')
                    with archive.open(name) as member:
                        version = np.lib.format.read_magic(member)
                        if version == (1, 0):
                            shape, fortran, dtype = np.lib.format.read_array_header_1_0(member)
                        elif version == (2, 0):
                            shape, fortran, dtype = np.lib.format.read_array_header_2_0(member)
                        else:
                            raise ValueError('Unsupported mask array encoding')
                        size = math.prod(shape) * dtype.itemsize
                        total += size
                        if (len(shape) != 3 or any(v <= 0 for v in shape) or dtype.kind not in 'iu' or fortran
                                or size > MAX_MASK or total > MAX_MASKS or member.tell() + size != info.file_size):
                            raise ValueError('Invalid embedded mask shape, type or size')
                        # Immutable bytes can be adopted directly by LabelMap;
                        # np.load followed by freezing would duplicate the volume.
                        arrays[name] = np.frombuffer(member.read(size), dtype=dtype).reshape(shape)
                return from_manifest(payload, arrays)
        except (KeyError, TypeError, AttributeError, zipfile.BadZipFile, EOFError) as error:
            raise ValueError(f'Invalid workspace archive: {error}') from error
