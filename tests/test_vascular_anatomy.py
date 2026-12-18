"""CT-like tubes and independent 3-D ray/triangle oracles for Projected CPR."""
import hashlib
import time
import numpy as np
import pytest
from scipy.spatial import cKDTree
from scipy.ndimage import map_coordinates
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.geometry import FrameGeometry
from piriview.vascular.models import PathSource,VesselPath
from piriview.vascular.cpr import parameterize_path
from piriview.vascular.surfaces import projected_reslice


def phantom(kind):
    t=np.linspace(0,1,129)
    if kind=='straight':curve=np.column_stack((0*t,0*t,400*t))
    elif kind in ('curved','aortic'):
        radius,turn=(65.,1.2) if kind=='curved' else (150.,3.)
        curve=np.column_stack((0*t,radius*(1-np.cos(turn*t)),radius*np.sin(turn*t)))
    else:curve=np.column_stack((30*np.sin(4*np.pi*t),20*np.sin(2*np.pi*t),350*t))
    angle=np.deg2rad(17);rotation=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1.]])
    spacing=np.array([1.2,1.7,2.]) # voxel x,y,z, deliberately anisotropic
    local=curve@rotation;low=local.min(axis=0)-90;high=local.max(axis=0)+90
    size=np.ceil((high-low)/spacing).astype(int)+1;origin=low@rotation.T
    shape=tuple(size[::-1]);volume=np.empty(shape,np.float32);segmentation=np.empty(shape,np.uint8)
    # Dense independent physical polyline samples, not CPR geometry/frames.
    dense=np.column_stack([np.interp(np.linspace(0,128,4097),np.arange(129),curve[:,i]) for i in range(3)])
    tree=cKDTree(dense);yy,xx=np.indices(shape[1:])
    for z in range(shape[0]):
        voxel=np.stack((xx*spacing[0],yy*spacing[1],np.full_like(xx,z*spacing[2],dtype=float)),axis=-1)
        points=origin+voxel@rotation.T
        x,y,pz=points.transpose(2,0,1)
        if kind=='straight':dist=np.sqrt(x*x+y*y+(pz-np.clip(pz,0,400))**2)
        elif kind in ('curved','aortic'):
            phi=np.mod(np.arctan2(pz,radius-y),2*np.pi)
            circle=x*x+(np.hypot(y-radius,pz)-radius)**2
            endpoint=np.minimum(x*x+y*y+pz*pz,x*x+(y-curve[-1,1])**2+(pz-curve[-1,2])**2)
            dist=np.sqrt(np.where(phi<=turn,circle,endpoint))
        else:dist=tree.query(points.reshape(-1,3))[0].reshape(xx.shape)
        volume[z]=25+.03*pz+12*np.sin(x/40)+400*np.exp(-((x-40)**2+(y-30)**2)/400)+330*np.exp(-(dist/4)**4)
        segmentation[z]=dist<4
    frames=tuple(FrameGeometry(tuple(origin+rotation[:,2]*z*spacing[2]),tuple(np.r_[rotation[:,0],rotation[:,1]]),tuple(spacing[1::-1]),'tube') for z in range(shape[0]))
    data=LoadedImageDataset('tube','CT','Known tubular anatomy',volume,frame_geometries=frames)
    path=VesselPath('tube','Synthetic '+kind,'case',PathSource.from_dataset(data),tuple(map(tuple,curve)))
    return data,path,segmentation


@pytest.fixture(scope='module',params=['straight','curved','tortuous','aortic'])
def anatomy(request):
    return phantom(request.param)


def mesh(g,fov,angle):
    # Independently assemble 3-D triangles; no 2-D rasterizer or barycentric map.
    arcs=np.unique(np.r_[g.arc_mm,g.curve_arc_mm]);frames=[g.at(s) for s in arcs]
    radians=np.deg2rad(angle);vertices=np.array([c+np.array([-fov/2,0,fov/2])[:,None]*(np.cos(radians)*n+np.sin(radians)*b) for c,t,n,b in frames])
    triangles=[];arc_triangles=[]
    for i in range(len(arcs)-1):
        for j in range(2):
            for indices in (((i,j),(i+1,j),(i+1,j+1)),((i,j),(i+1,j+1),(i,j+1))):
                triangles.append([vertices[a,b] for a,b in indices]);arc_triangles.append([arcs[a] for a,b in indices])
    return np.array(triangles),np.array(arc_triangles),vertices


