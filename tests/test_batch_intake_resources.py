"""Small-threshold regressions for large Batch intake; no huge allocations."""
import json
import io
import zipfile

import numpy as np
import pytest

from piriview.core.snapshots import immutable_backing
from piriview.imaging.file_loader import image_dataset, load_file
from piriview.imaging.imports import scan_paths
from piriview.project import ProjectDocument, ProjectSerializer
from piriview.segmentation.arrays import label_dtype, label_values
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.service import import_labels
from test_file_import import write_nifti


@pytest.mark.parametrize('dtype', (np.int16, np.float64))
def test_discovery_and_image_owner_share_immutable_native_values(tmp_path, dtype):
    pixels = np.arange(60, dtype=dtype).reshape(3, 4, 5)
    volume = load_file(write_nifti(tmp_path / 'image.nii', pixels))[0]
    before = volume.pixels.copy()
    dataset = image_dataset(volume)
    assert dataset.volume.dtype == dtype
    assert immutable_backing(dataset.volume) is immutable_backing(volume.pixels)
    np.testing.assert_array_equal(dataset.volume, before)
    with pytest.raises(ValueError):
        dataset.volume.flags.writeable = True


def test_mac_metadata_is_ignored_in_folder_and_explicit_selection(tmp_path):
    image = write_nifti(tmp_path / 'image.nii')
    resource = tmp_path / '._image.nii.gz'
    resource.write_text('not an image')
    nested = tmp_path / '__MACOSX' / 'case'
    nested.mkdir(parents=True)
    metadata = nested / 'image.nii.gz'
    metadata.write_text('not an image either')
    for paths in ([tmp_path], [image, resource, metadata]):
        scan = scan_paths(paths)
        assert len(scan.candidates) == scan.file_count == 1
        assert scan.issues == ()


@pytest.mark.parametrize(('labels', 'dtype'), (
    ([0, 1], 'u1'), ([-128, 127], 'i1'), ([0, 256], 'u2'),
    ([-129, 128], 'i2'), ([65536], 'u4'), ([2**32], 'i8'),
    ([-2**63, 2**63 - 1], 'i8'),
))
def test_compact_dtype_is_lossless(labels, dtype):
    assert label_dtype(labels) == np.dtype(dtype)


@pytest.mark.parametrize('bad', (np.nan, np.inf, .1, float(2**53)))
def test_bounded_label_validation_retains_rejections(bad, monkeypatch):
    from piriview.segmentation import arrays
    monkeypatch.setattr(arrays, 'CHUNK_VALUES', 2)
    with pytest.raises(ValueError):
        label_values(np.array([0., 1., 2., bad]).reshape(1, 2, 2))
    with pytest.raises(ValueError, match='64-bit'):
        label_values(np.array([2**63], dtype=np.uint64))


def test_import_rounds_float_labels_without_promoting_whole_volume(tmp_path, monkeypatch):
    from piriview.segmentation import arrays
    monkeypatch.setattr(arrays, 'CHUNK_VALUES', 3)
    values = np.full((3, 4, 5), 1.000001, dtype=np.float64)
    volume = load_file(write_nifti(tmp_path / 'mask.nii', values))[0]
    mask, _ = import_labels(volume, 'image', 'Reviewed reference')
    assert mask.values.dtype == np.uint8
    assert np.all(mask.values == 1)
    assert not mask.values.flags.writeable


