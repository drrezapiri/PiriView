"""LUNG-04.1 real controls, palette lifecycle and confirmed independent deletion."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from test_import_ui import app,viewer
from test_lung_packages_ui import ready
from test_lung_results_ui import controls,select
from test_viewer_workspaces import choose
from piriview.segmentation.packages import PackageLibrary,PackageStep as Step
from piriview.segmentation.postprocessing import OPERATIONS
from piriview.ui.package_editor import PackageEditor


def test_empty_editor_and_every_operation_can_be_added_directly(app,tmp_path):
    library=PackageLibrary(tmp_path/'packages.json');editor=PackageEditor(library)
    editor.show();editor.name.setText('Named only')
    assert editor.steps==[] and editor.list.count()==0 and editor.add.isEnabled()
    editor.save();assert '1–100' in editor.status.text() and library.load()==()
    editor.add.click();assert not editor.steps and 'Choose an operation' in editor.status.text()
    for operation in OPERATIONS:
        editor.new_operation.setCurrentIndex(editor.new_operation.findData(operation));editor.add.click()
        assert editor.steps[-1].operation==operation
        editor.steps[-1].__post_init__()
        assert editor.controls.operation.currentData()==operation
        editor.remove.click();assert editor.steps==[]
    editor.new_operation.setCurrentIndex(editor.new_operation.findData('smooth'));editor.add.click()
    editor.controls.radius.setValue(2.5);editor.controls.scope.setCurrentIndex(editor.controls.scope.findData('slices'))
    editor.controls.orientation.setCurrentIndex(editor.controls.orientation.findData('coronal'))
    editor.new_operation.setCurrentIndex(editor.new_operation.findData('remove_small'));editor.add.click()
    editor.controls.limit.setValue(7);editor.up.click();editor.save()
    saved=library.load()[0]
    assert saved.steps==(Step('remove_small',size_limit=7),Step('smooth','slices','coronal',2.5))
    other=PackageEditor(library,saved);other.controls.operation.setCurrentIndex(other.controls.operation.findData('close'))
    other.remove.click();other.reject();assert library.load()==(saved,)
    editor.deleteLater();other.deleteLater()


@pytest.mark.parametrize('path',['edit','icon'])
def test_regular_palette_owns_visibility_editing_until_contextual_return(viewer,app,tmp_path,monkeypatch,path):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller;_,results=controls(viewer)
    original=results.selected_id;post.apply.click();processed=results.selected_id
    before={m.segmentation_id:m for m in c.segmentation.maps()}
    assert c.segment_display_provider is not None
    if path=='edit':results.edit.click()
    else:viewer.tool_palettes.buttons['segment'].click()
    assert c.segment_display_provider is None
    assert all(c.segmentation.get(i) is m for i,m in before.items())
    ids={l.label_id for i in (original,processed) for l in c.segmentation.get(i).labels}
    for cell in range(3):
        shown={l.label_id for p in c.viewport_frame(cell).label_planes for l in p.labels if l.visible}
        assert ids<=shown
    c.set_segment_visible(0,original,1,False);c.set_segment_visible(0,processed,2,False)
    c.segment_tools.changed();results.refresh();post.refresh()
    assert c.segment_display_provider is None
    shown={l.label_id for p in c.viewport_frame(0).label_planes for l in p.labels if l.visible}
    assert c.segmentation.label((original,1))[1].label_id not in shown
    assert c.segmentation.label((processed,2))[1].label_id not in shown
    c.segment_tools.select(0,(processed,1))
    c.segmentation.update_label((processed,1),name='Editable',locked=True);c.segment_tools.changed()
    assert viewer.segment_controls.undo_button.isEnabled()
    viewer.segment_controls.undo_button.click()
    assert c.segmentation.label((processed,1))[1].name=='Perfusion defect'
    # Paint through the normal palette and authoritative edit target.
    from piriview.segmentation.service import sample_labels
    target=c.segment_tools.target(0)
    before_edit=c.segmentation.get(processed).values.copy()
    sampled=sample_labels(c.segmentation.get(processed),target.source_plane,target.shape)
    point=tuple(np.argwhere(sampled==2)[0])
    c.segment_tools.gesture(0,'begin',point,1,False,None)
    c.segment_tools.gesture(0,'finish',point,1,False,None)
    assert c.segmentation.stroke is None and c.segment_display_provider is None
    painted=c.segmentation.get(processed).values.copy()
    assert not np.array_equal(painted,before_edit)
    c.segment_tools.gesture(0,'begin',point,1,True,None)
    c.segment_tools.gesture(0,'finish',point,1,True,None)
    assert not np.array_equal(c.segmentation.get(processed).values,painted)
    viewer.segment_controls.undo_button.click();np.testing.assert_array_equal(c.segmentation.get(processed).values,painted)
    viewer.segment_controls.undo_button.click();np.testing.assert_array_equal(c.segmentation.get(processed).values,before_edit)
    styles=tuple((m.segmentation_id,m.labels) for m in c.segmentation.maps())
    viewer.tool_palettes.select('workspace');select(results,processed)
    assert c.segment_display_provider is not None
    assert all(len(c.viewport_frame(i).label_planes)==1 for i in range(3))
    assert tuple((m.segmentation_id,m.labels) for m in c.segmentation.maps())==styles
    choose(viewer,'standard');assert c.segment_display_provider is None
    choose(viewer,'lung');viewer.tool_palettes.buttons['segment'].click()
    choose(viewer,'standard');choose(viewer,'lung')
    assert viewer.tool_palettes.current_key()=='segment' and c.segment_display_provider is None
    c.segment_tools.changed();assert c.segment_display_provider is None


def test_independent_confirmed_deletes_update_every_palette(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller;_,results=controls(viewer)
    original=results.selected_id;post.apply.click();first=results.selected_id
    select(results,original);post.apply.click();second=results.selected_id
    package=post.selected_package();snapshots=c.segmentation.maps();provenance=c.segmentation.get(first).association
    monkeypatch.setattr(QMessageBox,'question',lambda *a,**k:QMessageBox.StandardButton.No)
    post.delete.click();results.delete.click()
    assert post.library.load()==(package,) and c.segmentation.maps()==snapshots
    questions=[]
    def yes(*args,**kwargs):questions.append(args[2]);return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox,'question',yes)
    post.delete.click()
    assert not post.library.load() and post.choice.currentData() is None and not post.delete.isEnabled()
    assert c.segmentation.maps()==snapshots and c.segmentation.get(first).association==provenance
    post.library.save(package);post.reload(package.package_id)
    assert results.delete.isEnabled();results.delete.click()
    assert c.segmentation.selected is None and results.selected_id is None
    assert second not in {m.segmentation_id for m in c.segmentation.maps()}
    assert first in {m.segmentation_id for m in c.segmentation.maps()} and post.library.load()==(package,)
    assert any('POST PROCESS 2' in q and 'cannot be undone' in q for q in questions)
    assert all(not c.viewport_frame(i).label_planes for i in range(3))
    viewer.tool_palettes.select('segment')
    tree=viewer.segment_controls.tree
    assert second not in {tree.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole) for i in range(tree.topLevelItemCount())}
    viewer.tool_palettes.select('workspace')
    for identity in (original,ui.source.mask.segmentation_id,ui.source.background.masked_metadata['segmentation_id']):
        select(results,identity);assert not results.delete.isEnabled()


@pytest.mark.parametrize('change',['selection','locked','case','missing','package_stale','io'])
def test_confirmation_revalidates_and_does_not_partly_delete(viewer,app,tmp_path,monkeypatch,change):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);c=viewer.controller;_,results=controls(viewer)
    post.apply.click();identity=results.selected_id;package=post.selected_package()
    def confirm(*a,**k):
        if change=='selection':select(results,ui.source.mask.segmentation_id)
        if change=='locked':c.segmentation.update_label((identity,1),locked=True)
        if change=='case':choose(viewer,'standard')
        if change=='missing':post.library.delete(package.package_id,expected=package)
        if change=='package_stale':post.library.save(replace(package,name='Other editor'),expected=package)
        if change=='io':monkeypatch.setattr('piriview.segmentation.packages.os.replace',lambda *a:(_ for _ in ()).throw(OSError('disk failure')))
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox,'question',confirm)
    if change in ('missing','package_stale','io'):post.delete.click()
    else:results.delete.click()
    assert identity in {m.segmentation_id for m in c.segmentation.maps()}
    assert results.message.text() or post.status.text()


def test_execution_disables_both_delete_controls(viewer,app,tmp_path,monkeypatch):
    ui,post=ready(viewer,app,tmp_path,monkeypatch);_,results=controls(viewer)
    def run(*a):
        assert not results.delete.isEnabled() and not post.delete.isEnabled() and not post.edit.isEnabled()
        post.delete_package();results.delete_selected()
        raise ValueError('cancel')
    monkeypatch.setattr('piriview.ui.workspaces.lung_postprocessing.run_package_task',run)
    post.apply.click();assert post.delete.isEnabled() and not results.busy
