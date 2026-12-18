"""Independent geometry, projection mapping, widget and persistence contracts."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
from itertools import product
from types import SimpleNamespace
import numpy as np
import pytest

from piriview.three_d.cropping import (native_crop_bounds, crop_fractions_from_world,
                                     interactive_crop_supported)
from piriview.three_d.models import FULL_CROP, SceneState
from test_three_d_cutaway import patient_data
from test_import_ui import app
from test_project import rich_workspace, save, reload_into, rewrite_archive
from test_file_import import controller


@pytest.mark.parametrize('changes', [dict(volume_mode='average'), dict(crop_enabled=1),
    dict(crop_box_visible=0), dict(crop_bounds=(0, 1)), dict(crop_bounds=(0, 0, 0, 1, 0, 1)),
    dict(crop_bounds=(-.1, 1, 0, 1, 0, 1)), dict(crop_bounds=(False, 1, 0, 1, 0, 1)),
    dict(projection_width=0), dict(projection_center=float('nan'))])
def test_strict_projection_crop_state(changes):
    with pytest.raises(ValueError):
        SceneState(**changes)


def test_crop_box_handles_follow_every_crop_affected_volume():
    from piriview.three_d.crop_widget import crop_box_should_be_visible
    base = SceneState('mask', (1,), crop_enabled=True)
    assert crop_box_should_be_visible(replace(base, volume_visible=True))
    assert crop_box_should_be_visible(replace(base, heatmap_source_id='image:ct',
                                               heatmap_mode='volume'))
    assert not crop_box_should_be_visible(replace(base, heatmap_source_id='image:ct',
                                                   heatmap_mode='surface'))
    assert not crop_box_should_be_visible(replace(base, volume_visible=True,
                                                   crop_box_visible=False))


@pytest.mark.parametrize('shear', [0., .4])
@pytest.mark.parametrize('sign', [-1, 1])
def test_native_crop_roundtrip_rotated_reflected_anisotropic(shear, sign):
    affine = np.array([[0, -1.3, shear, 35], [sign*.7, 0, 0, -90], [0, 0, 2.5, 17], [0, 0, 0, 1.]])
    shape = (20, 30, 40); fractions = (.1, .9, .2, .8, .3, .7)
    bounds = native_crop_bounds(shape, fractions)
    np.testing.assert_allclose(bounds, (3.5, 35.5, 5.5, 23.5, 5.5, 13.5))
    points = np.array(list(product(bounds[:2], bounds[2:4], bounds[4:])))
    world = points @ affine[:3, :3].T + affine[:3, 3]
    np.testing.assert_allclose(crop_fractions_from_world(world, affine, shape), fractions)
    assert interactive_crop_supported(affine) == (shear == 0)


def fake_window():
    return SimpleNamespace(AddRenderer=lambda *_: None, SetMultiSamples=lambda *_: None,
        Render=lambda: None, RemoveRenderer=lambda *_: None, Finalize=lambda: None)


@pytest.mark.parametrize('mode,blend', [('composite', 0), ('mip', 1), ('minip', 2)])
def test_crop_and_cutaway_coexist_without_seven_planes(mode, blend):
    pytest.importorskip('vtk')
    from piriview.three_d.backend_vtk import PatientScene
    data = patient_data(); scene = PatientScene(fake_window(), data)
    mask = data.mask_values.copy(); image = data.image_values.copy()
    try:
        state = replace(data.state, volume_visible=True, volume_mode=mode, crop_enabled=True,
                        crop_bounds=(.2, .8, .1, .9, .3, .7), projection_center=100., projection_width=200.)
        scene.set_state(state); actor = scene.volume; mapper = actor.GetMapper()
        assert mapper.GetBlendMode() == blend and mapper.GetCropping()
        assert mapper.GetCroppingRegionFlags() == 8192
        assert mapper.GetNumberOfClippingPlanes() == 1
        np.testing.assert_allclose(mapper.GetCroppingRegionPlanes(), (.9, 5.1, .2, 5.8, 1., 3.))
        assert all(a.GetMapper().GetNumberOfClippingPlanes() == 1 for a in scene.surfaces.values())
        if mode != 'composite':
            prop = actor.GetProperty()
            assert not prop.GetShade()
            for value, expected in ((-1000., 0.), (0., 0.), (100., .5), (200., 1.), (2000., 1.)):
                np.testing.assert_allclose(prop.GetRGBTransferFunction().GetColor(value), [expected]*3)
                assert prop.GetScalarOpacity().GetValue(value) == pytest.approx(.35)
        scene.set_state(replace(state, volume_mode='composite', crop_enabled=False, clip_enabled=False))
        assert scene.volume is actor and not mapper.GetCropping()
        assert mapper.GetNumberOfClippingPlanes() == 0 and actor.GetProperty().GetShade()
        np.testing.assert_array_equal(data.mask_values, mask); np.testing.assert_array_equal(data.image_values, image)
    finally:
        scene.close()


def test_controls_crop_projection_and_invalid_bounds(app):
    from piriview.ui.three_d_display import ThreeDDisplayControls
    control = ThreeDDisplayControls(); data = patient_data(); states = []
    def changed(state):
        states.append(state); control.bind(state, data.labels, True)
    control.changed.connect(changed); control.bind(data.state, data.labels, True)
    control.volume_mode.setCurrentIndex(control.volume_mode.findData('minip'))
    control.crop_enabled.click(); control.crop_spins[0].setValue(25)
    control.crop_spins[0].editingFinished.emit()
    assert states[-1].volume_mode == 'minip' and states[-1].crop_bounds[0] == .25
    assert states[-1].window_center is None  # Independent cut-plane display.
    count = len(states); control.crop_spins[1].setValue(10); control.crop_spins[1].editingFinished.emit()
    assert len(states) == count and control.crop_spins[1].value() == 100
    control.crop_reset.click(); assert states[-1].crop_bounds == FULL_CROP
    control.bind(states[-1], data.labels, False)
    assert not control.crop_enabled.isEnabled() and not control.volume_mode.isEnabled()
    control.close()


@pytest.mark.parametrize('sign', [-1, 1])
def test_box_widget_full_affine_and_commit_without_a_render_context(sign):
    vtk = pytest.importorskip('vtk')
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.crop_widget import CropBoxWidget
    data = patient_data()
    affine = np.array([[0, -1.3, 0, 35], [sign*.7, 0, 0, -90], [0, 0, 2.5, 17], [0, 0, 0, 1.]])
    state = replace(data.state, crop_bounds=(.1, .9, .2, .8, .3, .7))
    scene = SimpleNamespace(data=replace(data, image_affine=affine), state=state, renderer=vtk.vtkRenderer())
    emitted = []; box = CropBoxWidget(scene, None, emitted.append)
    try:
        poly = vtk.vtkPolyData(); box.representation.GetPolyData(poly)
        points = vtk_to_numpy(poly.GetPoints().GetData())[:8]
        np.testing.assert_allclose(crop_fractions_from_world(points, affine, data.image_values.shape), state.crop_bounds, atol=1e-6)
        box._commit()
        np.testing.assert_allclose(emitted[-1].crop_bounds, state.crop_bounds, atol=1e-6)
        assert not box.widget.GetRotationEnabled() and not box.widget.GetTranslationEnabled()
        assert not box.widget.GetScalingEnabled() and box.widget.GetMoveFacesEnabled()
    finally:
        box.close()


def test_project_projection_crop_and_format15_migration(rich_workspace, tmp_path):
    from piriview.project import ProjectSerializer
    from piriview.project.migrations import VERSION_15_SCENE_KEYS
    c, ids, _, ui = rich_workspace; mask = c.segmentation.maps()[0]
    before = c.navigation.snapshot()
    state = SceneState(mask.segmentation_id, (12,), 'image', ids[0], volume_visible=True,
        volume_mode='minip', projection_center=-600., projection_width=1500.,
        crop_enabled=True, crop_box_visible=False, crop_bounds=(.2, .8, .1, .9, .3, .7))
    c.configure_three_d(state)
    assert c.navigation.snapshot() == before
    path = tmp_path / 'crop.piriview'; document, resolver = save(c, path, ui)
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state and document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    def legacy(manifest):
        manifest['project_format_version'] = 15
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items() if k in VERSION_15_SCENE_KEYS}
    rewrite_archive(path, legacy)
    migrated = ProjectSerializer().load(path)
    assert migrated.three_d_scene.volume_mode == 'composite'
    assert not migrated.three_d_scene.crop_enabled and migrated.three_d_scene.volume_visible
    assert migrated.project_provenance == document.project_provenance
    c.configure_three_d(replace(state, cut_mode='segmentation', cut_dataset_id=None))
    assert not c.three_d.state.crop_enabled and c.three_d.state.crop_bounds == FULL_CROP
