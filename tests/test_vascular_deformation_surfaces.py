"""Inverse edits use real ruled sheets, with independent LPS displacement checks."""
from dataclasses import replace
import numpy as np
import pytest
from test_vascular_cpr import analytical as analytical
from test_vascular_surfaces import bent as bent
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from piriview.vascular.views import VesselView
from piriview.vascular.surface_measurements import PathSurfaceAdapter
from piriview.vascular.point_navigation import control_point_arcs_mm


@pytest.mark.parametrize('mode',['straightened','stretched'])
@pytest.mark.parametrize('angle',[0.,37.,123.])
def test_real_surface_longitudinal_transverse_and_fixed_mapping(analytical,mode,angle):
    data,path=analytical;view=VesselView(0,mode,path.path_id,path.source.image_id,rotation_deg=angle,fov_mm=8.)
    result=Reconstructor().calculate(ReconstructionRequest(path.case_id,view,path,data))
    adapter=PathSurfaceAdapter(result,view,path.source);surface=adapter.surface
    original=path.points[1];chart=adapter.inverse(original,control_point_arcs_mm(path)[1]);start=adapter.pixel(chart)
    for offset in ((1.3,0.),(0.,1.7),(2.1,-.8)):
        newchart=chart+offset;end=adapter.pixel(newchart)
        delta=adapter.displacement(original,chart,start,end)
        # No screen-pixel scale assumption: independently evaluate physical rulings.
        q,x=newchart;a=np.array([np.interp(q,surface.stations,np.asarray(surface.anchors)[:,j]) for j in range(3)])
        b=np.array([np.interp(q,surface.stations,np.asarray(surface.rulings)[:,j]) for j in range(3)])
        np.testing.assert_allclose(np.asarray(original)+delta,a+x*b,atol=1e-9)
    np.testing.assert_allclose(adapter.displacement(original,chart,start,start),(0,0,0),atol=0)
    assert adapter.surface is surface and result.reslice.path is path


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_off_surface_invalid_and_ambiguous_correspondence_rejected(analytical,mode):
    data,path=analytical;view=VesselView(0,mode,path.path_id,path.source.image_id,fov_mm=8.)
    result=Reconstructor().calculate(ReconstructionRequest(path.case_id,view,path,data))
    adapter=PathSurfaceAdapter(result,view,path.source);surface=adapter.surface
    chart=adapter.inverse(path.points[1],10.)
    a,b,da,db=surface._parts(chart);normal=np.cross(da+chart[1]*db,b);normal/=np.linalg.norm(normal)
    with pytest.raises(ValueError,match='off'):adapter.inverse(np.asarray(path.points[1])+2*normal,10.)
    for pixel in (None,(),(1,),(1,2,3),(float('nan'),1),(-100,0),(100000,0)):
        with pytest.raises(ValueError):adapter.chart_at_pixel(pixel)
    # A folded path repeats distant rulings at the same physical location.
    from piriview.measurements.surface import MeasurementSurface
    from piriview.vascular.surface_measurements import chart_plane
    adapter.surface=MeasurementSurface(mode,(0.,1.,2.,3.,4.,5.,6.,7.,8.),
        tuple((float(x),0.,0.) for x in (0,1,2,3,4,3,2,1,0)),((0.,1.,0.),)*9,
        (-2.,)*9,(2.,)*9,tuple(float(i) for i in range(9)),chart_plane((0.,1.,2.,3.,4.,5.,6.,7.,8.),(-2.,2.)))
    with pytest.raises(ValueError,match='Ambiguous'):adapter.inverse((0.,0.,0.),0.)


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_bent_real_sheet_eligible_endpoints_and_legacy_safeguard(bent,mode):
    data,path=bent;view=VesselView(0,mode,path.path_id,path.source.image_id,fov_mm=8.)
    for smooth in (False,True):
        edited=replace(path,smooth=smooth)
        result=Reconstructor().calculate(ReconstructionRequest(path.case_id,view,edited,data))
        adapter=PathSurfaceAdapter(result,view,path.source);arcs=control_point_arcs_mm(edited)
        for index in (0,len(path.points)-1):
            chart=adapter.inverse(edited.points[index],arcs[index]);np.testing.assert_allclose(adapter.surface.world(chart),edited.points[index],atol=1e-7)
        if smooth:
            # Legacy anchors need not lie on the approximating rendered curve.
            for index in range(1,len(path.points)-1):
                try:chart=adapter.inverse(edited.points[index],arcs[index])
                except ValueError:continue
                assert np.linalg.norm(adapter.surface.world(chart)-edited.points[index])<=adapter.tolerance


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_curved_surface_vector_changes_with_longitudinal_position(bent,mode):
    data,path=bent;view=VesselView(0,mode,path.path_id,path.source.image_id,fov_mm=8.,rotation_deg=37.)
    result=Reconstructor().calculate(ReconstructionRequest(path.case_id,view,path,data))
    adapter=PathSurfaceAdapter(result,view,path.source);s=adapter.surface
    origin=adapter.inverse(path.points[0],0.);new=np.array((s.stations[-1]*.6,0.))
    new[1]=np.interp(new[0],s.stations,(np.asarray(s.lower)+s.upper)/2)+.8
    delta=adapter.displacement(path.points[0],origin,adapter.pixel(origin),adapter.pixel(new))
    a=np.array([np.interp(new[0],s.stations,np.asarray(s.anchors)[:,j]) for j in range(3)])
    b=np.array([np.interp(new[0],s.stations,np.asarray(s.rulings)[:,j]) for j in range(3)])
    np.testing.assert_allclose(delta,a+new[1]*b-path.points[0],atol=1e-8)
    dq,dx=s.derivatives(origin)
    assert np.linalg.norm(delta-((new[0]-origin[0])*dq+(new[1]-origin[1])*dx))>.01


@pytest.mark.parametrize('mode',['straightened','stretched'])
def test_continuous_surface_crossing_between_knots_is_ambiguous(analytical,mode):
    from piriview.measurements.surface import MeasurementSurface
    from piriview.vascular.surface_measurements import chart_plane
    data,path=analytical;view=VesselView(0,mode,path.path_id,path.source.image_id,fov_mm=8.)
    result=Reconstructor().calculate(ReconstructionRequest(path.case_id,view,path,data))
    adapter=PathSurfaceAdapter(result,view,path.source)
    # Two non-adjacent physical strips cross at their midpoints; no knot is
    # at the crossing. A nearest-knot-only ambiguity check misses this case.
    adapter.surface=MeasurementSurface(mode,(0.,1.,2.,3.),
        ((-2.,0.,-1.),(2.,0.,1.),(-2.,0.,1.),(2.,0.,-1.)),((0.,1.,0.),)*4,
        (-1.,)*4,(1.,)*4,(0.,1.,2.,3.),chart_plane((0.,1.,2.,3.),(-1.,1.)))
    with pytest.raises(ValueError,match='Ambiguous'):adapter.inverse((0.,0.,0.),.5)
