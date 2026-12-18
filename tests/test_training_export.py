"""Exact native-grid image/mask pairs, privacy defaults and failure safety."""
from dataclasses import replace
import hashlib
import json
import numpy as np
import nibabel as nib
import pytest

from piriview.segmentation.training_export import export_training_pair, validate_case_id
from piriview.segmentation.service import import_labels
from piriview.imaging.file_loader import load_file
from test_segment_editing import editing_controller, stroke
from test_project import rich_workspace


@pytest.mark.parametrize("binary", [False, True])
def test_image_mask_values_geometry_metadata_and_no_overwrite(editing_controller, tmp_path, binary):
    c = editing_controller; s = c.segmentation
    stroke(c, [(3., 3.)])
    first = s.selected
    c.segment_tools.new(0, "Patient Secret", first[0])
    stroke(c, [(4., 4.)])
    original = s.label()[0]
    dataset = c.segment_tools.source(0)[3]
    c.apply_ct_window_preset(0, "Bone")
    pair = c.segment_tools.prepare_training_pair(0, s.selected, binary=binary)
    result = export_training_pair(pair, tmp_path, "case_001")
    assert {p.name for p in result.iterdir()} == {"case_001_image.nii.gz", "case_001_seg.nii.gz",
                                               "case_001_seg_labels.json", "case_001_manifest.json"}
    image, mask = nib.load(result / "case_001_image.nii.gz"), nib.load(result / "case_001_seg.nii.gz")
    np.testing.assert_array_equal(image.affine, mask.affine)
    np.testing.assert_allclose(image.affine, np.diag([-1., -1., 1., 1.]) @ pair.affine)
    np.testing.assert_array_equal(np.asanyarray(image.dataobj).transpose(2, 1, 0), dataset.volume)
    expected = (original.values == s.selected[1]) if binary else original.values
    np.testing.assert_array_equal(np.asanyarray(mask.dataobj).transpose(2, 1, 0), expected)
    assert len(image.header.extensions) == 0
    assert not bytes(image.header["aux_file"]).strip(b"\x00")
    labels = json.loads((result / "case_001_seg_labels.json").read_text())
    manifest = json.loads((result / "case_001_manifest.json").read_text())
    for path in result.glob("*.json"):
        text = path.read_text()
        assert "Patient Secret" not in text and str(tmp_path) not in text
        assert "source_segmentation_id" not in text and original.segmentation_id not in text
    assert labels["source_label_value"] == (s.selected[1] if binary else None)
    assert labels["label_mapping"] == ({"1": s.selected[1]} if binary else {"1": 1, "2": 2})
    for filename, checksum in manifest["sha256"].items():
        assert hashlib.sha256((result / filename).read_bytes()).hexdigest() == checksum
    volume = load_file(result / "case_001_seg.nii.gz")[0]
    imported, warnings = import_labels(volume, original.target_dataset_id, "Review")
    assert not warnings and len(imported.labels) == (1 if binary else 2)
    np.testing.assert_array_equal(s.label()[0].values, original.values)
    assert not pair.image.flags.writeable
    with pytest.raises(FileExistsError):
        export_training_pair(pair, tmp_path, "case_001")
    assert manifest == json.loads((result / "case_001_manifest.json").read_text())


def test_names_are_explicit_opt_in(editing_controller, tmp_path):
    c = editing_controller
    c.segmentation.update_label(c.segmentation.selected, name="Muscle")
    pair = c.segment_tools.prepare_training_pair(0, c.segmentation.selected)
    target = export_training_pair(pair, tmp_path, "named", include_label_names=True)
    labels = json.loads((target / "named_seg_labels.json").read_text())
    assert labels["segments"][0]["name"] == "Muscle"


@pytest.mark.parametrize("case_id", ["../escape", "", "a/b", "a\\b", "CON", "LPT1", "a" * 65])
def test_case_id_cannot_escape_or_use_reserved_names(case_id):
    with pytest.raises(ValueError): validate_case_id(case_id)


def test_pair_refuses_preview_and_mismatched_grid(editing_controller, tmp_path):
    c = editing_controller; s = c.segmentation
    c.segment_tools.preview_threshold(0, (0, 1000))
    with pytest.raises(ValueError, match="preview"):
        c.segment_tools.prepare_training_pair(0, s.selected)
    s.cancel_stroke()
    item = s.label()[0]; identity = s.selected
    affine = item.affine.copy(); affine[0, 3] += 1
    s.commit((replace(item, affine=affine),), replace_workspace=True)
    s.select(identity)
    with pytest.raises(ValueError, match="identical reviewed"):
        c.segment_tools.prepare_training_pair(0, identity)
    assert not list(tmp_path.glob("case*"))


def test_same_geometry_does_not_replace_reviewed_association(editing_controller):
    c = editing_controller; s = c.segmentation
    item = s.label()[0]; identity = s.selected
    s.commit((replace(item, target_dataset_id="unreviewed-image"),), replace_workspace=True)
    s.select(identity)
    with pytest.raises(ValueError, match="alignment"):
        c.segment_tools.prepare_training_pair(0, identity)


def test_export_failure_does_not_publish_partial_case(editing_controller, tmp_path, monkeypatch):
    import piriview.segmentation.training_export as exporter
    c = editing_controller
    pair = c.segment_tools.prepare_training_pair(0, c.segmentation.selected)
    def fail(*args, **kwargs): raise OSError("simulated disk failure")
    monkeypatch.setattr(exporter, "_write_nifti", fail)
    with pytest.raises(OSError, match="disk failure"):
        export_training_pair(pair, tmp_path, "failed")
    assert not (tmp_path / "failed").exists()
    assert not list(tmp_path.glob(".piriview-training-*"))


def test_fusion_pair_uses_original_ct_not_pet_or_blended_rgb(rich_workspace, tmp_path):
    c, ids, recipe, ui = rich_workspace
    c.segmentation.select(("seg:synthetic", 7))
    pair = c.segment_tools.prepare_training_pair(2, c.segmentation.selected)
    np.testing.assert_array_equal(pair.image, c.imaging.loaded_dataset(ids[0]).volume)
    target = export_training_pair(pair, tmp_path, "fusion_ct")
    np.testing.assert_array_equal(nib.load(target / "fusion_ct_image.nii.gz").get_fdata().transpose(2, 1, 0), pair.image)


@pytest.mark.parametrize("dtype", [np.float32, np.float64, np.int16, np.int64])
def test_export_keeps_scalar_dtype_values_and_nonfinite(editing_controller, tmp_path, dtype):
    c = editing_controller
    pair = c.segment_tools.prepare_training_pair(0, c.segmentation.selected)
    values = pair.image.astype(dtype)
    if np.issubdtype(dtype, np.floating):
        values[0, 0, :4] = [np.nan, np.inf, -np.inf, .125]
    pair = replace(pair, image=values)
    target = export_training_pair(pair, tmp_path, "scalar")
    image = nib.load(target / "scalar_image.nii.gz")
    assert image.get_data_dtype() == np.dtype(dtype)
    np.testing.assert_array_equal(np.asanyarray(image.dataobj).transpose(2, 1, 0), values)
