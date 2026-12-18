"""Paired native-grid NIfTI export. No display mapping or source metadata copying."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import numpy as np

from piriview.segmentation.exporting import _export_content, _write_nifti
from piriview.segmentation.models import LabelMap


@dataclass(frozen=True)
class TrainingPair:
    image: np.ndarray
    affine: np.ndarray
    mask: LabelMap
    label_value: int | None = None


def validate_case_id(case_id):
    if not isinstance(case_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", case_id):
        raise ValueError("Case ID must be 1–64 letters, digits, underscores or hyphens; start with a letter or digit")
    if case_id.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        raise ValueError("Choose a case ID that is not a reserved Windows filename")
    return case_id


def _write_scalar(path, values, lps_affine):
    import nibabel as nib
    # New header: no source description, IDs, paths, dates or extensions.
    values = np.asarray(values)
    if values.dtype.kind not in "iuf" or values.dtype.itemsize > 8:
        raise ValueError("Training export requires real scalar source values")
    affine = np.diag([-1., -1., 1., 1.]) @ lps_affine
    image = nib.Nifti1Image(values.transpose(2, 1, 0), affine, dtype=values.dtype)
    image.set_qform(affine, code=0)
    image.set_sform(affine, code=1)
    image.header.set_xyzt_units("mm")
    image.header["descrip"] = b"PiriView original scalar values"
    nib.save(image, str(path))


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_pair(image_path, mask_path, pair, values):
    import nibabel as nib
    image = mask = None
    try:
        image = nib.load(image_path, keep_file_open=True)
        mask = nib.load(mask_path, keep_file_open=True)
        if image.shape != mask.shape or not np.array_equal(image.affine, mask.affine):
            raise ValueError("Written training pair failed its geometry check")
        for z in range(pair.image.shape[0]):
            if not np.array_equal(np.asarray(image.dataobj[:, :, z]).T, pair.image[z], equal_nan=True):
                raise ValueError("Written training image did not preserve source values")
            if not np.array_equal(np.asarray(mask.dataobj[:, :, z]).T, values[z]):
                raise ValueError("Written training mask did not preserve labels")
        return list(image.shape), image.affine.tolist()
    finally:
        # Release compressed-file handles before directory cleanup/rename on Windows.
        del image, mask


def export_training_pair(pair, parent, case_id, *, include_label_names=False):
    """Publish a complete new case directory; never overwrite an existing case.

    Generic label names are the privacy default. Names are an explicit opt-in.
    Original voxel values and spatial coordinates are intentionally preserved.
    """
    if not isinstance(pair, TrainingPair):
        raise TypeError("Expected a reviewed training pair")
    validate_case_id(case_id)
    parent = Path(parent).expanduser().resolve()
    if not parent.is_dir():
        raise FileNotFoundError("Choose an existing output folder")
    target = parent / case_id
    if target.exists() or target.is_symlink():
        raise FileExistsError("This case already exists; choose a new case ID")
    if (pair.image.ndim != 3 or pair.image.shape != pair.mask.values.shape or
            pair.affine.shape != (4, 4) or not np.isfinite(pair.affine).all() or
            abs(np.linalg.det(pair.affine[:3, :3])) < 1e-12 or
            not np.allclose(pair.affine, pair.mask.affine, rtol=0, atol=1e-4)):
        raise ValueError("Training image and mask must share the same original voxel grid")
    values, labels, binary = _export_content(pair.mask, pair.label_value)
    image_name, mask_name = f"{case_id}_image.nii.gz", f"{case_id}_seg.nii.gz"
    labels_name = f"{case_id}_seg_labels.json"  # existing PiriView sidecar convention
    manifest_name = f"{case_id}_manifest.json"
    metadata = {
        "format": "PiriView training labels", "schema_version": 1,
        "mode": "selected-segment binary" if binary else "multiclass",
        "source_label_value": pair.label_value,
        "segments": [{"label": label.value,
                      "name": label.name if include_label_names else f"Segment {label.value}",
                      "color": list(label.color)} for label in labels],
        "label_mapping": {str(label.value): (pair.label_value if binary else label.value) for label in labels},
    }
    with tempfile.TemporaryDirectory(prefix=".piriview-training-", dir=parent) as stage:
        staging = Path(stage)
        _write_scalar(staging / image_name, pair.image, pair.affine)
        _write_nifti(staging / mask_name, values, pair.mask)
        (staging / labels_name).write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        shape, affine = _verify_pair(staging / image_name, staging / mask_name, pair, values)
        from piriview import __version__
        manifest = {
            "format": "PiriView training pair", "schema_version": 1,
            "application_version": __version__, "case_id": case_id,
            "image": image_name, "segmentation": mask_name, "labels": labels_name,
            "shape_xyz": shape, "affine_ras_mm": affine,
            "value_policy": "Original loaded scalar values; no windowing, normalization or resampling",
            "units": "Source units retained; HU is not inferred for generic images",
            "privacy": "Fresh headers; source identifiers and paths omitted. Image content and spatial coordinates retained.",
            "segment_names_included": bool(include_label_names),
            "sha256": {name: _sha256(staging / name) for name in (image_name, mask_name, labels_name)},
        }
        (staging / manifest_name).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if target.exists() or target.is_symlink():
            raise FileExistsError("This case appeared during export; choose a new case ID")
        os.rename(staging, target)
    return target
