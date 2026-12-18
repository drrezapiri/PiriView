"""Physical sampling, state restoration and detached control integration."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import numpy as np
import pytest
from PySide6.QtCore import Qt

from piriview.three_d.models import SceneState, SceneImage
from piriview.three_d.oblique import oblique_plane, sample_scalar, sample_labels
from piriview.three_d.cutaway import plane_equation
from piriview.three_d.geometry import transform_points
from test_three_d_cutaway import patient_data
from test_three_d_projection_crop import fake_window
from test_import_ui import app
from test_project import rich_workspace, save, reload_into, rewrite_archive
from test_file_import import controller

AFFINE = np.array([[0., -.8, .2, 120.], [-.7, 0., .1, 80.],
                   [0., 0., 2.5, -140.], [0., 0., 0., 1.]])


@pytest.mark.parametrize('orientation', ['axial', 'coronal', 'sagittal'])
@pytest.mark.parametrize('tilt', [(0., 0.), (31., -23.), (90., 90.)])
def test_plane_remains_physical_under_shear_reflection_and_two_tilts(orientation, tilt):
    state = SceneState(cut_orientation=orientation, cut_index=3, cut_oblique=True, cut_tilt=tilt)
    plane = oblique_plane((11, 13, 15), AFFINE, state)
    normal = np.asarray(plane.normal)
    np.testing.assert_allclose((plane.corners - plane.origin) @ normal, 0, atol=1e-12)
    assert np.linalg.norm(normal) == pytest.approx(1.)
    assert np.dot(plane.geometry.row_step, plane.geometry.column_step) == pytest.approx(0., abs=1e-12)
    moved = oblique_plane((11, 13, 15), AFFINE, replace(state, cut_offset=4.5, keep_positive=False))
    np.testing.assert_allclose(np.asarray(moved.origin)-plane.origin, normal * 4.5, atol=1e-12)
    np.testing.assert_allclose(moved.normal, normal)
    if tilt == (0., 0.):
        origin, native_normal = plane_equation(AFFINE, orientation, 3)
        np.testing.assert_allclose(normal, native_normal, atol=1e-12)
        assert np.dot(np.asarray(plane.origin)-origin, normal) == pytest.approx(0., abs=1e-12)


def test_tilt_and_scalar_sampling_have_independent_analytic_oracles():
    state = SceneState(cut_index=5, cut_oblique=True, cut_tilt=(30., 0.))
    plane = oblique_plane((11, 13, 15), np.eye(4), state)
    np.testing.assert_allclose(plane.normal, (0, -.5, np.sqrt(3)/2), atol=1e-12)
    shape = (11, 13, 15)
    z, y, x = np.indices(shape)
    world = transform_points(np.stack((x, y, z), axis=-1), AFFINE)
    values = (world @ np.array([2., -3., 5.]) + 7).astype(np.float32)
    before = values.copy()
    plane = oblique_plane(shape, AFFINE, replace(state, cut_tilt=(27., -18.), cut_offset=1.3))
    rows, cols = np.indices(plane.shape)
    points = (plane.geometry.origin + rows[..., None]*np.asarray(plane.geometry.row_step)
              + cols[..., None]*np.asarray(plane.geometry.column_step))
    sampled = sample_scalar(values, AFFINE, plane); valid = np.isfinite(sampled)
    assert valid.sum() > 60 and not valid.all()
    np.testing.assert_allclose(sampled[valid], (points @ [2., -3., 5.] + 7)[valid], atol=1e-4)
    label_affine = AFFINE.copy(); label_affine[:3, :3] *= .5
    label_affine[:3, 3] += AFFINE[:3, 0] * 2
    labels = np.arange(21*25*29, dtype=np.int32).reshape(21, 25, 29)
    actual = sample_labels(labels, label_affine, plane)
    xyz = transform_points(points, np.linalg.inv(label_affine))
    inside = np.all((xyz >= -.5) & (xyz < np.array(labels.shape[::-1])-.5), axis=-1)
    indices = np.floor(xyz[inside]+.5).astype(int)
    np.testing.assert_array_equal(actual[inside], labels[indices[:, 2], indices[:, 1], indices[:, 0]])
    assert not actual[~inside].any()
    np.testing.assert_array_equal(values, before)
    assert max(oblique_plane((1000, 2000, 3000), AFFINE, state).shape) <= 768
    outside = oblique_plane(shape, AFFINE, replace(state, cut_offset=10000))
    assert not np.isfinite(sample_scalar(values, AFFINE, outside)).any()


@pytest.mark.parametrize('changes', [dict(cut_oblique=1), dict(cut_tilt=(0,)),
    dict(cut_tilt=(True, 0)), dict(cut_tilt=(181, 0)), dict(cut_tilt=(float('nan'), 0)),
    dict(cut_offset=float('inf')), dict(cut_offset=True), dict(cut_tilt=None)])
def test_oblique_state_is_strict(changes):
    with pytest.raises(ValueError):
        SceneState(**changes)


@pytest.mark.parametrize('mode', ['composite', 'mip', 'minip'])
def test_ct_surface_and_opaque_face_share_tilted_plane_with_crop(mode):
    pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import PatientScene
    from vtk.util.numpy_support import vtk_to_numpy
    data = replace(patient_data(), mask_affine=AFFINE, image_affine=AFFINE)
    state = replace(data.state, cut_oblique=True, cut_tilt=(23., -17.), cut_offset=.2,
                    volume_visible=True, volume_mode=mode, crop_enabled=True)
    scene = PatientScene(fake_window(), replace(data, state=state))
    try:
        plane = oblique_plane(data.image_values.shape, AFFINE, state)
        np.testing.assert_allclose(scene.cut_plane_center(), plane.origin)
        np.testing.assert_allclose(scene.clip_plane.GetOrigin(), plane.origin)
        np.testing.assert_allclose(scene.clip_plane.GetNormal(), plane.normal)
        for actor in (scene.volume, *scene.surfaces.values()):
            assert actor.GetMapper().GetNumberOfClippingPlanes() == 1
            np.testing.assert_allclose(actor.GetMapper().GetClippingPlanes().GetItem(0).GetNormal(), plane.normal)
        poly = scene.plane.GetMapper().GetInput()
        assert poly.GetNumberOfCells() > 0 and scene.plane.GetForceOpaque()
        points = vtk_to_numpy(poly.GetPoints().GetData())
        np.testing.assert_allclose((points-plane.origin) @ plane.normal, 0, atol=1e-10)
        cached = scene._oblique_samples
        scene.set_state(replace(state, window_center=200., window_width=10., keep_positive=False))
        assert scene._oblique_samples is cached
        np.testing.assert_allclose(scene.clip_plane.GetNormal(), -np.asarray(plane.normal))
        scene.set_state(replace(state, visible_labels=()))
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == 0
        scene.set_state(replace(state, cut_mode='segmentation', cut_dataset_id=None, cap_mode='full'))
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() > 0
    finally:
        scene.close()


def test_detached_tabs_emit_complete_state_and_source_changes_reset_geometry(app):
    from piriview.ui.three_d_scene import ThreeDSceneControls
    data = patient_data(); control = ThreeDSceneControls(data); states = []
    def receive(state):
        states.append(state); control.bind_scene(state)
    control.changed.connect(receive)
    assert [control.tabs.tabText(i) for i in range(control.tabs.count())] == ['CT', 'Fused image', 'Crop', 'Cut plane', 'Segments', 'Heatmap', 'Animation']
    control.oblique.click(); control.tilt_horizontal.setValue(25); control.tilt_horizontal.editingFinished.emit()
    control.offset.setValue(2.5); control.offset.editingFinished.emit()
    assert states[-1].cut_oblique and states[-1].cut_tilt == (25., 0.) and states[-1].cut_offset == 2.5
    control.flip.click(); assert not states[-1].keep_positive
    count = len(states); control.bind_scene(states[-1]); assert len(states) == count
    control.labels.item(0).setCheckState(Qt.CheckState.Unchecked)
    assert states[-1].visible_labels == (12,)
    control.orientation.setCurrentIndex(1)
    assert states[-1].cut_orientation == 'coronal' and states[-1].cut_tilt == (0., 0.)
    control.tilt_vertical.setValue(-12); control.tilt_vertical.editingFinished.emit()
    control.reset_plane.click(); assert states[-1].cut_tilt == (0., 0.) and states[-1].cut_offset == 0.
    control.source.setCurrentIndex(0)
    assert states[-1].cut_mode == 'segmentation' and not states[-1].cut_oblique
    assert not states[-1].crop_enabled
    control.close()


def test_plane_handles_are_available_for_an_active_native_cut(app):
    from piriview.ui.three_d_scene import ThreeDSceneControls
    control = ThreeDSceneControls(patient_data()); states = []
    control.changed.connect(lambda state: (states.append(state), control.bind_scene(state)))
    assert not control._state.cut_oblique and control.handles.isEnabled()
    control.handles.click()
    assert states[-1].cut_handles and not states[-1].cut_oblique
    control.clip.setChecked(False); control.cut_visible.setChecked(False)
    assert not control.handles.isEnabled()
    control.close()


def test_oblique_project_child_roundtrip_and_format16_migration(rich_workspace, tmp_path):
    from piriview.project import ProjectSerializer
    from piriview.project.migrations import VERSION_16_SCENE_KEYS
    from piriview.three_d.package import read_scene, write_scene
    c, ids, _, ui = rich_workspace; mask = c.segmentation.maps()[0]
    before = c.navigation.snapshot(); values = mask.values.copy()
    state = SceneState(mask.segmentation_id, (12,), 'image', ids[0], cut_index=2,
                       cut_oblique=True, cut_tilt=(23., -17.), cut_offset=-4.25, volume_visible=True)
    c.configure_three_d(state)
    write_scene(tmp_path/'child', c.three_d_scene())
    assert read_scene(tmp_path/'child').state == state
    path = tmp_path/'oblique.piriview'; document, resolver = save(c, path, ui)
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state and document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert c.navigation.snapshot() == before
    np.testing.assert_array_equal(mask.values, values)
    def legacy(manifest):
        manifest['project_format_version'] = 16
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items() if k in VERSION_16_SCENE_KEYS}
    rewrite_archive(path, legacy)
    migrated = ProjectSerializer.load(path)
    assert migrated.three_d_scene == replace(state, cut_oblique=False, cut_tilt=(0., 0.), cut_offset=0.)
    assert migrated.project_provenance == document.project_provenance
    c.configure_three_d(replace(state, cut_mode='segmentation', cut_dataset_id=None))
    assert not c.three_d.state.cut_oblique and c.three_d.state.cut_tilt == (0., 0.)


def two_image_data():
    data = patient_data()
    second = SceneImage('second', 'Other reviewed CT', np.full((3, 4, 5), 900., dtype=np.float32),
                        AFFINE, 800., 200.)
    return replace(data, available_images=(*data.images, second))


def test_multiple_reviewed_sources_survive_package_and_child_selection(app, tmp_path):
    from piriview.three_d.package import read_scene, write_scene
    from piriview.ui.three_d_scene import ThreeDSceneControls
    data = two_image_data(); write_scene(tmp_path, data); loaded = read_scene(tmp_path)
    assert [x.dataset_id for x in loaded.images] == ['image', 'second']
    assert all(not x.values.flags.writeable for x in loaded.images)
    control = ThreeDSceneControls(loaded); states = []
    def receive(state):
        states.append(state); control.bind_scene(state)
    control.changed.connect(receive)
    control.oblique.click(); control.crop_enabled.click()
    control.source.setCurrentIndex(2)
    assert states[-1].cut_dataset_id == 'second' and control.position.maximum() == 2
    assert not states[-1].cut_oblique and not states[-1].crop_enabled
    assert control.center.value() == 800. and control.width.value() == 200.
    control.source.setCurrentIndex(1)
    assert control.position.maximum() == 4 and control.center.value() == 50.
    control.close()


def test_source_switch_replaces_only_ct_resources_and_preserves_camera():
    pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import PatientScene
    from vtk.util.numpy_support import vtk_to_numpy
    data = two_image_data(); state = replace(data.state, volume_visible=True)
    scene = PatientScene(fake_window(), data.with_state(state))
    try:
        surface = scene.surfaces[7]; volume = scene.volume
        camera = scene.renderer.GetActiveCamera(); position = camera.GetPosition()
        scene.set_state(replace(state, cut_dataset_id='second'))
        assert scene.data.image_dataset_id == 'second' and scene.volume is not volume
        assert len(scene.scene.single_volumes) == 1 and scene.surfaces[7] is surface
        assert camera.GetPosition() == position
        np.testing.assert_allclose(vtk_to_numpy(scene.volume.GetMapper().GetInput().GetPointData().GetScalars()), 900.)
        np.testing.assert_allclose(scene.data.image_affine, AFFINE)
        scene.set_state(replace(state, cut_mode='segmentation', cut_dataset_id=None))
        assert scene.data.image_dataset_id == 'image'
    finally:
        scene.close()
