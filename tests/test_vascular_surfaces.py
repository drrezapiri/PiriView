"""Analytical physical oracles for developed and frontmost-surface CPR."""
from dataclasses import replace
import json
import numpy as np
import pytest
from piriview.vascular.cpr import parameterize_path,straightened_reslice
from piriview.vascular.surfaces import stretched_reslice,projected_reslice,viewing_axes
from piriview.vascular.views import VesselView,OrthogonalView
from piriview.vascular.models import VascularAnnotations,PathSource,VesselPath
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from piriview.imaging.geometry import VolumeGeometry,FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from test_vascular_cpr import analytical as analytical,field


@pytest.fixture
def bent(analytical):
    data,path=analytical;g=data.mpr_geometry
    return data,replace(path,points=tuple(g.patient_point(*p) for p in ((3,8,7),(6,12,10),(9,7,13),(12,9,9))))


@pytest.mark.parametrize('angle',[0.,21.,90.,181.])
@pytest.mark.parametrize('mode',['stretched','projected'])
def test_oblique_anisotropic_source_intensities_and_immutable_physical_maps(bent,angle,mode):
    data,path=bent;geometry=parameterize_path(path,.6);before=data.volume.copy()
    method=stretched_reslice if mode=='stretched' else projected_reslice
    result=method(geometry,data,3.,.45,angle)
    good=np.isfinite(result.values)
    assert good.any() and max(result.values.shape)<=768
    np.testing.assert_allclose(result.values[good],field(result.points_lps[good]),atol=3e-5,rtol=1e-6)
    np.testing.assert_array_equal(data.volume,before)
    assert not result.points_lps.flags.writeable and not result.mapping.rows.flags.writeable
    if mode=='projected':
        projected=(result.points_lps[good]-geometry.curve[0])@viewing_axes(geometry,angle).T
        yy,xx=np.meshgrid(result.row_mm,result.column_mm,indexing='ij')
        np.testing.assert_allclose(projected[:,0],xx[good],atol=1e-9)
        np.testing.assert_allclose(projected[:,1],yy[good],atol=1e-9)
        np.testing.assert_allclose(projected[:,2],result.mapping.depth[good],atol=1e-9)


def test_stretched_development_preserves_metric_and_differs_from_straightened(bent):
    data,path=bent;g=parameterize_path(path,.4);r=stretched_reslice(g,data,4.,.5,17)
    u=r.mapping.axes[0];x=(g.curve-g.curve[0])@u;q=r.mapping.unfolded_q
    # The developed centerline has exactly the original polyline segment lengths.
    np.testing.assert_allclose(np.hypot(np.diff(x),np.diff(q)),np.diff(g.curve_arc_mm),atol=1e-10)
    assert np.ptp(x)>1 and q[-1]<g.length_mm
    for s in (0.,3.7,g.length_mm*.8,g.length_mm):
        pixel=r.mapping.pixel(s)
        assert r.mapping.arc_at(pixel)==pytest.approx(s,abs=.05)
    normal=straightened_reslice(g,data,4.,.5,17)
    assert r.values.shape!=normal.values.shape or not np.allclose(r.points_lps,normal.points_lps,equal_nan=True)
    assert r.mapping.arc_at((-10,0),True)==0
    assert r.mapping.arc_at((100000,0),True)==g.length_mm


def test_rotated_projection_is_deterministic_and_changes_source_surface(bent):
    data,path=bent;g=parameterize_path(path,.8)
    a=projected_reslice(g,data,3.,.5,0);again=projected_reslice(g,data,3.,.5,360)
    b=projected_reslice(g,data,3.,.5,80)
    np.testing.assert_array_equal(a.values,again.values)
    np.testing.assert_array_equal(a.points_lps,again.points_lps)
    assert a.values.shape!=b.values.shape or not np.allclose(a.points_lps,b.points_lps,equal_nan=True)


def overlap_scene():
    # Viewing frame for the initial +Z segment: U=+X,V=+Z,D=-Y.
    g=VolumeGeometry((-15.,-15.,-5.),(0.,0.,1.),(0.,1.,0.),(1.,0.,0.),'f')
    z,y,x=np.indices((45,31,31));points=np.asarray(g.origin)+np.stack((x,y,z),axis=-1)
    col=(1.,0.,0.);row=(0.,1.,0.)
    frames=tuple(FrameGeometry(g.patient_point(i,0,0),(*col,*row),(1.,1.),'f') for i in range(45))
    data=LoadedImageDataset('overlap','CT','Overlapping surfaces',field(points).astype('float32'),frame_geometries=frames)
    path=VesselPath('p','Overlap','case',PathSource.from_dataset(data),
        ((0.,0.,0.),(0.,0.,20.),(7.,-6.,24.),(0.,-6.,20.),(0.,-6.,0.)))
    return data,path


def test_projected_depth_selects_frontmost_surface_not_brightest_and_hides_back_marker():
    data,path=overlap_scene();g=parameterize_path(path,.5);r=projected_reslice(g,data,4.,.25,0)
    row=int(np.argmin(np.abs(r.row_mm-10)));col=int(np.argmin(np.abs(r.column_mm)))
    point=r.points_lps[row,col]
    assert point[1]==pytest.approx(-6,abs=.02) # D=-Y: the negative-Y segment is in front.
    assert r.values[row,col]==pytest.approx(field(point),abs=1e-5)
    assert r.mapping.pixel(10.) is None # The initial section is occluded.
    front_s=g.length_mm-10.
    assert r.mapping.pixel(front_s) is not None
    assert r.mapping.arc_at((row,col))>g.length_mm-20
    assert r.mapping.arc_at((-1,col)) is None
    assert r.mapping.arc_at((row,-1)) is None
    # Making the hidden section brighter must not change geometric depth selection.
    bright=data.volume.copy();bright[:,15,:]+=10000
    brighter=replace(data,volume=bright)
    again=projected_reslice(g,brighter,4.,.25,0)
    np.testing.assert_allclose(again.points_lps,r.points_lps,equal_nan=True)


