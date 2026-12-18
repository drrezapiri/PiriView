"""BATCH-G Dataset publication, portability, membership and provenance contracts."""
from dataclasses import replace
import json
from threading import Event
from pathlib import Path

import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness
from piriview.batch.dataset import DatasetCaseSelection, load_dataset_snapshot
from piriview.batch.dataset_versions import DatasetVersions
from piriview.batch.package import open_dataset_package
from piriview.project.serializer import ProjectSerializer
from piriview.project.sources import SourceResolver
from piriview.project.service import prepare_workspace
from test_batch import setup_batch, register
from test_batch_e_fields import setup_fields
from test_batch_f_integration import _case
from test_fusion import fusion_pair


def selection(case, **kwargs):
    return DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_NEGATIVE, **kwargs)


def create(c, tmp_path, selections):
    return c.batch.create_dataset(selections, tmp_path / 'Research.piridataset', 'research', 'Research')


def test_full_case_provenance_fields_history_and_immutable_drafts(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    category, scalar = setup_fields(store)
    case = store.set_case_fields(case.case_id, {scalar.field_id: 0}, user=c.current_user,
                                 expected_checkpoint=case.current.file_id)
    for state in ('ready', 'finalized', 'return_saved'):
        store.review_case(case.case_id, state, c.current_user, note='Note: ' + state)
    store.add_comment(case.case_id, 'Shared comment', user=c.current_user)
    case = store.catalogue.case(case.case_id)
    root = create(c, tmp_path, (selection(case, field_ids=(category.field_id, scalar.field_id)),))
    assert root.read()['last_revision'] == 0
    assert root.draft()
    with pytest.raises(ValueError, match='already has one Draft'):
        root.new_draft(store)
    package = root.publish(store)
    assert package.snapshot.revision == 1 and root.draft() is None
    d = package.snapshot.metadata['cases'][0]
    assert d['workflow_state'] == 'saved'
    assert d['case_fields'][0]['value'] is None
    assert d['case_fields'][0]['categories'] == category.categories
    assert d['case_fields'][1]['value'] == 0
    assert d['case_fields'][1]['recorded_by']['user_id'] == c.current_user.user_id
    assert d['comments'][0]['body'] == 'Shared comment'
    assert [r['action'] for r in d['review_history']] == ['ready', 'finalized', 'return_saved']
    assert [r['note'] for r in d['review_history']] == ['Note: ready', 'Note: finalized', 'Note: return_saved']
    assert len(d['checkpoint_history']) == len(case.checkpoints)
    assert package.cases[0].checkpoint_path.read_bytes() == store.case_path(case.case_id).read_bytes()
    frozen = {str(p.relative_to(package.root)): p.read_bytes() for p in package.root.rglob('*') if p.is_file()}
    root.new_draft(store, 1)
    with pytest.raises(ValueError, match='referenced'):
        root.remove_version(store, 1)
    root.discard(store)
    assert root.read()['last_revision'] == 1
    root.new_draft(store, 1)
    root.remove_cases(store, (case.case_id,))
    changed = store.set_case_fields(case.case_id, {scalar.field_id: 5}, user=c.current_user,
                                    expected_checkpoint=case.current.file_id)
    root.add_cases(store, (selection(changed, field_ids=(category.field_id, scalar.field_id)),))
    v2 = root.publish(store)
    assert v2.snapshot.revision == 2
    assert v2.snapshot.metadata['cases'][0]['case_fields'][1]['value'] == 5
    assert all((package.root / p).read_bytes() == raw for p, raw in frozen.items())
    assert open_dataset_package(root.root).snapshot == v2.snapshot
    root.remove_version(store, 1)
    assert root.open_version(2).snapshot == v2.snapshot
    assert not (root.root / 'versions/v001').exists()


@pytest.mark.parametrize('kind', ('image', 'image_masks', 'fusion', 'fusion_masks', 'masks'))
def test_all_case_types_portable_without_originals(kind, tmp_path, fusion_pair):
    c, case = _case(kind, tmp_path, fusion_pair)
    completeness = TargetCompleteness.COMPLETE_POSITIVE if kind == 'masks' else (
        TargetCompleteness.COMPLETE_NEGATIVE if case.segmentation_ids else TargetCompleteness.MISSING)
    root = create(c, tmp_path, (DatasetCaseSelection(case.case_id, completeness),))
    package = root.publish(c.batch.store)
    doc = ProjectSerializer.load(package.cases[0].checkpoint_path)
    for source in doc.sources:
        p = Path(source.path)
        if p.exists(): p.rename(p.with_name(p.name + '.hidden'))
    reopened = open_dataset_package(root.root)
    assert len(reopened.snapshot.cases[0].inputs) == len(case.bindings)
    resolver = SourceResolver(doc.sources, reopened.cases[0].checkpoint_path)
    for key, p in reopened.cases[0].source_paths: resolver.locate(key, p)
    workspace = prepare_workspace(doc, resolver)
    assert len(workspace.segmentation.maps()) == len(case.segmentation_ids)
    root.new_draft(c.batch.store, 1)
    assert root.publish(c.batch.store).snapshot.revision == 2
    if reopened.cases[0].source_paths:
        source = reopened.cases[0].source_paths[0][1]; source.write_bytes(b'corrupt')
        with pytest.raises(ValueError, match='changed'):
            root.open_version(1)


def test_partial_image_selection_does_not_copy_unselected_masks(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0)
    s = DatasetCaseSelection(case.case_id, TargetCompleteness.MISSING,
        image_ids=(case.bindings[0].dataset_id,), segmentation_ids=())
    root = create(c, tmp_path, (s,)); p = root.publish(c.batch.store)
    doc = ProjectSerializer.load(p.cases[0].checkpoint_path)
    assert not doc.masks
    d = p.snapshot.metadata['cases'][0]
    assert d['selection']['projected']
    assert d['source_checkpoint_sha256'] == case.current.sha256
    assert d['checkpoint_sha256'] != case.current.sha256
    assert len(ProjectSerializer.load(c.batch.store.case_path(case.case_id)).masks) > 0


@pytest.mark.parametrize('failure', ('cancel', 'index', 'source', 'stale'))
def test_failed_publication_retains_previous_version_and_draft(tmp_path, monkeypatch, failure):
    from piriview.batch import dataset_versions as service
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0)
    root = create(c, tmp_path, (selection(case),)); root.publish(c.batch.store)
    root.new_draft(c.batch.store, 1); root.remove_cases(c.batch.store, (case.case_id,))
    root.add_cases(c.batch.store, (selection(case),))
    old_index = (root.root / 'manifest.json').read_bytes(); old_draft = (root.root / 'draft.json').read_bytes()
    cancel = Event()
    if failure == 'cancel': cancel.set()
    elif failure == 'index':
        original = service.atomic_write
        def fail(path, data):
            if path == root.root / 'manifest.json': raise OSError('disk full')
            return original(path, data)
        monkeypatch.setattr(service, 'atomic_write', fail)
    elif failure == 'source':
        (tmp_path / 'case-0.nii').write_bytes(b'changed')
    else: c.batch.store.add_comment(case.case_id, 'Changed after selection', user=c.current_user)
    with pytest.raises((ValueError, OSError)):
        root.publish(c.batch.store, cancel)
    assert (root.root / 'manifest.json').read_bytes() == old_index
    assert (root.root / 'draft.json').read_bytes() == old_draft
    assert not (root.root / 'versions/v002').exists()
    assert root.open_version(1).snapshot.revision == 1


