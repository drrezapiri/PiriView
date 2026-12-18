"""Native volumetric fraction, stable roles, source eligibility and Statistics agreement."""
from dataclasses import replace
from threading import Event
import json
import numpy as np
import pytest
from piriview.core.snapshots import QuantitativeSnapshot, immutable_array
from piriview.core.cancellation import ComputationCancelled
from piriview.segmentation import perfusion_fraction as numerical
from piriview.segmentation.models import SegmentLabel
from piriview.app import lung_quick, lung_results, lung_packages
from piriview.segmentation.lung_packages import calculate as process
from piriview.quantification import Grid, VolumeSpec, VolumeInputs, MetricRequest, calculate
from test_lung_perfusion import masked_scene
from test_lung_results import generated
from test_lung_packages import scene


def snapshot(values, affine):
    return QuantitativeSnapshot('seg:test', 1, immutable_array(values), tuple(float(v) for v in affine.flat), 'image', 'Test')


@pytest.mark.parametrize('fraction',[0, .25, .5, 1])
@pytest.mark.parametrize('affine',[np.eye(4),np.diag([2.,3.,4.,1.]),
    np.array([[0.,-3.,0.,8.],[2.,0.,0.,9.],[0.,0.,4.,10.],[0.,0.,0.,1.]])])
def test_fraction_native_physical_volumes_match_statistics(fraction,affine):
    values=np.array([1]*int(4*fraction)+[2]*int(4*(1-fraction))+[0,0,7,0],np.uint8).reshape(2,2,2)
    s=snapshot(values,affine);before=s.values.copy()
    r=numerical.calculate(s,(1,2),Event())
    grid=Grid(s.values.shape,s.affine)
    volumes=[]
    for value in (1,2):
        spec=VolumeSpec('region',value,metrics=(MetricRequest('volume_mm3'),))
        volumes.append(calculate(spec,VolumeInputs(s.values,grid)).metric('volume_mm3').value)
    assert (r.defect_mm3,r.normal_mm3)==pytest.approx(volumes)
    assert r.percent==pytest.approx(100*fraction)
    assert r.percent==pytest.approx(100*volumes[0]/sum(volumes))
    np.testing.assert_array_equal(s.values,before)
    assert not s.values.flags.writeable


@pytest.mark.parametrize('affine',[np.zeros((4,4)),np.diag([np.nan,1,1,1]),np.diag([1,1,1,2]),np.diag([np.inf,1,1,1])])
def test_invalid_geometry(affine):
    with pytest.raises(ValueError):numerical.calculate(snapshot(np.ones((2,2,2),np.uint8),affine),(1,2),Event())


def test_empty_integer_and_cancel_guards(monkeypatch):
    with pytest.raises(ValueError,match='No classified'):numerical.calculate(snapshot(np.zeros((2,2,2),np.uint8),np.eye(4)),(1,2),Event())
    with pytest.raises(ValueError,match='integer'):numerical.calculate(snapshot(np.ones((2,2,2),float),np.eye(4)),(1,2),Event())
    s=snapshot(np.ones((2,2,2),np.uint8),np.eye(4));cancel=Event();cancel.set()
    with pytest.raises(ComputationCancelled):numerical.calculate(s,(1,2),cancel)
    cancel.clear();monkeypatch.setattr(numerical,'CHUNK',2)
    count=np.count_nonzero;calls=[]
    def bounded(block):
        assert block.size<=2
        calls.append(block.size)
        if len(calls)==3:cancel.set()
        return count(block)
    monkeypatch.setattr(numerical.np,'count_nonzero',bounded)
    with pytest.raises(ComputationCancelled):numerical.calculate(s,(1,2),cancel)
    assert len(calls)==4


