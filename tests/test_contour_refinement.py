"""Boundary accuracy and physical limits, independent of the refinement recipe."""
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
import numpy as np
import pytest
from piriview.core.roi import RoiAssistance
from piriview.segmentation.edge_guidance import prepare_edges, edge_path
from piriview.segmentation.refinement import RefinementOptions, refine_plane, source_plane
from piriview.segmentation.contours import KeyContour, calculate_interpolation, signed_distance, key_mask
from piriview.segmentation.effects import EffectCancelled, LockField
from test_segment_contours import request, key, draw_key, editing_controller
from test_project import save, reload_into


def phantom(spacing=(1., 1.), radius=20, initial=18):
    y, x = np.indices((96, 128))
    r = np.hypot((y-48)*spacing[0], (x-64)*spacing[1])
    image = np.where(r <= radius, np.where(r < 13, 100., 1000.), 20.)
    image += np.random.default_rng(123).normal(0, 15, image.shape)
    return r <= initial, image, r <= radius


def dice(a, b):
    return 2*np.count_nonzero(a & b)/(np.count_nonzero(a)+np.count_nonzero(b))


@pytest.mark.parametrize('spacing', [(1., 1.), (1.5, .5)])
@pytest.mark.parametrize('initial', [18, 22])
def test_refinement_improves_noisy_outer_boundary_inward_and_outward(spacing, initial):
    prior, image, target = phantom(spacing, initial=initial)
    before_image, before_mask = image.copy(), prior.copy()
    result, review = refine_plane(prior, image, spacing, RefinementOptions(True, 3), Event())
    assert dice(result, target) > .98 and dice(result, target) > dice(prior, target)+.07
    assert not review
    changed = result != prior
    assert np.abs(signed_distance(prior, spacing)[changed]).max() <= 3+1e-5
    assert result[48, 64]  # Bright outer rim must not turn the centre into a hole.
    np.testing.assert_array_equal(prior, before_mask)
    np.testing.assert_array_equal(image, before_image)


@pytest.mark.parametrize('shift', [0., .2, 1., 2.])
def test_displacement_limit_and_stronger_distant_edge(shift):
    prior, image, _ = phantom(radius=24)
    result, _ = refine_plane(prior, image, (1., 1.), RefinementOptions(True, shift), Event())
    changes = result != prior
    assert not np.any(changes & (np.abs(signed_distance(prior, (1., 1.))) > shift+1e-6))
    if shift < 1:
        np.testing.assert_array_equal(result, prior)


@pytest.mark.parametrize('kind', ['constant', 'nan', 'partial'])
def test_missing_or_weak_source_never_invents_boundary(kind):
    prior, image, _ = phantom()
    if kind == 'constant': image[:] = 2
    elif kind == 'nan': image[:] = np.nan
    else: image[:, 64:] = np.nan
    result, review = refine_plane(prior, image, (1., 1.), RefinementOptions(True, 3), Event())
    np.testing.assert_array_equal(result[~np.isfinite(image)], prior[~np.isfinite(image)])
    if kind != 'partial':
        assert review
        np.testing.assert_array_equal(result, prior)


def test_refinement_cancel_during_normal_search_and_invalid_options():
    prior, image, _ = phantom()
    class CancelDuringSearch:
        calls = 0
        def is_set(self):
            self.calls += 1
            return self.calls > 6
    with pytest.raises(EffectCancelled):
        refine_plane(prior, image, (1., 1.), RefinementOptions(True, 3), CancelDuringSearch())
    for value in (-1, float('nan'), float('inf'), 11):
        with pytest.raises(ValueError): RefinementOptions(True, value)


def test_directional_path_follows_ring_preserves_anchors_and_respects_bounds():
    y, x = np.indices((96, 96)); radius = np.hypot(y-48, x-48)
    image = np.where(radius <= 34, np.where(radius < 25, 100., 1000.), 20.)
    plane = SimpleNamespace(row_step=(0, 1, 0), column_step=(1, 0, 0))
    options = RoiAssistance()
    guide = prepare_edges(image, plane, options)
    path = edge_path(guide, (14, 48), (48, 82), 12)
    assert path[0] == (14, 48) and path[-1] == (48, 82)
    # Densely measure every line segment, not only compressed vertices.
    dense = np.concatenate([np.linspace(a, b, 20) for a, b in zip(path, path[1:])])
    assert np.max(np.abs(np.linalg.norm(dense-48, axis=1)-34)) < 1.5
    assert len(path) < 20
    np.testing.assert_array_equal(image, guide.pixels)
    with pytest.raises(ValueError, match='closer|margin'):
        large = prepare_edges(np.ones((400, 400)), plane, options)
        edge_path(large, (0, 0), (399, 399), 1)


def test_directional_search_budget_fails_without_changing_source(monkeypatch):
    from piriview.segmentation import edge_guidance
    image = np.arange(400, dtype=float).reshape(20, 20)
    original = image.copy()
    plane = SimpleNamespace(row_step=(0, 1, 0), column_step=(1, 0, 0))
    guide = prepare_edges(image, plane, RoiAssistance())
    monkeypatch.setattr(edge_guidance, 'MAX_PATH_STATES', 3)
    with pytest.raises(ValueError, match='too complex'):
        edge_path(guide, (2, 2), (18, 18), 1)
    np.testing.assert_array_equal(image, original)


