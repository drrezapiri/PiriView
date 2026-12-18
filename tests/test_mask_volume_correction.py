"""Rendered native frames, independent copied labels and atomic owner publication."""
from dataclasses import replace
from threading import Event

import numpy as np
import pytest

from piriview.imaging.masked_volume import affine, capture, prepare, staged_workspace, publish
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.ui.frame_display import frame_pixels
from test_file_import import controller, open_images, write_nifti


def clinical_scene(tmp_path, *, sparse=False, preferred=False, quantitative=False, invert=False, owner=None, coverage_hole=False, constant=False):
    c = owner or controller()
    shape = (65, 64, 128) if sparse else (9, 12, 16)
    data = np.linspace(-950., -400., np.prod(shape), dtype=np.float32).reshape(shape)
    if constant:
        data.fill(-800.)
    if quantitative:
        data = (data+1000)/10000
    if coverage_hole:
        data[2,4,4]=np.nan
    d = open_images(c,[write_nifti(tmp_path/'source.nii',data.transpose(2,1,0))]).descriptors[0]
    source = c.imaging.loaded_dataset(d.dataset_id)
    if not quantitative:
        source.modality='CT'
        from piriview.imaging.workspace import ImagingWorkspace
        from piriview.imaging.service import ImagingService
        workspace=c.imaging.workspace_snapshot()
        c.imaging.adopt_workspace(ImagingService.from_workspace(ImagingWorkspace(
            tuple(replace(d,modality='CT') if d.dataset_id==source.dataset_id else d for d in workspace.descriptors),
            workspace.datasets,workspace.links)))
    if preferred:
        source.window_center,source.window_width=50.,400.
    if invert:
        source.photometric_interpretation='MONOCHROME1'
    labels=np.zeros(shape,np.uint8)
    if sparse:
        # Stride-three flat sampling misses every finite sample in the result.
        for z in (5,50):
            for y in (7,46):
                indices=np.arange(1,127)
                indices=indices[(z*64*128+y*128+indices)%3!=0]
                labels[z,y,indices]=1
    else:
        labels[1:4,2:6,2:7]=1
        labels[6:8,7:10,9:14]=2
        labels[2,3,3]=0
    mask=LabelMap('seg:clinical','','Lungs',labels,affine(source),source.dataset_id,
        (SegmentLabel(1,'Left',(230,20,10)),SegmentLabel(2,'Right',(10,210,20),visible=False),
         SegmentLabel(3,'Unrelated',(20,30,210))), 'Reviewed',opacity=.27)
    c.segmentation.commit((mask,),replace_workspace=False)
    return c,source,c.segmentation.get(mask.segmentation_id)


def create(c,source,mask,tmp_path,crop):
    r=capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,2),'Masked lungs',crop)
    staged=staged_workspace(r,prepare(r,tmp_path/'result',Event()))
    publish(c.imaging,c.segmentation,r,staged)
    return c.imaging.loaded_dataset(c.imaging.series()[-1].dataset_id)


@pytest.mark.parametrize('sparse,preferred,crop',[(True,False,False),(False,True,True)])
def test_negative_anatomy_is_visible_in_actual_viewer_frames(tmp_path,sparse,preferred,crop):
    c,source,mask=clinical_scene(tmp_path,sparse=sparse,preferred=preferred)
    derived=create(c,source,mask,tmp_path,crop)
    c.assign_series_to_cell(derived.dataset_id,cell_id=0)
    # Initial assignment must choose an occupied slice even in disconnected data.
    frame=c.viewport_frame(0)
    pixels=frame_pixels(replace(frame,label_planes=()))
    assert np.isfinite(frame.pixels).any()
    assert pixels[np.isfinite(frame.pixels)].max()>0
    assert not pixels[~np.isfinite(frame.pixels)].any()


