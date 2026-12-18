"""Real vascular cells, rendered pixels and shared segmentation palette events."""
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtGui import QImage
from PySide6.QtCore import Qt
from piriview.segmentation.models import LabelMap, SegmentLabel, SegmentAssociation
from piriview.rendering.grayscale import render_grayscale_slice
from piriview.rendering.segmentation import render_label_overlays
from piriview.vascular.reconstruction import Reconstructor
from piriview.vascular.slab import SlabSettings
from test_import_ui import app as app, viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene, ready, wheel
from test_vasc15_sampling import oracle
from test_project import save, reload_into


def show(w,cpr,app,cell,kind):
    w.controller.select_cell(cell);cpr.show(kind);ready(app,cpr,cell)


@pytest.fixture
def segmented_scene(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;c=w.controller;data=c.imaging.loaded_dataset(path.source.image_id);g=data.mpr_geometry
    affine=np.eye(4);affine[:3,:3]=np.column_stack((g.column_step,g.row_step,g.slice_step));affine[:3,3]=g.origin
    z,y,x=np.indices(data.volume.shape);values=np.where(x<12,301,70001)
    item=LabelMap('seg:vascular','','Vessel labels',values,affine,data.dataset_id,
        (SegmentLabel(301,'Red',(255,0,0)),SegmentLabel(70001,'Green',(0,255,0))), 'reviewed',opacity=1.)
    c.segmentation.commit((item,),replace_workspace=False);c.segment_tools.changed()
    item=c.segmentation.get(item.segmentation_id)
    yield w,ui,cpr,path,item


def expected_pixels(cpr,cell):
    key,result=cpr.results[cell];adapter=cpr.adapters[cell]
    center,width=adapter.window_level
    gray=render_grayscale_slice(result.reslice.values,window_center=center,window_width=width,invert=result.invert)
    gray[~np.isfinite(result.reslice.values)]=0
    layers=adapter.segmentation_layers((key,result))
    return render_label_overlays(gray,layers) if layers else np.repeat(gray[...,None],3,axis=2)


def assert_pixmap(w,cpr,cell):
    expected=expected_pixels(cpr,cell);image=w.viewports[cell].image_label.pixmap().toImage()
    assert (image.height(),image.width())==expected.shape[:2]
    for row in np.linspace(0,len(expected)-1,9).astype(int):
        for col in np.linspace(0,expected.shape[1]-1,9).astype(int):
            assert image.pixelColor(int(col),int(row)).getRgb()[:3]==tuple(expected[row,col])


def assert_visible_color(w,cell,app,color=(255,0,0)):
    canvas=w.viewports[cell].image_label;app.processEvents()
    capture=canvas.grab().toImage();scale=capture.devicePixelRatio()
    # Compare actual transformed widget pixels at categorical pixel centres;
    # search several interiors because marker/text strokes may obscure one.
    pixmap=canvas.pixmap().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    rgb=np.frombuffer(pixmap.constBits(),np.uint8).reshape(pixmap.height(),pixmap.bytesPerLine())
    rgb=rgb[:,:pixmap.width()*4].reshape(pixmap.height(),pixmap.width(),4)[...,:3]
    found=False
    # The exact same categorical candidates as pixelColor, without millions of
    # Python/Qt calls. Transformed widget/capture checks remain unchanged.
    for row,col in np.argwhere(np.all(rgb==color,axis=2)):
        point=canvas.image_to_widget(int(row),int(col))
        if not canvas.rect().adjusted(3,3,-3,-3).contains(point.toPoint()):continue
        actual=capture.pixelColor(round(point.x()*scale),round(point.y()*scale)).getRgb()[:3]
        if np.max(np.abs(np.array(actual)-color))<=3:found=True;break
    assert found,('Segmentation must be visible in actual Qt widget pixels',canvas.size(),canvas.image_shape,
                  canvas.image_rect(),color)


@pytest.mark.parametrize('kind',['orthogonal','straightened','stretched'])
def test_actual_rendered_geometry_rotated_zoom_pan_and_navigation(segmented_scene,app,kind):
    w,ui,cpr,path,item=segmented_scene;c=w.controller
    show(w,cpr,app,0,kind);result=cpr.results[0][1]
    layers=cpr.adapters[0].segmentation_layers(cpr.results[0]);assert len(layers)==1
    expected=oracle(item,result.reslice.points_lps);expected[~np.isfinite(result.reslice.values)]=0
    np.testing.assert_array_equal(layers[0].values,expected)
    assert_pixmap(w,cpr,0);assert_visible_color(w,0,app)
    c.change_view(0,'rotate',33.);c.change_view(0,'zoom',.5,.5,1)
    c.change_view(0,'pan',.03,-.02)
    assert cpr.results[0][1] is result
    assert_visible_color(w,0,app)
    if kind=='orthogonal':wheel(w.viewports[0],5)
    else:cpr.change(0,rotation_deg=27.)
    ready(app,cpr,0);assert_pixmap(w,cpr,0)
    cpr.change(0,fov_mm=18.);ready(app,cpr,0);assert_pixmap(w,cpr,0)
    assert c.segmentation.get(item.segmentation_id).values is item.values


def test_palette_source_uses_derived_ct_not_underlying_nav_cell_and_resolves_orthogonal_editing(segmented_scene,app,tmp_path):
    from test_file_import import open_images,write_nifti
    w,ui,cpr,path,item=segmented_scene;c=w.controller
    other=open_images(c,[write_nifti(tmp_path/'unrelated.nii',np.ones((8,8,8),np.float32))]).descriptors[0]
    c.assign_series_to_cell(other.dataset_id,cell_id=0)
    c.select_cell(0);cpr.show('orthogonal');ready(app,cpr,0)
    assert c.navigation.context(0)['dataset_id']==other.dataset_id
    assert c.segmentation_options(0)[0][0]==item.segmentation_id
    c.segment_tools.select(0,(item.segmentation_id,301));app.processEvents()
    assert c.segmentation.selected==(item.segmentation_id,301)
    w.tool_palettes.select('segment');app.processEvents()
    assert w.segment_controls.tree.topLevelItem(0).child(0).text(0)=='301: Red'
    assert w.segment_controls.brush_button.isEnabled()
    assert w.segment_controls.eraser_button.isEnabled()
    assert not w.segment_controls.seed_button.isEnabled()
    assert not w.segment_controls.effect_apply_button.isEnabled()
    assert c.segment_tools.target(0).footprint is not None
    assert not w.viewports[0].segment_mode and w.viewports[0].image_label.brush_cursor is None
    session=c.segment_association_session(0,item.segmentation_id)
    assert session.dataset_id==path.source.image_id
    cpr.buttons['restore'].click();app.processEvents()
    with pytest.raises(ValueError,match='reopen'):session.validate()
    assert not c.segmentation_options(0)


def test_palette_visibility_style_rename_remove_no_ct_reconstruction_or_vascular_history(segmented_scene,app,monkeypatch):
    w,ui,cpr,path,item=segmented_scene;c=w.controller
    for cell,kind in ((0,'orthogonal'),(1,'straightened'),(2,'stretched')):show(w,cpr,app,cell,kind)
    before=dict(cpr.results);annotations=ui.service.annotations;history=(ui.service.can_undo,ui.service.can_redo);dirty=ui.service.dirty
    def forbidden(*args,**kwargs):raise AssertionError('Segmentation-only updates must not reconstruct CT')
    monkeypatch.setattr(Reconstructor,'calculate',forbidden)
    c.select_cell(0);w.tool_palettes.select('segment');app.processEvents()
    tree=w.segment_controls.tree;root=tree.topLevelItem(0)
    root.child(0).setCheckState(0,Qt.CheckState.Unchecked);app.processEvents()
    for cell in range(3):
        assert not cpr.adapters[cell].segmentation_layers(cpr.results[cell])[0].labels[0].visible
        assert_pixmap(w,cpr,cell)
    root.child(0).setCheckState(0,Qt.CheckState.Checked)
    c.segmentation.update_label((item.segmentation_id,301),name='Renamed',color=(0,0,255));c.segment_tools.changed()
    assert tree.topLevelItem(0).child(0).text(0)=='301: Renamed'
    for cell in range(3):assert_pixmap(w,cpr,cell);assert_visible_color(w,cell,app,(0,0,255))
    # Existing labelmap opacity and read-only/reference visibility conventions.
    from piriview.segmentation.service import SegmentationService
    staged=SegmentationService();staged.commit((replace(c.segmentation.get(item.segmentation_id),opacity=.25),),replace_workspace=True)
    c.segmentation.adopt_workspace(staged);c.segment_tools.changed()
    for cell in range(3):
        assert cpr.adapters[cell].segmentation_layers(cpr.results[cell])[0].opacity==.25
        assert_pixmap(w,cpr,cell)
    c.segmentation.set_read_only_masks((item.segmentation_id,));c.set_segment_visible(0,item.segmentation_id,301,False)
    assert c.segmentation.get(item.segmentation_id).labels[0].visible
    for cell in range(3):assert_pixmap(w,cpr,cell)
    c.segmentation.set_read_only_masks(());c.segmentation.delete_segment((item.segmentation_id,301));c.segment_tools.changed()
    for cell in range(3):
        assert [l.value for l in cpr.adapters[cell].segmentation_layers(cpr.results[cell])[0].labels]==[70001]
    assert all(cpr.results[cell] is before[cell] for cell in before)
    assert ui.service.annotations==annotations and (ui.service.can_undo,ui.service.can_redo)==history and ui.service.dirty==dirty
    app.processEvents();assert not cpr.timer.isActive()


@pytest.mark.parametrize('kind',['straightened','stretched'])
@pytest.mark.parametrize('slab',['mip','minip','average'])
def test_unsupported_slabs_hide_then_thin_restores_without_visibility_changes(segmented_scene,app,kind,slab):
    w,ui,cpr,path,item=segmented_scene
    show(w,cpr,app,0,kind);assert cpr.adapters[0].segmentation_layers(cpr.results[0])
    cpr.change(0,slab=SlabSettings(slab,4.));ready(app,cpr,0)
    assert not cpr.adapters[0].segmentation_layers(cpr.results[0]);assert_pixmap(w,cpr,0)
    cpr.change(0,slab=SlabSettings());ready(app,cpr,0)
    assert cpr.adapters[0].segmentation_layers(cpr.results[0]);assert_visible_color(w,0,app)
    assert w.controller.segmentation.get(item.segmentation_id) is item


def test_projected_pending_stale_results_and_multiple_cell_isolation(segmented_scene,app):
    w,ui,cpr,path,item=segmented_scene
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'projected')
    assert cpr.adapters[0].segmentation_layers(cpr.results[0])
    assert not cpr.adapters[1].segmentation_layers(cpr.results[1]);assert_pixmap(w,cpr,1)
    previous=cpr.results[0];wanted=cpr.wanted[0]
    pending=list(wanted);pending[7]+=1.;cpr.wanted[0]=tuple(pending)
    assert not cpr.adapters[0].segmentation_layers(previous)
    cpr.adapters[0].present(w.viewports[0]);assert_pixmap(w,cpr,0)
    cpr.wanted[0]=wanted;cpr.adapters[0].present(w.viewports[0]);assert_visible_color(w,0,app)


