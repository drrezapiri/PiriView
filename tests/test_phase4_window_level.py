import numpy as np
import pytest

from piriview.app.controller import ViewerController
from piriview.imaging.models import DicomInstanceDescriptor, DicomSeriesDescriptor, LoadedImageDataset
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService
from piriview.rendering.window_level import (
    ct_window_preset,
    default_window_level,
    preset_name_for_window,
)


def _ct_controller():
    descriptor = DicomSeriesDescriptor(
        dataset_id="dicom:ct",
        study_uid="study",
        series_uid="ct",
        source_root="C:/study",
        modality="CT",
        description="CT",
        series_number=1,
        instances=(
            DicomInstanceDescriptor(
                path="C:/study/ct.dcm",
                sop_instance_uid="sop-ct",
            ),
        ),
    )
    loaded = LoadedImageDataset(
        dataset_id=descriptor.dataset_id,
        modality="CT",
        description="CT",
        volume=np.arange(48, dtype=np.float32).reshape(3, 4, 4),
        window_center=40.0,
        window_width=400.0,
    )

    imaging = ImagingService()
    imaging._series_by_id = {descriptor.dataset_id: descriptor}
    imaging._ordered_ids = [descriptor.dataset_id]
    imaging._loaded_by_id = {descriptor.dataset_id: loaded}
    controller = ViewerController(NavigationService(4), imaging)
    return controller, descriptor.dataset_id


def test_ct_presets_preserve_donor_values_and_aliases():
    lung = ct_window_preset("Lung")
    assert (lung.center, lung.width) == (-600.0, 1500.0)

    bone = ct_window_preset("Bone")
    assert (bone.center, bone.width) == (300.0, 2000.0)

    assert ct_window_preset("Soft Tissue").center == 50.0
    assert ct_window_preset("Soft Tissue").width == 400.0
    abdomen = ct_window_preset("Abdomen")
    soft_tissue = ct_window_preset("Soft Tissue")
    assert (abdomen.center, abdomen.width) == (soft_tissue.center, soft_tissue.width)

    assert ct_window_preset("Brain").center == 40.0
    assert ct_window_preset("Brain").width == 80.0
    cns = ct_window_preset("CNS")
    brain = ct_window_preset("Brain")
    assert (cns.center, cns.width) == (brain.center, brain.width)

    assert preset_name_for_window(50.0, 400.0) == "Soft Tissue"
    assert preset_name_for_window(40.0, 80.0) == "Brain"


def test_default_window_prefers_dicom_then_uses_robust_fallback():
    values = np.arange(101, dtype=np.float32)
    assert default_window_level(
        values,
        preferred_center=40.0,
        preferred_width=400.0,
    ) == (40.0, 400.0)

    center, width = default_window_level(values)
    assert center == pytest.approx(50.0)
    assert width == pytest.approx(98.0)


def test_window_level_is_authoritative_and_independent_per_cell():
    controller, dataset_id = _ct_controller()

    controller.select_cell(0)
    controller.assign_series_to_cell(dataset_id, cell_id=0)
    controller.assign_series_to_cell(dataset_id, cell_id=1)

    assert controller.window_level_for_cell(0) == (40.0, 400.0)
    assert controller.window_level_for_cell(1) == (40.0, 400.0)

    assert controller.apply_ct_window_preset(0, "Lung")
    assert controller.window_level_for_cell(0) == (-600.0, 1500.0)
    assert controller.window_level_for_cell(1) == (40.0, 400.0)
    frame = controller.viewport_frame(0)
    assert frame is not None
    assert (frame.window_center, frame.window_width) == (-600.0, 1500.0)

    assert controller.adjust_window_level(0, 10.0, 5.0)
    assert controller.window_level_for_cell(0) == (-610.0, 1520.0)
    assert controller.window_level_for_cell(1) == (40.0, 400.0)

    assert controller.reset_window_level(0)
    assert controller.window_level_for_cell(0) == (40.0, 400.0)


def test_empty_cell_is_not_a_window_level_target():
    navigation = NavigationService(4)
    with pytest.raises(ValueError):
        navigation.set_window_level(2, 40.0, 400.0)

    controller, _ = _ct_controller()
    assert controller.adjust_window_level(2, 5.0, 5.0) is False
    assert controller.reset_window_level(2) is False
