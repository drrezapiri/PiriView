from dataclasses import asdict, replace
import numpy as np
import pytest
from pydicom.uid import generate_uid

from piriview.core.display import PetDisplay
from piriview.core.fusion import FusionDisplay
from piriview.core.slab import SlabMode, SlabSettings
from piriview.fusion.sampling import sample_plane
from piriview.fusion.workspace import FusionWorkspace
from piriview.imaging.relationships import CoordinateBasis
from piriview.imaging.transforms import RigidTransform
from piriview.navigation.service import NavigationService
from piriview.rendering.fusion import render_fusion
from piriview.rendering.grayscale import render_grayscale_slice
from sync_fixtures import write_sync_pair
from test_pet_ct_sync_integration import controller_for_pair


@pytest.fixture
def fusion_pair(tmp_path):
    ids = write_sync_pair(tmp_path, enhanced_pet=True, pet_options={"frame_uid": generate_uid()})
    controller = controller_for_pair(tmp_path, ids)
    workspace = FusionWorkspace(controller.imaging)
    workspace.select_sources(*ids)
    return controller, ids, workspace


def commit(controller, workspace, cell=2):
    recipe = workspace.commit(description="Synthetic fusion", confirmed=True)
    controller.assign_series_to_cell(recipe.dataset_id, cell_id=cell)
    return recipe


def test_fusion_rejects_using_the_same_source_for_both_layers(fusion_pair):
    controller, ids, _ = fusion_pair
    with pytest.raises(ValueError, match='different CT and scalar overlay'):
        controller.imaging.validate_fusion_pair(ids[0], ids[0])


@pytest.mark.parametrize('orientation', ('axial', 'coronal', 'sagittal'))
def test_linear_sampling_on_different_grids_preserves_coordinates_units_and_source_values(fusion_pair, orientation):
    c, ids, w = fusion_pair
    source = c.imaging.loaded_dataset(ids[1]).volume.copy()
    recipe = commit(c, w)
    assert c.imaging.loaded_dataset(recipe.dataset_id) is None  # no synthetic quantitative volume
    c.set_orientation(2, orientation)
    c.set_slice(2, 4)
    frame = c.viewport_frame(2)
    expected = np.empty(frame.pixels.shape)
    for row, col in np.ndindex(expected.shape):
        x, y, z = frame.geometry.patient_point(row, col)
        expected[row, col] = .5*z + .05*y + .005*x
    np.testing.assert_allclose(frame.overlay_pixels, expected, atol=2e-6)
    assert frame.pet_units == 'Bq/mL' and frame.modality == 'FUSION'
    assert not frame.overlay_pixels.flags.writeable
    assert c.viewport_frame(2).overlay_pixels is frame.overlay_pixels
    np.testing.assert_array_equal(c.imaging.loaded_dataset(ids[1]).volume, source)
    assert len(c.series_catalog()) == 3
    assert 'Virtual fusion' in c.series_details_report(recipe.dataset_id)


def test_draft_cancel_and_unconfirmed_commit_leave_main_state_and_relationships_untouched(fusion_pair):
    c, ids, w = fusion_pair
    before = c.navigation.snapshot()
    w.adjust_alignment((2, 0, 0), (10, 0, 0))
    w.step(0, 1)
    w.set_display(30, 300, PetDisplay(0, 3), FusionDisplay(.7, True, .2))
    w.preview(0)
    with pytest.raises(ValueError, match='confirm'):
        w.commit(description='No', confirmed=False)
    assert c.navigation.snapshot() == before
    assert c.imaging.coordinate_link(*ids) is None
    assert len(c.series_catalog()) == 2


