"""Independent native-cell intersection oracles for thin physical edits."""
from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from piriview.segmentation.models import LabelMap,SegmentLabel
from piriview.segmentation.plane_editing import PlaneFootprint
from piriview.imaging.transforms import RigidTransform


def mask(affine=np.eye(4),shape=(9,9,9)):
    return LabelMap('seg:edit','','Mask',np.zeros(shape,np.int16),affine,'ct',
        (SegmentLabel(1,'Vessel',(255,0,0)),),'reviewed')


@pytest.mark.parametrize('radius',[.1,.49,.5,1.,1.7,3.])
def test_axial_equivalent_circle_intersects_native_cells_not_an_arbitrary_slab(radius):
    item=mask();plane=PlaneFootprint((0,0,4),(0,1,0),(1,0,0),(9,9))
    ids=plane.indices(item,np.ones(plane.shape,bool),capsule=((4,4,4),(4,4,4),radius))
    actual=set(np.unravel_index(i,item.values.shape) for i in ids)
    expected={(4,y,x) for y in range(9) for x in range(9)
        if max(abs(y-4)-.5,0)**2+max(abs(x-4)-.5,0)**2<radius**2-1e-10}
    assert actual==expected


@pytest.mark.parametrize('spacing',[(1.,1.,1.),(.7,1.3,2.1)])
@pytest.mark.parametrize('angle',[0.,29.])
@pytest.mark.parametrize('delta',[0.,.23])
def test_fully_oblique_anisotropic_cell_plane_disk_intersection_analytic(spacing,angle,delta):
    rigid=RigidTransform.from_controls((13,-8,11),(angle,angle/2,angle/3))
    rotation=np.array(rigid.rotation).reshape(3,3);affine=np.eye(4)
    affine[:3,:3]=rotation@np.diag(spacing);affine[:3,3]=rigid.translation
    item=mask(affine);a=np.sqrt(.5)
    footprint=PlaneFootprint(rigid.point((0,0,delta)),tuple(rotation@(0,a,a)),tuple(rotation@(1,0,0)),(30,30))
    center=rigid.point((3.2,4.1,4.1+delta));radius=1.45
    ids=footprint.indices(item,np.ones(footprint.shape,bool),capsule=(center,center,radius))
    actual={tuple(p) for p in np.array(np.unravel_index(ids,item.values.shape)).T}
    expected=set();sx,sy,sz=spacing
    for z,y,x in np.ndindex(item.values.shape):
        lo=max((y-.5)*sy,(z-.5)*sz-delta);hi=min((y+.5)*sy,(z+.5)*sz-delta)
        if hi-lo<=1e-9:continue
        dx=max((x-.5)*sx-3.2,3.2-(x+.5)*sx,0)
        dt=max(lo-4.1,4.1-hi,0)
        if dx*dx+2*dt*dt<radius*radius-1e-9:expected.add((z,y,x))
    assert actual==expected and actual


def test_swept_stroke_has_no_sparse_sample_gaps_and_selection_respects_pixel_cells():
    item=mask(shape=(9,20,20));plane=PlaneFootprint((0,0,4),(0,1,0),(1,0,0),(20,20))
    selection=np.ones(plane.shape,bool)
    whole=set(plane.indices(item,selection,capsule=((2,2,4),(16,16,4),.6)))
    pieces=set()
    for i in range(14):pieces.update(plane.indices(item,selection,capsule=((2+i,2+i,4),(3+i,3+i,4),.6)))
    assert whole==pieces
    selection[:]=False;selection[5:8,4:9]=True
    ids=plane.indices(item,selection)
    assert {tuple(p) for p in np.array(np.unravel_index(ids,item.values.shape)).T}=={(4,y,x) for y in range(5,8) for x in range(4,9)}


def test_different_mask_spacing_selection_footprint_and_bounds():
    item=mask(np.diag([2.,3.,1.,1.]));plane=PlaneFootprint((0,0,4),(0,.5,0),(.5,0,0),(40,40))
    selection=np.zeros(plane.shape,bool);selection[11:14,15:18]=True
    ids=plane.indices(item,selection)
    expected=set()
    for z,y,x in np.ndindex(item.values.shape):
        if z==4 and min((x+.5)*2,17.5*.5)>max((x-.5)*2,14.5*.5) and min((y+.5)*3,13.5*.5)>max((y-.5)*3,10.5*.5):expected.add((z,y,x))
    assert {tuple(p) for p in np.array(np.unravel_index(ids,item.values.shape)).T}==expected
    event=Event();event.set()
    with pytest.raises(ValueError,match='cancel'):plane.indices(item,selection,cancel_event=event)
    with pytest.raises(ValueError):plane.indices(item,selection,capsule=((np.nan,0,0),(1,1,1),1.))
    far=replace(plane,origin=(10000,10000,10000))
    assert not len(far.indices(item,selection))


def test_brush_footprint_is_independent_of_display_sampling_density():
    item=mask();a=np.sqrt(.5)
    results=[]
    for step in (1.,.5,.25):
        plane=PlaneFootprint((0,0,.23),(0,a*step,a*step),(step,0,0),(int(12/step)+1,)*2)
        results.append(set(plane.indices(item,np.ones(plane.shape,bool),capsule=((3.2,4.1,4.33),(4.2,4.6,4.83),1.3))))
    assert results[0]==results[1]==results[2]


def test_plane_on_shared_native_face_has_deterministic_single_layer_tie():
    item=mask();plane=PlaneFootprint((0,0,4.5),(0,1,0),(1,0,0),(9,9))
    ids=plane.indices(item,np.ones(plane.shape,bool),capsule=((4,4,4.5),(4,4,4.5),1.))
    assert set(np.unravel_index(ids,item.values.shape)[0])=={5}


def test_small_brush_does_not_scan_or_materialize_a_clinical_sized_volume():
    from types import SimpleNamespace
    class ShapeOnly:
        shape=(10000,10000,10000)
        def __array__(self,*args,**kwargs):raise AssertionError('Do not materialize a volume for a local footprint')
    item=SimpleNamespace(values=ShapeOnly(),affine=np.eye(4))
    plane=PlaneFootprint((4996,4996,5000),(0,1,0),(1,0,0),(9,9))
    ids=plane.indices(item,np.ones(plane.shape,bool),capsule=((5000,5000,5000),(5001,5001,5000),1.))
    assert 0<len(ids)<50


def test_format43_migrates_native_keys_and_rejects_disguised_physical_metadata():
    from piriview.project.migrations import migrate_project_dict
    legacy={'project_format_version':43,'masks':[{'labels':[{'key_contours':[{'axis':0,'index':2}]}]}]}
    result=migrate_project_dict(legacy)
    assert result['project_format_version']==46
    assert result['masks'][0]['labels'][0]['key_contours'][0]['plane'] is None
    assert 'plane' not in legacy['masks'][0]['labels'][0]['key_contours'][0]
    legacy['masks'][0]['labels'][0]['key_contours'][0]['plane']={'origin':[0,0,0]}
    with pytest.raises(ValueError,match='44'):migrate_project_dict(legacy)
