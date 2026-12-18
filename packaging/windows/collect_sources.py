"""Collect pinned upstream archives for private review. Never certify a release."""
import argparse
import concurrent.futures
from http.client import HTTPException
import json
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlsplit
from urllib.request import urlopen
import zipfile

from assemble import HERE, LOCK, digest, require, write


def references():
    """The bindings share one source archive. Keep independent component records."""
    packages = [row for row in LOCK if row['scope'] == 'runtime']
    native = json.loads((HERE / 'native-sources.json').read_text('utf-8'))
    return [dict(name=r['name'], version=r['version'], archive=r['source'],
                 sha256=r['source_sha256'], binary_input=r.get('sha256'),
                 status='Reference source only. Match supplier build, patches and bundled code.')
            for r in packages + native]


def acquire(folder, entry, online):
    url, expected = entry['archive'], entry['sha256']
    parts = urlsplit(url)
    require(parts.scheme == 'https' and parts.hostname and not parts.username and
            not parts.query and not parts.fragment and re.fullmatch('[a-f0-9]{64}', expected),
            'Missing trusted source pin')
    name = parts.path.rsplit('/', 1)[-1]
    require(re.fullmatch(r'[a-zA-Z0-9_.+-]+[.](?:zip|tar[.](?:gz|bz2|xz))', name),
            'Unexpected archive name')
    target = folder / name
    require(not target.is_symlink(), 'Refusing source cache symlink')
    if not target.exists() and online:
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            path = Path(temp) / name
            with urlopen(url, timeout=100) as response, path.open('xb') as output:
                require(urlsplit(response.geturl()).scheme == 'https', 'Insecure redirection')
                shutil.copyfileobj(response, output, length=1024**2)
            require(digest(path) == expected, 'Source download hash mismatch')
            # Do not replace a concurrently supplied file.
            with path.open('rb') as src, target.open('xb') as dst:
                shutil.copyfileobj(src, dst, length=1024**2)
    if not target.exists():
        return 'missing'
    require(target.is_file() and digest(target) == expected, 'Source cache hash mismatch')
    return 'verified archive'


def collect(folder, online=False, kit=None, evidence=None):
    rows = references()
    folder.mkdir(parents=True, exist_ok=True)
    require(not folder.is_symlink(), 'Refusing linked destination')
    upstream = folder / 'upstream'
    upstream.mkdir(exist_ok=True)
    require(not upstream.is_symlink(), 'Refusing linked cache')
    index = dict(archives=rows, release_clearance=False, candidate=None)
    if kit is not None:
        ref = json.loads((kit / 'revision.json').read_text('utf-8'))
        source = kit / 'source.zip'
        require(digest(source) == ref['sha256'], 'Source archive mismatch')
        with zipfile.ZipFile(source) as z:
            for name in ('windows.lock.json', 'native-sources.json', 'collect_sources.py'):
                require(z.read('packaging/windows/' + name) == (HERE / name).read_bytes().replace(b'\r\n', b'\n'),
                        'Run the source collector from the matching revision')
        with zipfile.ZipFile(evidence) as z:
            report = json.loads(z.read('candidate.json'))
            require(json.loads(z.read('dependencies.json')) == LOCK, 'Dependency lock mismatch')
            require(json.loads(z.read('corresponding-source.json'))[:len(rows)] == rows,
                    'Source records differ from the build')
            require(all(ref[k] == report[k] for k in ('revision', 'tree', 'version', 'documents'))
                    and report['source_sha256'] == ref['sha256'], 'Build and kit differ')
        setup = kit / 'Output/PiriView-Setup.exe'
        require(digest(setup) == report['installer']['sha256'] and
                setup.stat().st_size == report['installer']['bytes'], 'Installer mismatch')
        own = folder / 'application'
        own.mkdir(exist_ok=True)
        require(not own.is_symlink(), 'Refusing linked destination')
        target = own / (ref['sha256'] + '.zip')
        require(not target.is_symlink(), 'Refusing linked archive')
        if not target.exists():
            with source.open('rb') as src, target.open('xb') as dst:
                shutil.copyfileobj(src, dst)
        require(digest(target) == ref['sha256'], 'Local source copy mismatch')
        index['candidate'] = dict(revision=ref['revision'], tree=ref['tree'],
                                  source_sha256=ref['sha256'], installer_sha256=report['installer']['sha256'],
                                  evidence_sha256=digest(evidence))
    unique = {}
    for row in rows:
        name = row['archive'].rsplit('/', 1)[-1]
        previous = unique.setdefault(name, row)
        require(previous['sha256'] == row['sha256'], 'Source name collision')

    def attempt(item):
        try:
            return acquire(upstream, item, online)
        except (OSError, ValueError, HTTPException) as error:
            return 'failed verification or transfer (' + type(error).__name__ + ')'

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = dict(zip(unique, pool.map(attempt, unique.values())))
    index['archive_results'] = results
    require(not (folder / 'collection.json').is_symlink(), 'Refusing linked index')
    write(folder / 'collection.json', index)
    missing = [k for k, v in results.items() if v != 'verified archive']
    print(len(results) - len(missing), 'of', len(results), 'archives verified. Supplier review required.')
    for name in missing:
        print(name, results[name])
    return not missing


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--download', action='store_true', help='Fetch missing archives from locked sources')
    parser.add_argument('--kit', type=Path)
    parser.add_argument('--evidence', type=Path)
    args = parser.parse_args()
    if bool(args.kit) != bool(args.evidence):
        parser.error('Supply both --kit and --evidence to bind archives to Setup')
    raise SystemExit(0 if collect(args.folder, args.download, args.kit, args.evidence) else 1)
