"""Geometry, ownership, history and persistence of magnetic segmentation keys."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace, asdict
from threading import Event
import numpy as np
import pytest
from piriview.core.roi import RoiAssistance
from piriview.core.slab import SlabMode, SlabSettings
from piriview.segmentation.contours import (
    KeyContour, key_mask, signed_distance, interpolate_planes, calculate_interpolation,
    InterpolationRequest, compute_contour, validate_keys, plane_shape_spacing,
)
from piriview.segmentation.effects import EffectCancelled, LockField
from piriview.segmentation.models import LabelMap, SegmentLabel
from test_segment_editing import editing_controller
from test_project import save, reload_into, rewrite_archive
from piriview.project import ProjectSerializer

RECT = ((2., 2.), (2., 6.), (6., 6.), (6., 2.))


def key(index, points=RECT, axis=0):
    return KeyContour(axis, index, points, points, 0, 0, 1)


def request(keys, axis=0, operation="add"):
    values = np.zeros((10, 11, 12), np.int64)
    values.flags.writeable = False
    item = LabelMap("seg:test", "", "Test", values, np.diag([-1., 2., 3., 1.]),
                    "image", (SegmentLabel(1, "Region", (1, 2, 3)),), "native")
    return InterpolationRequest(item, 1, keys, axis, operation, (), Event(), 256*1024*1024)


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_interpolation_exact_keys_no_extrapolation_all_axes(axis):
    r = request((key(2, axis=axis), key(6, axis=axis)), axis)
    result = calculate_interpolation(r)
    expected = np.zeros_like(result.values)
    for index in range(2, 7):
        selector = [slice(None)]*3
        selector[axis] = index
        expected[tuple(selector)] = key_mask(key(index, axis=axis), tuple(n for a, n in enumerate(expected.shape) if a != axis))
    np.testing.assert_array_equal(result.values, expected)
    assert result.selected_count == 125
    assert len(np.unique(result.indices)) == 125
    assert not r.original.values.any() and not result.values.flags.writeable


def test_signed_distance_matches_independent_physical_edt_and_single_pixel():
    mask = np.zeros((8, 9), bool); mask[2:6, 2:7] = True
    actual = signed_distance(mask, (2., .7))
    yy, xx = np.indices(mask.shape)
    coords = np.stack((yy*2, xx*.7), axis=-1)
    expected = np.zeros(mask.shape)
    for r, c in np.ndindex(mask.shape):
        others = coords[mask != mask[r, c]]
        distance = np.linalg.norm(others-coords[r, c], axis=1).min()
        expected[r, c] = distance if mask[r, c] else -distance
    np.testing.assert_allclose(actual, expected, atol=2e-6)
    mask[:] = False; mask[4, 4] = True
    assert signed_distance(mask, (2., .7))[4, 4] == pytest.approx(.7)
    assert np.isfinite(signed_distance(np.ones_like(mask), (2., .7))).all()


def test_intermediate_shapes_use_physical_signed_distance():
    left, right = key(1, ((1, 1), (1, 3), (3, 3), (3, 1))), key(5)
    shape, spacing = (10, 10), (3., .5)
    planes = dict(interpolate_planes((left, right), shape, spacing, Event()))
    a, b = key_mask(left, shape), key_mask(right, shape)
    np.testing.assert_array_equal(planes[3], (signed_distance(a, spacing)+signed_distance(b, spacing)) > 0)
    np.testing.assert_array_equal(planes[1], a)
    np.testing.assert_array_equal(planes[5], b)


@pytest.mark.parametrize("operation", ["add", "remove", "replace"])
def test_interpolation_respects_selected_label_locks_and_range(operation):
    r = request((key(2), key(5)), operation=operation)
    values = r.original.values.copy()
    values[2:6, :8, :8] = 1; values[0] = 1
    values[3, 3, 3] = 2; values[3, 8, 8] = 2
    locks = np.zeros_like(values); locks[3, 4, 4] = 9
    r = replace(r, original=replace(r.original, values=values),
                locks=(LockField(locks, np.eye(4), (9,)),))
    result = calculate_interpolation(r)
    assert result.values[3, 4, 4] == 1
    assert result.values[0].all()
    assert result.values[3, 8, 8] == 2
    assert result.values[3, 3, 3] == (2 if operation == "remove" else 1)
    if operation == "replace":
        assert result.values[3, 0, 0] == 0
    if operation == "remove":
        assert result.values[2, 3, 3] == 0


def test_limits_cancellation_invalid_and_shear():
    r = request((key(2), key(5)))
    r.cancel_event.set()
    with pytest.raises(EffectCancelled): calculate_interpolation(r)
    r.cancel_event.clear()
    with pytest.raises(ValueError, match="undo budget"):
        calculate_interpolation(replace(r, history_bytes=1))
    with pytest.raises(ValueError, match="duplicate"): validate_keys((key(2), key(2)), (10, 10, 10))
    with pytest.raises(ValueError, match="outside"): validate_keys((key(20),), (10, 10, 10))
    with pytest.raises(ValueError, match="finite"): key(1, ((0, 0), (1, float("nan")), (2, 1)))
    with pytest.raises(ValueError, match="at least three"): key(1, ((0, 0), (1, 1)))
    affine = np.eye(4); affine[0, 1] = .3
    with pytest.raises(ValueError, match="orthogonal"):
        plane_shape_spacing((10, 10, 10), affine, 0)


def draw_key(c, slice_index, points=RECT, orientation="axial"):
    c.set_orientation(0, orientation); c.set_slice(0, slice_index)
    tools = c.segment_tools
    tools.begin_contour(0, RoiAssistance(edge_attraction=0, smoothing_mm=0, search_margin_mm=1))
    for point in points:
        job = tools.contour_request(0, point, "anchor")
        assert tools.accept_contour(job, compute_contour(job))
    job = tools.contour_request(0, None, "close")
    assert tools.accept_contour(job, compute_contour(job))


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_controller_keys_edit_history_apply_project_and_export(editing_controller, tmp_path, orientation):
    c = editing_controller; s = c.segmentation
    draw_key(c, 2, orientation=orientation)
    draw_key(c, 6, orientation=orientation)
    assert len(s.label()[1].key_contours) == 2
    assert not s.label()[0].values.any()
    c.set_slice(0, 4)
    assert len(c.segment_tools.contour_keys(0)[0]) == 2
    assert c.segment_tools.recall_contour_key(0, 2) == 2
    assert c.navigation.state(0).slice_index == 4
    job = c.segment_tools.prepare_interpolation(0, "add")
    result = calculate_interpolation(job.request)
    c.segment_tools.accept_effect(job, result)
    undo = len(s._undo)
    c.segment_tools.apply_effect(0)
    assert len(s._undo) == undo+1 and result.selected_count == 125
    expected = s.label()[0].values.copy()
    s.history(); assert not s.label()[0].values.any()
    assert len(s.label()[1].key_contours) == 2
    s.history(True); np.testing.assert_array_equal(s.label()[0].values, expected)
    c.set_slice(0, 2)
    c.segment_tools.begin_contour(0, RoiAssistance(), edit=True)
    c.segment_tools.move_contour_anchor(0, 0, (1, 2))
    job = c.segment_tools.contour_request(0, None, "edit")
    c.segment_tools.accept_contour(job, compute_contour(job))
    edited = s.label()[1].key_contours
    assert edited[0].anchors[0] != RECT[0]
    s.history(); assert s.label()[1].key_contours != edited
    s.history(True); assert s.label()[1].key_contours == edited
    path = tmp_path/"keys.piriview"
    save(c, path); reload_into(c, path)
    assert s.label()[1].key_contours == edited
    assert s.contour_draft is None and s.stroke is None
    np.testing.assert_array_equal(s.label()[0].values, expected)
    c.segment_tools.export(s.selected, tmp_path/"mask.nii", binary=True)
    from piriview.imaging.file_loader import load_file
    exported = load_file(tmp_path/"mask.nii")
    assert np.count_nonzero(exported[0].pixels) == 125


@pytest.mark.parametrize("change", ["slice", "cell", "slab", "label", "lock", "alignment"])
def test_stale_contour_results_cannot_write(editing_controller, change):
    c = editing_controller; s = c.segmentation
    c.segment_tools.begin_contour(0, RoiAssistance())
    job = c.segment_tools.contour_request(0, (3, 3), "anchor")
    result = compute_contour(job)
    if change == "slice": c.set_slice(0, 2)
    elif change == "cell": c.select_cell(1)
    elif change == "slab": c.set_slab(0, SlabSettings(SlabMode.MIP, 6))
    elif change == "label": s.select(None)
    elif change == "lock": s.update_label(s.selected, locked=True)
    else: c.imaging._alignment_revision += 1
    assert not c.segment_tools.accept_contour(job, result)
    assert not s.maps()[0].labels[0].key_contours


def test_hover_coalescing_cancel_and_unfinished_save_guard(editing_controller, tmp_path):
    c = editing_controller; s = c.segmentation
    c.segment_tools.begin_contour(0, RoiAssistance())
    with pytest.raises(ValueError, match="Finish or cancel"): save(c, tmp_path/"draft.piriview")
    first = c.segment_tools.contour_request(0, (3, 3), "anchor")
    c.segment_tools.accept_contour(first, compute_contour(first))
    hover = c.segment_tools.contour_request(0, (3, 4), "hover")
    click = c.segment_tools.contour_request(0, (3, 5), "anchor")
    assert not c.segment_tools.accept_contour(hover, compute_contour(hover))
    assert c.segment_tools.accept_contour(click, compute_contour(click))
    assert len(s.contour_draft.anchors) == 2
    s.cancel_stroke()
    assert not s.label()[1].key_contours
    assert not s.label()[0].values.any()


def test_version13_migration_and_invalid_saved_keys(editing_controller, tmp_path):
    c = editing_controller; path = tmp_path/"keys.piriview"
    save(c, path)
    def legacy(m):
        m["project_format_version"] = 13
        from piriview.project.migrations import VERSION_15_SCENE_KEYS
        m['three_d_scene'] = {k: v for k, v in m['three_d_scene'].items() if k in VERSION_15_SCENE_KEYS}
        for mask in m["masks"]:
            for label in mask["labels"]: label.pop("key_contours")
    rewrite_archive(path, legacy)
    document = ProjectSerializer.load(path)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert document.masks[0].labels[0].key_contours == ()
    draw_key(c, 2); save(c, path)
    def corrupt(m): m["masks"][0]["labels"][0]["key_contours"][0]["index"] = 99999
    rewrite_archive(path, corrupt)
    with pytest.raises(ValueError, match="outside"): ProjectSerializer.load(path)


@pytest.mark.parametrize("binary", [False, True])
def test_contour_result_training_pair_keeps_original_image_and_committed_labels(editing_controller, tmp_path, binary):
    from piriview.segmentation.training_export import export_training_pair
    import nibabel as nib
    c = editing_controller
    draw_key(c, 2); draw_key(c, 5)
    job = c.segment_tools.prepare_interpolation(0, "add")
    result = calculate_interpolation(job.request)
    c.segment_tools.accept_effect(job, result); c.segment_tools.apply_effect(0)
    pair = c.segment_tools.prepare_training_pair(0, c.segmentation.selected, binary=binary)
    path = export_training_pair(pair, tmp_path, "case_001")
    image = nib.load(path/"case_001_image.nii.gz")
    mask = nib.load(path/"case_001_seg.nii.gz")
    np.testing.assert_array_equal(image.affine, mask.affine)
    np.testing.assert_array_equal(np.asanyarray(image.dataobj).transpose(2, 1, 0), c.segment_tools.source(0)[3].volume)
    expected = result.values == c.segmentation.selected[1] if binary else result.values
    np.testing.assert_array_equal(np.asanyarray(mask.dataobj).transpose(2, 1, 0), expected)
    assert "key_contours" not in (path/"case_001_seg_labels.json").read_text()


def test_interpolation_stale_cancel_delete_and_locked_keys(editing_controller):
    c = editing_controller; s = c.segmentation
    draw_key(c, 2); draw_key(c, 6)
    original = s.label()[0]
    job = c.segment_tools.prepare_interpolation(0, "add")
    result = calculate_interpolation(job.request)
    c.set_slice(0, 3)
    with pytest.raises(ValueError, match="target changed"):
        c.segment_tools.accept_effect(job, result)
    assert s.label()[0] is original
    c.set_slice(0, 2)
    c.segment_tools.delete_contour_key(0)
    assert len(s.label()[1].key_contours) == 1
    s.history(); assert len(s.label()[1].key_contours) == 2
    s.update_label(s.selected, locked=True)
    with pytest.raises(ValueError, match="unlock"): c.segment_tools.delete_contour_key(0)
    with pytest.raises(ValueError, match="unlock"): c.segment_tools.begin_contour(0, RoiAssistance())


def test_key_recall_refuses_between_source_slices(editing_controller, monkeypatch):
    c = editing_controller
    draw_key(c, 2)
    geometry = c.segment_tools.source(0)[3].mpr_geometry
    original = type(geometry).voxel_coordinates
    monkeypatch.setattr(type(geometry), 'voxel_coordinates',
                        lambda self, point: tuple(x+.25 for x in original(self, point)))
    before = c.navigation.workspace_snapshot()
    with pytest.raises(ValueError, match='between or outside'):
        c.segment_tools.recall_contour_key(0, 2)
    assert c.navigation.workspace_snapshot() == before
