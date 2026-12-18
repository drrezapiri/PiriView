"""Manual-only cohort ownership, immutable checkpoints and transactional recovery."""
from dataclasses import replace
from hashlib import sha256
from threading import Event
from uuid import uuid4
import json
import shutil

import numpy as np
import pytest
import pydicom
from pydicom.uid import generate_uid

from piriview.app.batch import DirectCaseSpec, suggested_case_identity
from piriview.app.importing import ImportChoice, ImportRole
from piriview.ai.contracts import DatasetSnapshot, TargetCompleteness, TargetRole, decode_record
from piriview.ai.contracts.common import canonical_json
from piriview.batch.dataset import (DatasetCaseSelection, create_dataset_snapshot,
    load_dataset_snapshot, match_dataset_snapshots, verify_dataset_snapshot)
from piriview.batch.package import export_dataset_package, open_dataset_package
from piriview.batch.models import Catalogue, Definition, SCHEMA_VERSION, decode, encode
from piriview.batch.storage import BatchStore, mutation_lock
from piriview.core.provenance import Attribution
from piriview.core.workspace import WorkspacePresentation
from piriview.project.serializer import ProjectSerializer
from piriview.segmentation.training_export import export_training_pair
from test_file_import import controller, open_images, write_nifti
from test_project import rich_workspace
from test_measurements import draw
from test_pixel_loading import _write_grayscale_dicom
from test_segment_editing import stroke


def setup_batch(tmp_path, *, labels=('Target A', 'Target B'), channels=('image',), coverage_requirement=''):
    c = controller()
    definition = Definition(uuid4().hex, 'Manual study', Attribution.capture(c.current_user),
                            'Draw on original images', labels, channels, coverage_requirement)
    c.batch.attach(c.batch.create(tmp_path / 'study.piribatch', definition))
    return c


def test_multiple_reviewed_pairs_stay_isolated_and_roundtrip(tmp_path):
    c = setup_batch(tmp_path, labels=())
    paths = []
    for number in (1, 2):
        paths.extend((write_nifti(tmp_path / f'case{number}_image.nii',
                                  np.arange(60, dtype=np.int16).reshape(3, 4, 5) + number),
                      write_nifti(tmp_path / f'case{number}_mask.nii',
                                  np.full((3, 4, 5), number, dtype=np.uint8))))
    scan = c.scan_import(paths)
    choices, specs = [], []
    for number in (1, 2):
        image = next(item for item in scan.candidates if item.name == f'case{number}_image.nii')
        mask = next(item for item in scan.candidates if item.name == f'case{number}_mask.nii')
        choices.extend((ImportChoice(image.key, ImportRole.IMAGE, reviewed=True),
                        ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True)))
        specs.append(DirectCaseSpec(image.key, f'Pair {number}', f'Patient {number}'))
    stamp = c.project_stamp()
    added = c.batch.add_associated_cases(scan, choices, specs)
    assert c.project_stamp() == stamp
    assert len(added) == 2
    for number, case in enumerate(added, 1):
        document, _ = c.batch.read_case(case.case_id)
        assert len(document.series) == len(document.masks) == 1
        assert np.all(document.masks[0].values == number)
        assert document.masks[0].target_dataset_id == document.series[0].descriptor.dataset_id
        assert case.name == f'Pair {number}'
    with pytest.raises(ValueError, match='unique name'):
        c.batch.add_associated_cases(scan, choices, specs)
    assert len(c.batch.store.catalogue.cases) == 2


def test_multiple_pairs_reject_unresolved_reference_before_any_write(tmp_path):
    c = setup_batch(tmp_path, labels=())
    scan = c.scan_import([write_nifti(tmp_path / 'image.nii'), write_nifti(tmp_path / 'mask.nii')])
    image, mask = scan.candidates
    choices = (ImportChoice(image.key, ImportRole.IMAGE, reviewed=True),
               ImportChoice(mask.key, ImportRole.SEGMENTATION, None, True))
    with pytest.raises(ValueError, match='reference one included'):
        c.batch.add_associated_cases(scan, choices, (DirectCaseSpec(image.key, 'No write'),))
    assert not c.batch.store.catalogue.cases


def register(c, tmp_path, index, *, presentation=None):
    data = np.arange(60, dtype=np.int16).reshape(3, 4, 5) + index * 100
    descriptor = open_images(c, [write_nifti(tmp_path / f'case-{index}.nii', data)], replace_workspace=True).descriptors[0]
    c.assign_series_to_cell(descriptor.dataset_id, cell_id=0)
    capture, target = c.batch.registration_capture(presentation or WorkspacePresentation(), descriptor.dataset_id)
    case = c.batch.add_case(capture, name=f'Case {index}', patient_id=f'Patient {index}',
                           channels={descriptor.dataset_id: 'image'}, target_map_id=target)
    return case


def activate(c, case):
    stamp, digest = c.project_stamp(), c.batch.store.digest
    document, resolver = c.batch.read_case(case.case_id)
    prepared = c.batch.prepare(case.case_id, document, resolver)
    c.batch.activate(case.case_id, prepared, stamp, digest)
    return prepared


def checkpoint(c, **metadata):
    return c.batch.save(c.batch.save_capture(WorkspacePresentation()), notes=metadata.get('notes', ''),
                        coverage=metadata.get('coverage', ''), cancel=metadata.get('cancel'))


