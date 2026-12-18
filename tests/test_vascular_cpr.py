"""Headless physical CPR geometry/sampling on analytical anisotropic source fields."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.imaging.geometry import VolumeGeometry, PlaneGeometry, FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.resampling import sample_points, sample_plane
from piriview.imaging.transforms import RigidTransform
from piriview.vascular.models import PathSource, VesselPath
from piriview.vascular.interpolation import INTERPOLATING_METHOD
from piriview.vascular.cpr import (arc_length_mm, parameterize_path, straightened_reslice,
                                  orthogonal_reslice)


@pytest.fixture
def analytical():
    angle=np.deg2rad(29)
    g=VolumeGeometry((12.,-23.,31.),(0.,0.,2.5),(-1.7*np.sin(angle),1.7*np.cos(angle),0.),
                     (.6*np.cos(angle),.6*np.sin(angle),0.),'frame')
    shape=(18,20,24)
    z,y,x=np.indices(shape)
    points=np.asarray(g.origin)+z[...,None]*g.slice_step+y[...,None]*g.row_step+x[...,None]*g.column_step
    volume=field(points).astype(np.float32)
    col=np.asarray(g.column_step)/.6;row=np.asarray(g.row_step)/1.7
    frames=tuple(FrameGeometry(g.patient_point(i,0,0),tuple(np.r_[col,row]),(1.7,.6),'frame') for i in range(shape[0]))
    dataset=LoadedImageDataset('source','CT','Analytical linear field',volume,frame_geometries=frames)
    src=PathSource.from_dataset(dataset)
    path=VesselPath('path','Synthetic path','case',src,
                    tuple(g.patient_point(*p) for p in ((3,8,10),(7,8,10),(12,8,10))))
    return dataset,path


def field(points):
    return 3*points[...,0]-2*points[...,1]+.5*points[...,2]+11


def test_arc_uniform_intervals_and_exact_arbitrary_position(analytical):
    _,path=analytical
    assert arc_length_mm(path)==pytest.approx(22.5)
    geometry=parameterize_path(path,step_mm=4)
    np.testing.assert_allclose(geometry.arc_mm,[0,4,8,12,16,20,22.5])
    np.testing.assert_allclose(geometry.centers[0],path.points[0])
    np.testing.assert_allclose(geometry.centers[-1],path.points[-1])
    center,t,n,b=geometry.at(8.75)
    np.testing.assert_allclose(center,np.asarray(path.points[0])+(0,0,8.75))
    np.testing.assert_allclose(np.cross(t,n),b)
    assert geometry.path is path and not geometry.centers.flags.writeable


@pytest.mark.parametrize('smooth',[False,True])
def test_frames_are_orthonormal_and_continuous_on_three_dimensional_bends(analytical,smooth):
    dataset,path=analytical;g=dataset.mpr_geometry
    points=tuple(g.patient_point(*p) for p in ((2,8,8),(5,8,9),(8,9,11),(11,11,13),(13,12,14)))
    path=replace(path,points=points,smooth=smooth,smoothing_method=INTERPOLATING_METHOD)
    geometry=parameterize_path(path,.25,initial_reference=(0,0,1))
    frames=np.stack((geometry.tangents,geometry.normals,geometry.binormals),axis=-1)
    np.testing.assert_allclose(np.swapaxes(frames,-1,-2)@frames,np.broadcast_to(np.eye(3),frames.shape),atol=1e-12)
    np.testing.assert_allclose(np.linalg.det(frames),1,atol=1e-12)
    assert np.all(np.sum(geometry.normals[:-1]*geometry.normals[1:],axis=1)>.8)
    for s in (0.,geometry.length_mm*.47,geometry.length_mm):
        _,t,n,b=geometry.at(s)
        np.testing.assert_allclose(np.array([t,n,b])@np.array([t,n,b]).T,np.eye(3),atol=1e-12)


def test_frames_handle_parallel_reference_short_segments_and_exact_reversals(analytical):
    _,path=analytical
    a=np.asarray(path.points[0]);path=replace(path,points=(tuple(a),tuple(a+(0,0,.011)),tuple(a)))
    geometry=parameterize_path(path,.002,initial_reference=(0,0,1))
    assert np.isfinite(geometry.normals).all()
    np.testing.assert_allclose(np.cross(geometry.tangents,geometry.normals),geometry.binormals,atol=1e-12)
    with pytest.raises(ValueError):parameterize_path(path,1,initial_reference=(0,0,0))


def test_arbitrary_sampling_matches_analytical_oblique_anisotropic_field_without_mutation(analytical):
    dataset,_=analytical;g=dataset.mpr_geometry
    voxels=np.array([[0,0,0],[17,19,23],[4.3,7.7,9.2],[9.1,4.6,12.8]])
    locations=np.array([g.patient_point(*p) for p in voxels])
    original=dataset.volume.copy()
    actual=sample_points(dataset.volume,g,locations)
    np.testing.assert_allclose(actual,field(locations),rtol=1e-6,atol=2e-5)
    np.testing.assert_array_equal(dataset.volume,original)
    assert not actual.flags.writeable
    assert np.isnan(sample_points(dataset.volume,g,[g.patient_point(-.01,0,0)]))[0]
    assert np.isnan(sample_points(dataset.volume,g,[g.patient_point(18,0,0)]))[0]
    assert sample_points(dataset.volume,g,g.patient_point(0,0,0))==pytest.approx(dataset.volume[0,0,0])


def test_plane_and_arbitrary_point_samplers_share_identical_values(analytical):
    dataset,_=analytical;g=dataset.mpr_geometry
    plane=PlaneGeometry(g.patient_point(5.5,2.5,3.5),g.row_step,g.column_step)
    y,x=np.indices((4,5))
    locations=np.asarray(plane.origin)+y[...,None]*plane.row_step+x[...,None]*plane.column_step
    direct=sample_points(dataset.volume,g,locations)
    reslice=sample_plane(dataset.volume,g,plane,(4,5),RigidTransform())
    np.testing.assert_array_equal(direct,reslice)


def test_zero_weight_nan_neighbour_and_multilinear_cross_terms():
    g=VolumeGeometry((0,0,0),(0,0,1),(0,1,0),(1,0,0))
    volume=np.arange(27,dtype=float).reshape(3,3,3);volume[1,0,0]=np.nan
    assert sample_points(volume,g,[[0,0,0]])[0]==0
    z,y,x=np.indices((4,4,4),dtype=float)
    volume=x*y+2*z*x+z*y*x
    p=(1.3,1.7,1.2)
    assert sample_points(volume,g,[p])[0]==pytest.approx(p[0]*p[1]+2*p[2]*p[0]+p[2]*p[1]*p[0],rel=1e-6)


def test_tiled_sampling_matches_single_tile_and_does_not_copy_source(analytical):
    dataset,path=analytical
    locations=np.broadcast_to(np.asarray(path.points[0]),(65540,3))
    result=sample_points(dataset.volume,dataset.mpr_geometry,locations)
    np.testing.assert_allclose(result,result[0]);assert not result.flags.writeable
    assert sample_points(dataset.volume,dataset.mpr_geometry,np.empty((0,3))).shape==(0,)


def test_straightened_and_orthogonal_reslices_retain_physical_mapping(analytical):
    dataset,path=analytical
    geometry=parameterize_path(path,2.5,initial_reference=(1,0,0))
    longitudinal=straightened_reslice(geometry,dataset,width_mm=4,pixel_mm=.5)
    np.testing.assert_allclose(longitudinal.values,field(longitudinal.points_lps),rtol=1e-6,atol=2e-5)
    np.testing.assert_allclose(longitudinal.points_lps[:,len(longitudinal.column_mm)//2],geometry.centers)
    np.testing.assert_array_equal(longitudinal.row_mm,geometry.arc_mm)
    cross=orthogonal_reslice(geometry,dataset,7.25,size_mm=(4,6),pixel_mm=(.5,.75))
    np.testing.assert_allclose(cross.values,field(cross.points_lps),rtol=1e-6,atol=2e-5)
    center,t,n,b=geometry.at(7.25)
    np.testing.assert_allclose(cross.points_lps[len(cross.row_mm)//2,len(cross.column_mm)//2],center)
    np.testing.assert_allclose(np.cross(cross.plane.row_step,cross.plane.column_step)/(.5*.75),t,atol=1e-12)
    np.testing.assert_allclose(cross.plane.patient_point(2,3),cross.points_lps[2,3])
    assert cross.path is path and cross.position_mm==7.25
    assert not cross.values.flags.writeable and not cross.points_lps.flags.writeable


def test_arbitrary_position_never_cuts_across_a_polyline_corner(analytical):
    dataset,path=analytical;g=dataset.mpr_geometry
    path=replace(path,points=tuple(g.patient_point(*p) for p in ((3,8,10),(7,8,10),(7,12,10))))
    coarse=parameterize_path(path,100)
    center,t,_,_=coarse.at(12.)
    np.testing.assert_allclose(center,np.asarray(path.points[1])+2*np.asarray(g.row_step)/1.7)
    np.testing.assert_allclose(t,np.asarray(g.row_step)/1.7)
    # A coarse interval must still walk bends when choosing a physical frame.
    fine=parameterize_path(path,.25)
    np.testing.assert_allclose(coarse.at(12.)[2],fine.at(12.)[2],atol=1e-12)


def test_source_compatibility_nan_coverage_and_resource_limits(analytical):
    dataset,path=analytical;geometry=parameterize_path(path)
    wrong=replace(path,source=replace(path.source,image_id='other'))
    with pytest.raises(ValueError,match='original source'):
        straightened_reslice(parameterize_path(wrong),dataset)
    result=orthogonal_reslice(geometry,dataset,0,size_mm=(100,100),pixel_mm=(2,2))
    assert np.isnan(result.values).any() and np.isfinite(result.values).any()
    for step in (0,-1,np.nan,np.inf,True,1e-100):
        with pytest.raises(ValueError):parameterize_path(path,step)
    for s in (-1,geometry.length_mm+.1,np.nan,True):
        with pytest.raises(ValueError):geometry.at(s)
    with pytest.raises(ValueError,match='sample limit'):straightened_reslice(geometry,dataset,1e7,.01)
    with pytest.raises(ValueError,match='sample limit'):orthogonal_reslice(geometry,dataset,0,(1000,1000),(.01,.01))
    with pytest.raises(ValueError):sample_points(dataset.volume,dataset.mpr_geometry,[[np.nan,0,0]])
    with pytest.raises(ValueError):sample_points(dataset.volume,replace(dataset.mpr_geometry,slice_step=(0,0,0)),[[0,0,0]])



def test_transport_orientation_is_independent_of_output_arc_sampling(analytical):
    dataset,path=analytical;g=dataset.mpr_geometry
    path=replace(path,points=tuple(g.patient_point(*p) for p in ((2,8,8),(5,8,9),(8,9,11),(11,11,13))))
    coarse=parameterize_path(path,100)
    fine=parameterize_path(path,.1)
    for s in np.linspace(0,coarse.length_mm,29):
        for first,second in zip(coarse.at(float(s)),fine.at(float(s))):
            np.testing.assert_allclose(first,second,atol=1e-12)
    rotated=parameterize_path(path,1,initial_reference=coarse.binormals[0])
    assert abs(np.dot(rotated.normals[0],coarse.normals[0])) < 1e-12


@pytest.mark.parametrize('smooth',[False,True])
def test_curved_longitudinal_reslice_uses_transported_physical_map(analytical,smooth):
    dataset,path=analytical;g=dataset.mpr_geometry
    path=replace(path,points=tuple(g.patient_point(*p) for p in ((3,8,8),(6,9,10),(9,11,13),(12,12,14))),
                 smooth=smooth,smoothing_method=INTERPOLATING_METHOD)
    geometry=parameterize_path(path,.5)
    result=straightened_reslice(geometry,dataset,2,.25)
    np.testing.assert_allclose(result.values,field(result.points_lps),rtol=1e-6,atol=2e-5)
    for row,s in enumerate(result.row_mm):
        center,t,n,b=geometry.at(float(s))
        np.testing.assert_allclose(result.points_lps[row],center+result.column_mm[:,None]*n,atol=1e-12)


def test_two_point_path_uses_exact_endpoints_and_length(analytical):
    _,path=analytical;path=replace(path,points=(path.points[0],path.points[-1]),smooth=True,
                                  smoothing_method=INTERPOLATING_METHOD)
    geometry=parameterize_path(path,100)
    np.testing.assert_allclose(geometry.centers,path.points)
    assert geometry.length_mm==pytest.approx(22.5)
