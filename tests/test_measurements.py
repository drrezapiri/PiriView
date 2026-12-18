"""Physical distances, isolated drafts/history, same-plane projection and source checks."""
from dataclasses import replace
from math import sqrt
import numpy as np
import pytest
from piriview.measurements import DistanceAnnotation, MeasurementPlane, MeasurementService
from piriview.measurements.models import MeasurementTarget
from piriview.measurements.projection import project_distances
from piriview.core.slab import SlabMode, SlabSettings
from piriview.app.oblique import ObliqueWorkspace
from test_file_import import controller, open_images, write_nifti
from test_mpr_dicom import write_spatial_series


PLANE = MeasurementPlane((10, 20, 30), (0, 2, 0), (.5, 0, 0), (4, 5))


def annotation(identity="ruler", plane=PLANE, points=None):
    return DistanceAnnotation(identity, "source", "Distance 1", plane,
        points or (plane.geometry.patient_point(0, 0), plane.geometry.patient_point(3, 4)))


def draw(c, cell=0, start=(0, 0), end=(2, 3)):
    c.select_cell(cell)
    c.measurement_tools.begin(cell, *start)
    c.measurement_tools.move(cell, *end, finish=True)
    return c.measurements.records()[-1]


@pytest.fixture
def image_controller(tmp_path):
    identity = write_spatial_series(tmp_path)
    c = controller()
    c.open_dicom_folder(tmp_path)
    for cell in range(4):
        c.assign_series_to_cell(identity, cell_id=cell)
    return c


def test_distance_uses_anisotropic_physical_geometry_and_validates_records():
    item = annotation()
    assert item.length_mm == pytest.approx(sqrt(40))
    for points in (((0, 0, 0), (0, 0, 0)), ((10, 20, 30), (10, 20, 31)), ((10, 20, 30), (float("nan"), 1, 1))):
        with pytest.raises(ValueError):
            annotation(points=points)
    for row, column in (((0, 0, 0), (1, 0, 0)), ((1, 0, 0), (2, 0, 0))):
        with pytest.raises(ValueError):
            MeasurementPlane((0, 0, 0), row, column, (10, 10))


def test_draft_isolated_one_step_history_cancel_and_redo_branch():
    service = MeasurementService()
    target = MeasurementTarget(2, "source", PLANE, ())
    start, end = annotation().points
    service.begin(target, start)
    for fraction in (.2, .4, .8, 1):
        service.move(tuple(a + fraction * (b-a) for a, b in zip(start, end)))
    assert service.records() == () and not service.can_undo
    service.finish()
    saved = service.records()
    service.begin(target, end, saved[0].annotation_id, 1)
    service.move(PLANE.geometry.patient_point(1, 1))
    assert service.records() == saved
    service.cancel()
    assert service.records() == saved
    service.undo()
    assert not service.records() and service.can_redo and not service.can_undo
    service.redo()
    assert service.records() == saved
    service.delete(saved[0].annotation_id)
    service.undo()
    service.put(replace(saved[0], name="Renamed ruler"))
    assert not service.can_redo
    service.restore(saved)
    assert not service.can_undo and service.selected_id is None


def test_projection_requires_same_source_and_entire_plane_not_only_intersection():
    service = MeasurementService()
    service.put(annotation())
    target = MeasurementTarget(0, "source", PLANE, ())
    assert project_distances(service, target)[0].end == pytest.approx((3, 4))
    assert not project_distances(service, replace(target, source_id="different"))
    assert not project_distances(service, replace(target, plane=replace(PLANE, origin=(10, 20, 30.001))))
    # Both endpoints lie on this second plane, but it represents another reformat.
    tilted = MeasurementPlane(PLANE.origin, (0, 0, 1), (2, 6, 0), (20, 20))
    assert not project_distances(service, replace(target, plane=tilted))
    rotated = MeasurementPlane((12, 20, 30), (.5, 0, 0), (0, -2, 0), (5, 4))
    assert project_distances(service, replace(target, plane=rotated))


