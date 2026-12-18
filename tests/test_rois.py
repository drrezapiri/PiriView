"""Manual ROIs: physical geometry, projection values, editing and persistence."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import json
from math import pi
import numpy as np
import pytest
from piriview.core.slab import SlabSettings, SlabMode
from piriview.core.display import PetDisplay
from piriview.measurements.models import RoiAnnotation, MeasurementPlane, MeasurementDisplay, MeasurementView
from piriview.measurements.roi import analytic_area, rasterize, outline
from piriview.measurements.geometry import contains_annotation, validate_measurement_sources
from piriview.measurements.projection import label_text
from piriview.preferences.models import MeasurementAppearance
from piriview.project import ProjectSerializer
from test_file_import import controller, open_images, write_nifti
from test_measurements import draw, image_controller
from test_measurement_interactions import oblique_ruler
from test_project import save, reload_into, rewrite_archive, rich_workspace


@pytest.fixture
def roi_controller(tmp_path):
    c = controller()
    x, y, z = np.mgrid[:32, :32, :16]
    values = (x+10*y+100*z).astype(np.float32)
    descriptor = open_images(c, [write_nifti(tmp_path/'ramp.nii', values, np.diag([.5, 2., 3., 1.]))]).descriptors[0]
    for cell in range(4):
        c.assign_series_to_cell(descriptor.dataset_id, cell_id=cell)
    c.select_cell(0)
    return c


def roi(c, kind='circle', start=(12, 12), end=(12, 20), cell=0):
    c.select_cell(cell)
    c.measurement_tools.begin(cell, *start, kind=kind)
    if kind in ('polygon', 'freehand'):
        for point in ((12, 20), (16, 20), (16, 12)):
            if kind == 'polygon':
                c.measurement_tools.polygon_vertex(cell, *point)
            else:
                c.measurement_tools.move(cell, *point)
        c.measurement_tools.finish(cell)
    else:
        c.measurement_tools.move(cell, *end, finish=True)
    return c.measurements.records()[-1]


def test_circle_is_physical_with_anisotropic_pixel_centres(roi_controller):
    c = roi_controller
    item = roi(c)
    assert analytic_area(item) == pytest.approx(pi*16)
    coordinates = np.array([item.plane.geometry.pixel_coordinates(p)[:2] for p in outline(item)])
    assert np.ptp(coordinates[:, 0]) == pytest.approx(4)  # row spacing 2 mm
    assert np.ptp(coordinates[:, 1]) == pytest.approx(16)  # column spacing .5 mm
    region, actual = rasterize(item)
    rr, cc = np.mgrid[:32, :32]
    expected = ((rr-12)*2)**2 + ((cc-12)*.5)**2 <= 16
    full = np.zeros((32, 32), bool)
    full[region] = actual
    np.testing.assert_array_equal(full, expected)
    stats = c.measurement_tools.statistics.get(item)
    values = c.viewport_frame(0).pixels[expected]
    assert stats.area_mm2 == int(expected.sum())  # pixel area = 1 mm²
    assert stats.mean == pytest.approx(values.mean())
    assert stats.standard_deviation == pytest.approx(values.std())
    assert stats.units == 'source values'  # Filename/modality cannot assign HU.


@pytest.mark.parametrize('kind', ['ellipse', 'polygon', 'freehand'])
def test_roi_kinds_keep_vertices_area_and_original_intensities(roi_controller, kind):
    c = roi_controller
    item = roi(c, kind, end=(16, 20))
    if kind == 'ellipse':
        assert analytic_area(item) == pytest.approx(pi*8*4)
    else:
        assert analytic_area(item) == pytest.approx(32)
    assert contains_annotation(c.imaging.load_reference(item.source_id), item)
    stats = c.measurement_tools.statistics.get(item)
    c.navigation.set_window_level(0, 400, 25)
    assert c.measurement_tools.statistics.get(item) is stats
    assert c.measurements.records() == (item,)
    text = label_text(item, MeasurementAppearance(show_min=True, show_max=True, show_count=True), c.measurement_tools.statistics)
    assert all(part in text for part in ('Area', 'Mean', 'SD', 'Min', 'Max', 'Pixels'))


@pytest.mark.parametrize('mode', [SlabMode.MIP, SlabMode.MINIP, SlabMode.AVERAGE])
def test_slab_roi_samples_the_displayed_projection_and_recalls_its_settings(roi_controller, mode, tmp_path):
    c = roi_controller
    settings = SlabSettings(mode, 9)
    c.set_slab(0, settings)
    c.navigation.set_window_level(0, 123, 456)
    item = roi(c)
    projection = c.viewport_frame(0).pixels
    region, mask = rasterize(item)
    stats = c.measurement_tools.statistics.get(item)
    assert stats.mean == pytest.approx(projection[region][mask].mean())
    assert f'{mode.value} 9 mm · 2D' in c.measurement_tools.overlays(0)[0].text
    c.set_scroll_sync_enabled(True)
    c.set_scroll_sync_member(0, True)
    c.set_scroll_sync_member(2, True)
    c.select_cell(2)
    before = c.navigation.workspace_snapshot()
    c.measurement_tools.recall(2, item.annotation_id)
    after = c.navigation.workspace_snapshot()
    assert all(after['cells'][i] == before['cells'][i] for i in (0, 1, 3))
    assert c.navigation.slab_settings(2) == settings
    assert c.navigation.context(2)['window_center'] == 123
    assert c.navigation.context(2)['window_width'] == 456
    path = tmp_path/'projection.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    saved = restored.measurements.records()[0]
    assert saved == item
    assert restored.measurement_tools.statistics.get(saved) == stats


def test_display_snapshots_for_rulers_and_legacy_migration(image_controller, tmp_path):
    c = image_controller
    c.navigation.set_window_level(0, 111, 333)
    c.set_slab(0, SlabSettings(SlabMode.MIP, 8))
    item = draw(c)
    assert item.view.display == MeasurementDisplay(111, 333, 'MIP', 8)
    c.navigation.set_window_level(0, 1, 2)
    c.set_slab(0, SlabSettings())
    c.measurement_tools.recall(0, item.annotation_id)
    assert c.navigation.context(0)['window_width'] == 333
    assert c.navigation.slab_settings(0) == SlabSettings(SlabMode.MIP, 8)
    path = tmp_path/'legacy.piriview'
    save(c, path)
    def make_old(m):
        m['project_format_version'] = 5
        m.pop('segment_selection')
        m.pop('three_d_scene')
        for mask in m['masks']:
            for label in mask['labels']: label.pop('locked')
        m['measurements'][0]['view'].pop('display')
        m['measurements'][0]['view'].pop('fusion')
        m['measurements'][0].pop('extra_contours')
        m['measurements'][0].pop('analysis')
    rewrite_archive(path, make_old)
    restored = controller()
    reload_into(restored, path)
    legacy = restored.measurements.records()[0]
    assert legacy.view.display is None
    restored.navigation.set_window_level(0, 5, 9)
    restored.measurement_tools.recall(0, legacy.annotation_id)
    assert restored.navigation.context(0)['window_width'] == 9
    assert restored.navigation.slab_settings(0).mode == SlabMode.OFF


def test_geometry_edit_updates_snapshot_but_label_and_note_edits_keep_it(roi_controller):
    c = roi_controller
    item = roi(c)
    c.navigation.set_window_level(0, 12, 34)
    c.set_slab(0, SlabSettings(SlabMode.MIP, 6))
    c.measurement_tools.begin(0, 14, 14, item.annotation_id, 'label', (14, 14))
    c.measurement_tools.move(0, 15, 15, finish=True)
    labelled = c.measurements.get(item.annotation_id)
    assert labelled.view == item.view and labelled.points == item.points
    c.measurement_tools.begin(0, 12, 12, item.annotation_id, 'body')
    c.measurement_tools.move(0, 14, 14, finish=True)
    moved = c.measurements.get(item.annotation_id)
    assert analytic_area(moved) == pytest.approx(analytic_area(item))
    assert moved.view.display.window_width == 34 and moved.view.display.slab_mode == 'MIP'
    assert moved.label_position != labelled.label_position
    c.measurement_tools.undo()
    assert c.measurements.get(item.annotation_id) == labelled


def test_curved_roi_bounds_reject_clipping_and_whole_moves_clamp(roi_controller):
    c = roi_controller
    c.measurement_tools.begin(0, 0, 0, kind='circle')
    c.measurement_tools.move(0, 0, 8, finish=True)
    assert not c.measurements.records()  # Centre and edge inside is not sufficient.
    item = roi(c)
    c.measurement_tools.begin(0, 12, 12, item.annotation_id, 'body')
    c.measurement_tools.move(0, 31, 31, finish=True)
    moved = c.measurements.records()[0]
    assert moved.points != item.points
    assert contains_annotation(c.imaging.load_reference(item.source_id), moved)
    assert analytic_area(moved) == pytest.approx(analytic_area(item))


def test_polygon_draft_anchor_undo_and_cancel_are_not_history(roi_controller):
    c = roi_controller
    c.measurement_tools.polygon_vertex(0, 12, 12)
    c.measurement_tools.polygon_vertex(0, 12, 20)
    c.measurement_tools.polygon_vertex(0, 16, 20)
    c.measurement_tools.remove_vertex()
    assert len(c.measurements.draft.points) == 2
    assert not c.measurements.can_undo and not c.measurements.records()
    c.measurement_tools.finish(0)
    assert not c.measurements.records()
    c.measurement_tools.polygon_vertex(0, 12, 12)
    c.navigation.set_window_level(0, 4, 8)
    c.measurement_tools.move(0, 14, 14)
    assert c.measurements.draft is None  # W/L changing in mid-gesture cancels snapshot.


def test_roi_renaming_reordering_and_deletion_roundtrip(roi_controller, tmp_path):
    c = roi_controller
    items = [roi(c, kind, end=(12, 20) if kind == 'circle' else (16, 20)) for kind in ('circle', 'ellipse', 'polygon', 'freehand')]
    c.measurements.edit_text(items[1].annotation_id, 'Target lesion', 'Reviewed')
    edited = c.measurements.get(items[1].annotation_id)
    c.measurements.reorder(edited.annotation_id, -1)
    assert c.measurements.records()[0] == edited
    c.measurements.undo()
    assert c.measurements.records()[1] == edited
    c.measurements.redo()
    c.measurements.delete(items[0].annotation_id)
    expected = c.measurements.records()
    path = tmp_path/'rois.piriview'
    document, resolver = save(c, path)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    restored = controller()
    reload_into(restored, path, document, resolver)
    assert restored.measurements.records() == expected
    assert all(a.points == b.points for a, b in zip(restored.measurements.records(), expected))
    assert restored.measurement_tools.statistics.get(expected[0]) == c.measurement_tools.statistics.get(expected[0])


@pytest.mark.parametrize('damage', ['unknown_kind', 'snapshot', 'slab', 'grid', 'legacy_roi'])
def test_bad_roi_projects_fail_without_changing_live_workspace(roi_controller, tmp_path, damage):
    c = roi_controller
    item = roi(c)
    expected = c.measurements.records(), c.navigation.workspace_snapshot()
    path = tmp_path/'bad.piriview'
    save(c, path)
    def corrupt(m):
        record = m['measurements'][0]
        if damage == 'unknown_kind': record['kind'] = 'future_smart_roi'
        elif damage == 'snapshot': record['view']['display'] = None
        elif damage == 'slab': record['view']['display']['slab_thickness_mm'] = -4
        elif damage == 'grid': record['view']['slice_index'] += 1
        elif damage == 'legacy_roi': m['project_format_version'] = 5
    rewrite_archive(path, corrupt)
    with pytest.raises((ValueError, TypeError)):
        doc, resolver = c.read_project(path)
        c.prepare_project(doc, resolver)
    assert (c.measurements.records(), c.navigation.workspace_snapshot()) == expected


def test_oblique_roi_uses_its_saved_sampling_grid(oblique_ruler, tmp_path):
    c, ruler = oblique_ruler
    centre = tuple((n-1)/2 for n in ruler.plane.shape)
    item = roi(c, start=centre, end=(centre[0], centre[1]+2))
    validate_measurement_sources(c.imaging, (item,))
    stats = c.measurement_tools.statistics.get(item)
    assert stats.mean == 0 and stats.area_mm2 > 0
    save(c, tmp_path/'oblique.piriview')
    restored = controller()
    reload_into(restored, tmp_path/'oblique.piriview')
    assert restored.measurement_tools.statistics.get(restored.measurements.records()[-1]) == stats


def test_fusion_statistics_are_ct_and_pet_recall_preserves_pet_range(rich_workspace):
    c, ids, recipe, ui = rich_workspace
    c.set_visible_cells((0, 1, 2, 3))
    c.set_slab(0, SlabSettings())
    item = roi(c, start=(3, 3), end=(3, 4))
    assert item.source_id == ids[0]
    stats = c.measurement_tools.statistics.get(item)
    region, mask = rasterize(item)
    assert stats.mean == pytest.approx(c.viewport_frame(0).pixels[region][mask].mean())
    c.navigation.set_pet_display(1, PetDisplay(2, 7, 'Rainbow'))
    pet = draw(c, 1, (2, 2), (3, 3))
    c.navigation.set_pet_display(1, PetDisplay(0, 10, 'Hot'))
    c.measurement_tools.recall(1, pet.annotation_id)
    assert c.navigation.pet_display(1) == PetDisplay(2, 7, 'Rainbow')


def test_concave_polygon_samples_pixel_centres_with_even_odd_fill():
    plane = MeasurementPlane((0, 0, 0), (0, 2, 0), (.5, 0, 0), (9, 9))
    vertices = ((1, 1), (1, 7), (3, 7), (3, 3), (7, 3), (7, 1))
    item = RoiAnnotation('roi', 'source', 'Concave', plane, tuple(plane.geometry.patient_point(*p) for p in vertices))
    region, mask = rasterize(item)
    actual = np.zeros((9, 9), bool)
    actual[region] = mask
    expected = np.zeros((9, 9), bool)
    expected[1:4, 1:8] = True
    expected[1:8, 1:4] = True
    np.testing.assert_array_equal(actual, expected)


def test_nonfinite_values_are_excluded_from_statistics_but_not_area(tmp_path):
    values = np.full((32, 32, 16), 17., np.float32)
    values[12, 12, :] = np.nan
    values[13, 12, :] = np.inf
    c = controller()
    identity = open_images(c, [write_nifti(tmp_path/'finite.nii', values)]).descriptors[0].dataset_id
    c.assign_series_to_cell(identity, cell_id=0)
    item = roi(c, end=(12, 16))
    stats = c.measurement_tools.statistics.get(item)
    assert stats.mean == 17 and stats.standard_deviation == 0
    assert stats.finite_count == stats.count-2
    assert stats.area_mm2 == stats.count
    assert 'Finite' in c.measurement_tools.overlays(0)[0].text


def test_segmentation_canvas_has_area_without_invented_intensities(tmp_path):
    from piriview.app.importing import ImportChoice, ImportRole
    c = controller()
    scan = c.scan_import([write_nifti(tmp_path/'mask.nii', np.ones((32, 32, 16), np.uint8))])
    prepared = c.prepare_import(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION),), replace_workspace=True)
    c.commit_import(prepared)
    c.assign_series_to_cell(c.series_catalog()[0].dataset_id, cell_id=0)
    item = roi(c, end=(12, 16))
    stats = c.measurement_tools.statistics.get(item)
    assert stats.area_mm2 > 0 and stats.mean is None and stats.units == ''
    assert 'Area only · no scalar image' in c.measurement_tools.overlays(0)[0].text
    path = tmp_path/'canvas.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurement_tools.statistics.get(restored.measurements.records()[0]) == stats


def test_global_reorder_moves_across_source_slots(roi_controller):
    c = roi_controller
    first = roi(c)
    foreign = replace(first, annotation_id='foreign', source_id='another-image')
    c.measurements.put(foreign)
    second = roi(c, 'polygon')
    c.measurements.reorder(second.annotation_id, -1)
    assert c.measurements.records() == (first, second, foreign)
    c.measurements.reorder(second.annotation_id, -1)
    assert c.measurements.records() == (second, first, foreign)
    c.measurements.undo()
    assert c.measurements.records() == (first, second, foreign)
    c.measurements.undo()
    assert c.measurements.records() == (first, foreign, second)


def test_polygon_vertex_edit_keeps_other_vertices_and_custom_label(roi_controller):
    c = roi_controller
    item = roi(c, 'polygon')
    item = replace(item, label_position=item.plane.geometry.patient_point(20, 20))
    c.measurements.put(item)
    c.measurement_tools.begin(0, 12, 20, item.annotation_id, 1)
    c.measurement_tools.move(0, 10, 20, finish=True)
    updated = c.measurements.records()[0]
    assert updated.points[1] != item.points[1]
    assert all(updated.points[i] == item.points[i] for i in (0, 2, 3))
    assert updated.label_position == item.label_position
    c.measurement_tools.undo()
    assert c.measurements.records() == (item,)


def test_ellipse_translation_in_rotated_coplanar_view_preserves_shape_and_saved_statistics(roi_controller, tmp_path):
    from piriview.imaging.oblique import build_stack
    from dataclasses import asdict
    c = roi_controller
    item = roi(c, 'ellipse', end=(15, 18))
    source = c.imaging.load_reference(item.source_id)
    centre = item.plane.geometry.patient_point(15.5, 15.5)
    # Rotate the sampling axes in-plane, keeping the same physical plane.
    column = np.asarray(item.plane.column_step); column /= np.linalg.norm(column)
    row = np.asarray(item.plane.row_step); row /= np.linalg.norm(row)
    stack = build_stack(source, centre, column+row, row-column)
    index = int(round(-stack.first_mm/stack.step_mm))
    context = dict(c.navigation.context(0))
    context.update(orientation='oblique', oblique=asdict(stack), slice=index, slice_count=stack.count,
                   orientation_indices={**context['orientation_indices'], 'oblique':index})
    c.navigation.apply_contexts({0:context}, reason='test rotated sampling plane')
    target = c.measurement_tools.target(0)
    assert target.plane.coplanar(item.plane)
    start = target.plane.geometry.pixel_coordinates(item.points[0])[:2]
    c.measurement_tools.begin(0, *start, item.annotation_id, 'body')
    c.measurement_tools.move(0, start[0]+1, start[1]+1, finish=True)
    moved = c.measurements.records()[0]
    assert moved.points != item.points and moved.plane == item.plane
    assert analytic_area(moved) == pytest.approx(analytic_area(item))
    np.testing.assert_allclose(np.subtract(outline(moved), outline(item)),
                               np.tile(np.subtract(moved.points[0], item.points[0]), (96, 1)), atol=1e-8)
    stats = c.measurement_tools.statistics.get(moved)
    assert stats.area_mm2 > 0
    path = tmp_path/'rotated.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurement_tools.statistics.get(restored.measurements.records()[0]) == stats
