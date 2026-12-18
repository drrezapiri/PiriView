"""Synthetic accuracy, containment, geometry and shared-draft integration."""
from dataclasses import replace
from threading import Event
import time
import numpy as np
import pytest
from scipy import ndimage
from piriview.segmentation.effects import calculate_effect, LockField, EffectCancelled
from piriview.segmentation.smart_seed import SmartSeedOptions
from test_volume_seeded_effects import request
from test_segment_editing import editing_controller
from test_project import save, reload_into


def phantom(axes=(7, 7, 7), spacing=(1, 1, 1), noise=3, attached=False):
    shape = (49, 57, 61)
    seed = (24, 28, 30)
    coords = np.indices(shape)
    truth = sum(((a-c)*s/r)**2 for a, c, s, r in zip(coords, seed, spacing, axes)) <= 1
    image = np.random.default_rng(123).normal(0, noise, shape) + truth*50
    if attached:
        vessel = ((coords[0]-seed[0])**2+(coords[1]-seed[1])**2 <= 2**2) & (coords[2]>=seed[2])
        muscle = (coords[2]>47) & (np.abs(coords[0]-seed[0])<10) & (np.abs(coords[1]-seed[1])<10)
        image[vessel | muscle] += 50*(~truth[vessel | muscle])
    r = request(image, kind='seeded3d', seed=seed, connectivity=6, threshold=(20, 80),
                smart_seed=SmartSeedOptions(True, True))
    affine = np.diag([*spacing[::-1], 1.])
    return replace(r, original=replace(r.original, affine=affine)), truth


def scores(result, truth):
    pred = result.values != 0
    dice = 2*np.count_nonzero(pred & truth)/(pred.sum()+truth.sum())
    leak = np.count_nonzero(pred & ~truth)/max(1, truth.sum())
    assert ndimage.label(pred)[1] == 1
    return dice, leak


@pytest.mark.parametrize('axes,spacing,noise', [((7,7,7),(1,1,1),3), ((6,12,8),(1,1,1),3),
    ((8,12,6),(2.5,.8,.8),4), ((8,8,8),(1,1,1),10)])
def test_synthetic_overlap_heterogeneity_and_anisotropy(axes, spacing, noise):
    r, truth = phantom(axes, spacing, noise)
    result = calculate_effect(r)
    dice, leak = scores(result, truth)
    assert dice > .90
    assert leak < .05
    assert result.estimated_threshold[0] < 50 < result.estimated_threshold[1]
    assert result.estimated_diameter_mm > 0
    np.testing.assert_array_equal(result.indices, calculate_effect(r).indices)
    if axes[1] >= 2*axes[0]:
        points = np.argwhere(result.values)
        assert np.ptp(points[:,1]) > 1.6*np.ptp(points[:,0])


def test_compact_contains_connected_vessel_and_muscle_better_than_free():
    r, truth = phantom(attached=True)
    compact = calculate_effect(r)
    free = calculate_effect(replace(r, smart_seed=SmartSeedOptions(True, False)))
    dc, lc = scores(compact, truth)
    _, lf = scores(free, truth)
    assert dc > .9 and lc < .12
    assert lc < lf*.25


def test_thresholds_follow_seed_values_and_manual_correction_is_independent():
    r, truth = phantom()
    shifted = replace(r, image=r.image+260)
    a = calculate_effect(r); b = calculate_effect(shifted)
    np.testing.assert_allclose(np.array(b.estimated_threshold)-a.estimated_threshold, 260, atol=1e-4)
    np.testing.assert_array_equal(a.indices, b.indices)
    corrected = calculate_effect(replace(r, threshold=(46.,54.), smart_seed=SmartSeedOptions(False, True)))
    assert corrected.effective_threshold == (46.,54.)
    assert len(corrected.indices) < len(a.indices)