@pytest.mark.parametrize('crop',[True,False])
@pytest.mark.parametrize('invert',[True,False])
@pytest.mark.parametrize('quantitative',[True,False])
def test_render_all_axes_window_adjustment_and_patient_positions(tmp_path,crop,invert,quantitative):
    c,source,mask=clinical_scene(tmp_path,quantitative=quantitative,invert=invert)
    derived=create(c,source,mask,tmp_path,crop)
    c.assign_series_to_cell(derived.dataset_id,cell_id=0)
    for orientation in ('axial','coronal','sagittal'):
        c.set_orientation(0,orientation)
        frame=c.viewport_frame(0)
        rgb=frame_pixels(replace(frame,label_planes=()))
        assert rgb[np.isfinite(frame.pixels)].max()>0
        assert not rgb[~np.isfinite(frame.pixels)].any()
        row,column=np.argwhere(np.isfinite(frame.pixels))[0]
        point=frame.geometry.patient_point(row,column)
        native=np.linalg.inv(affine(derived))@[*point,1]
        x,y,z=np.rint(native[:3]).astype(int)
        assert frame.pixels[row,column]==derived.volume[z,y,x]
        before=rgb.copy()
        center,width=c.window_level_for_cell(0)
        assert c.set_window_level(0,center+width/4,width*1.5)
        after=frame_pixels(replace(c.viewport_frame(0),label_planes=()))
        assert np.any(before!=after)
        assert c.adjust_window_level(0,1,1)
        if quantitative:
            assert c.window_level_for_cell(0)[1]<1


@pytest.mark.parametrize('selected',[(1,),(1,2)])
@pytest.mark.parametrize('crop',[True,False])
def test_independent_copy_styles_geometry_export_and_restore(tmp_path,selected,crop):
    from test_project import save,reload_into
    import nibabel as nib
    c,source,mask=clinical_scene(tmp_path)
    r=capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,selected,'Copy',crop)
    stage=staged_workspace(r,prepare(r,tmp_path/'result',Event()))
    copied=stage.segmentation;derived=stage.imaging.loaded_dataset(copied.target_dataset_id)
    expected=np.where(np.isin(mask.values,selected),mask.values,0)
    if crop:
        q=np.argwhere(expected);lo=q.min(axis=0);hi=q.max(axis=0)+1
        expected=expected[tuple(slice(a,b) for a,b in zip(lo,hi))]
    np.testing.assert_array_equal(copied.values,expected)
    np.testing.assert_allclose(copied.affine,affine(derived),atol=1e-10)
    assert copied.segmentation_id!=mask.segmentation_id and copied.opacity==mask.opacity
    for label in copied.labels:
        old=next(l for l in mask.labels if l.value==label.value)
        assert (label.name,label.color,label.visible)==(old.name,old.color,old.visible)
        assert label.label_id!=old.label_id and label.origin=='derived' and not label.locked
    assert tuple(l.value for l in copied.labels)==selected
    publish(c.imaging,c.segmentation,r,stage)
    assert c.segmentation.get(mask.segmentation_id) is mask
    assert c.segmentation.get(copied.segmentation_id) is copied
    c.segmentation.export(copied.segmentation_id,tmp_path/'copy.nii.gz')
    exported=nib.load(tmp_path/'copy.nii.gz')
    np.testing.assert_array_equal(np.asarray(exported.dataobj).transpose(2,1,0),expected)
    np.testing.assert_allclose(exported.affine,np.diag([-1.,-1.,1.,1.])@copied.affine,atol=1e-6)
    save(c,tmp_path/'copy.piriview')
    fresh=controller();reload_into(fresh,tmp_path/'copy.piriview')
    restored=fresh.segmentation.get(copied.segmentation_id)
    np.testing.assert_array_equal(restored.values,copied.values)
    assert restored.labels==copied.labels and restored.opacity==copied.opacity
    assert [l.label_id for l in restored.labels]==[l.label_id for l in copied.labels]
    restored_image=fresh.imaging.loaded_dataset(copied.target_dataset_id)
    provenance=restored_image.masked_metadata
    assert provenance['segmentation_id']==mask.segmentation_id
    assert provenance['copied_segmentation']['segmentation_id']==copied.segmentation_id