@pytest.mark.parametrize('label', (1, -3, 256, 2**32))
def test_compact_archive_limits_use_stored_bytes_and_roundtrip(tmp_path, monkeypatch, label):
    from piriview.project import serializer
    from piriview.segmentation import arrays
    monkeypatch.setattr(arrays, 'CHUNK_VALUES', 5)
    values = np.full((2, 3, 4), label, dtype=np.int64)
    values[0, 0, 0] = 0
    # Include an empty label to prove it remains paintable after reopening.
    labels = (SegmentLabel(label, 'Present', (1, 2, 3)), SegmentLabel(300, 'Empty', (4, 5, 6)))
    mask = LabelMap('seg:test', '', 'Labels', values, np.diag([2., 3., 4., 1.]), 'image', labels, 'Reviewed')
    document = ProjectDocument(masks=(mask,))
    expected_dtype = label_dtype([label, 300])
    expected_size = values.size * expected_dtype.itemsize
    monkeypatch.setattr(serializer, 'MAX_MASK', expected_size)
    monkeypatch.setattr(serializer, 'MAX_MASKS', expected_size)
    path = tmp_path / 'compact.piriview'
    ProjectSerializer.save(document, path)
    result = ProjectSerializer.load(path).masks[0]
    assert result.values.dtype == expected_dtype
    assert result.labels == labels
    np.testing.assert_array_equal(result.values, values)
    np.testing.assert_array_equal(result.affine, mask.affine)
    assert immutable_backing(result.values) is not None
    assert mask.values.dtype == np.int64  # Saving does not mutate live ownership.
    with zipfile.ZipFile(path) as archive:
        metadata = json.loads(archive.read('manifest.json'))['masks'][0]
        assert metadata['dtype'] == expected_dtype.str
    monkeypatch.setattr(serializer, 'MAX_MASK', expected_size - 1)
    with pytest.raises(ValueError, match=f'size {expected_size} bytes exceeds allowed {expected_size - 1}'):
        ProjectSerializer.save(document, path)
    # A rejected overwrite leaves the previous archive intact.
    monkeypatch.setattr(serializer, 'MAX_MASK', expected_size)
    np.testing.assert_array_equal(ProjectSerializer.load(path).masks[0].values, values)


def test_display_window_samples_before_float_conversion(monkeypatch):
    from piriview.rendering import window_level
    monkeypatch.setattr(window_level, 'MAX_WINDOW_SAMPLES', 7)
    values = np.arange(120, dtype=np.int16).reshape(4, 5, 6)[:, ::-1, :]
    before = values.copy()
    original = window_level.np.percentile
    observed = []
    def bounded_percentile(array, *args, **kwargs):
        observed.append(array.size)
        assert array.size <= 7
        return original(array, *args, **kwargs)
    monkeypatch.setattr(window_level.np, 'percentile', bounded_percentile)
    center, width = window_level.default_window_level(values)
    assert np.isfinite(center) and width > 0 and observed
    np.testing.assert_array_equal(values, before)
    assert values.dtype == np.int16


def test_legacy_int64_archive_still_loads_without_a_second_mask_copy(tmp_path):
    from piriview.project.codec import to_manifest
    values = np.ones((2, 3, 4), dtype=np.int64)
    mask = LabelMap('seg:legacy', '', 'Legacy', values, np.eye(4), 'image',
                    (SegmentLabel(1, 'One', (1, 2, 3)),), 'Reviewed')
    document = ProjectDocument(masks=(mask,))
    buffer = io.BytesIO()
    np.save(buffer, values, allow_pickle=False)
    path = tmp_path / 'legacy.piriview'
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr('manifest.json', json.dumps(to_manifest(document)))
        archive.writestr('masks/0.npy', buffer.getvalue())
    result = ProjectSerializer.load(path).masks[0]
    assert result.values.dtype == np.int64
    assert immutable_backing(result.values) is not None
    np.testing.assert_array_equal(result.values, values)


def test_save_does_not_silently_quantize_invalid_float_masks(tmp_path):
    mask = LabelMap('seg:invalid', '', 'Invalid', np.full((1, 1, 1), 1.2),
                    np.eye(4), 'image', (SegmentLabel(1, 'One', (1, 2, 3)),), 'Reviewed')
    with pytest.raises(ValueError, match='integer values'):
        ProjectSerializer.save(ProjectDocument(masks=(mask,)), tmp_path / 'invalid.piriview')
