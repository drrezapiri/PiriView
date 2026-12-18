"""Original-grid segmentation export with explicit geometry and label metadata."""
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from piriview.segmentation.label_metadata import FORMAT
from piriview.segmentation.models import LabelMap, SegmentLabel


NIFTI_FILTER = "NIfTI labelmap (*.nii.gz *.nii)"
NRRD_FILTER = "NRRD labelmap (*.nrrd)"
EXPORT_FILTER = f"{NIFTI_FILTER};;{NRRD_FILTER}"


@dataclass(frozen=True)
class ExportResult:
    path: Path
    companion_paths: tuple[Path, ...]
    binary: bool
    labels: tuple[SegmentLabel, ...]


def normalize_export_path(path, selected_filter=""):
    target = Path(path).expanduser()
    lower = target.name.lower()
    if lower.endswith((".nii.gz", ".nii", ".nrrd")):
        return target
    return target.with_name(target.name + (".nrrd" if selected_filter == NRRD_FILTER else ".nii.gz"))


def export_paths(path):
    target = Path(path)
    lower = target.name.lower()
    if lower.endswith(".nii.gz"):
        return target, target.with_name(target.name[:-7] + "_labels.json")
    if lower.endswith(".nii"):
        return target, target.with_name(target.stem + "_labels.json")
    if lower.endswith(".nrrd"):
        return (target,)
    raise ValueError("Choose NIfTI (.nii or .nii.gz) or NRRD (.nrrd)")


def _export_content(item, label_value):
    if label_value is None:
        return item.values, item.labels, False
    if type(label_value) is not int:
        raise ValueError("Choose a valid segment label")
    label = next((label for label in item.labels if label.value == label_value), None)
    if label is None:
        raise ValueError("The selected segment no longer exists")
    return np.asarray(item.values == label_value, dtype=np.uint8), (replace(label, value=1),), True


def _temporary_path(target):
    suffix = ".nii.gz" if target.name.lower().endswith(".nii.gz") else target.suffix
    descriptor, name = tempfile.mkstemp(prefix=f".{target.stem}.", suffix=suffix, dir=target.parent)
    os.close(descriptor)
    return Path(name)


def _metadata(item, labels, binary, source_label_value):
    return {
        "format": FORMAT,
        "schema_version": 1,
        "mode": "selected-segment binary" if binary else "multiclass",
        "source_segmentation_id": item.segmentation_id,
        "segmentation_name": item.name,
        "reference_dataset_id": item.target_dataset_id,
        "source_associations": [{"dataset_id": a.target_dataset_id, "label_values": a.label_values}
                                for a in item.image_associations],
        "source_label_value": source_label_value,
        "labels": {str(label.value): label.name for label in labels},
        "segments": [{"label": label.value, "label_id": label.label_id, "name": label.name, "color": list(label.color),
                      "visible": label.visible, "locked": label.locked} for label in labels],
        "coordinate_system": "NIfTI RAS+ affine converted from PiriView LPS millimetres",
    }


def _nifti_values(values):
    """Choose the smallest lossless NIfTI integer type for broad interoperability."""
    values = np.asarray(values)
    if values.dtype.kind not in "biu":
        raise ValueError("Segmentation labels must be integers")
    minimum, maximum = int(values.min()), int(values.max())
    candidates = ((np.uint8, np.uint16, np.uint32, np.uint64) if minimum >= 0
                  else (np.int16, np.int32, np.int64))
    for dtype in candidates:
        limits = np.iinfo(dtype)
        if minimum >= limits.min and maximum <= limits.max:
            return values.astype(dtype, copy=False)
    raise ValueError("Segmentation labels exceed the NIfTI integer range")


def _write_nifti(target, values, item):
    import nibabel as nib
    affine = np.diag([-1., -1., 1., 1.]) @ item.affine
    values = _nifti_values(values).transpose(2, 1, 0)
    image = nib.Nifti1Image(values, affine, dtype=values.dtype)
    image.set_qform(affine, code=0)
    image.set_sform(affine, code=1)
    image.header.set_xyzt_units("mm")
    image.header["descrip"] = b"PiriView segmentation labelmap"
    nib.save(image, str(target))


def _write_nrrd(target, values, item, labels, binary, source_label_value):
    import SimpleITK as sitk
    image = sitk.GetImageFromArray(np.asarray(values))
    matrix = np.asarray(item.affine[:3, :3], dtype=float)
    spacing = np.linalg.norm(matrix, axis=0)
    if np.any(spacing <= 0) or not np.isfinite(spacing).all():
        raise ValueError("Segmentation has invalid physical spacing")
    image.SetSpacing(tuple(spacing))
    image.SetDirection(tuple((matrix / spacing).ravel()))
    image.SetOrigin(tuple(np.asarray(item.affine[:3, 3], dtype=float)))
    image.SetMetaData("PiriView_Mode", "selected-segment binary" if binary else "multiclass")
    image.SetMetaData("PiriView_SourceSegmentationID", item.segmentation_id)
    if source_label_value is not None:
        image.SetMetaData("PiriView_SourceLabelValue", str(source_label_value))
    for index, label in enumerate(labels):
        prefix = f"Segment{index}_"
        image.SetMetaData(prefix + "LabelValue", str(label.value))
        image.SetMetaData(prefix + "Name", label.name.replace("\n", " ").replace("\r", " "))
        image.SetMetaData(prefix + "Color", " ".join(f"{value/255:.8g}" for value in label.color))
        image.SetMetaData(prefix + "Visible", "1" if label.visible else "0")
        image.SetMetaData(prefix + "Locked", "1" if label.locked else "0")
    sitk.WriteImage(image, str(target), True)


def export_labelmap(item: LabelMap, path, *, label_value=None, overwrite=False):
    """Export committed voxels on their original grid, never a displayed resample."""
    if not isinstance(item, LabelMap):
        raise TypeError("Expected a segmentation labelmap")
    if type(overwrite) is not bool:
        raise ValueError("Overwrite must be explicitly enabled or disabled")
    outputs = export_paths(path)
    target = outputs[0].resolve()
    outputs = (target, *(output.resolve() for output in outputs[1:]))
    if not target.parent.is_dir():
        raise FileNotFoundError(f"Export folder does not exist: {target.parent}")
    conflicts = tuple(output for output in outputs if output.exists())
    if conflicts and not overwrite:
        raise FileExistsError("Export would replace: " + ", ".join(output.name for output in conflicts))
    values, labels, binary = _export_content(item, label_value)
    temporary = []
    try:
        image_temp = _temporary_path(target)
        temporary.append(image_temp)
        if target.name.lower().endswith((".nii", ".nii.gz")):
            _write_nifti(image_temp, values, item)
            sidecar_temp = _temporary_path(outputs[1])
            temporary.append(sidecar_temp)
            with sidecar_temp.open("w", encoding="utf-8") as stream:
                json.dump(_metadata(item, labels, binary, label_value), stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            pairs = ((image_temp, target), (sidecar_temp, outputs[1]))
        else:
            _write_nrrd(image_temp, values, item, labels, binary, label_value)
            pairs = ((image_temp, target),)
        if not overwrite:
            appeared = tuple(destination for _, destination in pairs if destination.exists())
            if appeared:
                raise FileExistsError("Export would replace: " + ", ".join(path.name for path in appeared))
        for source, destination in pairs:
            os.replace(source, destination)
            temporary.remove(source)
        return ExportResult(target, outputs[1:], binary, labels)
    finally:
        for temporary_path in temporary:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass
