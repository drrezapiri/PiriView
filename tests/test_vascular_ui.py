"""Actual Ctrl gestures, shared canvas, case checkpoints and explicit-save guards."""
from dataclasses import replace
import json
import zipfile
import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent, QCloseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QMessageBox
from piriview.app.vascular import path_plane
from piriview.core.events import WorkspaceChangeCancelled
from piriview.ui.vascular.presenter import VascularPresenter
from test_import_ui import app as app, viewer as viewer
from test_file_import import open_images, write_nifti
from test_viewer_workspaces import choose


@pytest.fixture
def scene(viewer, app, tmp_path):
    identity = open_images(viewer.controller, [write_nifti(tmp_path/'vessel.nii', np.zeros((24,24,24), np.int16))]).descriptors[0].dataset_id
    for cell, axis in enumerate(('axial','coronal','sagittal','axial')):
        viewer.controller.assign_series_to_cell(identity, cell_id=cell)
        viewer.controller.set_orientation(cell, axis)
        viewer.controller.set_slice(cell, 8)
    choose(viewer, 'vascular'); app.processEvents()
    ui = viewer.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    yield viewer, ui, identity
    viewer.controller.vascular.restore()


def pixel(view, row, column):
    return (view.image_label.image_to_widget(row, column) + QPointF(view.image_label.pos())).toPoint()


def click(w, row, column, cell=0, modifiers=Qt.KeyboardModifier.ControlModifier):
    QTest.mouseClick(w.viewports[cell], Qt.MouseButton.LeftButton, modifiers,
                     pos=pixel(w.viewports[cell], row, column))


def make_path(w, ui):
    ui.new_button.click(); click(w,8,6); click(w,8,16); click(w,16,16); ui.finish_button.click()
    assert len(w.controller.vascular.annotations.paths) >= 1
    return w.controller.vascular.get()


def test_create_finish_normal_click_navigation_and_smoothing(scene):
    w, ui, identity = scene
    ui.new_button.click(); assert w.controller.vascular.draft is not None
    w.crosshair_tool_button.setChecked(True)
    click(w, 4, 4, modifiers=Qt.KeyboardModifier.NoModifier)
    assert w.navigation.crosshair() is not None and not w.controller.vascular.draft[3]
    click(w, 8, 6); click(w,8,16); click(w,16,16)
    assert len(w.controller.vascular.draft[3]) == 3
    ui.finish_button.click()
    item = w.controller.vascular.get()
    assert item.source.image_id == identity and item.method == 'manual' and len(item.points) == 3
    assert ui.paths.count() == 1 and w.controller.vascular.dirty
    before = item.points
    ui.smooth_button.click(); assert w.controller.vascular.get().smooth
    assert w.controller.vascular.get().points == before
    ui.original_button.click(); assert not w.controller.vascular.get().smooth
    assert w.controller.vascular.get().curve == before
    assert 'Unsaved' in ui.state_label.text()