def ray_hits(triangles,origin,direction):
    """Möller–Trumbore in physical 3-D, independent of scanline half-planes."""
    a=triangles[:,0];e1=triangles[:,1]-a;e2=triangles[:,2]-a
    h=np.cross(direction,e2);det=np.einsum('ij,ij->i',e1,h)
    valid=np.abs(det)>1e-10;inverse=np.divide(1.,det,out=np.zeros_like(det),where=valid)
    delta=origin-a;u=inverse*np.einsum('ij,ij->i',delta,h)
    q=np.cross(delta,e1);v=inverse*(q@direction);distance=inverse*np.einsum('ij,ij->i',e2,q)
    valid&=(u>=-1e-8)&(v>=-1e-8)&(u+v<=1+1e-8)&(distance>=0)
    return np.flatnonzero(valid),distance,u,v


@pytest.mark.parametrize('fov',[40.,60.,100.,160.])
@pytest.mark.parametrize('angle',[0.,73.,321.])
def test_tubular_anatomy_physical_maps_depth_boundaries_and_intensities(anatomy,fov,angle,record_property):
    data,path,segmentation=anatomy;volume=data.volume
    before=hashlib.sha256(volume).digest(),hashlib.sha256(segmentation).digest()
    g=parameterize_path(path,max(.8,g_length(path)/450))
    start=time.perf_counter();result=projected_reslice(g,data,fov,1.2,angle)
    elapsed=time.perf_counter()-start;record_property('seconds',elapsed)
    assert elapsed<20
    triangles,arcs,vertices=mesh(g,fov,angle);axes=result.mapping.axes
    tangent=np.subtract(path.points[1],path.points[0]);tangent/=np.linalg.norm(tangent)
    normal=np.array([1.,0,0]);normal-=normal@tangent*tangent;normal/=np.linalg.norm(normal)
    binormal=np.cross(tangent,normal);u=normal*np.cos(np.deg2rad(angle))+binormal*np.sin(np.deg2rad(angle))
    np.testing.assert_allclose(axes,np.array([u,tangent,np.cross(u,tangent)]),atol=1e-12)
    projected=(vertices-g.curve[0])@axes.T
    assert result.row_mm[0]==pytest.approx(projected[...,1].min())
    assert result.row_mm[-1]==pytest.approx(projected[...,1].max())
    assert result.column_mm[0]==pytest.approx(projected[...,0].min())
    assert result.column_mm[-1]==pytest.approx(projected[...,0].max())
    # Cast front-to-back physical rays at both covered pixels and valid black boundaries.
    for i in np.linspace(0,len(result.row_mm)-1,9,dtype=int):
        for j in np.linspace(0,len(result.column_mm)-1,7,dtype=int):
            origin=g.curve[0]+result.column_mm[j]*axes[0]+result.row_mm[i]*axes[1]+2000*axes[2]
            hits,d,u,v=ray_hits(triangles,origin,-axes[2])
            if not len(hits):
                assert not np.isfinite(result.values[i,j]);continue
            winner=hits[np.argmin(d[hits])];expected=origin-d[winner]*axes[2]
            assert np.isfinite(result.values[i,j])
            np.testing.assert_allclose(result.points_lps[i,j],expected,atol=2e-6)
            assert result.mapping.depth[i,j]==pytest.approx((expected-g.curve[0])@axes[2],abs=2e-6)
            expected_arc=(1-u[winner]-v[winner])*arcs[winner,0]+u[winner]*arcs[winner,1]+v[winner]*arcs[winner,2]
            assert result.mapping.arc_map[i,j]==pytest.approx(expected_arc,abs=2e-6)
    good=np.isfinite(result.values)
    if angle==0 and 'tortuous' not in path.name:
        # A planar arc ruled along X projects to a completely covered rectangle.
        # Its reversal in longitudinal projection may overlap, but cannot open holes.
        assert good.all()
    points=result.points_lps[good]
    geometry=data.mpr_geometry
    basis=np.array([geometry.slice_step,geometry.row_step,geometry.column_step]).T
    voxels=(points-geometry.origin)@np.linalg.inv(basis).T
    expected=map_coordinates(volume,voxels.T,order=1,mode='constant',cval=np.nan,prefilter=False)
    np.testing.assert_allclose(result.values[good],expected,atol=1e-4,rtol=1e-5)
    assert data.volume is volume
    assert (hashlib.sha256(volume).digest(),hashlib.sha256(segmentation).digest())==before
    if 'straight' in path.name:
        # All projected rows meet the bright, straight known lumen at x≈0.
        center=np.argmin(np.abs(result.column_mm));assert np.nanmedian(result.values[:,center])>250
        assert result.mapping.pixel(g.length_mm/2) is not None


def g_length(path):
    return np.linalg.norm(np.diff(path.points,axis=0),axis=1).sum()
