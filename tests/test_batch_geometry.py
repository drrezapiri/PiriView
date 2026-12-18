"""GEOM-C cohort audit, repair, readiness and portable evidence."""
from dataclasses import replace
from hashlib import sha256
import json

import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot
from piriview.batch.geometry import (GeometryReadiness, GeometryStatus,
    apply_automatic_repairs, audit_cases, export_geometry_audit)
from piriview.batch.package import export_dataset_package, open_dataset_package
from piriview.core.workspace import WorkspacePresentation
from piriview.imaging.file_loader import FileVolume
from piriview.imaging.file_models import FileSeriesDescriptor
from piriview.imaging.segmentation_geometry import (SourceGeometryEvidence,
    apply_geometry_assessment, assess_segmentation_geometry,
    select_geometry_decision)
from test_batch import setup_batch
from test_file_import import open_images, write_nifti


def _permuted_volume(mask, permutation=(2, 1, 0), flips=()):
    canonical = np.arange(np.prod(mask.values.shape), dtype=np.int16).reshape(mask.values.shape)
    axes = tuple(2 - ('X', 'Y', 'Z').index(name) for name in flips)
    flipped = np.flip(canonical, axis=axes) if axes else canonical
    transpose = tuple(2 - permutation[new_axis] for new_axis in (2, 1, 0))
    pixels = np.transpose(flipped, np.argsort(transpose))
    old_shape_xyz = np.asarray(pixels.shape[::-1])
    transform = np.zeros((4, 4), dtype=float); transform[3, 3] = 1
    for new_axis, old_axis in enumerate(permutation):
        sign = -1 if ('X', 'Y', 'Z')[new_axis] in flips else 1
        transform[old_axis, new_axis] = sign
        if sign < 0:
            transform[old_axis, 3] = old_shape_xyz[old_axis] - 1
    descriptor = FileSeriesDescriptor('permuted-mask', '/permuted.nii', 'nifti',
                                      'permuted', pixels.shape[0])
    return canonical, FileVolume(descriptor, pixels,
        np.asarray(mask.affine) @ np.linalg.inv(transform))


def _capture_case(c, tmp_path, index, change=lambda mask, reference: mask):
    values = np.arange(60, dtype=np.int16).reshape(3, 4, 5) + index * 100
    descriptor = open_images(c, [write_nifti(tmp_path / f'geom-{index}.nii', values)],
                             replace_workspace=True).descriptors[0]
    c.assign_series_to_cell(descriptor.dataset_id, cell_id=0)
    capture, target = c.batch.registration_capture(WorkspacePresentation(), descriptor.dataset_id)
    reference = c.imaging.loaded_dataset(descriptor.dataset_id)
    mask = change(capture.masks[0], reference)
    capture = replace(capture, masks=(mask,))
    return c.batch.add_case(capture, name=f'Geometry {index}', patient_id=f'Group {index}',
        channels={descriptor.dataset_id: 'image'}, target_map_id=target)


def _different(mask, _reference):
    affine = np.array(mask.affine, copy=True)
    affine[0, 3] += .25
    return replace(mask, affine=affine)


def _permuted(mask, _reference):
    _expected, source = _permuted_volume(mask)
    source_values = np.asarray(source.pixels % 2, dtype=np.uint8)
    return replace(mask, values=source_values, affine=source.affine,
                   geometry_provenance=None)


def _persisted_repair(manual=False):
    def change(mask, reference):
        _canonical, source = _permuted_volume(mask, flips=('Z',))
        assessment = assess_segmentation_geometry(source, reference,
            reference.dataset_id,
            evidence=(('reviewed manual reference selection',) if manual
                      else ('declared source reference',)))
        if manual:
            assessment = select_geometry_decision(assessment,
                assessment.candidates[0].candidate_id,
                review_context='batch test review')
        repaired = apply_geometry_assessment(source, assessment)
        values = np.asarray(repaired.pixels % 2, dtype=np.uint8)
        return replace(mask, values=values, affine=repaired.affine,
                       geometry_provenance=assessment.provenance)
    return change


def _unresolved(mask, reference):
    affine = np.array(mask.affine, copy=True)
    affine[0, 3] += 100
    evidence = SourceGeometryEvidence(1, 1, mask.affine, affine, 'sform', False)
    source = FileVolume(
        # The assessor only needs a valid descriptor identity here.
        FileSeriesDescriptor('unresolved-mask', '/unresolved.nii', 'nifti',
                             'unresolved', mask.values.shape[0]),
        mask.values, affine, geometry_evidence=evidence)
    assessment = assess_segmentation_geometry(source, reference, reference.dataset_id,
        evidence=('declared source reference',))
    assert assessment.provenance.assessment_status == 'unmatched'
    return replace(mask, affine=affine, geometry_provenance=assessment.provenance)


