"""Shared persisted PERF-A contract and numerical safeguards of its first consumer."""
from dataclasses import replace
import json
import numpy as np
import pytest
from piriview.preferences.models import ApplicationPreferences
from piriview.preferences.storage import JsonPreferencesStore
from piriview.preferences.performance import PERFORMANCE_PROFILES, display_policy
from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.resampling import sample_points, _sampling_inverse
from piriview.core.cancellation import cancellation_scope, ComputationCancelled
from piriview.vascular.reconstruction import Reconstructor, ReconstructionRequest
from piriview.vascular.views import VesselView
from test_vascular_cpr import analytical as analytical, field


@pytest.mark.parametrize('profile',PERFORMANCE_PROFILES)
def test_profile_persistence_and_old_settings_migration(tmp_path,profile):
    store=JsonPreferencesStore(tmp_path/'preferences.json')
    store.path.write_text(json.dumps({'schema_version':11,'theme':'dark','statistics_decimals':4}))
    old=store.load()
    assert old.rendering_performance=='automatic' and old.statistics_decimals==4
    new=replace(old,rendering_performance=profile)
    store.save(new)
    assert store.load()==new
    policy=display_policy(profile,80.)
    assert 1<=policy.interactive_stride<=4 and 0<=policy.dispatch_ms<=16 and policy.settle_ms<=140


def test_automatic_latency_adaptation_and_validation():
    assert [display_policy('automatic',ms).interactive_stride for ms in (0,30,60,120)]==[1,1,2,4]
    with pytest.raises(ValueError):replace(ApplicationPreferences(),rendering_performance='invented')


def reference(volume,geometry,points):
    """Original independent eight-neighbour kernel, including zero-weight NaNs."""
    steps=np.column_stack((geometry.slice_step,geometry.row_step,geometry.column_step))
    coordinates=(points-geometry.origin)@np.linalg.inv(steps).T
    upper=np.array(volume.shape)-1
    valid=np.all((coordinates>=-1e-7)&(coordinates<=upper+1e-7),axis=-1)
    coordinates=np.clip(coordinates,0,upper);lower=np.floor(coordinates).astype(int)
    higher=np.minimum(lower+1,upper);fraction=coordinates-lower
    result=np.zeros(points.shape[:-1])
    for z in (0,1):
        for y in (0,1):
            for x in (0,1):
                weight=np.ones(result.shape);indices=[]
                for axis,choice in enumerate((z,y,x)):
                    weight*=fraction[...,axis] if choice else 1-fraction[...,axis]
                    indices.append((higher if choice else lower)[...,axis])
                result+=np.multiply(volume[tuple(indices)],weight,out=np.zeros(result.shape),where=weight>0)
    result[~valid]=np.nan
    return result.astype(np.float32)


@pytest.mark.parametrize('dtype',(np.int16,np.uint16,np.float32,np.float64))
def test_sampler_exact_equivalence_edges_nonfinite_oblique_strided(dtype):
    rng=np.random.default_rng(41)
    volume=rng.integers(0,2000,(12,13,14)).astype(dtype)[:,::-1,:]
    if np.issubdtype(dtype,np.floating):volume[4,5,6]=np.nan;volume[6,8,9]=np.inf
    g=VolumeGeometry((12.,-31.,4.),(0.,0.,2.),(-.4,1.2,0.),(.6,.2,0.))
    coords=np.vstack((rng.uniform(-.02,11.02,(66000,3)),[0,0,0],[11,12,13],[-1e-8,2,3],[-1e-5,2,3],[4,5,5],[4,5,6]))
    points=g.origin+coords@np.array([g.slice_step,g.row_step,g.column_step])
    with np.errstate(invalid='ignore'):
        np.testing.assert_array_equal(sample_points(volume,g,points),reference(volume,g,points))
    assert not sample_points(volume,g,points).flags.writeable


