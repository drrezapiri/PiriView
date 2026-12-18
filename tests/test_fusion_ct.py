"""CT fusion uses reviewed physical mappings with scoped Fusion scrolling and exact committed point-tool relationships."""

import numpy as np
import pytest
from pydicom.uid import generate_uid

from piriview.core.slab import SlabSettings
from piriview.app.oblique import ObliqueWorkspace
from piriview.core.display import PetDisplay
from piriview.fusion.workspace import FusionWorkspace
from piriview.imaging.service import ImagingService
from piriview.imaging.synchronization import SliceMatchReason
from piriview.imaging.transforms import RigidTransform
from piriview.rendering.fusion import render_fusion
from sync_fixtures import write_sync_pair
from test_pet_ct_sync_integration import controller_for_pair
from test_project import reload_into, save


@pytest.fixture(params=[False, True], ids=['shared-frame', 'different-frames'])
def ct_pair(tmp_path, request):
    options = {'modality': 'CT'}
    if request.param:
        options['frame_uid'] = generate_uid()
    ids = write_sync_pair(tmp_path, pet_options=options)
    c = controller_for_pair(tmp_path, ids, cells=4)
    w = FusionWorkspace(c.imaging)
    w.select_sources(*ids)
    return c, ids, w


def snapshot(c, ids):
    return (c.imaging.series(), c.imaging.coordinate_link(*ids),
            c.imaging.catalog_revision, c.imaging.alignment_revision,
            c.navigation.snapshot())