def test_ctrl_drag_one_point_keeps_other_points_and_off_plane_coordinate(scene, app):
    w, ui, _ = scene; item = make_path(w, ui)
    ui.edit_button.setChecked(True)
    view = w.viewports[0]; start = pixel(view,8,6); end = pixel(view,11,7)
    plane = path_plane(w.controller,0)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, start)
    QApplication = __import__('PySide6.QtWidgets', fromlist=['QApplication']).QApplication
    QApplication.sendEvent(view, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(end), QPointF(view.mapToGlobal(end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, end)
    app.processEvents()
    edited = w.controller.vascular.get()
    assert edited.points[0] != item.points[0] and edited.points[1:] == item.points[1:]
    assert plane.signed_distance(edited.points[0]) == pytest.approx(plane.signed_distance(item.points[0]))
    assert ui.service.selected_point == 0
    ui.undo_button.click(); assert ui.service.annotations.paths[0].points == item.points


def test_insert_delete_cancel_and_independent_visibility_selection(scene, app):
    w, ui, _ = scene; first = make_path(w, ui)
    ui.points.setCurrentRow(0); ui.insert_button.click(); click(w,8,11)
    assert len(ui.service.get().points) == 4
    ui.delete_point_button.click(); assert ui.service.get().points == first.points
    second = make_path(w, ui)
    assert first.path_id != second.path_id and ui.paths.count() == 2
    assert all(p.visible for p in ui.service.annotations.paths)
    selected = ui.service.selected_id
    item = ui.paths.item(0)
    rect = ui.paths.visualItemRect(item)
    QTest.mouseClick(ui.paths.viewport(), Qt.MouseButton.LeftButton, pos=rect.topLeft()+__import__('PySide6.QtCore',fromlist=['QPoint']).QPoint(8,rect.height()//2))
    assert ui.service.selected_id == selected and not ui.service.get(first.path_id).visible
    assert ui.service.get(second.path_id).visible
    ui.new_button.click(); click(w,9,9); ui.cancel_button.click()
    assert ui.service.draft is None and len(ui.service.annotations.paths) == 2


def test_switching_keeps_dirty_points_and_no_duplicate_layers(scene, app, monkeypatch):
    w, ui, _ = scene; item = make_path(w, ui)
    nav = w.navigation.workspace_snapshot(); data = w.imaging.loaded_dataset(item.source.image_id)
    layers = [dict(v.image_label.annotation_layers) for v in w.viewports]
    assert all(set(layer) == {'seed-preview', 'vascular'} for layer in layers)
    for _ in range(5):
        choose(w,'standard'); choose(w,'vascular'); app.processEvents()
    assert w.controller.vascular.get() == item and ui.service.dirty
    assert w.navigation.workspace_snapshot() == nav and w.imaging.loaded_dataset(item.source.image_id) is data
    # SMART-01 adds its own shared preview layer. Switching must preserve both
    # exact callback identities, with no duplicates or replaced owners.
    assert [dict(v.image_label.annotation_layers) for v in w.viewports] == layers
    choose(w,'standard')
    count = len(ui.service.annotations.paths)
    click(w,3,4)
    assert len(ui.service.annotations.paths) == count


def test_save_reopen_multiple_paths_source_geometry_and_no_segmentation(scene, tmp_path, monkeypatch, app):
    w, ui, _ = scene; first = make_path(w,ui); second = make_path(w,ui)
    ui.service.update(name='Right branch', smooth=True, visible=False); w.controller.notify_vascular_changed()
    path = tmp_path/'paths.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(path),''))
    assert not w.controller.segmentation.maps()
    w.project_actions.save_action.trigger(); assert path.is_file() and not ui.service.dirty
    old = ui.service.annotations
    with zipfile.ZipFile(path) as archive:
        manifest=json.loads(archive.read('manifest.json'))
    assert manifest['project_format_version'] == 46
    assert len(manifest['vascular_annotations']['paths']) == 2
    ui.service.select(first.path_id); ui.service.update(name='Unsaved name'); w.controller.notify_vascular_changed()
    doc,resolver=w.controller.read_project(path)
    prepared=w.controller.prepare_project(doc,resolver)
    w.controller.commit_project(prepared,path,w.controller.project_stamp(),_reviewed=True)
    app.processEvents()
    assert ui.service.annotations == old and not ui.service.dirty
    assert ui.service.get(second.path_id).smooth and not ui.service.get(second.path_id).visible


@pytest.mark.parametrize('choice,leaves',[(QMessageBox.StandardButton.Cancel,False),
    (QMessageBox.StandardButton.Discard,True),(QMessageBox.StandardButton.Save,True)])
def test_leave_case_save_discard_cancel(scene,tmp_path,monkeypatch,choice,leaves):
    w,ui,_=scene; make_path(w,ui)
    original=ui.service.annotations
    prepared=open_replacement(w,tmp_path)
    monkeypatch.setattr(QMessageBox,'question',lambda *a:choice)
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(tmp_path/'saved.piriview'),''))
    if leaves:
        w.controller.commit_import(prepared)
        assert not ui.service.annotations.paths and not ui.service.dirty
        assert (tmp_path/'saved.piriview').is_file() == (choice==QMessageBox.StandardButton.Save)
    else:
        with pytest.raises(WorkspaceChangeCancelled): w.controller.commit_import(prepared)
        assert ui.service.annotations == original and ui.service.dirty


def open_replacement(w,tmp_path):
    from piriview.app.importing import ImportChoice, ImportRole
    scan=w.controller.scan_import([write_nifti(tmp_path/'other.nii')])
    return w.controller.prepare_import(scan,(ImportChoice(scan.candidates[0].key,ImportRole.IMAGE,reviewed=True),),replace_workspace=True)


def test_failed_save_blocks_close_and_leaving_and_preserves_original(scene,tmp_path,monkeypatch):
    w,ui,_=scene; make_path(w,ui); original=ui.service.annotations
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.StandardButton.Save)
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(tmp_path/'bad.piriview'),''))
    warnings=[];monkeypatch.setattr(QMessageBox,'warning',lambda *a:warnings.append(a[-1]))
    def failure(*a):raise OSError('synthetic disk full')
    monkeypatch.setattr(w.controller,'save_project',failure)
    event=QCloseEvent();w.closeEvent(event)
    assert not event.isAccepted() and ui.service.dirty and ui.service.annotations==original
    with pytest.raises(WorkspaceChangeCancelled):w.controller.commit_import(open_replacement(w,tmp_path))
    assert warnings and ui.service.dirty


