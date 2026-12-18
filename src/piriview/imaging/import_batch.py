"""Editable, discardable source selection. The live imaging catalog is untouched."""
from dataclasses import replace

from piriview.imaging.dicom_loader import merge_dicom_descriptors
from piriview.imaging.imports import ImportCandidate, ImportScan, dicom_import_identity, scan_paths
from piriview.imaging.models import DicomSeriesDescriptor


class ImportBatch:
    def __init__(self, scan: ImportScan | None = None):
        self._candidates = {}
        self._file_members = {}
        self._issues = ()
        if scan is not None:
            self.extend(scan)

    def source_paths(self):
        paths = set()
        for item in self._candidates.values():
            if item.file_volume is not None:
                paths.add(item.descriptor.source_path)
            else:
                paths.update(instance.path for instance in item.descriptor.instances)
        return tuple(sorted(paths))

    def snapshot(self):
        return ImportScan(tuple(self._candidates.values()), self._issues, len(self.source_paths()))

    def discover_additions(self, paths, *, cancel=None):
        identities = set(self._candidates)
        incomplete = {path for path, members in self._file_members.items() if not members.issubset(identities)}
        # Reassess the combined selection on the discovery worker.
        dicom_paths = {i.path for c in self._candidates.values()
                       if isinstance(c.descriptor, DicomSeriesDescriptor)
                       for i in c.descriptor.instances}
        return scan_paths([*paths, *dicom_paths],
            exclude_files=set(self.source_paths()) - incomplete - dicom_paths, cancel=cancel)

    def extend(self, scan):
        remapped = {}
        updated = dict(self._candidates)
        file_members = {}
        for item in scan.candidates:
            if item.file_volume is not None:
                file_members.setdefault(item.descriptor.source_path, set()).add(item.key)
            elif isinstance(item.descriptor, DicomSeriesDescriptor):
                for instance in item.descriptor.instances:
                    file_members.setdefault(instance.path, set()).add(item.key)
            if item.key in updated:
                continue
            descriptor = item.descriptor
            if isinstance(descriptor, DicomSeriesDescriptor):
                previous = next((old for old in updated.values() if isinstance(old.descriptor, DicomSeriesDescriptor)
                    and (old.descriptor.study_uid, old.descriptor.series_uid) == (descriptor.study_uid, descriptor.series_uid)), None)
                if previous is not None:
                    merged = merge_dicom_descriptors(previous.descriptor, descriptor)
                    item = ImportCandidate(replace(merged, dataset_id=dicom_import_identity(merged)))
                    remapped[previous.key] = item.key
                    updated = {item.key if key == previous.key else key: item if key == previous.key else old
                               for key, old in updated.items()}
                    continue
            updated[item.key] = item
        self._candidates = updated
        self._file_members.update(file_members)
        self._issues = tuple(dict.fromkeys((*self._issues, *scan.issues)))
        return remapped

    def remove(self, identities):
        for identity in identities:
            self._candidates.pop(identity, None)

    def clear(self):
        self._candidates.clear()
        self._file_members.clear()
        self._issues = ()
