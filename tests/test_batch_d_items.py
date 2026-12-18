from dataclasses import replace
from threading import Event
from types import SimpleNamespace
import json

import numpy as np
import pytest

from piriview.app.batch_items import BatchItemsSession
from piriview.app.importing import ImportRole
from piriview.fusion.workspace import FusionWorkspace
from test_batch import setup_batch
from test_file_import import write_nifti
from sync_fixtures import write_sync_pair, write_sync_series
from pydicom.uid import generate_uid


def test_logical_dicom_sources_collapse_and_fusion_never_auto_ready(tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path)
    scan = c.scan_import([tmp_path])
    assert len(scan.candidates) == 2
    assert scan.file_count > len(scan.candidates)
    session = BatchItemsSession(c.batch, scan)
    proposals = session.proposals()
    assert len(proposals) == 1
    assert proposals[0].status == 'Error' and 'Configure fusion' in proposals[0].detail
    session.separate(proposals[0])
    assert len(session.proposals()) == 2
    assert all(p.status == 'Ready' for p in session.proposals())


def test_add_segmentation_source_to_existing_dicom_draft_without_publishing(tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path / 'dicom')
    session = BatchItemsSession(c.batch, c.scan_import([tmp_path / 'dicom']))
    assert len(session.imports.scan.candidates) == 2
    mask = write_nifti(tmp_path / 'labels.nii', np.ones((3, 4, 5), np.uint8))
    new = session.imports.batch.discover_additions([mask])
    assert session.add_sources(new) == 1
    assert len(session.imports.scan.candidates) == 3
    identity = new.candidates[0].key
    session.set_role(identity, ImportRole.SEGMENTATION)
    ct = next(source.key for source in session.imports.image_candidates()
        if source.descriptor.modality == 'CT')
    session.set_reference(identity, ct)
    assert any(identity in proposal.sources and ct in proposal.images for proposal in session.proposals())
    assert not c.batch.store.catalogue.cases
    with pytest.raises(ValueError, match='No new logical sources'):
        session.add_sources(session.imports.batch.discover_additions([mask]))
    assert len(session.imports.scan.candidates) == 3


def test_add_later_segmentation_with_declared_reference_commits_one_saved_case(tmp_path):
    c = setup_batch(tmp_path, labels=())
    image = write_nifti(tmp_path / 'case_image.nii')
    mask = write_nifti(tmp_path / 'case_mask.nii', np.ones((3, 4, 5), np.uint8))
    (tmp_path / 'case_mask.json').write_text(json.dumps({
        'labels': {'1': 'Region'}, 'SourceImage': image.name}))
    session = BatchItemsSession(c.batch, c.scan_import([image]))
    assert session.add_sources(session.imports.batch.discover_additions([mask])) == 1
    proposal, = session.proposals()
    assert proposal.status == 'Ready' and len(proposal.sources) == 2
    added, failed = session.add_ready()
    assert not failed and len(added) == 1 and added[0].status == 'Saved'
    document, _ = c.batch.store.read_case(added[0].case_id)
    assert any('Region' in [label.name for label in item.labels] for item in document.masks)


