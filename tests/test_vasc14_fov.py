"""Source-affine Stretched fields, bounded grids and original-surface calibration."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.vascular.models import PathSource,VesselPath
from piriview.vascular.views import VesselView
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest,effective_fov,fov_limits
from piriview.vascular.surface_measurements import snapshot,reconstruct
from piriview.vascular.slab import SlabSettings
from piriview.vascular.surfaces import MAX_ROWS,MAX_COLUMNS
from test_vascular_cpr import field


@pytest.fixture
def large_source():
    a=np.deg2rad(23);col=np.array((np.cos(a),np.sin(a),0));row=np.array((-np.sin(a),np.cos(a),0))
    shape=(32,100,180);spacing=(2.5,2.,2.);origin=np.array((15.,-30.,7.))
    z,y,x=np.indices(shape);points=origin+z[...,None]*(0,0,spacing[0])+y[...,None]*(row*spacing[1])+x[...,None]*(col*spacing[2])
    frames=tuple(FrameGeometry(tuple(origin+(0,0,i*spacing[0])),tuple(np.r_[col,row]),spacing[1:],'frame') for i in range(shape[0]))
    data=LoadedImageDataset('large','CT','Affine field',field(points).astype(np.float32),frame_geometries=frames)
    g=data.mpr_geometry
    path=VesselPath('path','Large field path','case',PathSource.from_dataset(data),tuple(g.patient_point(*p) for p in ((3,45,70),(10,48,85),(18,50,90),(27,53,105))))
    return data,path


@pytest.mark.parametrize('angle',[0.,30.,90.,135.])
@pytest.mark.parametrize('fov',[120.,160.,200.,300.])
def test_source_supported_expansion_symmetric_surface_intensities_markers_and_limits(large_source,angle,fov):
    data,path=large_source;v=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=fov,rotation_deg=angle)
    low,high,auto=fov_limits(path.source,v,path);assert high>160 and low<=auto<=high
    result=Reconstructor().calculate(ReconstructionRequest('case',v,path,data));r=result.reslice
    assert result.fov_mm==pytest.approx(min(high,fov))
    assert r.values.shape[0]<=MAX_ROWS and r.values.shape[1]<=MAX_COLUMNS
    finite=np.isfinite(r.values)
    np.testing.assert_allclose(r.values[finite],field(r.points_lps[finite]),atol=2e-4)
    assert np.isnan(r.values).any() # Empty source/finite ribbon regions are honest.
    surface=snapshot(result,v,path.source)
    centers=(np.array(surface.lower)+surface.upper)/2
    assert np.array(surface.upper)-centers==pytest.approx(result.fov_mm/2)
    assert centers-np.array(surface.lower)==pytest.approx(result.fov_mm/2)
    for s in (result.length_mm*.2,result.length_mm*.6):
        pixel=r.mapping.pixel(s);q=np.interp(pixel[0],np.arange(len(r.row_mm)),r.row_mm)
        x=np.interp(pixel[1],np.arange(len(r.column_mm)),r.column_mm)
        np.testing.assert_allclose(surface.world((q,x)),result.geometry.at(s)[0],atol=1e-7)
        line=r.mapping.marker_curve(s,result.fov_mm)
        if line:
            xy=np.array(line);chart=np.column_stack((np.interp(xy[:,0],np.arange(len(r.row_mm)),r.row_mm),np.interp(xy[:,1],np.arange(len(r.column_mm)),r.column_mm)))
            center,t,_,_=result.geometry.at(s)
            assert np.max(np.abs((surface.world(chart)-center)@t))<1e-7


@pytest.mark.parametrize('slab',['thin','mip','average'])
def test_large_final_and_perf_preview_recall_exact_surface_and_unchanged_other_limits(large_source,slab):
    data,path=large_source;original=data.volume.copy()
    view=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=300,slab=SlabSettings(slab,12.))
    engine=Reconstructor();full=engine.calculate(ReconstructionRequest('case',view,path,data))
    assert full.fov_mm>160 and full.reslice.values.size<=MAX_ROWS*MAX_COLUMNS
    surface=snapshot(full,view,path.source)
    # Physical sheet (not a uniform screen-pixel assumption) is authoritative.
    chart=np.array((surface.stations[len(surface.stations)//2],0.))
    np.testing.assert_allclose(surface.world(chart),surface.anchors[len(surface.stations)//2],atol=1e-8)
    recalled=reconstruct(surface,view,path,data,full.fov_mm)
    assert recalled.surface_context==surface
    if slab=='thin':
        preview=engine.calculate(ReconstructionRequest('case',view,path,data,display_stride=4))
        assert preview.preview
        with pytest.raises(ValueError,match='full-quality'):snapshot(preview,view,path.source)
        final=engine.calculate(ReconstructionRequest('case',view,path,data));assert not final.preview
        np.testing.assert_array_equal(final.reslice.values,full.reslice.values)
    for kind in ('straightened','projected','orthogonal'):
        other=replace(view,kind=kind)
        assert effective_fov(other,path.source,path)<=160.
    np.testing.assert_array_equal(data.volume,original)


def test_large_fov_measurements_use_exact_sheet_metric_and_cancellation_is_cooperative(large_source):
    from piriview.core.cancellation import cancellation_scope,ComputationCancelled
    data,path=large_source;engine=Reconstructor();surfaces=[]
    for fov in (100.,160.,300.):
        v=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=fov)
        surfaces.append(snapshot(engine.calculate(ReconstructionRequest('case',v,path,data)),v,path.source))
    # Identical physical chart on a common patch, regardless of output density/FOV.
    q=(surfaces[0].stations[0]+surfaces[0].stations[1])/2
    end=(surfaces[0].stations[0]+3*surfaces[0].stations[1])/4
    center=float(np.interp(q,surfaces[0].stations,(np.array(surfaces[0].lower)+surfaces[0].upper)/2))
    points=((q,center-2,0.),(end,center-2,0.),(end,center+2,0.),(q,center+2,0.))
    lengths=[s.trace(points,True) for s in surfaces];areas=[s.area(points) for s in surfaces]
    assert lengths==pytest.approx([lengths[0]]*3,abs=1e-9)
    assert areas==pytest.approx([areas[0]]*3,abs=1e-9)
    calls=0
    def cancel():
        nonlocal calls
        calls+=1
        return calls>4
    v=replace(v,slab=SlabSettings('mip',40.))
    with pytest.raises(ComputationCancelled),cancellation_scope(cancel):
        engine.calculate(ReconstructionRequest('case',v,path,data))
    assert calls>4


def test_recalled_large_field_uses_original_sheet_coverage_after_path_edit(large_source):
    data,path=large_source;g=data.mpr_geometry
    path=replace(path,points=tuple(g.patient_point(z,50,20) for z in (3,15,27)))
    view=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=1e6,rotation_deg=23.)
    engine=Reconstructor();original=engine.calculate(ReconstructionRequest('case',view,path,data))
    surface=snapshot(original,view,path.source)
    changed=replace(path,points=tuple(g.patient_point(z,50,90) for z in (3,15,27)))
    assert effective_fov(view,changed.source,changed)<original.fov_mm
    recalled=engine.calculate(ReconstructionRequest('case',view,changed,data,surface=surface))
    assert recalled.fov_mm==pytest.approx(original.fov_mm)
    assert recalled.reslice.surface_context==surface
    np.testing.assert_allclose(recalled.reslice.values,original.reslice.values,equal_nan=True,atol=3e-4)


def test_source_coverage_allows_path_within_voxel_footprint_but_outside_center_domain(large_source):
    data,path=large_source;g=data.mpr_geometry
    path=replace(path,points=tuple(g.patient_point(z,50,-.25) for z in (3,15,27)))
    assert all(path.source.contains(p) for p in path.points)
    view=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=200.,rotation_deg=23.)
    result=Reconstructor().calculate(ReconstructionRequest('case',view,path,data))
    assert result.fov_mm==200. and np.isfinite(result.reslice.values).any()
    assert np.isnan(result.reslice.values).any()


def test_extreme_anisotropic_source_bounds_both_large_output_dimensions():
    # Large physical coverage with a tiny native interval, using a small volume.
    frames=tuple(FrameGeometry((0.,0.,i*200.),(1.,0.,0.,0.,1.,0.),(100.,.2),'frame') for i in range(32))
    data=LoadedImageDataset('stress','CT','Bounded grid stress',np.zeros((32,100,180),np.float32),frame_geometries=frames)
    g=data.mpr_geometry;path=VesselPath('p','Stress','case',PathSource.from_dataset(data),tuple(g.patient_point(z,50,90) for z in (3,15,27)))
    view=VesselView(0,'stretched','p','stress',fov_mm=2000.,rotation_deg=90.)
    result=Reconstructor().calculate(ReconstructionRequest('case',view,path,data))
    assert result.fov_mm==2000.
    assert result.reslice.values.shape==(MAX_ROWS,MAX_COLUMNS)
    assert result.reslice.points_lps.nbytes<=MAX_ROWS*MAX_COLUMNS*3*8
    assert result.density_limited and max(result.spacing)>min(g.spacing)
    assert np.isfinite(result.reslice.values).all()
