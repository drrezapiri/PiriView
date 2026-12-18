"""Final-result resource accounting, exact sparse ownership and atomic failures."""
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
import tracemalloc
import sys
import numpy as np
import pytest
from piriview.core.snapshots import immutable_array, immutable_backing, immutable_patch, immutable_patch_bytes
from piriview.imaging.geometry import PlaneGeometry
from piriview.segmentation import processing_memory as memory
from piriview.segmentation import result_preparation as prep
from piriview.segmentation.effects import EffectCancelled
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.postprocessing import PostprocessRequest, calculate_postprocess, process_binary, _process_binary_reference
from piriview.segmentation.service import SegmentationService
from test_segment_editing import editing_controller, stroke
from test_project import save, reload_into

MiB = 1024**2


def item(values):
    return LabelMap('seg:memory', '', 'Memory test', values, np.diag([.7,.7,1.5,1.]),
                    'source', (SegmentLabel(1,'Region',(20,200,80)), SegmentLabel(2,'Other',(80,20,200))), 'native')


def request(original, operation='erode', scope='volume', **kwargs):
    return replace(PostprocessRequest(original,1,operation,scope,(0,3),1.,0.,(),Event(),256*MiB), **kwargs)


def owner(original):
    s = SegmentationService()
    s.commit((original,), replace_workspace=True)
    s.select((original.segmentation_id,1))
    d = s.reserve_effect(SimpleNamespace(source_plane=PlaneGeometry((0,0,0),(.7,0,0),(0,.7,0))),
                         erase=False, description='Memory regression')
    return s, d, s.revision


def test_reported_844_vs_779_budget_accepts_actual_single_result(monkeypatch):
    # 400 MiB int64 volume, 44 MiB old index/history estimate: exactly 844 MiB.
    shape = (200,512,512)
    source = np.frombuffer(bytes(400*MiB), np.int64).reshape(shape)
    count = 44*MiB//32
    monkeypatch.setattr(memory, 'available_memory', lambda: 2*779*MiB)
    with pytest.raises(ValueError, match='844 MiB.*779 MiB'):
        memory.require_memory(2*source.nbytes + count*32, 'Immutable result and Undo transaction')
    selected = np.zeros(shape, bool)
    selected.flat[:count] = True
    changes = prep.changes_from_selection(source, selected, 1, Event(), 256*MiB)
    del selected
    result = prep.result_from_changes(changes, Event())
    assert len(result.indices) == count
    assert immutable_patch_bytes(source) == 401*MiB
    assert np.all(result.values.flat[:count] == 1)
    assert not np.any(result.values.flat[count:])
    assert not np.any(source)
    np.testing.assert_array_equal(changes.indices, np.arange(count))
    assert not changes.before.any() and changes.after.all()


@pytest.mark.parametrize('dtype', [np.uint8,np.int16,np.int64])
@pytest.mark.parametrize('operation', ['erode','dilate','open','close','smooth','fill_holes','keep_largest','remove_small','keep_largest_n'])
def test_worker_history_and_output_match_unchanged_kernel(dtype, operation):
    a = np.zeros((15,19,21),dtype)
    a[2:12,3:15,4:17] = 1
    a[5,8,9] = 0
    a[13,17,19] = 1
    a[7,9,10] = 2
    original = item(a)
    r = request(original, operation, size_limit=2 if operation=='keep_largest_n' else 5)
    expected_selection = _process_binary_reference(a==1,(1.5,.7,.7),operation,1.,r.size_limit,Event())
    expected = a.copy()
    allowed = (a==0)|(a==1)
    expected[allowed] = expected_selection[allowed]
    if operation=='keep_largest_n':
        # Largest N is an existing model recipe, not a new Palette operation.
        selected=process_binary(a==1,(1.5,.7,.7),operation,1.,2,Event())
        selected[a==2]=False
        result=prep.result_from_changes(prep.changes_from_selection(original.values,selected,1,Event(),256*MiB),Event())
    else:
        result = calculate_postprocess(r)
    np.testing.assert_array_equal(result.values,expected)
    ids = np.flatnonzero(a.ravel()!=expected.ravel())
    np.testing.assert_array_equal(result.indices,ids)
    np.testing.assert_array_equal(result.prepared_changes.before,a.flat[ids])
    np.testing.assert_array_equal(result.prepared_changes.after,expected.flat[ids])
    assert result.values.dtype == dtype
    for array in (result.values,result.indices,result.prepared_changes.before,result.prepared_changes.after):
        assert immutable_backing(array) is not None
        with pytest.raises(ValueError):
            array.flags.writeable = True
    np.testing.assert_array_equal(original.values,a)


