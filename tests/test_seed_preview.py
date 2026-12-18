"""SMART-02 physical sampling, shared budgets/shape and immutable transactions."""
from dataclasses import replace
from threading import Event
import json
import numpy as np
import pytest
from piriview.segmentation.effects import calculate_effect, LockField, EffectCancelled
from piriview.segmentation.smart_seed import SmartSeedOptions
from piriview.segmentation.seed_preview import PreviewSeed, sample_seed
from piriview.preferences import ApplicationPreferences, JsonPreferencesStore
from test_smart_seed import phantom, scores


def session(r, *, auto=True, compact=False, brush=4., seeds=None):
    return replace(r,smart_seed=SmartSeedOptions(auto,compact,sampling_diameter_mm=brush,
        seeds=tuple(PreviewSeed(s) for s in (seeds or (r.seed,)))))


@pytest.mark.parametrize('auto',[False,True])
@pytest.mark.parametrize('compact',[False,True])
def test_four_combinations_and_unique_shared_preview(auto,compact):
    r,t=phantom();r=session(r,auto=auto,compact=compact,seeds=(r.seed,(24,28,32)))
    result=calculate_effect(r)
    assert scores(result,t)[0]>.9
    assert len(result.indices)==len(set(result.indices))==np.count_nonzero(result.values)
    assert len(result.seed_estimates)==2
    assert not r.original.values.any()
    np.testing.assert_array_equal(result.indices,calculate_effect(r).indices)


def test_manual_free_matches_original_grower_exactly():
    r,_=phantom(attached=True)
    original=calculate_effect(replace(r,smart_seed=None))
    preview=calculate_effect(session(r,auto=False))
    np.testing.assert_array_equal(preview.values,original.values)


def test_brush_samples_physical_source_sphere_and_never_caps_growth():
    r,t=phantom(noise=0)
    r=session(r,brush=2.)
    small=calculate_effect(r)
    large=calculate_effect(replace(r,smart_seed=replace(r.smart_seed,sampling_diameter_mm=6.)))
    np.testing.assert_array_equal(small.values,large.values)
    assert small.values[24,28,36]  # 6 mm from a 1 mm sampling radius.
    image=r.image.copy();image[24,28,30]=55
    a,_=sample_seed(replace(r,image=image),.1)
    b,_=sample_seed(replace(r,image=image),4.)
    assert a!=b and sum(a)/2==55 and sum(b)/2==50
    aniso,_=phantom(spacing=(2.5,.8,.8))
    image=np.arange(aniso.image.size,dtype=float).reshape(aniso.image.shape)
    estimate,_=sample_seed(replace(aniso,image=image),4.)
    z,y,x=np.indices(image.shape)
    mask=((z-24)*2.5)**2+((y-28)*.8)**2+((x-30)*.8)**2<=4
    assert sum(estimate)/2==pytest.approx(np.median(image[mask]))


def test_independent_ranges_corrections_and_overlapping_seeds():
    r,t=phantom(noise=0)
    image=r.image.copy(); image[:,:,35:][t[:,:,35:]]=90
    r=session(replace(r,image=image),seeds=(r.seed,(24,28,36)),brush=1.)
    result=calculate_effect(r)
    assert [sum(e[1])/2 for e in result.seed_estimates]==[50,90]
    assert result.values[24,28,36] and result.values[r.seed]
    changed=replace(r,smart_seed=replace(r.smart_seed,seeds=(PreviewSeed(r.seed,(45,95)),PreviewSeed((24,28,36)))))
    corrected=calculate_effect(changed)
    assert corrected.seed_estimates[0][2]==(45,95)
    assert corrected.seed_estimates[1][2]==result.seed_estimates[1][2]
    assert len(corrected.indices)==np.count_nonzero(corrected.values)


