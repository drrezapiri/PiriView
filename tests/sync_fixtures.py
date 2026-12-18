"""Small real DICOM exports with different CT/PET grids for spatial sync tests."""

import numpy as np
import pydicom
from pydicom.dataset import Dataset
from pydicom.sequence import Sequence
from pydicom.uid import (CTImageStorage, EnhancedCTImageStorage, EnhancedPETImageStorage,
                         PositronEmissionTomographyImageStorage, generate_uid)

from test_pixel_loading import _write_grayscale_dicom


def write_sync_series(folder, *, modality, study_uid, frame_uid, enhanced=False,
                      shape=(9, 9, 9), spacing=(1, 1, 1), origin=(0, 0, 0),
                      orientation=(1, 0, 0, 0, 1, 0)):
    folder.mkdir(parents=True, exist_ok=True)
    series_uid = generate_uid()
    normal = np.cross(orientation[:3], orientation[3:])
    raw = np.fromfunction(lambda z, y, x: 100*z + 10*y + x, shape).astype(np.int16)
    indices = tuple(reversed(range(shape[0])))
    chunks = (indices,) if enhanced else tuple((i,) for i in indices)
    pet = modality in {"PT", "PET"}
    sop_class = (EnhancedPETImageStorage if enhanced else PositronEmissionTomographyImageStorage) if pet else (
        EnhancedCTImageStorage if enhanced else CTImageStorage)
    for file_index, chunk in enumerate(chunks):
        path = folder / f"image-{file_index}.dcm"
        pixels = raw[list(chunk)] if enhanced else raw[chunk[0]]
        _write_grayscale_dicom(path, pixels, sop_uid=generate_uid(), series_uid=series_uid,
                               study_uid=study_uid, instance_number=file_index + 1,
                               slope=.01 if pet else 2, intercept=0 if pet else -1000)
        ds = pydicom.dcmread(path)
        ds.Modality = modality
        ds.SeriesDescription = f"Synthetic {modality} sync"
        ds.SOPClassUID = ds.file_meta.MediaStorageSOPClassUID = sop_class
        ds.FrameOfReferenceUID = frame_uid
        ds.SliceThickness = 99  # geometry must use actual positions and spacing
        if pet:
            ds.Units = "BQML"
        if enhanced:
            shared, orient, measures = Dataset(), Dataset(), Dataset()
            orient.ImageOrientationPatient = list(orientation)
            measures.PixelSpacing = list(spacing[1:])
            shared.PlaneOrientationSequence = Sequence([orient])
            shared.PixelMeasuresSequence = Sequence([measures])
            ds.SharedFunctionalGroupsSequence = Sequence([shared])
            groups = []
            for index in chunk:
                group, position, rescale = Dataset(), Dataset(), Dataset()
                position.ImagePositionPatient = list(np.asarray(origin) + index * spacing[0] * normal)
                group.PlanePositionSequence = Sequence([position])
                rescale.RescaleSlope = .01 if pet else 2
                rescale.RescaleIntercept = 0 if pet else -1000
                rescale.RescaleType = "BQML" if pet else "HU"
                group.PixelValueTransformationSequence = Sequence([rescale])
                groups.append(group)
            ds.PerFrameFunctionalGroupsSequence = Sequence(groups)
        else:
            ds.ImagePositionPatient = list(np.asarray(origin) + chunk[0] * spacing[0] * normal)
            ds.ImageOrientationPatient = list(orientation)
            ds.PixelSpacing = list(spacing[1:])
        ds.save_as(path, enforce_file_format=True)
    return f"dicom:{series_uid}"


def write_sync_pair(folder, *, enhanced_ct=False, enhanced_pet=False, pet_options=None):
    study_uid, frame_uid = generate_uid(), generate_uid()
    ct_id = write_sync_series(folder / "ct", modality="CT", study_uid=study_uid,
                              frame_uid=frame_uid, enhanced=enhanced_ct)
    options = dict(modality="PT", study_uid=study_uid, frame_uid=frame_uid,
                   enhanced=enhanced_pet, shape=(5, 5, 5), spacing=(2, 2, 2))
    options.update(pet_options or {})
    pet_id = write_sync_series(folder / "pet", **options)
    return ct_id, pet_id
