"""Independent physical/topological expectations and shared-owner regressions."""
from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from piriview.segmentation.postprocessing import PostprocessRequest, calculate_postprocess, process_binary
from piriview.segmentation.effects import EffectCancelled, LockField
from piriview.segmentation.models import LabelMap, SegmentLabel
from test_segment_editing import editing_controller, stroke
from test_segment_contours import draw_key
from test_project import save, reload_into


def request(values, operation, scope="volume", spacing=(1., 1., 1.), **changes):
    values = np.asarray(values, np.int64).copy()
    values.flags.writeable = False
    affine = np.diag([*spacing[::-1], 1.])
    item = LabelMap("seg:test", "", "Test", values, affine, "image",
                    (SegmentLabel(1, "Region", (1, 2, 3)), SegmentLabel(2, "Other", (4, 5, 6))), "native")
    return replace(PostprocessRequest(item, 1, operation, scope, (0, 3), 1., 0., (), Event(), 256*1024*1024), **changes)


@pytest.mark.parametrize("spacing", [(1., 1., 1.), (3., 2., .5)])
def test_dilate_matches_physical_sphere_at_voxel_centres(spacing):
    values = np.zeros((9, 11, 15), int); values[4, 5, 7] = 1
    r = request(values, "dilate", spacing=spacing, radius_mm=2.)
    xyz = np.moveaxis(np.indices(values.shape), 0, -1)
    expected = np.sum(((xyz - [4, 5, 7])*spacing)**2, axis=-1) <= 4
    result = calculate_postprocess(r)
    np.testing.assert_array_equal(result.values, expected)
    assert r.original.values.sum() == 1
    assert not result.values.flags.writeable and not result.indices.flags.writeable


@pytest.mark.parametrize("axis", [0, 1, 2])
@pytest.mark.parametrize("scope", ["slice", "slices"])
def test_two_dimensional_scope_never_connects_across_planes(axis, scope):
    values = np.zeros((9, 9, 9), int)
    values[3, 3, 3] = values[6, 6, 6] = 1
    r = request(values, "dilate", scope, plane=(axis, 3))
    result = calculate_postprocess(r).values
    expected = values.copy()
    for centre in ((3, 3, 3), (6, 6, 6))[:1 if scope == "slice" else 2]:
        for a in range(3):
            if a != axis:
                for delta in (-1, 1):
                    point = list(centre); point[a] += delta
                    expected[tuple(point)] = 1
    np.testing.assert_array_equal(result, expected)


def test_erosion_counts_background_beyond_image_and_physical_distance():
    values = np.ones((7, 7, 9), int)
    result = calculate_postprocess(request(values, "erode", spacing=(3., 2., .5), radius_mm=1.)).values
    expected = values.copy(); expected[:, :, :2] = expected[:, :, -2:] = 0
    np.testing.assert_array_equal(result, expected)
    # Closing may dilate beyond the FOV before eroding: no artificial border loss.
    np.testing.assert_array_equal(calculate_postprocess(request(values, "close")).values, values)


def test_opening_removes_tiny_island_and_closing_fills_small_gap():
    values = np.zeros((9, 15, 15), int); values[4, 3:12, 3:12] = 1; values[4, 1, 7] = 1
    opened = calculate_postprocess(request(values, "open", "slice", plane=(0, 4))).values
    assert opened[4, 7, 7] == 1 and opened[4, 1, 7] == 0
    values[4, 6, 6] = 0
    closed = calculate_postprocess(request(values, "close", "slice", plane=(0, 4))).values
    assert closed[4, 6, 6] == 1


def test_gaussian_matches_independent_sampled_kernel_and_zero_padding():
    mask = np.zeros((9, 13), bool); mask[:6, :8] = True; mask[3, 3] = False
    sigma, spacing = 1.1, (2., .7)
    expected = mask.astype(float)
    for axis, step in enumerate(spacing):
        reach = int(3*sigma/step+.5)
        x = np.arange(-reach, reach+1)
        kernel = np.exp(-.5*(x*step/sigma)**2); kernel /= kernel.sum()
        # Independent scalar summation avoids assuming the production slice scheme.
        output = np.zeros_like(expected)
        for point in np.ndindex(expected.shape):
            for offset, weight in zip(x, kernel):
                other = list(point); other[axis] += offset
                if 0 <= other[axis] < expected.shape[axis]:
                    output[point] += expected[tuple(other)]*weight
        expected = output
    result = process_binary(mask, spacing, "smooth", sigma, 0, Event())
    np.testing.assert_array_equal(result, expected >= .5)


