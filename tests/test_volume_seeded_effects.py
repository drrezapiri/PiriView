"""Original-grid 3D threshold, donor support growth and single-owner transactions."""
from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from piriview.segmentation.effects import EffectRequest, LockField, calculate_effect, EffectCancelled
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.imaging.file_loader import load_file
from test_segment_editing import editing_controller, stroke
from test_project import save, reload_into


def request(image, *, values=None, **kwargs):
    image = np.asarray(image, dtype=float)
    if image.ndim == 2:
        image = image[None]
    values = np.zeros(image.shape, np.int64) if values is None else np.asarray(values, np.int64)
    values.flags.writeable = False
    affine = np.eye(4)
    item = LabelMap("test", "", "Test", values, affine, "image", (SegmentLabel(1, "One", (255, 0, 0)),), "")
    base = EffectRequest(item, 1, image, np.eye(4), (), (1., 1.), False, Event(), 256*1024*1024)
    return replace(base, **kwargs)


@pytest.mark.parametrize("orientation,axis", [("axial", 0), ("coronal", 1), ("sagittal", 2)])
def test_volume_threshold_range_original_values_history_project_export(editing_controller, tmp_path, orientation, axis):
    c = editing_controller; s = c.segmentation
    c.set_orientation(0, orientation)
    _, _, _, dataset = c.segment_tools.source(0)
    original = dataset.volume.copy()
    lo, hi = np.percentile(original, (20, 80))
    expected = (original >= lo) & (original <= hi)
    indices = np.arange(original.shape[axis])
    bounded = (indices >= 2) & (indices <= 4)
    dims = [1, 1, 1]; dims[axis] = len(indices)
    expected &= bounded.reshape(dims)
    before = s.label()[0]; history = len(s._undo)
    count = c.segment_tools.preview_volume_threshold(0, (lo, hi), slice_range=(2, 4))
    assert count == expected.sum()
    assert s.label()[0] is before and not before.values.any()
    np.testing.assert_array_equal(s.stroke.values != 0, expected)
    c.apply_ct_window_preset(0, "Bone")
    c.segment_tools.apply_effect(0)
    assert len(s._undo) == history+1
    np.testing.assert_array_equal(dataset.volume, original)
    np.testing.assert_array_equal(s.label()[0].values != 0, expected)
    s.history(); assert not s.label()[0].values.any()
    s.history(True)
    path = tmp_path / "threshold.nii.gz"
    c.segment_tools.export(s.selected, path)
    np.testing.assert_array_equal(load_file(path)[0].pixels != 0, expected)
    save(c, tmp_path / "threshold.piriview")
    reload_into(c, tmp_path / "threshold.piriview")
    np.testing.assert_array_equal(s.label()[0].values != 0, expected)
    c.segment_tools.preview_volume_threshold(0, (lo, hi), erase=True)
    c.segment_tools.apply_effect(0)
    assert not s.label()[0].values.any()


def test_volume_full_noop_nonfinite_budget_and_range_validation(editing_controller):
    c = editing_controller; s = c.segmentation
    _, _, _, dataset = c.segment_tools.source(0)
    dataset.volume = dataset.volume.astype(float)
    dataset.volume.reshape(-1)[:3] = [np.nan, np.inf, -np.inf]
    assert c.segment_tools.preview_volume_threshold(0, (-1e9, 1e9)) == dataset.volume.size-3
    c.segment_tools.apply_effect(0)
    undo = len(s._undo)
    assert c.segment_tools.preview_volume_threshold(0, (-1e9, 1e9)) == 0
    c.segment_tools.apply_effect(0)
    assert len(s._undo) == undo
    for slices in ((3, 2), (-1, 2), (0, 1000), (0., 1)):
        with pytest.raises(ValueError, match="slice range"):
            c.segment_tools.preview_volume_threshold(0, (0, 1), slice_range=slices)
        assert s.stroke is None
    s.HISTORY_BYTES = 1
    with pytest.raises(ValueError, match="undo budget"):
        c.segment_tools.preview_volume_threshold(0, (-1e9, 1e9), erase=True)
    assert s.stroke is None and len(s._undo) == undo