def test_malformed_unknown_path_schema_does_not_replace_live_case(scene,tmp_path):
    w,ui,_=scene;make_path(w,ui)
    path=tmp_path/'case.piriview';w.controller.save_project(w.controller.capture_project(w.project_presentation()),path)
    with zipfile.ZipFile(path) as z:items={n:z.read(n) for n in z.namelist()}
    payload=json.loads(items['manifest.json']);payload['vascular_annotations']['schema_version']=99
    items['manifest.json']=json.dumps(payload).encode()
    with zipfile.ZipFile(tmp_path/'broken.piriview','w') as z:
        for name,data in items.items():z.writestr(name,data)
    before=ui.service.annotations
    with pytest.raises(ValueError,match='Unsupported vascular'):w.controller.read_project(tmp_path/'broken.piriview')
    assert ui.service.annotations==before


def test_batch_path_save_dirty_prompt_and_case_isolation(viewer, app, tmp_path, monkeypatch):
    from test_batch_ui import populate_batch
    cases=populate_batch(viewer,tmp_path);actions=viewer.batch_actions
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.StandardButton.Discard)
    assert actions.start(cases[0].case_id)
    choose(viewer,'vascular');app.processEvents()
    ui=viewer.workspace_manager.context_area.currentWidget().findChild(VascularPresenter)
    try:
        plane=path_plane(viewer.controller,0);ui.service.new(plane.source)
        ui.service.add(plane.point(1.,1.));ui.service.add(plane.point(2.,1.));ui.service.finish(viewer.controller.current_user)
        viewer.controller.notify_vascular_changed()
        assert actions.batch.content_dirty()
        monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.StandardButton.Cancel)
        assert not actions.move(1)
        viewer.project_actions.save_action.trigger()
        assert not ui.service.dirty and not actions.batch.content_dirty()
        first=ui.service.annotations
        assert actions.move(1) and not ui.service.annotations.paths
        assert actions.move(-1) and ui.service.annotations==first
        assert actions.end()
    finally:viewer.controller.vascular.restore()


def test_responsive_palette_icons_wrap_order_and_keep_hit_targets(scene,app):
    w,_,_=scene;p=w.tool_palettes
    p.set_batch_review_active(True);p.set_assignment_active(True)
    for width in (240,460):
        w.resize(1450,850);w.main_splitter.setSizes([150,750,width]);app.processEvents();app.processEvents()
        buttons=[item.widget() for item in p.selector.items if not item.isEmpty()]
        positions=[(b.y(),b.x()) for b in buttons]
        assert positions==sorted(positions)
        assert all(b.width()==42 and b.height()==42 and b.toolTip() and b.accessibleName() for b in buttons)
        if width==240:narrow=len({b.y() for b in buttons})
        else:assert len({b.y() for b in buttons})<narrow