@pytest.mark.parametrize('scope', ['slice','slices','volume','all_planes'])
def test_single_worker_delta_adopted_by_commit_and_exact_undo_redo(scope):
    a = np.zeros((9,15,17),np.int64); a[2:7,3:12,4:13]=1
    a[4,7,8]=0
    original = item(a)
    s,d,revision = owner(original)
    result = calculate_postprocess(request(original,'fill_holes' if scope=='all_planes' else 'erode',scope,cancel_event=d.cancel_event))
    s.accept_effect(d,revision,result)
    assert s.get(original.segmentation_id).values is original.values
    s.finish_stroke()
    committed = s.get(original.segmentation_id)
    assert committed.values is result.values
    action = s._undo[-1]
    assert action.indices is result.indices
    assert action.before_values is result.prepared_changes.before
    assert action.after_values is result.prepared_changes.after
    assert len(s._undo)==1
    assert not any(isinstance(v,np.ndarray) and v.shape==a.shape for v in vars(action).values())
    s.history(); np.testing.assert_array_equal(s.get(original.segmentation_id).values,a)
    s.history(True); np.testing.assert_array_equal(s.get(original.segmentation_id).values,result.values)
    np.testing.assert_array_equal(committed.affine,original.affine)


def test_no_change_reuses_original_with_zero_final_allocation(monkeypatch):
    original = item(np.zeros((17,19,21),np.uint8))
    def forbidden(*args):
        raise AssertionError('No final result or history allocation for a no-op')
    monkeypatch.setattr(prep,'require_memory',forbidden)
    result = calculate_postprocess(request(original,'keep_largest'))
    assert result.values is original.values and not len(result.indices)


@pytest.mark.parametrize('failure', ['memory','allocation','sparse_allocation','cancel','sparse_cancel','undo'])
def test_final_failure_never_publishes_or_changes_history(monkeypatch, failure):
    original = item(np.ones((17,19,21),np.int64))
    s,d,revision = owner(original)
    r = request(original,cancel_event=d.cancel_event)
    real = prep.require_memory
    if failure=='memory':
        def deny(required,purpose):
            if purpose.startswith('Immutable result'):
                monkeypatch.setattr(memory,'available_memory',lambda: 2*(required-1))
            return real(required,purpose)
        monkeypatch.setattr(prep,'require_memory',deny)
    elif failure=='allocation':
        def failed(*args,**kwargs): raise MemoryError('Simulated result allocation failure')
        monkeypatch.setattr(prep,'immutable_patch',failed)
    elif failure=='sparse_allocation':
        def failed(*args,**kwargs): raise MemoryError('Simulated sparse allocation failure')
        monkeypatch.setattr(prep,'_freeze',failed)
    elif failure=='undo':
        r = replace(r,history_bytes=1)
    token = memory.progress_callback.set(lambda _,message: d.cancel_event.set()
        if (failure=='cancel' and message=='Preparing immutable result') or
           (failure=='sparse_cancel' and message=='Preparing sparse Undo values') else None)
    try:
        with pytest.raises((ValueError,MemoryError)):
            calculate_postprocess(r)
    finally:
        memory.progress_callback.reset(token)
    s.cancel_stroke()
    assert s.get(original.segmentation_id) is original
    assert not s.can_undo and not s.can_redo


@pytest.mark.parametrize('cancel', [False,True])
def test_disk_scratch_closed_before_result_and_cleaned_on_cancel(monkeypatch, cancel):
    directories=[]
    real = memory.Scratch
    class DiskScratch(real):
        def __init__(self,*args,**kwargs):
            super().__init__(ram_bytes=0)
            directories.append(self.directory.name)
    monkeypatch.setattr(memory,'Scratch',DiskScratch)
    import piriview.segmentation.bounded_postprocessing as bounded
    monkeypatch.setattr(bounded,'Scratch',DiskScratch)
    original=item(np.ones((33,27,29),np.int16))
    r=request(original,'keep_largest')
    # Force changes without altering the global-component algorithm.
    a=original.values.copy();a[0,:,:]=0;a[0,0,0]=1;a[1,0,0]=0;a[1,0,1]=0;a[1,1,0]=0
    r=replace(r,original=replace(original,values=a))
    from pathlib import Path
    def progress(_, message):
        if message=='Preparing immutable result':
            assert all(not Path(p).exists() for p in directories)
            if cancel:r.cancel_event.set()
    token=memory.progress_callback.set(progress)
    try:
        if cancel:
            with pytest.raises(EffectCancelled): calculate_postprocess(r)
        else:
            assert len(calculate_postprocess(r).indices)
    finally:memory.progress_callback.reset(token)
    assert directories and all(not Path(p).exists() for p in directories)