def test_exact_perf_preview_and_saved_historical_surface(segmented_scene,app):
    from piriview.vascular.surface_measurements import snapshot
    w,ui,cpr,path,item=segmented_scene
    show(w,cpr,app,0,'stretched');request=cpr.requests[0];engine=Reconstructor()
    for stride in (4,1):
        result=engine.calculate(replace(request,display_stride=stride));cpr.results[0]=(request.key,result)
        cpr.adapters[0].present(w.viewports[0]);assert_pixmap(w,cpr,0)
        layer=cpr.adapters[0].segmentation_layers(cpr.results[0])[0]
        expected=oracle(item,result.reslice.points_lps);expected[~np.isfinite(result.reslice.values)]=0
        np.testing.assert_array_equal(layer.values,expected)
    surface=snapshot(result,request.view,path.source)
    historical=replace(request,surface=surface,path=replace(path,points=tuple(tuple(np.array(p)+(1.,0,0)) for p in path.points)))
    result=engine.calculate(historical);cpr.results[0]=(historical.key,result);cpr.wanted[0]=historical.key
    layers=cpr.adapters[0].segmentation_layers(cpr.results[0]);assert layers
    expected=oracle(item,result.reslice.points_lps);expected[~np.isfinite(result.reslice.values)]=0
    np.testing.assert_array_equal(layers[0].values,expected)
    cpr.adapters[0].present(w.viewports[0]);assert_pixmap(w,cpr,0)


