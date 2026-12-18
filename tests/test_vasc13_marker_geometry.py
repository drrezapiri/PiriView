"""Independent physical plane and calibrated-angle oracles for VASC-13 overlays."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.vascular.cpr import parameterize_path
from piriview.vascular.surfaces import stretched_reslice, parallel_plane_trace
from piriview.vascular.reconstruction import ReconstructionRequest, Reconstructor
from piriview.vascular.views import VesselView
from piriview.vascular.surface_measurements import snapshot, SavedSurfaceMapping
from test_vascular_cpr import analytical as analytical
from test_vascular_surfaces import bent as bent, overlap_scene


def chart(mapping, pixels):
    p=np.asarray(pixels)
    return np.column_stack((np.interp(p[:,0],np.arange(len(mapping.rows)),mapping.rows),
                            np.interp(p[:,1],np.arange(len(mapping.columns)),mapping.columns)))


def physical(mapping, coords):
    """Independent evaluation of the reslice's original chord/ruling equations."""
    g=mapping.geometry
    s=np.interp(coords[:,0],mapping.unfolded_q,g.curve_arc_mm)
    centers=np.column_stack([np.interp(s,g.curve_arc_mm,g.curve[:,i]) for i in range(3)])
    cx=(centers-g.curve[0])@mapping.axes[0]
    return centers+(coords[:,1]-cx)[:,None]*mapping.axes[0]


def assert_plane_and_crossing(mapping, pixels, position, width, angle_tolerance=.02):
    assert len(pixels)>=3
    coords=chart(mapping,pixels);g=mapping.geometry;center,t,_,_=g.at(position)
    # Include intermediate points: a straight painter segment cannot shortcut a bend.
    dense=np.concatenate([np.linspace(a,b,7) for a,b in zip(coords,coords[1:])])
    world=physical(mapping,dense)
    np.testing.assert_allclose((world-center)@t,0,atol=1e-7)
    s=np.interp(dense[:,0],mapping.unfolded_q,g.curve_arc_mm)
    cx=np.interp(s,g.curve_arc_mm,(g.curve-g.curve[0])@mapping.axes[0])
    assert np.max(np.abs(dense[:,1]-cx))<=width/2+1e-7
    crossing=chart(mapping,[mapping.pixel(position)])[0]
    index=int(np.argmin(np.linalg.norm(coords-crossing,axis=1)))
    np.testing.assert_allclose(coords[index],crossing,atol=1e-8)
    np.testing.assert_allclose(physical(mapping,coords[index:index+1])[0],center,atol=1e-8)
    if 0<index<len(coords)-1:
        marker=coords[index+1]-coords[index-1]
        ds=min(.001,position/2,(g.length_mm-position)/2)
        vessel=np.diff(chart(mapping,[mapping.pixel(position-ds),mapping.pixel(position+ds)]),axis=0)[0]
        cosine=abs(marker@vessel)/(np.linalg.norm(marker)*np.linalg.norm(vessel))
        assert np.degrees(np.arcsin(np.clip(cosine,0,1)))<angle_tolerance
    return coords


@pytest.mark.parametrize('angle',[0.,29.,90.,181.])
@pytest.mark.parametrize('width',[2.,8.,35.])
@pytest.mark.parametrize('smooth',[False,True])
def test_true_plane_crosses_oblique_anisotropic_source_at_ninety_degrees(bent,angle,width,smooth):
    data,path=bent
    path=replace(path,smooth=smooth,smoothing_method='centripetal-catmull-rom-v1')
    g=parameterize_path(path,.37)
    result=stretched_reslice(g,data,width,.41,angle);m=result.mapping
    # Interior of chords: exact physical tangent, independent of uneven anchors.
    for fraction in (.237,.643):
        position=g.length_mm*fraction
        assert_plane_and_crossing(m,m.marker_curve(position,width),position,width)