@pytest.mark.parametrize("change", ["slice", "cell", "lock", "selection", "alignment", "cancel"])
def test_worker_late_results_never_revive_cancelled_or_stale_drafts(editing_controller, change):
    c = editing_controller; s = c.segmentation
    job = c.segment_tools.prepare_effect(0, (-1e9, 1e9), scope="volume")
    assert job.draft.values is job.request.original.values and job.draft.computing
    assert not job.request.image.flags.writeable
    with pytest.raises(ValueError, match="Wait"):
        c.segment_tools.apply_effect(0)
    result = calculate_effect(job.request)
    if change == "slice": c.set_slice(0, 2)
    elif change == "cell": c.select_cell(1)
    elif change == "lock": s.update_label(s.selected, locked=True)
    elif change == "selection": s.select(None)
    elif change == "alignment": c.imaging._alignment_revision += 1
    else: s.cancel_stroke()
    with pytest.raises(ValueError):
        c.segment_tools.accept_effect(job, result)
    assert s.stroke is None and not s.maps()[0].values.any()
    assert job.request.cancel_event.is_set()


def test_cancelled_worker_and_replaced_draft_are_isolated(editing_controller):
    c = editing_controller
    first = c.segment_tools.prepare_effect(0, (0, 100), scope="volume")
    second = c.segment_tools.prepare_effect(0, (0, 200), scope="volume")
    with pytest.raises(EffectCancelled): calculate_effect(first.request)
    c.segment_tools.accept_effect(second, calculate_effect(second.request))
    with pytest.raises(ValueError): c.segment_tools.accept_effect(first, calculate_effect(second.request))
    assert c.segmentation.stroke is second.draft


def test_threshold_shared_locks_and_selected_only_remove(editing_controller):
    c = editing_controller; s = c.segmentation
    first = s.selected
    stroke(c, [(3., 3.)])
    s.update_label(first, locked=True)
    second = c.segment_tools.new(0, "Second", first[0])
    c.segment_tools.preview_volume_threshold(0, (-1e9, 1e9))
    c.segment_tools.apply_effect(0)
    assert (s.label()[0].values == first[1]).sum() == 1
    c.segment_tools.preview_volume_threshold(0, (-1e9, 1e9), erase=True)
    c.segment_tools.apply_effect(0)
    assert np.count_nonzero(s.label()[0].values) == 1
    c.segment_tools.new(0, "Other owner")
    c.segment_tools.preview_volume_threshold(0, (-1e9, 1e9))
    assert np.count_nonzero(s.stroke.values) == s.stroke.values.size-1


def test_seed_connectivity_and_fixed_support():
    req = request(np.eye(5), kind="seeded", plane=(0, 0), seed=(2, 2))
    assert calculate_effect(req).selected_count == 1
    assert calculate_effect(replace(req, connectivity=8)).selected_count == 5
    # A solid square with a one-pixel bridge: support 3 stops the bridge.
    image = np.zeros((9, 13)); image[2:7, 1:5] = 1; image[2:7, 8:12] = 1; image[4, 5:8] = 1
    req = request(image, kind="seeded", plane=(0, 0), seed=(4, 2))
    loose = calculate_effect(req)
    strict = calculate_effect(replace(req, min_contacts=3))
    assert loose.values[0, 4, 10] == 1 and strict.values[0, 4, 10] == 0
    # Support counts come from the fixed eligibility field, not BFS visit order.
    req = request(np.ones((5, 5)), kind="seeded", plane=(0, 0), seed=(2, 2), min_contacts=4)
    assert calculate_effect(req).selected_count == 9
    assert calculate_effect(replace(req, connectivity=8, min_contacts=8)).selected_count == 9
    isolated = request([[1]], kind="seeded", plane=(0, 0), seed=(0, 0), min_contacts=4)
    assert calculate_effect(isolated).selected_count == 1


