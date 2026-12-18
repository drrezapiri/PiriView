"""Preview decoding/rendering and asynchronous delivery never navigate or cache volumes."""
from dataclasses import replace
from threading import Event
import time
import numpy as np
import pytest
import pydicom
from PySide6.QtCore import QRect
from PySide6.QtTest import QTest
from piriview.app.series_thumbnails import render_thumbnail, ThumbnailRequest, Thumbnail
from piriview.imaging.dicom_loader import load_dicom_preview
from piriview.imaging.service import ImagingService
from piriview.ui.series_thumbnails import ThumbnailQueue, ThumbnailDelegate, PREVIEW_ROLE, COUNT_ROLE
from piriview.ui.main_window import MainWindow
from piriview.app.importing import ImportChoice, ImportRole
from test_phase6_ui import app
from test_pet_loading import write_pet_series
from test_file_import import write_nifti
from test_fusion_ui import viewer as fusion_viewer, create_fusion


def wait_until(app, predicate, timeout=5):
    end=time.monotonic()+timeout
    while not predicate() and time.monotonic()<end:
        QTest.qWait(10)
    assert predicate()


@pytest.mark.parametrize('enhanced',[False,True])
def test_only_one_dicom_frame_decoded_with_its_rescale_and_spacing(tmp_path,monkeypatch,enhanced):
    identity=write_pet_series(tmp_path,enhanced=enhanced)
    service=ImagingService()
    service.discover_dicom_folder(tmp_path)
    descriptor=service.series_by_id(identity)
    original=pydicom.pixels.pixel_array
    calls=[]
    def decode(src,**kwargs):
        calls.append(kwargs['index'])
        return original(src,**kwargs)
    monkeypatch.setattr(pydicom.pixels,'pixel_array',decode)
    loaded=load_dicom_preview(descriptor)
    assert calls == [1 if enhanced else 0]
    assert loaded.volume.shape==(1,4,5)
    assert loaded.volume[0,0,0] == pytest.approx(0 if enhanced else 2)
    assert loaded.frame_geometries[0].pixel_spacing == (2,.5)
    assert loaded.pet_units.label == 'Bq/mL'
    assert service.loaded_dataset(identity) is None
    thumbnail=render_thumbnail(ThumbnailRequest(descriptor,(1,0,0),loaded))
    assert thumbnail.rgb.shape==(4,5,3)
    assert thumbnail.pixel_spacing==(2,.5)
    assert np.any(thumbnail.rgb[...,0]!=thumbnail.rgb[...,2])


def test_list_thumbnails_keep_metadata_hover_count_and_navigation(app,tmp_path):
    identity=write_pet_series(tmp_path)
    window=MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    window.show()
    before=window.navigation.snapshot()
    item=window.series_list.item(0)
    wait_until(app,lambda:item.data(PREVIEW_ROLE) is not None)
    assert item.data(COUNT_ROLE)==3
    assert 'Synthetic PET' in item.toolTip() and 'Series' in item.toolTip()
    assert window.imaging.loaded_dataset(identity) is None
    assert window.navigation.snapshot()==before
    tile,image,caption=ThumbnailDelegate.regions(QRect(0,0,200,164))
    assert caption.height()/tile.height() == .25
    assert image.height()/tile.height() == .75
    window.series_list.itemActivated.emit(item)
    assert window.navigation.context(0)['dataset_id']==identity
    window.close()


def test_stale_background_preview_is_discarded_and_failure_is_visible(app,monkeypatch):
    entered,release=Event(),Event()
    class Source:
        dataset_id='old'
    old=ThumbnailRequest(Source(),(1,0,0),None)
    source=Source();source.dataset_id='new'
    new=replace(old,descriptor=source,revision=(2,0,0))
    def render(request):
        if request.descriptor.dataset_id=='old':
            entered.set()
            release.wait(3)
            return Thumbnail(np.zeros((2,2,3),dtype=np.uint8),(1,1))
        raise ValueError('test unavailable')
    monkeypatch.setattr('piriview.ui.series_thumbnails.render_thumbnail',render)
    queue=ThumbnailQueue()
    received=[]
    queue.ready.connect(lambda *args:received.append(args))
    try:
        queue.request((old,))
        wait_until(app,entered.is_set)
        queue.request((new,))
        release.set()
        wait_until(app,lambda:bool(received))
        assert received[0][0]=='new' and received[0][1] is None
        assert 'test unavailable' in received[0][2]
        QTest.qWait(50)
        assert len(received)==1
    finally:
        release.set()
        queue.cancel()


