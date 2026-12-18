"""Grouped real MASK results, selected-result export and ordinary Viewer gestures."""
import json
import threading
import zipfile

from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMenu

from piriview.ui.series_thumbnails import GROUP_ROLE,PARENT_ROLE,SEGMENTATION_ROLE,PREVIEW_ROLE
from piriview.ui.masked_export import MaskedExportDialog,show_masked_export
from piriview.ui.mask_volume import MaskVolumeDialog,show_mask_volume
from piriview.project.masked_export import capture_masked_package
from test_import_ui import app,viewer
from test_mask_volume_refinement import masked_fusion
from test_project import save,reload_into
from test_scroll_sync_ui import wheel


def items(widget):
    return [widget.item(i) for i in range(widget.count())]


def setup(viewer,tmp_path):
    c,f,mask,base,overlay=masked_fusion(tmp_path,viewer.controller)
    viewer._refresh_series_list()
    return c,f,mask,base,overlay


def test_group_collapsed_children_selection_keyboard_reference_thumbnails(viewer,app,tmp_path,monkeypatch):
    c,f,mask,base,overlay=setup(viewer,tmp_path)
    widget=viewer.series_list
    parent=next(i for i in items(widget) if i.data(GROUP_ROLE))
    children=[i for i in items(widget) if i.data(PARENT_ROLE)==f.dataset_id]
    assert len(children)==3 and all(i.isHidden() for i in children)
    assert sum(not i.isHidden() and bool(i.data(GROUP_ROLE)) for i in items(widget))==1
    assert {i.data(Qt.ItemDataRole.UserRole) for i in items(widget) if not i.isHidden()}=={
        base.dataset_id,overlay.dataset_id,c.imaging.series()[2].dataset_id,f.dataset_id}
    # Collapsed sources have no thumbnail jobs. Expanding requests existing IDs,
    # never extra datasets or label storage.
    batches=[]
    monkeypatch.setattr(widget.thumbnails,'request',lambda requests:batches.append(tuple(r.descriptor.dataset_id for r in requests)))
    widget._request_previews()
    assert f.base_dataset_id not in batches[-1] and f.overlay_dataset_id not in batches[-1]
    widget.setCurrentItem(parent);QTest.keyClick(widget,Qt.Key.Key_Right)
    assert not any(i.isHidden() for i in children)
    QTest.keyClick(widget,Qt.Key.Key_Left)
    widget.scrollToItem(parent);app.processEvents()
    rect=widget.visualItemRect(parent)
    QTest.mouseClick(widget.viewport(),Qt.MouseButton.LeftButton,pos=rect.topLeft()+QPoint(15,15))
    assert not any(i.isHidden() for i in children)
    assert {f.base_dataset_id,f.overlay_dataset_id} <= set(batches[-1])
    widget.setCurrentItem(children[1]);widget.itemActivated.emit(children[1])
    assert c.navigation.context(c.active_cell_id())['dataset_id']==f.overlay_dataset_id
    assert widget.selected_dataset_id()==f.overlay_dataset_id
    targeted=[]
    monkeypatch.setattr(MaskVolumeDialog,'exec',lambda self:targeted.append(self.target) or 0)
    show_mask_volume(viewer)
    assert targeted==[f.overlay_dataset_id]
    selected=widget.selected_dataset_id();widget.verticalScrollBar().setValue(70)
    position=widget.verticalScrollBar().value()
    viewer._refresh_series_list()
    assert widget.selected_dataset_id()==selected and widget.verticalScrollBar().value()==position
    child=next(i for i in items(widget) if i.data(Qt.ItemDataRole.UserRole)==selected)
    assert not child.isHidden()
    QTest.keyClick(widget,Qt.Key.Key_Left)
    assert widget.selected_dataset_id()==f.dataset_id
    assert all(i.isHidden() for i in items(widget) if i.data(PARENT_ROLE))
    widget.set_group_expanded(f.dataset_id,True)
    reference=next(i for i in items(widget) if i.data(SEGMENTATION_ROLE))
    widget.setCurrentItem(reference);widget.itemActivated.emit(reference)
    assert c.navigation.context(c.active_cell_id())['dataset_id']==f.base_dataset_id
    assert c.segmentation.selected==(mask.segmentation_id,1)
    assert viewer.tool_palettes.buttons['segment'].isChecked()
    assert c.segmentation.get(mask.segmentation_id) is mask
    # Render through the actual delegate at the process's configured DPI scale.
    app.processEvents()
    assert not widget.grab().isNull()
    reference=next(i for i in items(widget) if i.data(SEGMENTATION_ROLE))
    assert widget.visualItemRect(reference).height()>=40


