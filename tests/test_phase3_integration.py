from pathlib import Path

import numpy as np

from piriview.app.controller import ViewerController
from piriview.imaging.models import (
    DicomDiscoveryResult,
    DicomInstanceDescriptor,
    DicomSeriesDescriptor,
    LoadedImageDataset,
)
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService


def _series() -> DicomSeriesDescriptor:
    return DicomSeriesDescriptor(
        dataset_id="dicom:test-series",
        study_uid="study",
        series_uid="test-series",
        source_root="C:/study",
        modality="CT",
        description="Axial chest",
        series_number=1,
        instances=(
            DicomInstanceDescriptor(
                path="C:/study/image.dcm",
                sop_instance_uid="sop",
            ),
        ),
    )


def test_assign_series_and_scroll_modify_only_target_cell(monkeypatch, tmp_path: Path):
    descriptor = _series()

    def fake_discovery(folder, recursive=True):
        return DicomDiscoveryResult(
            root_path=str(Path(folder)),
            series=(descriptor,),
            scanned_files=1,
            ignored_files=0,
        )

    loaded = LoadedImageDataset(
        dataset_id=descriptor.dataset_id,
        modality="CT",
        description=descriptor.description,
        volume=np.arange(5 * 4, dtype=np.float32).reshape(5, 2, 2),
        window_center=40.0,
        window_width=400.0,
    )

    monkeypatch.setattr(
        "piriview.imaging.service.discover_dicom_series",
        fake_discovery,
    )
    monkeypatch.setattr(
        "piriview.imaging.service.load_dicom_series",
        lambda series: loaded,
    )

    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    navigation = NavigationService(4)
    controller = ViewerController(navigation, imaging)
    events = []
    controller.subscribe(events.append)

    controller.select_cell(2)
    frame = controller.assign_series_to_cell(descriptor.dataset_id)

    assert frame.slice_index == 2
    assert navigation.state(2).assigned is True
    assert navigation.state(2).slice_index == 2
    assert navigation.state(0).assigned is False
    assert navigation.state(1).assigned is False
    assert navigation.state(3).assigned is False

    controller.step_slice(2, 100)

    assert navigation.state(2).slice_index == 4
    assert navigation.state(0).assigned is False
    assert controller.viewport_frame(2).slice_index == 4
    assert events[-1].topic == "navigation_changed"
    assert events[-1].cell_id == 2


def test_replacing_catalog_clears_stale_navigation_assignments(monkeypatch, tmp_path: Path):
    descriptor = _series()

    def fake_discovery(folder, recursive=True):
        return DicomDiscoveryResult(
            root_path=str(Path(folder)),
            series=(descriptor,),
            scanned_files=1,
            ignored_files=0,
        )

    loaded = LoadedImageDataset(
        dataset_id=descriptor.dataset_id,
        modality="CT",
        description=descriptor.description,
        volume=np.zeros((3, 2, 2), dtype=np.float32),
    )

    monkeypatch.setattr(
        "piriview.imaging.service.discover_dicom_series",
        fake_discovery,
    )
    monkeypatch.setattr(
        "piriview.imaging.service.load_dicom_series",
        lambda series: loaded,
    )

    navigation = NavigationService(4)
    imaging = ImagingService()
    controller = ViewerController(navigation, imaging)

    controller.open_dicom_folder(tmp_path)
    controller.select_cell(1)
    controller.assign_series_to_cell(descriptor.dataset_id, cell_id=1)
    assert navigation.state(1).assigned is True

    controller.open_dicom_folder(tmp_path)

    assert all(
        navigation.state(cell_id).assigned is False
        for cell_id in range(navigation.cell_count)
    )
