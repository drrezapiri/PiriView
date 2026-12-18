"""Shared physical geometry, optional ownership and one cross-domain history."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.measurements.models import MeasurementPlane,MeasurementView,MeasurementDisplay,DistanceAnnotation,RoiAnnotation
from piriview.measurements.service import MeasurementService
from piriview.measurements.roi import analytic_area,perimeter_mm
from piriview.project.measurements import encode_measurements,decode_measurements
from piriview.vascular.service import VascularService
from piriview.vascular.measurements import MeasurementHistoryBridge,association,needs_review,path_length,sanitize_associations
from piriview.vascular.views import VesselView
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from piriview.vascular.interpolation import INTERPOLATING_METHOD
from test_vascular_cpr import analytical as analytical


def owners(path):
    v=VascularService();v.restore(replace(v.annotations,case_id=path.case_id,paths=(path,)))
    m=MeasurementService();MeasurementHistoryBridge(v,m);v.select(path.path_id)
    return v,m


def record(path,kind='distance'):
    a=np.deg2rad(31);row=(0.,0.,.7);column=(float(1.3*np.cos(a)),float(1.3*np.sin(a)),0.)
    plane=MeasurementPlane(path.points[1],row,column,(30,40))
    view=MeasurementView('plane',0,display=MeasurementDisplay(50,400),plane=plane)
    pixels=((2,3),(5,7)) if kind=='distance' else ((2,3),(2,7),(5,7),(5,3))
    points=tuple(plane.geometry.patient_point(*p) for p in pixels)
    cls=DistanceAnnotation if kind=='distance' else RoiAnnotation
    extra={} if kind=='distance' else {'kind':kind}
    return cls('manual',path.source.image_id,'Manual',plane,points,view=view,
               association=association(path,2.),**extra)


@pytest.mark.parametrize('kind',['distance','polygon','freehand'])
def test_analytic_physical_metrics_and_serialization(analytical,kind):
    source,path=analytical;before=source.volume.copy();item=record(path,kind)
    if kind=='distance':assert item.length_mm==pytest.approx(np.hypot(3*.7,4*1.3))
    else:
        assert analytic_area(item)==pytest.approx(3*.7*4*1.3)
        assert perimeter_mm(item)==pytest.approx(2*(3*.7+4*1.3))
    assert decode_measurements(encode_measurements((item,)))==(item,)
    assert item.plane.normal @ np.array(item.plane.row_step)==pytest.approx(0,abs=1e-12)
    np.testing.assert_array_equal(source.volume,before)


def test_current_length_invariance_and_conservative_review(analytical):
    source,path=analytical;v,m=owners(path);item=record(path);m.put(item)
    expected=path_length(path)
    for kind in ('straightened','stretched','projected','orthogonal'):
        for angle in (0,31,177):
            view=VesselView(0,kind,path.path_id,path.source.image_id,fov_mm=5,rotation_deg=angle)
            Reconstructor().calculate(ReconstructionRequest(path.case_id,view,path,source))
            assert path_length(path)==expected
    v.update(name='New label',visible=False);assert not needs_review(item,v.get())
    v.update(smooth=True,smoothing_method=INTERPOLATING_METHOD);assert needs_review(item,v.get())
    assert m.get(item.annotation_id) is item
    v.undo();assert not needs_review(item,v.get(path.path_id))
    # Irregular bent geometry uses the identical physical definition as CPR.
    v.select(path.path_id);p=np.asarray(path.points[1])+(.2,.5,0)
    v.move(1,tuple(p));assert path_length(v.get())!=expected and needs_review(item,v.get())
    assert m.get(item.annotation_id)==item


def test_dependency_delete_is_one_shared_command_and_full_undo(analytical):
    _,path=analytical;v,m=owners(path);item=record(path,'polygon');m.put(item)
    general=replace(record(path),annotation_id='ordinary',association=None);m.put(general)
    saved=v.new_orthogonal(position_mm=1)
    v.assign_view(replace(saved.for_cell(0),recalled_measurement_id=item.annotation_id))
    v.assign_view(VesselView(1,'straightened',path.path_id,path.source.image_id))
    before=(v.annotations,m.records());n=len(m._undo)
    v.delete()
    assert len(m._undo)==n+1 and m.records()==(general,)
    assert not v.annotations.paths and not v.annotations.views and not v.annotations.orthogonals
    m.undo();assert (v.annotations,m.records())==before
    m.redo();assert m.records()==(general,) and not v.annotations.paths
    v.undo();assert (v.annotations,m.records())==before
    m.delete(item.annotation_id)
    assert v.view(0).recalled_measurement_id is None
    v.undo();assert m.get(item.annotation_id)==item and v.view(0).recalled_measurement_id==item.annotation_id


def test_optional_associations_visibility_and_missing_references_are_safe(analytical):
    _,path=analytical;v=VascularService();v.restore(replace(v.annotations,case_id=path.case_id,paths=(path,)));v.select(path.path_id)
    m=MeasurementService();item=record(path)
    payload=encode_measurements((item,));payload[0]['association']['position_mm']='bad'
    restored=decode_measurements(payload)[0]
    assert restored.points==item.points and restored.association is None and restored.visible
    m.restore((replace(item,association=replace(item.association,owner_id='missing')),))
    saved=v.new_orthogonal();v.assign_view(replace(saved.for_cell(0),recalled_measurement_id=item.annotation_id))
    sanitize_associations(v,m)
    assert m.get(item.annotation_id).association is None and v.view(0).recalled_measurement_id is None


def test_reconstruction_saved_plane_pixels_are_path_edit_independent(analytical):
    source,path=analytical
    ordinary=VesselView(0,'orthogonal',path.path_id,path.source.image_id,fov_mm=3,position_mm=10)
    engine=Reconstructor();original=engine.calculate(ReconstructionRequest(path.case_id,ordinary,path,source))
    plane=MeasurementPlane.from_geometry(original.reslice.plane,original.reslice.values.shape)
    frozen=replace(ordinary,recalled_measurement_id='manual')
    req=ReconstructionRequest(path.case_id,frozen,path,source,plane)
    changed=replace(path,points=(path.points[0],tuple(np.asarray(path.points[1])+(1,0,0)),path.points[-1]))
    later=replace(req,path=changed)
    assert req.key==later.key
    recalled=engine.calculate(later)
    np.testing.assert_allclose(original.reslice.values,recalled.reslice.values,equal_nan=True)
    assert MeasurementPlane.from_geometry(recalled.reslice.plane,recalled.reslice.values.shape)==plane


@pytest.mark.parametrize('fov',[2.4,6.,10.])
def test_recalled_plane_fov_regrids_without_moving_support_or_geometry(analytical,fov):
    from test_vascular_cpr import field
    from piriview.vascular.reconstruction import plane_fov_mm
    source,path=analytical;volume=source.volume.copy()
    view=VesselView(0,'orthogonal',path.path_id,path.source.image_id,fov_mm=3,position_mm=10)
    engine=Reconstructor();initial=engine.calculate(ReconstructionRequest(path.case_id,view,path,source))
    plane=MeasurementPlane.from_geometry(initial.reslice.plane,initial.reslice.values.shape)
    item=DistanceAnnotation('manual',source.dataset_id,'Diameter',plane,
        (plane.geometry.patient_point(1,1),plane.geometry.patient_point(3,3)))
    request=ReconstructionRequest(path.case_id,replace(view,fov_mm=fov,recalled_measurement_id=item.annotation_id),path,source,plane)
    result=engine.calculate(request)
    sampled=MeasurementPlane.from_geometry(result.reslice.plane,result.reslice.values.shape)
    assert sampled.coplanar(plane) and result.fov_mm==pytest.approx(fov)
    assert plane_fov_mm(sampled)==pytest.approx(fov)
    np.testing.assert_allclose(sampled.normal,plane.normal,atol=1e-12)
    np.testing.assert_allclose(sampled.geometry.patient_point(*((np.asarray(sampled.shape)-1)/2)),
        plane.geometry.patient_point(*((np.asarray(plane.shape)-1)/2)),atol=1e-12)
    assert max(sampled.shape)<=257 and min(sampled.shape)>=3
    values=result.reslice.values;valid=np.isfinite(values)
    np.testing.assert_allclose(values[valid],field(result.reslice.points_lps)[valid],atol=3e-5)
    assert item.plane==plane and item.length_mm>0
    np.testing.assert_array_equal(source.volume,volume)
    assert request.key!=replace(request,view=view).key


def test_shared_transaction_rolls_back_a_failed_dependency_update(analytical):
    _,path=analytical;v,m=owners(path);before=v.annotations
    def failed():raise ValueError('Rejected participant')
    m.register_history_peer(lambda:None,lambda _:None,failed)
    with pytest.raises(ValueError,match='Rejected'):
        m.put(record(path))
    assert m.records()==() and v.annotations==before and not m.can_undo and m._history_before is None
