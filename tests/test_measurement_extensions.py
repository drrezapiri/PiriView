"""Physical axes, typed graphics and live scalar probes across saved views."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import numpy as np
import pytest
from piriview.measurements.models import GraphicAnnotation, RoiAnnotation, MeasurementPlane
from piriview.measurements.dimensions import dimensions, _dimensions
from piriview.measurements.projection import label_text
from piriview.preferences.models import MeasurementAppearance
from piriview.core.slab import SlabSettings
from piriview.core.provenance import LEGACY_ATTRIBUTION
from piriview.app.cursor_values import cursor_sample
from piriview.app.oblique import ObliqueWorkspace
from piriview.project import ProjectSerializer
from test_measurements import image_controller
from test_rois import roi_controller, roi
from test_project import save, reload_into, rewrite_archive, rich_workspace
from test_file_import import controller


def polygon(points, plane=None):
    plane = plane or MeasurementPlane((10, 20, 30), (0, 2, 0), (.5, 0, 0), (100, 100))
    return RoiAnnotation("roi", "source", "Polygon", plane,
                         tuple(plane.geometry.patient_point(*p) for p in points))


def test_physical_axes_rectangle_circle_ellipse_rotation_and_translation(roi_controller):
    item = polygon(((0, 0), (0, 8), (3, 8), (3, 0)))  # 4 × 6 mm
    result = dimensions(item)
    assert result.length_mm == pytest.approx(np.sqrt(52))
    assert result.width_mm == pytest.approx(4*np.sqrt(52)/6, rel=1e-7)
    a, b = np.subtract(*result.length_line), np.subtract(*result.width_line)
    assert np.dot(a, b) == pytest.approx(0, abs=1e-8)
    assert np.linalg.norm(a) == pytest.approx(result.length_mm)
    assert np.linalg.norm(b) == pytest.approx(result.width_mm)
    rotated_plane = replace(item.plane, origin=(-14, 80, 52), row_step=(2, 0, 0), column_step=(0, 0, .5))
    rotated = dimensions(polygon(((0, 0), (0, 8), (3, 8), (3, 0)), rotated_plane))
    assert (rotated.length_mm, rotated.width_mm) == pytest.approx((result.length_mm, result.width_mm))
    c = dimensions(roi(roi_controller))
    assert (c.length_mm, c.width_mm) == pytest.approx((8, 8))
    e = dimensions(roi(roi_controller, 'ellipse', end=(16, 20)))
    assert (e.length_mm, e.width_mm) == pytest.approx((16, 8))
    assert dimensions(replace(item, note="same shape", name="Renamed")) is result


def test_perpendicular_width_does_not_bridge_disconnected_regions_or_concavity():
    # Diamond-shaped hull has an exactly horizontal major axis. The middle
    # notch splits its vertical cross section into separate interior intervals.
    plane = MeasurementPlane((0, 0, 0), (0, 1, 0), (1, 0, 0), (100, 100))
    item = polygon(((10, 0), (15, 10), (12, 10), (10, 6), (8, 10), (5, 10), (10, 20)), plane)
    size = dimensions(item)
    assert size.length_mm == pytest.approx(20)
    assert size.width_mm < 10
    # Evaluate a multi-component geometry without fabricating Smart provenance.
    left = tuple(plane.geometry.patient_point(*p) for p in ((9, 0), (11, 0), (11, 2), (9, 2)))
    right = tuple(plane.geometry.patient_point(*p) for p in ((9, 18), (11, 18), (11, 20), (9, 20)))
    multiple = _dimensions("smart", plane, left, (right,))
    assert multiple.length_mm == pytest.approx(np.sqrt(404))
    assert multiple.width_mm < 2.02  # Width remains within one component.


@pytest.mark.parametrize("oblique", [False, True])
def test_graphics_move_cancel_undo_recall_and_project_roundtrip(roi_controller, tmp_path, oblique):
    c = roi_controller
    if oblique:
        planner = ObliqueWorkspace(c, 0)
        planner.set_angles((12, -8, 9))
        planner.commit(0, 0)
    target = c.measurement_tools.target(0)
    centre = tuple((n-1)/2 for n in target.plane.shape)
    before = c.navigation.workspace_snapshot()
    c.measurement_tools.begin(0, *centre, kind="text")
    c.measurements.set_draft_text("Finding", "Review this area\nSecond line")
    assert c.measurements.records() == ()
    c.measurement_tools.finish(0)
    text = c.measurements.records()[0]
    assert isinstance(text, GraphicAnnotation) and len(text.points) == 1
    assert label_text(text, MeasurementAppearance(show_note=False)) == text.note
    c.measurement_tools.begin(0, *centre, text.annotation_id, "body")
    c.measurement_tools.move(0, centre[0]+1, centre[1]+1, finish=True)
    assert c.measurements.records()[0].points != text.points
    c.measurement_tools.undo()
    assert c.measurements.records() == (text,)
    c.measurement_tools.begin(0, *centre, kind="arrow")
    c.measurement_tools.move(0, centre[0]+2, centre[1]+3, finish=True)
    arrow = c.measurements.records()[1]
    assert arrow.kind == "arrow" and "mm" not in label_text(arrow, MeasurementAppearance())
    c.measurement_tools.begin(0, *centre, kind="text")
    c.measurement_tools.cancel()
    assert c.measurements.records() == (text, arrow)
    assert c.navigation.workspace_snapshot() == before
    path = tmp_path/"graphics.piriview"
    document, _ = save(c, path)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == (text, arrow)
    peers = [restored.navigation.context(i) for i in (0, 1, 3)]
    restored.measurement_tools.recall(2, text.annotation_id)
    assert restored.measurement_tools.target(2).plane.coplanar(text.plane)
    assert [restored.navigation.context(i) for i in (0, 1, 3)] == peers


def test_v8_migration_preserves_records_and_rejects_future_graphics(image_controller, tmp_path):
    from test_measurements import draw
    c = image_controller
    item = draw(c)
    path = tmp_path/"legacy8.piriview"
    save(c, path)
    def legacy(m):
        m.update(project_format_version=8)
        m.pop('segment_selection')
        m.pop('three_d_scene')
        for mask in m['masks']:
            for label in mask['labels']: label.pop('locked')
    rewrite_archive(path, legacy)
    assert ProjectSerializer.load(path).measurements == (replace(item, created_by=LEGACY_ATTRIBUTION),)
    rewrite_archive(path, lambda m: m["measurements"][0].update(kind="arrow"))
    with pytest.raises(ValueError, match="legacy annotation"):
        ProjectSerializer.load(path)


@pytest.mark.parametrize("oblique", [False, True])
def test_cursor_values_match_fused_slab_ignore_wl_and_clear_outside(rich_workspace, oblique):
    c, ids, recipe, _ = rich_workspace
    if oblique:
        planner = ObliqueWorkspace(c, 2)
        planner.set_angles((10, -8, 12))
        planner.commit(0, 2)
    c.set_slab(2, SlabSettings("Average", 6))
    frame = c.viewport_frame(2)
    row, column = (n//2 for n in frame.pixels.shape)
    before = c.navigation.workspace_snapshot()
    sample = cursor_sample(c.navigation, c.imaging, 2, row+.1, column+.1)
    assert [s[0] for s in sample.layers] == ["CT", "Overlay"]
    assert sample.layers[0][1] == pytest.approx(frame.pixels[row, column])
    assert sample.layers[1][1] == pytest.approx(frame.overlay_pixels[row, column])
    assert sample.projection == "Average 6 mm · 2D"
    assert c.navigation.workspace_snapshot() == before
    c.navigation.set_window_level(2, 250, 1500)
    assert cursor_sample(c.navigation, c.imaging, 2, row, column) == sample
    assert cursor_sample(c.navigation, c.imaging, 2, -.6, column) is None
    assert cursor_sample(c.navigation, c.imaging, 2, float("nan"), column) is None
    c.set_visible_cells((0,))
    assert cursor_sample(c.navigation, c.imaging, 2, row, column) is None