def test_seed_locks_are_barriers_and_do_not_contribute_support():
    image = np.ones((1, 5, 7))
    locks = np.zeros_like(image, dtype=np.int64); locks[:, :, 3] = 2
    req = request(image, kind="seeded", plane=(0, 0), seed=(2, 1),
                  locks=(LockField(locks, np.eye(4), (2,)),))
    result = calculate_effect(req)
    assert result.selected_count == 15 and not result.values[:, :, 3:].any()
    strict = calculate_effect(replace(req, min_contacts=4))
    assert strict.selected_count == 3
    with pytest.raises(ValueError, match="Seed must"):
        calculate_effect(replace(req, seed=(2, 3)))
    with pytest.raises(ValueError, match="Seed must"):
        calculate_effect(replace(req, threshold=(2, 3)))


def test_seed_physical_area_affine_cap_determinism_and_remove():
    req = request(np.ones((1, 9, 9)), kind="seeded", plane=(0, 0), seed=(4, 4), max_area_cm2=.25)
    affine = np.eye(4); affine[:3, :3] = [[2, 1, 0], [0, 3, 0], [0, 0, 5]]
    req = replace(req, original=replace(req.original, affine=affine), mask_to_image=np.eye(4))
    result = calculate_effect(req)
    assert result.selected_count == 4 and result.capped  # floor(25 mm² / 6 mm²)
    np.testing.assert_array_equal(result.indices, calculate_effect(req).indices)
    assert not result.values.flags.writeable and not result.indices.flags.writeable
    values = np.ones((1, 9, 9), np.int64); values[:, :, 5:] = 2
    removal = replace(req, erase=True, max_area_cm2=100, original=replace(req.original, values=values))
    result = calculate_effect(removal)
    assert not result.values[:, :, :5].any() and np.all(result.values[:, :, 5:] == 2)
    with pytest.raises(ValueError, match="smaller than one"):
        calculate_effect(replace(req, max_area_cm2=.001))


def test_seeded_3d_small_growth_ignores_total_extent_limit():
    image = np.ones((12, 12, 12))
    # Scale the former extent threshold down to 128 voxels; the sparse path has no
    # equivalent whole-volume gate and the physical growth cap remains authoritative.
    assert image.size > 128
    result = calculate_effect(request(image, kind="seeded3d", seed=(6, 6, 6),
                                      connectivity=6, max_volume_ml=.025))
    assert result.selected_count == 25
    assert result.capped


def test_seeded_3d_physical_cap_counts_only_new_changes():
    image = np.ones((5, 5, 5))
    values = np.zeros(image.shape, np.int64)
    values[2] = 1  # Existing selected voxels remain traversable at no volume cost.
    req = request(image, values=values, kind="seeded3d", seed=(2, 2, 2),
                  connectivity=6, max_volume_ml=.032)
    affine = np.diag([2., 2., 2., 1.])  # 8 mm³ = .008 mL per changed voxel.
    result = calculate_effect(replace(req, original=replace(req.original, affine=affine)))
    assert result.selected_count == len(result.indices) == 4
    assert result.physical_size == pytest.approx(.032)
    assert np.count_nonzero(result.values != values) == 4


def test_seeded_3d_seed_outside_threshold_still_fails_atomically():
    image = np.ones((5, 5, 5)); image[2, 2, 2] = 0
    req = request(image, kind="seeded3d", seed=(2, 2, 2), connectivity=26)
    with pytest.raises(ValueError, match="Seed must satisfy"):
        calculate_effect(req)
    assert not req.original.values.any()


def test_seeded_3d_slice_range_remains_a_growth_barrier():
    req = request(np.ones((7, 5, 5)), kind="seeded3d", seed=(3, 2, 2),
                  connectivity=6, image_range=(0, 2, 4), max_volume_ml=1.)
    result = calculate_effect(req)
    expected = np.zeros((7, 5, 5), bool); expected[2:5] = True
    np.testing.assert_array_equal(result.values != 0, expected)


