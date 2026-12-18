import numpy as np
import pydicom
import pytest
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pydicom.uid import EnhancedPETImageStorage, PositronEmissionTomographyImageStorage

from piriview.imaging.service import ImagingService
from test_mpr_dicom import write_spatial_series


def write_pet_series(folder, *, enhanced=False, units="BQML", suv_type=""):
    dataset_id = write_spatial_series(folder, enhanced=enhanced)
    for path in folder.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        ds.Modality = "PT"
        ds.SeriesDescription = "Synthetic PET"
        sop_class = EnhancedPETImageStorage if enhanced else PositronEmissionTomographyImageStorage
        ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = sop_class
        if units:
            ds.Units = units
        if suv_type:
            ds.SUVType = suv_type
        if enhanced:
            for group in ds.PerFrameFunctionalGroupsSequence:
                rescale = group.PixelValueTransformationSequence[0]
                rescale.RescaleSlope = float(rescale.RescaleSlope) / 100
                rescale.RescaleIntercept = 0
                if units:
                    rescale.RescaleType = units
        else:
            ds.RescaleSlope = float(ds.RescaleSlope) / 100
            ds.RescaleIntercept = 0
        ds.save_as(path, enforce_file_format=True)
    return dataset_id


@pytest.mark.parametrize("enhanced", [False, True])
@pytest.mark.parametrize("units,suv_type,label", [("BQML", "", "Bq/mL"), ("CNTS", "", "counts"),
    ("GML", "BW", "g/mL (source SUV BW)"), ("GML", "", "g/mL"), ("", "", "Unknown source units")])
def test_pet_pixels_keep_per_frame_rescale_physical_order_and_source_units(tmp_path, enhanced, units, suv_type, label):
    dataset_id = write_pet_series(tmp_path, enhanced=enhanced, units=units, suv_type=suv_type)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    loaded = imaging.load_series(dataset_id)
    np.testing.assert_allclose(loaded.volume[:, 0, 0], [0, 2, 6])
    np.testing.assert_allclose(loaded.volume[:, 3, 4], [.19, 2.38, 6.57], atol=1e-6)
    assert loaded.pet_units.label == label
    assert loaded.pet_units.code == units and loaded.pet_units.suv_type == suv_type
    assert loaded.mpr_geometry is not None
    np.testing.assert_allclose(imaging.plane(dataset_id, "coronal", 0).pixels[:, 0], [6, 2, 0])


@pytest.mark.parametrize("kind", ["classic_mixed", "classic_missing", "frame_mixed", "conflicting_declarations"])
def test_mixed_units_are_not_silently_labeled_from_first_frame(tmp_path, kind):
    enhanced = kind in {"frame_mixed", "conflicting_declarations"}
    dataset_id = write_pet_series(tmp_path, enhanced=enhanced)
    path = next(tmp_path.glob("*.dcm"))
    ds = pydicom.dcmread(path)
    if kind == "classic_mixed":
        ds.Units = "CNTS"
    elif kind == "classic_missing":
        del ds.Units
    elif kind == "frame_mixed":
        del ds.Units
        ds.PerFrameFunctionalGroupsSequence[0].PixelValueTransformationSequence[0].RescaleType = "CNTS"
    else:
        for group in ds.PerFrameFunctionalGroupsSequence:
            group.PixelValueTransformationSequence[0].RescaleType = "GML"
    ds.save_as(path, enforce_file_format=True)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    assert imaging.load_series(dataset_id).pet_units.label == "Inconsistent source units"


def test_unapplied_real_world_mapping_does_not_supply_display_units(tmp_path):
    dataset_id = write_pet_series(tmp_path, units="")
    for path in tmp_path.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        mapping, code = Dataset(), Dataset()
        code.CodeValue = "g/ml"
        code.CodingSchemeDesignator = "UCUM"
        code.CodeMeaning = "SUV"
        mapping.MeasurementUnitsCodeSequence = Sequence([code])
        mapping.RealWorldValueSlope = 100.0
        mapping.RealWorldValueIntercept = 0.0
        ds.RealWorldValueMappingSequence = Sequence([mapping])
        ds.save_as(path, enforce_file_format=True)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    loaded = imaging.load_series(dataset_id)
    assert loaded.pet_units.label == "Unknown source units"
    np.testing.assert_allclose(loaded.volume[:, 0, 0], [0, 2, 6])


def test_single_frame_enhanced_pet_still_uses_its_frame_rescale(tmp_path):
    dataset_id = write_pet_series(tmp_path, enhanced=True)
    path = tmp_path / "enhanced.dcm"
    ds = pydicom.dcmread(path)
    raw = ds.pixel_array[0].copy()
    ds.PixelData = raw.tobytes()
    ds.NumberOfFrames = 1
    ds.PerFrameFunctionalGroupsSequence = Sequence([ds.PerFrameFunctionalGroupsSequence[0]])
    ds.RescaleSlope = 999  # frame's 0.03 has precedence even with NumberOfFrames=1
    ds.save_as(path, enforce_file_format=True)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    loaded = imaging.load_series(dataset_id)
    assert loaded.volume.shape == (1, 4, 5)
    np.testing.assert_allclose(loaded.volume[0], raw * .03, atol=1e-6)
    assert loaded.pet_units.label == "Bq/mL"