@pytest.mark.parametrize('axis', [0, 1, 2])
def test_native_source_sampling_reflection_translation_and_axis(axis):
    r = request((key(2, axis=axis), key(5, axis=axis)), axis)
    shape = r.original.values.shape
    image = np.arange(np.prod(shape)).reshape(shape)
    matrix = np.eye(4); matrix[0, 0] = -1; matrix[0, 3] = shape[2]-1
    r = replace(r, image=image, mask_to_image=matrix)
    result = source_plane(r, 3, tuple(n for a, n in enumerate(shape) if a != axis))
    np.testing.assert_array_equal(result, np.take(image[:, :, ::-1], 3, axis=axis))


@pytest.mark.parametrize('operation', ['add', 'remove', 'replace'])
def test_refinement_keeps_exact_keys_mapped_locks_and_original_range(operation):
    shape = (7, 96, 128)
    prior, image, target = phantom()
    angle = np.linspace(0, 2*np.pi, 128, endpoint=False)
    points = tuple(zip(48+18*np.sin(angle), 64+18*np.cos(angle)))
    keys = tuple(KeyContour(0, index, points, points) for index in (1, 5))
    r = request(keys, operation=operation)
    values = np.zeros(shape, dtype=np.int64)
    if operation != 'add': values[:] = 1
    item = replace(r.original, values=values, affine=np.eye(4))
    locks = np.zeros(shape, dtype=np.uint8); locks[:, 48, 83] = 9
    matrix = np.eye(4); matrix[0, 3] = 1
    r = replace(r, original=item, image=np.broadcast_to(image, shape), mask_to_image=np.eye(4),
                refinement=RefinementOptions(True, 3), locks=(LockField(locks, matrix, (9,)),))
    baseline = calculate_interpolation(replace(r, refinement=RefinementOptions()))
    result = calculate_interpolation(r)
    for index in (0, 1, 5, 6):
        np.testing.assert_array_equal(result.values[index], baseline.values[index])
    assert result.values[3, 48, 82] == values[3, 48, 82]
    assert np.any(result.values[3] != baseline.values[3])
    assert not result.values.flags.writeable and np.array_equal(r.original.values, values)


@pytest.mark.parametrize('orientation', ['axial', 'coronal', 'sagittal'])
def test_refined_controller_source_window_history_project_and_export(editing_controller, tmp_path, orientation):
    c = editing_controller; s = c.segmentation
    draw_key(c, 2, orientation=orientation); draw_key(c, 6, orientation=orientation)
    keys = s.label()[1].key_contours
    options = RefinementOptions(True, 3)
    job = c.segment_tools.prepare_interpolation(0, 'add', refinement=options)
    assert not job.request.image.flags.writeable and not job.request.mask_to_image.flags.writeable
    result = calculate_interpolation(job.request)
    c.apply_ct_window_preset(0, 'Lung')
    np.testing.assert_array_equal(calculate_interpolation(job.request).values, result.values)
    before = len(s._undo)
    c.segment_tools.accept_effect(job, result); c.segment_tools.apply_effect(0)
    assert len(s._undo) == before+1 and s.label()[1].key_contours == keys
    s.history(); assert not s.label()[0].values.any()
    s.history(True); np.testing.assert_array_equal(s.label()[0].values, result.values)
    save(c, tmp_path/'refined.piriview'); reload_into(c, tmp_path/'refined.piriview')
    np.testing.assert_array_equal(s.label()[0].values, result.values)
    assert s.label()[1].key_contours == keys
    from piriview.segmentation.training_export import export_training_pair
    import nibabel as nib
    for binary in (False, True):
        pair = c.segment_tools.prepare_training_pair(0, s.selected, binary=binary)
        folder = export_training_pair(pair, tmp_path, 'binary' if binary else 'multi')
        name = 'binary' if binary else 'multi'
        image = nib.load(folder/(name+'_image.nii.gz')); mask = nib.load(folder/(name+'_seg.nii.gz'))
        np.testing.assert_array_equal(image.affine, mask.affine)
        np.testing.assert_array_equal(np.asanyarray(mask.dataobj).transpose(2, 1, 0), result.values)
        np.testing.assert_array_equal(np.asanyarray(image.dataobj).transpose(2, 1, 0), job.request.image)


def test_refined_result_rejected_after_source_context_changes(editing_controller):
    c = editing_controller
    draw_key(c, 2); draw_key(c, 6)
    job = c.segment_tools.prepare_interpolation(0, 'add', refinement=RefinementOptions(True))
    result = calculate_interpolation(job.request)
    c.set_slice(0, 3)
    with pytest.raises(ValueError, match='target changed'):
        c.segment_tools.accept_effect(job, result)
    assert not c.segmentation.label()[0].values.any()
