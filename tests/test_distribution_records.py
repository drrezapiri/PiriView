"""Private packaging records, with synthetic files and no compiler or renderer."""
import json
from pathlib import Path
import zipfile

import pytest


@pytest.fixture
def recipe(monkeypatch):
    folder = Path(__file__).resolve().parents[1] / 'packaging/windows'
    monkeypatch.syspath_prepend(str(folder))
    import build_evidence
    import collect_sources
    return build_evidence, collect_sources


def test_media_probe_stores_features_without_paths(tmp_path, recipe):
    evidence, _ = recipe
    path = tmp_path / 'avcodec-61.dll'
    path.write_bytes(b'--prefix=/private/host/hidden --enable-shared --disable-static '
                     b'--extra-cflags=-I/secret FFmpeg-n7.1.5 LGPL version 2.1 or later')
    row = evidence.media_record(path)
    assert row['embedded_flags'] == ['--disable-static', '--enable-shared']
    assert row['version_strings'] == ['7.1.5']
    assert row['license_strings'] == ['LGPL version 2.1 or later']
    assert 'private' not in str(row) and 'secret' not in str(row)


def test_pinned_sources_and_wrong_archive(tmp_path, recipe):
    _, sources = recipe
    rows = sources.references()
    assert {r['version'] for r in rows if r['name'].startswith('FFmpeg')} == {'9.0.2', '7.1.5'}
    assert all(r['archive'].startswith('https://') and len(bytes.fromhex(r['sha256'])) == 32 for r in rows)
    first = rows[0]
    assert sources.acquire(tmp_path, first, False) == 'missing'
    bad = tmp_path / first['archive'].rsplit('/', 1)[-1]
    bad.write_bytes(b'wrong')
    with pytest.raises(ValueError, match='hash mismatch'):
        sources.acquire(tmp_path, first, False)
    assert bad.read_bytes() == b'wrong'


def test_private_records_bound_to_kit_and_setup(tmp_path, recipe, monkeypatch):
    evidence, sources = recipe
    monkeypatch.setattr(evidence, 'probe', lambda command: 'v3.13 - /private/host')
    kit = tmp_path / 'kit'
    output = kit / 'Output'
    output.mkdir(parents=True)
    records = tmp_path / 'records'
    records.mkdir()
    with zipfile.ZipFile(kit / 'source.zip', 'x') as source:
        for name in ('windows.lock.json', 'native-sources.json', 'collect_sources.py'):
            source.writestr('packaging/windows/' + name,
                            (sources.HERE / name).read_bytes().replace(b'\r\n', b'\n'))
    info = dict(version='1.0', revision='a'*40, tree='b'*40, working_tree='clean', documents={},
                python_sha256='0'*64, wheel={}, source_sha256=sources.digest(kit / 'source.zip'))
    sources.write(kit / 'revision.json', dict(info, sha256=info['source_sha256']))
    target = output / 'PiriView-Setup.exe'
    target.write_bytes(b'synthetic installer marker')
    for name in evidence.FILES:
        sources.write(records / name, {})
    sources.write(records / 'corresponding-source.json', sources.references())
    sources.write(records / 'dependencies.json', sources.LOCK)
    (records / 'private.log').write_text('sensitive sentinel')
    evidence.finalize(target, target, 'nsis', tmp_path, info, records)
    evidence.retain(kit, records)
    archive, = (kit / 'PrivateEvidence').iterdir()
    assert archive.name == 'PiriView_Build_Evidence.zip'
    with zipfile.ZipFile(archive) as z:
        assert set(z.namelist()) == set(evidence.FILES)
        assert json.loads(z.read('compiler.json'))['version'] == '3.13'
        assert all(b'sensitive sentinel' not in z.read(n) and b'/private/host' not in z.read(n)
                   for n in z.namelist())
    dest = tmp_path / 'collection'
    assert not sources.collect(dest, False, kit, archive)
    assert (dest / 'application' / (info['source_sha256'] + '.zip')).read_bytes() == (kit / 'source.zip').read_bytes()
    target.write_bytes(b'changed')
    with pytest.raises(ValueError, match='Installer mismatch'):
        sources.collect(dest, False, kit, archive)
