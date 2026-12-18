"""Original-grid segmentation export and round-trip contracts."""
from dataclasses import replace
import json

import numpy as np
import pytest

from piriview.imaging.file_loader import load_file
from piriview.segmentation.exporting import (NIFTI_FILTER, NRRD_FILTER, export_labelmap,
    export_paths, normalize_export_path)
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.service import import_labels


def labelmap():
    values = np.zeros((3, 4, 5), dtype=np.int16)
    values[1, 1:3, 2] = 4
    values[2, 3, 4] = 7
    values.flags.writeable = False
    affine = np.array([[0., -2., 0., 11.], [3., 0., 0., -7.],
                       [0., 0., 4., 5.], [0., 0., 0., 1.]])
    return LabelMap("seg:source", "/source/mask.nii.gz", "Clinical mask", values, affine,
        "image:reference", (SegmentLabel(4, "Tumor", (10, 20, 30), False, True),
                            SegmentLabel(7, "Node", (70, 80, 90)),
                            SegmentLabel(9, "Empty planned region", (120, 130, 140))),
        "reference grid")


@pytest.mark.parametrize("suffix", (".nii.gz", ".nii", ".nrrd"))
def test_multiclass_round_trip_keeps_original_grid_labels_and_metadata(tmp_path, suffix):
    source = labelmap()
    target = tmp_path / ("mask" + suffix)

    result = export_labelmap(source, target)
    volume = load_file(target)[0]
    imported, warnings = import_labels(volume, source.target_dataset_id, source.association)

    assert result.path == target.resolve() and not result.binary
    np.testing.assert_array_equal(volume.pixels, source.values)
    np.testing.assert_allclose(volume.affine, source.affine)
    np.testing.assert_array_equal(imported.values, source.values)
    # File import records its own origin; export retains display metadata, not project run history.
    assert imported.labels == tuple(replace(label, origin='imported') for label in source.labels)
    assert not warnings
    if suffix.startswith(".nii"):
        sidecar = export_paths(target)[1]
        assert result.companion_paths == (sidecar.resolve(),)
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
        assert metadata["mode"] == "multiclass"
        assert metadata["segments"][0] == {"label": 4, "name": "Tumor", "color": [10, 20, 30],
                                                   "visible": False, "locked": True, "label_id": source.labels[0].label_id}
    else:
        assert not result.companion_paths


@pytest.mark.parametrize("suffix", (".nii.gz", ".nrrd"))
def test_selected_segment_exports_binary_without_mutating_owner(tmp_path, suffix):
    source = labelmap()
    original = source.values.copy()
    target = tmp_path / ("selected" + suffix)

    result = export_labelmap(source, target, label_value=7)
    volume = load_file(target)[0]
    imported, _ = import_labels(volume, source.target_dataset_id, source.association)

    np.testing.assert_array_equal(volume.pixels, source.values == 7)
    assert result.binary and result.labels == (SegmentLabel(1, "Node", (70, 80, 90)),)
    assert imported.labels == tuple(replace(label, origin='imported') for label in result.labels)
    np.testing.assert_array_equal(source.values, original)
    assert not source.values.flags.writeable
    if suffix == ".nii.gz":
        metadata = json.loads(result.companion_paths[0].read_text(encoding="utf-8"))
        assert metadata["source_label_value"] == 7


def test_suffixes_and_overwrite_are_explicit(tmp_path):
    assert normalize_export_path(tmp_path / "mask", NIFTI_FILTER).name == "mask.nii.gz"
    assert normalize_export_path(tmp_path / "mask", NRRD_FILTER).name == "mask.nrrd"
    with pytest.raises(ValueError, match="NIfTI"):
        export_paths(tmp_path / "mask.dcm")

    target = tmp_path / "mask.nii.gz"
    sidecar = tmp_path / "mask_labels.json"
    target.write_bytes(b"existing mask")
    sidecar.write_text("existing metadata", encoding="utf-8")
    with pytest.raises(FileExistsError, match="mask.nii.gz"):
        export_labelmap(labelmap(), target)
    assert target.read_bytes() == b"existing mask"
    assert sidecar.read_text(encoding="utf-8") == "existing metadata"

    export_labelmap(labelmap(), target, overwrite=True)
    assert load_file(target)[0].pixels.shape == labelmap().values.shape
    assert json.loads(sidecar.read_text(encoding="utf-8"))["mode"] == "multiclass"


def test_edited_int64_labelmap_uses_smallest_lossless_nifti_dtype(tmp_path):
    import nibabel as nib
    source = labelmap()
    values = source.values.astype(np.int64)
    values.flags.writeable = False
    source = replace(source, values=values)
    target = tmp_path/'edited.nii.gz'

    export_labelmap(source, target)

    image = nib.load(target)
    assert image.get_data_dtype() == np.dtype(np.uint8)
    np.testing.assert_array_equal(load_file(target)[0].pixels, source.values)


@pytest.mark.parametrize("payload,warning", [
    (None, "No readable label metadata"),
    ("{", "could not be read"),
    ('{"labels":{"7":"Legacy node"}}', ""),
    ('{"format":"PiriView label map metadata","schema_version":2}', "could not be read"),
    ('{"segments":[{"label":7,"name":"Node","color":[1,2,{}]}]}', "could not be read"),
])
def test_optional_sidecar_fallbacks(tmp_path, payload, warning):
    source = labelmap()
    result = export_labelmap(source, tmp_path/"mask.nii.gz")
    sidecar, = result.companion_paths
    if payload is None:
        sidecar.unlink()
    else:
        sidecar.write_text(payload, encoding="utf-8")
    volume, = load_file(result.path)
    imported, warnings = import_labels(volume, source.target_dataset_id, source.association)
    assert imported.name == volume.descriptor.description
    assert imported.labels[1].name == ("Label 7" if warning else "Legacy node")
    if warning:
        assert any(warning in w for w in warnings)
    else:
        assert not warnings
    np.testing.assert_array_equal(imported.values, source.values)


def test_legacy_native_sidecar_retains_labels_without_identity_or_mask_name(tmp_path):
    source = labelmap()
    result = export_labelmap(source, tmp_path/'mask.nii.gz')
    sidecar, = result.companion_paths
    payload = json.loads(sidecar.read_text(encoding='utf-8'))
    del payload['segmentation_name']
    for label in payload['segments']:
        del label['label_id']
    sidecar.write_text(json.dumps(payload), encoding='utf-8')
    volume, = load_file(result.path)
    restored, warnings = import_labels(volume, source.target_dataset_id, source.association)
    assert not warnings
    assert restored.name == volume.descriptor.description
    assert restored.labels == tuple(replace(label, origin='imported') for label in source.labels)
    assert all(label.label_id for label in restored.labels)
