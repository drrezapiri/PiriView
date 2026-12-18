"""Real orthogonal editing through the existing palette, owners and workers."""
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPointF
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from test_import_ui import app as app,viewer as viewer
from test_vascular_views_ui import cpr_scene as cpr_scene,ready,wheel
from test_phase6_ui import pixel_position
from test_fusion_ui import move
from test_vasc15_ui import assert_pixmap


@pytest.fixture
def editable_scene(cpr_scene,app):
    w,ui,cpr,path=cpr_scene;c=w.controller
    c.select_cell(3);identity=c.segment_tools.new(3,'Vessel')
    item=c.segmentation.get(identity[0])
    for cell,kind in ((0,'orthogonal'),(1,'straightened'),(2,'stretched')):
        c.select_cell(cell);cpr.show(kind);ready(app,cpr,cell)
    cpr.change(0,fov_mm=14.);ready(app,cpr,0)
    c.select_cell(0);w.tool_palettes.select('segment');app.processEvents()
    return w,ui,cpr,path,item,identity


def centre(w):
    target=w.controller.segment_tools.target(0)
    return (np.array(target.shape)-1)/2


def test_real_brush_preview_commit_cancel_history_and_navigation_lock(editable_scene,app,monkeypatch):
    from piriview.vascular.reconstruction import Reconstructor
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;v=w.viewports[0];p=w.segment_controls
    target=c.segment_tools.target(0);assert target.footprint is not None
    cache=dict(cpr.results);before=ui.service.annotations
    def forbidden(*args,**kwargs):raise AssertionError('Mask editing must not reconstruct CT')
    monkeypatch.setattr(Reconstructor,'calculate',forbidden)
    p.diameter.setValue(2.);p.brush_button.click();app.processEvents()
    assert v.segment_mode and v.segment_radii is not None and not ui.edit_button.isChecked()
    point=centre(w);start=pixel_position(v,*point);end=pixel_position(v,point[0]+2,point[1]+1)
    QTest.mouseMove(v,start);app.processEvents()
    # Offscreen Windows can suppress a move to the existing global cursor
    # position. Deliver an actual no-button hover event before checking the ring;
    # all preview, rendered-ring, editing and history assertions stay unchanged.
    QApplication.sendEvent(v,QMouseEvent(QMouseEvent.Type.MouseMove,QPointF(start),
        QPointF(v.mapToGlobal(start)),Qt.MouseButton.NoButton,Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier))
    app.processEvents();assert v.image_label.brush_cursor is not None
    canvas=v.image_label;cursor=canvas.brush_cursor;with_cursor=canvas.grab().toImage()
    canvas.brush_cursor=None;without_cursor=canvas.grab().toImage();canvas.brush_cursor=cursor
    assert with_cursor!=without_cursor,'The physical brush ring must actually be painted in the derived canvas'
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=start);move(v,end)
    draft=c.segmentation.stroke;assert draft is not None and draft.target==target and draft.touched
    assert draft.starting_revision is not None
    assert not c.segmentation.get(identity[0]).values.any()
    assert cpr.adapters[0].segmentation_layers(cpr.results[0])[0].values.any()
    assert_pixmap(w,cpr,0)
    wheel(v,5);assert ui.service.annotations==before
    cpr.move_saved(ui.service.view(0).orthogonal_id,0.)
    cpr.change(0,position_mm=0.);c.set_slice(0,0)
    assert ui.service.annotations==before and c.segmentation.stroke is draft
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=end)
    changed=c.segmentation.get(identity[0]).values.copy();assert changed.any()
    assert c.segmentation.can_undo and not c.segmentation.can_redo
    assert all(cpr.results[k] is cache[k] for k in cache)
    for cell in (0,1,2):assert_pixmap(w,cpr,cell)
    p.undo_button.click();assert not c.segmentation.get(identity[0]).values.any()
    p.redo_button.click();np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,changed)
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=start);QTest.keyClick(v,Qt.Key.Key_Escape)
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=end)
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,changed)


