from dataclasses import replace

import numpy as np
import pydicom
import pytest
from pydicom.uid import generate_uid

from piriview import __version__
from piriview.imaging.diagnostics import describe_series
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.service import ImagingService
from piriview.imaging.synchronization import SliceMatchReason
from sync_fixtures import write_sync_pair
from test_pet_ct_sync_integration import controller_for_pair


@pytest.mark.parametrize("enhanced", [False, True])
def test_header_only_details_do_not_load_pixels_or_include_identity(tmp_path, monkeypatch, enhanced):
    ids = write_sync_pair(tmp_path, enhanced_pet=enhanced)
    for path in (tmp_path / "pet").glob("*.dcm"):
        ds = pydicom.dcmread(path)
        ds.PatientName, ds.PatientID = "Private^Person", "secret-patient-id"
        ds.PatientBirthDate, ds.AccessionNumber = "19801231", "secret-accession"
        ds.save_as(path, enforce_file_format=True)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    read = pydicom.dcmread
    calls = []

    def header_only(*args, **kwargs):
        assert kwargs["stop_before_pixels"] is True
        assert "PatientName" not in kwargs["specific_tags"]
        calls.append(args)
        return read(*args, **kwargs)

    def forbidden(*args, **kwargs):
        pytest.fail("Details must not decode or load pixels")

    monkeypatch.setattr(pydicom, "dcmread", header_only)
    monkeypatch.setattr("piriview.imaging.service.load_dicom_series", forbidden)
    monkeypatch.setattr(pydicom.dataset.Dataset, "pixel_array", property(forbidden))
    details = imaging.series_diagnostics(ids[1])
    text = str(details.fields)
    for private in ("Private^Person", "secret-patient-id", "19801231", "secret-accession", str(tmp_path)):
        assert private not in text
    assert len(calls) == 1
    assert imaging.loaded_dataset(ids[1]) is None
    assert dict(details.fields)["Pixels loaded"] == "False"
    assert dict(details.fields)["SeriesInstanceUID"] == ids[1].removeprefix("dicom:")
    assert "Assign this series" in text


@pytest.mark.parametrize("enhanced", [False, True])
def test_loaded_details_use_sorted_frame_geometry_and_actual_spacing(tmp_path, enhanced):
    ids = write_sync_pair(tmp_path, enhanced_pet=enhanced)
    controller = controller_for_pair(tmp_path, ids)
    loaded = controller.imaging.loaded_dataset(ids[1])
    fields = dict(controller.imaging.series_diagnostics(ids[1]).fields)
    assert fields["Header.SliceThickness"] == "99"
    assert fields["Volume shape (slice, row, column)"] == "[5, 5, 5]"
    assert fields["Loaded frame 1 position (mm)"] == "[0, 0, 0]"
    assert fields["Loaded frame 3 position (mm)"] == "[0, 0, 4]"
    assert fields["Loaded frame 5 position (mm)"] == "[0, 0, 8]"
    assert fields["Projected adjacent steps min/median/max (mm)"] == "[2, 2, 2]"
    assert fields["Regular volume validation"] == "Passed"
    assert fields["PET source units"] == "Bq/mL"
    assert controller.imaging.loaded_dataset(ids[1]) is loaded
    if enhanced:
        assert fields["Header.ImagePositionPatient"] == "(missing)"
        assert fields["Header.NumberOfFrames"] == "5"


@pytest.mark.parametrize("defect", ["missing_position", "nonfinite", "irregular", "mixed_frame", "orientation"])
def test_invalid_geometry_reports_exact_validation_failure(tmp_path, defect):
    ids = write_sync_pair(tmp_path)
    controller = controller_for_pair(tmp_path, ids)
    loaded = controller.imaging.loaded_dataset(ids[1])
    frames = list(loaded.frame_geometries)
    changes = {
        "missing_position": {"position": None},
        "nonfinite": {"position": (0, 0, float("nan"))},
        "irregular": {"position": (0, 0, 4.25)},
        "mixed_frame": {"frame_of_reference_uid": generate_uid()},
        "orientation": {"orientation": (0, 1, 0, -1, 0, 0)},
    }
    frames[2] = replace(frames[2], **changes[defect])
    invalid = LoadedImageDataset(loaded.dataset_id, loaded.modality, loaded.description,
                                 loaded.volume, frame_geometries=tuple(frames))
    fields = dict(describe_series(controller.imaging.series_by_id(ids[1]), invalid).fields)
    assert invalid.mpr_geometry is None
    assert fields["Regular volume validation"] == invalid.mpr_unavailable_reason
    if defect in {"missing_position", "nonfinite"}:
        assert fields["Frames with valid position/orientation/spacing"] == "4"
    elif defect == "mixed_frame":
        assert fields["Loaded FrameOfReferenceUID distinct values"] == "2"
    elif defect == "irregular":
        assert fields["Projected adjacent steps min/median/max (mm)"] == "[1.75, 2, 2.25]"