@pytest.mark.parametrize('translation,angles', [
    ((0, 0, 0), (0, 0, 0)),
    ((1, -.5, 1), (0, 0, 0)),
    ((0, 0, 0), (13, -9, 21)),
])
def test_ct_fusion_preview_render_reopen_and_saved_mapping(ct_pair, tmp_path, translation, angles):
    c, ids, w = ct_pair
    originals = tuple(c.imaging.loaded_dataset(i) for i in ids)
    pixels = tuple(d.volume.copy() for d in originals)
    geometry = tuple((d.mpr_geometry, d.frame_geometries) for d in originals)
    before = snapshot(c, ids)
    w.adjust_alignment(translation, angles)
    with pytest.raises(ValueError, match='confirm'):
        w.commit(description='Unconfirmed', confirmed=False)
    assert snapshot(c, ids) == before
    if geometry[0][0].frame_of_reference_uid != geometry[1][0].frame_of_reference_uid:
        assert c.imaging.coordinate_transform(ids[1], ids[0]) is None
    mapping = w.mapping
    previews = [w.preview(i) for i in range(3)]
    recipe = w.commit(description='CT + CT', confirmed=True)
    assert c.imaging.coordinate_transform(ids[1], ids[0]) == mapping
    assert c.imaging.loaded_dataset(recipe.dataset_id) is None
    c.assign_series_to_cell(recipe.dataset_id, cell_id=2)
    c.select_cell(2)
    for orientation, preview in zip(('axial', 'coronal', 'sagittal'), previews):
        c.set_orientation(2, orientation)
        c.set_slice(2, preview.plane.slice_index)
        frame = c.viewport_frame(2)
        np.testing.assert_allclose(frame.overlay_pixels, preview.overlay, equal_nan=True)
        # Independent physical oracle: CT overlay values on its 2-mm lattice
        # are 100*z + 10*y + x - 1000. Invert the saved rigid matrix explicitly.
        rotation = np.asarray(mapping.rotation).reshape(3, 3)
        for row, col in np.ndindex(frame.overlay_pixels.shape):
            world = np.asarray(frame.geometry.patient_point(row, col))
            x, y, z = np.linalg.solve(rotation, world - mapping.translation)
            expected = 100*z + 10*y + x - 1000 if min(x, y, z) >= -1e-8 and max(x, y, z) <= 8+1e-8 else np.nan
            assert frame.overlay_pixels[row, col] == pytest.approx(expected, abs=2e-4, nan_ok=True)
        args = dict(center=frame.window_center, width=frame.window_width,
                    pet=frame.pet_display, display=frame.fusion_display)
        np.testing.assert_array_equal(render_fusion(frame.pixels, frame.overlay_pixels, **args),
                                      render_fusion(preview.plane.pixels, preview.overlay, **args))
    for d, values, geometries in zip(originals, pixels, geometry):
        np.testing.assert_array_equal(d.volume, values)
        assert (d.mpr_geometry, d.frame_geometries) == geometries
    # Exercise real project serialization, not just the workspace's in-memory draft.
    path = tmp_path / 'ct-fusion.piriview'
    save(c, path)
    reload_into(c, path)
    assert c.imaging.coordinate_transform(ids[1], ids[0]) == mapping
    edit = FusionWorkspace(c.imaging)
    edit.select_sources(*ids, c.imaging.fusion_descriptor(recipe.dataset_id))
    assert edit.mapping == mapping
    edit.adjust_alignment((0, 0, .5), (0, 0, 0))
    expected = edit.preview(0).overlay
    catalog_revision = c.imaging.catalog_revision
    edit.commit(description='ignored', confirmed=True, existing_id=recipe.dataset_id)
    assert c.imaging.catalog_revision == catalog_revision
    np.testing.assert_allclose(c.imaging.fusion_overlay(recipe.dataset_id, 'axial', 4, SlabSettings()), expected, equal_nan=True)
    # Restoration retains exact Fusion scroll and LUNG-03 point/plane permission.
    ImagingService.from_workspace(c.imaging.workspace_snapshot())
    assert c.imaging.spatial_pair_basis(*ids) is not None
    point = (4, 4, 4)
    mapped = c.imaging.coordinate_transform(*ids).point(point)
    index = c.imaging.nearest_slice(ids[1], 'axial', mapped)
    assert c.imaging.linked_nearest_slice(*ids, 'axial', point) == index
    assert index is not None
    row, col, _ = c.imaging.plane(ids[1], 'axial', index).geometry.pixel_coordinates(mapped)
    assert c.imaging.linked_crosshair_pixel(*ids, 'axial', index, point) == pytest.approx((row, col))
    assert c.imaging.linked_locator_line(ids[0], 'axial', 4, ids[1], 'coronal', 2) is not None
    assert c.imaging.cross_series_slice_match(ids[0], 'axial', 4, ids[1], 'axial').reason == (
        SliceMatchReason.NONPARALLEL if any(angles[:2]) else SliceMatchReason.MATCHED)
    with pytest.raises(ValueError, match='PET/CT|Fusion window'):
        c.imaging.set_coordinate_link(*ids, True)


@pytest.mark.parametrize('failure', ['invalid-display', 'catalog-veto'])
def test_failed_ct_creation_keeps_state_revisions_and_draft_retryable(ct_pair, monkeypatch, failure):
    c, ids, w = ct_pair
    # Failure must preserve an existing alignment too.
    c.imaging.set_pair_alignment(*ids, RigidTransform(translation=(0, 0, .5)),
        catalog_revision=c.imaging.catalog_revision, alignment_revision=c.imaging.alignment_revision)
    w.select_sources(*ids)
    w.adjust_alignment((1, 0, 0), (0, 0, 12))
    before = snapshot(c, ids)
    preview = w.preview(0).overlay
    if failure == 'invalid-display':
        monkeypatch.setattr(w.navigation.state(0), 'window_width', -1)
    else:
        def veto():
            # Even catalog observers must never see a half-published alignment.
            assert snapshot(c, ids) == before
            raise ValueError('test veto')
        c.imaging.add_catalog_barrier(veto)
    with pytest.raises(ValueError, match='positive width|test veto'):
        w.commit(description='Fails', confirmed=True)
    assert snapshot(c, ids) == before
    np.testing.assert_array_equal(w.preview(0).overlay, preview)
    if failure == 'invalid-display':
        monkeypatch.undo()
    else:
        c.imaging.remove_catalog_barrier(veto)
    assert w.commit(description='Retry succeeds', confirmed=True) is not None