@pytest.mark.parametrize('kind,scope',[('threshold','slice'),('seeded','slice'),('threshold','volume'),('threshold','range'),('seeded3d','volume'),('seeded3d','range')])
def test_existing_effects_keep_physical_2d_or_original_3d_scope(editable_scene,app,kind,scope):
    from piriview.segmentation.effects import calculate_effect
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller
    point=tuple(float(x) for x in centre(w))
    job=c.segment_tools.prepare_effect(0,(-1e6,1e6),kind=kind,scope=scope,slice_range=(7,9),point=point,
        connectivity=6 if kind=='seeded3d' else 4,max_volume_ml=.04,max_area_cm2=.1)
    result=calculate_effect(job.request);assert len(result.indices)>0
    c.segment_tools.accept_effect(job,result);c.segment_tools.apply_effect(0)
    changed=c.segmentation.get(identity[0]).values;assert changed.any()
    if scope=='slice':
        expected=job.request.footprint.indices(item,np.isfinite(job.request.valid) & job.request.valid)
        assert set(result.indices)<=set(expected)
    if scope=='range':
        z=np.array(np.unravel_index(result.indices,changed.shape))[0]
        assert z.min()>=7 and z.max()<=9
    c.segmentation.history();c.segment_tools.changed()
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,item.values)


@pytest.mark.parametrize('kind',['straightened','stretched','projected'])
def test_cpr_editing_stays_disabled_and_pending_orthogonal_is_rejected(editable_scene,app,kind):
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller
    c.select_cell(1);cpr.show(kind);ready(app,cpr,1)
    with pytest.raises(ValueError,match='display only'):c.segment_tools.target(1)
    assert not w.segment_controls.brush_button.isEnabled() and not w.viewports[1].segment_mode
    c.select_cell(0);previous=cpr.wanted[0];cpr.wanted[0]=('pending',)
    with pytest.raises(ValueError,match='current'):c.segment_tools.target(0)
    cpr.wanted[0]=previous


@pytest.mark.parametrize('kind,scope',[('threshold','slice'),('threshold','volume'),('threshold','range'),('seeded','slice'),('seeded3d','volume'),('seeded3d','range')])
def test_actual_palette_effect_apply_or_seed_click(editable_scene,app,kind,scope):
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;p=w.segment_controls;v=w.viewports[0]
    p.mode_combo.setCurrentIndex(p.mode_combo.findData('semi_auto'))
    p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData(kind))
    p.threshold_minimum.setValue(-1e9);p.threshold_maximum.setValue(1e9)
    p.effect_scope.setCurrentIndex(p.effect_scope.findData(scope))
    p.grow_area.setValue(.1);p.grow_volume.setValue(.04)
    if scope=='range':
        p.slice_first.setValue(8 if kind=='seeded3d' else 7);p.slice_last.setValue(11 if kind=='seeded3d' else 9)
    before=ui.service.annotations
    before_history = len(c.segmentation._undo)
    if scope == 'range':
        assert 'Native axial source slices' in p.slice_range_hint.text()
    if kind=='threshold':
        assert p.effect_apply_button.isEnabled();p.effect_apply_button.click()
    else:
        assert p.seed_button.isEnabled();p.seed_button.click()
        QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*centre(w)))
    app.processEvents()
    if kind == 'seeded3d':
        # Smart preview requires an original scalar grid. The historical VASC
        # click predates SMART-01/02; derived previews remain explicitly refused.
        assert 'native scalar image' in p.effect_summary.text()
        assert c.segmentation.stroke is None
        assert not c.segmentation.get(identity[0]).values.any()
        assert len(c.segmentation._undo) == before_history
        c.select_cell(3)
        c.set_slice(3, 8)
        app.processEvents()
        v = w.viewports[3]
        if not p.seed_button.isChecked(): p.seed_button.click()
        point = (np.array(c.segment_tools.target(3).shape)-1)/2
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, *point))
        app.processEvents()
        assert not c.segmentation.get(identity[0]).values.any()
        assert len(c.segmentation._undo) == before_history
        assert c.segmentation.stroke is not None, p.effect_summary.text()
        assert p.smart_accept.isEnabled(), p.effect_summary.text()
        assert c.segmentation.display_map(c.segmentation.get(identity[0])).values.any()
        p.smart_accept.click()
    changed=c.segmentation.get(identity[0]).values
    assert changed.any(),p.effect_summary.text()
    assert c.segmentation.stroke is None and ui.service.annotations==before
    if scope=='range':
        z=np.nonzero(changed)[0];assert z.min()>=(7 if kind=='seeded3d' else 6) and z.max()<=(10 if kind=='seeded3d' else 8)
        if kind != 'seeded3d':
            assert 'Native axial source slices' in p.slice_range_hint.text()
    if scope=='volume' and kind=='threshold':assert np.count_nonzero(changed)==changed.size
    p.undo_button.click();assert not c.segmentation.get(identity[0]).values.any()
    assert len(c.segmentation._undo) == before_history  # Exactly one accepted transaction.
    p.redo_button.click();np.testing.assert_array_equal(c.segmentation.get(identity[0]).values, changed)