def test_group_nested_selection_save_restore_and_export_context(viewer,app,tmp_path,monkeypatch):
    c,f,mask,*_=setup(viewer,tmp_path)
    widget=viewer.series_list
    child=next(i for i in items(widget) if i.data(Qt.ItemDataRole.UserRole)==f.overlay_dataset_id)
    widget.setCurrentItem(child)
    assert not child.isHidden()
    save(c,tmp_path/'selected.piriview',viewer.project_presentation())
    widget.set_group_expanded(f.dataset_id,False)
    reload_into(c,tmp_path/'selected.piriview');app.processEvents()
    assert widget.selected_dataset_id()==f.overlay_dataset_id
    assert not widget.currentItem().isHidden()
    selected=[]
    class ChooseExport(QMenu):
        def exec(self,position):
            actions={a.text():a for a in self.actions()}
            assert 'Series details…' in actions
            return actions['Export masked result…']
    monkeypatch.setattr('piriview.ui.series_details.QMenu',ChooseExport)
    monkeypatch.setattr('piriview.ui.masked_export.show_masked_export',lambda controller,identity,parent:selected.append(identity))
    widget.scrollToItem(widget.currentItem());app.processEvents()
    widget._show_context_menu(widget.visualItemRect(widget.currentItem()).center())
    assert selected==[f.overlay_dataset_id]
    assert capture_masked_package(c.imaging,c.segmentation,f.dataset_id).segmentation.segmentation_id==mask.segmentation_id
    c.assign_series_to_cell(f.base_dataset_id)
    child=next(i for i in items(widget) if i.data(Qt.ItemDataRole.UserRole)==f.overlay_dataset_id)
    widget.scrollToItem(child);app.processEvents()
    point=widget.visualItemRect(child).center()
    QTest.mouseClick(widget.viewport(),Qt.MouseButton.LeftButton,pos=point)
    QTest.mouseDClick(widget.viewport(),Qt.MouseButton.LeftButton,pos=point)
    app.processEvents()
    assert c.navigation.context(c.active_cell_id())['dataset_id']==f.overlay_dataset_id


def test_selected_export_standard_worker_and_advanced_controls(viewer,app,tmp_path,monkeypatch):
    import piriview.ui.masked_export as module
    c,f,*_=setup(viewer,tmp_path)
    snapshot=capture_masked_package(c.imaging,c.segmentation,f.dataset_id)
    dialog=MaskedExportDialog(snapshot,viewer);dialog.show();app.processEvents()
    assert not dialog.advanced.isChecked() and dialog.options.isHidden()
    dialog.advanced.click();app.processEvents()
    assert not dialog.options.isHidden() and not dialog.validity.isChecked()
    assert dialog.format.count()==2
    assert not dialog.grab().isNull()
    dialog.close()
    original=module.export_masked_package
    threads=[];gui=threading.get_ident();events=threading.Event()
    def export(*args,**kwargs):
        threads.append(threading.get_ident())
        assert events.wait(5),'Qt event loop blocked during export'
        return original(*args,**kwargs)
    monkeypatch.setattr(module,'export_masked_package',export)
    monkeypatch.setattr(MaskedExportDialog,'exec',lambda self:QDialog.DialogCode.Accepted)
    monkeypatch.setattr(module.QFileDialog,'getSaveFileName',lambda *args:(str(tmp_path/'viewer.zip'),'ZIP package (*.zip)'))
    messages=[]
    monkeypatch.setattr(module.QMessageBox,'information',lambda *args:messages.append(args[-1]))
    timer=QTimer();timer.setInterval(0);timer.timeout.connect(events.set);timer.start()
    try:show_masked_export(c,f.dataset_id,viewer)
    finally:timer.stop()
    assert threads and threads[0]!=gui and messages
    with zipfile.ZipFile(tmp_path/'viewer.zip') as package:
        assert len(package.namelist())==4
        assert json.loads(package.read('manifest.json'))['selected_dataset_id']==f.dataset_id


