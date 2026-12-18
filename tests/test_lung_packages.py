from dataclasses import replace
from threading import Event
import json
import numpy as np
import pytest
from piriview.segmentation.packages import PackageStep as Step,ProcessingPackage as Package,PackageLibrary
from piriview.segmentation import lung_packages as engine,postprocessing,perfusion
from piriview.app import lung_packages as app,lung_results
from test_lung_perfusion import masked_scene
from test_lung_results import generated


def scene(tmp_path,steps=(Step('open'),)):
    c,identity=masked_scene(tmp_path)
    source,item=generated(c,identity)
    c.load_fusion_triplet(identity)
    package=Package('test','Test package',tuple(steps))
    return c,app.capture(c,identity,item.segmentation_id,package)


@pytest.mark.parametrize('values',[dict(operation='bad'),dict(operation='dilate',scope='all_planes'),
    dict(operation='remove_small'),dict(operation='smooth',radius_mm=float('nan')),
    dict(operation='erode',radius_mm=0),dict(operation='erode',size_limit=-1),dict(operation='erode',orientation='oblique')])
def test_invalid_steps(values):
    with pytest.raises(ValueError):Step(**values)


def test_library_roundtrip_stale_corrupt_atomic(tmp_path,monkeypatch):
    library=PackageLibrary(tmp_path/'packages.json')
    assert library.load()==()
    package=Package('p','First',(Step('open',radius_mm=1.5),Step('fill_holes','slices',size_limit=20)))
    library.save(package)
    assert PackageLibrary(library.path).load()==(package,)
    updated=replace(package,name='Renamed',steps=package.steps[::-1])
    library.save(updated,expected=package)
    with pytest.raises(ValueError,match='changed'):library.save(package,expected=package)
    before=library.path.read_bytes()
    def fail(*args):raise OSError('disk failure')
    monkeypatch.setattr('piriview.segmentation.packages.os.replace',fail)
    with pytest.raises(OSError):library.save(package,expected=updated)
    assert library.path.read_bytes()==before and list(tmp_path.iterdir())==[library.path]
    library.path.write_text('{invalid')
    with pytest.raises(ValueError):library.save(package)
    assert library.path.read_text()=='{invalid'
    library.path.write_text('{"schema_version":99,"packages":[]}')
    with pytest.raises(ValueError,match='Unsupported'):library.load()
    with pytest.raises(ValueError):Package('p','Empty',())


@pytest.mark.parametrize('operation',list(postprocessing.OPERATIONS))
@pytest.mark.parametrize('scope',['volume','slices','slice'])
def test_single_step_matches_shared_kernel_and_domain(tmp_path,operation,scope):
    step=Step(operation,scope,radius_mm=.6,size_limit=2)
    c,job=scene(tmp_path,(step,))
    r=job.request;original=r.original;cancel=Event()
    out=engine.calculate(r,cancel,lambda *a:None)
    domain=np.zeros(original.values.shape,bool)
    for start,xyz in perfusion.chunks(r.source):domain.reshape(-1)[start:start+len(xyz)]=perfusion.values_at_centres(r.source,xyz)[1]
    defect=(original.values==1)&domain
    spacing=np.linalg.norm(original.affine[:3,:3],axis=0)[::-1]
    if scope=='volume':expected=postprocessing.process_binary(defect,spacing,operation,.6,2,cancel)&domain
    else:
        expected=defect.copy();axis,index=r.planes[0]
        for i in [index] if scope=='slice' else range(defect.shape[axis]):
            sel=[slice(None)]*3;sel[axis]=i;sel=tuple(sel)
            expected[sel]=postprocessing.process_binary(defect[sel],[spacing[a] for a in range(3) if a!=axis],operation,.6,2,cancel)&domain[sel]
    np.testing.assert_array_equal(out.values,np.where(domain,np.where(expected,1,2),0))
    assert c.segmentation.get(original.segmentation_id) is original
    assert out.segmentation_id!=original.segmentation_id
    assert {l.label_id for l in out.labels}.isdisjoint({l.label_id for l in original.labels})