def test_cumulative_volume_existing_labels_remove_locks_and_anisotropy():
    r,t=phantom(spacing=(2.5,.8,.8))
    r=session(replace(r,max_volume_ml=.16),auto=False,seeds=(r.seed,(24,30,32)))
    first=calculate_effect(r)
    assert len(first.indices)==100 and first.physical_size==pytest.approx(.16) and first.capped
    second=calculate_effect(replace(r,original=replace(r.original,values=first.values)))
    assert len(second.indices)==100 and np.count_nonzero(second.values)==200
    removed=calculate_effect(replace(r,original=replace(r.original,values=second.values),erase=True))
    assert len(removed.indices)==100 and np.count_nonzero(removed.values)==100
    locked=np.zeros(t.shape,np.int8);locked[:,:,34]=9
    protected=calculate_effect(replace(r,locks=(LockField(locked,np.eye(4),(9,)),)))
    assert not protected.values[:,:,34].any()
    with pytest.raises(ValueError,match='locks'):
        calculate_effect(replace(r,smart_seed=replace(r.smart_seed,seeds=(PreviewSeed((24,28,34)),)),locks=(LockField(locked,np.eye(4),(9,)),)))


def test_compact_uses_shared_prior_and_retains_elongation_and_image_notches():
    r,t=phantom(axes=(6,12,8),noise=0)
    y=np.indices(t.shape)[1]
    t &= ~((y>32)&(np.indices(t.shape)[2]>33))
    r=session(replace(r,image=np.where(t,50.,0.)),compact=True,seeds=((24,24,30),(24,32,30)))
    result=calculate_effect(r)
    assert scores(result,t)[0]>.82 and not result.values[(y>32)&(np.indices(t.shape)[2]>33)].any()
    points=np.argwhere(result.values)
    assert np.ptp(points[:,1])>1.5*np.ptp(points[:,0])
    # Adding an off-centre seed changes the common prior and therefore the first
    # seed's eligibility, rather than only unioning two independent old masks.
    independent=[]
    for seed in r.smart_seed.seeds:
        independent.append(calculate_effect(replace(r,smart_seed=replace(r.smart_seed,seeds=(seed,)))).values!=0)
    assert not np.array_equal(result.values!=0,independent[0]|independent[1])


def test_invalid_border_cancel_and_budget_failures_are_atomic():
    r,_=phantom();r=session(r)
    event=Event();event.set()
    with pytest.raises(EffectCancelled):calculate_effect(replace(r,cancel_event=event))
    with pytest.raises(ValueError,match='outside'):
        calculate_effect(replace(r,smart_seed=replace(r.smart_seed,seeds=(PreviewSeed((-1,0,0)),))))
    with pytest.raises(ValueError,match='budget'):
        calculate_effect(replace(r,history_bytes=24))
    edge=replace(r,seed=(0,0,0),image=np.full(r.image.shape,50.))
    _,warnings=sample_seed(edge,4.)
    assert any('border' in w for w in warnings)
    with pytest.raises(ValueError,match='sampling|Sampling'):
        sample_seed(replace(r,image=np.zeros((200,200,200))),500.)
    assert not r.original.values.any()


def test_preferences_default_migration_roundtrip_and_validation(tmp_path):
    store=JsonPreferencesStore(tmp_path/'prefs.json')
    assert (store.load().seed_threshold_mode,store.load().seed_growth_mode,store.load().seed_preview)==('manual','free',True)
    store.path.write_text(json.dumps(dict(schema_version=12,segment_brush_diameter_mm=7.)))
    old=store.load();assert old.segment_brush_diameter_mm==7. and old.seed_preview
    prefs=replace(old,seed_threshold_mode='adaptive',seed_growth_mode='compact',seed_preview=False)
    store.save(prefs);assert store.load()==prefs
    assert json.loads(store.path.read_text())['schema_version']==13
    for values in (dict(seed_threshold_mode='bad'),dict(seed_growth_mode='sphere'),dict(seed_preview=1)):
        with pytest.raises(ValueError):ApplicationPreferences(**values)


def test_shared_compact_reduces_connected_soft_tissue_leakage():
    r,t=phantom(attached=True)
    r=session(r,compact=True,seeds=(r.seed,(24,28,32)))
    compact=calculate_effect(r)
    free=calculate_effect(replace(r,smart_seed=replace(r.smart_seed,compact=False)))
    dice,leak=scores(compact,t)
    assert dice>.9 and leak<.05
    assert leak<scores(free,t)[1]*.1