def test_seeded_3d_locks_and_fixed_minimum_contact_are_preserved():
    image = np.ones((5, 5, 5))
    locks = np.zeros(image.shape, np.int64); locks[:, :, 3] = 9
    blocked = request(image, kind="seeded3d", seed=(2, 2, 1), connectivity=6,
                      locks=(LockField(locks, np.eye(4), (9,)),), max_volume_ml=1.)
    result = calculate_effect(blocked)
    assert result.selected_count == 75
    assert not result.values[:, :, 3:].any()
    strict = request(image, kind="seeded3d", seed=(2, 2, 2), connectivity=6,
                     min_contacts=6, max_volume_ml=1.)
    assert calculate_effect(strict).selected_count == 27


def test_seeded_3d_memory_cancel_and_history_failures_are_atomic(monkeypatch):
    import piriview.segmentation.effects as effects
    monkeypatch.setattr(effects, "MAX_GROW_FRONTIER", 1)
    bounded = request(np.ones((5, 5, 5)), kind="seeded3d", seed=(2, 2, 2),
                      connectivity=6)
    with pytest.raises(ValueError, match="working-memory"):
        calculate_effect(bounded)
    assert not bounded.original.values.any()
    monkeypatch.setattr(effects, "MAX_GROW_FRONTIER", 250000)
    class CancelDuringGrowth:
        calls = 0
        def is_set(self):
            self.calls += 1
            return self.calls > 2
    cancelled = request(np.ones((9, 9, 9)), kind="seeded3d", seed=(4, 4, 4),
                        connectivity=6, cancel_event=CancelDuringGrowth())
    with pytest.raises(EffectCancelled):
        calculate_effect(cancelled)
    assert not cancelled.original.values.any()
    limited = request(np.ones((3, 3, 3)), kind="seeded3d", seed=(1, 1, 1),
                      connectivity=6, history_bytes=0)
    with pytest.raises(ValueError, match="undo budget"):
        calculate_effect(limited)
    assert not limited.original.values.any()


def test_seeded_2d_growth_is_unchanged_by_sparse_3d_path():
    req = request(np.ones((1, 5, 5)), kind="seeded", plane=(0, 0), seed=(2, 2),
                  connectivity=4, max_area_cm2=1.)
    result = calculate_effect(req)
    assert result.selected_count == 25
    assert np.all(result.values == 1)


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_seed_controller_original_plane_apply_project(editing_controller, tmp_path, orientation):
    c = editing_controller; s = c.segmentation
    c.set_orientation(0, orientation); c.set_slice(0, 3)
    job = c.segment_tools.prepare_effect(0, (-1e9, 1e9), kind="seeded", point=(3., 3.),
                                         connectivity=8, min_contacts=3, max_area_cm2=.3)
    result = calculate_effect(job.request)
    c.segment_tools.accept_effect(job, result)
    expected = result.values.copy(); before = len(s._undo)
    assert result.selected_count > 0 and not s.label()[0].values.any()
    c.segment_tools.apply_effect(0)
    assert len(s._undo) == before+1
    save(c, tmp_path / "grow.piriview"); reload_into(c, tmp_path / "grow.piriview")
    np.testing.assert_array_equal(s.label()[0].values, expected)


def test_mapped_source_coverage_range_and_locked_grid():
    image = np.zeros((3, 5, 7)); image[1, 2, 3] = 1
    matrix = np.eye(4); matrix[0, 3] = 1
    req = request(image, mask_to_image=matrix, image_range=(0, 1, 1))
    result = calculate_effect(req)
    assert result.values[1, 2, 2] == 1 and result.selected_count == 1
    assert not calculate_effect(replace(req, image_range=(0, 2, 2))).values.any()
    locked = np.zeros((3, 5, 7), np.int64); locked[1, 2, 3] = 9
    assert not calculate_effect(replace(req, locks=(LockField(locked, matrix, (9,)),))).values.any()
    matrix = np.eye(4); matrix[0, 3] = 100
    assert not calculate_effect(replace(req, mask_to_image=matrix)).values.any()


