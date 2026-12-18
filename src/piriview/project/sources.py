"""Resolve moved originals using byte identity, never names or geometry alone."""
import hashlib
from pathlib import Path, PureWindowsPath
from piriview.project.model import SourceReference


def hash_file(path, cancel=None):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for block in iter(lambda: handle.read(4 * 1024**2), b''):
            if cancel is not None and cancel.is_set():
                raise ValueError('Source verification cancelled')
            digest.update(block)
    return digest.hexdigest()


def source_name(path):
    return PureWindowsPath(path).name if '\\' in path else Path(path).name


class SourceResolver:
    def __init__(self, sources, project_path, *, cancel=None):
        self.sources = tuple(sources)
        self.base = Path(project_path).expanduser().resolve().parent
        self.paths = {}
        self.errors = {}
        self.cancel = cancel

    @staticmethod
    def matches(source, path, cancel=None):
        try:
            candidate = Path(path)
            return candidate.is_file() and candidate.stat().st_size == source.size and hash_file(candidate, cancel) == source.sha256
        except OSError:
            return False

    def resolve(self):
        for source in self.sources:
            candidates = []
            if source.key in self.paths:
                candidates.append(self.paths[source.key])
            if source.relative_path is not None:
                candidates.append(self.base / source.relative_path)
            candidates.append(Path(source.path))
            match = next((path for path in dict.fromkeys(candidates) if self.matches(source, path, self.cancel)), None)
            if match is None:
                self.paths.pop(source.key, None)
                self.errors[source.key] = 'Missing or contents changed'
            else:
                self.paths[source.key] = str(Path(match).resolve())
                self.errors.pop(source.key, None)
        return self.unresolved()

    def unresolved(self):
        return tuple(source for source in self.sources if source.key not in self.paths)

    def locate(self, key, path):
        source = next(item for item in self.sources if item.key == key)
        if not self.matches(source, path, self.cancel):
            raise ValueError('This file does not match the saved image identity (size and SHA-256).')
        self.paths[key] = str(Path(path).resolve())
        self.errors.pop(key, None)

    def search_folder(self, folder):
        wanted = {}
        for source in self.unresolved():
            wanted.setdefault((source_name(source.path).casefold(), source.size), []).append(source)
        for candidate in Path(folder).rglob('*'):
            try:
                matches = wanted.get((candidate.name.casefold(), candidate.stat().st_size), ()) if candidate.is_file() else ()
                if matches:
                    digest = hash_file(candidate, self.cancel)
                    for source in matches:
                        if digest == source.sha256:
                            self.paths[source.key] = str(candidate.resolve())
                            self.errors.pop(source.key, None)
            except OSError:
                continue
        return self.unresolved()
