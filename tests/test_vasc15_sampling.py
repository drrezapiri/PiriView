"""Independent physical/categorical oracles for the shared surface adapter."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.segmentation.models import LabelMap, SegmentLabel, SegmentAssociation
from piriview.segmentation.service import SegmentationService, sample_label_points, sample_labels
from piriview.imaging.geometry import PlaneGeometry
from piriview.imaging.transforms import RigidTransform
from piriview.imaging.coordinate_mapping import CoordinateMapping
from piriview.vascular.reconstruction import Reconstructor, ReconstructionRequest
from piriview.vascular.views import VesselView
from test_vasc14_fov import large_source as large_source


def mask(affine=None, target='ct', associations=None):
    z,y,x=np.indices((9,11,13))
    values=np.where((x-4)**2+(y-5)**2+(z-4)**2<10,301,0)
    values[(x>=9)&(y<4)&(z>=5)]=70001
    return LabelMap('seg:physical','','Physical labels',values,
        np.eye(4) if affine is None else affine,target,
        (SegmentLabel(301,'A',(255,0,0)),SegmentLabel(70001,'B',(0,255,0))),
        'reviewed',associations=associations)


def oracle(item,points,transform=None):
    """Scalar nearest-cell definition independent of the vectorized backend."""
    output=np.zeros(points.shape[:-1],dtype=np.int64)
    inv=np.linalg.inv(item.affine)
    for index in np.ndindex(output.shape):
        point=points[index]
        if not np.isfinite(point).all():continue
        if transform is not None:point=transform.point(point)
        xyz=inv@np.r_[point,1.]
        if all(-.5<=xyz[a]<item.values.shape[2-a]-.5 for a in range(3)):
            x,y,z=np.floor(xyz[:3]+.5+1e-8).astype(int)
            x,y,z=np.minimum((x,y,z),np.asarray(item.values.shape[::-1])-1)
            output[index]=item.values[z,y,x]
    return output


@pytest.mark.parametrize('angle',[0.,37.])
@pytest.mark.parametrize('spacing',[(1.,1.,1.),(.7,1.4,2.3)])
def test_plane_and_nonplanar_points_share_categorical_physical_backend(angle,spacing):
    rigid=RigidTransform.from_controls((11,-4,8),(19,angle,23))
    affine=np.eye(4);affine[:3,:3]=np.asarray(rigid.rotation).reshape(3,3)@np.diag(spacing);affine[:3,3]=rigid.translation
    item=mask(affine)
    plane=PlaneGeometry(tuple(affine[:3,3]+affine[:3,2]*4),tuple(affine[:3,1]),tuple(affine[:3,0]))
    y,x=np.indices((11,13));points=plane.origin+y[...,None]*np.array(plane.row_step)+x[...,None]*np.array(plane.column_step)
    expected=item.values[4]
    np.testing.assert_array_equal(sample_labels(item,plane,(11,13)),expected)
    points=points+np.sin(x)[...,None]*affine[:3,2]
    result=sample_label_points(item,points)
    np.testing.assert_array_equal(result,oracle(item,points))
    assert set(np.unique(result))<={0,301,70001} and not result.flags.writeable


def test_nonfinite_coverage_edges_and_chunked_transform_without_volume_copy():
    item=mask();original=item.values
    points=np.tile(np.array([[4,5,4],[10,2,6],[-.50001,5,4],[12.5,2,6],
        [np.nan,0,0],[0,np.inf,0],[0,0,-np.inf],[1e100,0,0]]),(5000,1))
    transform=RigidTransform(translation=(0.,0.,0.))
    with np.errstate(all='raise'):result=sample_label_points(item,points,transform)
    assert len(result)>32768
    np.testing.assert_array_equal(result[:8],[301,70001,0,0,0,0,0,0])
    assert item.values is original and not original.flags.writeable


@pytest.mark.parametrize('ready',[False,True])
def test_existing_associations_subsets_readonly_visibility_and_approved_mapping(ready):
    service=SegmentationService()
    first=mask(target='anchor',associations=(SegmentAssociation('ct',(70001,)),))
    second=replace(mask(),segmentation_id='seg:second')
    service.commit((first,second),replace_workspace=True)
    transform=RigidTransform.from_controls((2,1,0),(0,0,90),(4,4,4))
    def resolver(source,target):
        assert (source,target)==('anchor','ct')
        return CoordinateMapping(transform if ready else None,'approved' if ready else 'pending')
    points=np.array([[[4.,5.,4.],[10.,2.,6.]]])
    layers=service.point_layers('ct',points,'surface',resolver)
    assert len(layers)==1+ready
    if ready:
        np.testing.assert_array_equal(layers[0].values,oracle(first,points,transform.inverse()))
        assert [l.value for l in layers[0].labels]==[70001]
    assert service.point_layers('unassociated',points,'surface',resolver)==()
    service.set_read_only_masks(('seg:second',));service.set_label_visible('seg:second',301,False)
    layers=service.point_layers('ct',points,'surface',resolver)
    assert not next(l for l in layers[-1].labels if l.value==301).visible
    assert service.get('seg:second').labels[0].visible
    assert len(service._cache)<=16


@pytest.mark.parametrize('kind',['orthogonal','straightened','stretched'])
@pytest.mark.parametrize('angle',[0.,41.])
def test_reconstruction_uses_exact_displayed_samples_on_different_label_grid(large_source,kind,angle):
    data,path=large_source;g=data.mpr_geometry
    affine=np.eye(4);affine[:3,:3]=np.column_stack((g.column_step,g.row_step,g.slice_step))*2;affine[:3,3]=g.origin
    z,y,x=np.indices(tuple((n+1)//2 for n in data.volume.shape))
    values=np.where((x-45)**2+(y-25)**2<14**2,301,0);values[(x>55)&(z>5)]=70001
    item=replace(mask(affine,target=data.dataset_id),values=values)
    service=SegmentationService();service.commit((item,),replace_workspace=True)
    view=VesselView(0,kind,path.path_id,data.dataset_id,rotation_deg=angle,fov_mm=300 if kind=='stretched' else 60.,position_mm=40.)
    engine=Reconstructor()
    for stride in ([1,4] if kind!='orthogonal' else [1]):
        request=ReconstructionRequest('case',view,path,data,display_stride=stride)
        result=engine.calculate(request);r=result.reslice
        layer=service.point_layers(data.dataset_id,r.points_lps,(request.key,result.sampling_token),valid=np.isfinite(r.values))[0]
        # Exhaustive independent affine nearest-cell oracle over the whole grid.
        expected=oracle(item,r.points_lps);expected[~np.isfinite(r.values)]=0
        np.testing.assert_array_equal(layer.values,expected)
        assert (layer.values==301).any()
        assert not layer.values[~np.isfinite(r.values)].any()
        if kind=='stretched':assert result.fov_mm>160
    assert service.get(item.segmentation_id).values is item.values


def test_sampling_lru_invalidates_alignment_and_limits_buffers():
    service=SegmentationService();item=mask(target='anchor',associations=(SegmentAssociation('ct'),))
    service.commit((item,),replace_workspace=True);points=np.array([[[4.,5.,4.]]])
    def layers(shift,key):
        return service.point_layers('ct',points,key,lambda a,b:CoordinateMapping(RigidTransform(translation=(shift,0,0)),'reviewed'))
    assert layers(0,0)[0].values.item()==301 and layers(100,0)[0].values.item()==0
    first=layers(0,0)[0].values
    assert layers(0,0)[0].values is first
    for key in range(30):layers(0,key)
    assert len(service._cache)==16


def test_imaging_approved_interseries_transform_and_pending_removal(tmp_path):
    from test_segment_associations import setup_pair,align
    from piriview.vascular.models import VesselPath,PathSource
    c,ids,_,_,prepared=setup_pair(tmp_path,different_frames=True,reference='pet')
    c.commit_import(prepared);data=c.imaging.loaded_dataset(ids[0]);g=data.mpr_geometry
    path=VesselPath('path','CT path','case',PathSource.from_dataset(data),
        tuple(g.patient_point(*p) for p in ((1,4,4),(4,4,4),(7,4,4))))
    view=VesselView(0,'straightened',path.path_id,ids[0],fov_mm=4.)
    request=ReconstructionRequest('case',view,path,data);result=Reconstructor().calculate(request);points=result.reslice.points_lps
    def layers():return c.segmentation.point_layers(ids[0],points,'surface',c.imaging.image_coordinate_mapping)
    assert not layers()
    transform=RigidTransform.from_controls((1,0,0),(0,0,90),(4,4,4))
    align(c,ids,transform)
    item=c.segmentation.maps()[0];mapping=c.segmentation.mapping(item,ids[0],c.imaging.image_coordinate_mapping)
    np.testing.assert_array_equal(layers()[0].values,oracle(item,points,mapping.transform.inverse()))
    assert layers()[0].values.any()
    align(c,ids,RigidTransform(translation=(100,0,0)))
    assert not layers()[0].values.any()
    c.set_series_coordinate_link(c.coordinate_link_options(0)[0],False)
    assert not layers()
