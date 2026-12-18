from pathlib import Path

import numpy as np
import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

from piriview.imaging.dicom_loader import load_dicom_series
from piriview.imaging.models import DicomInstanceDescriptor, DicomSeriesDescriptor
from piriview.rendering import render_grayscale_slice


def _write_grayscale_dicom(
    path: Path,
    pixels: np.ndarray,
    *,
    sop_uid: str,
    series_uid: str,
    study_uid: str,
    instance_number: int = 1,
    slope: float = 1.0,
    intercept: float = 0.0,
    window_center: float = 40.0,
    window_width: float = 400.0,
) -> None:
    array = np.asarray(pixels, dtype=np.int16)
    if array.ndim not in (2, 3):
        raise ValueError(array.shape)

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = CTImageStorage
    file_meta.MediaStorageSOPInstanceUID = sop_uid
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    file_meta.ImplementationClassUID = generate_uid()

    dataset = FileDataset(
        str(path),
        {},
        file_meta=file_meta,
        preamble=b"\0" * 128,
    )
    dataset.SOPClassUID = CTImageStorage
    dataset.SOPInstanceUID = sop_uid
    dataset.StudyInstanceUID = study_uid
    dataset.SeriesInstanceUID = series_uid
    dataset.Modality = "CT"
    dataset.SeriesDescription = "Synthetic CT"
    dataset.InstanceNumber = instance_number
    dataset.SamplesPerPixel = 1
    dataset.PhotometricInterpretation = "MONOCHROME2"
    dataset.Rows = int(array.shape[-2])
    dataset.Columns = int(array.shape[-1])
    dataset.BitsAllocated = 16
    dataset.BitsStored = 16
    dataset.HighBit = 15
    dataset.PixelRepresentation = 1
    dataset.RescaleSlope = slope
    dataset.RescaleIntercept = intercept
    dataset.WindowCenter = window_center
    dataset.WindowWidth = window_width
    if array.ndim == 3:
        dataset.NumberOfFrames = int(array.shape[0])
    dataset.PixelData = np.ascontiguousarray(array.astype("<i2")).tobytes()
    dataset.save_as(str(path), enforce_file_format=True)


def test_load_classic_series_preserves_rescaled_modality_values(tmp_path: Path):
    study_uid = generate_uid()
    series_uid = generate_uid()
    first_uid = generate_uid()
    second_uid = generate_uid()
    first_path = tmp_path / "first.dcm"
    second_path = tmp_path / "second.dcm"

    _write_grayscale_dicom(
        first_path,
        np.array([[0, 1], [2, 3]], dtype=np.int16),
        sop_uid=first_uid,
        series_uid=series_uid,
        study_uid=study_uid,
        instance_number=1,
        slope=2.0,
        intercept=-1000.0,
    )
    _write_grayscale_dicom(
        second_path,
        np.array([[10, 11], [12, 13]], dtype=np.int16),
        sop_uid=second_uid,
        series_uid=series_uid,
        study_uid=study_uid,
        instance_number=2,
        slope=2.0,
        intercept=-1000.0,
    )

    descriptor = DicomSeriesDescriptor(
        dataset_id=f"dicom:{series_uid}",
        study_uid=study_uid,
        series_uid=series_uid,
        source_root=str(tmp_path),
        modality="CT",
        description="Synthetic CT",
        instances=(
            DicomInstanceDescriptor(str(first_path), first_uid, instance_number=1),
            DicomInstanceDescriptor(str(second_path), second_uid, instance_number=2),
        ),
    )

    loaded = load_dicom_series(descriptor)

    assert loaded.volume.shape == (2, 2, 2)
    assert loaded.volume.dtype == np.float32
    assert loaded.volume[0, 0, 0] == -1000.0
    assert loaded.volume[0, 1, 1] == -994.0
    assert loaded.volume[1, 0, 0] == -980.0
    assert loaded.window_center == 40.0
    assert loaded.window_width == 400.0


def test_load_multiframe_series_flattens_frames_to_slice_axis(tmp_path: Path):
    study_uid = generate_uid()
    series_uid = generate_uid()
    sop_uid = generate_uid()
    path = tmp_path / "multiframe.dcm"
    source = np.arange(12, dtype=np.int16).reshape(3, 2, 2)

    _write_grayscale_dicom(
        path,
        source,
        sop_uid=sop_uid,
        series_uid=series_uid,
        study_uid=study_uid,
    )
    descriptor = DicomSeriesDescriptor(
        dataset_id=f"dicom:{series_uid}",
        study_uid=study_uid,
        series_uid=series_uid,
        source_root=str(tmp_path),
        modality="CT",
        description="Synthetic enhanced",
        instances=(
            DicomInstanceDescriptor(
                str(path),
                sop_uid,
                instance_number=1,
                number_of_frames=3,
            ),
        ),
    )

    loaded = load_dicom_series(descriptor)

    assert loaded.slice_count == 3
    np.testing.assert_array_equal(loaded.volume, source.astype(np.float32))


def test_grayscale_renderer_uses_display_window_without_changing_source():
    source = np.array([[-160.0, 40.0], [240.0, 640.0]], dtype=np.float32)
    source_copy = source.copy()

    rendered = render_grayscale_slice(
        source,
        window_center=40.0,
        window_width=400.0,
    )

    np.testing.assert_array_equal(source, source_copy)
    assert rendered.dtype == np.uint8
    assert rendered[0, 0] == 0
    assert rendered[1, 0] == 255
    assert rendered[1, 1] == 255
    assert 126 <= int(rendered[0, 1]) <= 129