def test_shared_alignment_invalidates_all_fusion_samples_without_moving_cells(fusion_pair):
    c, ids, w = fusion_pair
    first = commit(c, w)
    second_workspace = FusionWorkspace(c.imaging)
    second_workspace.select_sources(*ids)
    second = commit(c, second_workspace, 3)
    c.set_slice(2, 4)
    c.set_slice(3, 4)
    old = c.viewport_frame(2).overlay_pixels.copy()
    before = c.navigation.snapshot()
    edit = FusionWorkspace(c.imaging)
    edit.select_sources(*ids)
    edit.adjust_alignment((0, 0, 2), (0, 0, 0))
    edit.commit(description='ignored', confirmed=True, existing_id=first.dataset_id)
    assert c.navigation.snapshot() == before
    np.testing.assert_allclose(c.viewport_frame(2).overlay_pixels, old - 1, atol=1e-6)
    np.testing.assert_array_equal(c.viewport_frame(2).overlay_pixels, c.viewport_frame(3).overlay_pixels)
    assert c.imaging.coordinate_transform(ids[1], first.dataset_id) == c.imaging.coordinate_transform(ids[1], second.dataset_id)
    assert c.imaging.spatial_pair_basis(*ids) == CoordinateBasis.MANUAL_ALIGNMENT
    with pytest.raises(ValueError, match='fused series'):
        c.imaging.set_coordinate_link(*ids, False)


@pytest.mark.parametrize('visible', ((0,), (0, 1), (0, 1, 2), (0, 1, 2, 3)))
def test_cell_display_independence_and_hidden_state_across_layouts(fusion_pair, visible):
    c, ids, w = fusion_pair
    recipe = commit(c, w, 0)
    c.assign_series_to_cell(recipe.dataset_id, cell_id=1)
    c.set_fusion_display(0, FusionDisplay(.8, True, .25, False))
    c.apply_ct_window_preset(0, 'Lung')
    c.set_pet_display_range(0, .1, 3)
    c.set_slab(0, SlabSettings('MIP', 4))
    before = c.navigation.state(0).snapshot()
    peer = c.navigation.state(1).snapshot()
    c.set_visible_cells(visible)
    c.set_visible_cells((0, 1, 2, 3))
    assert c.navigation.state(0).snapshot() == before
    assert c.navigation.state(1).snapshot() == peer
    assert c.navigation.fusion_display(1) == FusionDisplay()
    context = c.navigation.context(0)
    nav = NavigationService(1)
    nav.assign_series(0, 0, context=context)
    assert nav.fusion_display(0) == FusionDisplay(.8, True, .25, False)
    c.assign_series_to_cell(ids[0], cell_id=0)
    assert c.navigation.fusion_display(0) == FusionDisplay()


@pytest.mark.parametrize('source', (0, 1, 2))
@pytest.mark.parametrize('orientation', ('axial', 'coronal', 'sagittal'))
def test_rotated_crosshair_and_locators_map_both_directions(fusion_pair, source, orientation):
    c, ids, w = fusion_pair
    w.adjust_alignment((0, 0, 0), (0, 0, 90))
    recipe = commit(c, w)
    dataset_ids = (*ids, recipe.dataset_id)
    c.set_scroll_sync_enabled(False)
    for cell, plane in enumerate(('axial', 'coronal', 'sagittal')):
        c.set_orientation(cell, plane)
    c.set_orientation(source, orientation)
    # CT-space point (6,2,4), inverse PET-space point (2,2,4).
    point = (2, 2, 4) if source == 1 else (6, 2, 4)
    index = c.imaging.nearest_slice(dataset_ids[source], orientation, point)
    c.set_slice(source, index)
    plane = c.imaging.plane(dataset_ids[source], orientation, index)
    row, col, _ = plane.geometry.pixel_coordinates(point)
    assert c.select_crosshair(source, row, col)
    for target in range(3):
        frame = c.viewport_frame(target)
        overlay = c.viewport_overlay(target)
        target_point = c.imaging.coordinate_transform(dataset_ids[source], dataset_ids[target]).point(point)
        row, col, _ = frame.geometry.pixel_coordinates(target_point)
        assert overlay.crosshair == pytest.approx((row, col))
        if overlay.locator:
            mapping = c.imaging.coordinate_transform(dataset_ids[target], dataset_ids[source])
            for pixel in (overlay.locator.start, overlay.locator.end):
                p = mapping.point(frame.geometry.patient_point(*pixel))
                assert plane.geometry.pixel_coordinates(p)[2] == pytest.approx(0, abs=1e-7)


