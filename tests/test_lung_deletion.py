"""Targeted irreversible deletion, stale review and preservation of other owners."""
from dataclasses import replace
from threading import Event
import json
import pytest
from piriview.app import lung_results,lung_packages
from piriview.segmentation.lung_packages import calculate
from piriview.segmentation.packages import PackageLibrary,ProcessingPackage as Package,PackageStep as Step
from piriview.segmentation.models import SegmentAssociation
from test_lung_packages import scene


def processed(tmp_path):
    c,job=scene(tmp_path)
    result=calculate(job.request,Event(),lambda *a:None)
    lung_packages.publish(c,job,result)
    return c,job,result


def test_delete_package_atomic_stale_missing_and_locked(tmp_path,monkeypatch):
    library=PackageLibrary(tmp_path/'packages.json')
    p=Package('p','One',(Step('close'),));q=replace(p,package_id='q',name='Two')
    library.save(p);library.save(q)
    before=library.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr('piriview.segmentation.packages.os.replace',lambda *a:(_ for _ in ()).throw(OSError('disk failure')))
        with pytest.raises(OSError):library.delete('p',expected=p)
    assert library.path.read_bytes()==before and list(tmp_path.iterdir())==[library.path]
    lock=library.path.with_suffix('.json.lock');lock.touch()
    with pytest.raises(ValueError,match='locked'):library.delete('p',expected=p)
    lock.unlink()
    changed=replace(p,name='Changed');library.save(changed,expected=p)
    with pytest.raises(ValueError,match='changed'):library.delete('p',expected=p)
    library.delete('p',expected=changed)
    assert PackageLibrary(library.path).load()==(q,)
    with pytest.raises(ValueError,match='deleted'):library.delete('p',expected=changed)
    with pytest.raises(ValueError):library.delete('wrong',expected=q)
    assert library.load()==(q,)


def test_result_deletion_keeps_unrelated_undo_redo_and_roundtrip(tmp_path):
    c,job,result=processed(tmp_path);service=c.segmentation
    second_job=lung_packages.capture(c,job.request.source.fusion_id,job.request.original.segmentation_id,job.request.package)
    second=calculate(second_job.request,Event(),lambda *a:None);lung_packages.publish(c,second_job,second)
    original=job.request.original
    service.update_label((original.segmentation_id,1),name='Original edit')
    service.update_label((result.segmentation_id,1),name='Deleted edit')
    service.update_label((second.segmentation_id,1),name='Other edit');service.history()
    service.select((result.segmentation_id,1))
    before={m.segmentation_id:m for m in service.maps() if m.segmentation_id!=result.segmentation_id}
    review=lung_results.review_deletion(c,job.request.source.fusion_id,result.segmentation_id)
    lung_results.delete_result(c,review)
    assert service.selected is None and result.segmentation_id not in {m.segmentation_id for m in service.maps()}
    assert all(service.get(i) is m for i,m in before.items())
    assert service.can_undo and service.can_redo
    service.history();assert service.label((original.segmentation_id,1))[1].name=='Perfusion defect'
    service.history(True);assert service.label((original.segmentation_id,1))[1].name=='Original edit'
    service.history(True);assert service.label((second.segmentation_id,1))[1].name=='Other edit'
    from test_project import save,reload_into
    from test_file_import import controller
    from piriview.core.workspace import WorkspacePresentation,CollageLayout
    path=tmp_path/'deleted.piriview';save(c,path,WorkspacePresentation(layout=CollageLayout.ONE_PLUS_TWO.value))
    fresh=controller();reload_into(fresh,path)
    assert {m.segmentation_id for m in fresh.segmentation.maps()}==set(before)
    assert result.segmentation_id not in {r.segmentation_id for r in lung_results.results(fresh,job.request.source.fusion_id)}
    assert fresh.segmentation.get(second.segmentation_id).association==second.association


