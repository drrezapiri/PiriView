"""POSTPROCESS-01 exactness, resources and ownership regressions."""
from pathlib import Path
from threading import Event
import numpy as np
import pytest
from piriview.segmentation.postprocessing import process_binary, _process_binary_reference
from piriview.segmentation.processing_memory import Scratch, progress_callback
from piriview.segmentation.effects import EffectCancelled

OPERATIONS = ("erode", "dilate", "open", "close", "smooth", "fill_holes",
              "keep_largest", "remove_small", "keep_largest_n")


def detailed_mask(dim):
    shape = (17, 21, 25)[-dim:]
    rng = np.random.default_rng(103)
    mask = rng.random(shape) > .7
    mask[tuple(slice(2,-2) for _ in shape)] = True
    mask[tuple(slice(6,9) for _ in shape)] = False
    # Open tunnel, disconnected spots, thin bridges and a boundary-touching region.
    mask[(slice(None),)+(7,)*(dim-1)] = False
    mask[(slice(None),)+(3,)*(dim-1)] = True
    return mask


@pytest.mark.parametrize("dim", (2,3))
@pytest.mark.parametrize("operation", OPERATIONS)
def test_exact_reference_and_tile_invariance(dim,operation):
    mask = detailed_mask(dim)
    spacing = (2.1, .8, .55)[-dim:]
    limit = 2 if operation == "keep_largest_n" else 8.3
    expected = _process_binary_reference(mask,spacing,operation,1.13,limit,Event())
    for block in ((8,11,13)[-dim:], (11,13,15)[-dim:]):
        actual = process_binary(mask,spacing,operation,1.13,limit,Event(),tile_shape=block)
        np.testing.assert_array_equal(actual,expected)
    np.testing.assert_array_equal(mask,detailed_mask(dim))


@pytest.mark.parametrize("operation", ("fill_holes","keep_largest","keep_largest_n","remove_small"))
def test_global_components_cross_slabs_deterministic_ties_and_exterior(operation):
    mask = np.zeros((23,19,17),bool)
    mask[1:22,1:7,1:7] = True
    mask[1:22,11:17,10:16] = True  # equal size; first raster wins
    mask[5:19,3:5,3:5] = False  # hole crosses many slab joins
    mask[5:19,13:15,12:14] = False
    mask[0:7,4,4] = False  # first hole now exterior via narrow tunnel
    for depth in (1,3,7,23):
        result=process_binary(mask,(3,.7,.8),operation,1,2 if operation=="keep_largest_n" else 30,Event(),tile_shape=(depth,19,17))
        expected=_process_binary_reference(mask,(3,.7,.8),operation,1,2 if operation=="keep_largest_n" else 30,Event())
        np.testing.assert_array_equal(result,expected)


@pytest.mark.parametrize("operation", OPERATIONS)
def test_full_foreground_image_boundaries(operation):
    mask=np.ones((9,13,15),bool)
    expected=_process_binary_reference(mask,(2,.7,.5),operation,1.3,2,Event())
    actual=process_binary(mask,(2,.7,.5),operation,1.3,2,Event(),tile_shape=(4,7,8))
    np.testing.assert_array_equal(actual,expected)


def test_disk_scratch_cleanup_success_exception_and_cancel(tmp_path,monkeypatch):
    import tempfile
    monkeypatch.setattr(tempfile,"tempdir",str(tmp_path))
    for fail in (False,True):
        try:
            with Scratch(ram_bytes=0) as scratch:
                a=scratch.array((15,17),np.uint64,zero=True)
                assert isinstance(a,np.memmap)
                a[2,3]=12
                if fail: raise EffectCancelled("test")
        except EffectCancelled: pass
        assert not list(tmp_path.iterdir())
    event=Event()
    token=progress_callback.set(lambda value,message:event.set() if "Joining" in message else None)
    try:
        with pytest.raises(EffectCancelled):
            process_binary(detailed_mask(3),(1,1,1),"fill_holes",1,0,event,tile_shape=(2,21,25))
    finally: progress_callback.reset(token)
    assert not list(tmp_path.iterdir())


