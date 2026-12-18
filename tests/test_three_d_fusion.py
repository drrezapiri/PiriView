"""Reviewed fusion ownership, persisted display and live plane interaction."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import json
import numpy as np
import pytest
from test_project import rich_workspace, save, reload_into, rewrite_archive
from test_file_import import controller
from test_import_ui import app
from test_three_d_oblique import patient_data, AFFINE
from piriview.three_d.models import SceneState
from piriview.three_d.oblique import oblique_plane, state_from_plane
from piriview.three_d.package import read_scene, write_scene


@pytest.mark.parametrize('with_mask', [False, True])
def test_fusion_snapshot_project_and_child_roundtrip(rich_workspace, tmp_path, with_mask):
    c, ids, recipe, ui = rich_workspace
    nav = c.navigation.workspace_snapshot(); mask = c.segmentation.maps()[0]
    original = mask.values.copy()
    if not with_mask:
        c.segmentation.commit((), replace_workspace=True)
    state = c.three_d.default_state(c.imaging, c.segmentation, recipe.dataset_id)
    if with_mask:
        state = replace(state, segmentation_id=mask.segmentation_id, visible_labels=(7,12))
    state = replace(state, cut_oblique=True, cut_tilt=(122., -23.), cut_offset=1.25, cut_handles=True,
                    pet_minimum=.3, pet_maximum=7.2, pet_colormap='Rainbow', pet_opacity=.64)
    c.configure_three_d(state); data = c.three_d_scene()
    fusion = data.fusion_for_state(state)
    assert fusion.pet.dataset_id == ids[1] and fusion.units == c.imaging.load_series(ids[1]).pet_units.label
    from piriview.three_d.geometry import scene_affine
    np.testing.assert_allclose(fusion.pet.affine, scene_affine(c.imaging.load_series(ids[1]).mpr_geometry,
        c.imaging.image_coordinate_mapping(ids[1], ids[0]).transform))
    write_scene(tmp_path/'child', data); child = read_scene(tmp_path/'child')
    assert child.state == state
    np.testing.assert_allclose(child.fusion_for_state(state).pet.affine, fusion.pet.affine)
    assert not child.fusion_for_state(state).pet.values.flags.writeable
    path = tmp_path/'fusion.piriview'; document, resolver = save(c, path, ui)
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state and document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert restored.three_d_scene().fusion_for_state(state).units == fusion.units
    assert c.navigation.workspace_snapshot() == nav
    np.testing.assert_array_equal(mask.values, original)
    with pytest.raises(ValueError, match='fused image'):
        c.configure_three_d(replace(state, fusion_id='fusion:missing'))


def test_reviewed_non_pet_scalar_overlay_uses_generic_units(rich_workspace):
    from piriview.three_d.fusion import fusion_snapshots
    c, ids, recipe, _ = rich_workspace
    overlay = c.imaging.load_series(ids[1]); overlay.modality = 'IMAGE'
    base, checked = c.imaging.validate_fusion_pair(ids[0], ids[1])
    assert base.dataset_id == ids[0] and checked is overlay
    mask = c.segmentation.maps()[0]
    c.configure_three_d(c.three_d.default_state(c.imaging, c.segmentation, mask.segmentation_id))
    image = c.three_d.scene_data(c.imaging, c.segmentation).images[0]
    snapshot = fusion_snapshots(c.imaging, (image,))[0]
    assert snapshot.fusion_id == recipe.dataset_id and snapshot.units == 'source values'


def test_format17_preserves_native_and_oblique_settings_without_pet(rich_workspace, tmp_path):
    from piriview.project.migrations import VERSION_17_SCENE_KEYS
    from piriview.project import ProjectSerializer
    c, ids, _, ui = rich_workspace; mask = c.segmentation.maps()[0]
    state = SceneState(mask.segmentation_id, (7,), 'image', ids[0], cut_index=3,
                       cut_oblique=True, cut_tilt=(33., -14.), cut_offset=2.)
    c.configure_three_d(state); path=tmp_path/'old.piriview'; save(c,path,ui)
    def old(manifest):
        manifest['project_format_version']=17
        manifest['three_d_scene']={k:v for k,v in manifest['three_d_scene'].items() if k in VERSION_17_SCENE_KEYS}
    rewrite_archive(path,old)
    assert ProjectSerializer.load(path).three_d_scene == state


@pytest.mark.parametrize('changes', [dict(pet_visible=True), dict(fusion_id='bad'),
    dict(pet_minimum=True), dict(pet_minimum=9.), dict(pet_maximum=float('nan')),
    dict(pet_colormap='imaginary'), dict(pet_opacity=1.1), dict(pet_plane=1), dict(cut_handles=1),
    dict(fusion_id='fusion:x', pet_visible=True, volume_visible=True, pet_mode='mip')])
def test_strict_fusion_display(changes):
    with pytest.raises(ValueError):
        SceneState(**changes)


@pytest.mark.parametrize('orientation', ['axial','coronal','sagittal'])
@pytest.mark.parametrize('tilt', [(0.,0.),(125.,-37.),(-170.,67.),(44.,90.)])
def test_widget_pose_roundtrip_full_normal_sphere(orientation,tilt):
    state=SceneState(cut_orientation=orientation,cut_index=3,cut_oblique=True,cut_tilt=tilt,cut_offset=2.3)
    original=oblique_plane((13,17,19),AFFINE,state)
    actual=state_from_plane((13,17,19),AFFINE,state,original.origin,original.normal)
    result=oblique_plane((13,17,19),AFFINE,actual)
    np.testing.assert_allclose(result.normal,original.normal,atol=1e-8)
    np.testing.assert_allclose(result.origin,original.origin,atol=1e-8)


def test_live_updates_replace_pending_work_and_refine_on_release(app):
    from piriview.three_d.interaction import LivePlaneUpdates
    applied=[]; updates=LivePlaneUpdates(lambda state,preview:applied.append((state,preview)))
    updates.start()
    for i in range(100): updates.submit(SceneState(cut_offset=float(i)))
    assert updates.timer.isActive() and not applied
    updates.flush()
    assert applied==[(SceneState(cut_offset=99.),True)] and updates.active
    updates.submit(SceneState(cut_offset=100.)); updates.finish()
    assert applied[-1]==(SceneState(cut_offset=100.),False) and not updates.timer.isActive()
    updates.start();updates.submit(SceneState());updates.cancel();updates.flush()
    assert len(applied)==2


def test_fusion_controls_and_live_widget_emit_consistent_state(app, rich_workspace):
    from piriview.ui.three_d_scene import ThreeDSceneControls
    c,ids,recipe,_=rich_workspace; mask=c.segmentation.maps()[0]
    c.configure_three_d(c.three_d.default_state(c.imaging,c.segmentation,mask.segmentation_id))
    data=c.three_d_scene();control=ThreeDSceneControls(data); states=[]
    def receive(s): states.append(s);control.bind_scene(s)
    control.changed.connect(receive)
    control.fusion.setCurrentIndex(control.fusion.findData(recipe.dataset_id))
    assert states[-1].pet_visible and states[-1].fusion_id==recipe.dataset_id
    control.volume_visible.setChecked(True)
    assert states[-1].volume_mode==states[-1].pet_mode=='composite'
    assert not control.volume_mode.isEnabled() and not control.pet_mode.isEnabled()
    control.volume_visible.setChecked(False);control.pet_mode.setCurrentIndex(1)
    assert states[-1].pet_mode=='mip' and not states[-1].volume_visible
    control.close()


def test_widget_updates_before_release_and_keeps_surfaces(app):
    vtk=pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.plane_widget import ObliquePlaneWidget
    from piriview.three_d.interaction import LivePlaneUpdates
    data=patient_data();state=replace(data.state,cut_oblique=True,cut_handles=True)
    from test_three_d_projection_crop import fake_window
    window=vtk.vtkRenderWindow()
    scene=PatientScene(fake_window(),replace(data,state=state))
    window.AddRenderer(scene.renderer)
    interactor=vtk.vtkGenericRenderWindowInteractor();interactor.SetRenderWindow(window)
    calls=[]
    def apply(s,preview):scene.set_state(s,interactive=preview);calls.append(preview)
    updates=LivePlaneUpdates(apply);widget=ObliquePlaneWidget(scene,interactor,updates.start,updates.submit,updates.finish)
    surfaces=dict(scene.surfaces)
    widget.widget.InvokeEvent(vtk.vtkCommand.StartInteractionEvent)
    pose=oblique_plane(data.image_values.shape,data.image_affine,replace(state,cut_tilt=(120.,20.),cut_offset=1.))
    widget.rep.SetOrigin(pose.origin);widget.rep.SetNormal(pose.normal)
    widget.widget.InvokeEvent(vtk.vtkCommand.InteractionEvent);updates.flush()
    assert calls==[True] and widget.dragging
    np.testing.assert_allclose(scene.clip_plane.GetNormal(),pose.normal)
    assert max(scene._oblique_samples[0].shape)<=128
    widget.widget.InvokeEvent(vtk.vtkCommand.EndInteractionEvent)
    assert calls==[True,False] and not scene.interactive
    assert scene.surfaces==surfaces
    widget.close();scene.close()
