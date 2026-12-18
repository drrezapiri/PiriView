"""Ordered physical correspondence, including legacy approximation and crossings."""
from dataclasses import replace
import numpy as np
import pytest
from test_vascular_cpr import analytical as analytical
from piriview.vascular.point_navigation import control_point_arc_mm
from piriview.vascular.interpolation import INTERPOLATING_METHOD
from piriview.vascular.cpr import parameterize_path


@pytest.mark.parametrize('method',['original',INTERPOLATING_METHOD,'chaikin-v1'])
def test_ordered_physical_arcs_on_oblique_anisotropic_curve(analytical,method):
    dataset,path=analytical;g=dataset.mpr_geometry;source=dataset.volume.copy()
    # Unequal physical intervals, with an independent monotone coordinate for
    # verifying the legacy parameter correspondence (not nearest-row rounding).
    points=tuple(g.patient_point(z,y,8) for z,y in ((2,4),(4,7),(6,8),(8,12),(10,13)))
    path=replace(path,points=points,smooth=method!='original',smoothing_method=method if method!='original' else 'chaikin-v1')
    curve=np.asarray(path.curve);arcs=np.r_[0,np.cumsum(np.linalg.norm(np.diff(curve,axis=0),axis=1))]
    actual=np.array([control_point_arc_mm(path,i) for i in range(len(points))])
    assert actual[0]==0 and actual[-1]==pytest.approx(arcs[-1])
    assert np.all(np.diff(actual)>0) and np.ptp(np.diff(actual))>.1
    if method=='chaikin-v1':
        # z increases exactly two voxels/anchor; corner cutting is affine.
        expected=np.interp(np.asarray(points)[:,2],curve[:,2],arcs)
        np.testing.assert_allclose(actual,expected,atol=1e-12)
    else:
        geometry=parameterize_path(path,3)
        for i,s in enumerate(actual):np.testing.assert_allclose(geometry.at(s)[0],points[i],atol=1e-10)
    assert path.points==points
    np.testing.assert_array_equal(dataset.volume,source)


@pytest.mark.parametrize('smooth',[False,True])
def test_crossing_anchors_use_order_not_nearest_branch(analytical,smooth):
    dataset,path=analytical;g=dataset.mpr_geometry
    p=tuple(g.patient_point(*v) for v in ((3,5,8),(5,8,8),(7,5,8),(5,8,8),(10,12,8)))
    path=replace(path,points=p,smooth=smooth,smoothing_method=INTERPOLATING_METHOD)
    a,b=control_point_arc_mm(path,1),control_point_arc_mm(path,3)
    assert b>a+1 and p[1]==p[3]
    np.testing.assert_allclose(parameterize_path(path,1).at(b)[0],p[3])


@pytest.mark.parametrize('index',[-1,3,True,None,1.2])
def test_invalid_selection_is_rejected(analytical,index):
    with pytest.raises(ValueError):control_point_arc_mm(analytical[1],index)