def test_three_manual_cases_roundtrip_and_stable_live_owners(tmp_path):
    c = setup_batch(tmp_path)
    cases = [register(c, tmp_path, i) for i in range(3)]
    owners = (c.imaging, c.segmentation, c.measurements, c.navigation, c.three_d, c.statistics)
    activate(c, cases[0])
    item = c.segmentation.get(cases[0].target_map_id)
    assert [label.name for label in item.labels] == ['Target A', 'Target B']
    c.segmentation.select((item.segmentation_id, 2))
    stroke(c, [(1., 1.)])
    values = c.segmentation.get(item.segmentation_id).values.copy()
    assert np.any(values == 2)
    c.segmentation.history()
    assert not np.any(c.segmentation.get(item.segmentation_id).values)
    c.segmentation.history(True)
    np.testing.assert_array_equal(c.segmentation.get(item.segmentation_id).values, values)
    c.set_slice(0, 2)
    measurement = draw(c, 0, (1, 1), (2, 2))
    expected_nav = c.navigation.workspace_snapshot()
    saved = checkpoint(c, notes='Partial annotation', coverage='Only upper slices inspected')
    assert saved.status == 'Saved'
    assert len(saved.checkpoints) == 2
    assert all(c.batch.store.checkpoint_path(saved.case_id, cp.file_id).is_file() for cp in saved.checkpoints)
    activate(c, cases[1])
    assert not np.any(c.segmentation.maps()[0].values)
    assert not c.measurements.records()
    assert len(c.series_catalog()) == 1
    checkpoint(c)
    activate(c, cases[2])
    checkpoint(c)
    c.batch.end()
    assert c.projects.path is None
    restored = controller()
    restored.batch.attach(BatchStore.open(tmp_path / 'study.piribatch'))
    assert restored.batch.store.catalogue.resume_case_id == cases[2].case_id
    activate(restored, cases[0])
    assert restored.navigation.workspace_snapshot() == expected_nav
    assert restored.measurements.records() == (measurement,)
    assert not restored.segmentation.can_undo and not restored.measurements.can_undo
    np.testing.assert_array_equal(restored.segmentation.get(saved.target_map_id).values, values)
    assert restored.batch.store.catalogue.case(saved.case_id).current.notes == 'Partial annotation'
    assert restored.segmentation.get(saved.target_map_id).labels[1].created_by == item.labels[1].created_by
    assert owners == (c.imaging, c.segmentation, c.measurements, c.navigation, c.three_d, c.statistics)


def test_registration_stages_template_without_editing_live_workspace(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    assert not c.segmentation.maps()
    assert case.status == 'Saved'
    assert case.target_map_id
    assert decode(encode(c.batch.store.catalogue)) == c.batch.store.catalogue


@pytest.mark.parametrize('failure', ['manifest', 'checkpoint', 'cancel'])
def test_failed_save_retains_manifest_and_live_state(tmp_path, monkeypatch, failure):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    c.segmentation.select((case.target_map_id, 1))
    stroke(c, [(1., 1.)])
    raw = c.batch.store.path.read_bytes()
    before = c.project_stamp()
    event = Event()
    if failure == 'manifest':
        def fail(*args):
            raise OSError('disk full')
        monkeypatch.setattr('piriview.batch.storage.atomic_write', fail)
    elif failure == 'checkpoint':
        def fail(*args):
            raise OSError('checkpoint failed')
        monkeypatch.setattr(ProjectSerializer, 'save', fail)
    else:
        event.set()
    with pytest.raises((ValueError, OSError)):
        checkpoint(c, cancel=event)
    assert c.batch.store.path.read_bytes() == raw
    assert c.project_stamp() == before
    assert c.batch.active_case_id == case.case_id
    assert BatchStore.open(c.batch.store.path).catalogue == c.batch.store.catalogue


def test_cancellation_after_case_write_never_adopts_orphan(tmp_path, monkeypatch):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    c.segmentation.select((case.target_map_id, 1))
    stroke(c, [(1., 1.)])
    event = Event()
    from piriview.batch import storage
    real = storage.save_workspace
    def cancelled(capture, path):
        result = real(capture, path)
        event.set()
        return result
    monkeypatch.setattr(storage, 'save_workspace', cancelled)
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='cancelled'):
        checkpoint(c, cancel=event)
    assert c.batch.store.path.read_bytes() == before
    assert len(list(c.batch.store.data_root.rglob('*.piriview'))) == 2
    assert len(BatchStore.open(c.batch.store.path).catalogue.case(case.case_id).checkpoints) == 1


def test_missing_changed_sources_and_checkpoint_preserve_active_case(tmp_path):
    c = setup_batch(tmp_path)
    first, second = (register(c, tmp_path, i) for i in range(2))
    activate(c, first)
    checkpoint(c)
    before = c.project_stamp()
    source = tmp_path / 'case-1.nii'
    moved = tmp_path / 'moved.nii'
    source.rename(moved)
    document, resolver = c.batch.read_case(second.case_id)
    with pytest.raises(ValueError):
        c.batch.prepare(second.case_id, document, resolver)
    assert c.project_stamp() == before
    assert c.batch.active_case_id == first.case_id
    resolver.locate(document.sources[0].key, moved)
    prepared = c.batch.prepare(second.case_id, document, resolver)
    c.batch.activate(second.case_id, prepared, before, c.batch.store.digest)
    checkpoint(c)  # relocated original path is now durable, content identity unchanged
    path = c.batch.store.case_path(first.case_id)
    path.write_bytes(b'corrupt fixture')
    with pytest.raises(ValueError, match='changed'):
        c.batch.read_case(first.case_id)
    assert c.batch.active_case_id == second.case_id


@pytest.mark.parametrize('failure', ['stamp', 'barrier', 'cursor'])
def test_activation_veto_is_transactional(tmp_path, monkeypatch, failure):
    c = setup_batch(tmp_path)
    first, second = (register(c, tmp_path, i) for i in range(2))
    activate(c, first)
    document, resolver = c.batch.read_case(second.case_id)
    prepared = c.batch.prepare(second.case_id, document, resolver)
    stamp, digest = c.project_stamp(), c.batch.store.digest
    if failure == 'stamp':
        c.set_slice(0, 1)
    elif failure == 'barrier':
        def veto():
            raise ValueError('worker still stopping')
        c.imaging.add_catalog_barrier(veto)
    else:
        def fail(*args):
            raise OSError('cursor write failed')
        monkeypatch.setattr('piriview.batch.storage.atomic_write', fail)
    before = c.project_stamp()
    raw = c.batch.store.path.read_bytes()
    with pytest.raises((ValueError, OSError)):
        c.batch.activate(second.case_id, prepared, stamp, digest)
    assert c.project_stamp() == before
    assert c.batch.store.path.read_bytes() == raw
    assert c.batch.active_case_id == first.case_id


def test_required_channels_duplicate_original_and_competing_writers(tmp_path):
    c = setup_batch(tmp_path, channels=('CT', 'PET'))
    with pytest.raises(ValueError, match='required'):
        register(c, tmp_path, 0)
    assert not c.batch.store.catalogue.cases
    c.batch.attach(c.batch.create(tmp_path / 'other.piribatch', replace(c.batch.store.catalogue.definition, required_channels=('image',))))
    case = register(c, tmp_path, 0)
    stale = BatchStore.open(c.batch.store.path)
    with pytest.raises(ValueError, match='Duplicate'):
        register(c, tmp_path, 0)
    c.batch.store.set_resume(case.case_id)
    with pytest.raises(ValueError, match='another process'):
        stale.set_resume(case.case_id)
    with mutation_lock(c.batch.store.lock_path):
        with pytest.raises(ValueError, match='Another local process'):
            c.batch.store.set_resume(case.case_id)


@pytest.mark.parametrize('change', ['version', 'traversal', 'duplicate_key', 'unknown', 'bad_resume'])
def test_malformed_catalogues_fail_closed(tmp_path, change):
    c = setup_batch(tmp_path)
    register(c, tmp_path, 0)
    raw = encode(c.batch.store.catalogue)
    payload = json.loads(raw)
    if change == 'version':
        payload['schema_version'] = 200
    elif change == 'traversal':
        payload['cases'][0]['checkpoints'][0]['file_id'] = '../../escape'
    elif change == 'unknown':
        payload['surprise'] = True
    elif change == 'bad_resume':
        payload['resume_case_id'] = uuid4().hex
    else:
        key = f'"schema_version": {SCHEMA_VERSION}'.encode()
        with pytest.raises(ValueError, match='Duplicate'):
            decode(raw.replace(key, key + b', ' + key, 1))
        return
    with pytest.raises(ValueError):
        decode(json.dumps(payload).encode())


def test_active_case_blocks_ordinary_workspace_replacement(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    capture = c.capture_project(WorkspacePresentation())
    with pytest.raises(ValueError, match='End Batch'):
        c.save_project(capture, c.batch.store.case_path(case.case_id))
    with pytest.raises(ValueError, match='End Batch'):
        open_images(c, [tmp_path / 'case-0.nii'], replace_workspace=True)
    document, resolver = c.batch.read_case(case.case_id)
    with pytest.raises(ValueError, match='End Batch'):
        c.commit_project(c.prepare_project(document, resolver), 'other.piriview', c.project_stamp())
    checkpoint(c)
    c.batch.end()
    with pytest.raises(ValueError, match='immutable'):
        c.save_project(c.capture_project(WorkspacePresentation()), c.batch.store.case_path(case.case_id))
    c.save_project(c.capture_project(WorkspacePresentation()), tmp_path / 'standalone.piriview')


def test_reorder_and_catalogue_move_preserve_stable_identities(tmp_path):
    c = setup_batch(tmp_path)
    first, second = (register(c, tmp_path, i) for i in range(2))
    c.batch.store.set_resume(first.case_id)
    c.batch.store.reorder(second.case_id, -1)
    moved = tmp_path / 'moved'
    moved.mkdir()
    shutil.copytree(c.batch.store.data_root.parent, moved / c.batch.store.data_root.parent.name)
    shutil.copy2(c.batch.store.path, moved / c.batch.store.path.name)
    reopened = BatchStore.open(moved / c.batch.store.path.name, user=c.current_user)
    assert reopened.catalogue.cases == (second, first)
    assert reopened.catalogue.resume_case_id == first.case_id
    assert not reopened.read_case(first.case_id)[1].unresolved()


def test_explicit_review_order_is_complete_atomic_and_noop_safe(tmp_path):
    c = setup_batch(tmp_path)
    cases = tuple(register(c, tmp_path, i) for i in range(3))
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='every case exactly once'):
        c.batch.store.set_order((cases[1].case_id, cases[0].case_id))
    assert c.batch.store.path.read_bytes() == before
    c.batch.store.set_order((cases[2].case_id, cases[0].case_id, cases[1].case_id))
    assert tuple(case.case_id for case in c.batch.store.catalogue.cases) == (
        cases[2].case_id, cases[0].case_id, cases[1].case_id)
    revision = c.batch.store.catalogue.revision
    c.batch.store.set_order(tuple(case.case_id for case in c.batch.store.catalogue.cases))
    assert c.batch.store.catalogue.revision == revision