def test_mixed_cohort_summary_statuses_readiness_and_problem_queue(tmp_path):
    c = setup_batch(tmp_path)
    exact = _capture_case(c, tmp_path, 0)
    different = _capture_case(c, tmp_path, 1, _different)
    automatic = _capture_case(c, tmp_path, 2, _persisted_repair(False))
    manual = _capture_case(c, tmp_path, 3, _persisted_repair(True))
    unresolved = _capture_case(c, tmp_path, 4, _unresolved)
    audit = audit_cases(c.batch.store, reviewer=c.current_user)
    assert audit.readiness is GeometryReadiness.REVIEW_REQUIRED
    assert audit.summary == audit.summary.__class__(5, 5, 1, 1, 1, 1, 1, 0, 0, 0)
    assert audit.problem_case_ids == (unresolved.case_id,)
    assert [case.status for case in audit.cases] == [
        GeometryStatus.EXACT, GeometryStatus.VALID_DIFFERENT_GRID,
        GeometryStatus.AUTO_REPAIRED, GeometryStatus.MANUALLY_REPAIRED,
        GeometryStatus.NEEDS_REVIEW]
    assert {exact.case_id, different.case_id, automatic.case_id, manual.case_id}


def test_selected_automatic_repairs_are_per_case_and_preserve_history(tmp_path, monkeypatch):
    c = setup_batch(tmp_path)
    first = _capture_case(c, tmp_path, 0, _permuted)
    second = _capture_case(c, tmp_path, 1, _permuted)
    audit = audit_cases(c.batch.store, reviewer=c.current_user)
    assert all(case.status is GeometryStatus.AUTOMATIC_AVAILABLE for case in audit.cases)
    first_old = c.batch.store.case_path(first.case_id)
    first_bytes = first_old.read_bytes()
    real = c.batch.store.write_repaired_case

    def fail_second(document, masks, **kwargs):
        if kwargs['case_id'] == second.case_id:
            raise OSError('synthetic per-case failure')
        return real(document, masks, **kwargs)

    monkeypatch.setattr(c.batch.store, 'write_repaired_case', fail_second)
    result = apply_automatic_repairs(c.batch.store, audit, c.current_user)
    assert result.repaired_case_ids == (first.case_id,)
    assert result.failures[0][0] == second.case_id
    repaired = c.batch.store.catalogue.case(first.case_id)
    untouched = c.batch.store.catalogue.case(second.case_id)
    assert len(repaired.checkpoints) == 2 and len(untouched.checkpoints) == 1
    assert first_old.read_bytes() == first_bytes
    assert c.batch.store.checkpoint_path(first.case_id, repaired.current.file_id).is_file()
    followup = audit_cases(c.batch.store, (first.case_id, second.case_id))
    assert followup.cases[0].status is GeometryStatus.AUTO_REPAIRED
    assert followup.cases[1].status is GeometryStatus.AUTOMATIC_AVAILABLE


def test_ambiguity_blocks_dataset_then_resolution_allows_snapshot(tmp_path):
    c = setup_batch(tmp_path)
    case = _capture_case(c, tmp_path, 0, _unresolved)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    selection = (DatasetCaseSelection(case.case_id,
                                      TargetCompleteness.PARTIAL),)
    with pytest.raises(ValueError, match='Geometry review required'):
        create_dataset_snapshot(c.batch.store, selection, c.current_user,
            tmp_path / 'blocked.piridataset.json', 'blocked')
    assert not (tmp_path / 'blocked.piridataset.json').exists()

    # A fresh high-confidence candidate can be applied, then finalized as a new
    # checkpoint without changing the unresolved historical checkpoint.
    ready_case = _capture_case(c, tmp_path, 1, _permuted)
    old_path = c.batch.store.case_path(ready_case.case_id)
    audit = audit_cases(c.batch.store, (ready_case.case_id,), reviewer=c.current_user)
    result = apply_automatic_repairs(c.batch.store, audit, c.current_user)
    assert result.repaired_case_ids == (ready_case.case_id,)
    current = c.batch.store.catalogue.case(ready_case.case_id)
    assert old_path.is_file() and current.current.file_id != ready_case.current.file_id
    c.batch.store.review_case(ready_case.case_id, 'ready', c.current_user)
    path, snapshot = create_dataset_snapshot(c.batch.store,
        (DatasetCaseSelection(ready_case.case_id,
                              TargetCompleteness.COMPLETE_POSITIVE),),
        c.current_user, tmp_path / 'ready.piridataset.json', 'ready')
    detail = snapshot.metadata['cases'][0]
    assert detail['geometry_readiness'] == 'Geometry ready'
    assert detail['geometry_associations'][0]['status'] == 'Auto-repaired'
    assert path.is_file()