def test_order_all_planes_and_publication_provenance(tmp_path):
    steps=(Step('dilate',radius_mm=1),Step('fill_holes','all_planes',size_limit=20),Step('erode',radius_mm=.5))
    c,job=scene(tmp_path,steps);progress=[]
    out=engine.calculate(job.request,Event(),lambda *args:progress.append(args))
    before=len(c.segmentation.maps());app.publish(c,job,out)
    assert len(c.segmentation.maps())==before+1
    assert out.name=='POST PROCESS 1'
    record=json.loads(out.association.split(': ',1)[1])
    assert [s['operation'] for s in record['package']['steps']]==['dilate','fill_holes','erode']
    assert record['source_segmentation_id']==job.request.original.segmentation_id
    assert any(r.segmentation_id==out.segmentation_id and r.category=='POST PROCESS' for r in lung_results.results(c,job.request.source.fusion_id))
    with pytest.raises(ValueError,match='original'):app.capture(c,job.request.source.fusion_id,out.segmentation_id,job.request.package)
    second=app.capture(c,job.request.source.fusion_id,job.request.original.segmentation_id,job.request.package)
    assert second.request.name=='POST PROCESS 2'
    assert any(v<0 for v,_ in progress) and any('Step 3 of 3' in t for _,t in progress)


@pytest.mark.parametrize('when',[1,2])
def test_cancel_failure_and_scratch_cleanup(tmp_path,monkeypatch,when):
    c,job=scene(tmp_path,(Step('dilate'),Step('erode')));before=c.segmentation.maps();cancel=Event()
    directories=[]
    from piriview.segmentation.processing_memory import Scratch
    original=Scratch.__init__
    def init(self,*a,**k):original(self,*a,**k);directories.append(self.directory.name)
    monkeypatch.setattr(Scratch,'__init__',init)
    def progress(v,text):
        if text.startswith(f'Step {when} of'):cancel.set()
    with pytest.raises(ValueError,match='cancelled'):engine.calculate(job.request,cancel,progress)
    assert c.segmentation.maps()==before
    from pathlib import Path
    assert all(not Path(p).exists() for p in directories)
    def fail(*args,**kwargs):raise MemoryError('insufficient RAM')
    monkeypatch.setattr(postprocessing,'process_binary',fail)
    with pytest.raises(ValueError,match='Step 1.*insufficient RAM'):engine.calculate(job.request,Event(),lambda *a:None)
    assert all(not Path(p).exists() for p in directories)


def test_stale_protected_and_memory_safeguards(tmp_path,monkeypatch):
    c,job=scene(tmp_path);out=engine.calculate(job.request,Event(),lambda *a:None)
    c.segmentation.update_label((job.request.original.segmentation_id,1),locked=True)
    with pytest.raises(ValueError,match='changed'):app.publish(c,job,out)
    job=app.capture(c,job.request.source.fusion_id,job.request.original.segmentation_id,job.request.package)
    out=engine.calculate(job.request,Event(),lambda *a:None)
    assert np.all(out.values[job.request.original.values==1]==1)
    monkeypatch.setattr('piriview.segmentation.processing_memory.memory_budget',lambda:1)
    with pytest.raises(ValueError,match='RAM'):engine.calculate(job.request,Event(),lambda *a:None)


def test_eligibility_and_native_slice_rejection(tmp_path):
    c,job=scene(tmp_path,(Step('erode','slice'),));r=job.request
    with pytest.raises(ValueError,match='original'):app.capture(c,r.source.fusion_id,r.source.mask.segmentation_id,r.package)
    c.set_slice(0,1)
    second=app.capture(c,r.source.fusion_id,r.original.segmentation_id,r.package)
    assert second.request.planes[0]==(0,1)
    assert 'index' not in r.package.record()['steps'][0]
    from piriview.core.slab import SlabSettings,SlabMode
    c.navigation.set_slab_settings(0,SlabSettings(SlabMode.MIP,2))
    with pytest.raises(ValueError,match='slab'):app.capture(c,r.source.fusion_id,r.original.segmentation_id,r.package)