@pytest.mark.parametrize('source', (0, 1, 2))
def test_scroll_sync_maps_transformed_centre_even_when_manual_rotation_tilts_planes(fusion_pair, source):
    c, ids, w = fusion_pair
    w.adjust_alignment((0, 0, 0), (0, 25, 0))
    recipe = commit(c, w)
    dataset_ids = (*ids, recipe.dataset_id)
    c.set_scroll_sync_member(2, True)
    c.set_scroll_sync_enabled(True)
    c.set_slice(source, 3)
    source_frame = c.viewport_frame(source)
    point = source_frame.geometry.patient_point(*((np.asarray(source_frame.pixels.shape) - 1) / 2))
    for target in range(3):
        expected = c.imaging.linked_nearest_slice(dataset_ids[source], dataset_ids[target], 'axial', point)
        assert c.navigation.state(target).slice_index == expected


@pytest.mark.parametrize('mode', ('MIP', 'MinIP', 'Average'))
def test_fusion_slab_projects_each_layer_and_keeps_centre_geometry(fusion_pair, mode):
    c, ids, w = fusion_pair
    recipe = commit(c, w)
    c.set_scroll_sync_member(2, True)
    c.set_scroll_sync_enabled(True)
    c.set_slab(2, SlabSettings(mode, 4))
    c.set_slice(2, 4)
    frame = c.viewport_frame(2)
    assert frame.slab.sample_count == 5
    assert frame.geometry == c.imaging.plane(recipe.dataset_id, 'axial', 4).geometry
    base = c.imaging.loaded_dataset(ids[0])
    pet = c.imaging.loaded_dataset(ids[1])
    sampled = [sample_plane(pet.volume, pet.mpr_geometry, c.imaging.plane(ids[0], 'axial', i).geometry, (9, 9), RigidTransform()) for i in range(2, 7)]
    reduction = {'MIP': np.nanmax, 'MinIP': np.nanmin, 'Average': np.nanmean}[mode]
    np.testing.assert_allclose(frame.overlay_pixels, reduction(sampled, axis=0), atol=1e-6)
    np.testing.assert_allclose(frame.pixels, reduction(base.volume[2:7], axis=0))
    assert c.navigation.state(0).slice_index == 4 and c.navigation.state(1).slice_index == 2
    assert c.navigation.slab_settings(0).mode == SlabMode.OFF


def test_sampling_nan_and_render_curtain_endpoints(fusion_pair):
    c, ids, w = fusion_pair
    w.adjust_alignment((3, 0, 0), (0, 0, 0))
    recipe = commit(c, w)
    f = c.viewport_frame(2)
    assert np.isnan(f.overlay_pixels[:, :3]).all()
    gray = render_grayscale_slice(f.pixels, window_center=f.window_center, window_width=f.window_width)
    base_rgb = np.repeat(gray[..., None], 3, axis=-1)
    args = dict(center=f.window_center, width=f.window_width, pet=f.pet_display)
    hidden = render_fusion(f.pixels, f.overlay_pixels, **args, display=FusionDisplay(.5, True, 0))
    np.testing.assert_array_equal(hidden, base_rgb)
    full = render_fusion(f.pixels, f.overlay_pixels, **args, display=FusionDisplay(.5, True, 1))
    np.testing.assert_array_equal(full[:, :3], base_rgb[:, :3])
    half = render_fusion(f.pixels, f.overlay_pixels, **args, display=FusionDisplay(.5, True, .5))
    np.testing.assert_array_equal(half[:, 4:], base_rgb[:, 4:])
    np.testing.assert_array_equal(half[:, :4], full[:, :4])
    np.testing.assert_array_equal(render_fusion(f.pixels, f.overlay_pixels, **args, display=FusionDisplay(1, False, .5, False)), base_rgb)


