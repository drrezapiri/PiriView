"""Native Lung Perfusion snapshots with finite zero and excluded NaN coverage."""
from dataclasses import replace
from threading import Event

import numpy as np
import pytest

from piriview.three_d.models import SceneImage
from piriview.three_d.package import read_scene, write_scene
from test_file_import import controller
from test_lung_perfusion import masked_scene
from test_lung_results import generated
from test_project import reload_into, save
from test_three_d_heatmap_volume import volume_data, fake_window


@pytest.mark.parametrize('crop', [False, True])
def test_perfusion_result_surface_and_mode_changes_after_project_reopen(tmp_path, crop):
    from piriview.three_d.backend_vtk import PatientScene

    c, fusion_id = masked_scene(tmp_path, crop=crop)
    source, result = generated(c, fusion_id)
    state = c.three_d.default_state(c.imaging, c.segmentation, result.segmentation_id)
    c.configure_three_d(replace(state, cut_visible=False, visible_labels=(1, 2)))
    path = tmp_path / 'lung.piriview'
    save(c, path)
    fresh = controller()
    reload_into(fresh, path)
    write_scene(tmp_path / 'snapshot', fresh.three_d_scene())
    data = read_scene(tmp_path / 'snapshot')
    assert [label.name for label in data.labels] == ['Perfusion defect', 'Normal perfusion']
    assert np.isnan(data.image_values).any() and np.any(data.image_values == 0)
    overlay = next(f for f in data.available_fusions if f.fusion_id == fusion_id)
    assert np.isnan(overlay.pet.values).any()
    before = data.image_values.copy()
    renderer = PatientScene(fake_window(), data)
    try:
        assert renderer.plane is renderer.volume is renderer.pet_volume is None
        assert all(actor.GetVisibility() for actor in renderer.surfaces.values())
        settings = replace(data.state, fusion_id=fusion_id, heatmap_source_id='pet:' + fusion_id,
                           heatmap_minimum=-2., heatmap_maximum=3.)
        renderer.set_state(settings)
        assert renderer.surfaces[1].GetMapper().GetScalarVisibility()
        renderer.set_state(replace(settings, heatmap_mode='volume', pet_visible=True, volume_visible=True))
        assert renderer._heatmap_grid.sample_count > 0
        renderer.set_state(data.state)
        assert renderer.heatmap_volumes is None
        np.testing.assert_array_equal(data.mask_values, result.values)
        np.testing.assert_array_equal(data.mask_affine, result.affine)
        np.testing.assert_array_equal(data.image_values, before)
        np.testing.assert_array_equal(overlay.pet.values, source.overlay.volume)
    finally:
        renderer.close()


def test_postprocessed_result_uses_same_masked_snapshot(tmp_path):
    from test_lung_packages import scene
    from piriview.app import lung_packages
    from piriview.segmentation.lung_packages import calculate

    c, job = scene(tmp_path)
    result = calculate(job.request, Event(), lambda *_: None)
    lung_packages.publish(c, job, result)
    c.configure_three_d(c.three_d.default_state(c.imaging, c.segmentation, result.segmentation_id))
    write_scene(tmp_path / 'post', c.three_d_scene())
    data = read_scene(tmp_path / 'post')
    assert data.state.segmentation_id == result.segmentation_id
    np.testing.assert_array_equal(data.mask_values, result.values)
    assert np.isnan(data.image_values).any()


@pytest.mark.parametrize(('file', 'replacement', 'reason'), [
    ('mask', np.ones((2, 2, 2), np.float32), 'segmentation labelmap requires integers'),
    ('mask', np.full((2, 2, 2), 99), 'undeclared label'),
    ('image', np.full((2, 2, 2), np.inf), 'Image ct: infinite'),
    ('image', np.full((2, 2, 2), -np.inf), 'Image ct: infinite'),
    ('image', np.ones((2, 2)), 'Image ct: expected a nonempty 3D'),
    ('image', np.ones((2, 2, 2), complex), 'Image ct: unsupported scalar dtype'),
    ('mask_affine', np.zeros((4, 4)), 'Segmentation mask: invalid spatial affine'),
    ('image_affine', np.full((4, 4), np.nan), 'Image ct: invalid spatial affine'),
])
def test_malformed_snapshot_identifies_source(tmp_path, file, replacement, reason):
    write_scene(tmp_path, volume_data())
    np.save(tmp_path / (file + '.npy'), replacement)
    with pytest.raises(ValueError, match=reason):
        read_scene(tmp_path)