def test_invalid_boundary_and_ambiguous_seed_fallback():
    r, _ = phantom()
    for seed in [(-1,3,3),(100,2,2)]:
        with pytest.raises(ValueError, match='seed'):
            calculate_effect(replace(r, seed=seed))
    image = r.image.copy(); image[r.seed] = np.nan
    with pytest.raises(ValueError, match='finite'):
        calculate_effect(replace(r, image=image))
    coords=np.indices(r.image.shape)
    truth=(coords[0]-1)**2+(coords[1]-28)**2+(coords[2]-30)**2<=7**2
    edge=calculate_effect(replace(r, image=np.where(truth,50.,0.),seed=(1,28,30)))
    assert edge.warnings and edge.values[1,28,30]
    ambiguous=calculate_effect(replace(r,image=np.full(r.image.shape,50.),max_volume_ml=.1))
    assert ambiguous.estimated_diameter_mm is None
    assert any('unresolved' in w for w in ambiguous.warnings)
    assert len(ambiguous.indices) <= 100


def test_locks_remove_volume_limits_contacts_and_cancel_are_atomic():
    r, truth = phantom()
    locked=np.zeros(truth.shape,np.uint8);locked[:,:,34]=9
    r=replace(r,locks=(LockField(locked,np.eye(4),(9,)),),max_volume_ml=.1)
    before=r.original.values.copy()
    result=calculate_effect(r)
    assert len(result.indices)==100 and result.capped
    assert not result.values[:,:,34].any()
    np.testing.assert_array_equal(r.original.values,before)
    old=np.where(truth,1,0).astype(np.int64); old[:,:,34:]=2
    removed=calculate_effect(replace(r,original=replace(r.original,values=old),erase=True))
    assert np.all(removed.values[:,:,34:]==2)
    assert np.count_nonzero((old==1)&(removed.values==0))==100
    event=Event();event.set()
    with pytest.raises(EffectCancelled):calculate_effect(replace(r,cancel_event=event))
    with pytest.raises(ValueError,match='locked'):
        calculate_effect(replace(r,seed=(24,28,34)))
    supported=calculate_effect(replace(r,min_contacts=6))
    assert len(supported.indices)<=len(result.indices)


def test_manual_free_uses_existing_algorithm(monkeypatch):
    import piriview.segmentation.smart_seed as smart
    def forbidden(*args):raise AssertionError('Manual + Free entered Smart code')
    monkeypatch.setattr(smart,'calculate_smart_seed',forbidden)
    r,truth=phantom(noise=0)
    result=calculate_effect(replace(r,smart_seed=None,threshold=(50.,50.)))
    np.testing.assert_array_equal(result.values!=0,truth)


@pytest.mark.parametrize('orientation',['axial','coronal','sagittal'])
def test_shared_preview_orthogonal_review_apply_undo_export(editing_controller,orientation,tmp_path):
    c=editing_controller;s=c.segmentation
    c.set_orientation(0,orientation);c.set_slice(0,3)
    n=len(s._undo)
    job=c.segment_tools.prepare_effect(0,(-1e9,1e9),kind='seeded3d',scope='volume',point=(3.,3.),
        connectivity=6,smart_seed=SmartSeedOptions(True,False),max_volume_ml=.1)
    result=calculate_effect(job.request)
    c.segment_tools.accept_effect(job,result)
    assert not s.label()[0].values.any() and len(s._undo)==n
    assert s.display_map(s.label()[0]).values.any()
    seed=job.request.seed
    c.set_orientation(1,'sagittal');c.select_cell(1)
    assert s.stroke is job.draft
    c.segment_tools.apply_effect(1)
    assert len(s._undo)==n+1
    committed=s.label()[0].values.copy()
    s.history();assert not s.label()[0].values.any()
    s.history(True);np.testing.assert_array_equal(s.label()[0].values,committed)
    path=tmp_path/'smart.piriview';save(c,path);reload_into(c,path)
    np.testing.assert_array_equal(c.segmentation.label()[0].values,committed)
    from piriview.segmentation.exporting import export_labelmap
    from piriview.imaging.file_loader import load_file
    out=tmp_path/'smart.nii.gz';export_labelmap(c.segmentation.label()[0],out)
    assert out.is_file()


