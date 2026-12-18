"""BATCH-F compatibility at the existing geometry, jobs, dataset and UI boundaries."""
from dataclasses import replace
import json
from uuid import uuid4
from zipfile import ZipFile

import numpy as np
import pytest
from PySide6.QtWidgets import QMessageBox

from piriview.ai.contracts import TargetCompleteness
from piriview.app.batch_structure import BatchStructureDraft
from piriview.app.importing import ImportChoice, ImportRole
from piriview.app import batch_inference as inference
from piriview.batch import inference as inference_jobs
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot
from piriview.batch.geometry import audit_cases, GeometryReadiness
from piriview.batch.models import Definition, SCHEMA_VERSION, encode
from piriview.batch.package import export_dataset_package, open_dataset_package
from piriview.batch.statistics import StatisticsPlan, read_result, job_path
from piriview.batch.storage import BatchStore
from piriview.core.provenance import Attribution
from piriview.core.workspace import WorkspacePresentation
from piriview.navigation.service import NavigationService
from piriview.project.service import prepare_workspace
from test_batch import setup_batch, register, activate, checkpoint
from test_batch_d_structure import independent
from test_batch_e_fields import setup_fields
from test_batch_inference import batch, BatchProcess
from test_file_import import write_nifti
from test_fusion import fusion_pair
from test_import_ui import app, viewer


def _case(kind, tmp_path, fusion_pair):
    if kind.startswith('fusion'):
        c, ids, workspace = fusion_pair
        workspace.commit(description='Reviewed CT/PET pair', confirmed=True)
        definition = Definition(uuid4().hex, 'Integration', Attribution.capture(c.current_user),
                                required_channels=('image',))
        c.batch.attach(c.batch.create(tmp_path / 'fusion.piribatch', definition))
        if kind == 'fusion_masks':
            source = c.imaging.loaded_dataset(ids[0])
            g = source.mpr_geometry
            affine = np.eye(4)
            affine[:3, :3] = np.column_stack((g.column_step, g.row_step, g.slice_step))
            affine[:3, 3] = g.origin
            c.segmentation.create_segment(ids[0], source.shape, affine, 'CT target')
        navigation = NavigationService(); navigation.select_cell(0)
        capture = replace(c.capture_project(WorkspacePresentation()), navigation=navigation.workspace_snapshot())
        case = c.batch.store.write_case(capture,
            user=c.current_user, name=kind, patient_id='group',
            channels={ids[0]: 'image', ids[1]: 'overlay'})
    else:
        c = setup_batch(tmp_path, labels=('Target A',) if kind == 'image_masks' else ())
        case = independent(c, tmp_path) if kind == 'masks' else register(c, tmp_path, 0)
        case = c.batch.store.update_case(case.case_id, name=kind, patient_id='group')
    return c, case


@pytest.mark.parametrize('kind', ('image', 'image_masks', 'fusion', 'fusion_masks', 'masks'))
def test_geometry_and_current_dataset_format_handle_all_batch_item_types(kind, tmp_path, fusion_pair):
    c, case = _case(kind, tmp_path, fusion_pair)
    store = c.batch.store
    original = store.path.read_bytes()
    audit = audit_cases(store, (case.case_id,))
    assert audit.readiness is GeometryReadiness.READY
    document, resolver = store.read_case(case.case_id)
    prepared = prepare_workspace(document, resolver)
    assert len(prepared.segmentation.maps()) == len(case.segmentation_ids)
    assert store.path.read_bytes() == original
    approved = store.review_case(case.case_id, 'ready', c.current_user)
    before = store.path.read_bytes()
    selection = DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE
        if case.segmentation_ids else TargetCompleteness.MISSING)
    path = tmp_path / 'dataset.piridataset.json'
    if kind == 'masks':
        with pytest.raises(ValueError, match='[Ss]egmentation-only.*[Dd]ataset'):
            create_dataset_snapshot(store, (selection,), c.current_user, path, 'integration')
        assert not path.exists() and store.path.read_bytes() == before
        assert not case.bindings and len(document.masks) == 1
        return
    _, snapshot = create_dataset_snapshot(store, (selection,), c.current_user, path, 'integration')
    assert snapshot.metadata['cases'][0]['checkpoint_file_id'] == approved.current.file_id
    assert len(snapshot.metadata['cases'][0]['segmentations']) == len(document.masks)
    destination = tmp_path / 'portable'
    export_dataset_package(path, store, destination, c.current_user)
    package = open_dataset_package(destination)
    assert package.snapshot.content_sha256 == snapshot.content_sha256
    assert store.path.read_bytes() == before