def test_wrong_case_preparation_and_stale_catalogue_are_rejected(tmp_path):
    c = setup_batch(tmp_path)
    first, second = (register(c, tmp_path, i) for i in range(2))
    document, resolver = c.batch.read_case(first.case_id)
    with pytest.raises(ValueError, match='channel|selected case'):
        c.batch.prepare(second.case_id, document, resolver)
    prepared = c.batch.prepare(first.case_id, document, resolver)
    with pytest.raises(ValueError, match='selected case'):
        c.batch.activate(second.case_id, prepared, c.project_stamp(), c.batch.store.digest)
    c.batch.store.reorder(second.case_id, -1)
    with pytest.raises(ValueError, match='changed'):
        c.batch.activate(first.case_id, prepared, c.project_stamp(), c.batch.store.digest)


def test_managed_symlink_is_rejected(tmp_path):
    c = setup_batch(tmp_path)
    root = c.batch.store.data_root.parent
    outside = tmp_path / 'outside'
    outside.mkdir()
    try:
        root.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('Platform does not permit symbolic links')
    with pytest.raises(ValueError, match='escapes'):
        register(c, tmp_path, 0)
    assert not list(outside.iterdir())


def test_case_embeds_existing_dicom_fusion_and_imported_masks(rich_workspace, tmp_path):
    c, ids, recipe, presentation = rich_workspace
    definition = Definition(uuid4().hex, 'Multichannel', Attribution.capture(c.current_user), required_channels=('CT', 'PET'))
    c.batch.attach(c.batch.create(tmp_path / 'multi.piribatch', definition))
    before = c.segmentation.maps()
    capture, target = c.batch.registration_capture(presentation, ids[0])
    case = c.batch.add_case(capture, name='Pair', channels=dict(zip(ids, ('CT', 'PET'))), target_map_id=target)
    activate(c, case)
    assert c.segmentation.maps()[0].labels == before[0].labels
    np.testing.assert_array_equal(c.segmentation.maps()[0].values, before[0].values)
    assert c.imaging.coordinate_link(*ids) is not None
    assert c.series_catalog()[-1].dataset_id == recipe.dataset_id


def test_definition_cannot_silently_reinterpret_case_labels(tmp_path):
    c = setup_batch(tmp_path)
    register(c, tmp_path, 0)
    payload = json.loads(encode(c.batch.store.catalogue))
    payload['definition']['labels'].reverse()
    with pytest.raises(ValueError, match='reinterpreted'):
        decode(json.dumps(payload).encode())


