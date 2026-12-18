"""FUSION-SEG-01: real native layers, immutable owner and independent eligibility."""
from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from piriview.segmentation.intensity import FusionRanges, IntensityField, eligible_fields
from piriview.segmentation.effects import calculate_effect, EffectCancelled
from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.transforms import RigidTransform
from test_mask_volume_refinement import masked_fusion
from test_project import save,reload_into
from test_file_import import controller
from test_segment_editing import stroke


def scene(tmp_path,owner=None):
    c,derived,copy,base,overlay=masked_fusion(tmp_path,owner=owner)
    fusion=next(d for d in c.imaging.series() if getattr(d,"base_dataset_id",None)==base.dataset_id)
    c.assign_series_to_cell(fusion.dataset_id,cell_id=0);c.select_cell(0);c.set_slice(0,2)
    identity=c.segment_tools.new(0,"Fusion result")
    return c,fusion,identity,base,overlay,derived,copy


def oracle(base,overlay,ranges):
    # Fixture uses twice the native resolution, translated by the approved pair.
    b=base.volume
    o=overlay.volume[::2,::2,::2]
    expected=np.ones(b.shape,bool)
    for values,bounds in ((b,ranges.background),(o,ranges.overlay)):
        if bounds is not None:expected &= np.isfinite(values)&(values>=bounds[0])&(values<=bounds[1])
    return expected


def apply(c,ranges,**kwargs):
    job=c.segment_tools.prepare_effect(0,ranges,**kwargs)
    result=calculate_effect(job.request)
    c.segment_tools.accept_effect(job,result);c.segment_tools.apply_effect(0)
    return result


@pytest.mark.parametrize("bg,ov",[((-900,-700),None),(None,(.01,.03)),((-900,-700),(.01,.03)),(None,(0,0))])
@pytest.mark.parametrize("scope",["slice","range","volume"])
def test_native_threshold_and_undo_match_independent_two_grid_oracle(tmp_path,bg,ov,scope):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    source_values=(base.volume.copy(),overlay.volume.copy())
    ranges=FusionRanges(f.dataset_id,bg,ov)
    expected=oracle(base,overlay,ranges)
    if scope=="slice":expected[:2]=False;expected[3:]=False
    if scope=="range":expected[:1]=False;expected[4:]=False
    depth=len(c.segmentation._undo)
    result=apply(c,ranges,scope=scope,slice_range=(1,3))
    actual=c.segmentation.get(identity[0]).values
    np.testing.assert_array_equal(actual==identity[1],expected)
    assert len(result.indices)==expected.sum() and len(c.segmentation._undo)==depth+1
    c.segmentation.history();assert not c.segmentation.get(identity[0]).values.any()
    c.segmentation.history(True);np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,actual)
    np.testing.assert_array_equal(base.volume,source_values[0]);np.testing.assert_array_equal(overlay.volume,source_values[1])
    apply(c,ranges,scope=scope,slice_range=(1,3),erase=True)
    assert not c.segmentation.get(identity[0]).values.any()


@pytest.mark.parametrize("kind,connectivity",[("seeded",4),("seeded3d",6)])
@pytest.mark.parametrize("bg,ov",[((-900,-700),None),(None,(.01,.03)),((-900,-700),(.01,.03))])
def test_seed_and_neighbors_share_every_enabled_constraint(tmp_path,kind,connectivity,bg,ov):
    from scipy.ndimage import label
    c,f,identity,base,overlay,*_=scene(tmp_path)
    ranges=FusionRanges(f.dataset_id,bg,ov);expected=oracle(base,overlay,ranges)
    # Pick an eligible seed on z=2, then independent face-connected component.
    point=tuple(int(x) for x in np.argwhere(expected[2])[0])
    selected=expected[2] if kind=="seeded" else expected
    labels,_=label(selected)
    seed=point if kind=="seeded" else (2,*point)
    component=labels==labels[seed]
    expected[:]=False
    if kind=="seeded":expected[2]=component
    else:expected[:]=component
    apply(c,ranges,kind=kind,scope="slice" if kind=="seeded" else "volume",point=point,connectivity=connectivity)
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values==identity[1],expected)
    bad=FusionRanges(f.dataset_id,(-900,-700),(1,2))
    job=c.segment_tools.prepare_effect(0,bad,kind=kind,scope="slice" if kind=="seeded" else "volume",point=point,connectivity=connectivity)
    with pytest.raises(ValueError,match="Seed must"):
        calculate_effect(job.request)
    c.segmentation.cancel_stroke()


