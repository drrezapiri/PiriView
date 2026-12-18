"""LUNG-02 delegates to real MASK-01 publication and changes only view identities."""
import os
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGroupBox, QPushButton, QDialog

from piriview.core.workspace import CollageLayout
from piriview.core.cancellation import ComputationCancelled
from piriview.imaging.masked_volume import affine
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.ui.mask_volume import MaskVolumeDialog
from test_import_ui import app, viewer
from test_lung_workspace import pair, recipe, lung, identities
from test_viewer_workspaces import choose
from test_lung_sync_ui import enable, indices
from test_scroll_sync_ui import wheel


def mask_button(viewer):
    panel=viewer.workspace_manager.context_area.currentWidget()
    return next(b for b in panel.findChildren(QPushButton) if b.text()=='Mask Volumes…')


def scene(viewer, tmp_path, monkeypatch):
    import piriview.ui.mask_volume as module
    ids=pair(viewer,tmp_path)
    fusion=recipe(viewer,ids)
    source=viewer.imaging.loaded_dataset(ids[0])
    labels=np.zeros(source.shape,np.uint8)
    labels[1:8,1:8,1:8]=1
    mask=LabelMap('seg:lungs','','Lungs',labels,affine(source),ids[0],
        (SegmentLabel(1,'Lungs',(255,0,0)),),'Reviewed')
    viewer.controller.segmentation.commit((mask,),replace_workspace=False)
    monkeypatch.setattr(module.QStandardPaths,'writableLocation',lambda _:str(tmp_path/'outputs'))
    lung(viewer)
    viewer.workspace_presentations.load_fusion(fusion.dataset_id)
    # The global series selection is deliberately not the loaded Fusion.
    for row in range(viewer.series_list.count()):
        if viewer.series_list.item(row).data(Qt.ItemDataRole.UserRole)==ids[1]:
            viewer.series_list.setCurrentRow(row)
            break
    return ids,fusion,mask


def test_sections_and_mask_unavailable_until_loaded(viewer,tmp_path):
    lung(viewer)
    panel=viewer.workspace_manager.context_area.currentWidget()
    from piriview.ui.vascular.section import ToolSection
    assert [g.toggle.text() for g in panel.findChildren(ToolSection)]==['Volume Selection','Masking','Segmentation','Postprocessing','Quick Perfusion Defect']
    assert not mask_button(viewer).isEnabled()
    assert not mask_button(viewer).icon().isNull()
    assert mask_button(viewer).accessibleName() and mask_button(viewer).toolTip()
    with pytest.raises(ValueError,match='Load Fusion'):
        viewer.workspace_presentations.mask_volumes()


@pytest.mark.parametrize('layout,maximized',[(CollageLayout.ONE_PLUS_TWO,None),
    (CollageLayout.PAIR,None),(CollageLayout.GRID,None),(CollageLayout.SINGLE,None),
    (CollageLayout.ONE_PLUS_THREE,None),(CollageLayout.ONE_PLUS_TWO,2),(CollageLayout.GRID,3)])
def test_real_creation_targets_loaded_fusion_and_preserves_presentation(viewer,app,tmp_path,monkeypatch,layout,maximized):
    ids,fusion,mask=scene(viewer,tmp_path,monkeypatch)
    enable(viewer)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.GRID))
    viewer.controller.assign_series_to_cell(ids[0],cell_id=3)
    viewer.controller.change_view(3,'zoom',steps=2)
    viewer.controller.set_slice(3,2)
    fourth=viewer.navigation.context(3)
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(layout))
    if maximized is not None:viewer._toggle_cell_maximized(maximized)
    app.processEvents()
    before_layout=viewer.workspace.presentation()
    visible=viewer.navigation.visible_cell_ids()
    active=viewer.navigation.active_cell_id()
    sync=viewer.navigation.scroll_sync()
    owners=(viewer.controller,viewer.navigation,viewer.imaging,viewer.controller.segmentation)
    original_ids={d.dataset_id for d in viewer.controller.series_catalog()}
    originals={identity:viewer.imaging.loaded_dataset(identity) for identity in ids}
    published=[]
    def execute(dialog):
        dialog.show();app.processEvents()
        assert dialog.target==fusion.dataset_id
        assert dialog.controller is viewer.controller
        assert dialog.labels.count()==1 and dialog.crop.isChecked()
        dialog.select_all(True)
        dialog.create_volume()
        assert dialog.result_id and dialog.export.isEnabled(),dialog.message.text()
        result=viewer.imaging.fusion_descriptor(dialog.result_id)
        # Update happens at successful publication, while the existing export dialog stays open.
        assert identities(viewer)[:3]==(result.dataset_id,result.base_dataset_id,result.overlay_dataset_id)
        assert viewer.workspace.presentation()==before_layout
        assert viewer.navigation.visible_cell_ids()==visible
        assert viewer.navigation.active_cell_id()==active
        assert viewer.navigation.scroll_sync()==sync
        assert viewer.navigation.context(3)==fourth
        assert original_ids < {d.dataset_id for d in viewer.controller.series_catalog()}
        assert len(viewer.controller.series_catalog())==len(original_ids)+3
        assert all(viewer.imaging.loaded_dataset(identity) is source for identity,source in originals.items())
        assert viewer.controller.segmentation.get(mask.segmentation_id).values is mask.values
        copied=viewer.controller.segmentation.maps(result.base_dataset_id)
        assert len(copied)==1 and copied[0].segmentation_id!=mask.segmentation_id
        assert viewer.controller.segmentation.maps(result.overlay_dataset_id)[0] is copied[0]
        published.append(result)
        dialog.reject() # Close after creation must retain the successful replacement.
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click();app.processEvents()
    assert len(published)==1
    assert owners==(viewer.controller,viewer.navigation,viewer.imaging,viewer.controller.segmentation)
    assert viewer.workspace.presentation()==before_layout
    assert viewer.navigation.scroll_sync()==sync
    assert viewer.workspace_presentations.current_fusion()==published[0].dataset_id
    lung_state=viewer.navigation.workspace_snapshot()
    choose(viewer,'standard');choose(viewer,'vascular');choose(viewer,'lung')
    assert viewer.navigation.workspace_snapshot()==lung_state
    assert viewer.workspace.presentation()==before_layout
    # Hidden views become available through the existing layout controls.
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.ONE_PLUS_TWO))
    if viewer.workspace.maximized_cell_id is not None:viewer._toggle_cell_maximized(viewer.workspace.maximized_cell_id)
    app.processEvents()
    assert all(viewer.viewports[i].image_label.pixmap() for i in range(3))


@pytest.mark.parametrize('failure',['cancel','close','selection','worker','publication'])
def test_cancel_or_failure_preserves_cells_layout_and_catalogue(viewer,app,tmp_path,monkeypatch,failure):
    import piriview.ui.mask_volume as module
    scene(viewer,tmp_path,monkeypatch)
    viewer._toggle_cell_maximized(2)
    before=(viewer.navigation.workspace_snapshot(),viewer.workspace.presentation(),viewer.controller.series_catalog())
    def execute(dialog):
        if failure in ('cancel','close'):
            dialog.reject() if failure=='cancel' else dialog.close()
        else:
            if failure!='selection':dialog.select_all(True)
            def fail(*args,**kwargs):raise ComputationCancelled('Synthetic cancellation')
            if failure=='worker':monkeypatch.setattr(module,'prepare',fail)
            if failure=='publication':monkeypatch.setattr(module,'publish',fail)
            dialog.create_volume()
            assert dialog.result_id is None and not dialog.export.isEnabled()
            dialog.reject()
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click()
    assert (viewer.navigation.workspace_snapshot(),viewer.workspace.presentation(),viewer.controller.series_catalog())==before


def test_postpublication_view_failure_retains_durable_result_and_old_views(viewer,tmp_path,monkeypatch):
    ids,fusion,_=scene(viewer,tmp_path,monkeypatch)
    before=viewer.navigation.workspace_snapshot(),viewer.workspace.presentation()
    original=viewer.controller.assignment_context
    def context(identity):
        if identity not in (*ids,fusion.dataset_id):raise ValueError('Injected result view preparation failure')
        return original(identity)
    monkeypatch.setattr(viewer.controller,'assignment_context',context)
    def execute(dialog):
        dialog.select_all(True);dialog.create_volume()
        assert dialog.result_id and dialog.export.isEnabled()
        assert 'Result created; views were not replaced' in dialog.message.text()
        assert 'Injected result view preparation failure' in dialog.message.text()
        dialog.reject();return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click()
    assert (viewer.navigation.workspace_snapshot(),viewer.workspace.presentation())==before
    assert len(viewer.controller.series_catalog())==6


def test_repeated_create_uses_each_committed_identity_and_can_mask_again(viewer,tmp_path,monkeypatch):
    _,fusion,_=scene(viewer,tmp_path,monkeypatch)
    results=[]
    def execute(dialog):
        assert dialog.target==(fusion.dataset_id if not results else results[-1])
        for _ in range(2):
            dialog.select_all(True);dialog.create_volume()
            assert dialog.result_id and identities(viewer)[0]==dialog.result_id,dialog.message.text()
            results.append(dialog.result_id)
        dialog.reject();return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click();mask_button(viewer).click()
    assert len(set(results))==4


