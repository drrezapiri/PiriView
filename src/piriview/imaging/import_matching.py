"""Conservative import suggestions, not registration or patient identification."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

from piriview.imaging.dicom_loader import dicom_import_grid
from piriview.imaging.file_loader import file_geometry
from piriview.imaging.models import DicomSeriesDescriptor
from piriview.imaging.geometry import VolumeGeometry


@dataclass(frozen=True)
class SourceReferences:
    paths: tuple[str, ...] = ()
    series_uids: tuple[str, ...] = ()
    declared: bool = False
    error: str = ""


@dataclass(frozen=True)
class ImportGrid:
    shape: tuple[int, int, int]
    mpr_geometry: VolumeGeometry | None


def file_stem(path):
    name = Path(path).name
    if name.lower().endswith(".gz"):
        name = name[:-3]
    return Path(name).stem


def case_identifier(name):
    """Exact residual filename tokens; never fuzzy-match different case numbers."""
    generic = {"ct", "pet", "pt", "mr", "mri", "image", "images", "img", "volume",
               "mask", "masks", "seg", "segmentation", "segmentations", "label", "labels",
               "multiclass", "multilabel", "binary", "reference", "ref"}
    tokens = re.findall(r"[a-z0-9]+", file_stem(name).casefold())
    return tuple(token for token in tokens if token not in generic)


def source_references(path):
    """Optional local sidecars; references are matched, never opened or fetched.

    Supported keys: SourceImage (path), Sources (path/list), and
    SourceSeriesInstanceUID (UID/list). Both path and UID constraints must agree
    when both are supplied. A declared unavailable reference disables guessing.
    """
    source = Path(path)
    paths, uids, declared = [], [], False
    for sidecar in (source.with_name(file_stem(path) + ".json"), source.with_name(file_stem(path) + "_labels.json")):
        if not sidecar.is_file():
            continue
        try:
            if sidecar.stat().st_size > 1024 * 1024:
                raise ValueError("Sidecar too large for reference suggestions")
            payload = json.loads(sidecar.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Sidecar must be an object")
            for key in ("SourceImage", "Sources", "SourceSeriesInstanceUID"):
                if key not in payload:
                    continue
                declared = True
                values = payload[key]
                if isinstance(values, str):
                    values = [values]
                if not isinstance(values, list) or not values or any(not isinstance(v, str) or not v.strip() for v in values):
                    raise ValueError("Invalid source reference")
                if key == "SourceSeriesInstanceUID":
                    uids.extend(v.strip() for v in values)
                else:
                    for value in values:
                        if "://" in value or value.startswith("bids:"):
                            raise ValueError("Source URI needs manual reference selection")
                        paths.append(os.path.normcase(str((source.parent / value).resolve())))
        except (ValueError, RecursionError, OSError) as error:
            return SourceReferences(declared=True, error=str(error))
    return SourceReferences(tuple(dict.fromkeys(paths)), tuple(dict.fromkeys(uids)), declared)


def reference_evidence(mask, target, references):
    descriptor = target.descriptor
    if references.declared:
        if references.error:
            return ""
        path = getattr(descriptor, "source_path", "")
        path_matches = not references.paths or path and os.path.normcase(str(Path(path).resolve())) in references.paths
        uid_matches = not references.series_uids or descriptor.series_uid in references.series_uids
        return "source reference" if path_matches and uid_matches else ""
    target_name = descriptor.description if isinstance(descriptor, DicomSeriesDescriptor) else descriptor.source_path
    mask_key = case_identifier(mask.descriptor.source_path)
    return "filename identifier" if mask_key and mask_key == case_identifier(target_name) else ""


class ImportMatcher:
    """Small draft cache; DICOM checks read metadata only, without a live cache."""
    def __init__(self):
        self._grids = {}
        self._references = {}

    def retain(self, identities):
        self._grids = {key: value for key, value in self._grids.items() if key in identities}
        self._references = {key: value for key, value in self._references.items() if key in identities}

    def references(self, mask):
        if mask.key not in self._references:
            self._references[mask.key] = source_references(mask.descriptor.source_path)
        return self._references[mask.key]

    def grid(self, target):
        if target.key not in self._grids:
            try:
                if target.file_volume is not None:
                    _, geometry = file_geometry(target.file_volume)
                    result = ImportGrid(target.file_volume.shape, geometry)
                else:
                    shape, geometry = dicom_import_grid(target.descriptor)
                    result = ImportGrid(shape, geometry)
            except (ValueError, OSError, AttributeError, TypeError):
                result = ImportGrid((0, 0, 0), None)
            self._grids[target.key] = result
        return self._grids[target.key]
