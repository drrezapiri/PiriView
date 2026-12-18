"""Independent physical shape/locality oracles and transactional compatibility."""
from dataclasses import replace, asdict
import json
import numpy as np
import pytest
from piriview.vascular.models import PathSource, VesselPath, VascularAnnotations
from piriview.vascular.interpolation import INTERPOLATING_METHOD
from piriview.vascular.deformation import Deformation
from piriview.vascular.refinement import refine, curve_arcs, at_arc, curve_hit
from piriview.vascular.smooth_support import SHAPE_TOLERANCE_MM, SmoothSupport
from piriview.vascular.point_navigation import control_point_arcs_mm
from piriview.vascular.measurements import geometry_fingerprint, MeasurementHistoryBridge
from piriview.vascular.service import VascularService
from piriview.measurements.service import MeasurementService


SOURCE = PathSource('source', (500,500,500), (-250.,-250.,-250.), (0.,0.,1.), (0.,1.,0.), (1.,0.,0.))
GEOMETRIES = [
    ((0.,0.,0.),(40.,25.,0.),(85.,-10.,5.),(135.,20.,10.)),
    ((0.,0.,0.),(60.,0.,0.),(150.,0.,0.)),
    ((0.,0.,0.),(.011,0.,0.),(40.,1.,0.),(80.,45.,0.)),
    ((0.,0.,0.),(40.,0.,0.),(2.,1.,0.),(10.,45.,0.)),
    ((0.,0.,0.),(30.,30.,0.),(0.,30.,0.),(30.,0.,0.),(50.,40.,0.)),
    ((0.,0.,0.),(70.,20.,3.)),
    ((0.,0.,0.),(.02,.01,0.),(.04,0.,0.)),
]


def path(points=GEOMETRIES[0], method=INTERPOLATING_METHOD):
    return VesselPath('p','Vessel','case',SOURCE,points,smooth=True,smoothing_method=method)


def assert_same_shape(a, b):
    """Compare ordered dense 3-D physical samples, independently of anchor count."""
    sa, sb = curve_arcs(a), curve_arcs(b)
    assert abs(sa[-1]-sb[-1]) <= SHAPE_TOLERANCE_MM
    samples = np.linspace(0, min(sa[-1],sb[-1]), 1025)
    aa = np.column_stack([np.interp(samples, sa, np.asarray(a)[:,i]) for i in range(3)])
    bb = np.column_stack([np.interp(samples, sb, np.asarray(b)[:,i]) for i in range(3)])
    assert np.linalg.norm(aa-bb,axis=1).max() <= SHAPE_TOLERANCE_MM


@pytest.mark.parametrize('points',GEOMETRIES)
@pytest.mark.parametrize('method',[INTERPOLATING_METHOD,'chaikin-v1'])
@pytest.mark.parametrize('endpoint',[False,True])
def test_refinement_preserves_ordered_displayed_shape_length_and_original_anchors(points,method,endpoint):
    old=path(points,method);index=0 if endpoint else len(points)//2
    refined,selected=refine(old,index)
    assert_same_shape(old.curve,refined.curve)
    assert refined.points[selected]==old.points[index]
    assert refined.path_id==old.path_id and refined.smoothing_method==old.smoothing_method
    assert len(old.points) <= len(refined.points) <= len(old.points)+6
    assert all(p in refined.points for p in old.points)
    indices=[refined.points.index(p) for p in old.points]
    assert indices==sorted(indices)
    if len(old.points)==3 and curve_arcs(old.curve)[-1]<.1:
        assert refined.points==old.points


