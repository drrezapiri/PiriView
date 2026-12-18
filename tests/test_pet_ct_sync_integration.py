import numpy as np
import pydicom
import pytest
from pydicom.uid import generate_uid

from piriview.app.controller import ViewerController
from piriview.core.display import PetColormap
from piriview.navigation.models import ScrollSyncState
from piriview.navigation.service import NavigationService
from sync_fixtures import write_sync_pair


def controller_for_pair(folder, ids, *, cells=5):
    controller = ViewerController(NavigationService(cells))
    controller.open_dicom_folder(folder)
    for cell_id, dataset_id in enumerate(ids):
        controller.assign_series_to_cell(dataset_id, cell_id=cell_id)
        controller.set_scroll_sync_member(cell_id, True)
    controller.set_scroll_sync_enabled(True)
    return controller


@pytest.mark.parametrize("enhanced_pet", [False, True])
def test_different_studies_with_shared_frame_sync_by_position(tmp_path, enhanced_pet):
    ids = write_sync_pair(tmp_path, enhanced_pet=enhanced_pet,
                          pet_options={"study_uid": generate_uid()})
    controller = controller_for_pair(tmp_path, ids)
    assert controller.imaging.series_by_id(ids[0]).study_uid != controller.imaging.series_by_id(ids[1]).study_uid
    assert controller.imaging.loaded_dataset(ids[0]).mpr_geometry.frame_of_reference_uid == (
        controller.imaging.loaded_dataset(ids[1]).mpr_geometry.frame_of_reference_uid)
    controller.apply_ct_window_preset(0, "Lung")
    controller.set_pet_display_range(1, .1, 3.2)
    events = []
    controller.subscribe(events.append)
    for orientation in ("axial", "coronal", "sagittal"):
        controller.set_orientation(0, orientation)
        controller.set_orientation(1, orientation)
        events.clear()
        controller.set_slice(0, 6)
        assert [controller.navigation.state(i).slice_index for i in (0, 1)] == [6, 3]
        assert len(events) == 1 and events[0].payload["sync_skipped"] == ()
        assert controller.scroll_sync_links(0)[0].target is not None
        controller.set_slice(1, 4)
        assert [controller.navigation.state(i).slice_index for i in (0, 1)] == [8, 4]
        assert controller.window_level_for_cell(0) == (-600, 1500)
        assert (controller.navigation.state(1).pet_min, controller.navigation.state(1).pet_max) == (.1, 3.2)


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
@pytest.mark.parametrize("enhanced_ct,enhanced_pet", [(False, False), (False, True),
                                                     (True, False), (True, True)])
def test_real_dicom_grids_scroll_atomically_in_both_directions(tmp_path, orientation, enhanced_ct, enhanced_pet):
    ct_id, pet_id = write_sync_pair(tmp_path, enhanced_ct=enhanced_ct, enhanced_pet=enhanced_pet)
    controller = controller_for_pair(tmp_path, (ct_id, pet_id, ct_id, pet_id))
    other_orientation = "coronal" if orientation == "axial" else "axial"
    for cell_id in (0, 1, 2):
        controller.set_orientation(cell_id, orientation)
    controller.set_orientation(3, other_orientation)
    controller.select_cell(3)  # hovered scroll source must not change active tools
    controller.apply_ct_window_preset(2, "Lung")
    controller.set_pet_display_range(1, .1, 3.2)
    controller.set_pet_colormap(1, PetColormap.RAINBOW)
    controller.select_crosshair(0, 2, 2)
    selection = controller.navigation.crosshair()
    states = controller.navigation.snapshot()["cells"]
    volumes = {i: controller.imaging.loaded_dataset(i).volume.copy() for i in (ct_id, pet_id)}
    observed = []
    controller.subscribe(lambda event: observed.append((event, tuple(
        controller.navigation.state(i).slice_index for i in (0, 1, 2)))))
    controller.set_slice(0, 6)
    assert len(observed) == 1 and observed[0][0].topic == "navigation_changed"
    assert observed[0][1] == (6, 3, 6)
    assert set(observed[0][0].payload["changed_cells"]) == {0, 1, 2}
    assert observed[0][0].payload["sync_skipped"][0][0] == 3
    assert controller.active_cell_id() == 3
    assert controller.navigation.locator_source_cell_id() == 0
    assert controller.navigation.crosshair() == selection
    assert controller.navigation.state(3).snapshot() == states[3]
    assert controller.navigation.state(4).snapshot() == states[4]
    for cell_id in (0, 1, 2):
        state = controller.navigation.state(cell_id).snapshot()
        for field in ("series_index", "orientation", "window_center", "window_width",
                      "pet_min", "pet_max", "pet_colormap", "zoom", "pan"):
            assert state[field] == states[cell_id][field]
    controller.set_slice(1, 4)
    assert [controller.navigation.state(i).slice_index for i in (0, 1, 2)] == [8, 4, 8]
    assert controller.navigation.locator_source_cell_id() == 1
    for dataset_id, original in volumes.items():
        np.testing.assert_array_equal(controller.imaging.loaded_dataset(dataset_id).volume, original)
    assert controller.viewport_frame(1).pet_units == "Bq/mL"