def test_multi_image_source_binding_refuses_cross_image_points(scene,app,tmp_path):
    w,ui,identity=scene;first=make_path(w,ui)
    second=open_images(w.controller,[write_nifti(tmp_path/'second-source.nii',np.zeros((24,24,24),np.int16))]).descriptors[0].dataset_id
    w.controller.assign_series_to_cell(second,cell_id=0)
    assert ui.paths.count()==0
    assert not ui._visible.get(0)
    ui.new_button.click();click(w,8,6)
    before=ui.service.draft[3]
    click(w,10,10,cell=3)
    assert ui.service.draft[3]==before and 'original source' in ui.notice.text()
    ui.cancel_button.click()
    w.controller.assign_series_to_cell(identity,cell_id=0)
    assert ui.paths.count()==1 and ui.service.get(first.path_id)==first


def test_real_canvas_overlay_is_hidden_without_altering_image(scene,app):
    w,ui,_=scene;item=make_path(w,ui);view=w.viewports[0]
    app.processEvents();canvas=view.image_label
    capture=canvas.grab().toImage()
    local=(canvas.image_to_widget(8,6)*capture.devicePixelRatio()).toPoint()
    before=capture.pixelColor(local)
    assert before.red()>180 and before.green()>100 and before.blue()<150
    ui.service.update(visible=False);w.controller.notify_vascular_changed();app.processEvents()
    after=canvas.grab().toImage().pixelColor(local)
    assert after!=before
    assert np.all(w.imaging.loaded_dataset(item.source.image_id).volume==0)


def test_ctrl_add_on_all_native_planes_uses_displayed_physical_geometry(scene):
    w,ui,_=scene;ui.new_button.click()
    expected=[]
    for cell,coordinates in enumerate(((5,6),(7,8),(9,10))):
        expected.append(path_plane(w.controller,cell).geometry.patient_point(*coordinates))
        click(w,*coordinates,cell=cell)
    ui.finish_button.click()
    np.testing.assert_allclose(ui.service.get().points,expected,atol=.1)


def test_bad_saved_source_geometry_is_rejected_before_adoption(scene,tmp_path):
    w,ui,_=scene;make_path(w,ui)
    path=tmp_path/'source.piriview';w.controller.save_project(w.controller.capture_project(w.project_presentation()),path)
    document,resolver=w.controller.read_project(path)
    original=document.vascular_annotations.paths[0]
    wrong=replace(original,source=replace(original.source,image_id='unrelated-image'))
    corrupt=replace(document,vascular_annotations=replace(document.vascular_annotations,paths=(wrong,)))
    before=w.navigation.workspace_snapshot()
    with pytest.raises(ValueError,match='missing or incompatible source'):
        w.controller.prepare_project(corrupt,resolver)
    assert w.navigation.workspace_snapshot()==before and ui.service.get()==original


def test_format33_migrates_empty_annotations_without_claiming_paths(scene,tmp_path):
    from piriview.project.migrations import migrate_project_dict
    from piriview.project.codec import to_manifest
    w,ui,_=scene
    path=tmp_path/'legacy.piriview';w.controller.save_project(w.controller.capture_project(w.project_presentation()),path)
    document,_=w.controller.read_project(path)
    payload=to_manifest(document);payload.pop('vascular_annotations');payload['project_format_version']=33
    payload.pop('workspace_state')
    migrated=migrate_project_dict(payload)
    assert migrated['project_format_version']==46 and migrated['vascular_annotations']['paths']==[]
    assert migrated['vascular_annotations']['case_id']==document.project_provenance.project_id


def test_save_emits_ui_events_on_gui_thread(scene,tmp_path,monkeypatch):
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication
    w,ui,_=scene;make_path(w,ui)
    events=[]
    w.controller.subscribe(lambda event: events.append(QThread.currentThread()) if event.topic=='vascular_changed' else None)
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(tmp_path/'thread.piriview'),''))
    assert w.project_actions.save()
    assert events and all(thread==QApplication.instance().thread() for thread in events)