def test_explicit_ct_overlay_pair_from_separate_studies_stays_unready_until_review(tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_series(tmp_path / 'ct', modality='CT',
        study_uid=generate_uid(), frame_uid=generate_uid())
    write_sync_series(tmp_path / 'pet', modality='PT',
        study_uid=generate_uid(), frame_uid=generate_uid())
    session = BatchItemsSession(c.batch, c.scan_import([tmp_path / 'ct', tmp_path / 'pet']))
    assert all(item.status == 'Ready' for item in session.proposals()), session.proposals()
    base, overlay = next(item.key for item in session.imports.image_candidates()
        if item.descriptor.modality == 'CT'), next(item.key for item in session.imports.image_candidates()
        if item.descriptor.modality == 'PT')
    with pytest.raises(ValueError, match='CT Base'):
        session.pair_images(overlay, base)
    session.pair_images(base, overlay)
    proposal, = session.proposals()
    assert proposal.images == (base, overlay)
    assert proposal.status == 'Error' and 'Configure fusion' in proposal.detail
    assert not c.batch.store.catalogue.cases
    session.separate(proposal)
    assert len(session.proposals()) == 2
    assert all(len(item.images) == 1 for item in session.proposals())
    for item in session.proposals():
        session.confirm_preview(item)
    assert all(item.status == 'Ready' for item in session.proposals())


def test_explicitly_pairing_selected_images_can_commit_reviewed_fusion(tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path)
    session = BatchItemsSession(c.batch, c.scan_import([tmp_path]))
    session.separate(session.proposals()[0])
    images = session.imports.image_candidates()
    base = next(item.key for item in images if item.descriptor.modality == 'CT')
    overlay = next(item.key for item in images if item.descriptor.modality == 'PT')
    session.pair_images(base, overlay)
    proposal, = session.proposals()
    controller, prepared = session.prepare(proposal)
    try:
        controller.commit_import(prepared)
        fusion = FusionWorkspace(controller.imaging)
        fusion.select_sources(base, overlay)
        descriptor = fusion.commit(description='Reviewed fusion', confirmed=True)
        session.confirm_fusion(proposal, controller, descriptor)
    finally:
        controller.clear_workspace()
    assert session.proposals()[0].status == 'Ready'
    added, failed = session.add_ready()
    assert not failed and len(added) == 1 and added[0].status == 'Saved'
    assert len(added[0].bindings) == 2 and added[0].fusion_pair == (base, overlay)


def test_fusion_review_does_not_approve_manual_segmentation_reference(tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path / 'dicom')
    mask = write_nifti(tmp_path / 'labels.nii', np.ones((9, 9, 9), np.uint8))
    session = BatchItemsSession(c.batch, c.scan_import([tmp_path / 'dicom']))
    session.add_sources(session.imports.batch.discover_additions([mask]))
    images = session.imports.image_candidates()
    base = next(item.key for item in images if item.descriptor.modality == 'CT')
    overlay = next(item.key for item in images if item.descriptor.modality == 'PT')
    identity = next(item.key for item in session.imports.scan.candidates if item.file_volume is not None)
    session.set_role(identity, ImportRole.SEGMENTATION)
    session.set_reference(identity, base)
    proposal, = session.proposals()
    assert 'Configure fusion' in proposal.detail
    assert 'Preview and confirm' in proposal.detail
    controller = SimpleNamespace(imaging=SimpleNamespace(coordinate_transform=lambda *_: np.eye(4)))
    descriptor = SimpleNamespace(base_dataset_id=base, overlay_dataset_id=overlay)
    session.confirm_fusion(proposal, controller, descriptor)
    after, = session.proposals()
    assert after.status == 'Error' and 'Configure fusion' not in after.detail
    assert 'Preview and confirm' in after.detail
    assert not c.batch.store.catalogue.cases


def test_mask_added_after_fusion_keeps_image_alignment_but_needs_mask_preview(tmp_path):
    c = setup_batch(tmp_path, labels=())
    write_sync_pair(tmp_path / 'dicom')
    session = BatchItemsSession(c.batch, c.scan_import([tmp_path / 'dicom']))
    pair, = session.proposals()
    base, overlay = pair.images
    descriptor = SimpleNamespace(base_dataset_id=base, overlay_dataset_id=overlay)
    controller = SimpleNamespace(imaging=SimpleNamespace(coordinate_transform=lambda *_: np.eye(4)))
    session.confirm_fusion(pair, controller, descriptor)
    assert session.proposals()[0].status == 'Ready'
    mask = write_nifti(tmp_path / 'labels.nii', np.ones((9, 9, 9), np.uint8))
    session.add_sources(session.imports.batch.discover_additions([mask]))
    identity = next(item.key for item in session.imports.scan.candidates if item.file_volume is not None)
    session.set_role(identity, ImportRole.SEGMENTATION)
    session.set_reference(identity, base)
    pending, = session.proposals()
    assert pending.images == (base, overlay)
    assert pending.status == 'Error' and 'Preview and confirm' in pending.detail
    assert 'Configure fusion' not in pending.detail
    session.confirm_preview(pending)
    assert session.proposals()[0].status == 'Ready'
    session.separate(session.proposals()[0])
    assert not session.fusions


def test_segmentation_only_auto_ready_with_declared_labels_and_no_images(tmp_path):
    c = setup_batch(tmp_path, labels=())
    scan = c.scan_import([write_nifti(tmp_path / 'labels.nii', np.ones((3, 4, 5), np.uint8))])
    candidate = scan.candidates[0]
    volume = replace(candidate.file_volume, label_info=((1, 'Region', None, False, False),))
    scan = replace(scan, candidates=(replace(candidate, file_volume=volume),))
    session = BatchItemsSession(c.batch, scan)
    proposal, = session.proposals()
    assert proposal.status == 'Ready' and not proposal.images and not proposal.needs_preview


def test_geometry_alone_never_resolves_identity_and_manual_reference_needs_preview(tmp_path):
    c = setup_batch(tmp_path, labels=())
    scan = c.scan_import([write_nifti(tmp_path / 'image.nii'),
                         write_nifti(tmp_path / 'unrelated_mask.nii', np.ones((3, 4, 5), np.uint8))])
    image, mask = scan.candidates
    session = BatchItemsSession(c.batch, scan)
    session.set_role(mask.key, ImportRole.SEGMENTATION)
    pending = next(p for p in session.proposals() if mask.key in p.sources)
    assert pending.status == 'Error' and 'reference' in pending.detail
    session.set_reference(mask.key, image.key)
    proposal, = session.proposals()
    assert proposal.status == 'Error' and 'Preview' in proposal.detail
    session.confirm_preview(proposal)
    assert session.proposals()[0].status == 'Ready'


def test_add_ready_isolated_failures_retry_no_duplicates_and_revalidates(tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    paths = [write_nifti(tmp_path / f'image{i}.nii', np.arange(60, dtype=np.int16).reshape(3, 4, 5) + i)
             for i in range(3)]
    scan = c.scan_import(paths)
    session = BatchItemsSession(c.batch, scan)
    write = c.batch.store.write_case
    def fail_one(capture, **kwargs):
        if kwargs['name'] == 'image1.nii': raise OSError('disk full')
        return write(capture, **kwargs)
    monkeypatch.setattr(c.batch.store, 'write_case', fail_one)
    added, errors = session.add_ready()
    assert len(added) == 2 and len(errors) == 1
    assert len(c.batch.store.catalogue.cases) == 2
    pending, = session.proposals()
    assert pending.status == 'Error' and 'disk full' in pending.detail
    monkeypatch.setattr(c.batch.store, 'write_case', write)
    session.retry_failed()
    added, errors = session.add_ready()
    assert len(added) == 1 and not errors
    assert len(c.batch.store.catalogue.cases) == 3 and not session.proposals()
    assert all(case.status == 'Saved' for case in c.batch.store.catalogue.cases)
    duplicate = BatchItemsSession(c.batch, scan)
    added, errors = duplicate.add_ready()
    assert not added and len(errors) == 3
    changed_path = write_nifti(tmp_path / 'changed.nii')
    changed = BatchItemsSession(c.batch, c.scan_import([changed_path]))
    write_nifti(changed_path, np.arange(60, dtype=np.int16).reshape(3, 4, 5) + 50)
    added, errors = changed.add_ready()
    assert not added and 'Sources changed' in errors[0][1]


def test_cancel_stops_unstarted_items_and_retains_commits(tmp_path):
    c = setup_batch(tmp_path, labels=())
    paths = [write_nifti(tmp_path / f'image{i}.nii', np.arange(60, dtype=np.int16).reshape(3, 4, 5) + i)
             for i in range(2)]
    session = BatchItemsSession(c.batch, c.scan_import(paths))
    cancel = Event()
    added, errors = session.add_ready(cancel=cancel, progress=lambda *_: cancel.set())
    assert len(added) == 1 and not errors and len(session.proposals()) == 1


def test_declared_identity_and_geometry_auto_ready_but_changed_sidecar_rejected(tmp_path):
    c = setup_batch(tmp_path, labels=())
    image = write_nifti(tmp_path / 'case_image.nii')
    mask = write_nifti(tmp_path / 'case_mask.nii', np.ones((3, 4, 5), np.uint8))
    sidecar = tmp_path / 'case_mask.json'
    sidecar.write_text(json.dumps({'labels': {'1': 'Region'}, 'SourceImage': image.name}))
    session = BatchItemsSession(c.batch, c.scan_import([image, mask]))
    proposal, = session.proposals()
    assert proposal.status == 'Ready' and len(proposal.sources) == 2 and not proposal.needs_preview
    sidecar.write_text(json.dumps({'labels': {'1': 'Changed'}, 'SourceImage': image.name}))
    added, errors = session.add_ready()
    assert not added and 'metadata changed' in errors[0][1]
    assert not c.batch.store.catalogue.cases


def test_retry_failed_only_does_not_submit_unstarted_items(tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    paths = [write_nifti(tmp_path / f'image{i}.nii', np.arange(60, dtype=np.int16).reshape(3, 4, 5) + i)
             for i in range(2)]
    session = BatchItemsSession(c.batch, c.scan_import(paths))
    write = c.batch.store.write_case
    def fail(*args, **kwargs): raise OSError('disk full')
    monkeypatch.setattr(c.batch.store, 'write_case', fail)
    cancel = Event()
    _, errors = session.add_ready(cancel=cancel, progress=lambda *_: cancel.set())
    assert len(errors) == 1
    monkeypatch.setattr(c.batch.store, 'write_case', write)
    failed = session.retry_failed()
    added, errors = session.add_ready(only=failed)
    assert len(added) == 1 and not errors
    assert len(session.proposals()) == 1


def test_new_image_reuses_project_template_owner_without_editing_live_viewer(tmp_path):
    c = setup_batch(tmp_path)
    stamp = c.project_stamp()
    session = BatchItemsSession(c.batch, c.scan_import([write_nifti(tmp_path / 'image.nii')]))
    added, errors = session.add_ready()
    assert not errors and len(added) == 1
    assert c.project_stamp() == stamp and not c.segmentation.maps()
    document, _ = c.batch.store.read_case(added[0].case_id)
    target = next(m for m in document.masks if m.segmentation_id == added[0].target_map_id)
    assert [label.name for label in target.labels] == ['Target A', 'Target B']


def test_segmentation_duplicate_requires_source_evidence_not_geometry_or_equal_voxels(tmp_path):
    import nibabel as nib
    import shutil
    c = setup_batch(tmp_path, labels=())
    first = write_nifti(tmp_path / 'first.nii', np.ones((3, 4, 5), np.uint8))
    copy = tmp_path / 'copy.nii'; shutil.copyfile(first, copy)
    distinct = tmp_path / 'distinct.nii'
    volume = nib.load(first)
    volume.header['descrip'] = b'Different acquisition evidence'
    nib.save(volume, distinct)
    def add(path):
        session = BatchItemsSession(c.batch, c.scan_import([path]))
        identity = session.imports.scan.candidates[0].key
        session.set_role(identity, ImportRole.SEGMENTATION)
        proposal, = session.proposals()
        session.confirm_preview(proposal)
        return session.add_ready()
    assert len(add(first)[0]) == 1
    assert 'already exists' in add(copy)[1][0][1]
    added, errors = add(distinct)
    assert len(added) == 1 and not errors