def test_unfinished_measurement_blocks_checkpoint_without_discard(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    c.measurement_tools.begin(0, 1, 1)
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Finish or cancel'):
        checkpoint(c)
    assert c.measurements.draft is not None
    assert c.batch.store.path.read_bytes() == before
    c.measurement_tools.cancel()
    checkpoint(c)


def test_unfinished_brush_blocks_checkpoint_without_discard(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    c.segment_tools.gesture(0, 'begin', (1., 1.), .51, False, None)
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Finish or cancel'):
        checkpoint(c)
    assert c.segmentation.stroke is not None
    assert c.batch.store.path.read_bytes() == before
    c.segmentation.cancel_stroke()
    checkpoint(c)


def test_duplicate_source_under_a_different_path_and_name_is_not_a_new_case(tmp_path):
    c = setup_batch(tmp_path)
    register(c, tmp_path, 0)
    copied = tmp_path / 'copy.nii'
    shutil.copy2(tmp_path / 'case-0.nii', copied)
    descriptor = open_images(c, [copied], replace_workspace=True).descriptors[0]
    c.assign_series_to_cell(descriptor.dataset_id, cell_id=0)
    capture, target = c.batch.registration_capture(WorkspacePresentation(), descriptor.dataset_id)
    with pytest.raises(ValueError, match='Duplicate source content'):
        c.batch.add_case(capture, name='Different case name', channels={descriptor.dataset_id: 'image'}, target_map_id=target)
    assert len(c.batch.store.catalogue.cases) == 1


def test_changed_original_bytes_cannot_be_saved_over_a_bound_case(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    raw = c.batch.store.path.read_bytes()
    before = c.project_stamp()
    write_nifti(tmp_path / 'case-0.nii', np.full((3, 4, 5), 200, dtype=np.int16))
    with pytest.raises(ValueError):
        checkpoint(c)
    assert c.project_stamp() == before
    assert c.batch.store.path.read_bytes() == raw
    assert c.batch.active_case_id == case.case_id


def test_direct_file_cases_are_built_sequentially_without_replacing_live_viewer(tmp_path):
    c = setup_batch(tmp_path)
    live = write_nifti(tmp_path / 'live.nii', np.full((3, 4, 5), 900, dtype=np.int16))
    live_id = open_images(c, [live]).descriptors[0].dataset_id
    c.assign_series_to_cell(live_id, cell_id=0)
    before = c.project_stamp()
    paths = [write_nifti(tmp_path / f'direct-{i}.nii', np.full((3, 4, 5), i, dtype=np.int16)) for i in range(2)]
    scan = c.scan_import(paths)
    specs = tuple(DirectCaseSpec(item.key, f'Named case {index}', f'Group {index}')
                  for index, item in enumerate(scan.candidates))
    added = c.batch.add_direct_cases(scan, specs)
    assert [case.name for case in added] == ['Named case 0', 'Named case 1']
    assert [case.patient_id for case in added] == ['Group 0', 'Group 1']
    assert c.project_stamp() == before
    assert c.navigation.context(0)['dataset_id'] == live_id
    activate(c, added[1])
    assert c.series_catalog()[0].dataset_id == scan.candidates[1].key


def test_file_case_identity_strips_medical_extension_and_nnunet_channel(tmp_path):
    c = setup_batch(tmp_path)
    path = write_nifti(tmp_path / 'Demo_CT-X0083_0000.nii.gz')
    candidate = c.scan_import([path]).candidates[0]
    assert suggested_case_identity(candidate) == ('Demo_CT-X0083', 'Demo_CT-X0083')


def test_dicom_case_identity_uses_patient_and_series_metadata(tmp_path):
    path = tmp_path / 'slice.dcm'
    _write_grayscale_dicom(path, np.zeros((4, 5), dtype=np.int16), sop_uid=generate_uid(),
                           series_uid=generate_uid(), study_uid=generate_uid())
    dataset = pydicom.dcmread(path)
    dataset.PatientID = 'P-1042'
    dataset.SeriesNumber = 7
    dataset.save_as(path, enforce_file_format=True)
    candidate = setup_batch(tmp_path).scan_import([path]).candidates[0]
    assert suggested_case_identity(candidate) == ('P-1042 — Synthetic CT 7', 'P-1042')


def test_direct_add_requires_one_channel_and_preserves_catalogue_on_rejection(tmp_path):
    c = setup_batch(tmp_path, channels=('CT', 'PET'))
    path = write_nifti(tmp_path / 'direct.nii')
    scan = c.scan_import([path])
    with pytest.raises(ValueError, match='one-channel'):
        c.batch.add_direct_cases(scan, (DirectCaseSpec(scan.candidates[0].key, 'Case'),))
    assert not c.batch.store.catalogue.cases


def test_associated_case_import_reuses_open_pairing_without_replacing_live_workspace(tmp_path):
    c = setup_batch(tmp_path)
    live = write_nifti(tmp_path / 'live.nii', np.full((3, 4, 5), 900, dtype=np.int16))
    live_id = open_images(c, [live]).descriptors[0].dataset_id
    c.assign_series_to_cell(live_id, cell_id=0)
    before = c.project_stamp()
    image = write_nifti(tmp_path / 'Case-21_CT.nii')
    first = write_nifti(tmp_path / 'Case-21_mask-a.nii', np.pad(np.ones((1, 2, 3), dtype=np.uint8), ((1, 1), (1, 1), (1, 1))))
    second = write_nifti(tmp_path / 'Case-21_mask-b.nii', np.full((3, 4, 5), 2, dtype=np.uint8))
    scan = c.scan_import([image, first, second])
    image_item = next(item for item in scan.candidates if item.name.startswith('Case-21_CT'))
    masks = tuple(item for item in scan.candidates if item.key != image_item.key)
    choices = (ImportChoice(image_item.key, ImportRole.IMAGE, reviewed=True),
               *(ImportChoice(item.key, ImportRole.SEGMENTATION, image_item.key, True) for item in masks))
    case = c.batch.add_associated_case(scan, choices, name='Associated case', patient_id='Patient 21')
    assert c.project_stamp() == before
    assert c.navigation.context(0)['dataset_id'] == live_id
    activate(c, case)
    imported = tuple(mask for mask in c.segmentation.maps() if mask.source_path)
    assert len(imported) == 2
    assert all(mask.target_dataset_id == image_item.key for mask in imported)
    assert all(mask.image_associations[0].target_dataset_id == image_item.key for mask in imported)


def test_associated_case_import_rejects_independent_or_multiple_images(tmp_path):
    c = setup_batch(tmp_path)
    paths = [write_nifti(tmp_path / f'image-{index}.nii') for index in range(2)]
    mask = write_nifti(tmp_path / 'mask.nii', np.ones((3, 4, 5), dtype=np.uint8))
    scan = c.scan_import([*paths, mask])
    first, second, mask_item = scan.candidates
    with pytest.raises(ValueError, match='exactly one image'):
        c.batch.add_associated_case(scan, (
            ImportChoice(first.key, ImportRole.IMAGE), ImportChoice(second.key, ImportRole.IMAGE),
            ImportChoice(mask_item.key, ImportRole.SEGMENTATION, first.key, True)), name='Bad')
    choices = (ImportChoice(first.key, ImportRole.IMAGE), ImportChoice(second.key, ImportRole.IGNORE),
               ImportChoice(mask_item.key, ImportRole.SEGMENTATION, '', True))
    with pytest.raises(ValueError, match='case image'):
        c.batch.add_associated_case(scan, choices, name='Bad')
    assert not c.batch.store.catalogue.cases


def test_dataset_snapshot_freezes_exact_finalized_checkpoints_and_survives_later_edits(tmp_path):
    c = setup_batch(tmp_path)
    first, second = (register(c, tmp_path, index) for index in range(2))
    c.batch.store.review_case(first.case_id, 'ready', c.current_user)
    c.batch.store.review_case(second.case_id, 'ready', c.current_user)
    c.batch.store.review_case(second.case_id, 'finalized', c.current_user)
    destination = tmp_path / 'frozen.piridataset.json'
    selections = tuple(DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE,
                                             TargetRole.REFERENCE) for case in (first, second))
    path, snapshot = create_dataset_snapshot(c.batch.store, selections, c.current_user,
                                             destination, 'manual-study-v1', 'Manual study v1')
    raw = path.read_bytes()
    assert isinstance(snapshot, DatasetSnapshot)
    assert decode_record(raw) == snapshot
    assert len(snapshot.cases) == 2
    assert snapshot.split == snapshot.split.__class__((), (), ())
    assert snapshot.metadata['source_policy'] == 'reference'
    assert all(case.targets['labels'].completeness is TargetCompleteness.COMPLETE_NEGATIVE
               for case in snapshot.cases)
    assert verify_dataset_snapshot(path, c.batch.store) == snapshot

    activate(c, first)
    stroke(c, [(1., 1.)])
    checkpoint(c)
    c.batch.end()
    assert path.read_bytes() == raw
    assert verify_dataset_snapshot(path, c.batch.store) == snapshot


def test_dataset_snapshot_detects_completeness_group_and_changed_references(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    negative = (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE),)
    positive = (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE),)
    with pytest.raises(ValueError, match='target present'):
        create_dataset_snapshot(c.batch.store, positive, c.current_user,
                                tmp_path / 'false-positive.piridataset.json', 'dataset-v1')
    with pytest.raises(FileExistsError, match='immutable'):
        existing = tmp_path / 'exists.piridataset.json'
        existing.write_text('retained')
        create_dataset_snapshot(c.batch.store, negative, c.current_user, existing, 'dataset-v1')
    changed = replace(c.batch.store.catalogue.case(case.case_id), patient_id='')
    c.batch.store.catalogue = replace(c.batch.store.catalogue,
        cases=(changed,), revision=c.batch.store.catalogue.revision + 1)
    with pytest.raises(ValueError, match='Patient / group'):
        create_dataset_snapshot(c.batch.store, negative, c.current_user,
                                tmp_path / 'missing-group.piridataset.json', 'dataset-v1')
    c.batch.store = BatchStore.open(tmp_path / 'study.piribatch')
    write_nifti(tmp_path / 'case-0.nii', np.full((3, 4, 5), 123, dtype=np.int16))
    with pytest.raises(ValueError, match='changed original images'):
        create_dataset_snapshot(c.batch.store, negative, c.current_user,
                                tmp_path / 'changed.piridataset.json', 'dataset-v1')


def test_portable_dataset_copies_and_verifies_exact_frozen_files(tmp_path):
    c = setup_batch(tmp_path)
    cases = tuple(register(c, tmp_path, index) for index in range(2))
    c.batch.store.review_cases(tuple(case.case_id for case in cases), 'ready', c.current_user)
    selections = tuple(DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE)
                       for case in cases)
    snapshot_path, snapshot = create_dataset_snapshot(c.batch.store, selections, c.current_user,
        tmp_path / 'portable-source.piridataset.json', 'portable-study-v1')
    package = export_dataset_package(snapshot_path, c.batch.store,
                                     tmp_path / 'portable-study-v1.piridataset', c.current_user)
    assert package.snapshot == snapshot
    assert len(package.cases) == 2
    assert all(case.checkpoint_path.is_file() and case.source_paths for case in package.cases)
    assert load_dataset_snapshot(package.snapshot_path) == snapshot
    assert len(match_dataset_snapshots(snapshot, package.snapshot).matches) == 2
    assert (package.root / 'manifest.json').is_file()
    assert (package.root / 'dataset.piridataset.json').is_file()
    for case in cases:
        root = package.root / 'cases' / case.case_id
        assert (root / 'case.json').is_file()
        assert (root / 'checkpoint.piriview').is_file()
        assert tuple((root / 'originals').iterdir())

    # The portable copy remains usable after the external originals disappear.
    for index in range(2):
        (tmp_path / f'case-{index}.nii').unlink()
    assert open_dataset_package(package.root).snapshot == snapshot
    source = package.cases[0].source_paths[0][1]
    source.write_bytes(source.read_bytes() + b'tampered')
    with pytest.raises(ValueError, match='missing or changed'):
        open_dataset_package(package.root)