def test_holes_distinguish_3d_cavity_from_open_tunnel_and_size_cap():
    values = np.ones((9, 9, 9), int)
    values[:, 4, 4] = 0  # open along z, enclosed on each axial plane
    np.testing.assert_array_equal(calculate_postprocess(request(values, "fill_holes")).values, values)
    assert calculate_postprocess(request(values, "fill_holes", "slices")).values.all()
    values[:] = 1; values[4, 4, 4] = 0
    r = request(values, "fill_holes", spacing=(3., 2., .5), size_limit=2.99)
    assert calculate_postprocess(r).values[4, 4, 4] == 0
    assert calculate_postprocess(replace(r, size_limit=3.)).values.all()


@pytest.mark.parametrize("axis,area", [(0, 1.), (1, 1.5), (2, 6.)])
def test_hole_area_uses_each_native_plane_spacing(axis, area):
    values = np.ones((7, 7, 7), int); values[3, 3, 3] = 0
    r = request(values, "fill_holes", "slice", spacing=(3., 2., .5), plane=(axis, 3), size_limit=area-.01)
    assert calculate_postprocess(r).values[3, 3, 3] == 0
    assert calculate_postprocess(replace(r, size_limit=area)).values[3, 3, 3] == 1


def test_holes_use_face_connected_background_and_do_not_fill_exterior():
    values = np.ones((7, 7, 7), int); values[0, 0, 0] = values[1, 1, 1] = 0
    result = calculate_postprocess(request(values, "fill_holes")).values
    assert result[0, 0, 0] == 0 and result[1, 1, 1] == 1


def test_all_planes_fills_open_tunnel_and_uses_sequential_order():
    rng = np.random.default_rng(531)
    values = (rng.random((7, 7, 7)) > .35).astype(int)
    r = request(values, "fill_holes", "all_planes")
    actual = calculate_postprocess(r).values
    expected = values
    for axis in (0, 1, 2):
        expected = calculate_postprocess(request(expected, "fill_holes", "slices", plane=(axis, 0))).values
    np.testing.assert_array_equal(actual, expected)
    reverse = values
    for axis in (2, 1, 0):
        reverse = calculate_postprocess(request(reverse, "fill_holes", "slices", plane=(axis, 0))).values
    assert np.any(actual != reverse), "Fixture must expose the order dependence"
    with pytest.raises(ValueError, match="only for Fill holes"):
        calculate_postprocess(replace(r, operation="erode"))


def test_largest_and_small_islands_use_face_connectivity_and_physical_sizes():
    values = np.zeros((9, 9, 9), int)
    values[2, 2, 2:4] = 1; values[3, 3, 3] = 1; values[6, 6, 6:8] = 1
    largest = calculate_postprocess(request(values, "keep_largest")).values
    assert largest.sum() == 2 and largest[2, 2, 2] == 1  # deterministic tie
    r = request(values, "remove_small", spacing=(2., 2., 2.), size_limit=16.)
    result = calculate_postprocess(r).values
    assert result.sum() == 4 and result[3, 3, 3] == 0
    assert not calculate_postprocess(replace(r, size_limit=16.01)).values.any()


@pytest.mark.parametrize("operation", ["dilate", "erode", "fill_holes", "close", "smooth", "keep_largest"])
def test_other_labels_and_translated_mapped_locks_protect_add_and_remove(operation):
    values = np.zeros((9, 9, 9), int); values[2:7, 2:7, 2:7] = 1
    values[4, 4, 4] = 2; values[1, 4, 4] = 2
    lock_values = np.zeros_like(values); lock_values[1:8, 1:8, 2:9] = 9
    mapping = np.eye(4); mapping[0, 3] = 1
    r = request(values, operation, locks=(LockField(lock_values, mapping, (9,)),))
    result = calculate_postprocess(r)
    np.testing.assert_array_equal(result.values[1:8, 1:8, 1:8], values[1:8, 1:8, 1:8])
    assert (result.values[values == 2] == 2).all()


def test_cancel_and_history_limits_leave_original_unchanged():
    values = np.zeros((9, 9, 9), int); values[4, 4, 4] = 1
    r = request(values, "dilate", history_bytes=1)
    with pytest.raises(ValueError, match="Undo memory"):
        calculate_postprocess(r)
    r.cancel_event.set()
    with pytest.raises(EffectCancelled):
        calculate_postprocess(r)
    np.testing.assert_array_equal(r.original.values, values)


def test_shear_rejected_and_memory_bound_before_large_padding(monkeypatch):
    values = np.ones((7, 7, 7), int)
    r = request(values, "erode")
    affine = r.original.affine.copy(); affine[0, 1] = .2
    with pytest.raises(ValueError, match="sheared"):
        calculate_postprocess(replace(r, original=replace(r.original, affine=affine)))
    monkeypatch.setattr("piriview.segmentation.processing_memory.available_memory", lambda: 100)
    with pytest.raises(ValueError, match="RAM.*safe available budget"):
        calculate_postprocess(r)


