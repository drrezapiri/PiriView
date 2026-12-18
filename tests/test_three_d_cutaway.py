"""Cutaway geometry, masked native pixels and display-only scene regression."""
from dataclasses import replace
import json
import numpy as np
import pytest

from piriview.three_d.cutaway import plane_equation, sampled_plane_labels
from piriview.three_d.geometry import transform_points
from piriview.three_d.models import SceneData, SceneLabel, SceneState


@pytest.mark.parametrize('orientation,axis', [('axial', 2), ('coronal', 1), ('sagittal', 0)])
@pytest.mark.parametrize('sign', [-1, 1])
def test_cut_plane_normal_respects_shear_reflection_and_flip(orientation, axis, sign):
    affine = np.array([[sign*.7, .2, .4, 12], [.1, 1.3, .5, -9], [.3, .1, 2.5, 30], [0, 0, 0, 1.]])
    origin, normal = plane_equation(affine, orientation, 2)
    points = np.ones((3, 3)); points[:, axis] = (1, 2, 3)
    distances = (transform_points(points, affine) - origin) @ normal
    assert distances[0] < 0 and abs(distances[1]) < 1e-12 and distances[2] > 0
    for other in set(range(3)) - {axis}:
        assert abs(affine[:3, other] @ normal) < 1e-12
    flipped_origin, flipped = plane_equation(affine, orientation, 2, False)
    np.testing.assert_allclose(flipped_origin, origin); np.testing.assert_allclose(flipped, -normal)


@pytest.mark.parametrize('orientation,index', [('axial', 1), ('coronal', 2), ('sagittal', 3)])
def test_sampled_labels_match_native_order_and_translated_source(orientation, index):
    pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import plane_pixels
    values = np.arange(60).reshape(3, 4, 5)
    affine = np.array([[-.7, .2, .4, 12], [.1, 1.3, .5, -9], [.3, .1, 2.5, 30], [0, 0, 0, 1.]])
    actual = sampled_plane_labels(values, affine, values.shape, affine, orientation, index)
    np.testing.assert_array_equal(actual, plane_pixels(values, orientation, index))
    source = affine.copy(); source[:3, 3] += affine[:3, 0] * 2
    expected = np.zeros_like(values); expected[:, :, :3] = values[:, :, 2:]
    actual = sampled_plane_labels(values, affine, values.shape, source, orientation, index)
    np.testing.assert_array_equal(actual, plane_pixels(expected, orientation, index))


def test_sampling_rotated_different_resolution_grid_and_outside_coverage():
    mask = np.zeros((3, 4, 5), dtype=np.int16); mask[1, 2, 3] = 7
    # Image x advances in mask y; image y in reversed mask x, at half spacing.
    source = np.array([[0, -.5, 0, 4], [.5, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.]])
    actual = sampled_plane_labels(mask, np.eye(4), (3, 9, 9), source, 'axial', 1)
    expected = np.zeros((9, 9), dtype=np.int16); expected[2:4, 3:5] = 7
    np.testing.assert_array_equal(actual, expected)
    source[:3, 3] = 1e20
    assert not sampled_plane_labels(mask, np.eye(4), (3, 9, 9), source, 'axial', 1).any()


def patient_data():
    mask = np.zeros((5, 7, 7), dtype=np.int16)
    mask[:, 1:6, 1:6] = 7; mask[:, 3, 3] = 0; mask[:, 1, 1] = 12
    values = np.arange(mask.size, dtype=np.float32).reshape(mask.shape)
    mask.flags.writeable = False; values.flags.writeable = False
    return SceneData(SceneState('mask', (7, 12), 'image', 'image', 'axial', 2), 'Example',
        mask, np.eye(4), (SceneLabel(7, 'Shell', (0, 255, 0)), SceneLabel(12, 'Target', (255, 0, 0))),
        values, np.eye(4), 'image', 'Reference')


