"""Capped Smart regions preserve source ranges, physical area and reviewed history."""
from dataclasses import replace
import numpy as np
import pytest
import SimpleITK as sitk
from piriview.measurements.assistance import prepare, smart_selection, region_contours
from piriview.measurements.models import RoiAnnotation, RoiAnalysis, MeasurementView, MeasurementDisplay
from test_assisted_rois import PLANE, OPTIONS, full_mask, guided
from test_rois import roi_controller
from test_project import save, reload_into
from test_file_import import controller


def assert_exact_contours(mask, options=OPTIONS):
    contours = region_contours(mask)
    view = MeasurementView('axial', 0, display=MeasurementDisplay(50, 100))
    analysis = RoiAnalysis('smart-v1', options, view, (PLANE.geometry.patient_point(16, 16),), lower=0, upper=1)
    physical = lambda points: tuple(PLANE.geometry.patient_point(*p) for p in points)
    item = RoiAnnotation('a', 'source', 'Smart', PLANE, physical(contours[0]), view=view, kind='smart',
                         analysis=analysis, extra_contours=tuple(physical(c) for c in contours[1:]))
    np.testing.assert_array_equal(full_mask(item), mask)
    return item


@pytest.mark.parametrize('maximum', [1., 20.7, 129.])
def test_large_component_caps_to_whole_physical_pixels_and_roundtrips(maximum):
    options = replace(OPTIONS, maximum_area_mm2=maximum)
    guide = prepare(np.ones(PLANE.shape), PLANE, options)
    mask, low, high, notice = smart_selection(guide, (16, 16), options)
    assert int(mask.sum()) == int(maximum)  # 2 mm × .5 mm pixels.
    assert mask[16, 16] and 'Area limited' in notice
    assert (low, high) == (0, 2)
    np.testing.assert_array_equal(mask, smart_selection(guide, (16, 16), options)[0])
    assert_exact_contours(mask, options)
    if maximum == 129:
        rows, columns = np.nonzero(mask)
        assert np.ptp(columns) > 2*np.ptp(rows)  # Physical, not pixel-distance growth.


def test_added_seed_uses_fresh_values_and_remaining_union_budget():
    values = np.zeros(PLANE.shape)
    values[3:6, 3:6] = 10
    values[12:25, 12:25] = 100
    options = replace(OPTIONS, minimum_tolerance=0, maximum_area_mm2=14.5)
    guide = prepare(values, PLANE, options)
    previous, low, high, _ = smart_selection(guide, (4, 4), options)
    before = previous.copy()
    mask, low, high, notice = smart_selection(guide, (18, 18), options, previous)
    assert (low, high) == (100, 100) and mask.sum() == 14
    assert mask[18, 18] and np.all(mask[previous]) and 'Area limited' in notice
    np.testing.assert_array_equal(previous, before)
    assert len(assert_exact_contours(mask, options).extra_contours) == 1


def test_overlapping_seed_counts_only_new_pixels():
    options = replace(OPTIONS, maximum_area_mm2=14)
    guide = prepare(np.ones(PLANE.shape), PLANE, options)
    previous = np.zeros(PLANE.shape, bool)
    previous[15:18, 15:18] = True
    mask, _, _, _ = smart_selection(guide, (16, 16), options, previous)
    assert mask.sum() == 14 and np.all(mask[previous])
    assert_exact_contours(mask, options)


def test_filled_hole_never_pushes_capped_contour_over_limit():
    values = np.zeros(PLANE.shape)
    values[5:25, 5:25] = 100
    values[6:24, 6:24] = 0
    options = replace(OPTIONS, minimum_tolerance=0, maximum_area_mm2=80)
    guide = prepare(values, PLANE, options)
    mask, _, _, notice = smart_selection(guide, (5, 15), options)
    assert 0 < mask.sum() <= 80 and mask[5, 15] and 'Area limited' in notice
    filled = sitk.GetArrayFromImage(sitk.BinaryFillhole(sitk.GetImageFromArray(mask.astype(np.uint8))))
    np.testing.assert_array_equal(mask, filled)
    assert_exact_contours(mask, options)


def test_capped_addition_review_retune_undo_and_project_keep_actual_geometry(roi_controller, tmp_path):
    c = roi_controller
    options = replace(OPTIONS, minimum_tolerance=10000, maximum_area_mm2=10)
    guided(c, (6, 6), options=options)
    c.measurement_tools.finish(0)
    original = c.measurements.records()[0]
    assert full_mask(original).sum() == 10
    limited = replace(options, maximum_area_mm2=16.5)
    draft = guided(c, (20, 20), action='add', options=limited)
    assert draft.ready and not draft.invalid_reason and 'Area limited' in draft.guidance_notice
    assert c.measurements.records() == (original,)
    expected = c.measurements.candidate()
    assert full_mask(expected).sum() == 16 and np.all(full_mask(expected)[full_mask(original)])
    c.measurement_tools.finish(0)
    added = c.measurements.records()[0]
    revision = c.measurements.revision
    # Already full / lowered maximum keeps exact vectors and provenance, even on Apply.
    guided(c, (25, 25), action='add', options=replace(options, maximum_area_mm2=1))
    assert c.measurements.candidate() == added
    c.measurement_tools.finish(0)
    assert c.measurements.records() == (added,) and c.measurements.revision == revision
    c.measurement_tools.undo()
    assert c.measurements.records() == (original,)
    c.measurement_tools.redo()
    path = tmp_path/'capped.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert restored.measurements.records() == (added,)
    assert restored.measurement_tools.statistics.get(added).area_mm2 == pytest.approx(16)


def test_subpixel_limit_can_be_retuned_without_losing_the_seed(roi_controller):
    c = roi_controller
    draft = guided(c, (12, 12), options=replace(OPTIONS, maximum_area_mm2=.1))
    assert not draft.ready and not draft.invalid_reason and 'one image pixel' in draft.guidance_notice
    point = draft.target.plane.geometry.pixel_coordinates(draft.points[0])[:2]
    draft = guided(c, point, options=replace(OPTIONS, maximum_area_mm2=1))
    assert draft.ready and full_mask(c.measurements.candidate()).sum() == 1
