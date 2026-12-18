"""Private per-candidate evidence. Never copy logs, host paths or user profiles."""
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

from assemble import HERE, LOCK, digest, require, write

FILES = ('build.json', 'compiler.json', 'corresponding-source.json', 'dependencies.json',
         'installed-files.json', 'sbom.cdx.json', 'third-party-licenses.zip',
         'wheel-exclusions.json', 'candidate.json', 'media.json', 'native.json', 'licenses.json')


def metadata(path):
    return {'sha256': digest(path), 'bytes': path.stat().st_size}


def probe(command):
    """Output is used in memory only. Limit records to version tokens and feature switches."""
    try:
        proc = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        if proc.returncode == 0:
            return (proc.stdout + proc.stderr).decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ''


def features(text):
    return sorted(set(re.findall(r'--(?:enable|disable)-[A-Za-z0-9_-]+\b', text)))


def media_record(path):
    """Inspect the staged file, independent of PATH or user-configured encoders."""
    record = dict(name=path.name, **metadata(path))
    with path.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        flags = re.findall(rb'--(?:enable|disable)-[A-Za-z0-9_-]+\b', data)
        record['embedded_flags'] = sorted(set(flag.decode() for flag in flags))
        versions = re.findall(rb'(?:FFmpeg[- ]n?|ffmpeg version n?)(\d+\.\d+(?:\.\d+)?)', data)
        record['version_strings'] = sorted(set(v.decode() for v in versions))
        record['license_strings'] = sorted(set(v.decode() for v in re.findall(
            rb'L?GPL version [23](?:\.1)?(?: or later)?', data)))
    if path.suffix.lower() == '.exe' and os.name == 'nt':
        version = probe([path, '-version'])
        token = re.search(r'ffmpeg version ([A-Za-z0-9._+-]+)', version)
        record['version'] = token[1] if token else None
        config = probe([path, '-hide_banner', '-buildconf'])
        record['buildconf'] = features(config) or features(version)
        record['configuration_sha256'] = hashlib.sha256(config.encode()).hexdigest() if config else None
        record['probe'] = 'observed' if token and record['buildconf'] else 'incomplete'
    else:
        record['probe'] = 'static only'
    return record


def compiler_record(compiler, kind):
    result = dict(engine=kind, path=compiler.name, **metadata(compiler))
    if kind == 'nsis':
        version = probe([compiler, '/VERSION']) if os.name == 'nt' else probe([compiler, '-VERSION'])
        token = re.search(r'\b[vV]?(\d+\.\d+(?:\.\d+)?(?:-\d+)?)', version)
        result.update(version=token[1] if token else None, target='amd64-unicode',
                      compression='solid zlib', interface='Modern UI 2')
        base = compiler.parent
        candidates = ([Path(os.environ['NSISDIR'])] if os.environ.get('NSISDIR') else [])
        candidates += [base, base.parent, base.parent / 'share/nsis']
        names = ('Stubs/zlib-amd64-unicode', 'Stubs/zlib_solid-amd64-unicode', 'Plugins/amd64-unicode/System.dll',
                 'Plugins/amd64-unicode/nsDialogs.dll', 'Include/MUI2.nsh')
        home = next((p for p in candidates if all((p / n).is_file() for n in names)), None)
        result['toolchain_inputs'] = {n: metadata(home / n) for n in names} if home else {}
        result['input_status'] = 'located candidates' if home else 'verify manually'
        if home and home == base.parent / 'share/nsis' and base.parent.name == 'ucrt64':
            from PiriViewResume import NSIS, NSIS_HASH
            result.update(portable_reference=NSIS, portable_reference_sha256=NSIS_HASH)
    elif os.name == 'nt':
        # Use the version banner from the command-line help.
        version = probe([compiler, '/?'])
        token = re.search(r'Inno Setup[^\r\n]*?([0-9]+\.[0-9]+(?:\.[0-9]+)?)', version)
        result['version'] = token[1] if token else None
    return result


def finalize(target, compiler, kind, app, info, evidence):
    """Shared by the normal build and checked NSIS recovery."""
    hashes = json.loads((evidence / 'installed-files.json').read_text('utf-8'))
    native = {n: h for n, h in hashes.items() if n.lower().endswith(('.exe', '.pyd', '.dll'))}
    notices = {n: h for n, h in hashes.items() if n.startswith('Licenses/')}
    write(evidence / 'native.json', native)
    write(evidence / 'licenses.json', notices)
    media = {}
    for name, expected in native.items():
        relative = name.removeprefix('runtime/Lib/site-packages/')
        if not (relative.startswith('imageio_ffmpeg/binaries/') or
                re.fullmatch(r'PySide6/(?:avcodec|avformat|avutil|swresample|swscale)-\d+\.dll', relative)
                or relative == 'PySide6/plugins/multimedia/ffmpegmediaplugin.dll'):
            continue
        path = app / name
        require(path.resolve().is_relative_to(app.resolve()) and digest(path) == expected,
                'Unexpected media input')
        media[name] = media_record(path)
    write(evidence / 'media.json', media)
    write(evidence / 'compiler.json', compiler_record(compiler, kind))
    report = {key: info[key] for key in ('version', 'revision', 'tree', 'documents',
                                         'source_sha256', 'working_tree', 'python_sha256', 'wheel')}
    report.update(installer=dict(name=target.name, **metadata(target)), technology=kind,
                  python_version=LOCK[0]['version'], lock_sha256=digest(HERE / 'windows.lock.json'),
                  payload_manifest=digest(evidence / 'installed-files.json'),
                  recipe_sha256=digest(HERE / ('setup.nsi' if kind == 'nsis' else 'setup.iss')),
                  corresponding_source_manifest=digest(evidence / 'corresponding-source.json'),
                  release_clearance=False)
    write(evidence / 'candidate.json', report)


def retain(kit, evidence):
    """Write an allowlisted ZIP beside Output, independently of the temporary job."""
    report = json.loads((evidence / 'candidate.json').read_text('utf-8'))
    require(re.fullmatch('[a-f0-9]{64}', report['installer']['sha256']), 'Missing Setup hash')
    folder = kit / 'PrivateEvidence'
    folder.mkdir(exist_ok=True)
    require(not folder.is_symlink(), 'Unexpected evidence directory')
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp) / 'records.zip'
        with zipfile.ZipFile(path, 'x', compression=zipfile.ZIP_DEFLATED) as z:
            for name in FILES:
                z.write(evidence / name, name)
        with zipfile.ZipFile(path) as z:
            require(z.testzip() is None, 'Evidence archive check failed')
        destination = folder / 'PiriView_Build_Evidence.zip'
        if destination.exists():
            require(digest(destination) == digest(path),
                    'Preserve the previous PrivateEvidence folder elsewhere before rebuilding')
        else:
            path.rename(destination)
        print('Private build evidence:', destination, flush=True)