def test_oblique_ctrl_points_use_existing_plane_geometry(scene,app):
    from piriview.app.oblique import ObliqueWorkspace
    w,ui,_=scene
    oblique=ObliqueWorkspace(w.controller,0);oblique.set_angles((17,11,0));oblique.commit(0,0)
    app.processEvents()
    plane=path_plane(w.controller,0)
    assert w.navigation.state(0).orientation=='oblique'
    ui.new_button.click()
    row,column=((n-1)/2 for n in plane.shape)
    expected=plane.geometry.patient_point(row,column)
    click(w,row,column)
    click(w,row+2,column+2)
    ui.finish_button.click()
    assert len(ui.service.get().points)==2
    np.testing.assert_allclose(ui.service.get().points[0],expected,atol=.15)


def test_ctrl_double_click_does_not_maximize_while_drawing(scene):
    w,ui,_=scene;ui.new_button.click();before=w.workspace.presentation()
    QTest.mouseDClick(w.viewports[0],Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,
                     pos=pixel(w.viewports[0],8,6))
    assert w.workspace.presentation()==before



def test_insert_after_selected_point_preserves_requested_smoothing(scene):
    w,ui,_=scene;original=make_path(w,ui);ui.smooth_button.click()
    smoothed=ui.service.get()
    ui.points.setCurrentRow(1); ui.insert_button.click()
    w.controller.set_slice(0, 17)
    expected=path_plane(w.controller,0).geometry.patient_point(5,11)
    click(w,5,11)
    assert ui.service.get().smooth and len(ui.service.get().points)==4
    edited=ui.service.get()
    assert edited.points[:2]==original.points[:2] and edited.points[3:]==original.points[2:]
    np.testing.assert_allclose(edited.points[2],expected,atol=.1)
    assert edited.curve!=original.curve
    assert edited.smoothing_method==smoothed.smoothing_method
    assert edited.smoothing_iterations==smoothed.smoothing_iterations


def test_deleting_last_path_still_shows_unsaved_and_is_undoable(scene,monkeypatch):
    w,ui,_=scene;item=make_path(w,ui);ui.service.mark_saved()
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.StandardButton.Yes)
    ui.delete_button.click()
    assert not ui.service.annotations.paths and ui.service.dirty and 'Unsaved' in ui.state_label.text()
    ui.undo_button.click();assert ui.service.annotations.paths==(item,) and not ui.service.dirty