def test_unknown_object_and_unsafe_version_paths_fail_before_publication(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0)
    with pytest.raises(ValueError, match='unknown'):
        create(c, tmp_path, (selection(case, image_ids=('foreign',), segmentation_ids=()),))
    assert not (tmp_path / 'Research.piridataset').exists()
    root = create(c, tmp_path, (selection(case),))
    (root.root / 'versions').rmdir()
    try: (root.root / 'versions').symlink_to(tmp_path, target_is_directory=True)
    except OSError: pytest.skip('Platform does not permit symbolic links')
    with pytest.raises(ValueError, match='symbolic|escapes'):
        root.publish(c.batch.store)


def test_partial_fusion_selection_records_required_source_without_masks(tmp_path, fusion_pair):
    c, case = _case('fusion_masks', tmp_path, fusion_pair)
    root = create(c, tmp_path, (DatasetCaseSelection(case.case_id, TargetCompleteness.MISSING,
        image_ids=(case.bindings[0].dataset_id,), segmentation_ids=()),))
    assert root.draft()['cases'][0]['content']['required_images'] == [case.bindings[1].dataset_id]
    package = root.publish(c.batch.store)
    document = ProjectSerializer.load(package.cases[0].checkpoint_path)
    from piriview.fusion.models import FusionSeriesDescriptor
    assert len(package.snapshot.cases[0].inputs) == 2 and not document.masks
    assert sum(isinstance(s.descriptor, FusionSeriesDescriptor) for s in document.series) == 1


