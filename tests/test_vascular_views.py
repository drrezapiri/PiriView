"""Bounded source-bound CPR definitions, sampling, persistence and local history."""
from dataclasses import replace,asdict
import numpy as np
import pytest
from piriview.vascular.views import VesselView
from piriview.vascular.models import VascularAnnotations
from piriview.vascular.service import VascularService
from piriview.vascular.reconstruction import ReconstructionRequest,Reconstructor,effective_fov,fov_limits
from test_vascular_cpr import analytical as analytical,field


def test_new_reconstructor_uses_physical_source_intensities_and_keeps_dimensions_bounded(analytical):
    data,path=analytical
    engine=Reconstructor()
    before=data.volume.copy()
    for kind in ('straightened','orthogonal'):
        view=VesselView(2,kind,path.path_id,path.source.image_id,position_mm=8.5)
        result=engine.calculate(ReconstructionRequest('case',view,path,data))
        np.testing.assert_allclose(result.reslice.values,field(result.reslice.points_lps),rtol=1e-6,atol=2e-5)
        assert result.reslice.values.shape[0]<=769 and result.reslice.values.shape[1]<=257
        assert max(result.spacing)>0 and result.length_mm==pytest.approx(22.5)
        assert result.reslice.column_mm[-1]-result.reslice.column_mm[0]==pytest.approx(result.fov_mm)
        if kind=='straightened':
            np.testing.assert_allclose(np.diff(result.reslice.row_mm),result.spacing[0],atol=1e-10)
        else:
            _,t,_,_=next(iter(engine.geometries.values())).at(8.5)
            normal=np.cross(result.reslice.plane.row_step,result.reslice.plane.column_step)
            np.testing.assert_allclose(normal/np.linalg.norm(normal),t,atol=1e-12)
    np.testing.assert_array_equal(data.volume,before)
    assert len(engine.geometries)==1


def test_fov_limits_clamping_and_source_mismatch(analytical):
    data,path=analytical
    lo,hi,automatic=fov_limits(path.source)
    assert 0<lo<=automatic<=hi
    view=VesselView(0,'orthogonal',path.path_id,path.source.image_id,position_mm=1e5,fov_mm=1e6)
    result=Reconstructor().calculate(ReconstructionRequest('case',view,path,data))
    assert result.position_mm==result.length_mm and result.fov_mm==hi
    assert effective_fov(replace(view,fov_mm=None),path.source)==automatic
    with pytest.raises(ValueError):
        Reconstructor().calculate(ReconstructionRequest('case',replace(view,source_id='wrong'),path,data))


def test_views_share_case_history_dirty_baseline_and_path_deletion(analytical):
    _,path=analytical
    s=VascularService();s.restore(VascularAnnotations(path.case_id,(path,)));s.select(path.path_id)
    view=VesselView(1,'straightened',path.path_id,path.source.image_id)
    s.put_view(view);assert s.dirty and s.view(1)==view
    s.mark_saved();s.put_view(replace(view,fov_mm=20));assert s.dirty
    s.undo();assert s.view(1)==view and not s.dirty
    s.redo();assert s.view(1).fov_mm==20
    s.select(path.path_id);s.delete();assert not s.annotations.views
    s.undo();assert s.view(1).path_id==path.path_id
    s.remove_view(1);assert s.view(1) is None


def test_optional_invalid_views_are_removed_without_losing_paths(analytical):
    _,path=analytical
    collection=VascularAnnotations(path.case_id,(path,),views=(VesselView(0,'orthogonal','missing',path.source.image_id),))
    payload=collection.to_dict();payload['paths']=list(payload['paths']);payload['views']=list(payload['views'])
    decoded=VascularAnnotations.from_dict(payload)
    service=VascularService();service.restore(decoded)
    assert service.annotations.paths==(path,) and not service.annotations.views and not service.dirty
    payload['views']=[asdict(VesselView(0,'orthogonal',path.path_id,'unrelated')),
                      {'cell_id':2,'kind':'unknown'}]
    service.restore(VascularAnnotations.from_dict(payload))
    assert not service.annotations.views and service.annotations.paths==(path,)


@pytest.mark.parametrize('changes',[{'cell_id':4},{'kind':'unsupported'},{'position_mm':-1},
    {'position_mm':np.nan},{'fov_mm':0},{'width':0},{'zoom':0},{'pan':(np.inf,0)}])
def test_invalid_view_configuration_is_rejected(analytical,changes):
    _,path=analytical
    with pytest.raises(ValueError):replace(VesselView(0,'orthogonal',path.path_id,path.source.image_id),**changes)