def test_viewer_sync_controls_wheel_slider_hidden_and_independent_display(viewer,app,tmp_path):
    c,f,*_=setup(viewer,tmp_path)
    ids=(f.base_dataset_id,f.overlay_dataset_id,f.dataset_id)
    for cell,identity in enumerate(ids):
        c.assign_series_to_cell(identity,cell_id=cell)
        c.set_slice(cell,0)
    controls=viewer.scroll_sync_controls
    for cell in range(3):controls.member_boxes[cell].click()
    wheel(viewer.viewports[0],1);app.processEvents()
    assert c.navigation.state(1).slice_index==0 # disabled control
    c.set_slice(0,0)
    controls.toggle.click();app.processEvents()
    before=[c.navigation.state(i).snapshot() for i in range(3)]
    wheel(viewer.viewports[0],1);app.processEvents()
    assert [c.navigation.state(i).slice_index for i in range(3)]==[1,3,1]
    wheel(viewer.viewports[1],-2);app.processEvents()
    assert [c.navigation.state(i).slice_index for i in range(3)]==[0,1,0]
    # Real slice slider path, in the opposite direction.
    viewport=viewer.viewports[1]
    slider=viewport.slice_scrollbar
    slider.setValue(3);app.processEvents()
    assert [c.navigation.state(i).slice_index for i in range(3)]==[1,3,1]
    for i,state in enumerate(before):
        after=c.navigation.state(i).snapshot()
        for key in ('window_center','window_width','zoom','pan','fusion_opacity'):
            if key in state:assert after[key]==state[key]
    controls.member_boxes[1].click()
    wheel(viewer.viewports[0],1);app.processEvents()
    assert c.navigation.state(1).slice_index==3
    c.navigation.set_visible_cells((0,1))
    hidden=c.navigation.state(2).snapshot()
    wheel(viewer.viewports[0],1);app.processEvents()
    assert c.navigation.state(2).snapshot()==hidden


def test_export_cancel_is_acknowledged_off_thread_without_publication(viewer,app,tmp_path,monkeypatch):
    import piriview.ui.masked_export as module
    from piriview.core.cancellation import ComputationCancelled
    c,f,*_=setup(viewer,tmp_path)
    monkeypatch.setattr(MaskedExportDialog,'exec',lambda self:QDialog.DialogCode.Accepted)
    monkeypatch.setattr(module.QFileDialog,'getSaveFileName',lambda *args:(str(tmp_path/'cancel.zip'),''))
    def export(snapshot,destination,cancel,**kwargs):
        assert cancel.wait(5),'Cancel was not delivered while worker ran'
        raise ComputationCancelled('Export cancelled; no package was published')
    monkeypatch.setattr(module,'export_masked_package',export)
    warnings=[]
    monkeypatch.setattr(module.QMessageBox,'warning',lambda *args:warnings.append(args[-1]))
    def cancel_visible():
        for dialog in app.topLevelWidgets():
            if isinstance(dialog,QDialog) and dialog.windowTitle()=='Export masked result' and dialog.isVisible():
                dialog.reject()
    timer=QTimer();timer.setInterval(10);timer.timeout.connect(cancel_visible);timer.start()
    try:show_masked_export(c,f.dataset_id,viewer)
    finally:timer.stop()
    assert warnings==['Export cancelled; no package was published']
    assert not (tmp_path/'cancel.zip').exists()