def test_real_safety_branch_jump_reproduced_then_removed_and_precise_support_is_local():
    points=((26.27928278,-24.55941631,-14.26682095),(31.25031629,4.6014679,-22.1733786),
        (25.2395098,15.26646048,-42.36353049),(11.78376622,14.38227925,-39.13003247),
        (25.914137,-8.95392507,-59.50515849))
    old=path(points);p=list(old.points);p[3]=tuple(np.asarray(p[3])+(0,.1,0))
    naive=replace(old,points=tuple(p))
    assert np.linalg.norm(np.asarray(naive.curve)-old.curve,axis=1).max()>4.
    edit=Deformation.begin(old,3,refine=True)
    changed=edit.displaced((0,.1,0))
    delta=np.asarray(changed.curve)-edit.path.curve
    # A convex local displacement field cannot amplify the dragged displacement.
    assert np.linalg.norm(delta,axis=1).max() <= .1+1e-12
    knots=np.asarray(edit.path.smooth_support.knots_mm)
    stations=np.asarray(edit.path.smooth_support.stations_mm)
    index=edit.index
    outside=(stations<=knots[index-1])|(stations>=knots[index+1])
    np.testing.assert_array_equal(delta[outside],np.zeros((sum(outside),3)))
    assert knots[index]-knots[index-1]<=7.5 and knots[index+1]-knots[index]<=7.5
    assert_same_shape(old.curve,edit.path.curve)


def test_straight_regions_need_fewer_handles_than_curved_regions_and_already_dense_is_unchanged():
    straight=path(GEOMETRIES[1]);a,ia=refine(straight,1)
    curved=path();b,ib=refine(curved,1)
    aa=control_point_arcs_mm(a);bb=control_point_arcs_mm(b)
    assert aa[ia]-aa[ia-1]==pytest.approx(10.)
    assert bb[ib]-bb[ib-1]==pytest.approx(5.)
    dense=path(tuple((float(i),float(i%2),0.) for i in range(12)))
    refined,_=refine(dense,5);assert refined.points==dense.points


@pytest.mark.parametrize('method',[INTERPOLATING_METHOD,'chaikin-v1'])
@pytest.mark.parametrize('flexible',[False,True])
def test_curve_handle_fixed_weights_and_no_repeated_point_or_support_multiplication(method,flexible):
    old=path(method=method);arcs=control_point_arcs_mm(old);center=float((arcs[1]+arcs[2])/2)
    edit=Deformation.begin(old,None,flexible,18.,refine=True,arc_mm=center)
    assert len(old.points)<len(edit.path.points)<=len(old.points)+9
    np.testing.assert_allclose(edit.path.points[edit.index],at_arc(old.curve,curve_arcs(old.curve),center),atol=1e-10)
    changed=edit.displaced((0,1,2))
    np.testing.assert_allclose(np.asarray(changed.points)-edit.path.points,np.asarray(edit.weights)[:,None]*(0,1,2),atol=1e-12)
    np.testing.assert_allclose(edit.arcs,control_point_arcs_mm(edit.path),atol=1e-10)
    count=len(changed.points);support=changed.smooth_support
    for i in range(20):
        again=Deformation.begin(changed,edit.index,flexible,18.,refine=True)
        assert again.path is changed and again.path.smooth_support is support
        changed=again.displaced((0,.01*(-1)**i,0))
        assert len(changed.points)==count
    displacement=np.asarray(changed.curve)-edit.path.curve
    assert np.max(np.linalg.norm(displacement,axis=1)) <= np.sqrt(5)+.02


@pytest.mark.parametrize('shared',[False,True])
@pytest.mark.parametrize('finish',['cancel','stationary','return','commit'])
def test_refinement_is_one_atomic_transaction_with_exact_cancel_noop_and_redo(shared,finish):
    old=path();s=VascularService();s.restore(VascularAnnotations('case',(old,)));s.select('p');s.select_point(1)
    if shared:MeasurementHistoryBridge(s,MeasurementService())
    # Preserve an existing Redo entry through canceled/no-op refinement.
    s.move(2,(85.,-9.,5.));s.undo();s.select('p');s.select_point(1)
    assert s.can_redo
    edit=Deformation.begin(old,1,True,18.,refine=True)
    original=s.annotations;s.begin_edit();s.preview_deformation(edit,(0,0,0))
    assert len(s.get().points)>len(old.points) and not s.can_undo
    if finish in ('cancel','return','commit'):s.preview_deformation(edit,(0,1,0))
    if finish=='return':s.preview_deformation(edit,(0,0,0))
    s.end_edit(finish=='cancel')
    if finish!='commit':
        assert s.annotations==original and not s.dirty and s.can_redo and not s.can_undo
        assert s.selected_point==1
    else:
        final=s.annotations;assert s.can_undo and not s.can_redo and len(s._undo)==1
        assert s.selected_point==edit.index
        s.undo();assert s.annotations==original and not s.dirty
        s.redo();assert s.annotations==final
        restored=VascularAnnotations.from_dict(json.loads(json.dumps(final.to_dict())))
        assert restored==final and restored.paths[0].curve==final.paths[0].curve