def _job(c, runtime, models, workflows, case_id):
    plan = inference_jobs.InferencePlan('image', workflow_id='generic', workflow_revision=1)
    review = inference_jobs.review_plan(plan, models, workflows)
    return c.batch.create_inference_job((case_id,), plan, review, runtime.configuration(),
                                       trusted=True, hu_confirmed=True)


@pytest.mark.parametrize('state', ('ready', 'finalized'))
def test_prediction_revision_retains_fields_approval_history_and_original_source_bindings(batch, tmp_path, state):
    c, _, runtime, models, workflows, _ = batch
    native = independent(c, tmp_path)
    draft = BatchStructureDraft(c.batch, native.case_id)
    scan = c.scan_import([write_nifti(tmp_path / 'added-image.nii', np.full((3, 4, 5), 9, np.int16))])
    draft.add_image(scan, (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE, reviewed=True),))
    with_image, = draft.commit()
    field = setup_fields(c.batch.store)[0]
    with_fields = c.batch.store.set_case_fields(native.case_id, {field.field_id: 'Positive'},
        user=c.current_user, expected_checkpoint=with_image.current.file_id)
    approved = c.batch.store.review_case(native.case_id, state, c.current_user)
    job = _job(c, runtime, models, workflows, native.case_id)
    result = c.batch.run_inference_job(job, runtime, models, workflows)
    assert result['cases'][0]['status'] == 'awaiting_review', result
    pending, digest = inference.review_candidate(c.batch.store, job, native.case_id)
    accepted = c.batch.accept_inference_case(job, native.case_id,
        reviewed_outputs=tuple(p.output_id for p in pending), expected_candidate_sha256=digest)
    current = c.batch.store.catalogue.case(native.case_id)
    assert current.workflow_state == 'saved' and current.current.file_id != approved.current.file_id
    assert current.current.fields == with_fields.current.fields
    assert current.reviews == approved.reviews and approved.current in current.checkpoints
    assert set(approved.segmentation_ids) < set(current.segmentation_ids)
    old, _ = c.batch.store.read_checkpoint(native.case_id, approved.current.file_id)
    assert len(old.masks) == 1
    c.batch.store.restore_checkpoint(native.case_id, native.current.file_id, user=c.current_user)
    assert not c.batch.store.catalogue.case(native.case_id).bindings
    assert inference.reconcile_accepted(c.batch.store, accepted, accepted['cases'][0])


def test_segmentation_only_inference_and_statistics_fail_without_runtime_or_case_mutation(batch, tmp_path):
    c, _, runtime, models, workflows, _ = batch
    case = independent(c, tmp_path)
    before = c.batch.store.path.read_bytes()
    job = _job(c, runtime, models, workflows, case.case_id)
    result = c.batch.run_inference_job(job, runtime, models, workflows)
    assert result['cases'][0]['status'] == 'failed'
    assert 'source' in result['cases'][0]['reason'].lower()
    assert not BatchProcess.requests
    stats = c.batch.create_statistics_job((case.case_id,), StatisticsPlan(('image',), ('Target',)))
    result = c.batch.run_statistics_job(stats)
    assert result['cases'][0]['status'] == 'failed'
    assert 'source' in result['cases'][0]['reason'].lower()
    assert c.batch.store.path.read_bytes() == before


def test_dataset_rejects_unassociated_native_mask_without_silently_omitting_it(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case = register(c, tmp_path, 0)
    scan = c.scan_import([write_nifti(tmp_path / 'native-mask.nii', np.ones((3, 4, 5), np.uint8))])
    c.commit_import(c.prepare_import(scan,
        (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),),
        replace_workspace=False))
    updated = c.batch.store.write_case(c.capture_project(WorkspacePresentation()),
        user=c.current_user, case_id=case.case_id, name=case.name,
        channels={case.bindings[0].dataset_id: 'image'})
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    before = c.batch.store.path.read_bytes()
    path = tmp_path / 'unsupported.piridataset.json'
    with pytest.raises(ValueError, match='without a saved image association'):
        create_dataset_snapshot(c.batch.store,
            (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE),),
            c.current_user, path, 'integration')
    assert not path.exists() and c.batch.store.path.read_bytes() == before
    document, _ = c.batch.store.read_case(case.case_id)
    assert len(document.masks) == len(updated.segmentation_ids) == 1