def test_diagonal_regression_changes_orientation_with_saved_position(bent):
    data,path=bent;g=parameterize_path(path,.3);m=stretched_reslice(g,data,3.,.4,0).mapping
    traces=[]
    for position in ((g.curve_arc_mm[1]+g.curve_arc_mm[2])/2,(g.curve_arc_mm[2]+g.curve_arc_mm[3])/2):
        coords=assert_plane_and_crossing(m,m.marker_curve(position,3),position,3)
        delta=coords[-1]-coords[0]
        assert abs(delta[0])>.05  # Not a fixed horizontal row.
        traces.append(delta/np.linalg.norm(delta))
    assert abs(traces[0]@traces[1])<.99


def test_curved_offcenter_trace_clips_at_real_patch_boundaries(bent):
    data,path=bent;g=parameterize_path(path,.5);m=stretched_reslice(g,data,100.,.6,0).mapping
    position=g.length_mm*.4
    # Plane crosses multiple different patches; every painter segment is on-plane.
    coords=assert_plane_and_crossing(m,m.marker_curve(position,100),position,100)
    assert len(coords)>3
    directions=np.diff(coords,axis=0);directions/=np.linalg.norm(directions,axis=1)[:,None]
    assert np.max(np.abs(np.linalg.det(np.stack((directions[:-1],directions[1:]),axis=1))))>.01


def test_disconnected_plane_roots_keep_only_center_connected_ruling():
    data,path=overlap_scene();g=parameterize_path(path,.5);m=stretched_reslice(g,data,4.,.4,0).mapping
    for s in (10.,g.length_mm-10.):
        curve=m.marker_curve(s,4)
        assert len(curve)>=2
        coords=chart(m,curve)
        np.testing.assert_allclose(coords[:,0],chart(m,[m.pixel(s)])[0,0],atol=1e-8)
        np.testing.assert_allclose((physical(m,coords)-g.at(s)[0])@g.at(s)[1],0,atol=1e-8)


@pytest.mark.parametrize('fraction',[0.,1.,.5])
def test_straight_short_paths_and_partial_endpoint_traces(analytical,fraction):
    data,path=analytical;p=np.asarray(path.points[0])
    path=replace(path,points=(tuple(p),tuple(p+(0,0,.013))))
    g=parameterize_path(path,.002);m=stretched_reslice(g,data,3.,.2,48).mapping
    curve=m.marker_curve(g.length_mm*fraction,3)
    assert len(curve)>=2 and np.isfinite(curve).all()
    np.testing.assert_allclose((physical(m,chart(m,curve))-g.at(g.length_mm*fraction)[0])@g.at(g.length_mm*fraction)[1],0,atol=1e-8)


def test_invalid_singular_budget_and_nearly_parallel_configurations(bent):
    data,path=bent;g=parameterize_path(path,.5);m=stretched_reslice(g,data,4.,.5,0).mapping
    for s in (-1.,g.length_mm+1,float('nan')):assert m.marker_curve(s,4)==()
    # A whole surface patch inside the plane has no unique intersection curve.
    args=([0.,1.],[[0,0,0],[0,0,1]],[1.,0,0],[-1.,-1.],[1.,1.],[0.,1.],[-1.,1.])
    assert parallel_plane_trace(*args,np.zeros(3),np.array([0.,1,0]),(.5,0))==()
    # Near-horizontal trace is solved without division by T.U.
    trace=parallel_plane_trace(*args,np.array([0,0,.5]),np.array([1e-12,0,1.]),(.5,0))
    assert len(trace)>=3 and np.isfinite(trace).all()
    q=np.linspace(0,1,8194)
    assert parallel_plane_trace(q,np.zeros((len(q),3)),np.array([1,0,0]),-np.ones(len(q)),np.ones(len(q)),[0,1],[-1,1],np.zeros(3),np.ones(3),(.5,0))==()