def test_role_ids_names_legacy_and_deleted_recreated_class(tmp_path):
    c,fusion=masked_scene(tmp_path);source,item=generated(c,fusion)
    original=lung_quick.capture(c,fusion,item.segmentation_id)
    c.segmentation.update_label((item.segmentation_id,1),name='Blue',color=(1,2,3))
    renamed=lung_quick.capture(c,fusion,item.segmentation_id)
    assert original.key==renamed.key
    record=lung_results.structured_origin(item)
    assert record['class_roles']['defect']['label_id']==item.labels[0].label_id
    # A verified pre-LUNG-05 result uses the original stored value convention.
    legacy=replace(item,association=record['description'])
    c.segmentation.commit(tuple(legacy if x.segmentation_id==item.segmentation_id else x for x in c.segmentation.maps()),replace_workspace=True)
    c.segmentation.select((item.segmentation_id,1))
    assert lung_quick.capture(c,fusion,item.segmentation_id).classes==(1,2)
    # Both explicit and legacy records reject a deleted/recreated label.
    for association in (item.association,legacy.association):
        invalid=replace(item,association=association,labels=(SegmentLabel(1,'Perfusion defect',(1,2,3),origin='manual'),item.labels[1]))
        c.segmentation.commit(tuple(invalid if x.segmentation_id==item.segmentation_id else x for x in c.segmentation.maps()),replace_workspace=True)
        c.segmentation.select((item.segmentation_id,1))
        with pytest.raises(ValueError,match='missing or replaced'):lung_quick.capture(c,fusion,item.segmentation_id)


def test_postprocess_roundtrip_and_read_only_calculation(tmp_path):
    c,job=scene(tmp_path);item=process(job.request,Event(),lambda *a:None)
    lung_packages.publish(c,job,item);fusion=job.request.source.fusion_id
    source=lung_quick.capture(c,fusion,item.segmentation_id)
    result=numerical.calculate(source.snapshot,source.classes,Event())
    c.segmentation.set_read_only_masks((item.segmentation_id,))
    assert lung_quick.capture(c,fusion,item.segmentation_id).classes==(1,2)
    c.segmentation.set_read_only_masks(())
    from test_project import save,reload_into
    from test_file_import import controller
    from piriview.core.workspace import WorkspacePresentation
    save(c,tmp_path/'quick.piriview',WorkspacePresentation(layout='1+2'));fresh=controller();reload_into(fresh,tmp_path/'quick.piriview')
    fresh.segmentation.select((item.segmentation_id,1))
    again=lung_quick.capture(fresh,fusion,item.segmentation_id)
    assert numerical.calculate(again.snapshot,again.classes,Event())==result
    record=lung_results.structured_origin(item);record.pop('class_roles')
    older=replace(item,association='PiriView Lung result: '+json.dumps(record))
    assert numerical.resolve_roles(older,record)==tuple((l.value,l.label_id) for l in item.labels)


@pytest.mark.parametrize('change',['anatomy','unrelated','none','wrong_fusion','missing','bad_roles','bad_provenance','bad_grid','reused_value'])
def test_fail_closed_selection(tmp_path,change):
    c,fusion=masked_scene(tmp_path);source,item=generated(c,fusion);identity=item.segmentation_id
    if change=='anatomy':identity=source.mask.segmentation_id;c.segmentation.select((identity,1))
    elif change=='none':identity=None
    elif change=='wrong_fusion':fusion=source.background.masked_metadata['fusion_id']
    else:
        record=lung_results.structured_origin(item)
        if change=='unrelated':item=replace(item,association='Reviewed')
        elif change=='missing':item=replace(item,labels=item.labels[:1])
        elif change=='bad_roles':record['class_roles']={'defect':[]};item=replace(item,association='PiriView Lung result: '+json.dumps(record))
        elif change=='bad_provenance':record['fusion_id']='other';item=replace(item,association='PiriView Lung result: '+json.dumps(record))
        elif change=='bad_grid':a=item.affine.copy();a[0,3]+=5;item=replace(item,affine=a)
        elif change=='reused_value':item=replace(item,labels=(replace(item.labels[0],label_id='replacement'),item.labels[1]))
        c.segmentation.commit(tuple(item if x.segmentation_id==identity else x for x in c.segmentation.maps()),replace_workspace=True)
        c.segmentation.select((identity,1))
    with pytest.raises(ValueError):lung_quick.capture(c,fusion,identity)
