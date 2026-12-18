"""Machine-local, content-verified resolution for imported Batch originals."""
from pathlib import PurePosixPath
import re

from piriview.batch.package_io import MAX_PACKAGE_MANIFEST, MAX_PACKAGE_FILES, _read_json, _package_path
from piriview.project.sources import SourceResolver

SOURCE_INDEX = 'source_locations.json'
SOURCE_FOLDER = '_portable_sources'


def source_locations(store):
    path = store.data_root / SOURCE_INDEX
    if not path.exists() and not path.is_symlink():
        return {}
    record = _read_json(path, MAX_PACKAGE_MANIFEST, 'managed source index')
    if (set(record) != {'format', 'schema_version', 'project_id', 'files'}
            or record['format'] != 'PiriView managed Batch sources'
            or type(record['schema_version']) is not int or record['schema_version'] != 1
            or record['project_id'] != store.catalogue.definition.project_id
            or not isinstance(record['files'], list) or len(record['files']) > MAX_PACKAGE_FILES):
        raise ValueError('Invalid managed Batch source index')
    result = {}
    for item in record['files']:
        if (not isinstance(item, dict) or set(item) != {'path', 'size', 'sha256'}
                or type(item['size']) is not int or item['size'] < 0
                or not isinstance(item['sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', item['sha256'])
                or not isinstance(item['path'], str)
                or PurePosixPath(item['path']).parts[:1] != (SOURCE_FOLDER,)):
            raise ValueError('Invalid managed Batch source location')
        key = item['sha256'], item['size']
        if key in result:
            raise ValueError('Duplicate managed Batch source identity')
        result[key] = _package_path(store.data_root, item['path'])
    return result


def resolve_checkpoint_sources(store, document, checkpoint_path, *, cancel=None):
    """Keep the existing resolver contract and normal paths first."""
    resolver = SourceResolver(document.sources, checkpoint_path, cancel=cancel)
    unresolved = resolver.resolve()
    if unresolved:
        locations = source_locations(store)
        for source in unresolved:
            candidate = locations.get((source.sha256, source.size))
            if candidate is not None and SourceResolver.matches(source, candidate, cancel):
                resolver.locate(source.key, candidate)
    return resolver