def test_portable_package_preserves_and_verifies_repair_evidence(tmp_path):
    c = setup_batch(tmp_path)
    case = _capture_case(c, tmp_path, 0, _permuted)
    audit = audit_cases(c.batch.store, reviewer=c.current_user)
    apply_automatic_repairs(c.batch.store, audit, c.current_user)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    snapshot_path, _ = create_dataset_snapshot(c.batch.store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE),),
        c.current_user, tmp_path / 'source.piridataset.json', 'geometry-package')
    package = export_dataset_package(snapshot_path, c.batch.store,
        tmp_path / 'geometry.piridataset', c.current_user)
    manifest_path = package.root / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    assert manifest['schema_version'] == 3
    case_record_path = package.root / manifest['cases'][0]['case_record']
    case_record = json.loads(case_record_path.read_text())
    assert case_record['geometry_readiness'] == 'Geometry ready'
    assert case_record['geometry_associations'][0]['status'] == 'Auto-repaired'
    assert open_dataset_package(package.root).snapshot == package.snapshot

    # Schema 2 packages remain readable and are not retroactively required to
    # declare the new geometry evidence in their case record.
    legacy = export_dataset_package(snapshot_path, c.batch.store,
        tmp_path / 'geometry-v2.piridataset', c.current_user)
    legacy_manifest_path = legacy.root / 'manifest.json'
    legacy_manifest = json.loads(legacy_manifest_path.read_text())
    legacy_manifest['schema_version'] = 2
    legacy_record_path = legacy.root / legacy_manifest['cases'][0]['case_record']
    legacy_record = json.loads(legacy_record_path.read_text())
    legacy_record['schema_version'] = 1
    legacy_record.pop('geometry_readiness')
    legacy_record.pop('geometry_associations')
    legacy_raw = (json.dumps(legacy_record, sort_keys=True, indent=2) + '\n').encode()
    legacy_record_path.write_bytes(legacy_raw)
    legacy_digest = sha256(legacy_raw).hexdigest()
    legacy_manifest['cases'][0]['case_record_sha256'] = legacy_digest
    legacy_file = next(item for item in legacy_manifest['files']
        if item['path'] == legacy_manifest['cases'][0]['case_record'])
    legacy_file.update(size=len(legacy_raw), sha256=legacy_digest)
    legacy_manifest_path.write_text(json.dumps(legacy_manifest))
    assert open_dataset_package(legacy.root).snapshot == legacy.snapshot

    case_record['geometry_associations'][0]['repair_transform'] = 'tampered'
    raw = (json.dumps(case_record, sort_keys=True, indent=2) + '\n').encode()
    case_record_path.write_bytes(raw)
    digest = sha256(raw).hexdigest()
    manifest['cases'][0]['case_record_sha256'] = digest
    record = next(item for item in manifest['files'] if item['path'] == manifest['cases'][0]['case_record'])
    record.update(size=len(raw), sha256=digest)
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='repaired-geometry evidence'):
        open_dataset_package(package.root)


def test_qc_report_is_patient_minimal_immutable_and_bounded(tmp_path):
    c = setup_batch(tmp_path)
    _capture_case(c, tmp_path, 0)
    audit = audit_cases(c.batch.store, reviewer=c.current_user)
    path = export_geometry_audit(audit, tmp_path / 'geometry.json')
    payload = json.loads(path.read_text())
    assert payload['readiness'] == 'Geometry ready'
    assert payload['summary']['cases_audited'] == 1
    assert 'Group 0' not in path.read_text()
    assert 'does not claim anonymization' in payload['privacy_notice']
    with pytest.raises(FileExistsError, match='immutable'):
        export_geometry_audit(audit, path)


def test_audit_association_limit_fails_closed_without_large_fixture(tmp_path, monkeypatch):
    c = setup_batch(tmp_path)
    _capture_case(c, tmp_path, 0)
    _capture_case(c, tmp_path, 1)
    monkeypatch.setattr('piriview.batch.geometry.MAX_AUDIT_ASSOCIATIONS', 1)
    with pytest.raises(ValueError, match='association count'):
        audit_cases(c.batch.store)


def test_missing_original_is_reported_without_mutating_checkpoint(tmp_path):
    c = setup_batch(tmp_path)
    case = _capture_case(c, tmp_path, 0)
    checkpoint = c.batch.store.case_path(case.case_id)
    before = checkpoint.read_bytes()
    (tmp_path / 'geom-0.nii').unlink()
    audit = audit_cases(c.batch.store, (case.case_id,))
    assert audit.cases[0].status is GeometryStatus.MISSING_REFERENCE
    assert audit.readiness is GeometryReadiness.REVIEW_REQUIRED
    assert checkpoint.read_bytes() == before