@pytest.mark.parametrize('tool',['eraser','threshold-add','threshold-remove'])
def test_actual_eraser_and_threshold_brush_uses_displayed_ct_values(editable_scene,app,tool):
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;p=w.segment_controls;v=w.viewports[0]
    q=tuple(float(x) for x in centre(w));target=c.segment_tools.target(0)
    if tool!='threshold-add':
        c.segment_tools.gesture(0,'begin',q,3.,False);c.segment_tools.gesture(0,'finish',q,3.,False)
    before=c.segmentation.get(identity[0]).values.copy()
    p.diameter.setValue(2.)
    if tool.startswith('threshold'):
        p.mode_combo.setCurrentIndex(p.mode_combo.findData('semi_auto'))
        p.effect_tool_combo.setCurrentIndex(p.effect_tool_combo.findData('brush'))
        value=float(target.pixels[tuple(np.floor(np.array(q)+.5).astype(int))])
        p.threshold_minimum.setValue(value-.15);p.threshold_maximum.setValue(value+.15)
    button=p.brush_button if tool=='threshold-add' else p.eraser_button
    button.click();app.processEvents();assert v.segment_mode
    point=pixel_position(v,*q)
    local=point-v.image_label.pos();actual=v.image_label.widget_to_image(local)
    a=target.source_plane.patient_point(*actual)
    selection=np.isfinite(target.pixels)
    if tool.startswith('threshold'):selection &= (target.pixels>=p.threshold_minimum.value())&(target.pixels<=p.threshold_maximum.value())
    ids=target.footprint.indices(c.segmentation.get(identity[0]),selection,capsule=(a,a,1.))
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=point);app.processEvents()
    expected=before.copy();flat=expected.reshape(-1)
    flat[ids]=identity[1] if tool=='threshold-add' else 0
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,expected)
    assert not np.array_equal(expected,before)


@pytest.mark.parametrize('angle',[0.,33.,90.])
def test_edit_placement_after_rotation_zoom_pan_fit_and_resize(editable_scene,app,angle):
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;v=w.viewports[0]
    c.change_view(0,'rotate',angle);c.change_view(0,'zoom',.5,.5,1);c.change_view(0,'pan',.02,-.01)
    w.view_controls.fit.click();w.resize(w.width()+70,w.height()+35);app.processEvents()
    target=c.segment_tools.target(0);w.segment_controls.diameter.setValue(2.4);w.segment_controls.brush_button.click()
    point=pixel_position(v,*centre(w));pixel=v.image_label.widget_to_image(point-v.image_label.pos())
    a=target.source_plane.patient_point(*pixel)
    expected=target.footprint.indices(item,np.isfinite(target.pixels),capsule=(a,a,1.2))
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=point);app.processEvents()
    actual=np.flatnonzero(c.segmentation.get(identity[0]).values)
    assert set(actual)==set(expected)


def test_workspace_source_departure_and_case_replacement_cancel_unfinished_mask(editable_scene,app,tmp_path):
    from test_viewer_workspaces import choose
    from test_file_import import open_images,write_nifti
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;v=w.viewports[0]
    w.segment_controls.brush_button.setChecked(True);QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*centre(w)))
    assert c.segmentation.stroke is not None
    choose(w,'standard');app.processEvents()
    assert c.segmentation.stroke is None and not c.segmentation.get(identity[0]).values.any()
    choose(w,'vascular');ready(app,cpr,0,1,2);c.select_cell(0)
    w.segment_controls.brush_button.setChecked(True);QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*centre(w)))
    assert c.segmentation.stroke is not None
    c.workspace_leave_guard=lambda:True
    open_images(c,[write_nifti(tmp_path/'other-case.nii',np.ones((8,8,8),np.float32))],replace_workspace=True);app.processEvents()
    assert c.segmentation.stroke is None and not c.derived_views and not c.segmentation.maps()
    assert not item.values.any()


