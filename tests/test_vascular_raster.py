"""Corrective raster regression: clinical scale, bounded work, reference parity."""
import time
import tracemalloc
import numpy as np
import pytest
from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.vascular.models import PathSource,VesselPath
from piriview.vascular.cpr import parameterize_path,arc_length_mm
import piriview.vascular.surfaces as surfaces
from projected_reference import reference_projected
from test_vascular_surfaces import bent as bent,overlap_scene
from test_vascular_cpr import analytical as analytical,field

def clinical():
    shape=(400,256,256);spacing=(1.5,.8,.8);origin=np.array([-102.,-102.,-40.])
    z=np.arange(shape[0],dtype=np.float32)[:,None,None]*spacing[0]+origin[2]
    y=np.arange(shape[1],dtype=np.float32)[None,:,None]*spacing[1]+origin[1]
    x=np.arange(shape[2],dtype=np.float32)[None,None,:]*spacing[2]+origin[0]
    volume=(3*x-2*y+.5*z+11).astype(np.float32)
    frames=tuple(FrameGeometry(tuple(origin+(0,0,i*spacing[0])),(1.,0.,0.,0.,1.,0.),(.8,.8),'clinical') for i in range(shape[0]))
    data=LoadedImageDataset('clinical','CT','Clinical scale analytical CT',volume,frame_geometries=frames)
    t=np.linspace(0,1,100);p=np.column_stack((30*np.sin(t*4*np.pi),20*np.cos(t*4*np.pi),400*t))
    p*=472/np.linalg.norm(np.diff(p,axis=0),axis=1).sum();p[:,2]+=20
    path=VesselPath('clinical','472 mm curved path','case',PathSource.from_dataset(data),tuple(map(tuple,p)))
    return data,path

@pytest.mark.parametrize('angle',[0,39,90,180,321])
def test_scanline_matches_frozen_box_raster_all_winning_maps(bent,angle):
    for data,path in (bent,overlap_scene()):
        g=parameterize_path(path,.6)
        expected=reference_projected(g,data,4.,.45,angle)
        actual=surfaces.projected_reslice(g,data,4.,.45,angle)
        for name in ('values','points_lps'):
            np.testing.assert_allclose(getattr(actual,name),getattr(expected,name),atol=1e-8,equal_nan=True)
        for name in ('arc_map','depth','ambiguous','owner_low','owner_high'):
            np.testing.assert_allclose(getattr(actual.mapping,name),getattr(expected.mapping,name),atol=1e-8,equal_nan=True)


@pytest.mark.parametrize('angle',[321,0,90,180])
def test_472mm_160mm_clinical_scale_bounded_raster(monkeypatch,angle,record_property):
    data,path=clinical();volume=data.volume
    # Strong ownership check without allocating another CT volume.
    import hashlib
    before=hashlib.sha256(volume).digest()
    g=parameterize_path(path,arc_length_mm(path)/767)
    assert g.length_mm==pytest.approx(472)
    original=surfaces._covered_pixels;work=[0,0,0]
    def covered(xy,rows,columns):
        j0=max(0,int(np.searchsorted(columns,xy[:,0].min()-1e-9))-1)
        j1=min(len(columns),int(np.searchsorted(columns,xy[:,0].max()+1e-9))+1)
        i0=max(0,int(np.searchsorted(rows,xy[:,1].min()-1e-9))-1)
        i1=min(len(rows),int(np.searchsorted(rows,xy[:,1].max()+1e-9))+1)
        work[0]+=(j1-j0)*(i1-i0)
        out=original(xy,rows,columns);work[1]+=len(out[0]);work[2]=max(work[2],len(out[0]))
        return out
    monkeypatch.setattr(surfaces,'_covered_pixels',covered)
    tracemalloc.start();start=time.perf_counter()
    result=surfaces.projected_reslice(g,data,160.,.8,angle)
    seconds=time.perf_counter()-start;_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    print(f'clinical angle={angle}: {seconds:.3f}s peak={peak/1024**2:.2f} MiB box={work[0]} covered={work[1]} triangle_peak={work[2]}')
    record_property('seconds',seconds);record_property('peak_bytes',peak)
    assert seconds<30 and peak<80*1024**2
    assert work[1]<surfaces.MAX_CANDIDATES and work[2]<=surfaces.MAX_ROWS*surfaces.MAX_COLUMNS
    if angle==90:assert work[0]>surfaces.MAX_CANDIDATES # Old guard rejects useful thin coverage.
    assert work[1]<work[0]/10
    good=np.isfinite(result.values);assert good.sum()>10000
    np.testing.assert_allclose(result.values[good],field(result.points_lps[good]),atol=2e-4,rtol=2e-6)
    projected=(result.points_lps[good]-g.curve[0])@result.mapping.axes.T
    yy,xx=np.meshgrid(result.row_mm,result.column_mm,indexing='ij')
    np.testing.assert_allclose(projected[:,0],xx[good],atol=1e-9)
    np.testing.assert_allclose(projected[:,1],yy[good],atol=1e-9)
    np.testing.assert_allclose(projected[:,2],result.mapping.depth[good],atol=1e-9)
    assert data.volume is volume and hashlib.sha256(volume).digest()==before


def test_true_overlap_budget_remains_enforced(bent,monkeypatch):
    data,path=bent
    monkeypatch.setattr(surfaces,'MAX_CANDIDATES',1)
    with pytest.raises(ValueError,match='covered-sample budget'):
        surfaces.projected_reslice(parameterize_path(path,.5),data,3.,.5,321)


def test_scanline_coverage_matches_box_for_skinny_and_boundary_triangles():
    rows=np.linspace(-30,30,65);columns=np.linspace(-40,40,81)
    rng=np.random.default_rng(7)
    triangles=[rng.uniform(-45,45,(3,2)) for _ in range(100)]
    triangles.extend((np.array([[-40.,-30.],[40.,30.],[40.,29.99999]]),
                      np.array([[-40.,0.],[40.,0.],[0.,1e-6]]),
                      np.array([[0.,-30.],[0.,30.],[1e-6,0.]])))
    xx,yy=np.meshgrid(columns,rows)
    for xy in triangles:
        inverse=np.linalg.inv(np.column_stack((xy[1]-xy[0],xy[2]-xy[0])))
        weights=np.stack((xx-xy[0,0],yy-xy[0,1]),axis=-1)@inverse.T
        weights=np.concatenate((1-weights.sum(axis=-1,keepdims=True),weights),axis=-1)
        ri,cj=np.nonzero((weights>=-1e-8).all(axis=-1))
        actual_i,actual_j,actual_weights=surfaces._covered_pixels(xy,rows,columns)
        np.testing.assert_array_equal(actual_i,ri);np.testing.assert_array_equal(actual_j,cj)
        np.testing.assert_allclose(actual_weights,weights[ri,cj],atol=1e-8)