@pytest.mark.parametrize('change', ('catalog', 'alignment'))
def test_stale_workspace_rejected_before_mutation(fusion_pair, tmp_path, change):
    c, ids, w = fusion_pair
    if change == 'catalog':
        c.open_dicom_folder(tmp_path)
    else:
        other = FusionWorkspace(c.imaging)
        other.select_sources(*ids)
        commit(c, other)
    before = c.navigation.snapshot(), c.imaging.series(), c.imaging.coordinate_link(*ids)
    with pytest.raises(ValueError, match='changed'):
        w.commit(description='Stale', confirmed=True)
    assert before == (c.navigation.snapshot(), c.imaging.series(), c.imaging.coordinate_link(*ids))


def test_rigid_transform_inverse_composition_validation():
    transform = RigidTransform.from_controls((2, -3, 4), (17, 28, -31), (3, 7, -2))
    points = np.arange(18).reshape(6, 3) - 5
    np.testing.assert_allclose(transform.inverse().points(transform.points(points)), points, atol=1e-12)
    assert transform.then(transform.inverse()).is_identity
    with pytest.raises(ValueError):
        RigidTransform((2, 0, 0, 0, 1, 0, 0, 0, 1))
    with pytest.raises(ValueError):
        FusionDisplay(opacity=float('nan'))


def test_same_frame_manual_override_and_reset_do_not_rewrite_geometry(tmp_path):
    ids = write_sync_pair(tmp_path)
    c = controller_for_pair(tmp_path, ids)
    frames = tuple(c.imaging.loaded_dataset(i).frame_geometries for i in ids)
    w = FusionWorkspace(c.imaging)
    w.select_sources(*ids)
    w.adjust_alignment((0, 0, 2), (0, 0, 0))
    recipe = commit(c, w)
    assert c.imaging.spatial_pair_basis(*ids) == CoordinateBasis.MANUAL_ALIGNMENT
    assert c.imaging.coordinate_link_status(*ids).description.startswith('User-defined rigid')
    edit = FusionWorkspace(c.imaging)
    edit.select_sources(*ids)
    edit.reset_alignment()
    edit.commit(description='', confirmed=True, existing_id=recipe.dataset_id)
    assert c.imaging.coordinate_link(*ids) is None
    assert c.imaging.spatial_pair_basis(*ids) == CoordinateBasis.SHARED_FRAME
    assert frames == tuple(c.imaging.loaded_dataset(i).frame_geometries for i in ids)


def test_exact_sampling_does_not_mix_zero_weight_nan_neighbour():
    from piriview.imaging.geometry import VolumeGeometry, PlaneGeometry
    volume = np.array([[[7., np.nan]], [[np.nan, np.nan]]], dtype=np.float32)
    geometry = VolumeGeometry((0, 0, 0), (0, 0, 1), (0, 1, 0), (1, 0, 0))
    plane = PlaneGeometry((0, 0, 0), (0, 1, 0), (1, 0, 0))
    sampled = sample_plane(volume, geometry, plane, (1, 2), RigidTransform())
    assert sampled[0, 0] == 7 and np.isnan(sampled[0, 1])


def test_pet_minimum_is_transparent_and_opacity_follows_activity():
    base = np.full((1, 3), 100., dtype=np.float32)
    overlay = np.array([[0., 5., 10.]])
    result = render_fusion(base, overlay, center=100, width=200,
        pet=PetDisplay(0, 10, 'Grayscale'), display=FusionDisplay(1))
    assert tuple(result[0, 0]) == (127, 127, 127)
    assert tuple(result[0, 1]) == (127, 127, 127)
    assert tuple(result[0, 2]) == (255, 255, 255)


def test_identity_link_change_invalidates_open_draft(fusion_pair):
    c, ids, w = fusion_pair
    c.imaging.set_coordinate_link(*ids, True)
    with pytest.raises(ValueError, match='changed'):
        w.commit(description='stale', confirmed=True)
