"""Physical drag snapshots: independent numerical, history and safety oracles."""
from dataclasses import replace
import json
import numpy as np
import pytest
from piriview.vascular.models import VesselPath,PathSource,VascularAnnotations
from piriview.vascular.deformation import Deformation,automatic_radius,radius_limits
from piriview.vascular.service import VascularService
from piriview.vascular.measurements import MeasurementHistoryBridge
from piriview.measurements.service import MeasurementService
from piriview.vascular.point_navigation import control_point_arcs_mm


@pytest.fixture
def path():
    source=PathSource('source',(300,300,300),(-100.,-100.,-100.),(0.,0.,1.),(0.,1.,0.),(1.,0.,0.))
    return VesselPath('p','Path','case',source,tuple((float(x),0.,0.) for x in (0,1,3,6,10,15,21,28,36)))


def test_falloff_full_anchor_exact_outside_and_physical_uneven_spacing(path):
    edit=Deformation.begin(path,3,True,9.)
    displacement=np.array((0.,6.,8.));new=edit.displaced(displacement)
    weights=np.asarray(edit.weights)
    np.testing.assert_allclose(np.asarray(new.points)-path.points,weights[:,None]*displacement)
    assert new.points[3]==(6.,6.,8.)
    assert weights[2]>weights[1]>weights[0]>0
    assert weights[4]>0 and weights[5]==0 and weights[6]==0
    assert new.points[5:]==path.points[5:]
    # Independent quintic oracle at physical separation 3/9, not point index.
    t=3/9;assert weights[2]==pytest.approx(1-10*t**3+15*t**4-6*t**5)


@pytest.mark.parametrize('index',[0,1,4,7,8])
def test_automatic_radius_available_neighbors_and_endpoints(path,index):
    edit=Deformation.begin(path,index,True)
    assert edit.weights[index]==1 and edit.radius_mm>0
    assert np.count_nonzero(edit.weights)>=min(4,len(path.points))
    if index==0:assert all(w>0 for w in edit.weights[:4])
    if index==8:assert all(w>0 for w in edit.weights[-4:])
    new=edit.displaced((0,1,0));assert new.points[index][1]==1


def test_radius_physical_dense_sparse_two_point_and_degenerate_inputs(path):
    assert automatic_radius((0.,1.,2.,3.,4.,5.,6.),3)==pytest.approx(3.6)
    assert automatic_radius((0.,10.,20.,30.,40.,50.,60.),3)==pytest.approx(36.)
    assert automatic_radius((0.,0.),0)==.001
    two=replace(path,points=(path.points[0],path.points[1]))
    edit=Deformation.begin(two,0,True)
    assert 0<edit.weights[1]<1 and edit.displaced((0,2,0)).points[0]==(0.,2.,0.)
    lo,hi=radius_limits(two);assert 0<lo<hi
    for a in ((0,float('nan')),(1,0)):
        with pytest.raises(ValueError):automatic_radius(a,0)


@pytest.mark.parametrize('smooth,method',[(False,'chaikin-v1'),(True,'chaikin-v1'),(True,'centripetal-catmull-rom-v1')])
def test_weights_use_represented_arc_and_remain_fixed(path,smooth,method):
    from piriview.vascular.interpolation import INTERPOLATING_METHOD
    method=INTERPOLATING_METHOD if 'catmull' in method else method
    bent=replace(path,points=tuple((p[0],float(i%3)*3,0.) for i,p in enumerate(path.points)),smooth=smooth,smoothing_method=method)
    edit=Deformation.begin(bent,3,True,15.)
    np.testing.assert_array_equal(edit.arcs,control_point_arcs_mm(bent))
    first=edit.displaced((0,20,0));second=edit.displaced((0,2,0))
    np.testing.assert_allclose(np.asarray(second.points)-bent.points,np.asarray(edit.weights)[:,None]*(0,2,0))
    assert second!=first and edit.path is bent
    assert edit.displaced((0,0,0))==bent


@pytest.mark.parametrize('shared',[False,True])
def test_atomic_history_cancel_noop_and_roundtrip(path,shared):
    s=VascularService();s.restore(VascularAnnotations('case',(path,)));s.select(path.path_id)
    if shared:MeasurementHistoryBridge(s,MeasurementService())
    baseline=s.annotations;edit=Deformation.begin(path,3,True,20.)
    s.begin_edit()
    for delta in ((0,3,0),(0,6,0),(0,8,0)):s.preview_deformation(edit,delta)
    assert not s._undo and s.dirty
    s.end_edit();changed=s.annotations;assert len(s._undo)==1
    s.undo();assert s.annotations==baseline and not s.dirty
    s.redo();assert s.annotations==changed
    s.select(path.path_id);count=len(s._undo);s.begin_edit();edit=Deformation.begin(s.get(),3,True)
    s.preview_deformation(edit,(0,2,0));s.end_edit(True)
    assert s.annotations==changed and len(s._undo)==count
    s.begin_edit();s.preview_deformation(edit,(0,0,0));s.end_edit();assert len(s._undo)==count
    restored=VascularAnnotations.from_dict(json.loads(json.dumps(s.annotations.to_dict())))
    assert restored==changed and restored.paths[0].path_id==path.path_id


def test_precise_large_valid_motion_and_invalid_geometry_never_published(path):
    s=VascularService();s.restore(VascularAnnotations('case',(path,)));s.select(path.path_id);s.begin_edit()
    edit=Deformation.begin(path,3)
    s.preview_deformation(edit,(30,70,90));assert s.get().points[3]==(36.,70.,90.)
    assert s.get().points[:3]==path.points[:3] and s.get().points[4:]==path.points[4:]
    valid=s.annotations
    for delta in ((0,float('nan'),0),(1e20,0,0),(float('inf'),0,0),(-3,0,0)):
        with pytest.raises(ValueError):s.preview_deformation(edit,delta)
        assert s.annotations==valid
    s.end_edit(True);assert s.annotations.paths==(path,)
    with pytest.raises(ValueError):replace(path,points=(path.points[0],path.points[0]))
    for radius in (float('nan'),float('inf'),0,-1):
        with pytest.raises(ValueError):Deformation.begin(path,3,True,radius)


def test_canceled_and_return_to_origin_gestures_preserve_redo(path):
    s=VascularService();s.restore(VascularAnnotations('case',(path,)));s.select(path.path_id)
    s.move(2,(3.,1.,0.));s.undo();assert s.can_redo
    s.select(path.path_id);edit=Deformation.begin(path,3,True)
    s.begin_edit();s.preview_deformation(edit,(0,2,0));s.end_edit(True)
    assert s.can_redo and not s.can_undo and not s.dirty
    s.begin_edit();s.preview_deformation(edit,(0,2,0));s.preview_deformation(edit,(0,0,0));s.end_edit()
    assert s.can_redo and not s.can_undo and not s.dirty