def test_patient_scene_clips_all_actors_and_caps_only_selected_pixels():
    pytest.importorskip('vtk')
    from types import SimpleNamespace
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.rendering.grayscale import render_grayscale_slice
    data = patient_data(); mask_before = data.mask_values.copy(); image_before = data.image_values.copy()
    # Do not enter the native render-window factory on unsupported CI GPUs.
    window = SimpleNamespace(AddRenderer=lambda *_: None, SetMultiSamples=lambda *_: None,
        Render=lambda: None, RemoveRenderer=lambda *_: None, Finalize=lambda: None)
    scene = PatientScene(window, data)
    try:
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == 24
        assert scene.plane.GetForceOpaque() and scene.plane.GetProperty().GetOpacity() == 1
        for actor in scene.surfaces.values():
            assert actor.GetMapper().GetNumberOfClippingPlanes() == 1
        scene.set_state(replace(data.state, keep_positive=False, surface_opacity=.5,
                                volume_visible=True, volume_preset='bone', volume_opacity=.5,
                                volume_quality='high',
                                label_opacities=((7, .4),), cut_visible=False))
        np.testing.assert_array_equal(scene.clip_plane.GetNormal(), (0, 0, -1))
        assert scene.volume.GetVisibility()
        assert scene.volume.GetMapper() is not scene.scene.mapper
        assert scene.volume.GetMapper().GetNumberOfClippingPlanes() == 1
        assert scene.volume.GetMapper().GetSampleDistance() == pytest.approx(.35)
        assert scene.volume.GetProperty().GetScalarOpacity().GetValue(1000.) == pytest.approx(.375)
        assert scene.surfaces[7].GetProperty().GetOpacity() == pytest.approx(.2)
        assert scene.surfaces[12].GetProperty().GetOpacity() == .5
        assert not scene.plane.GetVisibility()
        scene.set_state(replace(scene.state, visible_labels=(7,), window_center=120., window_width=40., cut_visible=True))
        assert not scene.surfaces[12].GetVisibility()
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == 23
        texture = vtk_to_numpy(scene.plane.GetTexture().GetInput().GetPointData().GetScalars()).reshape(7, 7)
        np.testing.assert_array_equal(texture, render_grayscale_slice(data.image_values[2], window_center=120., window_width=40.))
        old_plane = scene.plane
        scene.set_state(replace(scene.state, surface_opacity=.9))
        assert scene.plane is old_plane  # Opacity edits do not resample caps.
        scene.set_state(replace(scene.state, clip_enabled=False, cap_mode='full'))
        scene.plane.GetMapper().Update()
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == 1
        assert all(a.GetMapper().GetNumberOfClippingPlanes() == 0 for a in scene.surfaces.values())
        assert scene.volume.GetMapper().GetNumberOfClippingPlanes() == 0
        scene.set_state(replace(scene.state, visible_labels=(), cap_mode='segments'))
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == 0
        np.testing.assert_array_equal(data.mask_values, mask_before)
        np.testing.assert_array_equal(data.image_values, image_before)
    finally:
        scene.close()


@pytest.mark.parametrize('kwargs', [dict(clip_enabled=1), dict(keep_positive='no'), dict(cap_mode='unknown'),
    dict(window_center=2), dict(window_center=0, window_width=0), dict(window_center=float('nan'), window_width=10),
    dict(surface_opacity=1.1), dict(surface_opacity=True), dict(label_opacities=((7, -.1),)),
    dict(label_opacities=((7, .5), (7, .6))), dict(volume_visible=1),
    dict(volume_preset='vessel'), dict(volume_opacity=-.1), dict(volume_opacity=True),
    dict(volume_quality='cinematic')])
def test_invalid_cutaway_state_rejected(kwargs):
    with pytest.raises(ValueError):
        SceneState(**kwargs)


def test_display_controls_emit_complete_state_and_restore(app):
    from piriview.ui.three_d_display import ThreeDDisplayControls
    data = patient_data(); control = ThreeDDisplayControls(); states = []
    def receive(state):
        states.append(state); control.bind(state, data.labels, True)
    control.changed.connect(receive); control.bind(data.state, data.labels, True)
    control.flip.click(); assert states[-1].keep_positive is False
    control.cap.setCurrentIndex(1); assert states[-1].cap_mode == 'full'
    control.global_opacity.setValue(50); control.label_opacity.setValue(40)
    assert states[-1].surface_opacity == .5 and states[-1].label_opacities == ((7, .4),)
    control.preset.setCurrentText('Lung'); control.preset.activated.emit(control.preset.currentIndex())
    assert states[-1].window_center == -600 and states[-1].window_width == 1500
    control.volume_visible.click()
    control.volume_preset.setCurrentIndex(control.volume_preset.findData('bone'))
    control.volume_opacity.setValue(55)
    control.volume_quality.setCurrentIndex(control.volume_quality.findData('high'))
    assert states[-1].volume_visible and states[-1].volume_preset == 'bone'
    assert states[-1].volume_opacity == .55 and states[-1].volume_quality == 'high'
    restored = SceneState.from_dict(json.loads(json.dumps(states[-1].to_dict())))
    control.bind(restored, data.labels, True)
    assert control.preset.currentText() == 'Lung' and control.clip.isChecked()
    control.bind(replace(restored, cut_mode='segmentation', cut_dataset_id=None), data.labels, False)
    assert not control.preset.isEnabled() and not control.width.isEnabled()
    assert not control.volume_visible.isEnabled() and not control.volume_quality.isEnabled()
    control.close()


from test_import_ui import app