def test_copy_from_oblique_different_mask_grid_is_categorical_and_editable(tmp_path):
    from piriview.segmentation.service import sample_label_points
    from test_segment_editing import stroke
    c,source,mask=clinical_scene(tmp_path)
    a=affine(source);angle=.17
    rotation=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1]])
    a[:3,:3]=rotation@a[:3,:3]@np.diag([.6,.8,.7]);a[:3,3]+=(.23,.19,.11)
    values=np.zeros((14,18,25),np.uint8);values[1:12,2:16,2:22]=1;values[4:7,5:8,7:10]=2
    mask=replace(mask,segmentation_id='seg:different-grid',affine=a,values=values)
    c.segmentation.commit((mask,),replace_workspace=False)
    mask=c.segmentation.get(mask.segmentation_id)
    r=capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,2),'Aligned',False)
    stage=staged_workspace(r,prepare(r,tmp_path/'result',Event()))
    z,y,x=np.indices(source.shape);grid=np.stack((x,y,z),axis=-1)@affine(source)[:3,:3].T+affine(source)[:3,3]
    expected=sample_label_points(mask,grid)
    np.testing.assert_array_equal(stage.segmentation.values,expected)
    publish(c.imaging,c.segmentation,r,stage)
    copied=stage.segmentation
    c.assign_series_to_cell(copied.target_dataset_id,cell_id=0);c.select_cell(0)
    c.segment_tools.select(0,(copied.segmentation_id,1))
    z,y,x=np.argwhere(copied.values==1)[0];c.set_slice(0,int(z))
    stroke(c,[(float(y),float(x))],erase=True,radius=.1)
    assert c.segmentation.get(copied.segmentation_id).values[z,y,x]==0
    c.segmentation.history()
    np.testing.assert_array_equal(c.segmentation.get(copied.segmentation_id).values,expected)
    c.segment_tools.new(0,'Abnormality',copied.segmentation_id)
    assert len(c.segmentation.get(copied.segmentation_id).labels)==3
    assert c.segmentation.get(mask.segmentation_id) is mask
    numerical=c.imaging.loaded_dataset(copied.target_dataset_id).volume.copy()
    c.segmentation.select((mask.segmentation_id,1));c.segmentation.delete_segment((mask.segmentation_id,1))
    np.testing.assert_array_equal(c.imaging.loaded_dataset(copied.target_dataset_id).volume,numerical)
    np.testing.assert_array_equal(c.segmentation.get(copied.segmentation_id).values,expected)


@pytest.mark.parametrize('failure',['duplicate','peer_rejection','catalog_barrier','restoration'])
def test_image_and_segmentation_publication_are_atomic(tmp_path,monkeypatch,failure):
    import nibabel as nib
    c,source,mask=clinical_scene(tmp_path)
    r=capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,2),'Atomic')
    folder=prepare(r,tmp_path/'result',Event())
    before=c.imaging.workspace_snapshot(),c.segmentation.maps(),c.imaging.catalog_revision,c.segmentation.revision
    if failure=='restoration':
        stored=nib.load(folder/'segmentation.nii.gz')
        nib.save(nib.Nifti1Image(np.zeros(stored.shape,np.uint8),stored.affine),folder/'segmentation.nii.gz')
        with pytest.raises(ValueError,match='Copied segmentation file changed'):
            staged_workspace(r,folder)
    else:
        staged=staged_workspace(r,folder)
        if failure=='duplicate':staged=replace(staged,segmentation=replace(staged.segmentation,segmentation_id=mask.segmentation_id))
        def reject(*args,**kwargs):raise ValueError('Injected rejection')
        if failure=='peer_rejection':monkeypatch.setattr(c.segmentation,'add_snapshots',reject)
        if failure=='catalog_barrier':c.imaging.add_catalog_barrier(reject)
        with pytest.raises(ValueError):publish(c.imaging,c.segmentation,r,staged)
    assert c.imaging.workspace_snapshot()==before[0] and c.segmentation.maps()==before[1]
    assert (c.imaging.catalog_revision,c.segmentation.revision)==before[2:]