@pytest.mark.parametrize("orientation,start,end,length", [
    ("axial", (0, 0), (2, 3), sqrt(16+2.25)),
    ("coronal", (0, 0), (2, 3), sqrt(64+2.25)),
    ("sagittal", (0, 0), (2, 3), 10),
])
def test_native_controller_distance_keeps_nav_and_pixels(image_controller, orientation, start, end, length):
    c = image_controller
    c.set_orientation(0, orientation)
    c.select_cell(0)
    before = c.navigation.workspace_snapshot()
    pixels = c.viewport_frame(0).pixels.copy()
    item = draw(c, start=start, end=end)
    assert item.length_mm == pytest.approx(length)
    assert c.navigation.workspace_snapshot() == before
    np.testing.assert_array_equal(c.viewport_frame(0).pixels, pixels)
    assert c.measurement_tools.overlays(0)
    c.set_slice(0, (c.navigation.state(0).slice_index + 1) % c.viewport_frame(0).slice_count)
    assert not c.measurement_tools.overlays(0)


@pytest.mark.parametrize("change", ["slice", "assign", "hide", "select", "zoom", "slab"])
def test_stale_drag_never_commits_into_changed_cell(image_controller, change):
    c = image_controller
    c.select_cell(0)
    c.measurement_tools.begin(0, 1, 1)
    if change == "slice": c.set_slice(0, 0)
    elif change == "assign": c.assign_series_to_cell(c.series_catalog()[0].dataset_id, cell_id=0)
    elif change == "hide": c.set_visible_cells((2,))
    elif change == "select": c.select_cell(1)
    elif change == "zoom": c.change_view(0, "zoom", steps=1)
    elif change == "slab": c.set_slab(0, SlabSettings(SlabMode.MIP, 8))
    c.measurement_tools.move(0, 2, 3, finish=True)
    assert not c.measurements.records() and c.measurements.draft is None


def test_oblique_distance_background_rejection_and_slab_policy(tmp_path):
    c = controller()
    data = open_images(c, [write_nifti(tmp_path / "image.nii", np.zeros((24, 24, 24), dtype=np.float32))]).descriptors[0]
    c.assign_series_to_cell(data.dataset_id, cell_id=0)
    workspace = ObliqueWorkspace(c, 0)
    workspace.set_angles((23, -17, 12))
    workspace.commit(0, 0)
    target = c.measurement_tools.target(0)
    middle = tuple((n-1)/2 for n in target.plane.shape)
    end = (middle[0] + 2, middle[1] + 3)
    item = draw(c, start=middle, end=end)
    assert item.length_mm == pytest.approx(sqrt(13) * np.linalg.norm(target.plane.row_step))
    c.measurement_tools.begin(0, 0, 0)  # Oblique output padding outside source volume.
    assert c.measurements.draft is None
    c.set_slab(0, SlabSettings(SlabMode.MIP, 8))
    c.measurement_tools.begin(0, *middle)
    assert c.measurements.draft is not None
    c.measurement_tools.move(0, *end, finish=True)
    assert c.measurements.records()[-1].view.display.slab_mode == "MIP"
    assert "MIP 8 mm" in c.measurement_tools.overlays(0)[-1].text


def test_measurement_drafts_do_not_request_resampled_or_display_pixels(image_controller, monkeypatch):
    c = image_controller
    def fail(*args, **kwargs):
        pytest.fail("Measurement edits must not render or resample image pixels")
    monkeypatch.setattr(c, "viewport_frame", fail)
    monkeypatch.setattr(c.imaging, "slab_plane", fail)
    draw(c)
    c.measurement_tools.undo()
    c.measurement_tools.redo()
    assert c.measurement_tools.overlays(0)


@pytest.mark.parametrize("calibrated", [True, False])
def test_single_frame_requires_real_geometry_and_round_trips(tmp_path, calibrated):
    import pydicom
    source = tmp_path / "source"
    identity = write_spatial_series(source)
    paths = sorted(source.glob("*.dcm"))
    for path in paths[1:]:
        path.unlink()
    if not calibrated:
        ds = pydicom.dcmread(paths[0])
        del ds.PixelSpacing
        ds.save_as(paths[0], enforce_file_format=True)
    c = controller()
    c.open_dicom_folder(source)
    c.assign_series_to_cell(identity, cell_id=0)
    assert c.imaging.load_reference(identity).mpr_geometry is None
    if not calibrated:
        assert c.measurement_tools.target(0) is None
        c.measurement_tools.begin(0, 0, 0)
        assert c.measurements.draft is None
        return
    saved = draw(c)
    assert saved.length_mm == pytest.approx(sqrt(16 + 2.25))
    destination = tmp_path / "single.piriview"
    from test_project import save
    document, resolver = save(c, destination)
    staged = c.prepare_project(document, resolver)
    assert staged.measurements.records() == (saved,)