def test_brush_same_dual_gate_true_zero_and_locked_labels(tmp_path):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    ranges=FusionRanges(f.dataset_id,(-900,-700),(0,0))
    stroke(c,[(4.,4.)],radius=3,threshold=ranges)
    item=c.segmentation.get(identity[0]);expected=np.zeros_like(item.values)
    expected[2,4,4]=identity[1]
    np.testing.assert_array_equal(item.values,expected)
    c.segmentation.update_label(identity,locked=True)
    other=c.segment_tools.new(0,"Protected neighbor",identity[0])
    apply(c,FusionRanges(f.dataset_id,None,(0,0)),scope="volume")
    assert c.segmentation.get(identity[0]).values[2,4,4]==identity[1]
    stroke(c,[(4.,4.)],radius=3,threshold=ranges,erase=True)
    assert c.segmentation.get(identity[0]).values[2,4,4]==identity[1]
    c.segment_tools.select(0,identity);c.segmentation.update_label(identity,locked=False)
    stroke(c,[(4.,4.)],radius=3,threshold=ranges,erase=True)
    assert not (c.segmentation.get(identity[0]).values==identity[1]).any()
    assert c.segmentation.get(identity[0]).values[0,0,0]==other[1]


@pytest.mark.parametrize("change",["cancel","alignment","cell","source","mask","ranges"])
def test_stale_results_never_commit(tmp_path,change):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    job=c.segment_tools.prepare_effect(0,FusionRanges(f.dataset_id,(-900,-700),(.01,.03)),scope="volume")
    before=c.segmentation.get(identity[0]).values.copy()
    if change=="cancel":
        job.request.cancel_event.set()
        with pytest.raises(EffectCancelled):calculate_effect(job.request)
        return
    result=calculate_effect(job.request)
    if change=="alignment":c.imaging._alignment_revision+=1
    elif change=="cell":c.select_cell(1)
    elif change=="source":overlay.volume=overlay.volume.copy()
    elif change=="mask":c.segmentation.update_label(identity,name="Changed")
    else:c.segmentation.cancel_stroke() # presenter range-change cancellation contract
    with pytest.raises(ValueError):c.segment_tools.accept_effect(job,result)
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,before)


def test_invalid_config_missing_source_and_unreviewed_mapping(tmp_path):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    for ranges in (FusionRanges(f.dataset_id,None,None),FusionRanges("another",(0,1)),
                   FusionRanges(f.dataset_id,None,(2,1)),FusionRanges(f.dataset_id,(np.nan,1))):
        with pytest.raises(ValueError):c.segment_tools.prepare_effect(0,ranges,scope="volume")
    # Removing reviewed alignment must not infer registration from similar grids.
    c.imaging._coordinate_links.clear();c.imaging._alignment_revision+=1
    with pytest.raises(ValueError,match="alignment"):
        c.segment_tools.prepare_effect(0,FusionRanges(f.dataset_id,None,(0,1)),scope="volume")


