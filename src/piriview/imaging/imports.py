"""Read-only discovery for one mixed file/folder selection."""
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from piriview.imaging.dicom_loader import discover_dicom_paths
from piriview.imaging.file_loader import FileVolume, load_file, VOLUME_SUFFIXES, RASTER_SUFFIXES
from piriview.imaging.models import DicomSeriesDescriptor
from piriview.imaging.file_models import FileSeriesDescriptor


@dataclass(frozen=True)
class ImportCandidate:
    descriptor: DicomSeriesDescriptor | FileSeriesDescriptor
    file_volume: FileVolume | None = None
    native_labelmap: bool = False

    @property
    def key(self):
        return self.descriptor.dataset_id

    @property
    def name(self):
        return self.descriptor.description or self.descriptor.series_uid

    @property
    def can_review_ct(self):
        return self.file_volume is not None and self.file_volume.can_review_ct

    @property
    def summary(self):
        if self.file_volume is None:
            return (f"DICOM {self.descriptor.modality} · {self.descriptor.image_count} images\n"
                    f"Series UID: {self.descriptor.series_uid}")
        volume = self.file_volume
        text = f"{volume.descriptor.source_format} · shape {volume.shape} · {volume.pixels.dtype}"
        return text + "\n" + volume.descriptor.source_path + "\n" + "\n".join(volume.descriptor.notes)


@dataclass(frozen=True)
class ImportScan:
    candidates: tuple[ImportCandidate, ...]
    issues: tuple[str, ...]
    file_count: int


def _canonical_header(path: Path) -> Path:
    name = path.name.lower()
    for suffix in (".img.gz", ".img"):
        if name.endswith(suffix):
            header = path.with_name(path.name[:-len(suffix)] + (".hdr.gz" if suffix.endswith(".gz") else ".hdr"))
            if header.exists():
                return header
    return path


def dicom_import_identity(descriptor):
    signature = descriptor.study_uid + "|" + "|".join(sorted(i.sop_instance_uid for i in descriptor.instances))
    identity = f"dicom:{descriptor.series_uid}:" + sha256(signature.encode()).hexdigest()[:16]
    return identity


def scan_paths(paths, *, exclude_files=(), cancel=None) -> ImportScan:
    from piriview.core.cancellation import check_cancel
    check_cancel(cancel)
    files, issues = set(), []
    for source in paths:
        path = Path(source).expanduser().resolve()
        if path.is_dir():
            for item in path.rglob("*"):
                check_cancel(cancel)
                if item.is_file():
                    files.add(item.resolve())
        elif path.is_file():
            files.add(path)
        else:
            issues.append(f"{path.name}: file or directory is missing")
    excluded = {str(Path(path).resolve()) for path in exclude_files}
    files = sorted(path for path in {_canonical_header(path) for path in files
                                    if '__MACOSX' not in path.parts and not path.name.startswith('._')}
                   if str(path) not in excluded)
    candidates, dicom_paths = [], []
    for path in files:
        check_cancel(cancel)
        lower = path.name.lower()
        if lower.endswith((*VOLUME_SUFFIXES, *RASTER_SUFFIXES)):
            try:
                volumes = load_file(path, cancel=cancel)
                native_labelmap = False
                if lower.endswith((".nii", ".nii.gz")):
                    from piriview.segmentation.label_metadata import read_label_metadata
                    native_labelmap = read_label_metadata(path).native
                candidates.extend(ImportCandidate(volume.descriptor, volume, native_labelmap and volume.can_segment)
                                  for volume in volumes)
            except Exception as error:
                check_cancel(cancel)
                issues.append(f"{path.name}: {error}")
        elif lower.endswith((".json", ".raw", ".raw.gz", ".bval", ".bvec")):
            # They can be companions, but their exclusion is visible in review.
            issues.append(f"{path.name}: metadata/data companion; not a standalone image")
        else:
            dicom_paths.append(path)
    if dicom_paths:
        discovery = discover_dicom_paths(dicom_paths, cancel=cancel)
        issues.extend(discovery.notices)
        accepted = set()
        for descriptor in discovery.series:
            accepted.update(Path(instance.path) for instance in descriptor.instances)
            # Partial selections are separate immutable catalog entries. Adding
            # more files must not resize a live volume or invalidate its masks.
            identity = dicom_import_identity(descriptor)
            candidates.append(ImportCandidate(replace(descriptor, dataset_id=identity)))
        issues.extend(f"{path.name}: unsupported or not a DICOM image" for path in dicom_paths if path not in accepted)
    check_cancel(cancel)
    return ImportScan(tuple(candidates), tuple(issues), len(files))
