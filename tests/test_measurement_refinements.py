"""Fusion identity/values and additive Smart footprints across real owner boundaries."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.core.slab import SlabSettings
from piriview.core.fusion import FusionDisplay
from piriview.core.provenance import LEGACY_ATTRIBUTION
from piriview.measurements.assisted_drawing import compute_guidance
from piriview.measurements.roi import rasterize, control_points
from piriview.measurements.projection import label_text
from piriview.preferences.models import MeasurementAppearance
from test_rois import roi, roi_controller
from test_project import rich_workspace, save, reload_into, rewrite_archive
from test_file_import import controller
from test_assisted_rois import guided, OPTIONS, full_mask


@pytest.mark.parametrize('mode', ['Off', 'MIP', 'MinIP', 'Average'])
def test_fusion_roi_samples_both_layers_and_recalls_exact_recipe(rich_workspace, tmp_path, mode):
    c, ids, recipe, ui = rich_workspace
    c.set_visible_cells((0, 1, 2, 3))
    c.set_slab(2, SlabSettings(mode, 8))
    item = roi(c, cell=2, start=(3, 3), end=(3, 4))
    frame = c.viewport_frame(2)
    region, mask = rasterize(item)
    stats = c.measurement_tools.statistics.get(item)
    assert [name for name, _ in stats.layers] == ['CT', 'Overlay']
    for (_, layer), pixels in zip(stats.layers, (frame.pixels, frame.overlay_pixels)):
        values = pixels[region][mask]
        values = values[np.isfinite(values)]
        assert layer.finite_count == len(values)
        assert layer.mean == pytest.approx(values.mean())
        assert layer.standard_deviation == pytest.approx(values.std())
    assert stats.layers[1][1].units == c.imaging.loaded_dataset(ids[1]).pet_units.label
    assert item.view.fusion.dataset_id == recipe.dataset_id
    text = label_text(item, MeasurementAppearance(), c.measurement_tools.statistics)
    assert 'CT ·' in text and 'Overlay ·' in text
    # A second recipe with exactly the same sources must not replace this identity.
    other = c.imaging.add_fusion(*ids, description='Another fusion', window_center=1, window_width=2,
                                pet_display=c.navigation.pet_display(2))
    c.assign_series_to_cell(other.dataset_id, cell_id=2)
    before = [c.navigation.context(i) for i in range(4)]
    c.measurement_tools.recall(2, item.annotation_id)
    assert c.navigation.context(2)['dataset_id'] == recipe.dataset_id
    assert c.navigation.fusion_display(2) == item.view.fusion.display
    assert all(c.navigation.context(i) == before[i] for i in (0, 1, 3))
    path = tmp_path/'fusion-roi.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == (item,)
    assert restored.measurement_tools.statistics.get(item) == stats
    restored.measurement_tools.recall(0, item.annotation_id)
    assert restored.navigation.context(0)['dataset_id'] == recipe.dataset_id


def test_fusion_statistics_refresh_after_alignment_change_and_report_missing_coverage(rich_workspace):
    from piriview.imaging.transforms import RigidTransform
    c, ids, recipe, _ = rich_workspace
    item = roi(c, cell=2, start=(3, 3), end=(3, 4))
    first = c.measurement_tools.statistics.get(item)
    mapping = RigidTransform(translation=(10000., 0., 0.))
    c.imaging.set_pair_alignment(*ids, mapping, catalog_revision=c.imaging.catalog_revision,
                                alignment_revision=c.imaging.alignment_revision)
    second = c.measurement_tools.statistics.get(item)
    assert second is not first and second.layers[0][1] == first.layers[0][1]
    assert second.layers[1][1].finite_count == 0 and second.layers[1][1].mean is None
    assert 'No finite scalar samples' in label_text(item, MeasurementAppearance(), c.measurement_tools.statistics)


def test_oblique_fusion_roi_uses_both_projected_source_planes(rich_workspace):
    from piriview.app.oblique import ObliqueWorkspace
    c, ids, recipe, _ = rich_workspace
    planner = ObliqueWorkspace(c, 2)
    planner.set_angles((12, -8, 10))
    planner.commit(0, 2)
    target = c.measurement_tools.target(2)
    centre = tuple((n-1)/2 for n in target.plane.shape)
    item = roi(c, cell=2, start=centre, end=(centre[0], centre[1]+1))
    region, mask = rasterize(item)
    frame = c.viewport_frame(2)
    stats = c.measurement_tools.statistics.get(item)
    for (_, layer), pixels in zip(stats.layers, (frame.pixels, frame.overlay_pixels)):
        expected = pixels[region][mask]
        assert layer.mean == pytest.approx(np.nanmean(expected))
    c.set_slab(2, SlabSettings())
    c.measurement_tools.recall(2, item.annotation_id)
    assert c.navigation.state(2).orientation == 'oblique'
    assert c.navigation.context(2)['dataset_id'] == recipe.dataset_id


def test_geometry_edits_keep_original_fusion_and_its_own_layer_display(rich_workspace):
    c, ids, recipe, _ = rich_workspace
    item = roi(c, cell=2, start=(3, 3), end=(3, 4))
    display = FusionDisplay(.3, False, .1, True)
    c.set_fusion_display(2, display)
    c.set_pet_display_range(2, 1, 9)
    c.measurement_tools.begin(2, 3, 3, item.annotation_id, 'body')
    c.measurement_tools.move(2, 3.1, 3.1, finish=True)
    edited = c.measurements.get(item.annotation_id)
    assert edited.view.fusion.display == display and edited.view.display.pet_min == 1
    other = c.imaging.add_fusion(*ids, description='Another view', window_center=5, window_width=20,
                                pet_display=c.navigation.pet_display(2))
    c.assign_series_to_cell(other.dataset_id, cell_id=2)
    c.set_slice(2, edited.view.slice_index)
    c.set_pet_display_range(2, 100, 200)
    c.measurement_tools.begin(2, 3.1, 3.1, item.annotation_id, 'body')
    c.measurement_tools.move(2, 3.2, 3.2, finish=True)
    changed = c.measurements.get(item.annotation_id)
    assert changed.view.fusion == edited.view.fusion
    assert changed.view.display.pet_min == 1 and changed.view.display.pet_max == 9
    c.measurement_tools.recall(2, changed.annotation_id)
    assert c.navigation.context(2)['dataset_id'] == recipe.dataset_id


def test_add_smart_disconnected_regions_preserve_exact_union_undo_move_and_project(roi_controller, tmp_path):
    c = roi_controller
    options = replace(OPTIONS, minimum_tolerance=0)
    guided(c, (6, 6), options=options)
    c.measurement_tools.finish(0)
    original = c.measurements.records()[0]
    before = full_mask(original)
    guided(c, (20, 20), action='add', options=options)
    preview = c.measurements.candidate()
    assert c.measurements.records() == (original,) and preview.extra_contours
    expected = before.copy()
    expected[20, 20] = True
    np.testing.assert_array_equal(full_mask(preview), expected)
    c.measurement_tools.finish(0)
    added = c.measurements.records()[0]
    assert added.annotation_id == original.annotation_id and len(added.analysis.additions) == 1
    c.measurement_tools.undo()
    assert c.measurements.records() == (original,)
    c.measurement_tools.redo()
    assert c.measurements.records() == (added,)
    # Translation includes every disconnected contour and preserves initial seeds.
    c.measurement_tools.begin(0, 6, 6, added.annotation_id, 'body')
    c.measurement_tools.move(0, 7, 7, finish=True)
    moved = c.measurements.records()[0]
    np.testing.assert_array_equal(full_mask(moved), np.roll(expected, (1, 1), (0, 1)))
    assert moved.analysis.additions == added.analysis.additions and moved.analysis.manually_edited
    # Edit a handle on the second region through the flattened public handle order.
    index = len(moved.points)
    p = moved.plane.geometry.pixel_coordinates(control_points(moved)[index])[:2]
    c.measurement_tools.begin(0, *p, moved.annotation_id, index)
    c.measurement_tools.move(0, p[0]-.25, p[1], finish=True)
    assert c.measurements.records()[0].extra_contours != moved.extra_contours
    c.measurement_tools.undo()
    path = tmp_path/'added-smart.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == (moved,)
    np.testing.assert_array_equal(full_mask(restored.measurements.records()[0]), full_mask(moved))


def test_addition_retuning_and_failure_never_mutate_applied_region(roi_controller):
    c = roi_controller
    options = replace(OPTIONS, minimum_tolerance=0)
    guided(c, (6, 6), options=options)
    c.measurement_tools.finish(0)
    original = c.measurements.records()[0]
    guided(c, (20, 20), action='add', options=options)
    guided(c, (20, 20), action='retune_addition', options=replace(options, minimum_tolerance=2))
    preview = c.measurements.candidate()
    assert len(preview.analysis.additions) == 1
    assert preview.analysis.additions[0].options.minimum_tolerance == 2
    assert full_mask(preview)[6, 6]
    c.measurement_tools.cancel()
    assert c.measurements.records() == (original,)
    request = c.measurement_tools.assistance_request(0, 20, 20, replace(options, maximum_area_mm2=1), 'smart', 'add')
    c.measurement_tools.accept_assistance(request, compute_guidance(request))
    assert c.measurements.candidate() == original
    assert c.measurements.draft.ready and not c.measurements.draft.invalid_reason
    assert 'Maximum area' in c.measurements.draft.guidance_notice
    c.measurement_tools.cancel()
    assert c.measurements.records() == (original,)


def test_format7_migration_retains_contours_without_inventing_fusion(roi_controller, tmp_path):
    c = roi_controller
    guided(c, (12, 12))
    c.measurement_tools.finish(0)
    original = c.measurements.records()[0]
    path = tmp_path/'old-smart.piriview'
    save(c, path)
    def legacy(payload):
        payload['project_format_version'] = 7
        payload.pop('segment_selection')
        payload.pop('three_d_scene')
        for mask in payload['masks']:
            for label in mask['labels']: label.pop('locked')
        for record in payload['measurements']:
            record.pop('extra_contours')
            record['view'].pop('fusion')
            record['analysis'].pop('additions')
            record['analysis']['view'].pop('fusion')
    rewrite_archive(path, legacy)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == (replace(original, created_by=LEGACY_ATTRIBUTION),)


def test_fusion_reference_corruption_is_rejected_transactionally(rich_workspace, tmp_path):
    c, ids, recipe, _ = rich_workspace
    c.set_visible_cells((0, 1, 2, 3))
    item = roi(c, cell=2, start=(3, 3), end=(3, 4))
    path = tmp_path/'bad-fusion.piriview'
    save(c, path)
    before = c.navigation.workspace_snapshot()
    rewrite_archive(path, lambda p: p['measurements'][0]['view']['fusion'].__setitem__('overlay_source_id', ids[0]))
    with pytest.raises(ValueError, match='fusion sources'):
        document, resolver = c.read_project(path)
        c.prepare_project(document, resolver)
    assert c.measurements.records() == (item,) and c.navigation.workspace_snapshot() == before