def test_cancellation_between_planes_discards_partial_work(monkeypatch):
    import piriview.segmentation.postprocessing as module
    values = np.ones((7, 7, 7), int)
    r = request(values, "erode", "slices")
    real = module.process_binary
    def cancel_after_plane(*args):
        result = real(*args)
        r.cancel_event.set()
        return result
    monkeypatch.setattr(module, "process_binary", cancel_after_plane)
    with pytest.raises(EffectCancelled):
        calculate_postprocess(r)
    np.testing.assert_array_equal(r.original.values, values)


def test_standalone_mask_needs_no_scalar_source(tmp_path):
    from piriview.app.importing import ImportChoice, ImportRole
    from test_file_import import controller, write_nifti
    c = controller()
    path = write_nifti(tmp_path/"mask.nii", np.ones((6, 7, 8), np.int16)*7)
    scan = c.scan_import([path])
    choices = (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, "", True),)
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=True))
    item = c.segmentation.maps()[0]
    c.assign_series_to_cell(item.native_view_id, cell_id=0); c.select_cell(0)
    c.segment_tools.select(0, (item.segmentation_id, 7))
    result = apply(c, operation="erode", scope="volume")
    assert len(result.indices) and (c.segmentation.label()[0].values == 7).any()


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_controller_all_native_orientations_and_pending_save_guard(editing_controller, tmp_path, orientation):
    c = editing_controller
    c.set_orientation(0, orientation); c.set_slice(0, 3)
    stroke(c, [(3., 3.)])
    job = c.segment_tools.prepare_postprocess(0, operation="dilate", radius_mm=3.)
    assert job.request.plane == (("axial", "coronal", "sagittal").index(orientation), 3)
    with pytest.raises(ValueError, match="Finish or cancel"):
        save(c, tmp_path/"pending.piriview")
    result = calculate_postprocess(job.request)
    c.segment_tools.accept_effect(job, result); c.segment_tools.apply_effect(0)
    assert len(result.indices)


def apply(c, **options):
    job = c.segment_tools.prepare_postprocess(0, **options)
    result = calculate_postprocess(job.request)
    c.segment_tools.accept_effect(job, result)
    c.segment_tools.apply_effect(0)
    return result


def test_controller_one_undo_noop_and_late_result_guard(editing_controller):
    c = editing_controller; stroke(c, [(4., 4.)])
    original = c.segmentation.label()[0].values.copy()
    depth = len(c.segmentation._undo)
    result = apply(c, operation="dilate", scope="volume", radius_mm=2.)
    assert len(result.indices) and len(c.segmentation._undo) == depth+1
    committed = c.segmentation.label()[0].values.copy()
    c.segmentation.history(); np.testing.assert_array_equal(c.segmentation.label()[0].values, original)
    c.segmentation.history(True); np.testing.assert_array_equal(c.segmentation.label()[0].values, committed)
    apply(c, operation="keep_largest", scope="volume")
    assert len(c.segmentation._undo) == depth+1
    job = c.segment_tools.prepare_postprocess(0, operation="erode")
    result = calculate_postprocess(job.request)
    c.set_slice(0, c.navigation.state(0).slice_index+1)
    with pytest.raises(ValueError, match="target changed"):
        c.segment_tools.accept_effect(job, result)
    assert c.segmentation.stroke is None
    np.testing.assert_array_equal(c.segmentation.label()[0].values, committed)


@pytest.mark.parametrize("binary", [False, True])
def test_postprocessing_keeps_keys_and_project_training_values(editing_controller, tmp_path, binary):
    import nibabel as nib
    from piriview.segmentation.training_export import export_training_pair
    c = editing_controller; draw_key(c, 2)
    stroke(c, [(4., 4.)])
    keys = c.segmentation.label()[1].key_contours
    _, _, _, source = c.segment_tools.source(0)
    image = source.volume.copy()
    apply(c, operation="dilate", scope="volume", radius_mm=2.)
    expected = c.segmentation.label()[0].values.copy()
    assert c.segmentation.label()[1].key_contours == keys
    save(c, tmp_path/"post.piriview"); reload_into(c, tmp_path/"post.piriview")
    np.testing.assert_array_equal(c.segmentation.label()[0].values, expected)
    assert c.segmentation.label()[1].key_contours == keys
    pair = c.segment_tools.prepare_training_pair(0, c.segmentation.selected, binary=binary)
    path = export_training_pair(pair, tmp_path, "case_post")
    np.testing.assert_array_equal(np.asarray(nib.load(path/"case_post_image.nii.gz").dataobj).transpose(2, 1, 0), image)
    np.testing.assert_array_equal(np.asarray(nib.load(path/"case_post_seg.nii.gz").dataobj).transpose(2, 1, 0), expected)
