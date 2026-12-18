from pathlib import Path

from piriview.app.controller import ViewerController
from piriview.imaging.models import (
    DicomDiscoveryResult,
    DicomInstanceDescriptor,
    DicomSeriesDescriptor,
)
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService


def _series(dataset_id: str, series_number: int) -> DicomSeriesDescriptor:
    return DicomSeriesDescriptor(
        dataset_id=dataset_id,
        study_uid="study",
        series_uid=dataset_id,
        source_root="C:/study",
        modality="CT",
        description=f"Series {series_number}",
        series_number=series_number,
        instances=(
            DicomInstanceDescriptor(
                path=f"C:/{dataset_id}.dcm",
                sop_instance_uid=f"sop-{dataset_id}",
            ),
        ),
    )


def test_imaging_service_replaces_catalog(monkeypatch, tmp_path: Path):
    first = _series("dicom:first", 1)
    second = _series("dicom:second", 2)
    calls = []

    def fake_discovery(folder, recursive=True):
        calls.append((Path(folder), recursive))
        series = (first,) if len(calls) == 1 else (second,)
        return DicomDiscoveryResult(
            root_path=str(Path(folder)),
            series=series,
            scanned_files=1,
            ignored_files=0,
        )

    monkeypatch.setattr(
        "piriview.imaging.service.discover_dicom_series",
        fake_discovery,
    )

    service = ImagingService()
    service.discover_dicom_folder(tmp_path)
    assert service.series() == (first,)
    assert service.series_by_id(first.dataset_id) is first

    service.discover_dicom_folder(tmp_path)
    assert service.series() == (second,)
    assert service.series_by_id(first.dataset_id) is None
    assert service.series_by_id(second.dataset_id) is second


def test_controller_emits_dataset_change_without_owning_catalog(monkeypatch, tmp_path: Path):
    discovered = _series("dicom:test", 3)

    def fake_discover(self, folder, recursive=True):
        self._series_by_id = {discovered.dataset_id: discovered}
        self._ordered_ids = [discovered.dataset_id]
        return DicomDiscoveryResult(
            root_path=str(Path(folder)),
            series=(discovered,),
            scanned_files=1,
            ignored_files=0,
        )

    monkeypatch.setattr(ImagingService, "discover_dicom_folder", fake_discover)

    imaging = ImagingService()
    controller = ViewerController(NavigationService(4), imaging)
    events = []
    controller.subscribe(events.append)

    result = controller.open_dicom_folder(tmp_path)

    assert result.series_count == 1
    assert controller.series_catalog() == (discovered,)
    assert events[-1].topic == "datasets_changed"
    assert events[-1].payload["series_count"] == 1
    assert events[-1].payload["image_count"] == 1