def test_multistep_exact_order_all_planes(tmp_path):
    steps=(Step('dilate',radius_mm=.7),Step('fill_holes','all_planes',size_limit=20),Step('erode',radius_mm=.4))
    c,job=scene(tmp_path,steps);r=job.request;cancel=Event()
    domain=np.zeros(r.original.values.shape,bool)
    for start,xyz in perfusion.chunks(r.source):domain.flat[start:start+len(xyz)]=perfusion.values_at_centres(r.source,xyz)[1]
    expected=(r.original.values==1)&domain
    spacing=np.linalg.norm(r.original.affine[:3,:3],axis=0)[::-1]
    for step in steps:
        if step.scope=='volume':expected=postprocessing.process_binary(expected,spacing,step.operation,step.radius_mm,step.size_limit,cancel)&domain
        else:
            for axis in range(3):
                for index in range(expected.shape[axis]):
                    sel=[slice(None)]*3;sel[axis]=index;sel=tuple(sel)
                    expected[sel]=postprocessing.process_binary(expected[sel],[spacing[a] for a in range(3) if a!=axis],step.operation,step.radius_mm,step.size_limit,cancel)&domain[sel]
    actual=engine.calculate(r,cancel,lambda *a:None)
    np.testing.assert_array_equal(actual.values,np.where(domain,np.where(expected,1,2),0))


def test_middle_failure_disk_exhaustion_and_cleanup(tmp_path,monkeypatch):
    from pathlib import Path
    from piriview.segmentation.processing_memory import Scratch
    c,job=scene(tmp_path,(Step('dilate'),Step('erode')))
    directories=[];init=Scratch.__init__
    def disk_init(self,*a,**k):init(self,ram_bytes=0);directories.append(self.directory.name)
    monkeypatch.setattr(Scratch,'__init__',disk_init)
    kernel=postprocessing.process_binary;calls=[]
    def fail_second(*args,**kwargs):
        calls.append(args[2])
        if len(calls)==2:raise OSError('worker failure')
        return kernel(*args,**kwargs)
    monkeypatch.setattr(postprocessing,'process_binary',fail_second)
    with pytest.raises(ValueError,match='Step 2.*worker failure'):engine.calculate(job.request,Event(),lambda *a:None)
    assert calls==['dilate','erode'] and all(not Path(p).exists() for p in directories)
    from types import SimpleNamespace
    monkeypatch.setattr('piriview.segmentation.processing_memory.shutil.disk_usage',lambda _:SimpleNamespace(free=0))
    with pytest.raises(ValueError,match='disk space'):engine.calculate(job.request,Event(),lambda *a:None)
    assert all(not Path(p).exists() for p in directories)


def test_conflicting_locked_domain_fails_and_current_slice_orientation(tmp_path):
    from piriview.segmentation.effects import LockField
    c,job=scene(tmp_path)
    values=job.request.original.values.copy();values[:]=0
    conflicting=replace(job.request,original=replace(job.request.original,values=values),
        locks=(LockField(np.ones_like(values),np.eye(4),(1,)),))
    with pytest.raises(ValueError,match='Protected regions'):engine.calculate(conflicting,Event(),lambda *a:None)
    c.set_orientation(0,'coronal');c.set_slice(0,1)
    package=Package('s','Native slice',(Step('erode','slice'),))
    new=app.capture(c,job.request.source.fusion_id,job.request.original.segmentation_id,package)
    assert new.request.planes==((1,1),)


@pytest.mark.parametrize('problem',['provenance','geometry','readonly','case'])
def test_reject_invalid_inputs_and_stale_case(tmp_path,problem):
    c,job=scene(tmp_path);r=job.request
    if problem=='case':
        out=engine.calculate(r,Event(),lambda *a:None)
        c.navigation.discard_inactive_presentations()
        with pytest.raises(ValueError,match='changed'):app.publish(c,job,out)
        return
    if problem=='provenance':r.source.overlay.masked_metadata['copied_segmentation']['segmentation_id']='missing'
    if problem=='geometry':
        matrix=r.original.affine.copy();matrix[0,3]+=1
        c.segmentation.commit(tuple(replace(m,affine=matrix) if m is r.original else m for m in c.segmentation.maps()),replace_workspace=True)
    if problem=='readonly':c.segmentation.set_read_only_masks((r.original.segmentation_id,))
    with pytest.raises(ValueError):app.capture(c,r.source.fusion_id,r.original.segmentation_id,r.package)
