"""Write the reviewed tracked tree as a deterministic, history-free ZIP."""
import argparse
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOP = {'.gitignore', 'CITATION.cff', 'CONTRIBUTING.md', 'COPYRIGHT.md', 'DISCLAIMER.md',
       'FAQ.md', 'LICENSE', 'MANIFEST.in', 'README.md', 'SECURITY.md', 'THIRD_PARTY_NOTICES.md',
       'account.example.json', 'pyproject.toml', 'setup.py'}
FOLDERS = {'.github', 'ci', 'docs', 'licenses', 'packaging', 'requirements', 'scripts',
           'src', 'supabase', 'tests', 'tools'}
EXTENSIONS = {'.py', '.md', '.png', '.txt', '.json', '.ps1', '.tsv', '.toml', '.sql',
              '.in', '.yml', '.ts', '.rc', '.nsi', '.iss', '.c'}
BLOCKED = {'.git', '.env', 'node_modules', 'private', 'privateevidence', 'dist', 'build',
           'out', 'output', '.cache', '__pycache__', 'evidence', 'cache', 'credentials'}
REQUIRED = TOP | {'packaging/windows/Build.ps1', 'packaging/windows/windows.lock.json',
                  'packaging/windows/native-sources.json', 'packaging/windows/collect_sources.py',
                  'licenses/nnUNet-2.8.1.txt', 'licenses/Tutorials.txt', 'docs/catalogue.json',
                  'src/piriview/three_d/communication.py', 'tests/test_three_d_communication.py',
                  'docs/assets/github/piriview-banner.png', 'docs/assets/github/social-preview.png',
                  'docs/README.md', 'docs/INSTALLATION.md', 'docs/QUICK_START.md', 'docs/GALLERY.md',
                  'docs/AI_RESEARCH.md', 'docs/PRIVACY.md', 'docs/RESEARCH.md', 'docs/USER_GUIDE.md',
                  '.github/ISSUE_TEMPLATE/bug_report.md', '.github/ISSUE_TEMPLATE/feature_request.md',
                  '.github/ISSUE_TEMPLATE/documentation.md', '.github/pull_request_template.md',
                  'packaging/windows/WINDOWS.md', 'tools/manual/README.md',
                  'tools/manual/dataset.py', 'tools/manual/kit.py', 'tools/manual/pdf.py'}
# These are short ASCII test markers. A real checkpoint, even at the same path, fails.
FIXTURE = 'tests/fixtures/ai/legacy_l3_duplicate/nnUNet_results/'


def review(name, data):
    path = PurePosixPath(name)
    if (path.is_absolute() or '..' in path.parts or path.as_posix() != name
            or any(p.casefold() in BLOCKED for p in path.parts)
            or re.search(r'[\\:\x00-\x1f]', name)):
        raise ValueError(f'Excluded path in selected tree: {name}')
    if path.suffix == '.pth':
        if (not name.startswith(FIXTURE) or path.name != 'checkpoint_best.pth'
                or not re.fullmatch(rb'fixture-stage-[12](-duplicate)?\n', data)):
            raise ValueError('Unreviewed checkpoint')
        return
    if name not in TOP and (path.parts[0] not in FOLDERS or path.suffix not in EXTENSIONS):
        raise ValueError(f'Unreviewed entry: {name}')
    if path.suffix == '.png':
        presentation = name in ('docs/assets/github/piriview-banner.png', 'docs/assets/github/social-preview.png')
        original = name.startswith(('docs/assets/manual/', 'src/piriview/assets/'))
        if not (original or presentation) or not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('Unreviewed artwork')
    else:
        text = data.decode('utf-8-sig')
        if '\x00' in text or re.search(r'(?i)-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|'
                                       r'gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}|'
                                       r'[A-Z]:[\\/]Users[\\/][^\\/\s]+[\\/]|[/]home/[^/\s]+/', text):
            raise ValueError(f'Review sensitive content in {name}')


def export(repo, revision, expected_tree, destination):
    def git(*args):
        return subprocess.check_output(['git', '-C', repo, *args])
    tree = git('rev-parse', '--verify', '--end-of-options', revision + '^{tree}').decode().strip()
    if tree != expected_tree:
        raise ValueError('Review the exact tree before exporting')
    entries = git('ls-tree', '-r', '-z', tree).split(b'\0')[:-1]
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    seen = set()
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        result = Path(temp) / 'source.zip'
        with zipfile.ZipFile(result, 'x') as out, subprocess.Popen(
                ['git', '-C', repo, 'cat-file', '--batch'], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as blobs:
            for entry in entries:
                header, raw = entry.split(b'\t', 1)
                mode, kind, oid = header.split()
                name = raw.decode('utf-8')
                if mode != b'100644' or kind != b'blob' or name.casefold() in seen:
                    raise ValueError(f'Unexpected mode, duplicate, symlink or submodule: {name}')
                seen.add(name.casefold())
                blobs.stdin.write(oid + b'\n')
                blobs.stdin.flush()
                actual, kind, length = blobs.stdout.readline().split()
                data = blobs.stdout.read(int(length))
                if (actual != oid or kind != b'blob' or blobs.stdout.read(1) != b'\n'
                        or hashlib.sha1(b'blob ' + length + b'\0' + data).hexdigest().encode() != oid):
                    raise ValueError('Blob integrity error')
                review(name, data)
                item = zipfile.ZipInfo(name)
                item.create_system = 3
                item.external_attr = 0o100644 << 16
                # Fixed timestamps, no author, commit comment or compressor-dependent bytes.
                out.writestr(item, data)
            blobs.stdin.close()
            if blobs.wait():
                raise ValueError('Failed to read tracked blobs')
        with zipfile.ZipFile(result) as z:
            if z.testzip() or not REQUIRED.issubset(z.namelist()):
                raise ValueError('Incomplete source export')
        with result.open('rb') as src, destination.open('xb') as dst:
            import shutil
            shutil.copyfileobj(src, dst)
    with destination.open('rb') as stream:
        return len(seen), hashlib.file_digest(stream, 'sha256').hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('revision')
    parser.add_argument('reviewed_tree')
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(*export(ROOT, args.revision, args.reviewed_tree, args.destination))