def test_missing_source_file_preserves_cached_geometry_without_leaking_path(tmp_path):
    ids = write_sync_pair(tmp_path)
    controller = controller_for_pair(tmp_path, ids)
    for path in (tmp_path / "pet").glob("*.dcm"):
        path.unlink()
    report = controller.series_details_report(ids[1])
    assert "Unavailable (FileNotFoundError)" in report
    assert "Volume spacing (slice, row, column; mm): [2, 2, 2]" in report
    assert str(tmp_path) not in report
    assert "Current scroll plan: linked" in report


@pytest.mark.parametrize("different_frame", [False, True])
def test_report_contains_both_directions_and_preserves_all_state(tmp_path, monkeypatch, different_frame):
    options = {"frame_uid": generate_uid()} if different_frame else {}
    ids = write_sync_pair(tmp_path, pet_options=options)
    controller = controller_for_pair(tmp_path, (*ids, ids[0], ids[1]))
    controller.apply_ct_window_preset(0, "Lung")
    controller.set_pet_display_range(1, .1, 2)
    controller.select_crosshair(0, 2, 3)
    controller.select_cell(3)
    before = controller.navigation.snapshot()
    arrays = {i: controller.imaging.loaded_dataset(i).volume.copy() for i in ids}
    cached = {i: controller.imaging.loaded_dataset(i) for i in ids}
    events = []
    controller.subscribe(events.append)

    def forbidden(*args, **kwargs):
        pytest.fail("Report must use already loaded volumes")

    monkeypatch.setattr("piriview.imaging.service.load_dicom_series", forbidden)
    report = controller.series_details_report(ids[1])
    assert report.startswith(f"PiriView {__version__}")
    assert "Selected list item: Series 1" in report
    assert report.count("=== Series ") == 2
    assert report.index("SeriesDescription: Synthetic PT") < report.index("SeriesDescription: Synthetic CT")
    assert "View 1 -> View 2: eligible" in report
    assert "View 2 -> View 1: eligible" in report
    reason = SliceMatchReason.DIFFERENT_FRAME if different_frame else SliceMatchReason.MATCHED
    assert report.count(f"Pair check: {reason.value}") == 8
    assert controller.navigation.snapshot() == before
    assert events == []
    for dataset_id in ids:
        assert controller.imaging.loaded_dataset(dataset_id) is cached[dataset_id]
        np.testing.assert_array_equal(cached[dataset_id].volume, arrays[dataset_id])


def test_ineligible_views_are_explicit_and_nonprefix_visibility_is_respected(tmp_path):
    ids = write_sync_pair(tmp_path)
    controller = controller_for_pair(tmp_path, (*ids, ids[0], ids[1]))
    controller.navigation.set_visible_cells((0, 3))
    controller.set_scroll_sync_member(3, False)
    report = controller.series_details_report(ids[0])
    assert "View 1 -> View 2: target hidden" in report
    assert "View 1 -> View 4: target excluded" in report
    assert "View 3 -> View 1: source hidden" in report
    assert "Current scroll plan: linked" not in report
    assert "Pair check: Patient position matched" in report
    controller.set_scroll_sync_enabled(False)
    assert "View 1 -> View 4: sync off, target excluded" in controller.series_details_report(ids[0])


def test_report_explains_directional_coverage_and_orientation(tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"shape": (3, 5, 5), "origin": (0, 0, 2)})
    controller = controller_for_pair(tmp_path, ids)
    controller.set_slice(0, 0)
    report = controller.series_details_report(ids[0])
    assert "Pair check: Source plane centre is outside target coverage" in report
    assert "Pair check: Patient position matched" in report
    controller.set_orientation(1, "coronal")
    report = controller.series_details_report(ids[0])
    assert report.count("Pair check: Select the same orientation in both views") == 2


def test_unassigned_selected_series_and_metadata_only_views_remain_unloaded(tmp_path):
    ids = write_sync_pair(tmp_path)
    controller = controller_for_pair(tmp_path, ())
    report = controller.series_details_report(ids[0])
    assert "Assign both series to viewports" in report
    for cell_id, dataset_id in enumerate(ids):
        controller.navigation.assign_series(cell_id, cell_id, {"dataset_id": dataset_id})
        controller.set_scroll_sync_member(cell_id, True)
    report = controller.series_details_report(ids[0])
    assert report.count("Pair check: unavailable") == 2
    assert all(controller.imaging.loaded_dataset(i) is None for i in ids)
