from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from piriview.segmentation import perfusion
from piriview.app import lung_perfusion as app
from piriview.imaging import masked_volume as mask_volume
from piriview.imaging.service import ImagingService
from piriview.imaging.workspace import ImagingWorkspace
from piriview.imaging.relationships import CoordinateLink
from piriview.imaging.transforms import RigidTransform
from piriview.fusion.workspace import FusionWorkspace
from piriview.core.cancellation import ComputationCancelled
from test_mask_volume import scene
from test_file_import import open_images,write_nifti,controller


def masked_scene(tmp_path,translation=5.,crop=True):
    c,base,mask=scene(tmp_path)
    original=c.imaging.series()[0]
    a=mask_volume.affine(base);a[:3,:3]*=.5;a[0,3]+=translation
    z,y,x=np.indices(tuple(2*n for n in base.shape))
    data=(x*.125+y*.25+z*.0625-1.).astype(np.float32)
    data[4,4,4]=np.nan
    d=open_images(c,[write_nifti(tmp_path/'overlay.nii',data.transpose(2,1,0),np.diag([-1.,-1.,1.,1.])@a)]).descriptors[0]
    overlay=c.imaging.loaded_dataset(d.dataset_id)
    base.modality='CT'
    link=CoordinateLink(base.dataset_id,overlay.dataset_id,base.mpr_geometry.frame_of_reference_uid,
        overlay.mpr_geometry.frame_of_reference_uid,RigidTransform(translation=(translation,0.,0.)))
    c.imaging.adopt_workspace(ImagingService.from_workspace(ImagingWorkspace(
        (replace(original,modality='CT'),d),(base,overlay),(link,))))
    fusion=FusionWorkspace(c.imaging);fusion.select_sources(base.dataset_id,overlay.dataset_id)
    fusion=fusion.commit(description='Perfusion',confirmed=True)
    req=mask_volume.capture(c.imaging,c.segmentation,fusion.dataset_id,mask.segmentation_id,(1,2),'Masked lungs',crop)
    folder=mask_volume.prepare(req,tmp_path/'masked',Event())
    staged=mask_volume.staged_workspace(req,folder)
    mask_volume.publish(c.imaging,c.segmentation,req,staged)
    return c,staged.imaging.series()[-1].dataset_id


