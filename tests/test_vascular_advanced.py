"""VASC-06 physical rotation, independent definitions and backwards compatibility."""
import json
from dataclasses import asdict,replace
import numpy as np
import pytest
from piriview.vascular.cpr import parameterize_path,straightened_reslice,arc_length_mm
from piriview.vascular.models import VascularAnnotations
from piriview.vascular.service import VascularService
from piriview.vascular.views import VesselView,MARKER_COLORS
from piriview.vascular.reconstruction import Reconstructor,ReconstructionRequest
from test_vascular_cpr import analytical as analytical,field


def owner(path):
    service=VascularService();service.restore(VascularAnnotations(path.case_id,(path,)));service.select(path.path_id)
    return service


@pytest.mark.parametrize('angle',[0,5,90,180,275,360,-5])
def test_rotation_samples_physical_plane_and_linear_field(analytical,angle):
    data,path=analytical;geometry=parameterize_path(path,.8)
    original=data.volume.copy();points=path.points
    reslice=straightened_reslice(geometry,data,4.,.5,angle)
    radians=np.deg2rad(angle%360)
    direction=np.cos(radians)*geometry.normals+np.sin(radians)*geometry.binormals
    expected=geometry.centers[:,None]+reslice.column_mm[None,:,None]*direction[:,None]
    np.testing.assert_allclose(reslice.points_lps,expected,atol=1e-12)
    np.testing.assert_allclose(reslice.values,field(expected),rtol=1e-6,atol=2e-5)
    np.testing.assert_array_equal(data.volume,original);assert path.points==points


def test_rotation_invalidation_and_orthogonal_independence(analytical):
    data,path=analytical;engine=Reconstructor()
    view=VesselView(0,'straightened',path.path_id,path.source.image_id)
    first=ReconstructionRequest(path.case_id,view,path,data)
    rotated=replace(first,view=replace(view,rotation_deg=90))
    assert first.key!=rotated.key
    a=engine.calculate(first);b=engine.calculate(rotated)
    assert not np.allclose(a.reslice.points_lps,b.reslice.points_lps)
    assert len(engine.geometries)==1
    orthogonal=replace(view,kind='orthogonal',position_mm=6)
    c=ReconstructionRequest(path.case_id,orthogonal,path,data)
    d=replace(c,view=replace(orthogonal,rotation_deg=90))
    assert c.key==d.key
    np.testing.assert_array_equal(engine.calculate(c).reslice.values,engine.calculate(d).reslice.values)


def test_saved_definitions_independent_of_cells_and_history(analytical):
    _,path=analytical;s=owner(path)
    saved=[s.new_orthogonal() for _ in range(7)]
    assert len({o.view_id for o in saved})==7 and not s.annotations.views
    assert saved[0].position_mm==pytest.approx(arc_length_mm(path)/2)
    s.assign_view(saved[0].for_cell(0));s.assign_view(saved[1].for_cell(1))
    s.assign_view(saved[0].for_cell(2))
    assert s.view(0) is None and len(s.annotations.orthogonals)==7
    s.remove_view(2);assert s.orthogonal(saved[0].view_id)==saved[0]
    s.put_orthogonal(replace(saved[0],name='Renamed',marker_visible=False,marker_color=MARKER_COLORS[3],position_mm=4))
    assert s.orthogonal(saved[0].view_id).name=='Renamed'
    s.mark_saved();baseline=s.annotations
    s.begin_edit()
    for position in (2.,3.,4.,5.):s.put_orthogonal(replace(s.orthogonal(saved[0].view_id),position_mm=position))
    s.end_edit();s.undo();assert s.annotations==baseline and not s.dirty
    s.redo();assert s.orthogonal(saved[0].view_id).position_mm==5
    s.select(path.path_id);s.delete();assert not s.annotations.paths and not s.annotations.orthogonals and not s.annotations.views
    s.undo();assert len(s.annotations.orthogonals)==7 and len(s.annotations.views)==1


def test_saved_source_identity_rename_and_hidden_position_clamping(analytical):
    _,path=analytical;s=owner(path);a=s.new_orthogonal();s.assign_view(a.for_cell(0))
    s.put_orthogonal(replace(a,position_mm=arc_length_mm(path)))
    s.update(name='Parent renamed');assert s.orthogonal(a.view_id).path_id==path.path_id
    s.update(points=(path.points[0],path.points[1]))
    assert s.orthogonal(a.view_id).position_mm==pytest.approx(arc_length_mm(s.get()))
    assert s.view(0).position_mm==s.orthogonal(a.view_id).position_mm


def test_schema2_migration_and_schema3_roundtrip_do_not_invent_views(analytical):
    _,path=analytical
    legacy={'schema_version':2,'case_id':path.case_id,'paths':[asdict(path)],'views':[
        asdict(VesselView(2,'orthogonal',path.path_id,path.source.image_id,position_mm=7,fov_mm=9))]}
    # Old payload has no VASC-06 fields.
    for view in legacy['views']:
        view.pop('rotation_deg');view.pop('orthogonal_id')
    a=VascularAnnotations.from_dict(json.loads(json.dumps(legacy)))
    b=VascularAnnotations.from_dict(json.loads(json.dumps(legacy)))
    assert a==b and len(a.orthogonals)==1 and a.views[0].orthogonal_id==a.orthogonals[0].view_id
    assert a.orthogonals[0].position_mm==7 and a.orthogonals[0].fov_mm==9
    assert VascularAnnotations.from_dict(json.loads(json.dumps(a.to_dict())))==a
    legacy['views']=[];assert not VascularAnnotations.from_dict(json.loads(json.dumps(legacy))).orthogonals


def test_malformed_optional_saved_records_and_references_are_safe(analytical):
    _,path=analytical;s=owner(path);saved=s.new_orthogonal();s.assign_view(saved.for_cell(0))
    payload=json.loads(json.dumps(s.annotations.to_dict()))
    payload['orthogonals'].extend([{'view_id':'bad'},dict(payload['orthogonals'][0],view_id='wrong',path_id='missing')])
    payload['views'].append(dict(payload['views'][0],cell_id=1,orthogonal_id='absent'))
    payload['views'].append(dict(payload['views'][0],cell_id=2))
    s.restore(VascularAnnotations.from_dict(payload))
    assert len(s.annotations.paths)==1 and len(s.annotations.views)==1 and len(s.annotations.orthogonals)==1
