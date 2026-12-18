import numpy as np
import pydicom
import pytest
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pydicom.uid import EnhancedCTImageStorage, generate_uid

from piriview.imaging.service import ImagingService
from test_pixel_loading import _write_grayscale_dicom


def write_spatial_series(folder, *, enhanced=False):
    """Asymmetric CT, scrambled file/frame order, per-slice rescale, anisotropy."""
    folder.mkdir(exist_ok=True)
    series_uid, study_uid, frame_uid = generate_uid(), generate_uid(), generate_uid()
    raw = np.arange(20, dtype=np.int16).reshape(4, 5)
    if enhanced:
        path = folder / "enhanced.dcm"
        _write_grayscale_dicom(path, np.stack([raw + 100*i for i in (2, 0, 1)]),
                               sop_uid=generate_uid(), series_uid=series_uid, study_uid=study_uid)
        ds = pydicom.dcmread(path)
        ds.SOPClassUID = EnhancedCTImageStorage
        ds.file_meta.MediaStorageSOPClassUID = EnhancedCTImageStorage
        ds.FrameOfReferenceUID = frame_uid
        shared = Dataset()
        orientation = Dataset()
        orientation.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        shared.PlaneOrientationSequence = Sequence([orientation])
        measures = Dataset()
        measures.PixelSpacing = [2, 0.5]
        measures.SliceThickness = 9  # must never replace the actual 4 mm step
        shared.PixelMeasuresSequence = Sequence([measures])
        ds.SharedFunctionalGroupsSequence = Sequence([shared])
        groups = []
        for index in (2, 0, 1):
            group, position, rescale = Dataset(), Dataset(), Dataset()
            position.ImagePositionPatient = [10, 20, 30 + 4*index]
            group.PlanePositionSequence = Sequence([position])
            rescale.RescaleSlope = index + 1
            rescale.RescaleIntercept = -1000
            group.PixelValueTransformationSequence = Sequence([rescale])
            groups.append(group)
        ds.PerFrameFunctionalGroupsSequence = Sequence(groups)
        ds.save_as(path, enforce_file_format=True)
    else:
        for index in (2, 0, 1):
            path = folder / f"slice-{2-index}.dcm"
            _write_grayscale_dicom(path, raw + 100*index,
                                   sop_uid=generate_uid(), series_uid=series_uid, study_uid=study_uid,
                                   instance_number=3-index, slope=index+1, intercept=-1000)
            ds = pydicom.dcmread(path)
            ds.ImagePositionPatient = [10, 20, 30 + 4*index]
            ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
            ds.PixelSpacing = [2, 0.5]
            ds.SliceThickness = 9
            ds.FrameOfReferenceUID = frame_uid
            ds.save_as(path, enforce_file_format=True)
    return f"dicom:{series_uid}"


@pytest.mark.parametrize("enhanced", [False, True])
def test_dicom_to_mpr_keeps_frame_order_rescale_and_geometry_together(tmp_path, enhanced):
    dataset_id = write_spatial_series(tmp_path, enhanced=enhanced)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    loaded = imaging.load_series(dataset_id)
    assert imaging.available_orientations(dataset_id) == ("axial", "coronal", "sagittal")
    np.testing.assert_array_equal(loaded.volume[:, 0, 0], [-1000, -800, -400])
    coronal = imaging.plane(dataset_id, "coronal", 0)
    np.testing.assert_array_equal(coronal.pixels[:, 0], [-400, -800, -1000])
    np.testing.assert_array_equal(coronal.pixels[:, 4], [-388, -792, -996])
    assert coronal.geometry.patient_point(2, 4) == (12, 20, 30)
    assert coronal.pixel_spacing == (4, 0.5)
    assert imaging.load_series(dataset_id) is loaded
    assert np.shares_memory(imaging.plane(dataset_id, "sagittal", 3).pixels, loaded.volume)


def test_enhanced_per_frame_spacing_and_orientation_override_shared(tmp_path):
    dataset_id = write_spatial_series(tmp_path, enhanced=True)
    path = tmp_path / "enhanced.dcm"
    ds = pydicom.dcmread(path)
    for group in ds.PerFrameFunctionalGroupsSequence:
        measures, orientation = Dataset(), Dataset()
        measures.PixelSpacing = [3, 0.75]
        group.PixelMeasuresSequence = Sequence([measures])
        orientation.ImageOrientationPatient = [-1, 0, 0, 0, -1, 0]
        group.PlaneOrientationSequence = Sequence([orientation])
    ds.save_as(path, enforce_file_format=True)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    plane = imaging.plane(dataset_id, "coronal", 1)
    assert plane.pixel_spacing == (4, 0.75)
    assert plane.geometry.patient_point(2, 4) == (7, 17, 30)
    assert plane.label == "Row reformat (source axes)"