def test_project_roundtrip_rebuilds_overlays_from_original_mask(segmented_scene,app,tmp_path):
    w,ui,cpr,path,item=segmented_scene;c=w.controller
    show(w,cpr,app,0,'orthogonal');show(w,cpr,app,1,'stretched')
    c.set_segment_visible(0,item.segmentation_id,70001,False)
    before=[expected_pixels(cpr,cell) for cell in (0,1)];original=item.values.copy()
    target=tmp_path/'vascular-segmentation.piriview';save(c,target);reload_into(c,target);ready(app,cpr,0,1)
    for cell in (0,1):
        np.testing.assert_array_equal(expected_pixels(cpr,cell),before[cell]);assert_pixmap(w,cpr,cell)
    np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values,original)
    assert not c.segmentation.get(item.segmentation_id).labels[1].visible
    assert len(c.segmentation.maps())==1


def test_multiple_maps_association_subset_refresh_and_case_replacement(segmented_scene,app,tmp_path):
    from test_file_import import open_images,write_nifti
    w,ui,cpr,path,item=segmented_scene;c=w.controller
    second=replace(item,segmentation_id='seg:second',values=np.where(item.values==70001,99,0),
        labels=(SegmentLabel(99,'Blue',(0,0,255)),),opacity=.6)
    c.segmentation.commit((second,),replace_workspace=False);c.segment_tools.changed()
    show(w,cpr,app,0,'straightened');show(w,cpr,app,1,'orthogonal')
    assert len(cpr.adapters[0].segmentation_layers(cpr.results[0]))==2
    c.segmentation.set_associations(item.segmentation_id,(SegmentAssociation(path.source.image_id,(301,)),));c.segment_tools.changed()
    for cell in (0,1):
        assert [l.value for l in cpr.adapters[cell].segmentation_layers(cpr.results[cell])[0].labels]==[301]
        assert_pixmap(w,cpr,cell)
    c.segmentation.set_associations(second.segmentation_id,());c.segment_tools.changed()
    assert len(cpr.adapters[0].segmentation_layers(cpr.results[0]))==1
    c.workspace_leave_guard=lambda:True  # Explicitly discard this synthetic case's unsaved path.
    open_images(c,[write_nifti(tmp_path/'new-case.nii',np.ones((8,8,8),np.float32))],replace_workspace=True)
    app.processEvents()
    assert not c.derived_views and not cpr.results and not c.segmentation.maps()


