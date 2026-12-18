"""Physical centered slab oracles and bounded source-intensity accumulation."""
from dataclasses import replace
import hashlib
import time
import tracemalloc
import numpy as np
import pytest
from piriview.vascular.slab import (SlabSettings,composite_slab,surface_normals,depth_offsets,
                                    effective_slab,automatic_thickness,MAX_DEPTH_SAMPLES)
from piriview.vascular.views import VesselView
from piriview.vascular.cpr import parameterize_path,straightened_reslice,orthogonal_reslice,Reslice,_sample
from piriview.vascular.surfaces import stretched_reslice
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from piriview.vascular.models import VascularAnnotations
from test_vascular_cpr import analytical as analytical,field
from test_vascular_surfaces import bent as bent,overlap_scene
from test_vascular_raster import clinical


def reference(surface,g,data,mode,thickness):
    normals,valid=surface_normals(surface,g)
    offsets,_=depth_offsets(thickness,normals[valid],data)
    stack=np.stack([_sample(g,data,surface.points_lps[valid]+t*normals[valid]) for t in offsets])
    finite=np.isfinite(stack);count=finite.sum(axis=0)
    if mode=='average':values=np.divide(np.where(finite,stack,0).sum(axis=0),count,out=np.full(len(count),np.nan),where=count>0)
    else:
        values=(np.max(np.where(finite,stack,-np.inf),axis=0) if mode=='mip' else np.min(np.where(finite,stack,np.inf),axis=0))
        values[count==0]=np.nan
    result=np.full(surface.values.shape,np.nan);result[valid]=values
    return result