@pytest.mark.parametrize('crop',[True,False])
def test_fusion_rendering_shared_copy_and_different_native_grids(tmp_path,crop):
    from piriview.imaging.transforms import RigidTransform
    from piriview.imaging.relationships import CoordinateLink
    from piriview.imaging.workspace import ImagingWorkspace
    from piriview.imaging.service import ImagingService
    from piriview.segmentation.service import sample_label_points
    from piriview.fusion.workspace import FusionWorkspace
    from piriview.core.display import PetDisplay
    from piriview.core.fusion import FusionDisplay
    from test_project import save,reload_into
    from test_segment_editing import stroke
    c,base,original=clinical_scene(tmp_path,coverage_hole=True)
    a=affine(base);a[:3,:3]*=.5;a[:3,3]+=(5.,-3.,2.)
    data=np.linspace(.01,.06,18*24*32,dtype=np.float32).reshape(18,24,32)
    data[4:6,8:10,8:10]=np.nan
    d=open_images(c,[write_nifti(tmp_path/'iodine.nii',data.transpose(2,1,0),np.diag([-1.,-1.,1.,1.])@a)]).descriptors[0]
    overlay=c.imaging.loaded_dataset(d.dataset_id)
    w=c.imaging.workspace_snapshot()
    link=CoordinateLink(base.dataset_id,overlay.dataset_id,base.mpr_geometry.frame_of_reference_uid,
        overlay.mpr_geometry.frame_of_reference_uid,RigidTransform(translation=(5.,-3.,2.)))
    c.imaging.adopt_workspace(ImagingService.from_workspace(ImagingWorkspace(w.descriptors,w.datasets,(link,))))
    workspace=FusionWorkspace(c.imaging);workspace.select_sources(base.dataset_id,overlay.dataset_id)
    workspace.set_display(50.,400.,PetDisplay(0.,.001),FusionDisplay())
    fusion=workspace.commit(description='CT iodine',confirmed=True)
    r=capture(c.imaging,c.segmentation,fusion.dataset_id,original.segmentation_id,(1,2),'Masked fusion',crop)
    folder=prepare(r,tmp_path/'fusion-result',Event());stage=staged_workspace(r,folder)
    copied=stage.segmentation;new_fusion=stage.imaging.series()[-1]
    new_base=stage.imaging.loaded_dataset(new_fusion.base_dataset_id)
    new_overlay=stage.imaging.loaded_dataset(new_fusion.overlay_dataset_id)
    assert copied.target_dataset_id==new_base.dataset_id and copied.values.shape==new_base.shape
    assert new_overlay.shape!=new_base.shape
    assert {a.target_dataset_id for a in copied.image_associations}=={new_base.dataset_id,new_overlay.dataset_id}
    z,y,x=np.indices(new_overlay.shape)
    points=np.stack((x,y,z),axis=-1)@affine(new_overlay)[:3,:3].T+affine(new_overlay)[:3,3]
    transform=stage.imaging.image_coordinate_mapping(new_overlay.dataset_id,new_base.dataset_id).transform
    categorical=sample_label_points(copied,points,transform)
    native=(points-affine(overlay)[:3,3])@np.linalg.inv(affine(overlay)[:3,:3]).T
    q=np.rint(native).astype(int);valid=np.isfinite(new_overlay.volume)
    expected=(categorical!=0)&np.isfinite(overlay.volume[q[...,2],q[...,1],q[...,0]])
    np.testing.assert_array_equal(valid,expected)
    np.testing.assert_array_equal(new_overlay.volume[valid],overlay.volume[q[...,2][valid],q[...,1][valid],q[...,0][valid]])
    publish(c.imaging,c.segmentation,r,stage)
    assert c.segmentation.maps(c.imaging.reference_id(new_fusion.dataset_id))==(copied,)
    assert c.segmentation.maps(new_overlay.dataset_id)==(copied,)
    c.assign_series_to_cell(new_fusion.dataset_id,cell_id=0);c.select_cell(0)
    frame=c.viewport_frame(0)
    only_base=frame_pixels(replace(frame,label_planes=(),fusion_display=replace(frame.fusion_display,overlay_visible=False)))
    fused=frame_pixels(replace(frame,label_planes=()))
    assert only_base.max()>0 and np.any(fused!=only_base)
    assert not fused[~np.isfinite(frame.pixels)].any()
    c.assign_series_to_cell(new_overlay.dataset_id,cell_id=1)
    assert frame_pixels(replace(c.viewport_frame(1),label_planes=())).max()>0
    c.select_cell(1)
    # Shared labels may describe anatomy with absent overlay coverage; neither
    # painting nor morphology may treat that missing numerical data as valid.
    c.segment_tools.select(1,(copied.segmentation_id,1))
    fields=c.segment_tools._effect_locks(copied)
    assert len([f for f in fields if f.labels is None])==2
    frame=c.viewport_frame(1);rgb=frame_pixels(frame)
    assert not rgb[~np.isfinite(frame.pixels)].any()
    c.select_cell(0)
    c.segment_tools.select(0,(copied.segmentation_id,1))
    z,y,x=np.argwhere(copied.values==1)[0];c.set_slice(0,int(z))
    stroke(c,[(float(y),float(x))],erase=True,radius=.1)
    c.segmentation.history()
    np.testing.assert_array_equal(c.segmentation.get(copied.segmentation_id).values,copied.values)
    assert c.segmentation.get(original.segmentation_id) is original
    save(c,tmp_path/'fusion.piriview')
    fresh=controller();reload_into(fresh,tmp_path/'fusion.piriview')
    restored=fresh.segmentation.get(copied.segmentation_id)
    assert restored.labels==copied.labels and restored.image_associations==copied.image_associations
    assert fresh.imaging.fusion_descriptor(new_fusion.dataset_id)==new_fusion
    fresh.assign_series_to_cell(new_fusion.dataset_id,cell_id=0)
    assert frame_pixels(replace(fresh.viewport_frame(0),label_planes=())).max()>0