def test_management_creation_metadata_associations_elements_combination_export_on_orthogonal(editable_scene,app,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QInputDialog,QColorDialog,QFileDialog
    from PySide6.QtGui import QColor
    from piriview.segmentation.exporting import NIFTI_FILTER
    from piriview.imaging.file_loader import load_file
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;p=w.segment_controls
    q=tuple(float(x) for x in centre(w));c.segment_tools.gesture(0,'begin',q,2.,False);c.segment_tools.gesture(0,'finish',q,2.,False)
    original=c.segmentation.get(identity[0]);snapshot=c.segmentation.calculate_elements()
    assert sum(e.voxels for e in snapshot.elements)==np.count_nonzero(original.values)
    with pytest.raises(ValueError,match='native'):c.segment_tools.locate_element(0,snapshot,snapshot.elements[0].value)
    c.segment_tools.change_elements(0,snapshot,(snapshot.elements[0].value,),'Moved component')
    assert len(c.segmentation.get(identity[0]).labels)==2
    p.undo_button.click();np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,original.values)
    snapshot=c.segmentation.calculate_elements()
    c.segment_tools.change_elements(0,snapshot,(snapshot.elements[0].value,))
    assert np.count_nonzero(c.segmentation.get(identity[0]).values)<np.count_nonzero(original.values)
    p.undo_button.click();np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,original.values)
    monkeypatch.setattr(QInputDialog,'getText',lambda *a,**k:('Orthogonal source mask',True))
    p.new_button.click();p.new_label_button.click();app.processEvents()
    second_id=c.segmentation.selected;second=c.segmentation.get(second_id[0])
    assert second.values.shape==item.values.shape and second.target_dataset_id==path.source.image_id
    np.testing.assert_array_equal(second.affine,item.affine)
    assert second.values.shape!=c.segment_tools.target(0).shape
    monkeypatch.setattr(QInputDialog,'getText',lambda *a,**k:('Renamed label',True));p.rename_button.click()
    monkeypatch.setattr(QColorDialog,'getColor',lambda *a,**k:QColor(20,80,220));p.color_button.click()
    assert c.segmentation.label()[1].name=='Renamed label' and c.segmentation.label()[1].color==(20,80,220)
    session=c.segment_association_session(0,second_id[0]);assert session.dataset_id==path.source.image_id
    c.apply_segment_associations(session,second.image_associations)
    c.segment_tools.select(0,identity)
    destination=tmp_path/'orthogonal-original-grid.nii.gz'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**k:(str(destination),NIFTI_FILTER))
    p.export_full_action.trigger();app.processEvents();assert destination.exists()
    exported=load_file(destination)[0]
    np.testing.assert_array_equal(exported.pixels,c.segmentation.get(identity[0]).values)
    np.testing.assert_allclose(exported.affine,item.affine,atol=1e-5)
    prepared=c.segmentation.prepare_combination((identity[0],second_id[0]),'Combined')
    combined=c.segmentation.commit_combination(prepared);c.segment_tools.changed()
    assert c.segmentation.get(combined[0]).values.shape==item.values.shape
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,original.values)


def test_historical_recalled_plane_edit_uses_its_exact_saved_mapping(editable_scene,app):
    from test_vascular_measurements_ui import draw_line
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller
    record=draw_line(w,ui)
    ui.measurements.recall(record);ready(app,cpr,0)
    captured=c.segment_tools.target(0).source_plane
    ui.service.move(1,tuple(np.array(path.points[1])+(1.,0,0)));ui.changed();ready(app,cpr,1,2)
    assert c.segment_tools.target(0).source_plane==captured
    assert c.segment_tools.target(0).plane==cpr.results[0][1].reslice.plane
    c.select_cell(0);w.tool_palettes.select('segment');app.processEvents()
    q=tuple(float(x) for x in centre(w));c.segment_tools.gesture(0,'begin',q,1.,False);c.segment_tools.gesture(0,'finish',q,1.,False)
    assert c.segmentation.get(identity[0]).values.any()