def test_safe_ram_and_disk_rejection(monkeypatch):
    from piriview.segmentation import processing_memory as memory
    monkeypatch.setattr(memory,"available_memory",lambda:1024)
    with pytest.raises(ValueError,match="RAM.*safe available budget"):
        process_binary(detailed_mask(3),(1,1,1),"close",1,0,Event())
    monkeypatch.setattr(memory.shutil,"disk_usage",lambda _:type("Usage",(),{"free":0})())
    with Scratch(ram_bytes=0) as scratch:
        with pytest.raises(ValueError,match="disk space"):
            scratch.array((100,),bool)


def test_scratch_components_match_with_low_ram_and_transposed_input(monkeypatch):
    from piriview.segmentation import bounded_postprocessing as bounded
    monkeypatch.setattr(bounded,"Scratch",lambda **kw:Scratch(ram_bytes=0))
    mask=detailed_mask(3).transpose(2,1,0)
    np.testing.assert_array_equal(process_binary(mask,(1,1,1),"fill_holes",1,0,Event(),tile_shape=(2,21,17)),
                                  _process_binary_reference(mask,(1,1,1),"fill_holes",1,0,Event()))


def lung_mask(shape=(192,512,512)):
    # ogrid keeps fixture creation bounded. Two detailed, disconnected lungs.
    z,y,x=np.ogrid[tuple(slice(0,n) for n in shape)]
    z=(z-(shape[0]-1)/2)/(shape[0]*.47)
    y=(y-(shape[1]-1)/2)/(shape[1]*.47)
    left=((x-shape[2]*.25)/(shape[2]*.23))**2
    right=((x-shape[2]*.75)/(shape[2]*.23))**2
    mask=(z*z+y*y+np.minimum(left,right)<1)
    mask[40:150,250:253,120:123]=False
    mask[80:83,160:163,380:383]=False
    mask[90:94,140:144,80:84]=True
    return mask


def test_large_bilateral_lung_exceeds_old_work_limit():
    mask=lung_mask()
    occupied=[np.flatnonzero(np.any(mask,axis=tuple(b for b in range(3) if a!=b))) for a in range(3)]
    assert np.prod([len(a)+2 for a in occupied])>32*1024**2
    result=process_binary(mask,(1.5,.7,.7),"fill_holes",1,0,Event())
    assert result.shape==mask.shape and result.dtype==bool
    assert result[81,161,381] and result[100,251,121]
    assert not result[96,256,256]  # separation between lungs stays exterior
    assert np.all(result[mask])


def test_preserve_small_reference_and_stable_tiled_radius_boundary():
    # Existing SITK float32 rounding differs by a few micrometres at 2*.55.
    # The normal small-input path is unchanged; scalable tiles use the same
    # radius+1e-6 definition in double precision, independent of local origin.
    from scipy.ndimage import distance_transform_edt
    mask=detailed_mask(2);spacing=(.8,.55)
    legacy=_process_binary_reference(mask,spacing,"close",1.1,0,Event())
    np.testing.assert_array_equal(process_binary(mask,spacing,"close",1.1,0,Event()),legacy)
    exact=lambda m,s,e:distance_transform_edt(~m,sampling=s)
    expected=_process_binary_reference(mask,spacing,"close",1.1,0,Event(),distance=exact)
    assert np.count_nonzero(expected!=legacy)==3
    for block in ((5,7),(11,13),(21,25)):
        np.testing.assert_array_equal(process_binary(mask,spacing,"close",1.1,0,Event(),tile_shape=block),expected)


def test_cancel_between_morphology_tiles_and_monotonic_unchanged_source():
    mask=detailed_mask(3);before=mask.copy();event=Event();messages=[]
    def progress(value,message):
        messages.append(message)
        if len(messages)==2:event.set()
    token=progress_callback.set(progress)
    try:
        with pytest.raises(EffectCancelled):
            process_binary(mask,(1,1,1),"open",1,0,event,tile_shape=(4,7,8))
    finally:progress_callback.reset(token)
    assert len(messages)==2
    np.testing.assert_array_equal(mask,before)