def test_continuous_sampling_rotation_anisotropy_nan_weights_and_true_zero():
    # Independently evaluate a linear source field under a non-identity rotation.
    shape=(7,9,11);z,y,x=np.indices(shape)
    volume=(2*z+3*y+5*x).astype(np.float32)
    geometry=VolumeGeometry((3.,-2.,7.),(0.,0.,2.),(0.,.7,0.),(.5,0.,0.),"frame")
    angle=.17;rotation=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1]])
    matrix=np.eye(4);matrix[:3,:3]=rotation;matrix[:3,3]=(4.,-1.,8.)
    field=IntensityField("overlay",volume,geometry,matrix,(12,27))
    xyz=np.array([[0,0,0],[1,1,1],[2,3,1],[20,20,20]],float)
    points=xyz@rotation.T+matrix[:3,3]
    coords=(points-np.array(geometry.origin))/np.array([.5,.7,2.])
    numerical=5*coords[:,0]+3*coords[:,1]+2*coords[:,2]
    expected=np.all((coords>=0)&(coords<=np.array(shape[::-1])-1),axis=1)&(numerical>=12)&(numerical<=27)
    np.testing.assert_array_equal(eligible_fields((field,),xyz),expected)
    data=np.zeros((2,2,3),np.float32);data[:,:,1]=np.nan
    g=VolumeGeometry((0.,0.,0.),(0.,0.,1.),(0.,1.,0.),(1.,0.,0.),"zero")
    f=IntensityField("zero",data,g,np.eye(4),(0,0))
    np.testing.assert_array_equal(eligible_fields((f,),np.array([[0,0,0],[.5,0,0],[2,0,0],[2.01,0,0]])),[True,False,True,False])


def test_mask_copy_edit_save_reopen_and_statistics(tmp_path):
    c,f,identity,base,overlay,derived,copied=scene(tmp_path)
    original=c.segmentation.get("seg:clinical").values.copy()
    c.assign_series_to_cell(derived.dataset_id,cell_id=0);c.select_cell(0)
    c.segment_tools.select(0,(copied.segmentation_id,1))
    ranges=FusionRanges(derived.dataset_id,None,(0,0))
    before=copied.values.copy()
    result=apply(c,ranges,scope="volume",erase=True)
    assert len(result.indices)==1
    edited=c.segmentation.get(copied.segmentation_id).values.copy()
    np.testing.assert_array_equal(c.segmentation.get("seg:clinical").values,original)
    assert np.count_nonzero(edited!=before)==1
    path=tmp_path/'dual.piriview';save(c,path)
    fresh=controller();reload_into(fresh,path)
    np.testing.assert_array_equal(fresh.segmentation.get(copied.segmentation_id).values,edited)
    from piriview.quantification.models import VolumeSpec,MetricRequest
    from piriview.quantification.runs import BindingRequest
    from test_statistics_service import drain
    run=fresh.statistics.submit((BindingRequest(VolumeSpec('dual',1,'s',
        metrics=(MetricRequest('mean'),MetricRequest('finite_count'))),copied.segmentation_id,derived.base_dataset_id),),fresh.current_user)
    drain(fresh.statistics)
    assert fresh.statistics.status(run).state=='succeeded'
    result=fresh.statistics.result(run)
    image=fresh.imaging.loaded_dataset(derived.base_dataset_id).volume
    assert next(m for m in result.metrics if m.metric_id=='mean').value==pytest.approx(np.nanmean(image[edited==1]))
    fresh.statistics.close();c.statistics.close()


def test_reviewed_rotated_alignment_and_fractional_sampling(tmp_path):
    from piriview.imaging.masked_volume import affine
    c,f,identity,base,overlay,*_=scene(tmp_path)
    angle=.13;rotation=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1]])
    translation=np.array([5.2,-3.1,2.25])
    c.imaging.set_pair_alignment(base.dataset_id,overlay.dataset_id,
        RigidTransform(tuple(rotation.ravel()),tuple(translation)).inverse(),catalog_revision=c.imaging.catalog_revision,
        alignment_revision=c.imaging.alignment_revision)
    ranges=FusionRanges(f.dataset_id,(-700,-500),(.025,.04))
    z,y,x=np.indices(base.shape);xyz=np.stack((x,y,z),axis=-1)
    a=affine(base);world=xyz@a[:3,:3].T+a[:3,3]
    world=world@rotation.T+translation
    a=affine(overlay);coords=(world-a[:3,3])@np.linalg.inv(a[:3,:3]).T
    values=(coords[...,2]*24*32+coords[...,1]*32+coords[...,0])*.06/(18*24*32-1)
    valid=np.all((coords>=0)&(coords<=np.array([15,23,17])),axis=-1)
    expected=valid&(values>=.025)&(values<=.04)&(base.volume>=-700)&(base.volume<=-500)
    apply(c,ranges,scope="volume")
    assert expected.any()
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values==identity[1],expected)