def test_multiple_masks_and_selected_mask_keep_ids_grids_labels_and_dependency(tmp_path):
    from piriview.app.batch_structure import BatchStructureDraft
    from piriview.app.importing import ImportChoice, ImportRole
    from test_file_import import write_nifti
    c = setup_batch(tmp_path, labels=()); case = register(c, tmp_path, 0)
    scan = c.scan_import([write_nifti(tmp_path / f'mask{i}.nii', np.full((3, 4, 5), i, np.uint8))
                          for i in (1, 2)])
    draft = BatchStructureDraft(c.batch, case.case_id)
    draft.add_segmentations(scan, tuple(ImportChoice(s.key, ImportRole.SEGMENTATION,
        case.bindings[0].dataset_id, True) for s in scan.candidates))
    case, = draft.commit()
    fields = setup_fields(c.batch.store)
    root = create(c, tmp_path, (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE),))
    package = root.publish(c.batch.store)
    full = ProjectSerializer.load(package.cases[0].checkpoint_path)
    assert [m.segmentation_id for m in full.masks] == list(case.segmentation_ids)
    assert len(package.snapshot.metadata['cases'][0]['case_fields']) == 2
    root.new_draft(c.batch.store, 1); root.remove_cases(c.batch.store, (case.case_id,))
    root.add_cases(c.batch.store, (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE,
        field_ids=(fields[0].field_id,), image_ids=(), segmentation_ids=(case.segmentation_ids[1],)),))
    partial = root.publish(c.batch.store)
    selected = ProjectSerializer.load(partial.cases[0].checkpoint_path)
    assert len(selected.masks) == 1
    actual, expected = selected.masks[0], full.masks[1]
    assert actual.segmentation_id == expected.segmentation_id and actual.labels == expected.labels
    assert actual.image_associations == expected.image_associations
    np.testing.assert_array_equal(actual.values, expected.values)
    np.testing.assert_array_equal(actual.affine, expected.affine)
    d = partial.snapshot.metadata['cases'][0]
    assert d['selection']['required_images'] == (case.bindings[0].dataset_id,)
    assert len(d['case_fields']) == 1


@pytest.mark.parametrize('failure', ('cancel_during_copy', 'revoked_during_copy'))
def test_publication_rechecks_cancel_and_access_after_copy(tmp_path, monkeypatch, failure):
    from piriview.batch import package as packager
    from piriview.batch.storage import BatchStore
    from test_batch_permissions import team, session, REVIEWER
    owner, cases = team(tmp_path); c = session(owner.batch.store, REVIEWER)
    root = create(c, tmp_path, (selection(cases[0]),))
    cancel = Event(); original = packager._copy_verified; changed = False
    def copy(*args, **kwargs):
        nonlocal changed
        original(*args, **kwargs)
        if not changed:
            changed = True
            if failure == 'cancel_during_copy': cancel.set()
            else:
                store = BatchStore.open(owner.batch.store.path, user=owner.current_user)
                store.assign_cases((cases[0].case_id,), reviewer_id=None)
    monkeypatch.setattr(packager, '_copy_verified', copy)
    before = (root.root / 'draft.json').read_bytes()
    with pytest.raises(ValueError): root.publish(c.batch.store, cancel)
    assert not root.read()['versions'] and (root.root / 'draft.json').read_bytes() == before
    assert not list((root.root / 'versions').iterdir())


