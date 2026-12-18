"""Patient-free original-grid Fusion and persisted source meaning."""
from dataclasses import replace
from pathlib import Path
import json

import nibabel as nib
import numpy as np
import pytest

from piriview.app.importing import ImportChoice, ImportRole
from piriview.core.display import PetDisplay
from piriview.core.fusion import FusionDisplay
from piriview.core.workspace import WorkspacePresentation
from piriview.fusion.workspace import FusionWorkspace
from piriview.imaging.calibration import QuantitativeCalibration
from piriview.imaging.file_loader import load_file, image_dataset
from piriview.project.exporting import export_project_files
from piriview.rendering.fusion import render_fusion
from piriview.rendering.pet import render_pet_slice
from piriview.rendering.grayscale import render_grayscale_slice
from test_file_import import controller, write_nifti, open_images
from test_project import reload_into, rich_workspace, save


def pair(folder, *, step=1, shift=0, rotation=False):
    affine = np.diag([1., 2., 3., 1.])
    affine[:3, 3] = [13, -30, 7]
    x, y, z = np.indices((7, 5, 3))
    signal = (2*x + 3*y + 4*z - 12).astype(np.int16)
    ct = write_nifti(folder/'ct.nii', signal + 200, affine)
    moving = affine.copy()
    moving[:3, 0] *= step
    moving[0, 3] += shift
    if rotation:
        moving[:3, :3] = np.array([[0,-1,0],[1,0,0],[0,0,1]]) @ moving[:3,:3]
    overlay = write_nifti(folder/'material.nii', signal[::step], moving)
    return ct, overlay


def imported(c, paths):
    scan = c.scan_import(paths)
    choices = [ImportChoice(v.key, ImportRole.IMAGE, reviewed=True,
                            confirm_ct=Path(v.descriptor.source_path) == paths[0]) for v in scan.candidates]
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=False))
    return tuple(next(v.key for v in scan.candidates if Path(v.descriptor.source_path) == p) for p in paths)


@pytest.mark.parametrize('step,shift', [(1,0), (2,0), (1,4)])
def test_physical_grids_and_restoration(tmp_path, step, shift):
    c = controller()
    paths = pair(tmp_path, step=step, shift=shift)
    original = [p.read_bytes() for p in paths]
    base_id, overlay_id = imported(c, paths)
    base, overlay = [c.imaging.loaded_dataset(key) for key in (base_id, overlay_id)]
    assert base.modality == 'CT' and base.value_semantics.unit_code == 'source_value'
    assert overlay.modality == 'IMAGE'
    assert base.mpr_geometry.frame_of_reference_uid != overlay.mpr_geometry.frame_of_reference_uid
    assert c.imaging.coordinate_transform(overlay_id, base_id) is None
    work = FusionWorkspace(c.imaging)
    work.select_sources(base_id, overlay_id)
    assert ('candidate identity' in work.alignment_hint) == (step == 1 and not shift)
    # +4 mm in RAS x = -4 mm in LPS. Move the overlay back in LPS.
    if shift:
        work.adjust_alignment((shift, 0, 0), (0, 0, 0))
    for axis in range(3):
        frame = work.preview(axis)
        np.testing.assert_allclose(frame.overlay, frame.plane.pixels - 200, rtol=0, atol=1e-5)
        assert frame.display.overlay_mode == 'scalar'
    with pytest.raises(ValueError, match='confirm'):
        work.commit(description='test', confirmed=False)
    assert c.imaging.coordinate_link(overlay_id, base_id) is None
    work.set_display(frame.center, frame.width, PetDisplay(-12, 20), FusionDisplay(overlay_mode='diverging'))
    fused = work.commit(description='Synthetic material overlay', confirmed=True)
    c.assign_series_to_cell(fused.dataset_id, cell_id=0)
    save(c, tmp_path/'fusion.piriview')
    restored = controller()
    reload_into(restored, tmp_path/'fusion.piriview')
    assert restored.imaging.coordinate_transform(overlay_id, base_id) == work.mapping
    assert restored.imaging.series_by_id(base_id).ct_modality_reviewed
    assert restored.navigation.fusion_display(0).overlay_mode == 'diverging'
    assert restored.imaging.fusion_descriptor(fused.dataset_id).pet_display == PetDisplay(-12,20)
    for dataset, key in ((base,base_id),(overlay,overlay_id)):
        np.testing.assert_array_equal(dataset.volume, restored.imaging.loaded_dataset(key).volume)
    assert original == [p.read_bytes() for p in paths]


def test_review_existing_generic_and_reimport(tmp_path):
    c = controller()
    paths = pair(tmp_path, rotation=True)
    opened = open_images(c, paths)
    ct = next(v for v in opened.descriptors if Path(v.source_path) == paths[0])
    assert ct.modality == 'IMAGE'
    c.assign_series_to_cell(ct.dataset_id, cell_id=0)
    ids = imported(c, paths)
    assert len(c.series_catalog()) == 2 and ids[0] == ct.dataset_id
    assert c.navigation.context(0)['modality'] == 'CT'
    work = FusionWorkspace(c.imaging)
    work.select_sources(*ids)
    assert 'Independent grids' in work.alignment_hint
    open_images(c, paths, replace_workspace=True)
    assert c.imaging.series_by_id(ids[0]).ct_modality_reviewed