def test_portable_dataset_rejects_extra_files_and_existing_destination(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    snapshot_path, _ = create_dataset_snapshot(c.batch.store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE),), c.current_user,
        tmp_path / 'source.piridataset.json', 'dataset-v1')
    destination = tmp_path / 'dataset-v1.piridataset'
    export_dataset_package(snapshot_path, c.batch.store, destination, c.current_user)
    with pytest.raises(FileExistsError, match='immutable'):
        export_dataset_package(snapshot_path, c.batch.store, destination, c.current_user)
    (destination / 'unexpected.txt').write_text('not declared')
    with pytest.raises(ValueError, match='unexpected'):
        open_dataset_package(destination)


def test_portable_dataset_rejects_unsafe_paths_and_cleans_cancelled_export(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    snapshot_path, _ = create_dataset_snapshot(c.batch.store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE),), c.current_user,
        tmp_path / 'source.piridataset.json', 'dataset-v1')
    cancelled = Event(); cancelled.set()
    destination = tmp_path / 'cancelled.piridataset'
    with pytest.raises(ValueError, match='cancelled'):
        export_dataset_package(snapshot_path, c.batch.store, destination, c.current_user, cancelled)
    assert not destination.exists()

    package = export_dataset_package(snapshot_path, c.batch.store,
                                     tmp_path / 'safe.piridataset', c.current_user)
    manifest_path = package.root / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['files'][0]['path'] = '../escape.piridataset.json'
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='unsafe path'):
        open_dataset_package(package.root)


