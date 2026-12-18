"""Approved mappings, original-grid differences, stale contexts and permissions."""
from types import SimpleNamespace
from dataclasses import replace
import numpy as np
import pytest
from piriview.core.view_transform import ViewTransform
from piriview.imaging.mpr import extract_plane
from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.models import LabelMap,SegmentLabel,SegmentAssociation
from piriview.segmentation.plane_editing import PlaneFootprint
from test_segment_associations import setup_pair,align


def test_real_imaging_alignment_different_mask_grid_and_stale_transform(tmp_path):
    c,ids,_,_,prepared=setup_pair(tmp_path,different_frames=True,reference='pet')
    c.commit_import(prepared);item=c.segmentation.maps()[0]
    label=item.labels[0];c.segmentation.select((item.segmentation_id,label.value))
    data=c.imaging.loaded_dataset(ids[0]);image=extract_plane(data,'axial',4)
    c.derived_views[0]=SimpleNamespace(source_id=ids[0],transform=ViewTransform(),
        segmentation_context=lambda:(image.geometry,image.pixels.shape,image.pixels,'exact-orthogonal'))
    with pytest.raises(ValueError,match='pending'):c.segment_tools.target(0)
    transform=RigidTransform.from_controls((1,0,0),(0,0,90),(4,4,4));align(c,ids,transform)
    target=c.segment_tools.target(0)
    mapping=c.segmentation.mapping(item,ids[0],c.imaging.image_coordinate_mapping).transform
    expected=mapping.inverse().plane(image.geometry)
    assert target.source_plane==expected and target.footprint==PlaneFootprint.from_geometry(expected,image.pixels.shape)
    c.segment_tools.gesture(0,'begin',(4.,4.),.7,False)
    c.segment_tools.gesture(0,'finish',(4.,4.),.7,False)
    values=c.segmentation.get(item.segmentation_id).values
    point=expected.patient_point(4.,4.)
    xyz=np.linalg.inv(item.affine)@np.r_[point,1.];x,y,z=np.floor(xyz[:3]+.5).astype(int)
    assert values[z,y,x]==label.value and not np.array_equal(values,item.values)
    c.segmentation.history();c.segment_tools.changed()
    np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values,item.values)
    from piriview.segmentation.effects import calculate_effect
    job=c.segment_tools.prepare_effect(0,(-1e9,1e9));result=calculate_effect(job.request)
    align(c,ids,RigidTransform(translation=(2,0,0)))
    with pytest.raises(ValueError):c.segment_tools.accept_effect(job,result)
    np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values,item.values)
    c.set_series_coordinate_link(c.coordinate_link_options(0)[0],False)
    with pytest.raises(ValueError,match='pending'):c.segment_tools.target(0)


def test_shared_lock_fields_and_per_series_subset_protect_original_voxels(tmp_path):
    c,ids,_,_,prepared=setup_pair(tmp_path,reference='ct')
    c.commit_import(prepared);source=c.imaging.loaded_dataset(ids[0]);g=source.mpr_geometry
    affine=np.eye(4);affine[:3,:3]=np.column_stack((g.column_step,g.row_step,g.slice_step));affine[:3,3]=g.origin
    blank=LabelMap('seg:blank','','Writable',np.zeros(source.shape,np.int16),affine,ids[0],
        (SegmentLabel(1,'Paint',(255,0,0)),SegmentLabel(2,'Locked',(0,255,0),locked=True)),'reviewed')
    values=blank.values.copy();values[4,4,4]=2
    blank=replace(blank,values=values)
    c.segmentation.commit((blank,),replace_workspace=False);c.segmentation.select((blank.segmentation_id,1))
    foreign=c.segmentation.maps()[0];foreign_values=foreign.values
    image=extract_plane(source,'axial',4)
    c.derived_views[0]=SimpleNamespace(source_id=ids[0],transform=ViewTransform(),
        segmentation_context=lambda:(image.geometry,image.pixels.shape,image.pixels,'plane'))
    c.segment_tools.gesture(0,'begin',(4.,4.),1.4,False);c.segment_tools.gesture(0,'finish',(4.,4.),1.4,False)
    result=c.segmentation.get(blank.segmentation_id).values
    assert result[4,4,4]==2 and (result==1).any()
    assert c.segmentation.get(foreign.segmentation_id).values is foreign_values
    c.segmentation.set_associations(blank.segmentation_id,(SegmentAssociation(ids[0],(2,)),))
    with pytest.raises(ValueError,match='associated'):c.segment_tools.target(0)
