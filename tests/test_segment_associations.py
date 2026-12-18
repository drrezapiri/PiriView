from dataclasses import replace
import numpy as np
import pytest
from pydicom.uid import generate_uid

from piriview.app.controller import ViewerController
from piriview.app.importing import ImportChoice, ImportRole
from piriview.app.import_session import ImportSession
from piriview.app.import_preview import ImportPreviewSession
from piriview.core.slab import SlabSettings, SlabMode
from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.models import SegmentAssociation
from piriview.navigation.service import NavigationService
from sync_fixtures import write_sync_pair
from test_file_import import write_nifti


def setup_pair(tmp_path, *, different_frames=False, reference='ct', extra=True):
    ids = write_sync_pair(tmp_path, pet_options={'frame_uid': generate_uid()} if different_frames else None)
    c = ViewerController(NavigationService(4))
    c.open_dicom_folder(tmp_path)
    for cell, identity in enumerate(ids):
        c.assign_series_to_cell(identity, cell_id=cell)
    c.select_cell(0)
    n, spacing = (9, 1) if reference == 'ct' else (5, 2)
    data = np.fromfunction(lambda x, y, z: 1+x+10*y+100*z, (n, n, n)).astype(np.int16)
    affine = np.diag([-spacing, -spacing, spacing, 1.])
    path = write_nifti(tmp_path / 'labels.nii', data, affine)
    scan = c.scan_import([path])
    anchor, target = ids if reference == 'ct' else ids[::-1]
    choice = ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, anchor, True,
                          (SegmentAssociation(target),) if extra else ())
    prepared = c.prepare_import(scan, (choice,), replace_workspace=False)
    return c, ids, scan, choice, prepared


@pytest.mark.parametrize('orientation', ('axial', 'coronal', 'sagittal'))
def test_shared_frame_grid_sampling_and_import_preview_are_read_only(tmp_path, orientation):
    c, ids, scan, choice, prepared = setup_pair(tmp_path)
    before = c.navigation.snapshot()
    preview = ImportPreviewSession(c.imaging, prepared)
    preview.select_source(0, ids[1])
    preview.set_plane(0, orientation, 2)
    frame = preview.frame(0)
    assert 'Ready:' in preview.association_status(0)
    assert frame.label_planes
    assert c.navigation.snapshot() == before and not c.segmentation.maps()
    # On every source-aligned plane each PET centre samples the physical CT grid.
    for row, col in ((0, 0), (2, 1), (4, 4)):
        x, y, z = frame.plane.geometry.patient_point(row, col)
        assert frame.label_planes[0].values[row, col] == round(1 + x + 10*y + 100*z)
    c.commit_import(prepared)
    assert len(c.segmentation.maps()) == 1
    assert c.segmentation.maps(ids[0])[0] is c.segmentation.maps(ids[1])[0]
    assert c.navigation.snapshot() == before
    c.set_orientation(1, orientation)
    c.set_slab(1, SlabSettings(SlabMode.MIP, 6))
    slab = c.viewport_frame(1)
    c.set_slab(1, SlabSettings())
    np.testing.assert_array_equal(slab.label_planes[0].values, c.viewport_frame(1).label_planes[0].values)


def align(c, ids, transform):
    c.imaging.set_pair_alignment(*ids, transform, catalog_revision=c.imaging.catalog_revision,
                                 alignment_revision=c.imaging.alignment_revision)
    c.fusion_changed()


def test_pending_rigid_forward_inverse_and_cache_invalidation(tmp_path):
    c, ids, _, _, prepared = setup_pair(tmp_path, different_frames=True)
    c.commit_import(prepared)
    before = c.navigation.snapshot()
    source = c.segmentation.maps()[0].values
    assert not c.viewport_frame(1).label_planes
    assert 'pending alignment' in c.segmentation_options(1)[0][1]
    transform = RigidTransform.from_controls((1, 0, 0), (0, 0, 90), (4, 4, 4))
    align(c, ids, transform)
    c.set_slice(1, 2)
    # PET (2,4,4) -> CT (5,2,4) under the declared transform.
    assert c.viewport_frame(1).label_planes[0].values[2, 1] == 426
    assert c.segmentation.maps()[0].values is source
    align(c, ids, RigidTransform(translation=(100, 0, 0)))
    assert not c.viewport_frame(1).label_planes[0].values.any()
    # Removing an explicit alignment returns the saved membership to pending.
    c.set_series_coordinate_link(c.coordinate_link_options(0)[0], False)
    assert not c.viewport_frame(1).label_planes
    assert c.navigation.state(0).snapshot() == before['cells'][0]
    assert len(c.segmentation.maps(ids[1])) == 1