def test_preview_cancel_stale_guard_and_save_reopen(editing_controller,tmp_path):
    c=editing_controller
    c.set_slice(0,3);stroke(c,[(3.,3.)],radius=2.)
    original=c.segmentation.label()[0]
    job=c.segment_tools.prepare_postprocess(0,operation='dilate',radius_mm=2.)
    result=calculate_postprocess(job.request)
    c.segment_tools.accept_effect(job,result)
    c.segmentation.cancel_stroke()
    assert c.segmentation.label()[0] is original
    with pytest.raises(ValueError):c.segment_tools.accept_effect(job,result)
    job=c.segment_tools.prepare_postprocess(0,operation='dilate',radius_mm=2.)
    result=calculate_postprocess(job.request)
    c.segment_tools.accept_effect(job,result);c.segment_tools.apply_effect(0)
    path=tmp_path/'memory.piriview'
    save(c,path);reload_into(c,path)
    np.testing.assert_array_equal(c.segmentation.get(original.segmentation_id).values,result.values)
    np.testing.assert_array_equal(c.segmentation.get(original.segmentation_id).affine,original.affine)


def test_cpython_single_output_peak_and_no_commit_copy():
    if sys.implementation.name!='cpython':pytest.skip('CPython allocation contract; other runtimes reserve two outputs')
    source=np.frombuffer(bytes(16*MiB),np.int64).reshape(32,256,256)
    original=item(source)
    s,d,revision=owner(original)
    selected=np.ones(source.shape,bool)
    changes=prep.changes_from_selection(original.values,selected,1,d.cancel_event,256*MiB)
    del selected
    tracemalloc.start()
    try:
        result=prep.result_from_changes(changes,d.cancel_event)
        _,peak=tracemalloc.get_traced_memory()
        assert peak < immutable_patch_bytes(source)+MiB
    finally:tracemalloc.stop()
    s.accept_effect(d,revision,result)
    tracemalloc.start()
    try:
        s.finish_stroke()
        _,peak=tracemalloc.get_traced_memory()
        assert peak < MiB  # Neither a volume copy nor the 48 MiB sparse Undo copy.
    finally:tracemalloc.stop()
    assert s.get(original.segmentation_id).values is result.values


def test_cancel_inside_final_output_and_undo_memory_failure(monkeypatch):
    original=item(np.zeros((64,64,64),np.int64))
    selected=np.ones(original.values.shape,bool)
    event=Event()
    changes=prep.changes_from_selection(original.values,selected,1,event,256*MiB)
    token=memory.progress_callback.set(lambda value,_:event.set() if value>94 else None)
    try:
        with pytest.raises(EffectCancelled):prep.result_from_changes(changes,event)
    finally:memory.progress_callback.reset(token)
    assert not original.values.any()
    event.clear()
    s,d,revision=owner(original)
    result=prep.result_from_changes(changes,event)
    s.accept_effect(d,revision,result);s.finish_stroke()
    monkeypatch.setattr(memory,'available_memory',lambda:1)
    with pytest.raises(ValueError,match='Undo/Redo result'):s.history()
    assert s.get(original.segmentation_id).values is result.values and s.can_undo and not s.can_redo


def test_physical_raster_and_immutable_subview_fallbacks():
    full=immutable_array(np.arange(512,dtype=np.int16))
    for source in (full[100:200],np.arange(100,dtype=np.int16),np.arange(100,dtype=np.int16).reshape(10,10).T):
        result=immutable_patch(source,np.array([2,5],np.int64),np.array([11,22],np.int16))
        expected=source.copy();expected.flat[[2,5]]=[11,22]
        np.testing.assert_array_equal(result,expected)
        assert immutable_backing(result) is not None
        assert immutable_patch_bytes(source)>=2*source.nbytes