def test_fusion_statistics_preserve_explicit_sources_and_export_historical_result(tmp_path, fusion_pair):
    c, case = _case('fusion_masks', tmp_path, fusion_pair)
    activate(c, case)
    mask = c.segmentation.maps()[0]
    c.segmentation.commit((replace(mask, values=np.ones_like(mask.values)),), replace_workspace=True)
    saved = checkpoint(c)
    c.batch.end()
    plan = StatisticsPlan(('image', 'overlay'), ('CT target',), segmentation_name=mask.name,
                          metric_ids=('region_count', 'mean'), automatic_metrics=False)
    job = c.batch.create_statistics_job((case.case_id,), plan)
    record = c.batch.run_statistics_job(job)
    row, = record['cases']
    assert row['status'] == 'succeeded', row
    assert row['checkpoint_file_id'] == saved.current.file_id
    result = read_result(job_path(c.batch.store, job), row)
    assert {s.dataset_id for s in result.spec.sources} == set(case.fusion_pair)
    assert all(m.value > 0 for m in result.metrics if m.metric_id == 'region_count')
    field = setup_fields(c.batch.store)[0]
    c.batch.store.set_case_fields(case.case_id, {field.field_id: 'Positive'},
        user=c.current_user, expected_checkpoint=saved.current.file_id)
    path = tmp_path / 'historical-statistics.zip'
    events = c.batch.export_statistics_job(job, path, 'csv_zip')
    assert events and all(e.freshness_at_export == 'stale' for e in events)
    with ZipFile(path) as archive:
        exported, = json.loads(archive.read('analyses.json'))
        assert exported['result_digest'] == result.result_digest
        assert b'stale' in archive.read('provenance.csv')
    assert read_result(job_path(c.batch.store, job), row) == result


def _legacy(store):
    payload = json.loads(encode(store.catalogue))
    payload['schema_version'] = 3
    payload['definition'].pop('case_fields')
    for case in payload['cases']:
        for key in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility',
                    'comments', 'case_field_ids'):
            case.pop(key)
        case['annotators'], case['reviewers'] = [], []
        case['workflow_state'] = 'approved' if case['workflow_state'] == 'finalized' else 'saved'
        for record in case['reviews']:
            if record['action'] == 'finalized':
                record['action'] = 'approved'
        for cp in case['checkpoints']:
            cp.pop('bindings'); cp.pop('fields')
    store.path.write_text(json.dumps(payload))
    return store.path.read_bytes()


def test_legacy_first_explicit_noop_save_upgrades_with_backup_and_preserves_approval(tmp_path, monkeypatch):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'finalized', c.current_user)
    path = c.batch.store.path
    original = _legacy(c.batch.store)
    c.batch.attach(BatchStore.open(path, user=c.current_user))
    migrated = c.batch.store.catalogue.case(case.case_id)
    activate(c, migrated)
    assert path.read_bytes() == original
    from piriview.batch import storage
    def fail_publish(*args, **kwargs):
        raise OSError('catalogue write failed')
    with monkeypatch.context() as failing:
        failing.setattr(storage, 'atomic_write', fail_publish)
        with pytest.raises(OSError, match='catalogue write failed'):
            checkpoint(c)
    assert path.read_bytes() == original
    assert c.batch.store.catalogue.case(case.case_id) == migrated
    assert c.batch.store.legacy_schema == 3
    saved = checkpoint(c)
    assert json.loads(path.read_bytes())['schema_version'] == SCHEMA_VERSION
    assert path.with_name(path.name + '.schema3.bak').read_bytes() == original
    assert saved.current == migrated.current and saved.workflow_state == 'ready'
    assert saved.reviews == migrated.reviews and saved.segmentation_ids == case.segmentation_ids
    reopened = BatchStore.open(path, user=c.current_user)
    document, resolver = reopened.read_case(case.case_id)
    assert len(document.masks) == len(case.segmentation_ids)
    prepare_workspace(document, resolver)


def test_review_save_upgrades_clean_legacy_case_without_an_annotation_revision(viewer, tmp_path, monkeypatch):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    original = _legacy(c.batch.store)
    store = BatchStore.open(c.batch.store.path, user=c.current_user)
    viewer.controller.batch.attach(store)
    store = viewer.controller.batch.store
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    assert viewer.batch_actions.start(case.case_id)
    assert store.path.read_bytes() == original
    assert viewer.batch_actions.save()
    assert store.legacy_schema is None
    assert store.catalogue.case(case.case_id).current.file_id == case.current.file_id
    assert store.path.with_name(store.path.name + '.schema3.bak').read_bytes() == original