@pytest.mark.parametrize('crop',[False,True])
@pytest.mark.parametrize('translation',[0.,5.])
def test_range_partition_native_grid_and_physical_preview(tmp_path,crop,translation):
    c,identity=masked_scene(tmp_path,translation,crop)
    s=app.capture(c,identity)
    original=s.mask.values.copy();images=[s.background.volume.copy(),s.overlay.volume.copy()]
    low,high=perfusion.intensity_range(s,Event())
    # Independent linear field oracle in ORIGINAL base native coordinates.
    xyz=np.indices(s.mask.values.shape)[::-1].transpose(1,2,3,0)
    original_a=np.asarray(s.background.masked_metadata['source_affine_lps'])
    points=xyz@s.mask.affine[:3,:3].T+s.mask.affine[:3,3]
    native=(points-original_a[:3,3])@np.linalg.inv(original_a[:3,:3]).T
    expected=native[...,0]*.25+native[...,1]*.5+native[...,2]*.125-1
    eligible=(s.mask.values!=0)&np.isfinite(s.background.volume)
    # Finite mask boundary interpolation can remove values; authoritative coverage.
    vals,valid=perfusion.values_at_centres(s,xyz.reshape(-1,3))
    eligible &= valid.reshape(eligible.shape)
    assert eligible.any() and np.any(~eligible)
    np.testing.assert_allclose(vals[valid],expected.reshape(-1)[valid],atol=1e-6)
    assert (low,high)==pytest.approx((expected[eligible].min(),expected[eligible].max()))
    cutoff=float(np.unique(expected[eligible])[len(np.unique(expected[eligible]))//2])
    result=perfusion.generate(s,cutoff,Event())
    np.testing.assert_array_equal(result.values,np.where(eligible,np.where(expected<=cutoff,1,2),0))
    assert {l.name for l in result.labels}=={'Perfusion defect','Normal perfusion'}
    assert result.segmentation_id!=s.mask.segmentation_id
    assert not result.values.flags.writeable
    from piriview.imaging.mpr import extract_plane
    from piriview.segmentation.service import sample_labels
    for dataset in (s.background,s.overlay):
        for axis in ('axial','coronal','sagittal'):
            plane=extract_plane(dataset,axis,1)
            mapping=c.imaging.coordinate_transform(dataset.dataset_id,s.background.dataset_id)
            samples=perfusion.preview_slice(s,plane.geometry,plane.pixels.shape,mapping,Event())
            labels=sample_labels(result,mapping.plane(plane.geometry),plane.pixels.shape)
            np.testing.assert_array_equal(np.isfinite(samples)&(samples<=cutoff),labels==1)
    np.testing.assert_array_equal(s.mask.values,original)
    for old,new in zip(images,(s.background.volume,s.overlay.volume)):np.testing.assert_array_equal(old,new)


def test_genuine_zero_inclusive_boundary_and_small_floats(tmp_path):
    c,identity=masked_scene(tmp_path)
    s=app.capture(c,identity)
    # Keep real MASK provenance/coverage, replace finite source values with a
    # calibrated synthetic tiny field, including genuine zero.
    overlay=s.overlay
    values=overlay.volume.copy();valid=np.isfinite(values)
    values[valid]=np.linspace(-.0000123,.0000123,np.count_nonzero(valid),dtype=np.float32)
    values[valid & (np.indices(values.shape)[0]==1)]=0
    from piriview.core.snapshots import immutable_array
    overlay.volume=immutable_array(values)
    s=app.capture(c,identity)
    low,high=perfusion.intensity_range(s,Event())
    assert -0.000013<=low<=0<high<0.000013
    a=perfusion.generate(s,0.,Event())
    xyz=np.indices(s.mask.values.shape)[::-1].reshape(3,-1).T
    v,valid=perfusion.values_at_centres(s,xyz)
    assert np.any(valid&(v==0))
    assert np.all(a.values.reshape(-1)[valid&(v==0)]==1)
    assert np.all(a.values.reshape(-1)[valid&(v>0)]==2)


@pytest.mark.parametrize('fault',['unmasked','missing','identity','alignment'])
def test_requires_verified_mask_identity(tmp_path,fault,monkeypatch):
    c,identity=masked_scene(tmp_path)
    s=app.capture(c,identity)
    if fault=='unmasked':s.overlay.masked_metadata=None
    elif fault=='missing':c.segmentation.commit((),replace_workspace=True)
    elif fault=='identity':s.overlay.masked_metadata={**s.overlay.masked_metadata,'copied_segmentation':{'segmentation_id':'other'}}
    else:
        monkeypatch.setattr(c.imaging,'approved_fusion_pair',lambda *args:False)
    with pytest.raises(ValueError):app.capture(c,identity)


def test_cancel_stale_memory_and_export_roundtrip(tmp_path,monkeypatch):
    c,identity=masked_scene(tmp_path)
    s=app.capture(c,identity);cancel=Event();cancel.set()
    before=c.segmentation.maps()
    for operation in (lambda:perfusion.generate(s,0,cancel),lambda:perfusion.intensity_range(s,cancel)):
        with pytest.raises(ComputationCancelled):operation()
    with monkeypatch.context() as m:
        m.setattr('piriview.segmentation.processing_memory.memory_budget',lambda:1)
        with pytest.raises(ValueError,match='RAM'):perfusion.generate(s,0,Event())
    assert c.segmentation.maps()==before
    result=perfusion.generate(s,.2,Event())
    c.segmentation.select((s.mask.segmentation_id,s.label_values[0]))
    with pytest.raises(ValueError,match='changed'):app.publish(c,s,result)
    s=app.capture(c,identity);app.publish(c,s,result)
    assert c.segmentation.selected==(result.segmentation_id,1)
    second=perfusion.generate(app.capture(c,identity),.2,Event())
    app.publish(c,app.capture(c,identity),second)
    assert c.segmentation.get(result.segmentation_id) is result
    assert second.segmentation_id!=result.segmentation_id
    from piriview.segmentation.exporting import export_labelmap
    import nibabel as nib
    export_labelmap(result,tmp_path/'perfusion.nii.gz')
    np.testing.assert_array_equal(np.asarray(nib.load(tmp_path/'perfusion.nii.gz').dataobj).transpose(2,1,0),result.values)
    from test_project import save,reload_into
    save(c,tmp_path/'perfusion.piriview');fresh=controller();reload_into(fresh,tmp_path/'perfusion.piriview')
    restored=fresh.segmentation.get(result.segmentation_id)
    np.testing.assert_array_equal(restored.values,result.values)
    assert restored.labels==result.labels
    assert app.capture(fresh,identity).mask.segmentation_id==s.mask.segmentation_id


def test_range_key_ignores_capture_time_but_not_source_and_cancel_midway(tmp_path,monkeypatch):
    c,identity=masked_scene(tmp_path)
    first=app.capture(c,identity)
    monkeypatch.setattr('piriview.core.provenance.utc_now_iso',lambda:'2099-01-01T00:00:00+00:00')
    second=app.capture(c,identity)
    assert app.source_key(first)==app.source_key(second)
    cancel=Event()
    with pytest.raises(ComputationCancelled):
        perfusion.generate(second,0,cancel,lambda *args:cancel.set())
    with pytest.raises(ComputationCancelled):
        perfusion.intensity_range(second,cancel)


def test_generated_labels_use_normal_brush_undo_without_complement_repair(tmp_path):
    c,identity=masked_scene(tmp_path)
    source=app.capture(c,identity)
    result=perfusion.generate(source,100,Event())
    app.publish(c,source,result)
    from piriview.imaging.mpr import extract_plane
    voxel=np.argwhere(result.values==1)[0]
    z,y,x=map(int,voxel)
    plane=extract_plane(source.background,'axial',z)
    point=plane.geometry.patient_point(y,x)
    c.segmentation.begin_stroke('native',plane.geometry,.1,erase=True)
    c.segmentation.extend_stroke(point);c.segmentation.finish_stroke()
    assert c.segmentation.get(result.segmentation_id).values[z,y,x]==0
    c.segmentation.history()
    assert c.segmentation.get(result.segmentation_id).values[z,y,x]==1
    c.segmentation.history(redo=True)
    assert c.segmentation.get(result.segmentation_id).values[z,y,x]==0
    assert c.segmentation.get(source.mask.segmentation_id) is source.mask


def test_manual_transform_crosshair_and_outside_coverage(tmp_path):
    c,identity=masked_scene(tmp_path,translation=5.)
    c.load_fusion_triplet(identity)
    ids=[c.navigation.context(i)['dataset_id'] for i in range(3)]
    base=c.imaging.load_reference(identity)
    centre=base.mpr_geometry.patient_point(1,1,1)
    for source in range(3):
        point=c.imaging.coordinate_transform(ids[0],ids[source]).point(centre)
        assert c.navigate_to_patient_point(source,ids[source],point)
        assert all(c.viewport_overlay(i).crosshair is not None for i in range(3))
    before=c.navigation.workspace_snapshot()
    assert not c.navigate_to_patient_point(0,identity,(10000.,10000.,10000.))
    assert c.navigation.workspace_snapshot()==before