@pytest.mark.parametrize("case,expected", [
    ("missing_frame", "Frame of reference is missing"),
    ("different_frame", "Frames of reference differ"),
    ("different_frame_and_study", "Frames of reference differ"),
    ("other_modality", "supports PET/CT pairs"),
    ("orientation", "same orientation"),
    ("nonparallel", "not parallel"),
    ("short_coverage", "outside target coverage"),
    ("lateral_coverage", "outside target coverage"),
    ("mixed_frame", "valid regular volume geometry"),
    ("missing_spacing", "valid regular volume geometry"),
    ("irregular", "valid regular volume geometry"),
    ("repeated", "valid regular volume geometry"),
])
def test_incompatible_pair_skips_target_and_explains_without_blocking_source(tmp_path, case, expected):
    options = {}
    if case == "missing_frame":
        options["frame_uid"] = ""
    elif case == "different_frame":
        options["frame_uid"] = generate_uid()
    elif case == "different_frame_and_study":
        options["study_uid"] = generate_uid()
        options["frame_uid"] = generate_uid()
    elif case == "other_modality":
        options["modality"] = "MR"
    elif case == "nonparallel":
        a = np.deg2rad(10)
        options["orientation"] = (float(np.cos(a)), 0, float(-np.sin(a)), 0, 1, 0)
    elif case == "short_coverage":
        options.update(shape=(3, 5, 5), origin=(0, 0, 2))
    elif case == "lateral_coverage":
        options["origin"] = (100, 0, 0)
    ids = write_sync_pair(tmp_path, pet_options=options)
    if case in {"mixed_frame", "missing_spacing", "irregular", "repeated"}:
        path = tmp_path / "pet" / "image-2.dcm"  # middle spatial slice
        ds = pydicom.dcmread(path)
        if case == "mixed_frame":
            ds.FrameOfReferenceUID = generate_uid()
        elif case == "missing_spacing":
            del ds.PixelSpacing
        else:
            ds.ImagePositionPatient = [0, 0, 4.5 if case == "irregular" else 2]
        ds.save_as(path, enforce_file_format=True)
    controller = controller_for_pair(tmp_path, ids)
    if case == "orientation":
        controller.set_orientation(1, "coronal")
    before = controller.navigation.state(1).snapshot()
    events = []
    controller.subscribe(events.append)
    controller.set_slice(0, 8)
    assert controller.navigation.state(0).slice_index == 8
    assert controller.navigation.state(1).snapshot() == before
    assert len(events) == 1 and events[0].payload["changed_cells"] == (0,)
    skipped = events[0].payload["sync_skipped"]
    assert len(skipped) == 1 and skipped[0][0] == 1 and expected in skipped[0][1]


def test_out_of_coverage_resumes_on_next_in_range_scroll(tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={"shape": (3, 5, 5), "origin": (0, 0, 2)})
    controller = controller_for_pair(tmp_path, ids)
    controller.set_slice(0, 0)
    assert controller.navigation.state(1).slice_index == 1
    controller.set_slice(0, 2)
    assert controller.navigation.state(1).slice_index == 0
    controller.set_slice(0, 8)
    assert controller.navigation.state(1).slice_index == 0  # no nearest-edge clamping
    controller.set_slice(0, 6)
    assert controller.navigation.state(1).slice_index == 2


def test_layout_eligibility_with_nonprefix_ids_and_no_reveal_jump(tmp_path):
    ct_id, pet_id = write_sync_pair(tmp_path)
    controller = controller_for_pair(tmp_path, (ct_id, pet_id, ct_id, pet_id))
    controller.set_visible_cells((0, 3))
    hidden = [controller.navigation.state(i).snapshot() for i in (1, 2)]
    controller.set_slice(0, 6)
    assert controller.navigation.state(3).slice_index == 3
    assert [controller.navigation.state(i).snapshot() for i in (1, 2)] == hidden
    assert controller.scroll_sync_links(1) == ()
    controller.set_visible_cells((0, 1, 2, 3))
    assert [controller.navigation.state(i).snapshot() for i in (1, 2)] == hidden
    controller.set_slice(0, 6)  # unchanged source still aligns newly visible peers
    assert [controller.navigation.state(i).slice_index for i in range(4)] == [6, 3, 6, 3]
    controller.set_visible_cells((0,))
    before = controller.navigation.snapshot()
    controller.step_slice(3, 1)  # queued hidden gesture is ignored
    assert controller.navigation.snapshot() == before


def test_status_reads_toggles_and_orientation_changes_do_not_navigate(tmp_path):
    ids = write_sync_pair(tmp_path)
    controller = controller_for_pair(tmp_path, ids)
    controller.set_scroll_sync_enabled(False)
    controller.set_slice(0, 8)
    controller.set_slice(1, 0)
    before = controller.navigation.snapshot()["cells"]
    assert controller.scroll_sync_links(0) == ()
    controller.set_scroll_sync_enabled(True)
    for _ in range(3):
        assert controller.scroll_sync_links(0)[0].target.slice_index == 4
    assert controller.navigation.snapshot()["cells"] == before
    controller.step_slice(0, 1)  # clamped source still maps PET
    assert controller.navigation.state(1).slice_index == 4
    controller.set_orientation(1, "coronal")
    controller.set_slice(0, 0)
    controller.set_orientation(1, "axial")
    assert controller.navigation.state(1).slice_index == 4
    controller.step_slice(0, -1)
    assert controller.navigation.state(1).slice_index == 0
    controller.assign_series_to_cell(ids[1], cell_id=1)
    assert controller.navigation.scroll_sync().cell_ids == (0,)
    controller.set_scroll_sync_member(1, True)
    controller.open_dicom_folder(tmp_path)
    assert controller.navigation.scroll_sync() == ScrollSyncState()