def test_disabled_missing_overlay_is_ignored_enabled_missing_overlay_rejects(tmp_path,monkeypatch):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    lookup=c.imaging.loaded_dataset
    monkeypatch.setattr(c.imaging,"loaded_dataset",lambda identity:None if identity==overlay.dataset_id else lookup(identity))
    apply(c,FusionRanges(f.dataset_id,(-900,-700),None),scope="volume")
    assert c.segmentation.get(identity[0]).values.any()
    with pytest.raises(ValueError,match="unavailable"):
        c.segment_tools.prepare_effect(0,FusionRanges(f.dataset_id,None,(0,1)),scope="volume")


def test_segmentation_grid_stays_native_and_samples_fractional_background(tmp_path):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    item=c.segmentation.get(identity[0]);matrix=item.affine.copy();matrix[:3,:2]*=.5
    high_resolution=replace(item,segmentation_id='seg:half-grid',values=np.zeros((9,23,31),np.int64),affine=matrix)
    c.segmentation.commit((high_resolution,),replace_workspace=False);c.segment_tools.select(0,('seg:half-grid',identity[1]))
    ranges=FusionRanges(f.dataset_id,(-900,-700),(.01,.03))
    apply(c,ranges,scope='volume')
    z,y,x=np.indices(high_resolution.values.shape)
    numerical=-950+(z*12*16+y*.5*16+x*.5)*550/(9*12*16-1)
    other=overlay.volume[2*z,y,x]
    expected=(numerical>=-900)&(numerical<=-700)&np.isfinite(other)&(other>=.01)&(other<=.03)
    actual=c.segmentation.get('seg:half-grid')
    np.testing.assert_array_equal(actual.values==identity[1],expected)
    np.testing.assert_array_equal(actual.affine,matrix)
    assert actual.values.shape==(9,23,31)


def test_display_changes_do_not_change_numerical_eligibility(tmp_path):
    c,f,identity,base,overlay,*_=scene(tmp_path)
    ranges=FusionRanges(f.dataset_id,(-900,-700),(.01,.03))
    first=c.segment_tools.prepare_effect(0,ranges,scope='volume');expected=calculate_effect(first.request)
    c.segmentation.cancel_stroke()
    c.navigation.state(0).window_center=7000;c.navigation.state(0).window_width=1
    c.navigation.state(0).fusion_opacity=.99
    second=c.segment_tools.prepare_effect(0,ranges,scope='volume')
    np.testing.assert_array_equal(calculate_effect(second.request).values,expected.values)
    assert all(not field.image.flags.writeable for field in second.request.intensity_fields)
    assert np.shares_memory(second.request.intensity_fields[0].image,base.volume)


def test_cancel_during_dual_sampling_leaves_original_immutable(tmp_path,monkeypatch):
    from piriview.segmentation import intensity
    c,f,identity,base,overlay,*_=scene(tmp_path)
    job=c.segment_tools.prepare_effect(0,FusionRanges(f.dataset_id,(-900,-700),(.01,.03)),scope='volume')
    original=c.segmentation.get(identity[0]).values
    sample=intensity.sample_points
    def cancel_after_sample(*args):
        result=sample(*args);job.request.cancel_event.set();return result
    monkeypatch.setattr(intensity,'sample_points',cancel_after_sample)
    with pytest.raises(EffectCancelled):calculate_effect(job.request)
    assert c.segmentation.get(identity[0]).values is original and not original.any()
    c.segmentation.cancel_stroke()