@pytest.mark.parametrize('after', [0, 1, 2])
@pytest.mark.parametrize('orientation', ['axial', 'coronal', 'sagittal', 'oblique'])
def test_ordered_insert_on_remote_slice_via_numbered_list(scene, app, after, orientation):
    from piriview.app.oblique import ObliqueWorkspace
    w, ui, _ = scene
    original = make_path(w, ui)
    ui.service.mark_saved()
    ui.refresh()
    assert not ui.insert_button.isEnabled()
    ui.points_toggle.click()
    assert not ui.points.isHidden()
    # A real list click selects through the same service as a visible handle.
    rect = ui.points.visualItemRect(ui.points.item(after))
    QTest.mouseClick(ui.points.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    assert ui.service.selected_point == after and not ui.service.dirty
    assert ui.insert_button.toolTip().startswith(f'Insert after Point {after + 1}')
    ui.insert_button.click()
    if orientation == 'oblique':
        oblique = ObliqueWorkspace(w.controller, 0)
        oblique.set_angles((17, 11, 0)); oblique.commit(0, 0)
    else:
        w.controller.set_orientation(0, orientation)
    w.controller.set_slice(0, 17)
    app.processEvents()
    plane = path_plane(w.controller, 0)
    assert not ui.hit_point(w.viewports[0], w.viewports[0].image_label.image_to_widget(5, 11))
    from piriview.vascular.projection import clipped_segments
    assert not clipped_segments(original.points, plane)
    assert ui.service.selected_point == after and ui.insert_button.isChecked()
    view = w.viewports[0]
    target = pixel(view, 5, 11)
    image_pixel = view.image_label.widget_to_image(QPointF(target) - QPointF(view.image_label.pos()))
    expected = plane.geometry.patient_point(*image_pixel)
    # Insertion mode must not steal ordinary navigation clicks.
    w.crosshair_tool_button.setChecked(True)
    click(w, 5, 11, modifiers=Qt.KeyboardModifier.NoModifier)
    assert ui.service.get() == original and w.navigation.crosshair() is not None
    click(w, 5, 11)
    edited = ui.service.get()
    assert edited.points[:after + 1] == original.points[:after + 1]
    assert edited.points[after + 2:] == original.points[after + 1:]
    np.testing.assert_allclose(edited.points[after + 1], expected, atol=1e-9)
    assert ui.service.dirty and ui.service.selected_point == after + 1
    assert ui.points.currentRow() == after + 1
    assert [ui.points.item(i).text() for i in range(ui.points.count())] == [f'Point {i}' for i in range(1, 5)]
    assert ui.insert_button.toolTip().startswith(f'Insert after Point {after + 2}')
    ui.undo_button.click()
    assert ui.service.annotations.paths == (original,) and not ui.service.dirty
    ui.redo_button.click()
    assert ui.service.annotations.paths == (edited,) and ui.service.dirty
    ui.paths.setCurrentRow(0)
    ui.points.setCurrentRow(after + 1)
    ui.delete_point_button.click()
    assert ui.service.get().points == original.points
    assert [ui.points.item(i).text() for i in range(ui.points.count())] == ['Point 1', 'Point 2', 'Point 3']


def test_handle_selection_updates_list_and_ctrl_drag_still_moves_in_insert_mode(scene, app):
    from PySide6.QtWidgets import QApplication
    w, ui, _ = scene
    original = make_path(w, ui)
    ui.points.setCurrentRow(0); ui.insert_button.click()
    click(w, 8, 16)
    assert ui.service.selected_point == 1 and ui.points.currentRow() == 1
    assert ui.insert_button.toolTip().startswith('Insert after Point 2')
    assert ui.service.get() == original
    view = w.viewports[0]
    start, end = pixel(view, 8, 16), pixel(view, 10, 18)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, start)
    QApplication.sendEvent(view, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(end), QPointF(view.mapToGlobal(end)),
        Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, end)
    assert len(ui.service.get().points) == 3
    assert ui.service.get().points[0] == original.points[0] and ui.service.get().points[2] == original.points[2]
    assert ui.service.get().points[1] != original.points[1]


def test_insertion_refuses_unrelated_source_even_with_selected_point(scene, tmp_path):
    w, ui, _ = scene
    original = make_path(w, ui)
    ui.points.setCurrentRow(1); ui.insert_button.click()
    other = open_images(w.controller, [write_nifti(tmp_path/'unrelated.nii', np.zeros((24,24,24), np.int16))]).descriptors[0]
    w.controller.assign_series_to_cell(other.dataset_id, cell_id=3)
    plane = path_plane(w.controller, 3)
    with pytest.raises(ValueError, match='original source image'):
        ui.insert(plane, (5, 11))
    assert ui.service.get() == original
    click(w, 5, 11, cell=3)
    assert ui.service.get() == original


def test_ctrl_s_save_as_close_and_reopen_with_unsaved_vascular_changes(scene, app, tmp_path, monkeypatch):
    from piriview.ui.main_window import MainWindow
    from PySide6.QtWidgets import QToolButton
    w, ui, _ = scene
    first = tmp_path/'original.piriview'
    saved_as = tmp_path/'copy.piriview'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(first), ''))
    assert w.project_actions.save()
    assert not any(b.text() == 'Save paths with case' for b in ui.panel.findChildren(QToolButton))
    original_bytes = first.read_bytes()
    original = make_path(w, ui)
    assert ui.service.dirty and first.read_bytes() == original_bytes
    choose(w, 'standard')
    assert ui.service.dirty and first.read_bytes() == original_bytes
    # Exercise the installed keyboard shortcut, with VASC inactive.
    w.activateWindow(); w.setFocus(); app.processEvents()
    QTest.keyClick(w, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert not ui.service.dirty and first.read_bytes() != original_bytes
    document, _ = w.controller.read_project(first)
    assert document.vascular_annotations.paths == (original,)
    ui.service.update(name='Saved As path'); w.controller.notify_vascular_changed()
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(saved_as), ''))
    w.project_actions.save_as_action.trigger()
    assert saved_as.exists() and not ui.service.dirty
    assert w.controller.projects.path == str(saved_as)
    expected = ui.service.annotations
    assert w.close()
    reopened = MainWindow()
    reopened.show(); app.processEvents()
    try:
        monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(saved_as), ''))
        monkeypatch.setattr(reopened.project_actions, '_review', lambda doc: QMessageBox.StandardButton.Open)
        reopened.project_actions.open(); app.processEvents()
        assert reopened.controller.vascular.annotations == expected
        assert not reopened.controller.vascular.dirty
    finally:
        reopened.close(); reopened.deleteLater(); app.processEvents()


