"""Independent metric oracles and real reconstruction/snapshot contracts."""
from dataclasses import replace
import json
import numpy as np
import pytest
from piriview.measurements.surface import MeasurementSurface
from piriview.measurements.models import DistanceAnnotation,RoiAnnotation
from piriview.measurements.roi import analytic_area,perimeter_mm
from piriview.project.measurements import encode_measurements,decode_measurements
from piriview.vascular.surface_measurements import chart_plane,snapshot
from piriview.vascular.reconstruction import ReconstructionRequest,Reconstructor
from piriview.vascular.views import VesselView
from piriview.vascular.slab import SlabSettings
from test_vascular_cpr import analytical as analytical
from test_vascular_surfaces import bent as bent


def sheet(n=2,twist=0.):
    q=np.linspace(0,10,n);b=np.column_stack((np.zeros(n),np.cos(twist*q),np.sin(twist*q)))
    return MeasurementSurface('straightened',tuple(q),tuple(map(tuple,np.column_stack((q,np.zeros(n),np.zeros(n))))),
        tuple(map(tuple,b)),(-3.,)*n,(3.,)*n,tuple(q),chart_plane(q,(-3.,3.)))


def test_flat_surface_shared_records_and_json():
    s=sheet();points=((2.,-1.,0.),(8.,-1.,0.),(8.,2.,0.),(2.,2.,0.))
    line=DistanceAnnotation('l','src','Line',s.chart,(points[0],points[2]),surface=s)
    roi=RoiAnnotation('r','src','Area',s.chart,points,kind='polygon',surface=s)
    assert line.length_mm==pytest.approx(np.sqrt(45))
    assert analytic_area(roi)==pytest.approx(18)
    assert perimeter_mm(roi)==pytest.approx(18)
    assert decode_measurements(json.loads(json.dumps(encode_measurements((line,roi)))))==(line,roi)
    np.testing.assert_allclose(line.physical_points,s.world(line.points))
    from piriview.measurements.dimensions import dimensions
    from piriview.measurements.roi import rasterize
    from piriview.measurements.recall import resolved_view
    for action in (lambda:dimensions(roi),lambda:rasterize(roi),lambda:resolved_view(None,roi)):
        with pytest.raises(ValueError):action()


def test_twisted_surface_converges_to_analytic_induced_metric():
    # X(q,x)=(q,x cos(kq),x sin(kq)); density sqrt(1+k²x²).
    k=.3;x=2.;length=10*np.sqrt(1+(k*x)**2)
    primitive=lambda a:(a*np.sqrt(1+(k*a)**2)+np.arcsinh(k*a)/k)/2
    area=10*(primitive(2)-primitive(-2))
    contour=((0.,-2.,0.),(10.,-2.,0.),(10.,2.,0.),(0.,2.,0.))
    errors=[]
    for n in (17,65,257):
        s=sheet(n,k);trace=((0.,x,0.),(10.,x,0.))
        measured=s.trace(trace);errors.append(abs(measured-length))
        assert measured>np.linalg.norm(s.world(trace)[1]-s.world(trace)[0])
        assert s.area(contour)==pytest.approx(area,rel=.006)
        assert s.trace(contour,True)==pytest.approx(2*length+8,rel=.003)
    assert errors[2]<errors[1]<errors[0] and errors[2]<.001


def test_invalid_nonfinite_fold_self_cross_and_finite_footprint():
    s=sheet()
    with pytest.raises(ValueError):replace(s,anchors=((0,0,0),(np.nan,0,0)))
    with pytest.raises(ValueError):s.trace(((0,0,0),(10,4,0)))
    with pytest.raises(ValueError,match='intersect'):s.area(((1,-1,0),(9,1,0),(1,1,0),(9,-1,0)))
    # A fold strictly between quadrature nodes must also be rejected.
    bad=replace(s,anchors=((0,0,0),(0,10,0)),rulings=((1,0,0),(-1,0,0)))
    with pytest.raises(ValueError,match='Degenerate'):bad.trace(((0,1,0),(10,1,0)))
    with pytest.raises(ValueError,match='Degenerate'):bad.area(((0,-1,0),(10,-1,0),(10,1,0),(0,1,0)))


@pytest.mark.parametrize('kind',['straightened','stretched'])
@pytest.mark.parametrize('angle',[0.,37.,123.])
@pytest.mark.parametrize('mode',['thin','mip','minip','average'])
def test_actual_mapping_frozen_recall_source_and_slab_immutability(bent,kind,angle,mode):
    data,path=bent;before=data.volume.copy();engine=Reconstructor()
    view=VesselView(0,kind,path.path_id,path.source.image_id,rotation_deg=angle,fov_mm=4.,slab=SlabSettings(mode,2.))
    result=engine.calculate(ReconstructionRequest(path.case_id,view,path,data))
    s=snapshot(result,view,path.source);r=result.reslice
    q,x=np.meshgrid(r.row_mm,r.column_mm,indexing='ij');domain=np.stack((q,x),axis=-1)
    good=np.isfinite(r.points_lps).all(axis=-1)
    np.testing.assert_allclose(s.world(domain,False)[good],r.points_lps[good],atol=1e-8)
    restored=engine.calculate(ReconstructionRequest(path.case_id,view,path,data,surface=s))
    np.testing.assert_allclose(restored.reslice.values,r.values,equal_nan=True,atol=4e-5)
    np.testing.assert_array_equal(data.volume,before)
    assert s.slab_mode==mode and s.thickness_mm==(0 if mode=='thin' else 2)
    # A different displayed field retains the very same physical mapping.
    from piriview.vascular.surface_measurements import at_fov
    widened=at_fov(s,8.,.6)
    assert s.compatible(widened)
    assert not s.compatible(replace(s,rotation_deg=(angle+1)%360))


def test_resolution_independent_metrics_on_stretched_analytic_plane(analytical):
    data,path=analytical;engine=Reconstructor()
    view=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=4.)
    result=engine.calculate(ReconstructionRequest(path.case_id,view,path,data));s=snapshot(result,view,path.source)
    trace=((2.,0.,0.),(18.,1.,0.))
    assert s.trace(trace)==pytest.approx(np.sqrt(257),abs=1e-8)
    from piriview.vascular.surface_measurements import at_fov
    assert at_fov(s,8.,.1).trace(trace)==pytest.approx(s.trace(trace),abs=1e-10)


def test_clinical_length_bounded_metrics_and_no_persisted_full_coordinate_grid():
    import time,tracemalloc
    q=np.linspace(0,470,768);b=np.tile((0.,1.,0.),(len(q),1))
    s=MeasurementSurface('straightened',tuple(q),tuple(map(tuple,np.column_stack((q,np.zeros(len(q)),np.zeros(len(q)))))),
        tuple(map(tuple,b)),(-80.,)*len(q),(80.,)*len(q),tuple(q),chart_plane(q,np.linspace(-80,80,257)),fov_mm=160.)
    points=((1.,-50.,0.),(469.,-50.,0.),(469.,50.,0.),(1.,50.,0.))
    tracemalloc.start();start=time.perf_counter();area=s.area(points);elapsed=time.perf_counter()-start
    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    assert area==pytest.approx(46800.,rel=1e-10)
    assert s.trace(points,True)==pytest.approx(1136.)
    assert peak<24_000_000  # Bounded geometry buffers, independent of volume size.
    print(f'470 mm / 160 mm field surface metrics: {elapsed:.3f}s, Python temporary peak {peak/1e6:.2f} MB')
