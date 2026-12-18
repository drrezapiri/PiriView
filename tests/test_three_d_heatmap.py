"""Quantitative 3D surface display, derived-mesh and screenshot contracts."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import json

import numpy as np
import pytest

from piriview.three_d.heatmap import finite_range, sample_scalar_points
from piriview.three_d.models import SceneData, SceneImage, SceneLabel, SceneState
from test_file_import import controller
from test_import_ui import app
from test_project import reload_into, rewrite_archive, rich_workspace, save


def test_quantitative_points_use_complete_affine_trilinear_sampling_and_missing_coverage():
    z, y, x = np.indices((4, 5, 6))
    values = (100*z + 10*y + x).astype(np.float32)
    affine = np.array([[0., -2., .2, 12.], [1.5, 0., .1, -7.],
                       [0., 0., 3., 20.], [0., 0., 0., 1.]])
    voxels = np.array([[1.25, 2.5, .75], [5., 4., 3.]])
    from piriview.three_d.geometry import transform_points
    points = transform_points(voxels, affine)
    actual = sample_scalar_points(values, affine, np.vstack((points, [1e6, 1e6, 1e6])))
    np.testing.assert_allclose(actual[:2], [100*.75 + 10*2.5 + 1.25, 345.])
    assert np.isnan(actual[2]) and not actual.flags.writeable
    boundary = transform_points([[-.5, 2., 1.], [5.5, 2., 1.]], affine)
    np.testing.assert_allclose(sample_scalar_points(values, affine, boundary), [120., 125.])
    assert finite_range([np.nan, 3., 7.]) == (3., 7.)
    assert finite_range([4., 4.]) == (4., 5.)


@pytest.mark.parametrize('changes', [
    dict(surface_smoothing='extreme'), dict(surface_decimation=-.1), dict(surface_decimation=.91),
    dict(heatmap_source_id='raw:x'), dict(heatmap_minimum=2., heatmap_maximum=2.),
    dict(heatmap_minimum=float('nan')), dict(heatmap_colormap='Viridis'),
    dict(heatmap_legend=1), dict(heatmap_source_id='image:x'),
])
def test_quantitative_state_is_strict(changes):
    if changes.get('heatmap_source_id') == 'image:x':
        changes['segmentation_id'] = None
    with pytest.raises(ValueError):
        SceneState(**changes)


def test_heatmap_project_package_and_format18_migration_are_read_only(rich_workspace, tmp_path):
    from piriview.project import ProjectSerializer
    from piriview.project.migrations import VERSION_18_SCENE_KEYS
    from piriview.three_d.package import read_scene, write_scene
    c, ids, recipe, ui = rich_workspace; mask = c.segmentation.maps()[0]
    original_mask = mask.values.copy(); original_image = c.imaging.load_series(ids[0]).volume.copy()
    original_pet = c.imaging.load_series(ids[1]).volume.copy()
    state = SceneState(mask.segmentation_id, (7, 12), 'image', ids[0], cut_index=2,
        surface_smoothing='medium', surface_decimation=.45,
        heatmap_source_id='pet:' + recipe.dataset_id, heatmap_minimum=.2, heatmap_maximum=7.,
        heatmap_colormap='Inverse Gray', heatmap_legend=False)
    c.configure_three_d(state); data = c.three_d_scene()
    source = data.heatmap_for_state(state)
    assert source.units == c.imaging.load_series(ids[1]).pet_units.label
    assert source.values is c.imaging.load_series(ids[1]).volume
    assert next(item for item in data.heatmap_sources
                if item.source_id == 'image:' + ids[0]).units == 'HU'
    write_scene(tmp_path/'child', data); child = read_scene(tmp_path/'child')
    assert child.state == state and child.heatmap_for_state(state).units == source.units
    assert not child.heatmap_for_state(state).values.flags.writeable
    path = tmp_path/'heatmap.piriview'; document, resolver = save(c, path, ui)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state
    np.testing.assert_array_equal(mask.values, original_mask)
    np.testing.assert_array_equal(c.imaging.load_series(ids[0]).volume, original_image)
    np.testing.assert_array_equal(c.imaging.load_series(ids[1]).volume, original_pet)

    def old(manifest):
        manifest['project_format_version'] = 18
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items()
                                     if k in VERSION_18_SCENE_KEYS}
    rewrite_archive(path, old)
    migrated = ProjectSerializer.load(path)
    assert migrated.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert migrated.three_d_scene == replace(state, surface_smoothing='off', surface_decimation=0.,
        heatmap_source_id=None, heatmap_minimum=0., heatmap_maximum=1.,
        heatmap_colormap='Rainbow', heatmap_legend=True)


def test_service_rejects_unreviewed_heatmap_source(rich_workspace):
    c, ids, _, _ = rich_workspace; mask = c.segmentation.maps()[0]
    with pytest.raises(ValueError, match='heatmap source'):
        c.configure_three_d(SceneState(mask.segmentation_id, (7,),
            heatmap_source_id='image:not-reviewed'))


def test_surface_controls_emit_source_defaults_and_derived_mesh_settings(app):
    from piriview.ui.three_d_scene import ThreeDSceneControls
    mask = np.zeros((8, 9, 10), dtype=np.uint8); mask[1:-1, 1:-1, 1:-1] = 7
    image = np.arange(mask.size, dtype=np.float32).reshape(mask.shape)
    source = SceneImage('ct', 'Reviewed CT', image, np.eye(4), 50., 400., 'HU')
    data = SceneData(SceneState('mask', (7,), 'image', 'ct'), 'Example', mask, np.eye(4),
        (SceneLabel(7, 'Target', (10, 200, 30)),), image, np.eye(4), 'ct', 'Reviewed CT',
        50., 400., (source,))
    control = ThreeDSceneControls(data); states = []
    def receive(state):
        states.append(state); control.bind_scene(state)
    control.changed.connect(receive)
    control.heatmap_source.setCurrentIndex(control.heatmap_source.findData('image:ct'))
    assert states[-1].heatmap_source_id == 'image:ct'
    assert (states[-1].heatmap_minimum, states[-1].heatmap_maximum) == (-150., 250.)
    assert control.heatmap_notice.text().startswith('Units: HU')
    control.surface_smoothing.setCurrentIndex(control.surface_smoothing.findData('strong'))
    control.surface_decimation.setValue(55)
    assert states[-1].surface_smoothing == 'strong' and states[-1].surface_decimation == .55
    previous = states[-1]
    control.heatmap_minimum.setValue(500.); control.heatmap_minimum.editingFinished.emit()
    assert states[-1] == previous and control.heatmap_minimum.value() == previous.heatmap_minimum
    control.close()


def test_derived_surface_heatmap_rebuild_rules_and_mask_immutability():
    vtk = pytest.importorskip('vtk')
    from types import SimpleNamespace
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import PatientScene, surface_polydata
    shape = (32, 32, 32); z, y, x = np.indices(shape)
    mask = ((((z-16)/11)**2 + ((y-16)/10)**2 + ((x-16)/9)**2) < 1).astype(np.uint8) * 7
    image = (x + y*2 + z*3).astype(np.float32); before = mask.copy()
    source = SceneImage('ct', 'CT', image, np.eye(4), 48., 96., 'HU')
    state = SceneState('mask', (7,), 'image', 'ct', cut_visible=False, clip_enabled=False,
        heatmap_source_id='image:ct', heatmap_minimum=0., heatmap_maximum=96.)
    data = SceneData(state, 'Example', mask, np.eye(4), (SceneLabel(7, 'Target', (1,2,3)),),
        image, np.eye(4), 'ct', 'CT', 48., 96., (source,))
    window = SimpleNamespace(AddRenderer=lambda *_: None, SetMultiSamples=lambda *_: None,
        Render=lambda: None, RemoveRenderer=lambda *_: None, Finalize=lambda: None)
    scene = PatientScene(window, data)
    try:
        actor = scene.surfaces[7]; scalars = vtk_to_numpy(actor.GetMapper().GetInput().GetPointData().GetScalars())
        assert actor.GetMapper().GetScalarVisibility() and np.isfinite(scalars).any()
        scene.set_state(replace(state, heatmap_minimum=5., heatmap_colormap='Hot'))
        assert scene.surfaces[7] is actor
        scene.set_state(replace(scene.state, surface_smoothing='light', surface_decimation=.6))
        assert scene.surfaces[7] is not actor
        full = surface_polydata(mask, np.eye(4)).GetNumberOfPolys()
        reduced = surface_polydata(mask, np.eye(4), 'light', .6).GetNumberOfPolys()
        assert 0 < reduced < full
        np.testing.assert_array_equal(mask, before)
    finally:
        scene.close()


def test_png_screenshot_embeds_scene_metadata_atomically(tmp_path):
    from PIL import Image
    from piriview.three_d.presentation import save_screenshot, screenshot_metadata
    values = np.zeros((2, 3, 4), dtype=np.float32)
    source = SceneImage('ct', 'CT source', values, np.eye(4), 0., 10., 'HU')
    state = SceneState('mask', (7,), heatmap_source_id='image:ct',
                       heatmap_minimum=-5., heatmap_maximum=5.)
    data = SceneData(state, 'Named scene', np.zeros_like(values, dtype=np.uint8), np.eye(4),
        (SceneLabel(7, 'Target', (1,2,3)),), available_images=(source,))
    metadata = screenshot_metadata(data, state, vtk_version='9.test', size=(7, 5))
    path = save_screenshot(tmp_path/'capture.png', np.full((5, 7, 3), 123, dtype=np.uint8), metadata)
    image = Image.open(path)
    assert image.size == (7, 5)
    embedded = json.loads(image.info['PiriView3D'])
    assert embedded['scene_name'] == 'Named scene' and embedded['pixel_size'] == [7, 5]
    assert embedded['quantitative_source']['units'] == 'HU'
    assert embedded['state'] == state.to_dict()
    with pytest.raises(ValueError):
        save_screenshot(tmp_path/'bad.jpg', np.zeros((2, 2, 3), dtype=np.uint8), metadata)
    assert not (tmp_path/'capture.png.tmp').exists()


def test_orientation_cube_uses_scene_lps_anatomical_faces():
    pytest.importorskip('vtk')
    from piriview.three_d.presentation import orientation_cube
    cube = orientation_cube()
    assert (cube.GetXPlusFaceText(), cube.GetXMinusFaceText()) == ('L', 'R')
    assert (cube.GetYPlusFaceText(), cube.GetYMinusFaceText()) == ('P', 'A')
    assert (cube.GetZPlusFaceText(), cube.GetZMinusFaceText()) == ('S', 'I')


def test_diagnostic_profile_mode_dispatches_and_writes_report(tmp_path, monkeypatch):
    from piriview.three_d import diagnostic, graphics_probe, performance
    monkeypatch.setattr(graphics_probe, 'desktop_context', lambda: (None, None))
    monkeypatch.setattr(performance, 'performance_profile',
                        lambda output: {'status': 'passed', 'profile': 'test'})
    assert diagnostic.main(['--profile', '--output', str(tmp_path)]) == 0
    assert json.loads((tmp_path/'report.json').read_text())['profile'] == 'test'