def test_legacy_schema_and_measurement_fingerprints_do_not_change_until_an_edit():
    old=path(method='chaikin-v1');before=geometry_fingerprint(old)
    payload=VascularAnnotations('case',(old,)).to_dict();payload['schema_version']=8
    for p in payload['paths']:p.pop('smooth_support')
    restored=VascularAnnotations.from_dict(json.loads(json.dumps(payload)))
    assert restored.paths==(old,) and geometry_fingerprint(restored.paths[0])==before
    edit=Deformation.begin(old,1,refine=True);new=edit.displaced((0,1,0))
    assert geometry_fingerprint(new)!=before
    assert new.smoothing_method=='chaikin-v1' and old.smooth_support is None
    s=VascularService();s.restore(VascularAnnotations('case',(new,)));s.select('p')
    s.smooth();assert s.get().smooth_support is None and s.get().smoothing_method==INTERPOLATING_METHOD
    s.undo();assert s.annotations.paths==(new,)
    s.select('p');s.update(smooth=False);assert s.get().curve==new.points and s.get().smooth_support is None


@pytest.mark.parametrize('method',[INTERPOLATING_METHOD,'chaikin-v1'])
def test_manual_ordered_insert_delete_and_endpoints_remain_usable_after_refinement(method):
    edit=Deformation.begin(path(method=method),1,refine=True);new=edit.displaced((0,1,0))
    s=VascularService();s.restore(VascularAnnotations('case',(new,)));s.select('p')
    insertion=tuple((np.asarray(new.points[2])+new.points[3])/2+(0,1,0))
    s.insert(2,insertion);inserted=s.get();assert inserted.points[3]==insertion
    arcs=control_point_arcs_mm(inserted)
    np.testing.assert_allclose(at_arc(inserted.curve,curve_arcs(inserted.curve),arcs[3]),insertion,atol=1e-6)
    s.select_point(3);s.delete_point();assert s.get().points==new.points
    s.select_point(0);s.delete_point();assert s.get().points==new.points[1:]
    assert s.get().curve[0]==s.get().points[0]
    s.select_point(len(s.get().points)-1);s.delete_point();assert s.get().points==new.points[1:-1]
    assert s.get().curve[-1]==s.get().points[-1]
    s.insert(len(s.get().points)-1,(160.,30.,10.));assert s.get().curve[-1]==(160.,30.,10.)


@pytest.mark.parametrize('damage',['version','anchors','knots_mm','stations_mm'])
def test_invalid_refinement_payload_is_rejected(damage):
    refined,_=refine(path(),1);data=asdict(refined.smooth_support)
    if damage=='version':data[damage]=2
    elif damage=='anchors':data[damage]=((float('nan'),0,0),)*2
    else:data[damage]=(0.,0.)
    with pytest.raises(ValueError):SmoothSupport.from_dict(data)


def test_support_cannot_use_arbitrary_parameter_indices_as_physical_arc():
    refined,_=refine(path(),1);data=asdict(refined.smooth_support)
    data['knots_mm']=tuple(2*s for s in data['knots_mm'])
    data['stations_mm']=tuple(2*s for s in data['stations_mm'])
    with pytest.raises(ValueError,match='physical arc'):SmoothSupport.from_dict(data)


def test_ambiguous_curve_hits_refuse_another_branch_and_adjacent_chords_remain_ordered():
    a=(0,(-10.,0.),(0.,0.),0.,10.);b=(1,(0.,0.),(10.,0.),10.,20.)
    assert curve_hit((a,b),(1,1))==pytest.approx(11.)
    assert curve_hit((a,b),(1,20)) is None
    crossing=(5,(0.,-10.),(0.,10.),100.,120.)
    with pytest.raises(ValueError,match='ambiguous'):curve_hit((a,b,crossing),(0,0))