def test_unused_all_missing_image_and_partial_cut_plane(tmp_path):
    from piriview.three_d.backend_vtk import PatientScene

    data = volume_data()
    values = data.image_values.copy()
    values[:, :, :6] = np.nan
    extra = SceneImage('unused', 'Unused', np.full_like(values, np.nan), data.image_affine)
    state = replace(data.state, cut_index=3, cut_visible=True, heatmap_source_id=None, cap_mode='full')
    data = replace(data, state=state, image_values=values,
                   available_images=(replace(data.images[0], values=values), extra))
    write_scene(tmp_path, data)
    scene = PatientScene(fake_window(), read_scene(tmp_path))
    try:
        assert scene.volume is None
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == np.isfinite(values[3]).sum()
        scene.set_state(replace(state, cut_dataset_id='unused', volume_visible=True))
        assert scene.plane.GetMapper().GetInput().GetNumberOfCells() == 0
        assert scene.volume.GetProperty().GetScalarOpacity().GetValue(0) == 0
    finally:
        scene.close()


def test_masked_transfer_preserves_source_knots_and_checks_memory(monkeypatch):
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import ct_volume_property
    from piriview.three_d.scalar_vtk import image_data, display_property, HeatmapBudget
    raw = np.array([np.nan, -200., -100., 0., 80., 300.]).reshape(1, 2, 3)
    before = raw.copy()
    image = image_data(raw)
    codes = vtk_to_numpy(image.GetPointData().GetScalars())
    assert codes[0] == 0 and np.all(np.diff(codes) > 0)
    prop = display_property(image, ct_volume_property('lung', .7))
    assert prop.GetInterpolationTypeAsString() == 'Nearest Neighbor'
    reference = ct_volume_property('lung', .7)
    for code, value in zip(codes[1:], raw.ravel()[1:]):
        assert prop.GetScalarOpacity().GetValue(code) == pytest.approx(reference.GetScalarOpacity().GetValue(value))
        np.testing.assert_allclose(prop.GetRGBTransferFunction().GetColor(code),
                                   reference.GetRGBTransferFunction().GetColor(value), rtol=1e-6)
    assert prop.GetScalarOpacity().GetValue(0.) == 0.
    np.testing.assert_array_equal(raw, before)
    monkeypatch.setattr(HeatmapBudget, 'current', lambda *args, **kwargs: HeatmapBudget(8, 8, 128))
    with pytest.raises(ValueError, match='Masked scalar layer'):
        image_data(raw)


def test_experimental_material_heatmap_retains_recorded_units():
    from types import SimpleNamespace
    from piriview.core.quantities import EXPERIMENTAL_VALUE_LABEL, ValueSemantics
    from piriview.three_d.service import _source_units

    image = SimpleNamespace(modality='CT', value_semantics=ValueSemantics('experimental_gsi_candidate'))
    assert _source_units(image) == EXPERIMENTAL_VALUE_LABEL


def test_masked_layer_refusal_keeps_surfaces_and_switch_reuses_texture(monkeypatch):
    from piriview.three_d.backend_vtk import PatientScene
    from piriview.three_d.heatmap_budget import HeatmapBudget

    data = volume_data()
    values = data.image_values.copy()
    values[:, 0, :] = np.nan
    state = replace(data.state, heatmap_source_id=None)
    data = replace(data, state=state, image_values=values,
                   available_images=(replace(data.images[0], values=values),))
    scene = PatientScene(fake_window(), data)
    try:
        with monkeypatch.context() as limited:
            limited.setattr(HeatmapBudget, 'current', lambda *a, **kw: HeatmapBudget(4, 4, 10))
            with pytest.raises(ValueError, match='Masked scalar layer'):
                scene.set_state(replace(state, volume_visible=True))
        assert scene.state == state and scene.volume is None
        assert all(actor.GetVisibility() for actor in scene.surfaces.values())
        scene.set_state(replace(state, volume_visible=True))
        texture = scene.volume.GetMapper().GetInput()
        scene.set_state(replace(scene.state, heatmap_source_id='image:ct'))
        assert scene.heatmap_volumes.active_image(scene.heatmap_volumes.ct) is texture
        scene.set_state(replace(state, volume_visible=True))
        assert scene.volume.GetMapper().GetInput() is texture
    finally:
        scene.close()