def test_stretched_degenerate_rulings_fail_explicitly(analytical):
    data,path=analytical
    # Start frame U=X; the next segment runs along X and collapses developed q.
    p=path.points[0];path=replace(path,points=(p,(p[0],p[1],p[2]+5),(p[0]+2,p[1],p[2]+5)))
    with pytest.raises(ValueError,match='parallel'):
        stretched_reslice(parameterize_path(path,.5),data,3.,.5,0)


def test_original_smooth_sharp_paths_and_outside_behavior(bent):
    data,path=bent
    engine=Reconstructor()
    results=[]
    for smooth in (False,True):
        path=replace(path,smooth=smooth,smoothing_method='centripetal-catmull-rom-v1')
        for mode in ('stretched','projected'):
            view=VesselView(0,mode,path.path_id,path.source.image_id,fov_mm=100.)
            r=engine.calculate(ReconstructionRequest(path.case_id,view,path,data))
            assert max(r.reslice.values.shape)<=768 and np.isfinite(r.reslice.values).any()
            results.append(r)
    assert results[0].length_mm!=results[2].length_mm
    assert any(np.isnan(r.reslice.values).any() for r in results)


def test_mode_angles_and_custom_rgb_roundtrip_and_validation(analytical):
    _,path=analytical
    view=VesselView(0,'straightened',path.path_id,path.source.image_id,rotation_deg=12.5)
    view=replace(view.with_mode('stretched'),rotation_deg=47.25)
    view=replace(view.with_mode('projected'),rotation_deg=98.75)
    assert view.with_mode('straightened').rotation_deg==12.5
    assert view.with_mode('stretched').rotation_deg==47.25
    ortho=OrthogonalView('id','Custom',path.path_id,path.source.image_id,marker_color='#1A2b3C')
    collection=VascularAnnotations(path.case_id,(path,),views=(view,),orthogonals=(ortho,))
    decoded=VascularAnnotations.from_dict(json.loads(json.dumps(collection.to_dict())))
    assert decoded==collection and decoded.orthogonals[0].marker_color=='#1a2b3c'
    for color in ('red','#abcd','#001122ff','#gg0011','',None):
        with pytest.raises(ValueError):replace(ortho,marker_color=color)
    for angles in ((1,2),(1,float('nan'),3),('x',0,0)):
        with pytest.raises(ValueError):replace(view,mode_angles=angles)


def test_invalid_front_samples_fall_back_to_finite_back_surface():
    data,path=overlap_scene();g=parameterize_path(path,.5)
    missing=data.volume.copy();missing[:,7:12,:]=np.nan
    result=projected_reslice(g,replace(data,volume=missing),4.,.25,0)
    row=int(np.argmin(np.abs(result.row_mm-10)));col=int(np.argmin(np.abs(result.column_mm)))
    assert result.points_lps[row,col,1]==pytest.approx(0,abs=.01)
    assert np.isfinite(result.values[row,col])


def test_equal_depth_nonadjacent_overlap_is_not_invertible():
    data,path=overlap_scene()
    path=replace(path,points=((0.,0.,0.),(0.,0.,20.),(7.,0.,24.),(0.,0.,20.),(0.,0.,0.)))
    result=projected_reslice(parameterize_path(path,.5),data,4.,.25,0)
    row=int(np.argmin(np.abs(result.row_mm-10)));col=int(np.argmin(np.abs(result.column_mm)))
    assert result.mapping.ambiguous[row,col]
    assert result.mapping.arc_at((row,col)) is None
    assert result.mapping.pixel(10.) is None


@pytest.mark.parametrize('mode',['stretched','projected'])
@pytest.mark.parametrize('width,pixel,angle',[(0,.5,0),(2,0,0),(2,.5,float('nan'))])
def test_invalid_surface_parameters_fail_safely(analytical,mode,width,pixel,angle):
    data,path=analytical;method=stretched_reslice if mode=='stretched' else projected_reslice
    with pytest.raises(ValueError):method(parameterize_path(path),data,width,pixel,angle)


def test_projection_half_turn_reverses_geometric_depth_order():
    data,path=overlap_scene();g=parameterize_path(path,.5)
    result=projected_reslice(g,data,4.,.25,180)
    row=int(np.argmin(np.abs(result.row_mm-10)));col=int(np.argmin(np.abs(result.column_mm)))
    assert result.points_lps[row,col,1]==pytest.approx(0,abs=.02)
    assert result.mapping.pixel(10.) is not None
    assert result.mapping.pixel(g.length_mm-10.) is None


def test_malformed_optional_mode_and_rgb_records_do_not_lose_valid_paths(analytical):
    _,path=analytical
    view=VesselView(0,'projected',path.path_id,path.source.image_id)
    ortho=OrthogonalView('id','Safe',path.path_id,path.source.image_id)
    payload=json.loads(json.dumps(VascularAnnotations(path.case_id,(path,),views=(view,),orthogonals=(ortho,)).to_dict()))
    payload['views'][0]['mode_angles']=[0,'broken',0]
    payload['orthogonals'][0]['marker_color']='#not-a-color'
    restored=VascularAnnotations.from_dict(payload)
    assert restored.paths==(path,) and not restored.views and not restored.orthogonals