def test_foreign_provenance_never_grants_membership_and_ai09_is_bounded(tmp_path):
    from piriview.batch.experiment import open_experiment_dataset
    from piriview.batch.models import Member
    from test_batch_permissions import REVIEWER
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0)
    c.batch.store.update_members((Member(REVIEWER, ('reviewer',)),))
    c.batch.store.assign_cases((case.case_id,), reviewer_id=REVIEWER.user_id)
    c.batch.store.review_case(case.case_id, 'ready', REVIEWER)
    root = create(c, tmp_path, (selection(case),)); v1 = root.publish(c.batch.store)
    assert open_experiment_dataset(root.root, c.batch.store).snapshot == v1.snapshot
    other_path = tmp_path / 'other'; other_path.mkdir()
    other = setup_batch(other_path); before = other.batch.store.path.read_bytes()
    root.new_draft(other.batch.store, 1); v2 = root.publish(other.batch.store)
    assert other.batch.store.path.read_bytes() == before and not other.batch.store.catalogue.members
    assert v2.snapshot.metadata['cases'][0]['review_history'][0]['recorded_by']['user_id'] == REVIEWER.user_id
    root.new_draft(c.batch.store, 2); root.remove_cases(c.batch.store, (case.case_id,))
    root.add_cases(c.batch.store, (DatasetCaseSelection(case.case_id, TargetCompleteness.MISSING,
        image_ids=(case.bindings[0].dataset_id,), segmentation_ids=()),))
    root.publish(c.batch.store)
    with pytest.raises(ValueError, match='whole image cases'):
        open_experiment_dataset(root.root, c.batch.store)


def test_reference_snapshot_and_legacy_packages_remain_read_only(tmp_path):
    from piriview.batch.dataset import create_dataset_snapshot
    from piriview.batch.package import export_dataset_package
    from piriview.ui.batch_datasets import provenance_text
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0)
    c.batch.store.review_case(case.case_id, 'ready', c.current_user)
    path, snapshot = create_dataset_snapshot(c.batch.store, (selection(case),), c.current_user,
        tmp_path / 'old.piridataset.json', 'old')
    raw = path.read_bytes()
    assert load_dataset_snapshot(path) == snapshot and path.read_bytes() == raw
    assert 'Unavailable in this legacy Dataset' in provenance_text(snapshot, 0)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'old', c.current_user)
    before = {str(p.relative_to(package.root)): p.read_bytes() for p in package.root.rglob('*') if p.is_file()}
    open_dataset_package(package.root)
    assert all((package.root / p).read_bytes() == raw for p, raw in before.items())
    # Schema 2 kept case records but did not yet persist geometry audit fields.
    from hashlib import sha256
    manifest_path = package.root / 'manifest.json'
    manifest = json.loads(manifest_path.read_text()); manifest['schema_version'] = 2
    for item in manifest['cases']:
        path = package.root / item['case_record']; record = json.loads(path.read_text())
        record['schema_version'] = 1
        record.pop('geometry_readiness'); record.pop('geometry_associations')
        raw = json.dumps(record).encode(); path.write_bytes(raw)
        item['case_record_sha256'] = sha256(raw).hexdigest()
        file = next(f for f in manifest['files'] if f['path'] == item['case_record'])
        file.update(size=len(raw), sha256=item['case_record_sha256'])
    manifest_path.write_text(json.dumps(manifest))
    assert open_dataset_package(package.root).snapshot == snapshot