def test_portable_dataset_reader_keeps_schema_one_compatibility(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    snapshot_path, snapshot = create_dataset_snapshot(c.batch.store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE),), c.current_user,
        tmp_path / 'source.piridataset.json', 'legacy-compatible')
    package = export_dataset_package(snapshot_path, c.batch.store,
                                     tmp_path / 'legacy-compatible.piridataset', c.current_user)
    manifest_path = package.root / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['schema_version'] = 1
    for item in manifest['cases']:
        (package.root / item.pop('case_record')).unlink()
        item.pop('case_record_sha256')
    manifest['files'] = [item for item in manifest['files'] if item['kind'] != 'case_record']
    manifest_path.unlink()
    (package.root / 'package.json').write_text(json.dumps(manifest))
    assert open_dataset_package(package.root).snapshot == snapshot


def test_controller_creates_portable_dataset_without_retained_interim_snapshot(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    selection = (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE),)
    destination = tmp_path / 'one-step.piridataset'
    package = c.batch.create_portable_dataset(selection, destination, 'one-step')
    assert package.root == destination.resolve()
    assert package.snapshot_path == destination / 'dataset.piridataset.json'
    assert not tuple(tmp_path.glob('.piriview-snapshot-*'))


def test_dataset_matching_uses_unique_exact_input_identity_not_filenames(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    _path, snapshot = create_dataset_snapshot(c.batch.store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE),), c.current_user,
        tmp_path / 'source.piridataset.json', 'dataset-v1')
    renamed_case = replace(snapshot.cases[0], case_id='same-input-different-case')
    body = {'dataset_id': snapshot.dataset_id, 'revision': snapshot.revision,
            'cases': [renamed_case.to_dict()], 'metadata': snapshot.metadata}
    renamed = replace(snapshot, cases=(renamed_case,),
                      content_sha256=sha256(canonical_json(body)).hexdigest())
    result = match_dataset_snapshots(snapshot, renamed)
    assert tuple((item.left_case_id, item.right_case_id) for item in result.matches) == (
        (snapshot.cases[0].case_id, renamed_case.case_id),)
    assert not result.left_only and not result.right_only and not result.incompatible


def test_paired_training_manifest_import_uses_reviewed_open_association(tmp_path):
    c = setup_batch(tmp_path)
    image = write_nifti(tmp_path / 'source-image.nii', np.arange(60, dtype=np.int16).reshape(3, 4, 5))
    mask = write_nifti(tmp_path / 'source-mask.nii', np.ones((3, 4, 5), dtype=np.uint8))
    scan = c.scan_import((image, mask))
    image_item = next(item for item in scan.candidates if item.name.startswith('source-image'))
    mask_item = next(item for item in scan.candidates if item.key != image_item.key)
    choices = (ImportChoice(image_item.key, ImportRole.IMAGE, reviewed=True),
               ImportChoice(mask_item.key, ImportRole.SEGMENTATION, image_item.key, True))
    c.commit_import(c.prepare_import(scan, choices, replace_workspace=True))
    c.assign_series_to_cell(image_item.key, cell_id=0)
    c.segmentation.select((c.segmentation.maps()[0].segmentation_id, 1))
    pair = c.segment_tools.prepare_training_pair(0, c.segmentation.selected)
    exported = export_training_pair(pair, tmp_path, 'paired_case')
    manifest = exported / 'paired_case_manifest.json'
    case = c.batch.import_training_pair(manifest, name='Imported training pair', patient_id='Group 4')
    assert case.name == 'Imported training pair' and case.patient_id == 'Group 4'
    document = ProjectSerializer.load(c.batch.store.case_path(case.case_id))
    imported = tuple(mask for mask in document.masks if mask.source_path)
    assert len(imported) == 1
    assert imported[0].image_associations[0].target_dataset_id == case.bindings[0].dataset_id
    (exported / 'paired_case_seg.nii.gz').write_bytes(b'changed')
    with pytest.raises(ValueError, match='missing or changed'):
        c.batch.import_training_pair(manifest, name='Tampered pair')


def test_rename_remove_and_safe_project_detail_edits_are_transactional(tmp_path):
    c = setup_batch(tmp_path)
    first, second = (register(c, tmp_path, i) for i in range(2))
    retained = c.batch.store.case_path(first.case_id)
    updated = c.batch.store.update_case(first.case_id, name='Renamed case', patient_id='Cohort A')
    assert (updated.name, updated.patient_id) == ('Renamed case', 'Cohort A')
    renamed = c.batch.store.update_case(first.case_id, name=second.name, patient_id='')
    assert renamed.case_id == first.case_id and renamed.case_id != second.case_id
    definition = replace(c.batch.store.catalogue.definition, name='Renamed project', instructions='Updated instructions')
    c.batch.store.update_definition(definition)
    assert c.batch.store.catalogue.definition.instructions == 'Updated instructions'
    with pytest.raises(ValueError, match='fixed'):
        c.batch.store.update_definition(replace(definition, labels=('Different target',)))
    c.batch.store.set_resume(first.case_id)
    c.batch.store.remove_case(first.case_id)
    assert retained.is_file()
    assert c.batch.store.catalogue.cases == (second,)
    assert c.batch.store.catalogue.resume_case_id is None


