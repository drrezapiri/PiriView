"""Additive area/volume budgets and bounded native 3D transactions."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.segmentation.effects import calculate_effect, LockField, EffectCancelled
from piriview.imaging.file_loader import load_file
from test_volume_seeded_effects import request
from test_segment_editing import editing_controller
from test_project import save, reload_into


@pytest.mark.parametrize("kind", ["seeded", "seeded3d"])
def test_repeated_seed_spends_budget_only_on_new_voxels(kind):
    req = request(np.ones((7, 9, 11)), kind=kind, plane=(0, 3),
                  seed=(3, 4, 5) if kind == "seeded3d" else (4, 5),
                  connectivity=6 if kind == "seeded3d" else 4,
                  max_area_cm2=.1, max_volume_ml=.01)
    first = calculate_effect(req)
    second = calculate_effect(replace(req, original=replace(req.original, values=first.values)))
    assert len(first.indices) == len(second.indices) == 10
    assert np.count_nonzero(second.values) == 20
    assert np.all(second.values[first.values == 1] == 1)
    assert second.physical_size == pytest.approx(.01 if kind == "seeded3d" else .1)
    # Fully selected space may be traversed, but never creates a phantom edit.
    full = replace(req, original=replace(req.original, values=np.ones(req.image.shape, np.int64)))
    assert not len(calculate_effect(full).indices)


def test_3d_connectivity_support_and_seed_exception():
    image = np.zeros((5, 5, 5)); image[np.arange(5), np.arange(5), np.arange(5)] = 1
    req = request(image, kind="seeded3d", seed=(2, 2, 2), connectivity=6)
    assert calculate_effect(req).selected_count == 1
    assert calculate_effect(replace(req, connectivity=26)).selected_count == 5
    # Two blocks joined by a line. Fixed support 3 excludes the line centre.
    image = np.zeros((7, 7, 13)); image[1:6, 1:6, 1:5] = 1; image[1:6, 1:6, 8:12] = 1
    image[3, 3, 5:8] = 1
    req = request(image, kind="seeded3d", seed=(3, 3, 2), connectivity=6)
    assert calculate_effect(req).values[3, 3, 10] == 1
    assert calculate_effect(replace(req, min_contacts=3)).values[3, 3, 10] == 0
    req = request(np.ones((5, 5, 5)), kind="seeded3d", seed=(2, 2, 2), connectivity=26, min_contacts=26)
    assert calculate_effect(req).selected_count == 27
    req = request([[[1]]], kind="seeded3d", seed=(0, 0, 0), connectivity=6, min_contacts=6)
    assert calculate_effect(req).selected_count == 1


def test_3d_volume_uses_affine_determinant_and_physical_distance():
    req = request(np.ones((9, 9, 9)), kind="seeded3d", seed=(4, 4, 4), connectivity=6, max_volume_ml=.121)
    affine = np.eye(4); affine[:3, :3] = [[-2, 1, 0], [0, 3, 0], [0, 0, 5]]
    req = replace(req, original=replace(req.original, affine=affine))
    result = calculate_effect(req)
    assert len(result.indices) == 4  # 30 mm³ per voxel, including reflection/shear
    assert result.physical_size == pytest.approx(.12)
    assert result.values[4, 4, 3] and result.values[4, 4, 5]
    np.testing.assert_array_equal(result.indices, calculate_effect(req).indices)
    with pytest.raises(ValueError, match="smaller than one"):
        calculate_effect(replace(req, max_volume_ml=.001))


def test_existing_regions_never_bypass_threshold_support_or_mapped_locks():
    image = np.ones((5, 5, 9)); image[:, :, 4] = np.nan
    old = np.ones(image.shape, np.int64); old[:, :, 6:] = 0
    req = request(image, values=old, kind="seeded3d", seed=(2, 2, 2), connectivity=6)
    assert not len(calculate_effect(req).indices)
    image[:, :, 4] = 1
    locked = np.zeros(image.shape, np.int64); locked[:, :, 5] = 9
    matrix = np.eye(4); matrix[0, 3] = 1  # locked x5 protects mask x4
    req = replace(req, image=image, locks=(LockField(locked, matrix, (9,)),))
    assert not len(calculate_effect(req).indices)
    with pytest.raises(ValueError, match="Seed must"):
        calculate_effect(replace(req, seed=(2, 2, 4)))
    # With the barrier removed, new foreground is reached through existing voxels.
    assert len(calculate_effect(replace(req, locks=())).indices) == 75


def test_3d_remove_changes_only_selected_label_with_physical_cap():
    old = np.ones((5, 5, 7), np.int64); old[:, :, 4:] = 2
    req = request(np.ones(old.shape), values=old, kind="seeded3d", seed=(2, 2, 2),
                  connectivity=6, erase=True, max_volume_ml=.01)
    result = calculate_effect(req)
    assert len(result.indices) == 10 and np.count_nonzero(result.values == 0) == 10
    assert np.all(result.values[:, :, 4:] == 2)
    with pytest.raises(ValueError, match="Seed must"):
        calculate_effect(replace(req, seed=(2, 2, 5)))


@pytest.mark.parametrize("axis", [0, 1, 2])
def test_3d_range_on_mapped_source_grid_and_cropped_working_extent(axis, monkeypatch):
    import piriview.segmentation.effects as effects
    image = np.ones((7, 7, 7))
    matrix = np.eye(4); matrix[2-axis, 3] = 1
    req = request(image, kind="seeded3d", seed=(2, 2, 2), connectivity=6,
                  mask_to_image=matrix, image_range=(axis, 2, 4))
    # The sparse 3D path has no whole-extent voxel gate; the mapped range is
    # still the authoritative growth boundary.
    result = calculate_effect(req)
    expected = np.zeros(image.shape, bool)
    slices = [slice(None)]*3; slices[axis] = slice(1, 4); expected[tuple(slices)] = True
    np.testing.assert_array_equal(result.values != 0, expected)
    bad = list(req.seed); bad[axis] = 5
    with pytest.raises(ValueError, match="growth range"):
        calculate_effect(replace(req, seed=tuple(bad)))


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_3d_controller_repeated_apply_scroll_history_project_export(editing_controller, tmp_path, orientation):
    from piriview.segmentation.training_export import export_training_pair
    c = editing_controller; s = c.segmentation
    c.set_orientation(0, orientation); c.set_slice(0, 3)
    image = c.segment_tools.source(0)[3].volume.copy()
    before = len(s._undo)
    states = []
    for _ in range(2):
        job = c.segment_tools.prepare_effect(0, (-1e9, 1e9), kind="seeded3d", point=(3., 3.),
                connectivity=26, min_contacts=3, max_volume_ml=.06, scope="range", slice_range=(2, 4))
        result = calculate_effect(job.request)
        assert len(result.indices) == 10  # fixture native voxel = 6 mm³
        c.segment_tools.accept_effect(job, result); c.segment_tools.apply_effect(0)
        states.append(s.label()[0].values.copy())
    assert len(s._undo) == before+2 and np.count_nonzero(states[-1]) == 20
    c.set_slice(0, 4); c.apply_ct_window_preset(0, "Bone")
    np.testing.assert_array_equal(s.label()[0].values, states[-1])
    s.history(); np.testing.assert_array_equal(s.label()[0].values, states[0]); s.history(True)
    path = tmp_path / "grow.nii.gz"; c.segment_tools.export(s.selected, path)
    np.testing.assert_array_equal(load_file(path)[0].pixels, states[-1])
    for binary in (False, True):
        case = "binary" if binary else "multiclass"
        target = export_training_pair(c.segment_tools.prepare_training_pair(0, s.selected, binary=binary), tmp_path, case)
        np.testing.assert_array_equal(load_file(target/f"{case}_image.nii.gz")[0].pixels, image)
        np.testing.assert_array_equal(load_file(target/f"{case}_seg.nii.gz")[0].pixels, states[-1] != 0 if binary else states[-1])
    save(c, tmp_path / "grow.piriview"); reload_into(c, tmp_path / "grow.piriview")
    np.testing.assert_array_equal(s.label()[0].values, states[-1])
    np.testing.assert_array_equal(c.segment_tools.source(0)[3].volume, image)


@pytest.mark.parametrize("change", ["slice", "selection", "lock", "cancel"])
def test_3d_stale_worker_never_commits(editing_controller, change):
    c = editing_controller; s = c.segmentation
    job = c.segment_tools.prepare_effect(0, (-1e9, 1e9), kind="seeded3d", point=(3., 3.), scope="volume", connectivity=6)
    result = calculate_effect(job.request)
    before = len(s._undo)
    if change == "slice": c.set_slice(0, 2)
    elif change == "selection": s.select(None)
    elif change == "lock": s.update_label(s.selected, locked=True)
    else: s.cancel_stroke()
    with pytest.raises(ValueError): c.segment_tools.accept_effect(job, result)
    assert not s.maps()[0].values.any() and s.stroke is None
    assert len(s._undo) == before + (change == "lock")


def test_3d_guards_are_atomic_and_cancel_traversal_without_new_voxels(monkeypatch):
    import piriview.segmentation.effects as effects
    req = request(np.ones((9, 9, 9)), kind="seeded3d", seed=(4, 4, 4), connectivity=6)
    for kwargs in ({"max_volume_ml": float("nan")}, {"max_volume_ml": 0},
                   {"connectivity": 4}, {"min_contacts": 7}, {"history_bytes": 1}):
        with pytest.raises(ValueError): calculate_effect(replace(req, **kwargs))
        assert not req.original.values.any()
    monkeypatch.setattr(effects, "MAX_GROW_FRONTIER", 1)
    with pytest.raises(ValueError, match="working-memory"): calculate_effect(req)
    monkeypatch.setattr(effects, "MAX_GROW_FRONTIER", 250000)
    class CancelDuringTraversal:
        calls = 0
        def is_set(self):
            self.calls += 1
            return self.calls > 3
    old = np.ones((15, 15, 15), np.int64)
    req = request(np.ones(old.shape), values=old, kind="seeded3d", seed=(7, 7, 7),
                  connectivity=6, cancel_event=CancelDuringTraversal())
    with pytest.raises(EffectCancelled): calculate_effect(req)


@pytest.mark.parametrize("preview_ready", [False, True])
def test_removed_source_cannot_receive_a_late_seeded_preview(editing_controller, preview_ready):
    from piriview.segmentation.smart_seed import SmartSeedOptions

    c = editing_controller
    owner = c.segmentation
    original, _ = owner.label()
    source_id = original.target_dataset_id
    job = c.segment_tools.prepare_effect(0, (0, 1000), kind="seeded3d", scope="volume",
        connectivity=6, point=(3, 3), max_volume_ml=.1,
        smart_seed=SmartSeedOptions(auto_threshold=False, compact=False))
    result = calculate_effect(job.request)
    assert result.indices.size > 0
    if preview_ready:
        c.segment_tools.accept_effect(job, result)
    with pytest.raises(ValueError, match="Finish or cancel"):
        c.plan_series_removal(source_id)
    assert owner.get(original.segmentation_id) is original
    assert not original.values.any()
    owner.cancel_stroke()
    c.remove_series(c.plan_series_removal(source_id))
    assert job.request.cancel_event.is_set()
    with pytest.raises(ValueError, match="target changed"):
        c.segment_tools.accept_effect(job, result)
    assert owner.stroke is None and not owner.maps()
    assert c.imaging.series_by_id(source_id) is None