def test_recalled_stretched_surface_uses_original_sheet_and_current_physical_plane(bent):
    data,path=bent;v=VesselView(0,'stretched',path.path_id,path.source.image_id,fov_mm=8.,rotation_deg=24.)
    r=Reconstructor().calculate(ReconstructionRequest(path.case_id,v,path,data));s=snapshot(r,v,path.source)
    saved=SavedSurfaceMapping(s);position=r.length_mm*.31
    coords=chart(r.reslice.mapping,saved.marker_curve(position,8,r.geometry))
    center,t,_,_=r.geometry.at(position)
    np.testing.assert_allclose((s.world(coords)-center)@t,0,atol=1e-7)
    np.testing.assert_allclose(saved.marker_curve(position,8,r.geometry),r.reslice.mapping.marker_curve(position,r.fov_mm),atol=1e-7)
    assert saved.marker_curve(position,8,None)==()


@pytest.mark.parametrize('angle',[0.,37.,90.])
def test_captured_smooth_path_uses_saved_continuous_orthogonal_frame(analytical,angle):
    from piriview.vascular.smooth_support import SmoothSupport
    data,path=analytical
    t=np.linspace(0.,1.,1601)
    curve=np.asarray(path.points[0])+np.column_stack((3*np.sin(np.pi*t),2*np.sin(2*np.pi*t),20*t))
    arc=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(curve,axis=0),axis=1))]
    ids=[0,334,1040,1600];anchors=tuple(map(tuple,curve[ids]))
    support=SmoothSupport(anchors,tuple(arc[ids]),tuple(map(tuple,curve)),tuple(arc))
    path=replace(path,points=anchors,smooth=True,smooth_support=support)
    g=parameterize_path(path,.4);m=stretched_reslice(g,data,6.,.31,angle).mapping
    for fraction in (.337,.687):
        s=g.length_mm*fraction
        # Continuous frame/chord discretization on this smooth analytical curve
        # is bounded below 0.1 degrees. The physical plane residual stays exact.
        assert_plane_and_crossing(m,m.marker_curve(s,6),s,6,angle_tolerance=.1)


def test_coarse_captured_corner_keeps_actual_plane_instead_of_forcing_screen_angle(bent):
    from piriview.vascular.refinement import refine
    data,path=bent
    path=replace(path,smooth=True,smoothing_method='centripetal-catmull-rom-v1')
    path,_=refine(path,1)
    g=parameterize_path(path,.4);m=stretched_reslice(g,data,6.,.31,90).mapping
    s=g.length_mm*.337
    # This interpolation's fallback corner is unresolved by its chord samples:
    # the established continuous orthogonal frame differs from the local chord.
    # Preserve its real plane; a forced 90-degree overlay would lie off-plane.
    coords=chart(m,m.marker_curve(s,6));center,tangent,_,_=g.at(s)
    np.testing.assert_allclose((physical(m,coords)-center)@tangent,0,atol=1e-7)


def test_partial_intersection_clips_to_image_without_inventing_continuation(bent):
    data,path=bent;g=parameterize_path(path,.5);m=stretched_reslice(g,data,12.,.5,0).mapping
    s=float((g.curve_arc_mm[1]+g.curve_arc_mm[2])/2)
    c,t,_,_=g.at(s);u=m.axes[0];x=(g.curve-g.curve[0])@u
    q=float(np.interp(s,g.curve_arc_mm,m.unfolded_q));cx=float((c-g.curve[0])@u)
    rows=np.array([q-.1,q+.1]);cols=np.array([cx-.25,cx+.25])
    trace=parallel_plane_trace(m.unfolded_q,g.curve-x[:,None]*u,u,x-6,x+6,rows,cols,c,t,(q,cx))
    assert len(trace)==3
    p=np.asarray(trace);assert np.all((p>=-1e-8)&(p<=1+1e-8))
    coords=np.column_stack((q-.1+p[:,0]*.2,cx-.25+p[:,1]*.5))
    np.testing.assert_allclose((physical(m,coords)-c)@t,0,atol=1e-8)
    assert any(np.isclose(p[0],0)) and any(np.isclose(p[-1],1))