def test_local_review_transitions_bind_identity_and_exact_checkpoint(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    ready = c.batch.store.review_case(case.case_id, 'ready', c.current_user, 'Annotation checked')
    assert ready.status == 'Ready'
    assert ready.reviews[-1].checkpoint_file_id == ready.current.file_id
    assert ready.reviews[-1].recorded_by.user_id == c.current_user.user_id
    approved = c.batch.store.review_case(case.case_id, 'finalized', c.current_user, 'Accepted locally')
    assert approved.status == 'Finalized'
    with pytest.raises(ValueError, match='Cannot mark'):
        c.batch.store.review_case(case.case_id, 'finalized', c.current_user)
    activate(c, approved)
    c.segmentation.select((case.target_map_id, 1))
    stroke(c, [(1., 1.)])
    saved = checkpoint(c)
    assert saved.status == 'Saved'
    assert [review.action for review in saved.reviews] == ['ready', 'finalized']
    ready_again = c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    requested = c.batch.store.review_case(case.case_id, 'return_saved', c.current_user, 'Refine border')
    assert ready_again.status == 'Ready'
    assert requested.status == 'Saved'
    assert requested.current.file_id == ready_again.current.file_id


def test_noop_save_preserves_ready_and_restore_appends_new_current_revision(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    activate(c, case)
    ready = c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    before = c.batch.store.path.read_bytes()
    unchanged = checkpoint(c)
    assert unchanged == ready
    assert c.batch.store.path.read_bytes() == before
    c.segmentation.select((case.target_map_id, 1))
    stroke(c, [(1., 1.)])
    edited = checkpoint(c)
    assert edited.workflow_state == 'saved'
    assert len(edited.checkpoints) == 2
    restored = c.batch.store.restore_checkpoint(case.case_id, ready.current.file_id,
                                                  user=c.current_user)
    assert len(restored.checkpoints) == 3
    assert restored.current.file_id not in (ready.current.file_id, edited.current.file_id)
    assert restored.workflow_state == 'saved'
    assert restored.reviews == ready.reviews


def test_administrator_edit_of_finalized_case_creates_saved_revision(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    finalized = c.batch.store.review_case(case.case_id, 'finalized', c.current_user)
    activate(c, finalized)
    c.segmentation.select((case.target_map_id, 1))
    stroke(c, [(1., 1.)])
    saved = checkpoint(c)
    assert saved.workflow_state == 'saved'
    assert saved.current.file_id != finalized.current.file_id
    assert saved.reviews == finalized.reviews


def test_bulk_review_and_removal_are_single_atomic_catalogue_changes(tmp_path):
    c = setup_batch(tmp_path)
    cases = tuple(register(c, tmp_path, index) for index in range(3))
    revision = c.batch.store.catalogue.revision
    finalized = c.batch.store.review_cases(tuple(case.case_id for case in cases[:2]),
                                           'ready', c.current_user, 'Bulk finalized')
    assert c.batch.store.catalogue.revision == revision + 1
    assert [case.status for case in finalized] == ['Ready', 'Ready']
    assert len({case.reviews[-1].review_id for case in finalized}) == 2
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Cannot mark'):
        c.batch.store.review_cases(tuple(case.case_id for case in cases), 'return_saved', c.current_user)
    assert c.batch.store.path.read_bytes() == before
    approved = c.batch.store.review_cases(tuple(case.case_id for case in cases[:2]), 'finalized', c.current_user)
    assert [case.status for case in approved] == ['Finalized', 'Finalized']
    c.batch.store.review_case(cases[2].case_id, 'ready', c.current_user)
    mixed = c.batch.store.review_cases((cases[0].case_id, cases[2].case_id),
                                       'finalized', c.current_user)
    assert [case.status for case in mixed] == ['Finalized', 'Finalized']
    retained = tuple(c.batch.store.case_path(case.case_id) for case in cases[:2])
    c.batch.store.set_resume(cases[1].case_id)
    removed = c.batch.store.remove_cases(tuple(case.case_id for case in cases[:2]))
    assert [case.case_id for case in removed] == [case.case_id for case in cases[:2]]
    assert all(path.is_file() for path in retained)
    assert tuple(case.case_id for case in c.batch.store.catalogue.cases) == (cases[2].case_id,)
    assert c.batch.store.catalogue.resume_case_id is None


def test_schema_one_catalogue_migrates_without_reinterpreting_cases(tmp_path):
    c = setup_batch(tmp_path)
    case = register(c, tmp_path, 0)
    payload = json.loads(encode(c.batch.store.catalogue))
    payload['schema_version'] = 1
    payload.pop('members')
    for field in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility'):
        payload['cases'][0].pop(field)
    payload['cases'][0].pop('workflow_state')
    payload['cases'][0].pop('reviews')
    # Dev80 pinned the full definition; schema 2 migrates that digest explicitly.
    payload['cases'][0]['definition_digest'] = '0' * 64
    restored = decode(json.dumps(payload).encode())
    assert restored.case(case.case_id).status == 'Saved'
    assert restored.case(case.case_id).definition_digest != '0' * 64


def test_platform_constrained_window_size_does_not_make_a_restored_case_dirty(tmp_path):
    c = setup_batch(tmp_path)
    presentation = WorkspacePresentation(window_size=(1280, 800))
    case = register(c, tmp_path, 0, presentation=presentation)
    activate(c, case)
    assert not c.batch.dirty(replace(presentation, window_size=(1024, 768)))
    assert c.batch.dirty(replace(presentation, palette='segment'))