def test_representative_runtime():
    r,truth=phantom(axes=(10,12,8),spacing=(1.,.7,.7))
    start=time.perf_counter();result=calculate_effect(r);elapsed=time.perf_counter()-start
    assert scores(result,truth)[0]>.9
    print(f'Smart seed fixture {r.image.shape}, {len(result.indices)} voxels, {elapsed:.3f} seconds')


def test_asymmetric_boundary_is_not_filled_as_a_sphere_and_size_override_is_soft():
    r, truth = phantom(noise=0)
    z, y, x = np.indices(truth.shape)
    notch = (x > 32) & (y > 30)
    truth &= ~notch
    r = replace(r, image=np.where(truth, 50., 0.))
    result = calculate_effect(r)
    assert scores(result, truth)[0] > .90
    assert not result.values[notch].any()
    smaller = calculate_effect(replace(r, smart_seed=SmartSeedOptions(True, True, 1., 8.)))
    assert 0 < len(smaller.indices) < len(result.indices)
    # An approximate centre is supported, with no recentering or geometry edit.
    offset = calculate_effect(replace(r, seed=(24, 27, 29)))
    assert scores(offset, truth)[0] > .85


def test_spatially_heterogeneous_target():
    r, truth = phantom(axes=(8,10,7), noise=3)
    y = np.arange(truth.shape[1])[None,:,None]
    image = r.image + np.where(truth, (y-r.seed[1])*.6, 0.)
    result = calculate_effect(replace(r, image=image))
    dice, leak = scores(result, truth)
    assert dice > .90 and leak < .05


def test_cancel_during_local_analysis_and_history_budget_failure_keep_source_unchanged():
    r, _ = phantom()
    class CancelAfterChecks:
        calls = 0
        def is_set(self):
            self.calls += 1
            return self.calls >= 5
    event = CancelAfterChecks()
    before = r.original.values.copy()
    with pytest.raises(EffectCancelled):
        calculate_effect(replace(r, cancel_event=event))
    assert event.calls == 5
    with pytest.raises(ValueError, match='undo budget'):
        calculate_effect(replace(r, history_bytes=24))
    np.testing.assert_array_equal(r.original.values, before)


def test_original_grid_mapping_range_oblique_orientation_and_unchanged_source():
    r, truth = phantom()
    before = r.image.copy()
    # A shifted image grid must yield the same native segmentation and statistics.
    image = np.pad(r.image, ((0,0),(0,0),(2,0)), constant_values=-1000.)
    mapping = np.eye(4); mapping[0,3] = 2
    shifted = calculate_effect(replace(r, image=image, mask_to_image=mapping))
    ordinary = calculate_effect(r)
    np.testing.assert_array_equal(shifted.indices, ordinary.indices)
    affine = r.original.affine.copy()
    angle = .7
    rotation = np.array([[np.cos(angle),-np.sin(angle),0], [np.sin(angle),np.cos(angle),0], [0,0,1.]])
    affine[:3,:3] = rotation @ affine[:3,:3]
    rotated = calculate_effect(replace(r, original=replace(r.original, affine=affine)))
    # Finite ray sampling can change boundary voxels after a world-axis rotation.
    assert scores(rotated, truth)[0] > .95
    ranged = calculate_effect(replace(r, image_range=(0,23,25)))
    assert not ranged.values[:23].any() and not ranged.values[26:].any()
    np.testing.assert_array_equal(r.image, before)


def test_lock_or_source_change_invalidates_smart_draft(editing_controller):
    c = editing_controller; s = c.segmentation
    job = c.segment_tools.prepare_effect(0, (-1e9,1e9), kind='seeded3d', scope='volume',
        point=(3.,3.), connectivity=6, smart_seed=SmartSeedOptions(True,False))
    c.segment_tools.accept_effect(job, calculate_effect(job.request))
    s.update_label(s.selected, locked=True)
    with pytest.raises(ValueError): c.segment_tools.apply_effect(0)
    assert s.stroke is None and not s.label()[0].values.any()