def test_additive_copy_preserves_unrelated_unsaved_history(tmp_path):
    from test_segment_editing import stroke
    c,source,mask=clinical_scene(tmp_path)
    c.assign_series_to_cell(source.dataset_id,cell_id=0);c.select_cell(0);c.set_slice(0,1)
    c.segment_tools.select(0,(mask.segmentation_id,1))
    stroke(c,[(0.,0.)],radius=.1)
    original=c.segmentation.get(mask.segmentation_id)
    actions=tuple(c.segmentation._undo)
    result=create(c,source,original,tmp_path,True)
    copied=c.segmentation.maps(result.dataset_id)[0]
    assert tuple(c.segmentation._undo)==actions
    assert c.segmentation.get(original.segmentation_id) is original
    c.segmentation.history()
    assert not c.segmentation.get(original.segmentation_id).values[1,0,0]
    assert c.segmentation.get(copied.segmentation_id) is copied
    assert c.imaging.loaded_dataset(result.dataset_id) is result


def test_legacy_dev197_display_recovery_and_cached_defaults(tmp_path,monkeypatch):
    import json
    import nibabel as nib
    from piriview.imaging.file_loader import load_file,image_dataset
    from piriview.imaging.workspace import ImagingWorkspace
    from piriview.imaging.service import ImagingService
    c,source,mask=clinical_scene(tmp_path,sparse=True)
    r=capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,),'Legacy',False)
    folder=prepare(r,tmp_path/'result',Event())
    old=nib.load(folder/'layer_0.nii.gz')
    metadata=json.loads(old.header.extensions[0].get_content())
    metadata.pop('display_defaults');metadata.pop('copied_segmentation')
    metadata['window_center']=None;metadata['window_width']=None
    legacy=nib.Nifti2Image(np.asanyarray(old.dataobj),old.affine)
    legacy.header.extensions.append(nib.nifti1.Nifti1Extension(6,json.dumps(metadata).encode()))
    nib.save(legacy,tmp_path/'legacy.nii.gz')
    volume=load_file(tmp_path/'legacy.nii.gz')[0];loaded=image_dataset(volume)
    assert loaded.window_center is None and loaded.window_width is None
    service=ImagingService.from_workspace(ImagingWorkspace((volume.descriptor,),(loaded,),()))
    c.imaging.adopt_workspace(service)
    import piriview.rendering.window_level as windows
    def unexpected(*args,**kwargs):pytest.fail('Display defaults must not be recomputed on assignment/slices')
    monkeypatch.setattr(windows,'masked_display_defaults',unexpected)
    c.assign_series_to_cell(loaded.dataset_id,cell_id=0)
    assert frame_pixels(replace(c.viewport_frame(0),label_planes=())).max()>0
    for _ in range(2):
        c.set_slice(0,c.navigation.state(0).slice_index)
        c.adjust_window_level(0,1,1)
        c.viewport_frame(0)