@pytest.mark.parametrize('orientation', ['axial', 'sagittal', 'coronal', 'oblique'])
def test_insert_respects_anisotropic_rotated_source_and_pan_zoom(scene, tmp_path, app, orientation):
    from piriview.app.oblique import ObliqueWorkspace
    w, ui, _ = scene
    angle = np.deg2rad(28)
    affine = np.array([[.8*np.cos(angle), -1.7*np.sin(angle), 0, 31],
                       [.8*np.sin(angle), 1.7*np.cos(angle), 0, -24],
                       [0, 0, 3.2, 12], [0, 0, 0, 1]])
    descriptor = open_images(w.controller, [write_nifti(tmp_path/'anisotropic.nii',
        np.zeros((24,24,24), np.int16), affine)]).descriptors[0]
    w.controller.assign_series_to_cell(descriptor.dataset_id, cell_id=0)
    original = make_path(w, ui)
    ui.points.setCurrentRow(2); ui.insert_button.click()
    if orientation == 'oblique':
        oblique = ObliqueWorkspace(w.controller, 0)
        oblique.set_angles((13, 9, 0)); oblique.commit(0, 0)
    else:
        w.controller.set_orientation(0, orientation)
    w.controller.set_slice(0, 13)
    w.controller.change_view(0, 'zoom', steps=1)
    w.controller.change_view(0, 'pan', x=.05, y=-.04)
    app.processEvents()
    view = w.viewports[0]; plane = path_plane(w.controller, 0)
    target_row, target_col = ((n - 1) / 2 for n in plane.shape)
    pos = pixel(view, target_row, target_col)
    row, col = view.image_label.widget_to_image(QPointF(pos) - QPointF(view.image_label.pos()))
    expected = np.asarray(plane.geometry.origin) + row*np.asarray(plane.geometry.row_step) + col*np.asarray(plane.geometry.column_step)
    assert plane.point(row, col) is not None
    click(w, target_row, target_col)
    assert ui.service.get().points[:3] == original.points
    np.testing.assert_allclose(ui.service.get().points[3], expected, atol=1e-9)


@pytest.mark.parametrize('choice, closes', [(QMessageBox.StandardButton.Cancel, False),
    (QMessageBox.StandardButton.Discard, True), (QMessageBox.StandardButton.Save, True)])
def test_project_close_save_discard_cancel_for_unsaved_paths(scene, tmp_path, monkeypatch, choice, closes):
    w, ui, _ = scene
    original = make_path(w, ui)
    path = tmp_path/'close.piriview'
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: choice)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    assert w.close() == closes
    assert ui.service.get() == original
    assert path.exists() == (choice == QMessageBox.StandardButton.Save)
    assert ui.service.dirty == (choice != QMessageBox.StandardButton.Save)


def test_cancelled_save_keeps_unsaved_project_paths_and_blocks_departure(scene, tmp_path, monkeypatch):
    w, ui, _ = scene
    original = make_path(w, ui)
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: ('', ''))
    assert not w.project_actions.save() and ui.service.dirty
    assert w.controller.projects.path is None and ui.service.get() == original
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Save)
    assert not w.close() and ui.service.dirty
    with pytest.raises(WorkspaceChangeCancelled):
        w.controller.commit_import(open_replacement(w, tmp_path))
    assert ui.service.get() == original and ui.service.dirty