@pytest.mark.parametrize('operation',['erode','dilate','open','close','smooth','fill_holes','keep_largest','remove_small'])
def test_actual_orthogonal_postprocessing_uses_existing_2d_processors(editable_scene,app,operation):
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;p=w.segment_controls
    # Establish a native segmentation with a physical brush before processing.
    q=tuple(float(x) for x in centre(w));c.segment_tools.gesture(0,'begin',q,2.8,False)
    c.segment_tools.gesture(0,'finish',q,2.8,False)
    before=c.segmentation.get(identity[0]).values.copy();assert before.any()
    p.mode_combo.setCurrentIndex(p.mode_combo.findData('postprocess'));controls=p.postprocessing
    controls.operation.setCurrentIndex(controls.operation.findData(operation));controls.scope.setCurrentIndex(controls.scope.findData('slice'))
    controls.radius.setValue(1.5);controls.limit.setValue(100. if operation=='remove_small' else 0.)
    from piriview.segmentation.postprocessing import calculate_postprocess
    job=c.segment_tools.prepare_postprocess(0,operation=operation,scope='slice',radius_mm=controls.radius.value(),size_limit=controls.limit.value())
    expected=calculate_postprocess(job.request).values;c.segmentation.cancel_stroke();c.segment_tools.changed(preview=True)
    assert controls.apply.isEnabled();controls.apply.click();app.processEvents()
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,expected)
    assert 'Changed' in controls.summary.text(),controls.summary.text()
    if not np.array_equal(before,expected):
        p.undo_button.click();np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,before)


@pytest.mark.parametrize('scope',['volume','slices','all_planes'])
def test_orthogonal_postprocessing_retains_native_3d_and_native_slice_scopes(editable_scene,app,scope):
    from piriview.segmentation.postprocessing import calculate_postprocess
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller
    q=tuple(float(x) for x in centre(w));c.segment_tools.gesture(0,'begin',q,2.,False);c.segment_tools.gesture(0,'finish',q,2.,False)
    job=c.segment_tools.prepare_postprocess(0,operation='fill_holes' if scope=='all_planes' else 'dilate',scope=scope,orientation='sagittal',radius_mm=1.)
    assert job.request.original is c.segmentation.get(identity[0])
    assert job.request.scope==scope and (scope!='slices' or job.request.plane[0]==2)
    result=calculate_postprocess(job.request);c.segment_tools.accept_effect(job,result);c.segment_tools.apply_effect(0)
    assert c.segmentation.stroke is None


def draw_physical_key(w,app):
    from test_segment_contours_ui import select_tool,settle
    c=w.controller;v=w.viewports[0];p=select_tool(w);p.draw.click();app.processEvents()
    assert w.segment_presenter.mode=='magnetic_draw',p.summary.text()
    target=c.segment_tools.target(0);mid=(np.array(target.shape)-1)/2
    points=[mid+(-3,-3),mid+(-3,3),mid+(3,3),mid+(3,-3)]
    for q in points:
        QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*q));settle(w,app)
    assert len(c.segmentation.contour_draft.anchors)==4
    p.close.click();settle(w,app)
    assert c.segmentation.contour_draft is None,p.summary.text()
    return p


def test_real_magnetic_key_draw_edit_apply_undo_and_project_roundtrip(editable_scene,app,tmp_path):
    from test_segment_contours_ui import settle
    from test_project import save,reload_into
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;v=w.viewports[0]
    p=draw_physical_key(w,app);key=c.segmentation.label()[1].key_contours[0]
    assert key.axis==-1 and key.plane is not None and not p.refine.isEnabled()
    assert p.keys.item(0).text()=='Physical orthogonal key' and not p.previous.isEnabled() and not p.next.isEnabled()
    assert v.image_label.contour_overlays and not c.segmentation.get(identity[0]).values.any()
    p.edit.click();app.processEvents()
    start=pixel_position(v,*key.anchors[0]);end=pixel_position(v,key.anchors[0][0]-1,key.anchors[0][1])
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=start);move(v,end);QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=end);settle(w,app)
    revised=c.segmentation.label()[1].key_contours[0]
    assert revised.anchors!=key.anchors and revised.plane==key.plane
    assert 'current key' in p.apply.text();p.apply.click();app.processEvents()
    after=c.segmentation.get(identity[0]).values.copy();assert after.any(),p.summary.text()
    w.segment_controls.undo_button.click();assert not c.segmentation.get(identity[0]).values.any()
    assert c.segmentation.label()[1].key_contours==(revised,)
    w.segment_controls.redo_button.click();np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,after)
    project=tmp_path/'orthogonal-edits.piriview';save(c,project);reload_into(c,project);ready(app,cpr,0,1,2)
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,after)
    assert c.segmentation.label()[1].key_contours==(revised,)
    c.select_cell(0);assert c.segment_tools.contour_keys(0)[0]==(revised,)
    p.delete.click();app.processEvents()
    assert not c.segmentation.label()[1].key_contours
    np.testing.assert_array_equal(c.segmentation.get(identity[0]).values,after)
    w.segment_controls.undo_button.click();assert c.segmentation.label()[1].key_contours==(revised,)