def test_file_image_and_independent_multiclass_mask_have_previews(app,tmp_path):
    window=MainWindow()
    values=np.zeros((5,6,7),dtype=np.uint8)
    values[1:4,1:4,:]=1
    values[3:,4:,:]=2
    image=write_nifti(tmp_path/'image.nii',np.arange(210,dtype=np.int16).reshape(5,6,7))
    mask=write_nifti(tmp_path/'mask.nii',values)
    scan=window.controller.scan_import([image,mask])
    roles=tuple(ImportChoice(c.key,ImportRole.SEGMENTATION if c.name=='mask.nii' else ImportRole.IMAGE,reviewed=True) for c in scan.candidates)
    window.controller.commit_import(window.controller.prepare_import(scan,roles,replace_workspace=True))
    requests=window.controller.series_thumbnail_requests()
    before=window.navigation.snapshot()
    for request in requests:
        thumbnail=render_thumbnail(request)
        assert np.any(thumbnail.rgb)
        assert max(thumbnail.rgb.shape[:2])<=256
    assert window.navigation.snapshot()==before
    window.close()


def test_fusion_thumbnail_uses_pair_mapping_and_does_not_mutate_cells(app,fusion_viewer):
    window,_=fusion_viewer
    recipe=create_fusion(app,window)
    request=next(r for r in window.controller.series_thumbnail_requests() if r.descriptor.dataset_id==recipe.dataset_id)
    before=window.navigation.snapshot()
    thumbnail=render_thumbnail(request)
    assert thumbnail.rgb.ndim==3 and np.any(thumbnail.rgb[...,0]!=thumbnail.rgb[...,2])
    assert window.navigation.snapshot()==before


def test_closing_queue_during_decode_has_no_worker_qobject_delivery(app, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent, QThread, QThreadPool
    from shiboken6 import isValid
    entered, release, finished = Event(), Event(), Event()
    class Source:
        dataset_id = 'closing'
    request = ThumbnailRequest(Source(), (1, 0, 0), None)
    def render(request):
        entered.set()
        try:
            assert release.wait(3)
            return Thumbnail(np.zeros((2, 2, 3), np.uint8), (1, 1))
        finally:
            finished.set()
    monkeypatch.setattr('piriview.ui.series_thumbnails.render_thumbnail', render)
    queue = ThumbnailQueue()
    received = []
    queue.ready.connect(lambda *args: received.append((QThread.currentThread(), args)))
    try:
        queue.request((request,))
        wait_until(app, entered.is_set)
        queue.cancel()
        queue.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not isValid(queue)
        release.set()
        wait_until(app, finished.is_set)
        assert QThreadPool.globalInstance().waitForDone(3000)
        app.processEvents()
        assert not received
    finally:
        release.set()


def test_thumbnail_delivery_runs_on_gui_thread_and_can_replace_itself(app, monkeypatch):
    from PySide6.QtCore import QThread
    class Source:
        dataset_id = 'first'
    first = ThumbnailRequest(Source(), (1, 0, 0), None)
    source = Source(); source.dataset_id = 'second'
    second = replace(first, descriptor=source, revision=(2, 0, 0))
    monkeypatch.setattr('piriview.ui.series_thumbnails.render_thumbnail',
                        lambda _: Thumbnail(np.zeros((2, 2, 3), np.uint8), (1, 1)))
    queue = ThumbnailQueue()
    received = []
    def ready(identity, preview, error):
        assert QThread.currentThread() == app.thread()
        received.append(identity)
        if identity == 'first':
            queue.request((second,))
    queue.ready.connect(ready)
    try:
        queue.request((first,))
        wait_until(app, lambda: received == ['first', 'second'])
    finally:
        queue.cancel()
        queue.deleteLater()