def test_masked_triplet_sync_uses_crop_origin_and_original_geometry(viewer,app,tmp_path,monkeypatch):
    scene(viewer,tmp_path,monkeypatch)
    enable(viewer)
    def execute(dialog):
        dialog.select_all(True);dialog.create_volume()
        assert dialog.result_id
        dialog.reject();return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click()
    # Original CT 1 mm crop begins at z=1; overlay 2 mm crop begins at z=2.
    result=viewer.imaging.fusion_descriptor(identities(viewer)[0])
    a=viewer.imaging.loaded_dataset(result.base_dataset_id)
    b=viewer.imaging.loaded_dataset(result.overlay_dataset_id)
    assert a.mpr_geometry.origin!=b.mpr_geometry.origin
    for source,position,expected in [(0,3,(3,3,1)),(1,5,(5,5,2)),(2,0,(1,1,0))]:
        viewer.controller.set_slice(source,position)
        assert indices(viewer)==expected
    viewer.scroll_sync_controls.toggle.click()
    before=indices(viewer)
    wheel(viewer.viewports[0],1)
    assert indices(viewer)[1:]==before[1:]


def test_masking_and_dialog_fit_normal_and_150_percent(viewer,app,tmp_path,monkeypatch):
    scene(viewer,tmp_path,monkeypatch)
    viewer.resize(1280,800);app.processEvents()
    from piriview.ui.vascular.section import ToolSection
    panel=viewer.workspace_manager.context_area.currentWidget()
    next(s for s in panel.findChildren(ToolSection) if s.toggle.text()=='Masking').toggle.click()
    button=mask_button(viewer)
    app.processEvents()
    assert button.isVisible() and button.width()>=button.minimumSizeHint().width()
    root=Path(os.environ.get('LUNG_SCREENSHOT_DIR',str(tmp_path)))
    root.mkdir(exist_ok=True)
    scale=os.environ.get('QT_SCALE_FACTOR','1')
    viewer.grab().save(str(root/f'lung02-{scale}.png'))
    def execute(dialog):
        dialog.show();app.processEvents()
        assert dialog.create.isVisible() and dialog.export.isVisible()
        assert dialog.create.geometry().right()<=dialog.width()
        dialog.grab().save(str(root/f'lung02-mask-{scale}.png'))
        dialog.select_all(True);dialog.create_volume();app.processEvents()
        assert dialog.result_id
        viewer.grab().save(str(root/f'lung02-result-{scale}.png'))
        dialog.reject();return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    button.click()


def test_masked_results_use_existing_project_roundtrip(viewer,app,tmp_path,monkeypatch):
    _,fusion,_=scene(viewer,tmp_path,monkeypatch)
    enable(viewer)
    def execute(dialog):
        dialog.select_all(True);dialog.create_volume()
        assert dialog.result_id
        dialog.reject();return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click()
    result=viewer.workspace_presentations.current_fusion()
    saved_ids=identities(viewer)
    sync=viewer.navigation.scroll_sync()
    path=tmp_path/'lung-masked.piriview'
    c=viewer.controller
    c.save_project(c.capture_project(viewer.project_presentation()),path)
    document,resolver=c.read_project(path)
    c.commit_project(c.prepare_project(document,resolver),path,c.project_stamp())
    app.processEvents()
    assert viewer.workspace_manager.active_id == 'lung'
    assert identities(viewer)==saved_ids and viewer.navigation.scroll_sync()==sync
    assert c.imaging.fusion_descriptor(fusion.dataset_id) is not None
    assert viewer.workspace_presentations.current_fusion() == result
    assert mask_button(viewer).isEnabled()


def test_stale_workspace_during_creation_keeps_result_without_overwriting_views(viewer,tmp_path,monkeypatch):
    import piriview.ui.mask_volume as module
    scene(viewer,tmp_path,monkeypatch)
    original=module.publish
    standard=[]
    def publish(*args):
        original(*args)
        choose(viewer,'standard')
        standard.append(viewer.navigation.workspace_snapshot())
    monkeypatch.setattr(module,'publish',publish)
    def execute(dialog):
        dialog.select_all(True);dialog.create_volume()
        assert dialog.result_id and dialog.export.isEnabled()
        assert 'Workspace views changed' in dialog.message.text()
        dialog.reject();return QDialog.DialogCode.Rejected
    monkeypatch.setattr(MaskVolumeDialog,'exec',execute)
    mask_button(viewer).click()
    assert viewer.navigation.workspace_snapshot()==standard[0]