def test_invalid_curve_location_and_candidate_never_mutate_service():
    old=path();s=VascularService();s.restore(VascularAnnotations('case',(old,)));s.select('p')
    for arc in (-1,float('nan'),1e9):
        with pytest.raises(ValueError):Deformation.begin(old,None,refine=True,arc_mm=arc)
        assert s.get() is old and not s.dirty
    edit=Deformation.begin(old,1,refine=True);s.begin_edit();s.preview_deformation(edit,(0,1,0));before=s.annotations
    for delta in ((1e9,0,0),(0,float('nan'),0)):
        with pytest.raises(ValueError):s.preview_deformation(edit,delta)
        assert s.annotations==before
    s.end_edit(True);assert s.get()==old


def test_cpr_geometry_keys_include_captured_shape_even_with_unchanged_anchors():
    from piriview.vascular.reconstruction import ReconstructionRequest
    from piriview.vascular.views import VesselView
    old=path();refined,_=refine(old,1)
    # Explicit Smooth recomputes the spline through the same refined anchors.
    refit=replace(refined,smooth_support=None)
    view=VesselView(0,'straightened','p','source')
    a=ReconstructionRequest('case',view,refined,None)
    b=ReconstructionRequest('case',view,refit,None)
    assert refined.points==refit.points and a.geometry_key!=b.geometry_key
    assert geometry_fingerprint(refined)!=geometry_fingerprint(refit)


def test_straight_to_curved_edit_reuses_established_handles_with_hysteresis():
    old=path(((0.,0.,0.),(20.,0.,0.),(40.,0.,0.)),method='chaikin-v1')
    edit=Deformation.begin(old,1,refine=True);changed=edit.displaced((0,1,0))
    count=len(changed.points)
    for _ in range(20):
        again=Deformation.begin(changed,edit.index,refine=True)
        assert again.path is changed and len(again.path.points)==count
        changed=again.displaced((0,.01,0))


@pytest.mark.parametrize('radius',[1.5,18.,None])
def test_flexible_boundary_caps_prevent_long_sparse_curve_tails_outside_radius(radius):
    edit=Deformation.begin(path(),1,True,radius,refine=True)
    moved=edit.displaced((0,1,0));support=edit.path.smooth_support
    center=edit.arcs[edit.index];stations=np.asarray(support.stations_mm)
    displacement=np.asarray(moved.curve)-edit.path.curve
    outside=abs(stations-center)>edit.radius_mm+1e-8
    assert outside.any()
    np.testing.assert_allclose(displacement[outside],0,atol=1e-12)
    # Both the controls and hidden curve stations are reused after modest moves.
    modest=edit.displaced((0,.1,0))
    again=Deformation.begin(modest,edit.index,True,radius,refine=True)
    assert len(again.path.points)==len(edit.path.points)
    assert again.path.smooth_support is support


def test_format_41_migration_is_shape_neutral_and_refined_data_cannot_be_mislabeled_legacy():
    from piriview.project.migrations import migrate_project_dict
    # The migration owns only its versioned vascular field, with all other
    # project members preserved byte-for-byte after normal JSON normalization.
    old=path();legacy={'project_format_version':41,'vascular_annotations':VascularAnnotations('case',(old,)).to_dict(),
        'unrelated':{'settings':[1,2,3]}}
    legacy['vascular_annotations']['schema_version']=8
    legacy['vascular_annotations']['paths'][0].pop('smooth_support')
    restored=migrate_project_dict(legacy)
    assert restored['project_format_version']==46
    assert restored['unrelated']==legacy['unrelated']
    assert VascularAnnotations.from_dict(restored['vascular_annotations']).paths==(old,)
    refined,_=refine(old,1)
    legacy['vascular_annotations']=VascularAnnotations('case',(refined,)).to_dict()
    with pytest.raises(ValueError,match='format 42'):migrate_project_dict(legacy)
