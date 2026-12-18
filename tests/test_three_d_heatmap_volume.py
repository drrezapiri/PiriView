"""Masked quantitative volumes: independent geometry, support and state oracles."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from piriview.three_d.heatmap_volume import build_heatmap_grid
from piriview.three_d.models import SceneData, SceneImage, SceneLabel, SceneScalar, SceneState
from test_import_ui import app
from test_project import rich_workspace, save, reload_into, rewrite_archive
from test_file_import import controller


def volume_data():
    mask = np.zeros((15, 17, 19), np.uint8)
    mask[2:7, 3:9, 4:10] = 7; mask[9:12, 10:14, 12:16] = 12
    z, y, x = np.indices(mask.shape)
    values = (x + 10*y + 100*z - 700).astype(np.float32)
    affine = np.array([[0., -2., .2, 13.], [-1.5, 0., .1, -8.],
                       [0., 0., 2.5, 21.], [0., 0., 0., 1.]])
    image = SceneImage('ct', 'CT', values, affine, 0., 1400., 'HU')
    state = SceneState('mask', (7, 12), 'image', 'ct', cut_visible=False,
        clip_enabled=False, heatmap_source_id='image:ct', heatmap_mode='volume',
        heatmap_minimum=-700., heatmap_maximum=700.)
    return SceneData(state, 'Heatmap', mask, affine,
        (SceneLabel(7, 'First', (20, 200, 40)), SceneLabel(12, 'Second', (200, 20, 40))),
        values, affine, 'ct', 'CT', 0., 1400., (image,))


def fake_window():
    return SimpleNamespace(AddRenderer=lambda *_: None, SetMultiSamples=lambda *_: None,
        Render=lambda: None, RemoveRenderer=lambda *_: None, Finalize=lambda: None)


def test_volume_uses_original_mask_lattice_and_independent_full_source_affine():
    # Analytic physical field on a DIFFERENT source lattice, not a call to the
    # implementation sampler to construct the expected result.
    mask = np.zeros((6, 7, 8), np.uint8); mask[1:5, 2:6, 2:7] = 7
    mask[2, 3, 4] = 12
    a = np.array([[0., -1.2, .1, 4.], [-.8, 0., .2, 5.],
                  [0., 0., 1.5, -2.], [0., 0., 0., 1.]])
    b = np.array([[.7, .1, 0., -15.], [0., .9, .1, -15.],
                  [0., 0., .8, -15.], [0., 0., 0., 1.]])
    z, y, x = np.indices((40, 40, 40))
    px = .7*x + .1*y - 15; py = .9*y + .1*z - 15; pz = .8*z - 15
    values = (2*px - 3*py + 4*pz).astype(np.float32)
    source = SceneScalar('image:x', 'Field', values, b, 'intensity', -100., 100.)
    before = values.copy(); original_mask = mask.copy()
    grid = build_heatmap_grid(mask, a, (7,), source)
    zz, yy, xx = np.indices(grid.values.shape)
    physical = np.stack((xx, yy, zz), -1) @ grid.affine[:3, :3].T + grid.affine[:3, 3]
    expected = physical @ np.array([2., -3., 4.])
    covered = grid.values != 0
    recovered = (grid.values[covered].astype(float)-1)*(grid.maximum-grid.minimum)+grid.minimum
    np.testing.assert_allclose(recovered, expected[covered], atol=2e-5)
    assert grid.sample_count == np.count_nonzero(mask == 7)
    for axis in range(3):
        assert not np.take(grid.values, [0, -1], axis=axis).any()
    assert not grid.values.flags.writeable and not grid.affine.flags.writeable
    np.testing.assert_array_equal(mask, original_mask); np.testing.assert_array_equal(values, before)


def test_zero_negative_missing_and_empty_support_are_distinct():
    mask = np.ones((3, 3, 5), np.uint8)
    values = np.broadcast_to(np.array([-2., 0., 5.], np.float32), (3, 3, 3)).copy()
    values[1, 1, 1] = np.nan
    source = SceneScalar('image:x', 'Field', values, np.eye(4), 'intensity', -2., 5.)
    grid = build_heatmap_grid(mask, np.eye(4), (1,), source)
    assert grid.sample_count == 26
    assert grid.values[1, 1, 1] == 1.  # negative minimum, not missing
    assert grid.values[1, 1, 2] > 1.  # real zero stays supported
    assert grid.values[2, 2, 2] == 0.  # NaN source
    assert not grid.values[:, :, 4:].any()  # beyond source coverage
    empty = build_heatmap_grid(mask, np.eye(4), (), source)
    assert empty.values.shape == (3, 3, 3) and not empty.values.any() and empty.sample_count == 0
    with pytest.raises(ValueError, match='display limit'):
        build_heatmap_grid(mask, np.eye(4), (1,), source, max_voxels=100)


@pytest.mark.parametrize('change', [dict(heatmap_mode='mip'), dict(heatmap_curve='bands'),
    dict(heatmap_opacity=True), dict(heatmap_opacity=-.1), dict(heatmap_opacity=1.01),
    dict(heatmap_opacity=float('nan')), dict(volume_visible=True, volume_mode='mip'),
    dict(pet_visible=True, fusion_id='fusion:x', pet_mode='mip')])
def test_volume_state_rejects_invalid_or_ambiguous_display(change):
    with pytest.raises(ValueError):
        replace(volume_data().state, **change)


def test_custom_opacity_curve_is_strict_and_roundtrips():
    points = ((0., .05), (.2, .8), (.65, .3), (1., 1.))
    state = SceneState(heatmap_curve='custom', heatmap_opacity_points=points)
    assert SceneState.from_dict(state.to_dict()) == state
    for invalid in (((0., 0.),), ((0., 0.), (.5, .2), (.5, .8), (1., 1.)),
                    ((.1, 0.), (1., 1.)), ((0., 0.), (1., 1.2))):
        with pytest.raises(ValueError, match='control points'):
            SceneState(heatmap_curve='custom', heatmap_opacity_points=invalid)


@pytest.mark.parametrize('curve', ['linear', 'uniform'])
def test_opacity_is_in_source_units_and_zero_sentinel_is_transparent(curve):
    pytest.importorskip('vtk')
    from piriview.three_d.heatmap_volume_vtk import heatmap_property
    data = volume_data(); source = data.heatmap_for_state(data.state)
    grid = build_heatmap_grid(data.mask_values, data.mask_affine, (7, 12), source)
    state = replace(data.state, heatmap_minimum=-300., heatmap_maximum=300.,
                    heatmap_opacity=.6, heatmap_curve=curve)
    prop = heatmap_property(grid, state); alpha = prop.GetScalarOpacity()
    assert alpha.GetValue(0.) == 0 and prop.GetInterpolationTypeAsString() == 'Nearest Neighbor'
    for value, ramp in [(-400., 0.), (0., .5), (400., 1.)]:
        assert alpha.GetValue(float(grid.encode(value))) == pytest.approx(.6*(ramp if curve == 'linear' else 1.), abs=.002)


def test_custom_opacity_points_shape_the_volume_transfer_function():
    pytest.importorskip('vtk')
    from piriview.three_d.heatmap_volume_vtk import heatmap_property
    data = volume_data(); source = data.heatmap_for_state(data.state)
    grid = build_heatmap_grid(data.mask_values, data.mask_affine, (7, 12), source)
    state = replace(data.state, heatmap_minimum=-300., heatmap_maximum=300.,
        heatmap_opacity=.8, heatmap_curve='custom',
        heatmap_opacity_points=((0., .1), (.25, 1.), (.75, .2), (1., .6)))
    alpha = heatmap_property(grid, state).GetScalarOpacity()
    for value, expected in [(-300., .08), (-150., .8), (150., .16), (300., .48)]:
        assert alpha.GetValue(float(grid.encode(value))) == pytest.approx(expected, abs=.003)


def test_cached_grid_reused_during_drag_range_crop_and_mode_changes(monkeypatch):
    pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import PatientScene
    import piriview.three_d.heatmap_volume as module
    data = volume_data(); before = data.mask_values.copy()
    scene = PatientScene(fake_window(), data)
    try:
        grid = scene._heatmap_grid; actor = scene.heatmap_volumes.actor
        image = scene.heatmap_volumes.mapper.GetInputDataObject(2, 0)
        assert scene.surfaces[7] is None
        for change in [dict(cut_oblique=True, cut_tilt=(35., -23.), clip_enabled=True),
                       dict(cut_offset=1.5), dict(heatmap_minimum=-500.),
                       dict(heatmap_curve='uniform'), dict(heatmap_opacity=.1),
                       dict(crop_enabled=True, crop_bounds=(0., .5, 0., 1., 0., 1.)),
                       dict(heatmap_mode='both', surface_opacity=.2)]:
            scene.set_state(replace(scene.state, **change), interactive=True)
            assert scene._heatmap_grid is grid and scene.heatmap_volumes.actor is actor
            assert scene.heatmap_volumes.mapper.GetInputDataObject(2, 0) is image
        assert scene.surfaces[7].GetVisibility()
        scene.set_state(replace(scene.state, heatmap_mode='surface', volume_visible=True))
        assert not actor.GetVisibility() and scene.volume.GetVisibility()
        assert scene._heatmap_grid is None and scene.heatmap_volumes is None
        scene.set_state(replace(scene.state, heatmap_mode='volume', visible_labels=(12,)))
        assert scene._heatmap_grid is not grid and scene.volume is None
        assert scene._heatmap_grid.sample_count == np.count_nonzero(data.mask_values == 12)
        prior = scene.state; prior_actor = scene.heatmap_volumes.actor
        def reject(*args, **kwargs):
            raise ValueError('display limit')
        monkeypatch.setattr(module, 'build_heatmap_grid', reject)
        with pytest.raises(ValueError, match='display limit'):
            scene.set_state(replace(prior, visible_labels=(7,)))
        assert scene.state == prior and scene.heatmap_volumes.actor is prior_actor
        np.testing.assert_array_equal(data.mask_values, before)
    finally:
        scene.close()


def test_compact_controls_emit_volume_mode_and_force_composite(app):
    from piriview.ui.three_d_scene import ThreeDSceneControls
    data = volume_data(); data = replace(data, state=replace(data.state,
        heatmap_mode='surface', volume_visible=True, volume_mode='mip'))
    control = ThreeDSceneControls(data); states = []
    def receive(state):
        states.append(state); control.bind_scene(state)
    control.changed.connect(receive)
    control.heatmap_mode.setCurrentIndex(control.heatmap_mode.findData('both'))
    assert states[-1].heatmap_mode == 'both' and states[-1].volume_mode == 'composite'
    assert not control.volume_mode.isEnabled()
    assert control.crop_enabled.text() == 'Crop CT and heatmap volumes'
    control.heatmap_opacity.setValue(64)
    control.heatmap_curve.setCurrentIndex(control.heatmap_curve.findData('uniform'))
    assert states[-1].heatmap_opacity == .64 and states[-1].heatmap_curve == 'uniform'
    control.heatmap_curve_editor.canvas.add_point()
    assert states[-1].heatmap_curve == 'custom' and len(states[-1].heatmap_opacity_points) == 3
    assert 'Heatmap' in [control.tabs.tabText(i) for i in range(control.tabs.count())]
    requests = []
    control.rotation_center_pick_requested.connect(lambda active: requests.append(('pick', active)))
    control.rotation_center_plane_requested.connect(lambda: requests.append(('plane',)))
    control.rotation_center_reset_requested.connect(lambda: requests.append(('reset',)))
    control.rotation_center_pick.click(); control.rotation_center_plane.click()
    control.rotation_center_reset.click()
    assert ('pick', True) in requests and ('plane',) in requests and ('reset',) in requests
    for button in (control.rotation_center_pick, control.rotation_center_plane,
                   control.rotation_center_reset):
        assert button.accessibleName() and not button.icon().isNull()
    control.bind_rotation_center((1., 2., 3.), 'Picked center')
    assert not control.rotation_center_pick.isChecked()
    assert '1.0, 2.0, 3.0 mm' in control.rotation_center_status.text()
    control.close()


def test_volume_project_and_package_roundtrip_preserve_owners_and_format19_appearance(rich_workspace, tmp_path):
    from piriview.project import ProjectSerializer
    from piriview.project.migrations import VERSION_19_SCENE_KEYS, VERSION_20_SCENE_KEYS
    from piriview.three_d.package import read_scene, write_scene
    c, ids, recipe, ui = rich_workspace; mask = c.segmentation.maps()[0]
    nav = c.navigation.workspace_snapshot(); original = mask.values.copy()
    state = SceneState(mask.segmentation_id, (7, 12), 'image', ids[0],
        heatmap_source_id='pet:' + recipe.dataset_id, heatmap_mode='both',
        heatmap_minimum=.2, heatmap_maximum=7., heatmap_opacity=.27, heatmap_curve='uniform')
    c.configure_three_d(state); data = c.three_d_scene()
    write_scene(tmp_path/'child', data); child = read_scene(tmp_path/'child')
    assert child.state == state and not child.heatmap_for_state(state).values.flags.writeable
    path = tmp_path/'volume.piriview'; document, resolver = save(c, path, ui)
    restored = controller(); reload_into(restored, path, document, resolver)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION and restored.three_d.state == state
    assert c.navigation.workspace_snapshot() == nav
    np.testing.assert_array_equal(mask.values, original)
    def old(manifest):
        manifest['project_format_version'] = 19
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items() if k in VERSION_19_SCENE_KEYS}
    rewrite_archive(path, old)
    assert ProjectSerializer.load(path).three_d_scene == replace(state, heatmap_mode='surface',
        heatmap_opacity=.35, heatmap_curve='linear')
    save(c, path, ui)
    def version20(manifest):
        manifest['project_format_version'] = 20
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items()
                                     if k in VERSION_20_SCENE_KEYS}
    rewrite_archive(path, version20)
    migrated = ProjectSerializer.load(path).three_d_scene
    assert migrated.heatmap_curve == 'uniform'
    assert migrated.heatmap_opacity_points == ((0., 1.), (1., 1.))