def test_cancel_during_staged_restore_never_publishes(tmp_path):
    from piriview.core.cancellation import ComputationCancelled
    c,source,mask=clinical_scene(tmp_path)
    r=capture(c.imaging,c.segmentation,source.dataset_id,mask.segmentation_id,(1,2),'Cancelled')
    folder=prepare(r,tmp_path/'result',Event())
    before=c.imaging.series(),c.segmentation.maps()
    cancel=Event();cancel.set()
    with pytest.raises(ComputationCancelled):staged_workspace(r,folder,cancel)
    assert (c.imaging.series(),c.segmentation.maps())==before


@pytest.mark.parametrize('quantitative',[False,True])
@pytest.mark.parametrize('invert',[False,True])
def test_constant_retained_anatomy_has_a_visible_window(tmp_path,quantitative,invert):
    c,source,mask=clinical_scene(tmp_path,constant=True,quantitative=quantitative,invert=invert,preferred=True)
    result=create(c,source,mask,tmp_path,True)
    c.assign_series_to_cell(result.dataset_id,cell_id=0)
    frame=c.viewport_frame(0);pixels=frame_pixels(replace(frame,label_planes=()))
    assert pixels[np.isfinite(frame.pixels)].min()>0
    assert not pixels[~np.isfinite(frame.pixels)].any()


@pytest.mark.parametrize('angle',[0.,.37])
@pytest.mark.parametrize('selected',[(1,),(1,2)])
def test_anisotropic_oblique_half_voxels_match_shared_categorical_sampler(tmp_path,angle,selected):
    import nibabel as nib
    from piriview.imaging.file_loader import load_file,image_dataset
    from piriview.imaging.masked_volume import masked_layer
    from piriview.imaging.transforms import RigidTransform
    from piriview.segmentation.service import sample_label_points
    a=np.diag([.7,1.3,2.5,1.]);a[:3,3]=(197.31,-238.82,11.15)
    rotation=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1.]])
    a[:3,:3]=rotation@a[:3,:3]
    b=a.copy();b[:3,:3]*=.5
    path=tmp_path/'half-voxels.nii.gz'
    nib.save(nib.Nifti2Image(np.arange(8000,dtype=np.float32).reshape(20,20,20),
        np.diag([-1.,-1.,1.,1.])@b),path)
    source=image_dataset(load_file(path)[0])
    z,y,x=np.indices((10,10,10));labels=(x%2+1).astype(np.uint8)
    mask=LabelMap('seg:half','','Checker',labels,a,source.dataset_id,
        (SegmentLabel(1,'A',(1,2,3)),SegmentLabel(2,'B',(4,5,6))), 'Reviewed')
    values,_,copied=masked_layer(source,mask,selected,RigidTransform(),False,Event(),copy_labels=True)
    z,y,x=np.indices(source.shape)
    points=np.stack((x,y,z),axis=-1)@affine(source)[:3,:3].T+affine(source)[:3,3]
    expected=sample_label_points(mask,points)
    expected=np.where(np.isin(expected,selected),expected,0)
    np.testing.assert_array_equal(copied,expected)
    np.testing.assert_array_equal(np.isfinite(values),expected!=0)
    np.testing.assert_array_equal(values[expected!=0],source.volume[expected!=0])