@pytest.mark.parametrize('workflow',['markers','path-edit'])
def test_existing_vascular_gestures_with_segmentation_visible(segmented_scene,app,workflow):
    from test_vascular_views_ui import (
        test_actual_straightened_orthogonal_cells_wheel_marker_click_and_restore,
        test_path_edit_regeneration_waits_for_drag_end_and_deletion_restores_cell)
    w,ui,cpr,path,item=segmented_scene
    operation=(test_actual_straightened_orthogonal_cells_wheel_marker_click_and_restore
        if workflow=='markers' else test_path_edit_regeneration_waits_for_drag_end_and_deletion_restores_cell)
    operation((w,ui,cpr,path),app)
    assert w.controller.segmentation.get(item.segmentation_id).values is item.values


def test_original_ct_stroke_preview_commit_undo_refreshes_same_surface(segmented_scene,app,monkeypatch):
    w,ui,cpr,path,item=segmented_scene;c=w.controller
    show(w,cpr,app,0,'orthogonal');cached=cpr.results[0]
    layers=cpr.adapters[0].segmentation_layers(cached)
    row,col=np.argwhere(layers[0].values==70001)[0]
    g=c.imaging.loaded_dataset(path.source.image_id).mpr_geometry
    z,y,x=np.floor(np.array(g.voxel_coordinates(cached[1].reslice.points_lps[row,col]))+.5).astype(int)
    c.select_cell(3);c.set_slice(3,int(z));c.segment_tools.select(3,(item.segmentation_id,301))
    def forbidden(*args,**kwargs):raise AssertionError('Mask edits must not reconstruct an unchanged CT surface')
    monkeypatch.setattr(Reconstructor,'calculate',forbidden)
    c.segment_tools.gesture(3,'begin',(int(y),int(x)),.5,False)
    assert c.segmentation.get(item.segmentation_id).values is item.values
    assert cpr.adapters[0].segmentation_layers(cached)[0].values[row,col]==301
    c.segment_tools.gesture(3,'finish',(int(y),int(x)),.5,False)
    assert c.segmentation.get(item.segmentation_id).values[z,y,x]==301
    assert_pixmap(w,cpr,0)
    c.segmentation.history();c.segment_tools.changed()
    assert cpr.adapters[0].segmentation_layers(cached)[0].values[row,col]==70001
    assert cpr.results[0] is cached
    np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values,item.values)
