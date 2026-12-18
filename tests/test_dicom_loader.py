from __future__ import annotations

from pathlib import Path

from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.sequence import Sequence
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

from piriview.imaging.dicom_loader import discover_dicom_series


def _write_dicom(
    path: Path,
    *,
    study_uid: str,
    series_uid: str,
    sop_uid: str | None = None,
    instance_number: int | None = None,
    z: float | None = None,
    series_number: int = 1,
    description: str = "Test series",
    modality: str = "CT",
    number_of_frames: int = 1,
    enhanced_geometry: bool = False,
) -> str:
    sop_uid = sop_uid or generate_uid()

    file_meta = FileMetaDataset()
    file_meta.MediaStorageSOPClassUID = CTImageStorage
    file_meta.MediaStorageSOPInstanceUID = sop_uid
    file_meta.TransferSyntaxUID = ExplicitVRLittleEndian
    file_meta.ImplementationClassUID = generate_uid()

    ds = FileDataset(
        str(path),
        {},
        file_meta=file_meta,
        preamble=b"\0" * 128,
    )
    ds.SOPClassUID = CTImageStorage
    ds.SOPInstanceUID = sop_uid
    ds.StudyInstanceUID = study_uid
    ds.SeriesInstanceUID = series_uid
    ds.Modality = modality
    ds.SeriesDescription = description
    ds.SeriesNumber = series_number

    if instance_number is not None:
        ds.InstanceNumber = instance_number

    if number_of_frames > 1:
        ds.NumberOfFrames = str(number_of_frames)

    if z is not None and not enhanced_geometry:
        ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        ds.ImagePositionPatient = [0, 0, z]

    if enhanced_geometry:
        shared = Dataset()
        orientation = Dataset()
        orientation.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        shared.PlaneOrientationSequence = Sequence([orientation])
        ds.SharedFunctionalGroupsSequence = Sequence([shared])

        frame = Dataset()
        position = Dataset()
        position.ImagePositionPatient = [0, 0, 12.5 if z is None else z]
        frame.PlanePositionSequence = Sequence([position])
        ds.PerFrameFunctionalGroupsSequence = Sequence([frame])

    ds.save_as(str(path), enforce_file_format=True)
    return sop_uid


def test_discovers_and_groups_multiple_series(tmp_path: Path):
    study_uid = generate_uid()
    series_a = generate_uid()
    series_b = generate_uid()

    _write_dicom(
        tmp_path / "a1.dcm",
        study_uid=study_uid,
        series_uid=series_a,
        instance_number=1,
        z=0,
        series_number=2,
        description="Chest",
    )
    _write_dicom(
        tmp_path / "a2.dcm",
        study_uid=study_uid,
        series_uid=series_a,
        instance_number=2,
        z=1,
        series_number=2,
        description="Chest",
    )
    _write_dicom(
        tmp_path / "b1.dcm",
        study_uid=study_uid,
        series_uid=series_b,
        instance_number=1,
        z=0,
        series_number=5,
        description="Abdomen",
    )
    (tmp_path / "not_dicom.txt").write_text("hello", encoding="utf-8")

    result = discover_dicom_series(tmp_path)

    assert result.series_count == 2
    assert result.scanned_files == 4
    assert result.ignored_files == 1
    assert [item.series_number for item in result.series] == [2, 5]
    assert result.series[0].image_count == 2
    assert result.series[1].image_count == 1


def test_physical_geometry_sort_precedes_instance_number(tmp_path: Path):
    study_uid = generate_uid()
    series_uid = generate_uid()

    _write_dicom(
        tmp_path / "third.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        instance_number=1,
        z=2,
    )
    _write_dicom(
        tmp_path / "first.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        instance_number=30,
        z=0,
    )
    _write_dicom(
        tmp_path / "second.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        instance_number=20,
        z=1,
    )

    series = discover_dicom_series(tmp_path).series[0]
    positions = [item.image_position_patient[2] for item in series.instances]

    assert positions == [0.0, 1.0, 2.0]


def test_instance_number_is_fallback_when_geometry_missing(tmp_path: Path):
    study_uid = generate_uid()
    series_uid = generate_uid()

    _write_dicom(
        tmp_path / "later_name.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        instance_number=2,
    )
    _write_dicom(
        tmp_path / "earlier_name.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        instance_number=1,
    )

    series = discover_dicom_series(tmp_path).series[0]

    assert [item.instance_number for item in series.instances] == [1, 2]


def test_multiframe_and_enhanced_geometry_are_preserved(tmp_path: Path):
    study_uid = generate_uid()
    series_uid = generate_uid()

    _write_dicom(
        tmp_path / "enhanced.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        number_of_frames=7,
        enhanced_geometry=True,
        z=12.5,
    )

    series = discover_dicom_series(tmp_path).series[0]
    instance = series.instances[0]

    assert series.file_count == 1
    assert series.image_count == 7
    assert instance.image_orientation_patient == (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    assert instance.image_position_patient == (0.0, 0.0, 12.5)


def test_duplicate_sop_instance_is_deduplicated(tmp_path: Path):
    study_uid = generate_uid()
    series_uid = generate_uid()
    sop_uid = generate_uid()

    _write_dicom(
        tmp_path / "copy_a.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        sop_uid=sop_uid,
        instance_number=1,
        z=0,
    )
    _write_dicom(
        tmp_path / "copy_b.dcm",
        study_uid=study_uid,
        series_uid=series_uid,
        sop_uid=sop_uid,
        instance_number=1,
        z=0,
    )

    series = discover_dicom_series(tmp_path).series[0]

    assert series.file_count == 1
    assert series.image_count == 1


def test_missing_folder_raises(tmp_path: Path):
    missing = tmp_path / "missing"

    try:
        discover_dicom_series(missing)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("missing folder must raise FileNotFoundError")