def test_fallback_and_shear_are_never_matching_candidates(tmp_path):
    c = controller()
    paths = pair(tmp_path)
    image = nib.load(paths[1])
    pixels = np.asarray(image.dataobj).copy()
    fallback = nib.Nifti1Image(pixels, None)
    nib.save(fallback, paths[1])
    ids = imported(c, paths)
    work = FusionWorkspace(c.imaging)
    work.select_sources(*ids)
    assert 'No coded' in work.alignment_hint
    shear = np.eye(4)
    shear[0,1] = .2
    write_nifti(paths[1], pixels, shear)
    c = controller()
    ids = imported(c, paths)
    with pytest.raises(ValueError, match='regular geometry'):
        FusionWorkspace(c.imaging).select_sources(*ids)


def test_native_ct_export_uses_hash_bound_independent_hu_evidence(tmp_path):
    c = controller()
    paths = pair(tmp_path)
    ct, _ = imported(c, paths)
    c.imaging.set_quantitative_calibration(ct, QuantitativeCalibration('ct_hu','Synthetic HU reference', 'Tester'))
    root = export_project_files(c.capture_project(WorkspacePresentation()), tmp_path/'export')
    manifest = next(root.rglob('case_manifest.json'))
    record = next(i for i in json.loads(manifest.read_text())['images'] if i['dataset_id'] == ct)
    path = manifest.parent / record['file']
    imported_ct = load_file(path)[0]
    dataset = image_dataset(imported_ct)
    assert dataset.modality == 'CT' and dataset.value_semantics.unit_code == 'HU'
    assert imported_ct.descriptor.export_metadata_digest and not imported_ct.descriptor.ct_modality_reviewed
    np.testing.assert_array_equal(dataset.volume, c.imaging.loaded_dataset(ct).volume)
    meta = json.loads(manifest.read_text())
    meta['sha256'][record['file']] = '0'*64
    manifest.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match='bytes differ'):
        load_file(path)


def test_material_signed_colors_and_legacy_pet_policy():
    pixels = np.array([[-10., 0, 10, np.nan, np.inf, -np.inf]])
    base = np.full(pixels.shape, 80.)
    params = dict(center=80, width=100, pet=PetDisplay(-10, 10))
    gray = render_grayscale_slice(base, window_center=80, window_width=100)
    old = FusionDisplay(**{'opacity': .5, 'curtain_enabled': False, 'curtain_position': .5, 'overlay_visible': True})
    rgb = render_fusion(base,pixels,**params,display=old)
    expected = np.repeat(gray[...,None], 3, axis=-1)
    alpha = np.array([0,.25,.5])[:,None]
    expected[0,:3] = expected[0,:3]*(1-alpha) + render_pet_slice(pixels,params['pet'])[0,:3]*alpha
    np.testing.assert_array_equal(rgb, expected)
    signed = replace(old, opacity=1., overlay_mode='diverging')
    rgb = render_fusion(base,pixels,**params,display=signed)
    np.testing.assert_array_equal(rgb[0,:3], [[35,85,185],[235,235,235],[195,75,0]])
    np.testing.assert_array_equal(rgb[0,3:], expected[0,3:])
    curtain = render_fusion(base,pixels,**params,display=replace(signed,curtain_enabled=True,curtain_position=.33))
    np.testing.assert_array_equal(curtain[0,2:], np.repeat(gray[...,None],3,axis=-1)[0,2:])


def test_review_of_untyped_native_export_survives_reopen(tmp_path):
    c = controller()
    paths = pair(tmp_path)
    open_images(c, paths)
    root = export_project_files(c.capture_project(WorkspacePresentation()), tmp_path/'export')
    paths = tuple(sorted((root/'case_001/images').glob('*.nii.gz')))
    reviewed = controller()
    ct, _ = imported(reviewed, paths)
    save(reviewed, tmp_path/'native.piriview')
    fresh = controller()
    reload_into(fresh, tmp_path/'native.piriview')
    assert fresh.imaging.series_by_id(ct).ct_modality_reviewed
    assert fresh.imaging.loaded_dataset(ct).value_semantics.unit_code == 'source_value'


@pytest.mark.parametrize('offset,candidate', [(0.00005, True), (0.02, False)])
def test_grid_tolerance_in_physical_millimetres(tmp_path, offset, candidate):
    c = controller()
    sources = imported(c, pair(tmp_path, shift=offset))
    work = FusionWorkspace(c.imaging)
    work.select_sources(*sources)
    assert ('candidate identity' in work.alignment_hint) == candidate
    assert c.imaging.coordinate_transform(*sources) is None


def test_legacy_pet_project_preserves_recipe_and_viewport(rich_workspace, tmp_path):
    from test_project_workspace_state import rewrite_manifest
    c, _, recipe, presentation = rich_workspace
    path = tmp_path/'legacy-pet.piriview'
    save(c, path, presentation)

    def remove_new_field(node):
        if isinstance(node, dict):
            node.pop('overlay_mode', None)
            for child in node.values():
                remove_new_field(child)
        elif isinstance(node, list):
            for child in node:
                remove_new_field(child)

    rewrite_manifest(path, remove_new_field)
    fresh = controller()
    reload_into(fresh, path)
    assert fresh.imaging.fusion_descriptor(recipe.dataset_id) == recipe
    assert fresh.navigation.fusion_display(2) == c.navigation.fusion_display(2)
    assert fresh.viewport_frame(2).pet_display == c.viewport_frame(2).pet_display
    np.testing.assert_array_equal(fresh.viewport_frame(2).overlay_pixels, c.viewport_frame(2).overlay_pixels)