def test_pet_reference_to_ct_and_fusion_share_filtered_labels(tmp_path):
    c, ids, _, _, prepared = setup_pair(tmp_path, different_frames=True, reference='pet')
    c.commit_import(prepared)
    align(c, ids, RigidTransform.from_controls((1, 0, 0), (0, 0, 90), (4, 4, 4)))
    item = c.segmentation.maps()[0]
    session = c.segment_association_session(0, item.segmentation_id)
    associations = (SegmentAssociation(ids[1]), SegmentAssociation(ids[0], (222,)))
    c.apply_segment_associations(session, associations)
    fusion = c.imaging.add_fusion(*ids, description='Fusion', window_center=50, window_width=400,
                                 pet_display=c.navigation.pet_display(1))
    c.assign_series_to_cell(fusion.dataset_id, cell_id=2)
    for cell in (0, 2):
        c.set_slice(cell, 4)
        frame = c.viewport_frame(cell)
        assert frame.label_planes[0].values[2, 5] == 222
        assert [label.value for label in frame.label_planes[0].labels] == [222]
    assert len(c.segmentation.maps()) == 1
    c.set_segment_visible(2, item.segmentation_id, 222, False)
    assert not next(label for label in c.viewport_frame(1).label_planes[0].labels if label.value == 222).visible
    assert not c.viewport_frame(0).label_planes[0].labels[0].visible


def test_reimport_adds_memberships_without_copying_or_reanchoring_mask(tmp_path):
    c, ids, scan, choice, prepared = setup_pair(tmp_path, extra=False)
    c.commit_import(prepared)
    item = c.segmentation.maps()[0]
    c.set_segment_visible(0, item.segmentation_id, 1, False)
    c.commit_import(c.prepare_import(scan, (replace(choice, target_id=ids[1]),), replace_workspace=False))
    shared = c.segmentation.maps()[0]
    assert len(c.segmentation.maps()) == 1
    assert shared.values is item.values and shared.affine is item.affine
    assert shared.target_dataset_id == ids[0]
    assert not shared.labels[0].visible
    assert {a.target_dataset_id for a in shared.image_associations} == set(ids)


@pytest.mark.parametrize('change', ('labels', 'alignment', 'catalog', 'cell'))
def test_stale_association_editor_rejects_without_mutation(tmp_path, change):
    c, ids, _, _, prepared = setup_pair(tmp_path)
    c.commit_import(prepared)
    item = c.segmentation.maps()[0]
    session = c.segment_association_session(0, item.segmentation_id)
    if change == 'labels':
        c.set_segment_visible(0, item.segmentation_id, 1, False)
    elif change == 'alignment':
        align(c, ids, RigidTransform(translation=(1, 0, 0)))
    elif change == 'catalog':
        c.imaging.add_fusion(*ids, description='Fusion', window_center=50, window_width=400,
                            pet_display=c.navigation.pet_display(1))
    else:
        c.select_cell(1)
    before = c.navigation.snapshot()
    bindings = c.segmentation.get(item.segmentation_id).image_associations
    with pytest.raises(ValueError, match='changed'):
        c.apply_segment_associations(session, ())
    assert c.navigation.snapshot() == before
    assert c.segmentation.get(item.segmentation_id).image_associations == bindings


def test_invalid_labels_and_removed_batch_target_are_rejected(tmp_path):
    c, ids, _, _, prepared = setup_pair(tmp_path)
    c.commit_import(prepared)
    item = c.segmentation.maps()[0]
    session = c.segment_association_session(0, item.segmentation_id)
    with pytest.raises(ValueError, match='unknown label'):
        c.apply_segment_associations(session, (SegmentAssociation(ids[1], (99999,)),))
    scan = c.scan_import([tmp_path / 'ct', tmp_path / 'pet', tmp_path / 'labels.nii'])
    batch = ImportSession(c.imaging, scan)
    batch.set_mode(True)
    ct = next(i for i in scan.candidates if i.descriptor.modality == 'CT')
    pet = next(i for i in scan.candidates if i.descriptor.modality == 'PT')
    mask = next(i for i in scan.candidates if i.file_volume is not None)
    batch.set_role(mask.key, ImportRole.SEGMENTATION)
    batch.set_target(mask.key, ct.key)
    batch.set_associations(mask.key, None, (SegmentAssociation(pet.key, (1, 2)),))
    batch.remove((pet.key,))
    assert 'removed' in batch.message(mask.key)
    with pytest.raises(ValueError, match='unavailable'):
        c.prepare_import(batch.scan, batch.choices(True), replace_workspace=True)
    batch.set_associations(mask.key, None, ())
    c.prepare_import(batch.scan, batch.choices(True), replace_workspace=True)


