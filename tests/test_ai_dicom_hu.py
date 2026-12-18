"""AI review of original scalar values acquired through the normal DICOM loader."""
from dataclasses import replace

import numpy as np
import pydicom
import pytest

from piriview.ai.runtime.prediction import PredictionInput
from piriview.core.quantities import ValueSemantics
from piriview.imaging.service import ImagingService
from test_ai_prediction import fixture_payload, source
from pydicom.uid import generate_uid
from test_pixel_loading import _write_grayscale_dicom


def series(folder, *, kind=None, unit='HU'):
    folder.mkdir(parents=True)
    study, uid, frame = generate_uid(), generate_uid(), generate_uid()
    raw = np.arange(60, dtype=np.int16).reshape(3, 4, 5)
    for index in (2, 0, 1):
        path = folder / f'{2-index}'  # extensionless, filename order != physical order
        _write_grayscale_dicom(path, raw[index], sop_uid=generate_uid(), series_uid=uid,
                               study_uid=study, slope=.5, intercept=-3)
        ds = pydicom.dcmread(path)
        ds.Manufacturer = 'GE MEDICAL SYSTEMS'
        ds.SeriesDescription = 'Synthetic source'
        ds.RescaleType = unit
        ds.ImagePositionPatient = [10, 20, index*2.5]
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.PixelSpacing = [.7, .9]
        ds.FrameOfReferenceUID = frame
        if kind:
            ds.ImageType = ['DERIVED', 'PRIMARY', 'AXIAL', kind.upper()]
        ds.save_as(path, enforce_file_format=True)
    return raw*.5-3


def test_stored_iodine_image_uses_public_rescale_once(tmp_path):
    from piriview.imaging.imports import scan_paths
    from piriview.imaging.dicom_loader import load_dicom_series
    expected = series(tmp_path/'map', kind='IODINE', unit='mg/mL')
    image, = scan_paths([tmp_path/'map']).candidates
    stored = load_dicom_series(image.descriptor)
    np.testing.assert_array_equal(stored.volume, expected)
    assert stored.value_semantics.unit_code == 'mg/mL'
    assert stored.quantitative_calibration is None
    assert stored.dicom_hu_conflict



def open_series(directory):
    imaging = ImagingService()
    descriptor, = imaging.discover_dicom_folder(directory).series
    imaging.load_series(descriptor.dataset_id)
    snapshot = imaging.acquire_quantitative_snapshot(descriptor.dataset_id, imaging.catalog_revision)
    return PredictionInput(snapshot, 0, hu_confirmed=True)


@pytest.mark.parametrize('mono', [False, True], ids=['ordinary-ct', 'monoenergetic'])
def test_explicit_hu_review_uses_original_calibrated_values(tmp_path, mono):
    expected = series(tmp_path/'ct', kind=None)
    for path in (tmp_path/'ct').iterdir():
        ds = pydicom.dcmread(path)
        ds.ImageType = ['ORIGINAL', 'PRIMARY', 'AXIAL'] + (['VMI'] if mono else [])
        ds.save_as(path, enforce_file_format=True)
    image = open_series(tmp_path/'ct')
    semantics = image.snapshot.semantics
    assert (semantics.quantity, semantics.unit_code) == ('attenuation', 'HU')
    image.validate(fixture_payload()[0]['components'][0])
    np.testing.assert_array_equal(image.spatial().values, expected)


@pytest.mark.parametrize('kind,unit,modality,reason', [
    ('Material Density', 'mg/mL', 'CT', 'material'),
    ('Material Density', 'HU', 'CT', 'material'),
    (None, 'OD', 'CT', 'OD'),
    (None, 'US', 'PT', 'PT'),
])
def test_explicit_review_cannot_override_incompatible_dicom(tmp_path, kind, unit, modality, reason):
    series(tmp_path/'source', kind=kind, unit=unit)
    for path in (tmp_path/'source').iterdir():
        ds = pydicom.dcmread(path)
        ds.Modality = modality
        ds.save_as(path, enforce_file_format=True)
    image = open_series(tmp_path/'source')
    with pytest.raises(ValueError) as error:
        image.validate(fixture_payload()[0]['components'][0])
    assert reason in str(error.value)
    assert repr(image.snapshot.semantics.quantity) in str(error.value)
    assert repr(image.snapshot.semantics.unit_code) in str(error.value)


@pytest.mark.parametrize('quantity,unit', [
    ('attenuation', 'source_value'), ('mass_density', 'HU'),
    ('mass_density', 'source_value'), ('SUVbw', 'SUVbw'),
])
def test_source_quantity_and_unit_are_checked_together(quantity, unit):
    image = source()
    semantics = ValueSemantics(quantity, unit, unit, ('synthetic source',))
    with pytest.raises(ValueError, match='CT/HU') as error:
        replace(image, snapshot=replace(image.snapshot, semantics=semantics)).validate(fixture_payload()[0]['components'][0])
    assert repr(quantity) in str(error.value) and repr(unit) in str(error.value)


def test_reference_source_shape_against_actual_input_guards():
    image = source()
    component = fixture_payload()[0]['components'][0]
    # Broadcast a single immutable float. Validation only inspects shape and dtype.
    scalar = np.frombuffer(bytes(4), dtype=np.float32)
    def at_shape(z):
        pixels = np.broadcast_to(scalar, (z, 512, 512))
        return replace(image, snapshot=replace(image.snapshot, values=pixels))
    original = at_shape(437)
    assert original.snapshot.values.size == 114_556_928
    assert original.snapshot.values.nbytes == 437 * 1024**2
    original.validate(component)
    for slices in (511, 512, 513, 517, 1024):
        candidate = at_shape(slices)
        candidate.validate(component)
    with pytest.raises(ValueError, match='bounded scalar input'):
        at_shape(1025).validate(component)


def test_mixed_hu_declarations_are_not_reviewed_as_generic_intensity(tmp_path):
    series(tmp_path/'ct', kind=None, unit='HU')
    path = next((tmp_path/'ct').iterdir())
    ds = pydicom.dcmread(path)
    del ds.RescaleType
    ds.save_as(path, enforce_file_format=True)
    image = open_series(tmp_path/'ct')
    with pytest.raises(ValueError, match='consistent applied HU calibration across frames'):
        image.validate(fixture_payload()[0]['components'][0])


def test_explicit_hu_still_requires_compatible_channel_and_geometry(tmp_path):
    series(tmp_path/'ct', kind=None, unit='HU')
    image = open_series(tmp_path/'ct')
    component = fixture_payload()[0]['components'][0]
    bad_affine = np.eye(4)
    bad_affine[0, 1] = .5
    with pytest.raises(ValueError, match='Sheared'):
        replace(image, snapshot=replace(image.snapshot, affine=tuple(bad_affine.flat))).validate(component)
    component['inputs'][0]['channels'][0].update(name='PET', quantity='activity_concentration', unit='Bq/mL')
    with pytest.raises(ValueError, match='PET.*activity_concentration.*Bq/mL'):
        image.validate(component)


def test_mixed_stored_materials_cannot_form_one_image(tmp_path):
    series(tmp_path/'map', kind='IODINE', unit='mg/mL')
    path = next((tmp_path/'map').iterdir())
    ds = pydicom.dcmread(path)
    ds.ImageType = ['DERIVED', 'PRIMARY', 'AXIAL', 'WATER']
    ds.save_as(path, enforce_file_format=True)
    from piriview.imaging.dicom_loader import DicomPixelLoadError
    with pytest.raises(DicomPixelLoadError, match='mixes different materials'):
        open_series(tmp_path/'map')
