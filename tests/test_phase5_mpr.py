import numpy as np
import pytest

from piriview.app.controller import ViewerController
from piriview.imaging.mpr import MprGeometryError
from piriview.navigation.service import NavigationService
from test_mpr_dicom import write_spatial_series


def test_orientation_scroll_window_level_and_reassignment_are_cell_local(tmp_path):
    dataset_id = write_spatial_series(tmp_path)
    controller = ViewerController(NavigationService(4))
    controller.open_dicom_folder(tmp_path)
    controller.select_cell(0)
    controller.assign_series_to_cell(dataset_id, cell_id=0)
    controller.assign_series_to_cell(dataset_id, cell_id=2)
    controller.apply_ct_window_preset(2, "Lung")
    baseline = controller.navigation.state(0).snapshot()
    events = []
    controller.subscribe(events.append)

    assert controller.set_orientation(2, "coronal")
    assert controller.viewport_frame(2).slice_count == 4
    assert controller.viewport_frame(2).slice_index == 2
    assert controller.navigation.context(2)["slice_count"] == 4
    controller.step_slice(2, 100)
    assert controller.viewport_frame(2).slice_index == 3
    assert controller.set_orientation(2, "sagittal")
    assert controller.viewport_frame(2).slice_count == 5
    assert controller.viewport_frame(2).slice_index == 2
    controller.step_slice(2, -100)
    assert controller.viewport_frame(2).slice_index == 0
    controller.adjust_window_level(2, 10, 5)
    assert controller.set_orientation(2, "coronal")
    assert controller.viewport_frame(2).slice_index == 3
    controller.set_orientation(2, "axial")
    assert controller.viewport_frame(2).slice_index == 1
    assert controller.window_level_for_cell(2) == (-610, 1520)
    assert controller.navigation.state(0).snapshot() == baseline
    assert controller.active_cell_id() == 0  # explicit action does not steal selection
    assert all(event.cell_id == 2 for event in events)
    assert not controller.navigation.state(1).assigned
    assert not controller.navigation.state(3).assigned
    controller.reset_window_level(2)
    assert controller.window_level_for_cell(2) == (40, 400)

    # Fresh assignment discards the previous series' orientation memories.
    controller.assign_series_to_cell(dataset_id, cell_id=2)
    controller.set_orientation(2, "coronal")
    assert controller.viewport_frame(2).slice_index == 2
    controller.open_dicom_folder(tmp_path)
    assert all(controller.viewport_frame(i) is None for i in range(4))


def test_invalid_orientation_and_empty_cells_do_not_mutate_navigation(tmp_path):
    controller = ViewerController(NavigationService(4))
    baseline = controller.navigation.snapshot()
    assert not controller.set_orientation(2, "coronal")
    controller.set_slice(2, 4)
    with pytest.raises(ValueError, match="Unsupported"):
        controller.set_orientation(2, "not-a-plane")
    assert controller.navigation.snapshot() == baseline


def test_geometry_rejection_leaves_assigned_cell_and_display_unchanged(tmp_path):
    import pydicom

    dataset_id = write_spatial_series(tmp_path)
    for path in tmp_path.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        del ds.PixelSpacing
        ds.save_as(path, enforce_file_format=True)
    controller = ViewerController(NavigationService(4))
    controller.open_dicom_folder(tmp_path)
    original = controller.assign_series_to_cell(dataset_id, cell_id=2)
    baseline = controller.navigation.snapshot()
    events = []
    controller.subscribe(events.append)
    assert controller.available_orientations(2) == ("axial",)
    with pytest.raises(MprGeometryError, match="PixelSpacing"):
        controller.set_orientation(2, "sagittal")
    assert controller.navigation.snapshot() == baseline
    np.testing.assert_array_equal(controller.viewport_frame(2).pixels, original.pixels)
    assert not events


def test_navigation_owns_orientation_memory_and_clamps_restored_indices():
    navigation = NavigationService(3)
    navigation.assign_series(1, 0, {
        "series_index": 0, "orientation": "axial", "slice": 2,
        "orientation_indices": {"axial": 2, "coronal": 999},
        "window_center": 50, "window_width": 400,
    })
    navigation.set_orientation(1, "coronal", slice_count=4)
    assert navigation.state(1).slice_index == 3
    navigation.set_slice(1, 1)
    navigation.set_orientation(1, "axial", slice_count=3)
    assert navigation.state(1).slice_index == 2
    navigation.set_orientation(1, "coronal", slice_count=4)
    assert navigation.state(1).slice_index == 1
    assert navigation.state(1).window_width == 400