def test_shared_pet_grid_and_fusion_threshold_use_the_correct_original_source(tmp_path):
    from test_segment_associations import setup_pair
    from piriview.segmentation.models import SegmentAssociation
    c, ids, _, _, prepared = setup_pair(tmp_path)
    c.commit_import(prepared)
    selected = c.segment_tools.new(0, "Shared effect")
    c.segmentation.set_associations(selected[0], (SegmentAssociation(ids[0]), SegmentAssociation(ids[1])))
    c.select_cell(1); c.set_slice(1, 2)
    pet = c.imaging.loaded_dataset(ids[1])
    value = float(pet.volume[2, 2, 2])
    job = c.segment_tools.prepare_effect(1, (value, value), scope="range", slice_range=(2, 2))
    result = calculate_effect(job.request)
    assert result.values[4, 4, 4] == selected[1]
    assert not result.values[:3].any() and not result.values[5:].any()
    c.segmentation.cancel_stroke()
    fusion = c.imaging.add_fusion(*ids, description="Effects fusion", window_center=50,
                                  window_width=400, pet_display=c.navigation.pet_display(1))
    c.assign_series_to_cell(fusion.dataset_id, cell_id=2); c.select_cell(2)
    ct = c.imaging.loaded_dataset(ids[0])
    lo, hi = np.percentile(ct.volume, (40, 60))
    job = c.segment_tools.prepare_effect(2, (lo, hi), scope="volume")
    np.testing.assert_array_equal(job.request.image, ct.volume)
    result = calculate_effect(job.request)
    np.testing.assert_array_equal(result.values != 0, (ct.volume >= lo) & (ct.volume <= hi))
    c.segment_tools.accept_effect(job, result)
    c.segment_tools.apply_effect(2)
    assert c.segmentation.get(selected[0]).values is result.values


@pytest.mark.parametrize("kind", ["threshold", "seeded"])
def test_new_effects_block_pending_saves_and_export_training_after_apply(editing_controller, tmp_path, kind):
    from piriview.segmentation.training_export import export_training_pair
    c = editing_controller; s = c.segmentation
    job = c.segment_tools.prepare_effect(0, (0, 500), kind=kind,
                                         scope="volume" if kind == "threshold" else "slice", point=(3., 3.))
    for reviewing in (False, True):
        if reviewing:
            c.segment_tools.accept_effect(job, calculate_effect(job.request))
        with pytest.raises(ValueError): save(c, tmp_path / "pending.piriview")
        with pytest.raises(ValueError): c.segment_tools.export(s.selected, tmp_path / "pending.nii")
        with pytest.raises(ValueError): c.segment_tools.prepare_training_pair(0, s.selected)
    c.segment_tools.apply_effect(0)
    for binary in (False, True):
        case = "binary" if binary else "multiclass"
        pair = c.segment_tools.prepare_training_pair(0, s.selected, binary=binary)
        exported = export_training_pair(pair, tmp_path, case)
        np.testing.assert_array_equal(load_file(exported / f"{case}_image.nii.gz")[0].pixels,
                                      c.segment_tools.source(0)[3].volume)
        np.testing.assert_array_equal(load_file(exported / f"{case}_seg.nii.gz")[0].pixels,
                                      s.label()[0].values != 0 if binary else s.label()[0].values)


def test_cancellation_and_working_memory_guards(monkeypatch):
    import piriview.segmentation.effects as effects
    req = request(np.ones((9, 9)), kind="seeded", plane=(0, 0), seed=(4, 4))
    monkeypatch.setattr(effects, "MAX_GROW_PLANE_PIXELS", 10)
    with pytest.raises(ValueError, match="working-memory"): calculate_effect(req)
    monkeypatch.setattr(effects, "MAX_GROW_PLANE_PIXELS", 100)
    monkeypatch.setattr(effects, "MAX_GROW_FRONTIER", 1)
    with pytest.raises(ValueError, match="working-memory"): calculate_effect(req)
    class CancelAfterBatch:
        calls = 0
        def is_set(self):
            self.calls += 1
            return self.calls > 2
    req = request(np.ones((2, 300, 300)), cancel_event=CancelAfterBatch())
    with pytest.raises(EffectCancelled): calculate_effect(req)
    assert not req.original.values.any()