@pytest.mark.parametrize('protection',['original','anatomy','missing','locked','readonly','permission','draft','stroke','stale','generation','association','dependent'])
def test_result_deletion_guards_are_atomic(tmp_path,monkeypatch,protection):
    c,job,result=processed(tmp_path);s=c.segmentation;fusion=job.request.source.fusion_id
    review=lung_results.review_deletion(c,fusion,result.segmentation_id)
    identity=result.segmentation_id
    if protection=='original':identity=job.request.original.segmentation_id
    if protection=='anatomy':identity=job.request.source.mask.segmentation_id
    if protection=='missing':identity='seg:missing'
    if protection=='locked':s.update_label((identity,2),locked=True)
    if protection=='readonly':s.set_read_only_masks((identity,))
    if protection=='permission':monkeypatch.setattr(c,'annotations_editable',lambda:False)
    if protection=='draft':s.set_contour_draft(object())
    if protection=='stroke':monkeypatch.setattr(type(s),'stroke',property(lambda _:object()))
    if protection=='stale':s.update_label((identity,1),name='Changed after confirmation')
    if protection=='generation':monkeypatch.setattr(c.navigation,'presentation_generation',review.generation+1)
    if protection=='association':s.set_associations(identity,(SegmentAssociation(job.request.source.background.dataset_id),))
    if protection=='dependent':
        record=json.loads(result.association.split(': ',1)[1]);record['source_segmentation_id']=identity
        dependent=replace(result,segmentation_id='seg:dependent',association='PiriView Lung result: '+json.dumps(record))
        s.add_snapshots((dependent,),expected_revision=s.revision)
    before=s.maps();revision=s.revision
    with pytest.raises((ValueError,KeyError)):
        if identity!=result.segmentation_id:lung_results.review_deletion(c,fusion,identity)
        else:lung_results.delete_result(c,review)
    assert s.maps()==before and s.revision==revision


def test_service_rejects_native_grid_dependents_and_compound_history(tmp_path):
    from piriview.segmentation.editing import AcceptedPredictionAction
    c,job,result=processed(tmp_path);s=c.segmentation
    dependent=replace(result,segmentation_id='seg:grid-dependent',target_dataset_id=result.native_view_id,
                      associations=(SegmentAssociation(result.native_view_id),))
    s.add_snapshots((dependent,),expected_revision=s.revision)
    with pytest.raises(ValueError,match='depends'):s.delete_segmentation(result.segmentation_id,expected_revision=s.revision)
    s.delete_segmentation(dependent.segmentation_id,expected_revision=s.revision)
    # Simulate a compound owner action: it must never be partly discarded.
    s._undo.append(AcceptedPredictionAction((result,job.request.original),None,None))
    with pytest.raises(ValueError,match='compound'):s.delete_segmentation(result.segmentation_id,expected_revision=s.revision)
    assert s.get(result.segmentation_id) is result


@pytest.mark.parametrize('dependency',['scene','path','masked_volume','native_canvas'])
def test_live_owner_dependencies_block_result_deletion(tmp_path,monkeypatch,dependency):
    from types import SimpleNamespace
    c,job,result=processed(tmp_path);identity=result.segmentation_id
    if dependency=='scene':
        state=c.three_d.default_state(c.imaging,c.segmentation,identity)
        c.three_d.set_state(state,c.imaging,c.segmentation)
    elif dependency=='path':
        monkeypatch.setattr(c.vascular,'annotations',SimpleNamespace(paths=(SimpleNamespace(
            segmentation_origin=SimpleNamespace(segmentation_id=identity)),)))
    else:
        original_series=c.imaging.series;original_loaded=c.imaging.loaded_dataset
        extra=result.native_view_id if dependency=='native_canvas' else 'dependent-masked-image'
        monkeypatch.setattr(c.imaging,'series',lambda:(*original_series(),SimpleNamespace(dataset_id=extra)))
        monkeypatch.setattr(c.imaging,'loaded_dataset',lambda i:SimpleNamespace(masked_metadata={'segmentation_id':identity})
                            if i==extra else original_loaded(i))
    before=c.segmentation.maps()
    with pytest.raises(ValueError,match='scene|vessel path|masked volume|native image canvas'):
        lung_results.review_deletion(c,job.request.source.fusion_id,identity)
    assert c.segmentation.maps()==before