@pytest.mark.parametrize('mode',['mip','minip','average'])
@pytest.mark.parametrize('angle',[0,37,123])
def test_oblique_anisotropic_ramp_centered_extrema_average_and_spacing(analytical,mode,angle):
    data,path=analytical;g=parameterize_path(path,.6)
    thin=straightened_reslice(g,data,1.,.4,angle)
    result=composite_slab(thin,g,data,mode,2.)
    n,valid=surface_normals(thin,g);slope=n@np.array([3.,-2.,.5])
    expected=field(thin.points_lps)+(np.abs(slope) if mode=='mip' else -np.abs(slope) if mode=='minip' else 0)
    np.testing.assert_allclose(result.values[valid],expected[valid],atol=3e-5,rtol=1e-6)
    offsets=result.slab.offsets_mm
    np.testing.assert_allclose(offsets,-offsets[::-1],atol=1e-12)
    assert offsets[0]==-1 and offsets[-1]==1 and offsets[len(offsets)//2]==0
    assert len(offsets)%2==1
    basis=np.array([data.mpr_geometry.slice_step,data.mpr_geometry.row_step,data.mpr_geometry.column_step]).T
    rate=np.max(np.abs(n[valid]@np.linalg.inv(basis).T))
    assert rate*(offsets[1]-offsets[0])<=.5+1e-12
    assert result.points_lps is thin.points_lps and result.mapping is thin.mapping
    assert result.slab.intensity_location!='center_surface'


@pytest.mark.parametrize('representation',['straightened','stretched'])
@pytest.mark.parametrize('mode',['mip','minip','average'])
def test_accumulator_matches_small_full_stack_reference_and_preserves_footprint(bent,representation,mode):
    data,path=bent;g=parameterize_path(path,.5)
    fn=straightened_reslice if representation=='straightened' else stretched_reslice
    surface=fn(g,data,10.,.6,43)
    before=hashlib.sha256(data.volume).digest()
    result=composite_slab(surface,g,data,mode,4.)
    np.testing.assert_allclose(result.values,reference(surface,g,data,mode,4.),atol=2e-5,equal_nan=True)
    assert not np.isfinite(result.values[~np.isfinite(surface.points_lps).all(axis=-1)]).any()
    assert hashlib.sha256(data.volume).digest()==before
    assert not result.values.flags.writeable and not result.points_lps.flags.writeable
    assert composite_slab(surface,g,data,'thin',40) is surface


@pytest.mark.parametrize('mode',['mip','minip','average'])
def test_negative_uniform_partial_coverage_and_entirely_invalid_samples(mode):
    data,path=overlap_scene();path=replace(path,points=((0.,-15.,0.),(0.,-15.,20.)))
    data=replace(data,volume=np.full(data.volume.shape,-600.,np.float32));g=parameterize_path(path,1.)
    surface=straightened_reslice(g,data,2.,.5)
    out=composite_slab(surface,g,data,mode,6.)
    np.testing.assert_allclose(out.values,-600.) # No valid zero padding, including partial slab.
    invalid=replace(data,volume=np.full(data.volume.shape,np.nan,np.float32))
    assert np.isnan(composite_slab(surface,g,invalid,mode,6.).values).all()
    outside=replace(surface,points_lps=surface.points_lps+10000.)
    assert np.isnan(composite_slab(outside,g,data,mode,6.).values).all()


@pytest.mark.parametrize('mode',['mip','minip'])
def test_internal_extremum_not_just_center_or_endpoints(mode):
    data,path=overlap_scene();path=replace(path,points=((0.,0.,0.),(0.,0.,20.)))
    y=np.arange(data.volume.shape[1])-15
    peak=600*np.exp(-((y-1)/.7)**2)
    volume=np.broadcast_to((-1000+peak if mode=='mip' else -400-peak)[None,:,None],data.volume.shape).copy().astype(np.float32)
    data=replace(data,volume=volume);g=parameterize_path(path,1.);surface=straightened_reslice(g,data,2.,.5)
    out=composite_slab(surface,g,data,mode,8.)
    assert (out.values.max()>surface.values.max()+300 if mode=='mip' else out.values.min()<surface.values.min()-300)
    np.testing.assert_allclose(out.values,reference(surface,g,data,mode,8.),atol=1e-5)


def test_normal_is_of_twisting_physical_sheet_not_just_tangent_or_source_axis(analytical):
    _,path=analytical;g=parameterize_path(path,1.)
    s=np.linspace(0,20,401);u=np.linspace(-5,5,31);omega=.08
    ruling=np.column_stack((np.cos(omega*s),np.sin(omega*s),s*0))
    points=np.column_stack((s*0,s*0,s))[:,None]+u[None,:,None]*ruling[:,None]
    surface=Reslice(path,np.zeros(points.shape[:2]),points,s,u)
    normals,valid=surface_normals(surface,g)
    expected=np.stack((-np.sin(omega*s)[:,None]+u[None,:]*0,
                       np.cos(omega*s)[:,None]+u[None,:]*0,
                       np.broadcast_to(-omega*u,(len(s),len(u)))),axis=-1)
    expected/=np.linalg.norm(expected,axis=-1)[...,None]
    assert valid.all()
    np.testing.assert_allclose(normals[1:-1],expected[1:-1],atol=2e-6)
    assert np.ptp(normals[len(s)//2,:,2])>.5
    degenerate=replace(surface,points_lps=np.zeros_like(points))
    with pytest.raises(ValueError,match='no defined slab normals'):
        composite_slab(degenerate,g,analytical[0],'mip',6.)


def test_stretched_normals_are_perpendicular_to_constant_rulings_and_actual_curve(bent):
    data,path=bent;g=parameterize_path(path,.4);surface=stretched_reslice(g,data,8.,.4,29)
    normals,valid=surface_normals(surface,g);axes=surface.mapping.axes[0]
    np.testing.assert_allclose(normals[valid]@axes,0,atol=1e-12)
    indices=np.clip(np.searchsorted(g.curve_arc_mm,surface.mapping.row_arcs,side='right')-1,0,len(g.curve_tangents)-1)
    tangent=np.broadcast_to(g.curve_tangents[indices,None,:],normals.shape)
    np.testing.assert_allclose(np.sum(normals[valid]*tangent[valid],axis=-1),0,atol=1e-12)


def test_bounds_cap_preserves_total_thickness_and_documents_resolution_loss(analytical):
    from types import SimpleNamespace
    data,path=analytical
    source=SimpleNamespace(mpr_geometry=SimpleNamespace(slice_step=(.1,0,0),row_step=(0,.1,0),column_step=(0,0,.1)))
    offsets,limited=depth_offsets(40.,np.array([[0.,1.,0.]]),source)
    assert limited and len(offsets)==MAX_DEPTH_SAMPLES and offsets[0]==-20 and offsets[-1]==20
    # A sub-grid peak can be missed: the cap is a computational accuracy tradeoff.
    f=lambda t:np.exp(-((t-.3125)/.03)**2)
    assert f(offsets).max()<.01 and f(np.linspace(-20,20,4001)).max()>.99
    assert automatic_thickness(path.source)==pytest.approx(3.6)
    view=VesselView(0,'straightened',path.path_id,path.source.image_id,slab=SlabSettings('mip',8))
    assert effective_slab(view.with_mode('projected'),path.source)==('thin',0)
    assert view.with_mode('projected').with_mode('stretched').slab==view.slab
    for bad in (-1,0,41,float('nan'),True):
        with pytest.raises(ValueError):SlabSettings('mip',bad)


def test_schema4_migration_thin_and_optional_slab_validation(analytical):
    data,path=analytical
    view=VesselView(0,'straightened',path.path_id,path.source.image_id,slab=SlabSettings('minip',8))
    annotations=VascularAnnotations(path.case_id,(path,),views=(view,))
    payload=annotations.to_dict();assert VascularAnnotations.from_dict(payload)==annotations
    payload['views'][0]['slab']={'mode':'bogus'}
    restored=VascularAnnotations.from_dict(payload)
    assert restored.paths==annotations.paths and restored.views[0].slab==SlabSettings()
    payload=annotations.to_dict();payload['schema_version']=4
    assert VascularAnnotations.from_dict(payload).views[0].slab.mode=='thin'


def test_orthogonal_is_thin_only_and_sharp_original_smoothed_paths_are_finite(bent):
    data,path=bent
    outputs=[]
    for smooth in (False,True):
        g=parameterize_path(replace(path,smooth=smooth),.4)
        plane=orthogonal_reslice(g,data,0.,(4.,4.),(.5,.5))
        with pytest.raises(ValueError,match='thin-only'):
            composite_slab(plane,g,data,'mip',6.)
        surface=straightened_reslice(g,data,6.,.5,67)
        result=composite_slab(surface,g,data,'average',6.)
        assert np.isfinite(result.values).any() and not np.isinf(result.values).any()
        outputs.append(result.values)
    assert outputs[0].shape!=outputs[1].shape or not np.allclose(outputs[0],outputs[1],equal_nan=True)


@pytest.mark.parametrize('kind,mode,thickness,angle',[
    ('straightened','mip',8,21),('straightened','minip',20,65),('stretched','average',40,321)])
def test_clinical_472mm_bounded_sampling(kind,mode,thickness,angle,record_property):
    data,path=clinical();before=hashlib.sha256(data.volume).digest()
    view=VesselView(0,kind,path.path_id,path.source.image_id,fov_mm=160,rotation_deg=angle,slab=SlabSettings(mode,thickness))
    request=ReconstructionRequest(path.case_id,view,path,data)
    assert request.key!=replace(request,view=replace(view,slab=SlabSettings('thin',thickness))).key
    tracemalloc.start();start=time.perf_counter();out=Reconstructor().calculate(request)
    elapsed=time.perf_counter()-start;_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    record_property('seconds',elapsed);record_property('peak_bytes',peak)
    print(f'CPR slab {kind}/{mode} {thickness} mm: {elapsed:.2f}s, peak {peak/1024**2:.1f} MiB')
    assert elapsed<90 and peak<160*1024**2
    assert out.reslice.values.size<=768*384 and len(out.reslice.slab.offsets_mm)<=65
    assert out.fov_mm==160 and out.reslice.slab.thickness_mm==thickness
    assert np.isfinite(out.reslice.values).any() and hashlib.sha256(data.volume).digest()==before