def test_external_alignment_change_during_catalog_preparation_is_not_rolled_back(ct_pair):
    c, ids, w = ct_pair
    changed = RigidTransform(translation=(0, 0, 2))
    def change_alignment():
        c.imaging.set_pair_alignment(*ids, changed,
            catalog_revision=c.imaging.catalog_revision, alignment_revision=c.imaging.alignment_revision)
    c.imaging.add_catalog_barrier(change_alignment)
    catalog_revision = c.imaging.catalog_revision
    with pytest.raises(ValueError, match='changed'):
        w.commit(description='Stale', confirmed=True)
    assert c.imaging.catalog_revision == catalog_revision
    assert len(c.imaging.series()) == 2
    assert c.imaging.coordinate_transform(ids[1], ids[0]) == changed
    with pytest.raises(ValueError, match='changed'):
        w.preview(0)


def test_confirmed_ct_fusion_does_not_enable_linked_rotation(ct_pair):
    c, ids, w = ct_pair
    w.commit(description='Reviewed CT pair', confirmed=True)
    c.set_scroll_sync_enabled(True)
    c.set_scroll_sync_member(0, True)
    c.set_scroll_sync_member(1, True)
    c.set_visible_cells((0, 1))
    oblique = ObliqueWorkspace(c, 0)
    oblique.set_angles((0, 15, 0))
    before = c.navigation.workspace_snapshot()
    with pytest.raises(ValueError, match='no valid coordinate relationship'):
        oblique.commit(0, 0, rotate_linked=True)
    assert c.navigation.workspace_snapshot() == before


def test_noop_alignment_edit_keeps_other_open_drafts_valid(ct_pair):
    c, ids, w = ct_pair
    recipe = w.commit(description='CT pair', confirmed=True)
    edit = FusionWorkspace(c.imaging)
    edit.select_sources(*ids)
    other = FusionWorkspace(c.imaging)
    other.select_sources(*ids)
    before = snapshot(c, ids)
    edit.commit(description='Ignored', confirmed=True, existing_id=recipe.dataset_id)
    assert snapshot(c, ids) == before
    other.preview(0)


def test_different_ct_frames_cannot_be_inferred_by_direct_creation(tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={'modality': 'CT', 'frame_uid': generate_uid()})
    c = controller_for_pair(tmp_path, ids)
    before = snapshot(c, ids)
    with pytest.raises(ValueError, match='Confirm or adjust'):
        c.imaging.add_fusion(*ids, description='Not reviewed', window_center=40,
                            window_width=400, pet_display=PetDisplay(0, 1000))
    assert snapshot(c, ids) == before


@pytest.mark.parametrize('options', [{'frame_uid': ''}, {'shape': (1, 5, 5)}])
def test_ct_fusion_still_requires_valid_physical_geometry(tmp_path, options):
    ids = write_sync_pair(tmp_path, pet_options={'modality': 'CT', **options})
    c = controller_for_pair(tmp_path, ids)
    w = FusionWorkspace(c.imaging)
    before = snapshot(c, ids)
    with pytest.raises(ValueError, match='regular geometry and nonempty frame IDs'):
        w.select_sources(*ids)
    assert snapshot(c, ids) == before


def test_existing_pet_identity_link_is_not_republished_by_creation(tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={'frame_uid': generate_uid()})
    c = controller_for_pair(tmp_path, ids)
    c.imaging.set_coordinate_link(*ids, True)
    link, revision = c.imaging.coordinate_link(*ids), c.imaging.alignment_revision
    w = FusionWorkspace(c.imaging)
    w.select_sources(*ids)
    w.commit(description='PET + CT', confirmed=True)
    assert c.imaging.coordinate_link(*ids) is link
    assert c.imaging.alignment_revision == revision
