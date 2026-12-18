"""Source-guided ROIs: exact footprints, limits, stale drafts and saved provenance."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.core.roi import RoiAssistance
from piriview.core.slab import SlabSettings
from piriview.core.provenance import LEGACY_ATTRIBUTION
from piriview.measurements.assistance import prepare, GuidanceImage, magnetic_path, smart_region, outer_contour
from piriview.measurements.assisted_drawing import compute_guidance
from piriview.measurements.models import MeasurementPlane, RoiAnnotation, RoiAnalysis, MeasurementView, MeasurementDisplay
from piriview.measurements.roi import rasterize
from piriview.preferences import ApplicationPreferences, JsonPreferencesStore
from piriview.project.measurements import encode_measurements, decode_measurements
from test_file_import import controller, open_images, write_nifti
from test_rois import roi_controller, roi
from test_project import save, reload_into, rewrite_archive, rich_workspace
from piriview.app.oblique import ObliqueWorkspace


PLANE = MeasurementPlane((0, 0, 0), (0, 2, 0), (.5, 0, 0), (32, 32))
OPTIONS = RoiAssistance(seed_radius_mm=0, minimum_tolerance=1, smoothing_mm=0)


def full_mask(item):
    region, mask = rasterize(item)
    result = np.zeros(item.plane.shape, bool)
    result[region] = mask
    return result


def test_smart_boundary_reproduces_region_exactly_with_anisotropy_and_filled_holes():
    pixels = np.zeros((32, 32))
    pixels[5:20, 7:24] = 100
    pixels[10:12, 12:14] = 0  # Explicit filled-interior contract.
    guide = prepare(pixels, PLANE, OPTIONS)
    points, low, high = smart_region(guide, (8, 10), OPTIONS)
    view = MeasurementView('axial', 0, display=MeasurementDisplay(50, 100))
    analysis = RoiAnalysis('smart-v1', OPTIONS, view, (PLANE.geometry.patient_point(8, 10),), lower=low, upper=high)
    item = RoiAnnotation('a', 'source', 'Smart', PLANE, tuple(PLANE.geometry.patient_point(*p) for p in points),
                         view=view, kind='smart', analysis=analysis)
    expected = np.zeros((32, 32), bool)
    expected[5:20, 7:24] = True
    np.testing.assert_array_equal(full_mask(item), expected)
    assert low == 99 and high == 101
    assert len(item.points) == 4
    assert decode_measurements(encode_measurements((item,))) == (item,)


def test_smart_local_sample_resolves_tolerance_and_limits_leakage():
    pixels = np.full((32, 32), 100.)
    pixels[15:18, 15:18] = np.arange(9).reshape(3, 3)
    options = replace(OPTIONS, seed_radius_mm=1, minimum_tolerance=.5, sensitivity_sd=2)
    guide = prepare(pixels, PLANE, options)
    _, lower, upper = smart_region(guide, (16, 16), options)
    # Physical 1-mm radius samples five columns and only the central row.
    samples = pixels[16, 14:19]
    assert (lower, upper) == pytest.approx((samples.mean()-2*samples.std(), samples.mean()+2*samples.std()))
    from piriview.measurements.assistance import smart_mask
    mask, _, _ = smart_mask(guide, (2, 2), replace(options, maximum_area_mm2=20))
    assert mask.sum() == 20 and mask[2, 2]
    pixels[8, 8] = np.nan
    guide = prepare(pixels, PLANE, options)
    with pytest.raises(ValueError, match='finite'):
        smart_region(guide, (8, 8), options)


def test_magnetic_follows_edge_and_uses_bounded_physical_search():
    costs = np.full((32, 32), 30.)
    costs[4, 4:25] = 1
    costs[4:25, 24] = 1
    guide = GuidanceImage(np.zeros((32, 32)), (2., .5), costs)
    path = magnetic_path(guide, (4, 4), (24, 24), 2)
    assert path[0] == (4, 4) and path[-1] == (24, 24)
    assert len(path) >= 3 and path[1][0] == 4 and path[-2][1] == 24
    assert all(costs[p] == 1 for p in path)
    large = GuidanceImage(np.zeros((512, 512)), (1, 1), np.ones((512, 512)))
    with pytest.raises(ValueError, match='closer'):
        magnetic_path(large, (2, 2), (450, 450), 2)


def test_window_guidance_is_explicit_and_never_mutates_source_values():
    pixels = np.zeros((32, 32))
    pixels[:, 8:20] = 100
    pixels[:, 20:] = 1000
    before = pixels.copy()
    raw = prepare(pixels, PLANE, OPTIONS, magnetic=True)
    windowed = prepare(pixels, PLANE, OPTIONS, (0, 100), magnetic=True)
    assert not np.array_equal(raw.cost, windowed.cost)
    np.testing.assert_array_equal(pixels, before)
    np.testing.assert_array_equal(windowed.pixels, before)


def guided(c, point, kind='smart', action='seed', options=OPTIONS, cell=0):
    request = c.measurement_tools.assistance_request(cell, *point, options, kind, action)
    c.measurement_tools.accept_assistance(request, compute_guidance(request))
    return c.measurements.draft


def magnetic(c, cell=0, options=OPTIONS):
    for point in ((8, 8), (8, 16), (16, 16), (16, 8)):
        guided(c, point, 'magnetic', 'anchor', options, cell)
    guided(c, (8, 8), 'magnetic', 'close', options, cell)
    assert c.measurements.draft.ready
    assert c.measurement_tools.finish(cell) is None
    return c.measurements.records()[-1]


def test_assisted_drafts_require_review_and_reject_stale_worker_results(roi_controller):
    c = roi_controller
    request = c.measurement_tools.assistance_request(0, 12, 12, OPTIONS, 'smart', 'seed')
    result = compute_guidance(request)
    assert not c.measurements.records()
    assert c.measurement_tools.finish(0)
    c.measurement_tools.cancel()
    c.measurement_tools.accept_assistance(request, result)
    assert c.measurements.draft is None and not c.measurements.records()
    request = c.measurement_tools.assistance_request(0, 12, 12, OPTIONS, 'smart', 'seed')
    c.set_orientation(0, 'coronal')
    c.measurement_tools.accept_assistance(request, compute_guidance(request))
    assert c.measurements.draft is None


def test_magnetic_anchor_backspace_and_hover_do_not_commit(roi_controller):
    c = roi_controller
    guided(c, (8, 8), 'magnetic', 'anchor')
    guided(c, (8, 18), 'magnetic', 'hover')
    assert len(c.measurements.draft.points) == 1 and c.measurements.draft.preview_path
    guided(c, (8, 18), 'magnetic', 'anchor')
    assert len(c.measurements.draft.paths) == 1
    c.measurement_tools.remove_vertex()
    assert len(c.measurements.draft.points) == 1
    assert not c.measurements.records()


def test_assisted_contours_provenance_order_and_values_roundtrip(roi_controller, tmp_path):
    c = roi_controller
    c.set_slab(0, SlabSettings('MIP', 9))
    c.navigation.set_window_level(0, 900, 200)
    first = magnetic(c, options=replace(OPTIONS, magnetic_guidance='window'))
    assert first.analysis.window == (800, 1000)
    assert first.analysis.view.display.slab_mode == 'MIP'
    guided(c, (12, 12))
    assert c.measurement_tools.finish(0) is None
    second = c.measurements.records()[-1]
    c.measurements.reorder(second.annotation_id, -1)
    c.measurements.edit_text(second.annotation_id, 'Seeded region', 'Reviewed boundary')
    before = c.measurements.records()
    stats = [c.measurement_tools.statistics.get(a) for a in before]
    c.navigation.set_window_level(0, -100, 5000)
    assert c.measurements.records() == before
    path = tmp_path/'assisted.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == before
    assert [restored.measurement_tools.statistics.get(a) for a in before] == stats
    restored.measurement_tools.recall(2, first.annotation_id)
    assert restored.navigation.state(2).window_center == 900
    assert restored.navigation.slab_settings(2).mode.value == 'MIP'


def test_assisted_body_edit_records_manual_correction_and_undo(roi_controller):
    c = roi_controller
    item = magnetic(c)
    revision = c.measurements.revision
    c.measurement_tools.begin(0, 12, 12, item.annotation_id, 'body')
    c.measurement_tools.move(0, 12, 12, finish=True)
    assert c.measurements.records() == (item,) and c.measurements.revision == revision
    c.measurement_tools.begin(0, 12, 12, item.annotation_id, 'body')
    c.measurement_tools.move(0, 13, 13, finish=True)
    edited = c.measurements.records()[0]
    assert edited.analysis.manually_edited
    assert edited.analysis.control_points == item.analysis.control_points
    c.measurement_tools.undo()
    assert c.measurements.records() == (item,)


def test_assisted_oblique_sampling_and_project_restoration(roi_controller, tmp_path):
    c = roi_controller
    planner = ObliqueWorkspace(c, 0)
    planner.set_angles((19, -12, 15))
    planner.commit(0, 0)
    c.set_slab(0, SlabSettings('Average', 6))
    plane = c.measurement_tools.target(0).plane
    r, col = (int(n//2) for n in plane.shape)
    options = replace(OPTIONS, minimum_tolerance=.001, edge_attraction=0)
    guided(c, (r, col), options=options)
    assert c.measurement_tools.finish(0) is None
    for point in ((r-3, col-3), (r-3, col+3), (r+3, col+3), (r+3, col-3)):
        guided(c, point, 'magnetic', 'anchor', options)
    guided(c, (r-3, col-3), 'magnetic', 'close', options)
    assert c.measurement_tools.finish(0) is None
    before = c.measurements.records()
    stats = [c.measurement_tools.statistics.get(a) for a in before]
    path = tmp_path/'oblique-assisted.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == before
    assert [restored.measurement_tools.statistics.get(a) for a in before] == stats


def test_smart_pet_and_fusion_use_the_original_source(rich_workspace):
    c, ids, recipe, ui = rich_workspace
    c.set_visible_cells((0, 1, 2, 3))
    for cell, source in ((1, ids[1]), (2, ids[0])):
        c.select_cell(cell)
        guided(c, (3, 3), options=replace(OPTIONS, minimum_tolerance=0), cell=cell)
        assert c.measurement_tools.finish(cell) is None
        item = c.measurements.records()[-1]
        assert item.source_id == source
        expected = c.imaging.load_reference(source).pet_units.label if cell == 1 else 'source values'
        assert c.measurement_tools.statistics.get(item).units == expected


def test_cross_series_recall_is_one_active_cell_transaction(rich_workspace):
    c, ids, recipe, ui = rich_workspace
    c.set_visible_cells((0, 1, 2, 3))
    first = roi(c, start=(3, 3), end=(3, 4))
    pet = roi(c, cell=1, start=(3, 3), end=(3, 4))
    before = [c.navigation.context(i) for i in range(4)]
    c.select_cell(2)
    c.measurement_tools.recall(2, pet.annotation_id)
    assert c.navigation.context(2)['dataset_id'] == pet.source_id
    for cell in (0, 1, 3):
        assert c.navigation.context(cell) == before[cell]
    c.measurement_tools.recall(2, first.annotation_id)
    assert c.navigation.context(2)['dataset_id'] == first.source_id


def test_guidance_defaults_migrate_independently_and_validate(tmp_path):
    store = JsonPreferencesStore(tmp_path/'preferences.json')
    store.path.write_text('{"schema_version":4,"theme":"dark"}')
    defaults = store.load()
    assert defaults.roi_assistance == RoiAssistance() and defaults.theme == 'dark'
    changed = replace(defaults, roi_assistance=replace(OPTIONS, minimum_tolerance=.075, maximum_area_mm2=30))
    store.save(changed)
    assert store.load() == changed
    for value in (-1, float('nan'), True):
        with pytest.raises(ValueError):
            replace(OPTIONS, seed_radius_mm=value)


def test_format6_manual_rois_migrate_without_analysis(roi_controller, tmp_path):
    c = roi_controller
    item = roi(c)
    path = tmp_path/'dev31.piriview'
    save(c, path)
    def legacy(p):
        p['project_format_version'] = 6
        p.pop('segment_selection')
        p.pop('three_d_scene')
        for mask in p['masks']:
            for label in mask['labels']: label.pop('locked')
        for record in p['measurements']:
            record.pop('analysis')
            record.pop('extra_contours')
            record['view'].pop('fusion')
    rewrite_archive(path, legacy)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == (replace(item, created_by=LEGACY_ATTRIBUTION),)


@pytest.mark.parametrize('field,value', [('algorithm', 'future-v99'), ('lower', float('nan')), ('options', {})])
def test_corrupt_assisted_analysis_never_replaces_live_workspace(roi_controller, tmp_path, field, value):
    c = roi_controller
    guided(c, (12, 12))
    c.measurement_tools.finish(0)
    before = c.measurements.records(), c.navigation.workspace_snapshot()
    path = tmp_path/'bad.piriview'
    save(c, path)
    rewrite_archive(path, lambda p: p['measurements'][0]['analysis'].__setitem__(field, value))
    with pytest.raises((ValueError, TypeError)):
        document, resolver = c.read_project(path)
        c.prepare_project(document, resolver)
    assert (c.measurements.records(), c.navigation.workspace_snapshot()) == before
