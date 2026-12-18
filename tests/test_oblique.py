"""Analytic geometry and module-boundary regressions for editable oblique planes."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from copy import deepcopy
from dataclasses import asdict, replace
import numpy as np
import pytest

from piriview.app.oblique import ObliqueWorkspace
from piriview.core.oblique import ObliqueStack
from piriview.core.slab import SlabSettings, SlabMode
from piriview.imaging.oblique import build_stack, plane_geometry, project, nearest_index
from piriview.imaging.transforms import RigidTransform
from piriview.navigation.service import NavigationService
from piriview.project.migrations import migrate_project_dict
from sync_fixtures import write_sync_pair
from test_mpr import source_dataset
from test_pet_ct_sync_integration import controller_for_pair
from test_project import rich_workspace, save, reload_into
from test_file_import import controller


@pytest.fixture
def pair(tmp_path):
    ids = write_sync_pair(tmp_path, enhanced_pet=True)
    c = controller_for_pair(tmp_path, ids, cells=4)
    c.assign_series_to_cell(ids[0], cell_id=2)
    c.set_slice(0, 4)
    c.select_cell(0)
    return c, ids


def test_arbitrary_plane_linear_field_and_no_source_mutation():
    data = source_dataset()
    original = data.volume.copy()
    rotation = np.asarray(RigidTransform.from_controls((0,0,0), (23, -17, 11), (0,0,0)).rotation).reshape(3,3)
    centre = data.mpr_geometry.patient_point(1, 1.5, 2)
    stack = build_stack(data, centre, rotation[:,0], rotation[:,1], step_mm=.5)
    index = nearest_index(data, stack, centre)
    plane = project(data, stack, index).plane
    assert np.isnan(plane.pixels).any()
    assert np.isfinite(plane.pixels).sum() > 5
    for row, col in np.argwhere(np.isfinite(plane.pixels)):
        z,y,x = data.mpr_geometry.voxel_coordinates(plane.geometry.patient_point(row,col))
        assert plane.pixels[row,col] == pytest.approx(100*z+10*y+x, abs=2e-5)
    assert not plane.pixels.flags.writeable
    np.testing.assert_array_equal(data.volume, original)
    assert nearest_index(data, stack, (999,999,999)) is None


@pytest.mark.parametrize('mode', [SlabMode.MIP, SlabMode.MINIP, SlabMode.AVERAGE])
def test_oblique_slab_samples_normal_not_scroll_step(mode):
    data = source_dataset()
    centre = data.mpr_geometry.patient_point(1, 1.5, 2)
    stack = build_stack(data, centre, (1,0,0), (0,1,0), step_mm=2)
    index = nearest_index(data, stack, centre)
    result = project(data, stack, index, SlabSettings(mode, 2))
    ordinary = project(data, stack, index).plane
    assert result.extent.sample_count == 5  # .5 mm native minimum, independent of 2 mm scroll
    assert result.extent.sample_span_mm == 2
    delta = 25 if mode == SlabMode.MIP else -25 if mode == SlabMode.MINIP else 0
    np.testing.assert_allclose(result.plane.pixels, ordinary.pixels+delta, atol=2e-5, equal_nan=True)
    assert result.plane.geometry == ordinary.geometry


def test_draft_cancel_pivot_rotation_reset_and_atomic_apply(pair):
    c, ids = pair
    snapshot = c.navigation.workspace_snapshot()
    w = ObliqueWorkspace(c, 0)
    w.set_angles((17, -11, 25))
    np.testing.assert_allclose(w.angles(), (17, -11, 25), atol=1e-6)
    frame = w.frame(0)
    w.pick(0, (frame.pixels.shape[0]-1)/2, (frame.pixels.shape[1]-1)/2)
    for i in range(3):
        state = w.navigation.state(i)
        assert plane_geometry(state.oblique,state.slice_index).pixel_coordinates(w.pivot)[2] < 1e-7
        assert len(w.lines(i)) == 2
    normals = np.array([w.navigation.state(i).oblique.normal for i in range(3)])
    np.testing.assert_allclose(normals@normals.T, np.eye(3), atol=1e-7)
    pivot = w.pivot
    screen = w.frame(0).geometry
    point = w.point_pixel(0)
    w.drag_angle(0, (point[0],point[1]+2), (point[0]+2,point[1]))
    assert w.frame(0).geometry == screen
    assert w.pivot == pivot
    assert c.navigation.workspace_snapshot() == snapshot
    w.set_angles((0,0,0))
    assert w.angles() == pytest.approx((0,0,0), abs=1e-7)
    c.apply_ct_window_preset(2, 'Lung')  # stale destination invalidates the complete transaction
    before = c.navigation.workspace_snapshot()
    with pytest.raises(ValueError, match='changed'):
        w.commit(0,2)
    assert c.navigation.workspace_snapshot() == before
    w = ObliqueWorkspace(c,0)
    w.set_angles((12,22,4))
    assert w.commit(1,2) == (2,)
    assert c.navigation.state(2).orientation == 'oblique'
    assert c.window_level_for_cell(2) == (-600,1500)
    assert c.navigation.context(0) == before['cells'][0]['context']
    reopened = ObliqueWorkspace(c,2)
    a,b = c.viewport_frame(2),reopened.frame(1)
    np.testing.assert_allclose(a.geometry.row_step/np.linalg.norm(a.geometry.row_step), b.geometry.row_step/np.linalg.norm(b.geometry.row_step), atol=1e-7)
    assert c.navigation.state(2).oblique.base_axis == 1


def test_position_sync_independent_rotation_crosshair_and_locator(pair):
    c, ids = pair
    w = ObliqueWorkspace(c,0)
    w.set_angles((20,10,0))
    w.commit(0,0)
    c.set_scroll_sync_member(2,True)
    peer_before = c.navigation.state(1).orientation
    c.set_slice(0,c.navigation.state(0).slice_index+1)
    frame = c.viewport_frame(0)
    centre = frame.geometry.patient_point((frame.pixels.shape[0]-1)/2,(frame.pixels.shape[1]-1)/2)
    expected = c.imaging.linked_nearest_slice(ids[0],ids[1],'axial',centre)
    assert c.navigation.state(1).slice_index == expected
    assert c.navigation.state(1).orientation == peer_before
    assert c.scroll_sync_links(0)[0].target is not None
    assert c.select_crosshair(0,(frame.pixels.shape[0]-1)/2,(frame.pixels.shape[1]-1)/2)
    assert c.viewport_overlay(1).crosshair is not None
    assert c.viewport_overlay(1).locator is not None
    assert c.viewport_overlay(1).locator.orientation == "axial"
    assert 'Oblique normal' in c.series_details_report(ids[0])
    # A different oblique plane of the SAME dataset must be mapped, not index-copied.
    other = ObliqueWorkspace(c,2)
    other.set_angles((-12,0,0))
    other.commit(1,2)
    assert 2 not in c.navigation.scroll_sync_targets(0)
    c.set_slice(0,c.navigation.state(0).slice_index+1)
    target = next(link.target for link in c.scroll_sync_links(0) if link.cell_id == 2)
    assert c.navigation.state(2).slice_index == target.slice_index


def test_explicit_linked_rotation_preserves_display_and_hidden_cells(pair):
    c, ids = pair
    c.set_pet_display_range(1,.2,6)
    c.set_scroll_sync_member(2,True)
    c.set_visible_cells((0,1))
    hidden = c.navigation.context(2)
    w = ObliqueWorkspace(c,0)
    w.set_angles((14,-8,9))
    assert w.commit(0,0,rotate_linked=True) == (0,1)
    assert c.navigation.context(2) == hidden
    assert c.navigation.state(1).orientation == 'oblique'
    np.testing.assert_allclose(c.navigation.state(0).oblique.normal,c.navigation.state(1).oblique.normal)
    assert (c.navigation.state(1).pet_min,c.navigation.state(1).pet_max) == (.2,6)
    c.set_slab(0,SlabSettings(SlabMode.MIP,4))
    before = c.navigation.state(1).oblique
    c.step_slice(0,1)
    assert c.navigation.state(1).oblique == before
    assert c.viewport_frame(0).slab is not None


def test_oblique_fusion_masks_hidden_restore_and_native_return(rich_workspace,tmp_path):
    c, ids, recipe, ui = rich_workspace
    w = ObliqueWorkspace(c,2)
    w.set_angles((8,-5,12))
    w.commit(0,2)
    before = c.navigation.workspace_snapshot()
    frame = c.viewport_frame(2)
    assert frame.label_planes
    assert set(np.unique(frame.label_planes[0].values)) <= {0,7,12}
    assert frame.fusion_display is not None and frame.slab is not None
    assert np.isfinite(frame.overlay_pixels).any()
    path = tmp_path/'oblique.piriview'
    document,resolver = save(c,path,ui)
    restored = controller()
    reload_into(restored,path,document,resolver)
    assert restored.navigation.workspace_snapshot() == before
    np.testing.assert_allclose(restored.viewport_frame(2).pixels,frame.pixels,equal_nan=True)
    np.testing.assert_allclose(restored.viewport_frame(2).overlay_pixels,frame.overlay_pixels,equal_nan=True)
    restored.set_orientation(2,'axial')
    restored.set_orientation(2,'oblique')
    assert restored.navigation.state(2).slice_index == before['cells'][2]['context']['slice']
    assert restored.navigation.state(2).oblique == c.navigation.state(2).oblique


def test_v2_migration_and_invalid_saved_oblique_are_transactional(pair):
    c,ids = pair
    payload={'project_format_version':2, 'navigation':c.navigation.workspace_snapshot(), 'measurements': []}
    result=migrate_project_dict(payload)
    assert payload['project_format_version']==2 and result['project_format_version'] == CURRENT_PROJECT_FORMAT_VERSION
    assert result['navigation']==payload['navigation']
    w=ObliqueWorkspace(c,0)
    w.commit(0,0)
    snapshot=c.navigation.workspace_snapshot()
    bad=deepcopy(snapshot)
    bad['cells'][0]['context']['oblique']['column']=(1,1,0)
    with pytest.raises(ValueError,match='unit'):
        NavigationService.from_workspace(bad)
    bad=deepcopy(snapshot)
    bad['cells'][0]['context']['slice_count']+=1
    with pytest.raises(ValueError,match='bounds'):
        NavigationService.from_workspace(bad)
    assert c.navigation.workspace_snapshot()==snapshot


def test_oblique_pet_values_and_masks_use_the_same_physical_plane(rich_workspace):
    c, ids, recipe, ui = rich_workspace
    c.set_slab(2, SlabSettings())
    w=ObliqueWorkspace(c,2)
    w.set_angles((10,-8,13))
    w.commit(0,2)
    frame=c.viewport_frame(2)
    transform=c.imaging.coordinate_transform(ids[1],ids[0]).inverse()
    for row,col in np.argwhere(np.isfinite(frame.overlay_pixels)):
        x,y,z=transform.point(frame.geometry.patient_point(row,col))
        assert frame.overlay_pixels[row,col] == pytest.approx(.5*z+.05*y+.005*x, abs=3e-6)
    mask=c.segmentation.maps()[0]
    expected=np.zeros(frame.pixels.shape,dtype=mask.values.dtype)
    inverse=np.linalg.inv(mask.affine)
    for row,col in np.ndindex(expected.shape):
        xyz=(inverse@np.array([*frame.geometry.patient_point(row,col),1]))[:3]
        index=np.floor(xyz+.5).astype(int)[::-1]
        if np.all(index>=0) and np.all(index<mask.values.shape):
            expected[row,col]=mask.values[tuple(index)]
    np.testing.assert_array_equal(frame.label_planes[0].values,expected)
    assert np.count_nonzero(expected)>0
    from piriview.rendering.fusion import render_fusion
    rendered=render_fusion(frame.pixels, None, center=frame.window_center, width=frame.window_width,
                           pet=frame.pet_display, display=frame.fusion_display, invert_base=True)
    assert np.isnan(frame.pixels).any()
    assert not rendered[~np.isfinite(frame.pixels)].any()


def test_real_v2_archive_loads_without_rewriting_original(pair,tmp_path):
    import json,zipfile
    c,ids=pair
    path=tmp_path/'old.piriview'
    save(c,path)
    with zipfile.ZipFile(path) as archive:
        members={name:archive.read(name) for name in archive.namelist()}
    manifest=json.loads(members['manifest.json'])
    manifest['project_format_version']=2
    manifest.pop('segment_selection')
    manifest.pop('three_d_scene')
    for mask in manifest['masks']:
        for label in mask['labels']: label.pop('locked')
    members['manifest.json']=json.dumps(manifest).encode()
    with zipfile.ZipFile(path,'w') as archive:
        for name,value in members.items():
            archive.writestr(name,value)
    original=path.read_bytes()
    restored=controller()
    reload_into(restored,path)
    assert path.read_bytes()==original
    assert restored.navigation.workspace_snapshot()==c.navigation.workspace_snapshot()


def test_unlinked_rotation_fails_before_any_write(pair):
    c,ids=pair
    c.set_scroll_sync_member(1,False)
    w=ObliqueWorkspace(c,0)
    snapshot=c.navigation.workspace_snapshot()
    with pytest.raises(ValueError,match='Enable scrolling Sync'):
        w.commit(0,0,rotate_linked=True)
    assert c.navigation.workspace_snapshot()==snapshot


def test_reassignment_clears_oblique_and_rejects_hidden_apply(pair):
    c,ids=pair
    w=ObliqueWorkspace(c,0)
    w.commit(0,0)
    c.assign_series_to_cell(ids[1],cell_id=0)
    assert c.navigation.state(0).oblique is None
    assert 'oblique' not in c.navigation.state(0).orientation_indices
    c.set_visible_cells((0,))
    w=ObliqueWorkspace(c,0)
    snapshot=c.navigation.workspace_snapshot()
    with pytest.raises(ValueError,match='visible destination'):
        w.commit(0,2)
    assert c.navigation.workspace_snapshot()==snapshot


def test_large_tiled_plane_samples_the_analytic_field_without_seams():
    from piriview.imaging.resampling import sample_plane
    from piriview.imaging.geometry import PlaneGeometry
    data=source_dataset()
    plane=PlaneGeometry((10,20,32),(0,.01,0),(.005,0,0))
    values=sample_plane(data.volume,data.mpr_geometry,plane,(600,400),RigidTransform())
    row,col=np.indices(values.shape)
    expected=50+.05*row+.01*col
    np.testing.assert_allclose(values,expected,atol=1e-5)
    assert not values.flags.writeable


def test_invalid_batch_and_saved_physical_bounds_reject_without_mutating(pair,tmp_path):
    c,ids=pair
    w=ObliqueWorkspace(c,0)
    w.commit(0,0)
    snapshot=c.navigation.workspace_snapshot()
    valid=c.navigation.context(0)
    bad=deepcopy(valid)
    bad['oblique']['row']=(0,0,0)
    with pytest.raises(ValueError,match='unit'):
        c.navigation.apply_contexts({0:valid,2:bad})
    assert c.navigation.workspace_snapshot()==snapshot
    context=c.navigation.context(0)
    context['oblique']['first_mm']+=1000
    c.navigation.import_context(0,context)
    with pytest.raises(ValueError,match='bounds do not match'):
        save(c,tmp_path/'invalid.piriview')
    assert not (tmp_path/'invalid.piriview').exists()
