from PySide6.QtCore import Qt
from test_import_ui import app, viewer
from test_file_import import open_images,write_nifti
from piriview.ui.mask_volume import MaskVolumeDialog, show_mask_volume
from piriview.segmentation.models import LabelMap,SegmentLabel
from piriview.imaging.masked_volume import affine
import numpy as np


def test_toolbar_selection_and_dialog_union(viewer,app,tmp_path,monkeypatch):
    w=viewer
    ids=[open_images(w.controller,[write_nifti(tmp_path/f'{i}.nii')]).descriptors[0].dataset_id for i in range(2)]
    source=w.imaging.loaded_dataset(ids[1])
    values=np.ones(source.shape,np.uint8)
    mask=LabelMap('seg:mask','', 'Both lungs',values,affine(source),ids[1],
                  (SegmentLabel(1,'Left',(255,0,0),visible=False),SegmentLabel(2,'Right',(0,255,0))), 'Reviewed')
    w.controller.segmentation.commit((mask,),replace_workspace=False)
    w.controller.assign_series_to_cell(ids[0],cell_id=0)
    # Deliberately choose a series different from the active viewport.
    for i in range(w.series_list.count()):
        if w.series_list.item(i).data(Qt.ItemDataRole.UserRole)==ids[1]:w.series_list.setCurrentRow(i)
    assert w.viewer_toolbar.mask_volume_button.parent() is w.viewer_toolbar.fusion_button.parent()
    captured=[]
    def inspect(self):
        captured.append(self.target)
        assert self.labels.count()==2 and self.crop.isChecked()
        self.select_all(True)
        assert all(self.labels.item(i).checkState()==Qt.CheckState.Checked for i in range(2))
        self.select_all(False)
        return 0
    monkeypatch.setattr(MaskVolumeDialog,'exec',inspect)
    show_mask_volume(w)
    assert captured==[ids[1]]


def test_create_dialog_uses_background_worker_and_publishes_series(viewer,app,tmp_path,monkeypatch):
    import threading
    import piriview.ui.mask_volume as module
    from PySide6.QtCore import QTimer
    w=viewer
    descriptor=open_images(w.controller,[write_nifti(tmp_path/'image.nii')]).descriptors[0]
    source=w.imaging.loaded_dataset(descriptor.dataset_id)
    mask=LabelMap('seg:worker','', 'Region',np.ones(source.shape,np.uint8),affine(source),source.dataset_id,
        (SegmentLabel(1,'Region',(1,2,3)),),'Reviewed')
    w.controller.segmentation.commit((mask,),replace_workspace=False)
    monkeypatch.setattr(module.QStandardPaths,'writableLocation',lambda _:str(tmp_path))
    original=module.prepare
    worker_threads=[]
    events_running=threading.Event()
    def prepare(*args):
        worker_threads.append(threading.get_ident())
        assert events_running.wait(5), 'Qt events did not run during background processing'
        return original(*args)
    monkeypatch.setattr(module,'prepare',prepare)
    dialog=MaskVolumeDialog(w.controller,source.dataset_id,w)
    dialog.select_all(True)
    gui_thread=threading.get_ident()
    ticks=[]
    def tick():
        ticks.append(True)
        events_running.set()
    timer=QTimer();timer.setInterval(0);timer.timeout.connect(tick);timer.start()
    dialog.create_volume()
    timer.stop()
    assert worker_threads and worker_threads[0]!=gui_thread
    assert ticks and dialog.export.isEnabled() and dialog.result_folder.is_dir()
    assert len(w.imaging.series())==2 and w.series_list.count()==2
    assert w.imaging.loaded_dataset(source.dataset_id) is source
    assert len(w.controller.segmentation.maps())==2
    dialog.close()


def test_masked_negative_ct_is_presented_in_real_canvas(viewer,app,tmp_path,monkeypatch):
    from test_mask_volume_correction import clinical_scene
    import piriview.ui.mask_volume as module
    w=viewer
    c,source,mask=clinical_scene(tmp_path,preferred=True,owner=w.controller)
    monkeypatch.setattr(module.QStandardPaths,'writableLocation',lambda _:str(tmp_path))
    dialog=MaskVolumeDialog(c,source.dataset_id,w)
    for i in (0,1):dialog.labels.item(i).setCheckState(Qt.CheckState.Checked)
    dialog.create_volume()
    assert dialog.result_folder and dialog.export.isEnabled()
    result=w.imaging.series()[-1].dataset_id
    c.assign_series_to_cell(result,cell_id=0);app.processEvents()
    copied=[m for m in c.segmentation.maps(result)]
    assert len(copied)==1 and [l.name for l in copied[0].labels]==['Left','Right']
    w.tool_palettes.buttons['segment'].click();app.processEvents()
    root=w.segment_controls.tree.topLevelItem(0)
    assert root.text(0)==copied[0].name
    assert root.child(0).text(0)=='1: Left' and root.child(1).text(0)=='2: Right'
    assert root.child(1).checkState(0)==Qt.CheckState.Unchecked
    # Hide copied overlays to prove the numerical anatomy itself is painted.
    for label in copied[0].labels:c.segmentation.set_label_visible(copied[0].segmentation_id,label.value,False)
    c.segment_tools.changed();app.processEvents()
    frame=c.viewport_frame(0)
    image=w.viewports[0].image_label.pixmap().toImage()
    assert not image.isNull()
    finite=np.argwhere(np.isfinite(frame.pixels))
    assert max(image.pixelColor(int(x),int(y)).red() for y,x in finite)>0
    for y,x in np.argwhere(~np.isfinite(frame.pixels))[::11]:
        assert image.pixelColor(int(x),int(y)).red()==0
    canvas=w.viewports[0].image_label
    y,x=finite[len(finite)//2]
    coordinate=canvas.widget_to_image(canvas.image_to_widget(float(y),float(x)))
    np.testing.assert_allclose(coordinate,(y,x),atol=1e-6)
    dialog.close()