def test_cancel_inside_shared_sampling_tiles_without_partial_result():
    calls=[]
    def cancelled():calls.append(1);return len(calls)>2
    with cancellation_scope(cancelled),pytest.raises(ComputationCancelled):
        sample_points(np.zeros((3,3,3)),VolumeGeometry((0,0,0),(1,0,0),(0,1,0),(0,0,1)),np.ones((150000,3)))


@pytest.mark.parametrize('kind',('straightened','stretched','projected','orthogonal'))
def test_preview_is_display_only_and_final_geometry_unchanged(analytical,kind):
    data,path=analytical;view=VesselView(0,kind,path.path_id,path.source.image_id,rotation_deg=23.)
    request=ReconstructionRequest(path.case_id,view,path,data)
    engine=Reconstructor();full=engine.calculate(request)
    preview=engine.calculate(replace(request,display_stride=4))
    final=engine.calculate(request)
    assert preview.preview==(kind in ('straightened','stretched'))
    assert full.geometry is final.geometry and final.geometry.path is path
    np.testing.assert_array_equal(full.reslice.values,final.reslice.values)
    np.testing.assert_array_equal(full.reslice.points_lps,final.reslice.points_lps)
    if preview.preview:
        from piriview.vascular.surface_measurements import snapshot, PathSurfaceAdapter
        with pytest.raises(ValueError,match='full-quality'):snapshot(preview,view,path.source)
        with pytest.raises(ValueError,match='full-quality'):PathSurfaceAdapter(preview,view,path.source)
        assert preview.reslice.values.size<full.reslice.values.size
        finite=np.isfinite(preview.reslice.values)
        np.testing.assert_allclose(preview.reslice.values[finite],field(preview.reslice.points_lps[finite]),atol=2e-5)
        if kind=='straightened':
            angle=np.deg2rad(view.rotation_deg)
            for i,arc in enumerate(preview.reslice.row_mm):
                center,_,normal,binormal=full.geometry.at(arc)
                expected=center+preview.reslice.column_mm[:,None]*(normal*np.cos(angle)+binormal*np.sin(angle))
                np.testing.assert_allclose(preview.reslice.points_lps[i],expected,atol=1e-12)
    assert request.key==replace(request,display_stride=4).key
    assert not final.preview and final.spacing==full.spacing


def test_geometry_only_cache_is_bounded_and_invalid_geometry_still_rejected():
    _sampling_inverse.cache_clear()
    for i in range(40):
        g=VolumeGeometry((i,0,0),(1,0,0),(0,1,0),(0,0,1))
        sample_points(np.ones((2,2,2)),g,np.array([[i,0,0]]))
    assert _sampling_inverse.cache_info().currsize==32
    lists=VolumeGeometry([0,0,0],[1,0,0],[0,1,0],[0,0,1])
    np.testing.assert_array_equal(sample_points(np.ones((2,2,2)),lists,[[0,0,0]]),[1.])
    with pytest.raises(ValueError,match='degenerate'):
        sample_points(np.ones((2,2,2)),VolumeGeometry((0,0,0),(1,0,0),(1,0,0),(0,0,1)),[[0,0,0]])


@pytest.mark.parametrize('kind',('straightened','stretched'))
@pytest.mark.parametrize('slab',('mip','minip','average'))
def test_display_profile_never_reduces_final_or_thick_slab_samples(analytical,kind,slab):
    from piriview.vascular.slab import SlabSettings
    data,path=analytical
    view=VesselView(0,kind,path.path_id,path.source.image_id,rotation_deg=31.,slab=SlabSettings(slab,4.))
    request=ReconstructionRequest(path.case_id,view,path,data)
    engine=Reconstructor();full=engine.calculate(request);requested_preview=engine.calculate(replace(request,display_stride=4))
    assert not requested_preview.preview
    np.testing.assert_array_equal(full.reslice.values,requested_preview.reslice.values)
    np.testing.assert_array_equal(full.reslice.slab.offsets_mm,requested_preview.reslice.slab.offsets_mm)