def test_new_batch_preview_ignores_old_alignment_in_replace(tmp_path):
    c, ids, _, _, prepared = setup_pair(tmp_path, different_frames=True)
    c.commit_import(prepared)
    align(c, ids, RigidTransform())
    scan = c.scan_import([tmp_path / 'ct', tmp_path / 'pet', tmp_path / 'labels.nii'])
    ct = next(i for i in scan.candidates if i.descriptor.modality == 'CT')
    pet = next(i for i in scan.candidates if i.descriptor.modality == 'PT')
    mask = next(i for i in scan.candidates if i.file_volume is not None)
    choices = (ImportChoice(ct.key, ImportRole.IMAGE), ImportChoice(pet.key, ImportRole.IMAGE),
               ImportChoice(mask.key, ImportRole.SEGMENTATION, ct.key, True, (SegmentAssociation(pet.key),)))
    draft = c.prepare_import(scan, choices, replace_workspace=True)
    preview = ImportPreviewSession(c.imaging, draft)
    preview.select_source(0, pet.key)
    assert not preview.frame(0).label_planes
    assert 'Pending' in preview.association_status(0)
    c.commit_import(draft)
    assert len(c.segmentation.maps()) == 1 and c.imaging.coordinate_link(ct.key, pet.key) is None


def test_reference_label_subset_and_native_canvas_share_one_mask(tmp_path):
    c, ids, scan, choice, prepared = setup_pair(tmp_path, extra=False)
    c.commit_import(replace(prepared, segmentations=(replace(prepared.segmentations[0],
        associations=(SegmentAssociation(ids[0], (1, 2)),)),)))
    original = c.segmentation.maps()[0]
    independent = c.prepare_import(scan, (replace(choice, target_id=''),), replace_workspace=False)
    c.commit_import(independent)
    shared = c.segmentation.maps()[0]
    c.assign_series_to_cell(shared.native_view_id, cell_id=2)
    assert c.viewport_frame(2).label_planes
    assert shared.values is original.values
    assert shared.target_dataset_id == ids[0]
    assert [label.value for label in c.viewport_frame(0).label_planes[0].labels] == [1, 2]
    session = c.segment_association_session(0, shared.segmentation_id)
    session.prepare(shared.image_associations)


def test_independent_mask_gains_first_reviewed_image_reference_on_reimport(tmp_path):
    c, ids, scan, choice, _ = setup_pair(tmp_path, extra=False)
    c.commit_import(c.prepare_import(scan, (replace(choice, target_id=''),), replace_workspace=False))
    original = c.segmentation.maps()[0]
    c.commit_import(c.prepare_import(scan, (choice,), replace_workspace=False))
    shared = c.segmentation.maps()[0]
    assert shared.values is original.values and len(c.segmentation.maps()) == 1
    assert shared.target_dataset_id == ids[0]
    assert c.viewport_frame(0).label_planes
    c.assign_series_to_cell(shared.native_view_id, cell_id=2)
    assert c.viewport_frame(2).label_planes


def test_shared_frame_mapping_is_modality_independent_without_broadening_sync(tmp_path):
    c, ids, _, _, _ = setup_pair(tmp_path)
    from piriview.imaging.coordinate_mapping import image_coordinate_mapping
    first, second = (c.imaging.loaded_dataset(identity) for identity in ids)
    second = replace(second, modality='CT')
    assert image_coordinate_mapping(first, second).transform.is_identity
    from types import SimpleNamespace
    second = SimpleNamespace(dataset_id=second.dataset_id, mpr_geometry=replace(second.mpr_geometry, frame_of_reference_uid=''))
    assert image_coordinate_mapping(first, second).transform is None


def test_changed_segmentation_or_alignment_blocks_import_commit_before_catalog_mutation(tmp_path):
    c, ids, scan, choice, prepared = setup_pair(tmp_path)
    c.commit_import(prepared)
    draft = c.prepare_import(scan, (choice,), replace_workspace=False)
    item = c.segmentation.maps()[0]
    c.set_segment_visible(0, item.segmentation_id, 1, False)
    revision = c.imaging.catalog_revision
    with pytest.raises(ValueError, match='Workspace changed'):
        c.commit_import(draft)
    assert c.imaging.catalog_revision == revision
    draft = c.prepare_import(scan, (choice,), replace_workspace=False)
    align(c, ids, RigidTransform(translation=(1, 0, 0)))
    with pytest.raises(ValueError, match='Workspace changed'):
        c.commit_import(draft)
    assert c.imaging.catalog_revision == revision