def test_locks_permissions_tool_exclusivity_stale_worker_and_display_rotation(editable_scene,app):
    from piriview.segmentation.effects import calculate_effect
    from test_vasc14_ui import rotation_drag
    from PySide6.QtCore import QPoint
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller;p=w.segment_controls;v=w.viewports[0]
    for change in ({'locked':True},{'visible':False}):
        c.segmentation.update_label(identity,**change);c.segment_tools.changed()
        assert c.segment_tools.reason(0)
        with pytest.raises(ValueError):c.segment_tools.gesture(0,'begin',tuple(centre(w)),1.,False)
        c.segmentation.update_label(identity,locked=False,visible=True);c.segment_tools.changed()
    c.segmentation.set_read_only_masks((identity[0],))
    with pytest.raises(ValueError,match='Reference'):c.segment_tools.target(0)
    c.segmentation.set_read_only_masks(())
    allowed=c.segment_tools.editable;c.segment_tools.editable=lambda:False
    with pytest.raises(ValueError,match='permit'):c.segment_tools.target(0)
    c.segment_tools.editable=allowed
    ui.edit_button.setChecked(True);assert ui.edit_button.isChecked()
    p.brush_button.click();assert not ui.edit_button.isChecked()
    start=pixel_position(v,*centre(w));rotation_drag(v,start,start+QPoint(60,0))
    assert c.segmentation.stroke is None and not c.segmentation.get(identity[0]).values.any()
    assert cpr.adapters[0].transform.rotation_deg==30.
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,*centre(w)))
    assert c.segmentation.stroke is not None
    ui.edit_button.setChecked(True);assert c.segmentation.stroke is None and not p.brush_button.isChecked()
    assert not c.segmentation.get(identity[0]).values.any()
    ui.edit_button.setChecked(False)
    job=c.segment_tools.prepare_effect(0,(-1e6,1e6));result=calculate_effect(job.request)
    c.segmentation.update_label(identity,name='Changed during calculation')
    c.segment_tools.changed()
    c.segment_tools.cancel_if_stale()
    with pytest.raises(ValueError):c.segment_tools.accept_effect(job,result)
    assert not c.segmentation.get(identity[0]).values.any()


def test_preview_render_stamp_uses_owner_revision_when_buffer_addresses_repeat(editable_scene,app,monkeypatch):
    import piriview.ui.vascular.cpr_presenter as module
    w,ui,cpr,path,item,identity=editable_scene;c=w.controller
    # A deterministic allocator-reuse oracle: all ephemeral array identities
    # collide while the actual owner revisions and pixel values still change.
    monkeypatch.setattr(module,'id',lambda value:1,raising=False)
    for cell,adapter in cpr.adapters.items():
        adapter.render_stamp=None;adapter.present(w.viewports[cell])
    before=dict(cpr.results)
    target=c.segment_tools.target(0);point=tuple(float(x) for x in (np.array(target.shape)-1)/2)
    c.segment_tools.gesture(0,'begin',point,1.5,False)
    assert c.segmentation.stroke is not None and c.segmentation.stroke.touched
    assert_pixmap(w,cpr,0)
    c.segment_tools.gesture(0,'finish',point,1.5,False)
    assert_pixmap(w,cpr,0)
    c.segmentation.history();c.segment_tools.changed();assert_pixmap(w,cpr,0)
    assert all(cpr.results[k] is v for k,v in before.items())


def test_reassign_elements_in_vascular_orthogonal_view(editable_scene):
    w, _, _, _, _, identity = editable_scene
    c = w.controller
    tools = c.segment_tools
    point = tuple(float(x) for x in centre(w))
    tools.gesture(0, 'begin', point, 2., False)
    tools.gesture(0, 'finish', point, 2., False)
    dest = tools.new(0, 'Destination', identity[0])
    mask, target = c.segmentation.label(dest)
    tools.select(0, identity)
    snap = c.segmentation.calculate_elements()
    tools.change_elements(0, snap, tuple(e.value for e in snap.elements),
                          destination=(mask.segmentation_id, target.label_id))
    np.testing.assert_array_equal(c.segmentation.label()[0].values == target.value,
                                  mask.values == identity[1])
