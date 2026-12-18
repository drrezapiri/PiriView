"""Independent finite-cell phantoms; not clinical validation."""
from dataclasses import replace
from math import pi, sqrt
from threading import Event
import numpy as np
import pytest
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.imaging.transforms import RigidTransform
from piriview.vascular.models import PathSource, VesselPath, SegmentationOrigin, VascularAnnotations
from piriview.vascular.segmentation_geometry import MaskBinding, intersect, calculate_profile
from piriview.vascular.segmentation_tracking import track_segmentation
from piriview.vascular.tracking import TrackingRequest
from piriview.vascular.tracking_session import TrackingSession
from piriview.vascular.service import VascularService


def phantom(values=None, affine=None, transform=None):
    if values is None:
        z,y,x=np.indices((30,25,25)); values=((x-12)**2+(y-12)**2 <= 16).astype(np.uint8)
    affine=np.eye(4) if affine is None else affine
    mask=LabelMap('seg:phantom','','Vessel',values,affine,'ct',(SegmentLabel(1,'Lumen',(200,100,20)),),'reviewed')
    transform=transform or RigidTransform()
    binding=MaskBinding(('case','data-1'),mask,1,mask.labels[0].label_id,transform)
    a=binding.affine
    source=PathSource('ct',values.shape,tuple(a[:3,3]),tuple(a[:3,2]),tuple(a[:3,1]),tuple(a[:3,0]))
    def world(p): return tuple(map(float,np.array(p)@a[:3,:3].T+a[:3,3]))
    cx,cy=min(12,values.shape[2]//2),min(12,values.shape[1]//2)
    path=VesselPath('path','Tube','case',source,(world((cx,cy,min(3,values.shape[0]-2))),world((cx,cy,min(26,values.shape[0]-1)))))
    return binding,path,world


def profile(binding,path): return calculate_profile(binding,(path,('test',)),Event())


def test_exact_axial_area_perimeter_and_diameter():
    b,p,w=phantom(); s=intersect(b,w((12,12,10)),(0,1,0),(1,0,0),((-10,-10),(10,10)))
    region=s.choose((0,0)); pixels=b.mask.values[10]==1
    expected=pixels.sum()
    perimeter=np.count_nonzero(np.diff(np.pad(pixels,1).astype(int),axis=0))+np.count_nonzero(np.diff(np.pad(pixels,1).astype(int),axis=1))
    assert region.area==pytest.approx(expected,abs=1e-8)
    assert region.length==pytest.approx(perimeter,abs=1e-8)
    result=profile(b,p)
    assert np.allclose(result.area_mm2,expected,atol=1e-8)
    assert np.allclose(result.diameter_mm,2*sqrt(expected/pi),atol=1e-8)
    assert result.distance_mm[0]==0 and result.distance_mm[-1]==23
    assert np.max(np.diff(result.distance_mm))<=1.001
    assert abs(result.diameter_mm[0]-8)<.5 # Raster circle: no invented subvoxel precision.


@pytest.mark.parametrize('shape', ['ellipse','hole','neighbor','bifurcation','stenosis','taper'])
def test_profile_topology_and_local_extrema(shape):
    z,y,x=np.indices((30,35,35)); center=17
    radius=5-.1*z if shape=='taper' else np.where((z>=12)&(z<=14),1.,4.) if shape=='stenosis' else 4.
    mask=((x-center)**2+(y-center)**2<=radius**2)
    if shape=='ellipse': mask=((x-center)/6)**2+((y-center)/3)**2<=1
    if shape=='hole':mask &= ~((x==19)&(y==17))
    if shape=='neighbor':mask |= ((x-29)**2+(y-17)**2<=4)
    if shape=='bifurcation':mask |= (abs(y-17)<=1)&(x>=17)&(x<=25)&(z>=10)&(z<=16)
    b,p,w=phantom(mask.astype(np.uint8))
    p=replace(p,points=(w((17,17,3)),w((17,17,26))))
    out=profile(b,p)
    # Four-connected independent raster oracle at each axial native station.
    from scipy.ndimage import label
    expected=[]
    for s in out.distance_mm:
        k=round(3+s);labels,_=label(mask[k]);component=labels[17,17]
        expected.append(np.count_nonzero(labels==component) if component else np.nan)
    np.testing.assert_allclose(out.area_mm2,expected,atol=1e-7,equal_nan=True)
    if shape=='stenosis': assert min(out.diameter_mm)<3 and max(out.diameter_mm)>7
    if shape=='hole': assert out.area_mm2[0]==48


@pytest.mark.parametrize('angle',[0,27,90])
def test_anisotropic_oblique_grid_and_approved_rigid_mapping(angle):
    a=np.diag((.7,1.3,2.,1.));t=RigidTransform.from_controls((30,-10,7),(13,angle,18))
    b,p,w=phantom(affine=a,transform=t)
    out=profile(b,p);expected=np.count_nonzero(b.mask.values[10])* .7*1.3
    np.testing.assert_allclose(out.area_mm2,expected,atol=2e-6)
    assert out.distance_mm[-1]==pytest.approx(46)


def test_oblique_plane_exact_single_cube_intersection():
    values=np.zeros((5,5,5),np.uint8);values[2,2,2]=1
    b,_,w=phantom(values)
    row=np.array((1,-1,0))/sqrt(2);col=np.cross(np.array((1,1,1))/sqrt(3),row)
    s=intersect(b,(2,2,2),row,col,((-3,-3),(3,3)))
    assert s.choose((0,0)).area==pytest.approx(3*sqrt(3)/4,abs=1e-7)


def test_clipped_fov_and_native_coverage_fail_without_artificial_closure():
    b,p,w=phantom()
    s=intersect(b,w((12,12,10)),(0,1,0),(1,0,0),((-2,-2),(2,2)))
    with pytest.raises(ValueError,match='incomplete'):s.choose((0,0))
    full=np.ones((30,25,25),np.uint8);b,p,w=phantom(full)
    out=profile(b,p)
    assert np.isnan(out.area_mm2).all() and all('incomplete' in reason for reason in out.reasons)


def test_disconnected_components_require_explicit_selection():
    z,y,x=np.indices((30,25,25));values=(((x-7)**2+(y-12)**2<=4)|((x-18)**2+(y-12)**2<=1)).astype(np.uint8)
    b,p,w=phantom(values)
    s=intersect(b,(12,12,10),(0,1,0),(1,0,0),((-12,-12),(12,12)))
    assert len(s.regions)==2
    with pytest.raises(ValueError,match='Multiple'):s.choose()
    assert s.choose((0,6)).area==5


def test_outside_path_is_invalid_gap_not_nearest_neighbor():
    b,p,w=phantom();p=replace(p,points=(w((20,12,3)),w((20,12,26))))
    out=profile(b,p);assert np.isnan(out.diameter_mm).all()
    assert not np.any(np.array(out.diameter_mm)==0)


@pytest.mark.parametrize('kind',['straight','curved','tortuous','narrow','stenosis','bifurcation','long'])
def test_segmentation_tracking_entire_represented_curve(kind):
    depth=180 if kind=='long' else 35
    z,y,x=np.indices((depth,25,25))
    centers=12+ (4*np.sin(z/7) if kind in ('curved','tortuous') else 0)
    radius=.6 if kind=='narrow' else np.where((z>=15)&(z<=17),.6,3.) if kind=='stenosis' else 3.
    values=( (x-centers)**2+(y-12)**2 <= radius**2)
    if kind=='bifurcation':values |= ((x-(12+np.maximum(z-12,0)/2))**2+(y-12)**2<=4)
    b,p,w=phantom(values.astype(np.uint8))
    anchors=(w((float(centers[3,0,0]) if np.ndim(centers) else 12,12,3)),w((float(centers[-4,0,0]) if np.ndim(centers) else 12,12,depth-4)))
    r=track_segmentation(b,TrackingRequest(p.source,anchors),Event())
    accepted=replace(p,points=r.points,smooth=True,smooth_support=r.support)
    assert b.curve_inside(accepted.curve)
    np.testing.assert_allclose(accepted.curve,r.curve,atol=1e-8)
    assert r.points[0]==anchors[0] and r.points[-1]==anchors[-1]
    if kind=='straight':assert np.max(abs(np.array(r.curve)[:,0]-12))<.01


@pytest.mark.parametrize('kind',['gap','disconnected','corner','outside'])
def test_segmentation_tracking_never_bridges_invalid_corridors(kind):
    values=np.zeros((30,25,25),np.uint8)
    values[3:27,12,12]=1
    if kind=='gap':values[15,12,12]=0
    if kind=='disconnected': values[15:27,12,12]=0;values[15:27,12,13]=1;values[14,12,13]=0
    if kind=='corner':values[15:27,12,12]=0;values[15:27,13,13]=1
    b,p,w=phantom(values)
    end=(13,13,26) if kind=='corner' else (13,12,26) if kind=='disconnected' else (12,12,26)
    start=(5,5,3) if kind=='outside' else (12,12,3)
    with pytest.raises(ValueError,match='outside|inside|component|gap|route'):
        track_segmentation(b,TrackingRequest(p.source,(w(start),w(end))),Event())


def test_ordered_guidance_and_cancellation():
    b,p,w=phantom();anchors=(w((12,12,3)),w((14,12,10)),w((11,12,18)),w((12,12,26)))
    r=track_segmentation(b,TrackingRequest(p.source,anchors),Event())
    indices=[r.curve.index(a) for a in anchors];assert indices==sorted(indices)
    e=Event();e.set()
    with pytest.raises(ValueError,match='cancel'):track_segmentation(b,TrackingRequest(p.source,anchors),e)


def test_containment_checks_between_controls_and_corner_contact():
    values=np.zeros((30,25,25),np.uint8);values[10,12,5:20]=1;values[10:20,12,19]=1
    b,p,w=phantom(values)
    assert b.inside([w((5,12,10)),w((19,12,19))]).all()
    assert not b.curve_inside((w((5,12,10)),w((19,12,19))))
    values=np.zeros((30,25,25),np.uint8);values[10,12,12]=values[11,13,13]=1
    b,p,w=phantom(values)
    assert not b.segment_inside(w((12,12,10)),w((13,13,11)))


def test_accepted_provenance_manual_edit_history_and_roundtrip():
    b,p,w=phantom();service=VascularService();service.restore(VascularAnnotations(case_id='case'))
    session=TrackingSession('case',p.source);session.set_point('start',p.points[0]);session.set_point('end',p.points[-1])
    session.segmentation_origin=SegmentationOrigin(b.mask.segmentation_id,1,b.label_id)
    result=track_segmentation(b,session.request(),Event());assert session.receive(session.revision,result)
    accepted=session.accept(service)
    assert accepted.method=='segmentation-guided-v1' and accepted.segmentation_origin==session.segmentation_origin
    service.move(0,w((20,12,3)));edited=service.get()
    assert not b.curve_inside(edited.curve) and edited.segmentation_origin==accepted.segmentation_origin
    restored=VascularAnnotations.from_dict(service.annotations.to_dict());assert restored==service.annotations
    service.undo();assert b.curve_inside(service.get(accepted.path_id).curve)
    service.redo();assert not b.curve_inside(service.get(accepted.path_id).curve)


def test_curved_tube_profile_uses_captured_representation_and_local_tangent():
    from piriview.vascular.smooth_support import SmoothSupport
    z,y,x=np.indices((46,36,36));grid=np.stack((x,y,z),axis=-1)
    t=np.linspace(5,40,90);curve=np.column_stack((17+4*np.sin(t/9),np.full_like(t,17),t))
    mask=np.zeros(z.shape,bool)
    for center in curve:mask |= np.sum((grid-center)**2,axis=-1)<=3**2
    b,p,w=phantom(mask.astype(np.uint8));arc=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(curve,axis=0),axis=1))]
    support=SmoothSupport(tuple(map(tuple,curve[[0,45,89]])),tuple(map(float,arc[[0,45,89]])),tuple(map(tuple,curve)),tuple(map(float,arc)))
    p=replace(p,points=support.anchors,smooth=True,smooth_support=support)
    out=profile(b,p);assert not any(out.reasons)
    assert out.distance_mm[-1]==pytest.approx(arc[-1])
    assert np.all(abs(np.array(out.diameter_mm)-6)<1.1)
    assert len(out.distance_mm)>np.linalg.norm(curve[-1]-curve[0])


def test_long_profile_large_native_grid_has_bounded_local_work_and_no_mask_copy():
    values=np.zeros((260,128,128),np.uint8)
    y,x=np.indices((128,128));values[1:-1]=((x-64)**2+(y-64)**2<=16)
    b,p,w=phantom(values);p=replace(p,points=(w((64,64,3)),w((64,64,256))))
    original=b.mask.values
    out=profile(b,p)
    assert b.mask.values is original and len(out.distance_mm)==254
    assert np.allclose(out.area_mm2,49,atol=1e-8)
    assert out.seconds<60


def test_roi_conversion_rejects_region_beyond_displayed_ct_coverage():
    from types import SimpleNamespace
    from piriview.vascular.segmentation_geometry import contour_roi
    from piriview.core.provenance import LEGACY_ATTRIBUTION
    b,p,w=phantom()
    section=intersect(b,w((12,12,10)),(0,1,0),(1,0,0),((-8,-8),(8,8)))
    smaller=replace(p.source,shape=(30,14,25))
    with pytest.raises(ValueError,match='source CT coverage'):
        contour_roi(section,(0,0),SimpleNamespace(),smaller,LEGACY_ATTRIBUTION)