def test_numbered_list_can_select_a_point_already_off_slice(scene):
    w, ui, _ = scene
    original = make_path(w, ui)
    ui.service.mark_saved(); ui.refresh()
    w.controller.set_slice(0, 17)
    assert not ui._visible[0][0][2]
    ui.points_toggle.click(); ui.points.setCurrentRow(1)
    assert ui.service.selected_point == 1 and ui.points.currentRow() == 1
    assert ui.insert_button.toolTip().startswith('Insert after Point 2') and not ui.service.dirty
    ui.insert_button.click(); click(w, 5, 11)
    assert ui.service.get().points[:2] == original.points[:2]
    assert ui.service.get().points[3:] == original.points[2:]



def test_selected_path_point_labels_follow_visibility_order_and_physical_projection(scene, app):
    w, ui, _ = scene
    original = make_path(w, ui)
    other = make_path(w, ui)
    ui.service.select(original.path_id); w.controller.notify_vascular_changed()
    assert [entry[1] for entry in ui.point_labels(0)] == ['P1', 'P2', 'P3']
    for cell in range(4):
        plane = path_plane(w.controller, cell)
        expected = [(i, plane.pixel(p)) for i,p in enumerate(original.points)
                    if abs(plane.signed_distance(p)) <= plane.half_thickness + 1e-8]
        labels = ui.point_labels(cell)
        assert [entry[0] for entry in labels] == [i for i,_ in expected]
        np.testing.assert_allclose([entry[2] for entry in labels], [p for _,p in expected])
    ui.points.setCurrentRow(1)
    assert [(title, chosen) for _,title,_,chosen in ui.point_labels(0)] == [('P1',False),('P2',True),('P3',False)]
    app.processEvents()
    canvas=w.viewports[0].image_label
    plane=path_plane(w.controller,0)
    capture=canvas.grab().toImage()
    local=canvas.image_to_widget(*plane.pixel(original.points[1]))
    color=capture.pixelColor((local*capture.devicePixelRatio()).toPoint())
    assert min(color.red(),color.green(),color.blue()) > 210
    ui.insert_button.click();click(w,12,12)
    assert [entry[1] for entry in ui.point_labels(0)] == ['P1','P2','P3','P4']
    ui.delete_point_button.click()
    assert [entry[1] for entry in ui.point_labels(0)] == ['P1','P2','P3']
    ui.service.update(visible=False);w.controller.notify_vascular_changed()
    assert not ui.point_labels(0) and any(row[0]==other.path_id for row in ui._visible[0])


def test_interpolating_and_legacy_paths_save_reopen_without_silent_conversion(scene, tmp_path, monkeypatch, app):
    from piriview.vascular.interpolation import INTERPOLATING_METHOD
    from piriview.vascular.models import smooth_points
    w,ui,_=scene
    legacy=make_path(w,ui)
    ui.service.update(smooth=True);w.controller.notify_vascular_changed()
    legacy=ui.service.get()
    assert legacy.smoothing_method=='chaikin-v1' and ui.smooth_button.isEnabled()
    new=make_path(w,ui);ui.smooth_button.click();new=ui.service.get()
    assert new.smoothing_method==INTERPOLATING_METHOD and new.curve[::16]==new.points
    ui.original_button.click();assert ui.service.get().curve==new.points
    ui.smooth_button.click();assert ui.service.get().curve==new.curve
    path=tmp_path/'two-methods.piriview'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args:(str(path),''))
    assert w.project_actions.save() and not ui.service.dirty
    expected=ui.service.annotations
    monkeypatch.setattr(QFileDialog,'getOpenFileName',lambda *args:(str(path),''))
    monkeypatch.setattr(w.project_actions,'_review',lambda *args:QMessageBox.StandardButton.Discard)
    w.project_actions.open();app.processEvents()
    assert ui.service.annotations==expected and not ui.service.dirty
    assert ui.service.get(legacy.path_id).curve==smooth_points(legacy.points,legacy.smoothing_iterations)
    ui.paths.setCurrentRow(0)
    assert ui.smooth_button.isEnabled()
    ui.smooth_button.click()
    assert ui.service.get().smoothing_method==INTERPOLATING_METHOD and ui.service.dirty
    assert ui.service.get().points==legacy.points
    ui.undo_button.click()
    assert ui.service.get(legacy.path_id)==legacy and not ui.service.dirty
