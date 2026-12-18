"""Patient-independent, validated ordered recipes and atomic application library."""
from dataclasses import dataclass, asdict
import json
import math
import os
from pathlib import Path
import tempfile
from .postprocessing import OPERATIONS


@dataclass(frozen=True)
class PackageStep:
    operation: str
    scope: str = 'volume'
    orientation: str = 'axial'
    radius_mm: float = 1.
    size_limit: float = 0.

    def __post_init__(self):
        if not isinstance(self.operation,str) or self.operation not in OPERATIONS or self.scope not in ('slice','slices','volume','all_planes'):
            raise ValueError('Unsupported package operation or extent')
        if self.scope == 'all_planes' and self.operation != 'fill_holes':
            raise ValueError('All 3 planes supports Fill Holes only')
        if self.orientation not in ('axial','coronal','sagittal'):
            raise ValueError('Choose a native orientation')
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in (self.radius_mm,self.size_limit)):
            raise ValueError('Parameters must be finite numbers')
        if not 0 < self.radius_mm <= 100 or not 0 <= self.size_limit <= 1e9:
            raise ValueError('Use radius/sigma above 0 up to 100 mm and a nonnegative size limit')
        if self.operation == 'remove_small' and self.size_limit <= 0:
            raise ValueError('Remove Small Islands requires a positive size limit')


@dataclass(frozen=True)
class ProcessingPackage:
    package_id: str
    name: str
    steps: tuple[PackageStep, ...]

    def __post_init__(self):
        if not isinstance(self.package_id,str) or not 1 <= len(self.package_id) <= 128:
            raise ValueError('Invalid package identity')
        if not isinstance(self.name,str) or not self.name.strip() or len(self.name) > 200:
            raise ValueError('Enter a package name (up to 200 characters)')
        if not isinstance(self.steps,tuple) or not 1 <= len(self.steps) <= 100:
            raise ValueError('A package needs 1–100 ordered steps')
        for step in self.steps:
            if not isinstance(step,PackageStep):raise ValueError('Invalid package step')
            PackageStep(**asdict(step))

    def record(self):
        return asdict(self)

    @classmethod
    def from_record(cls, record):
        if not isinstance(record,dict) or set(record) != {'package_id','name','steps'}:
            raise ValueError('Invalid package record')
        try:return cls(record['package_id'],record['name'],tuple(PackageStep(**s) for s in record['steps']))
        except (TypeError,KeyError) as error:raise ValueError('Invalid package definition') from error


class PackageLibrary:
    """Preferences-style fsync/replace; reject unreadable data and stale editors."""
    def __init__(self,path):self.path=Path(path)

    def load(self):
        try:
            if self.path.stat().st_size > 4*1024**2:raise ValueError('Package library exceeds 4 MiB')
            data=json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:return ()
        if (not isinstance(data,dict) or set(data) != {'schema_version','packages'}
                or type(data['schema_version']) is not int or data['schema_version'] != 1
                or not isinstance(data['packages'],list)):
            raise ValueError('Unsupported or invalid package library; preserve the file for recovery')
        packages=tuple(ProcessingPackage.from_record(p) for p in data['packages'])
        if len({p.package_id for p in packages}) != len(packages):raise ValueError('Duplicate package identity')
        return packages

    def save(self,package,*,expected=None):
        package=ProcessingPackage.from_record(package.record())
        self._write(package.package_id,package,expected)

    def delete(self,package_id,*,expected):
        """Delete only the reviewed definition; never touch execution provenance."""
        if not isinstance(expected,ProcessingPackage) or expected.package_id!=package_id:
            raise ValueError('Select a saved package to delete')
        self._write(package_id,None,expected)

    def _write(self,package_id,package,expected):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        lock=self.path.with_suffix(self.path.suffix+'.lock')
        try:fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError:raise ValueError('Package library is locked by another editor; retry or recover its lock file after a crash') from None
        temporary=None
        try:
            os.close(fd)
            packages=self.load()  # Never silently overwrite corrupted/unsupported data.
            old=next((p for p in packages if p.package_id==package_id),None)
            if old != expected:raise ValueError('Package changed or was deleted in another editor; reload it before saving or deleting')
            updated=tuple(package if p.package_id==package_id else p for p in packages
                          if p.package_id!=package_id or package is not None)
            if old is None and package is not None:updated+= (package,)
            text=json.dumps(dict(schema_version=1,packages=[p.record() for p in updated]),indent=2,allow_nan=False)+'\n'
            if len(text.encode()) > 4*1024**2:raise ValueError('Package library exceeds 4 MiB')
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.path.parent,
                    prefix=self.path.name+'.',suffix='.tmp',delete=False) as stream:
                temporary=Path(stream.name);stream.write(text);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,self.path)
        finally:
            if temporary is not None:temporary.unlink(missing_ok=True)
            lock.unlink(missing_ok=True)
