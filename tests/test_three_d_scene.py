"""Loaded 3D scene contract, geometry, package and project recall."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import numpy as np

from piriview.app.importing import ImportChoice, ImportRole
from piriview.project import ProjectSerializer
from piriview.three_d.geometry import scene_affine
from piriview.three_d.models import SceneState
from piriview.three_d.package import read_scene, write_scene
from test_project import reload_into, rich_workspace, rewrite_archive, save
from test_file_import import controller, write_nifti


def test_reviewed_image_and_segmentation_share_anchor_without_mutating_owners(rich_workspace):
    c, ids, _, _ = rich_workspace
    mask = c.segmentation.maps()[0]
    before_mask = mask.values.copy(); before_ct = c.imaging.loaded_dataset(ids[0]).volume.copy()
    state = SceneState(mask.segmentation_id, (12,), 'image', ids[0], 'coronal', 3, True)
    c.configure_three_d(state)
    scene = c.three_d_scene()
    assert scene.state == state and scene.image_dataset_id == ids[0]
    mapping = c.imaging.image_coordinate_mapping(ids[0], mask.target_dataset_id)
    np.testing.assert_allclose(scene.image_affine,
        scene_affine(c.imaging.loaded_dataset(ids[0]).mpr_geometry, mapping.transform))
    np.testing.assert_array_equal(scene.mask_values, before_mask)
    np.testing.assert_array_equal(c.imaging.loaded_dataset(ids[0]).volume, before_ct)


def test_generic_nifti_reference_is_an_image_plane_and_survives_project_reload(tmp_path):
    c = controller()
    image_path = write_nifti(tmp_path / 'reference.nii', np.arange(60, dtype=np.int16).reshape(3, 4, 5))
    labels = np.zeros((3, 4, 5), dtype=np.uint8); labels[1:, 1:, 1:] = 7
    mask_path = write_nifti(tmp_path / 'labels.nii', labels)
    scan = c.scan_import([image_path, mask_path])
    image = next(x for x in scan.candidates if x.name == 'reference.nii')
    mask_candidate = next(x for x in scan.candidates if x.name == 'labels.nii')
    choices = (ImportChoice(image.key, ImportRole.IMAGE),
               ImportChoice(mask_candidate.key, ImportRole.SEGMENTATION, image.key, True))
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=True))
    mask = c.segmentation.maps()[0]
    assert c.imaging.series_by_id(image.key).modality == 'IMAGE'
    assert c.three_d.image_sources(mask, c.imaging) == ((image.key, 'reference.nii'),)
    expected_values = c.imaging.load_series(image.key).volume.copy()
    state = SceneState(mask.segmentation_id, (7,), 'image', image.key, 'coronal', 2, True)
    c.configure_three_d(state)
    path = tmp_path / 'nifti-scene.piriview'; document, resolver = save(c, path)
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state
    scene = restored.three_d_scene()
    assert scene.image_dataset_id == image.key
    np.testing.assert_array_equal(scene.image_values, expected_values)


def test_temporary_scene_roundtrip_is_strict_and_read_only(rich_workspace, tmp_path):
    c, ids, _, _ = rich_workspace
    mask = c.segmentation.maps()[0]
    c.configure_three_d(SceneState(mask.segmentation_id, (7, 12), 'image', ids[0], 'sagittal', 4, False))
    expected = c.three_d_scene(); write_scene(tmp_path, expected); actual = read_scene(tmp_path)
    assert actual.state == expected.state and actual.labels == expected.labels
    assert actual.image_dataset_id == ids[0] and actual.image_name == expected.image_name
    np.testing.assert_array_equal(actual.mask_values, expected.mask_values)
    np.testing.assert_allclose(actual.image_affine, expected.image_affine)
    assert not actual.mask_values.flags.writeable and not actual.image_values.flags.writeable


def test_3d_state_roundtrips_and_version10_defaults_safely(rich_workspace, tmp_path):
    c, ids, _, ui = rich_workspace; mask = c.segmentation.maps()[0]
    state = SceneState(mask.segmentation_id, (12,), 'image', ids[0], 'sagittal', 3, False)
    c.configure_three_d(state)
    path = tmp_path / 'scene.piriview'; document, resolver = save(c, path, ui)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION and document.three_d_scene == state
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state

    def legacy(manifest):
        for mask in manifest["masks"]:
            for label in mask["labels"]: label.pop("key_contours")
        manifest['project_format_version'] = 10
        manifest.pop('three_d_scene')
    rewrite_archive(path, legacy)
    migrated = ProjectSerializer.load(path)
    assert migrated.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert migrated.three_d_scene == replace(SceneState(), clip_enabled=False, cap_mode='full')


def test_cutaway_project_roundtrip_and_version11_preserves_uncut_view(rich_workspace, tmp_path):
    from piriview.project.migrations import LEGACY_SCENE_KEYS
    c, ids, _, ui = rich_workspace; mask = c.segmentation.maps()[0]
    state = SceneState(mask.segmentation_id, (7, 12), 'image', ids[0], 'coronal', 3,
        keep_positive=False, window_center=-600., window_width=1500.,
        surface_opacity=.6, label_opacities=((12, .25),))
    c.configure_three_d(state)
    path = tmp_path / 'cutaway.piriview'; document, resolver = save(c, path, ui)
    restored = controller(); reload_into(restored, path, document, resolver)
    assert restored.three_d.state == state
    expected = c.three_d_scene(); write_scene(tmp_path / 'package', expected)
    assert read_scene(tmp_path / 'package').state == state
    def legacy(manifest):
        for mask in manifest["masks"]:
            for label in mask["labels"]: label.pop("key_contours")
        manifest['project_format_version'] = 11
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items() if k in LEGACY_SCENE_KEYS}
    rewrite_archive(path, legacy)
    document = ProjectSerializer.load(path)
    assert not document.three_d_scene.clip_enabled and document.three_d_scene.cap_mode == 'full'
    reload_into(restored, path, document, resolver)
    assert restored.three_d.state == document.three_d_scene


def test_version12_scene_migrates_with_volume_rendering_off(rich_workspace, tmp_path):
    from piriview.project.migrations import VERSION_12_SCENE_KEYS
    c, ids, _, ui = rich_workspace; mask = c.segmentation.maps()[0]
    state = SceneState(mask.segmentation_id, (7,), 'image', ids[0], 'axial', 2,
                       volume_visible=True, volume_preset='bone', volume_opacity=.7,
                       volume_quality='high')
    c.configure_three_d(state)
    path = tmp_path / 'version-12-scene.piriview'; save(c, path, ui)
    def legacy(manifest):
        for mask in manifest["masks"]:
            for label in mask["labels"]: label.pop("key_contours")
        manifest['project_format_version'] = 12
        manifest['three_d_scene'] = {k: v for k, v in manifest['three_d_scene'].items()
                                     if k in VERSION_12_SCENE_KEYS}
    rewrite_archive(path, legacy)
    migrated = ProjectSerializer.load(path)
    assert migrated.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert not migrated.three_d_scene.volume_visible
    assert migrated.three_d_scene.volume_preset == 'soft_tissue'
    assert migrated.three_d_scene.volume_opacity == .35
    assert migrated.three_d_scene.volume_quality == 'balanced'


def test_child_scene_state_rejects_unknown_or_unreviewed_sources(rich_workspace):
    c, ids, _, _ = rich_workspace; mask = c.segmentation.maps()[0]
    for state in (SceneState(mask.segmentation_id, (999,), 'segmentation', None, 'axial', 0, True),
                  SceneState(mask.segmentation_id, (), 'image', ids[1], 'axial', 0, True)):
        try:
            c.configure_three_d(state)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid 3D state was accepted')


def test_volume_rendering_requires_a_reviewed_scalar_source(tmp_path):
    c = controller()
    values = np.zeros((3, 4, 5), dtype=np.uint8); values[:, 1:3, 1:4] = 7
    path = write_nifti(tmp_path / 'independent-labels.nii', values)
    scan = c.scan_import([path])
    choice = ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, reviewed=True)
    c.commit_import(c.prepare_import(scan, (choice,), replace_workspace=True))
    mask = c.segmentation.maps()[0]
    with np.testing.assert_raises_regex(ValueError, 'reviewed scalar-image'):
        c.configure_three_d(SceneState(mask.segmentation_id, (7,), volume_visible=True))
