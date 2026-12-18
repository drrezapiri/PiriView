"""Offline project transfer with absent originals and hostile/failed inputs."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import shutil
from threading import Event
from uuid import uuid4

import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness
from piriview.batch.dataset import DatasetCaseSelection
from piriview.batch.dataset_versions import DatasetVersions
from piriview.batch import portable_project as transfer
from piriview.batch.models import Member
from piriview.batch.storage import BatchStore
from piriview.core.provenance import UserIdentity
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import prepare_workspace
from piriview.project.sources import hash_file
from test_batch import setup_batch, register, activate, checkpoint
from test_batch_e_fields import setup_fields
from test_batch_f_integration import _case
from test_batch_inference import batch, run, accept
from test_fusion import fusion_pair
from test_segment_editing import stroke

RECIPIENT = UserIdentity('local:recipient-other-machine', 'Local user')
REVIEWER = UserIdentity('local:old-reviewer', 'Reviewer')


def exported(c, tmp_path):
    destination = tmp_path / 'Study.piribatchproject'
    return transfer.export_project(c.batch.store, destination, c.current_user)


def hide_originals(store):
    paths = set()
    for path in store.data_root.rglob('*.piriview'):
        paths.update(Path(s.path) for s in ProjectSerializer.load(path).sources)
    for path in paths:
        if path.is_file():
            path.rename(path.with_name(path.name + '.hidden'))


def change_manifest(package, operation):
    path = package.root / 'manifest.json'
    manifest = json.loads(path.read_bytes()); operation(manifest)
    manifest.pop('manifest_sha256')
    manifest['manifest_sha256'] = sha256(transfer._json(manifest)).hexdigest()
    path.write_bytes(transfer._json(manifest))


def test_complete_history_fields_acl_restore_dataset_and_reexport(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    category, scalar = setup_fields(store)
    case = store.set_case_fields(case.case_id, {scalar.field_id: 0}, user=c.current_user,
                                 expected_checkpoint=case.current.file_id)
    store.update_members((Member(REVIEWER, ('reviewer',)),))
    store.assign_cases((case.case_id,), reviewer_id=REVIEWER.user_id)
    activate(c, store.catalogue.case(case.case_id)); stroke(c, [(1., 1.)])
    case = checkpoint(c, notes='Saved review notes', coverage='Upper slices'); c.batch.end()
    for state in ('ready', 'finalized', 'return_saved'):
        store.review_case(case.case_id, state, c.current_user, note='Review ' + state)
    store.add_comment(case.case_id, 'Shared comment', user=c.current_user)
    case = store.catalogue.case(case.case_id)
    originals = {cp.file_id: store.checkpoint_path(case.case_id, cp.file_id).read_bytes() for cp in case.checkpoints}
    source_catalogue = store.path.read_bytes()
    package = exported(c, tmp_path)
    assert (package.root / transfer.CATALOGUE).read_bytes() == source_catalogue
    assert len([f for f in package.manifest['files'] if f['kind'] == 'original_source']) == 1
    hide_originals(store)
    local = transfer.import_project(package.root, tmp_path / 'Recipient.piribatch', RECIPIENT)
    assert local.catalogue.definition.project_id == store.catalogue.definition.project_id
    assert local.catalogue.definition.owner.user_id == RECIPIENT.user_id
    assert not local.catalogue.members
    assert local.catalogue.cases == (replace(case, reviewer_id=None),)
    assert not local.permits('read', user=REVIEWER)
    assert not local.permits('read', user=c.current_user)
    for cp in case.checkpoints:
        path = local.checkpoint_path(case.case_id, cp.file_id)
        assert path.read_bytes() == originals[cp.file_id] and hash_file(path) == cp.sha256
        document, resolver = local.read_checkpoint(case.case_id, cp.file_id)
        assert not resolver.unresolved()
        assert len(prepare_workspace(document, resolver).segmentation.maps()) == 1
    evidence = next((local.data_root / '_transfers').iterdir())
    assert (evidence / 'source.piribatch').read_bytes() == source_catalogue
    assert json.loads((evidence / 'import.json').read_bytes())['imported_by']['user_id'] == RECIPIENT.user_id
    # Dataset full and projected publication both consume the centralized lookup.
    selections = (DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE,
        field_ids=(category.field_id, scalar.field_id)),)
    versions = DatasetVersions.create(tmp_path / 'new.piridataset', local, selections, 'new', 'New')
    dataset = versions.publish(local)
    assert dataset.snapshot.metadata['cases'][0]['case_fields'][1]['value'] == 0
    partial = DatasetVersions.create(tmp_path / 'partial.piridataset', local,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.MISSING,
          image_ids=(case.bindings[0].dataset_id,), segmentation_ids=()),), 'partial', 'Partial')
    assert not ProjectSerializer.load(partial.publish(local).cases[0].checkpoint_path).masks
    restored = local.restore_checkpoint(case.case_id, case.checkpoints[0].file_id, user=RECIPIENT)
    assert restored.current.saved_by.user_id == RECIPIENT.user_id
    assert all(local.checkpoint_path(case.case_id, i).read_bytes() == raw for i, raw in originals.items())
    second = transfer.export_project(local, tmp_path / 'Again.piribatchproject', RECIPIENT)
    reopened = transfer.import_project(second.root, tmp_path / 'Third.piribatch', RECIPIENT)
    assert not reopened.read_case(case.case_id)[1].resolve()
    assert len(list((reopened.data_root / '_transfers').iterdir())) == 2
    assert not any('piridataset' in f['path'] for f in second.manifest['files'])


@pytest.mark.parametrize('kind', ('image', 'image_masks', 'fusion', 'fusion_masks', 'masks'))
def test_scientific_case_kinds_without_sender_sources(kind, tmp_path, fusion_pair):
    c, case = _case(kind, tmp_path, fusion_pair)
    original, _ = c.batch.store.read_case(case.case_id)
    package = exported(c, tmp_path); hide_originals(c.batch.store)
    local = transfer.import_project(package.root, tmp_path / 'Local.piribatch', RECIPIENT)
    document, resolver = local.read_case(case.case_id)
    workspace = prepare_workspace(document, resolver)
    assert document.series == original.series
    assert len(workspace.segmentation.maps()) == len(original.masks)
    for a, b in zip(document.masks, original.masks):
        assert a.segmentation_id == b.segmentation_id and a.labels == b.labels
        np.testing.assert_array_equal(a.values, b.values)
        np.testing.assert_array_equal(a.affine, b.affine)
    assert len({(s.sha256, s.size) for s in document.sources}) == len(
        [f for f in package.manifest['files'] if f['kind'] == 'original_source'])


def test_retained_removed_case_sources_are_required_and_copied(tmp_path):
    c = setup_batch(tmp_path); register(c, tmp_path, 0); removed = register(c, tmp_path, 1)
    store = c.batch.store; old = store.case_path(removed.case_id).read_bytes()
    store.remove_case(removed.case_id)
    package = exported(c, tmp_path)
    assert (package.root / transfer.MANAGED / removed.case_id / (removed.current.file_id + '.piriview')).read_bytes() == old
    (tmp_path / 'case-1.nii').unlink()
    with pytest.raises(ValueError, match='retained checkpoint'):
        transfer.export_project(store, tmp_path / 'missing.piribatchproject', c.current_user)
    assert not (tmp_path / 'missing.piribatchproject').exists()


@pytest.mark.parametrize('failure', ('checkpoint', 'source', 'manifest', 'extra', 'traversal',
                                   'duplicate', 'catalogue_pin', 'symlink', 'source_omitted'))
def test_corrupt_packages_never_publish_import(failure, tmp_path):
    c = setup_batch(tmp_path); register(c, tmp_path, 0); package = exported(c, tmp_path)
    if failure in ('checkpoint', 'source'):
        kind = 'checkpoint' if failure == 'checkpoint' else 'original_source'
        item = next(f for f in package.manifest['files'] if f['kind'] == kind)
        path = package.root / item['path']; raw = path.read_bytes()
        path.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    elif failure == 'manifest':
        path = package.root / 'manifest.json'
        path.write_text(path.read_text().replace('not anonymized', 'anonymized'))
    elif failure == 'extra':
        (package.root / 'unexpected.bin').write_bytes(b'not declared')
    elif failure == 'traversal':
        change_manifest(package, lambda m: m['files'][0].update(path='../escape'))
    elif failure == 'duplicate':
        change_manifest(package, lambda m: m['files'].append(m['files'][0]))
    elif failure == 'catalogue_pin':
        change_manifest(package, lambda m: m.update(source_catalogue_sha256='0' * 64))
    elif failure == 'source_omitted':
        item = next(f for f in package.manifest['files'] if f['kind'] == 'original_source')
        (package.root / item['path']).unlink()
        change_manifest(package, lambda m: m['files'].remove(item))
    else:
        target = package.root / 'project'; moved = tmp_path / 'escaped'; target.rename(moved)
        try: target.symlink_to(moved, target_is_directory=True)
        except OSError: pytest.skip('Symlinks unavailable')
    with pytest.raises((ValueError, OSError)):
        transfer.import_project(package.root, tmp_path / 'Bad.piribatch', RECIPIENT)
    assert not (tmp_path / 'Bad.piribatch').exists()
    assert not (tmp_path / 'Bad.piribatch.cases').exists()


@pytest.mark.parametrize('failure', ('cancel', 'copy', 'catalogue_change', 'job_change', 'permission', 'source', 'late_source'))
def test_export_failures_leave_no_partial_package(failure, tmp_path, monkeypatch):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    job = store.data_root / 'statistics' / uuid4().hex / 'job.json'
    job.parent.mkdir(parents=True); job.write_bytes(b'durable')
    cancel = Event()
    if failure == 'cancel': cancel.set()
    if failure == 'source': (tmp_path / 'case-0.nii').write_bytes(b'changed')
    original = transfer._copy_verified; fired = False
    def copy(*args):
        nonlocal fired
        original(*args)
        if failure == 'late_source' and args[0] == tmp_path / 'case-0.nii':
            args[0].write_bytes(b'changed after copying')
        if fired: return
        fired = True
        if failure == 'copy': raise OSError('Disk full')
        if failure == 'catalogue_change': store.add_comment(case.case_id, 'Concurrent edit', user=c.current_user)
        if failure == 'job_change': job.write_bytes(b'changed')
        if failure == 'permission':
            store.catalogue = replace(store.catalogue, definition=replace(store.catalogue.definition,
                owner=store.catalogue.definition.owner.__class__.capture(RECIPIENT)))
    monkeypatch.setattr(transfer, '_copy_verified', copy)
    with pytest.raises((ValueError, OSError)):
        transfer.export_project(store, tmp_path / 'Failed.piribatchproject', c.current_user, cancel)
    assert not (tmp_path / 'Failed.piribatchproject').exists()
    assert not list(tmp_path.glob('.piribatchproject-*'))


@pytest.mark.parametrize('failure', ('copy', 'publish', 'cancel', 'collision_catalogue', 'collision_folder'))
def test_import_rollback_and_destination_collisions(failure, tmp_path, monkeypatch):
    c = setup_batch(tmp_path); register(c, tmp_path, 0); package = exported(c, tmp_path)
    destination = tmp_path / 'Local.piribatch'; sibling = tmp_path / 'Local.piribatch.cases'
    cancel = Event()
    if failure == 'cancel': cancel.set()
    elif failure == 'collision_catalogue': destination.write_bytes(b'untouched')
    elif failure == 'collision_folder': sibling.mkdir(); (sibling / 'marker').write_bytes(b'untouched')
    elif failure == 'publish':
        monkeypatch.setattr(transfer.os, 'link', lambda *a: (_ for _ in ()).throw(OSError('Disk full')))
    else:
        monkeypatch.setattr(transfer, '_copy_verified', lambda *a: (_ for _ in ()).throw(OSError('Disk full')))
    with pytest.raises((ValueError, OSError)):
        transfer.import_project(package.root, destination, RECIPIENT, cancel)
    assert destination.read_bytes() == b'untouched' if failure == 'collision_catalogue' else not destination.exists()
    assert (sibling / 'marker').read_bytes() == b'untouched' if failure == 'collision_folder' else not sibling.exists()
    assert not list(tmp_path.glob('.piribatch-import-*'))


@pytest.mark.parametrize('path', ('.', '../escape', '/absolute', 'C:/absolute', 'a/../b',
    'a//b', 'a/./b', 'a/b:stream', 'CON.nii', 'a/trailing.', 'a/trailing ', 'a/*.nii',
    'a/cafe\u0301.nii'))
def test_cross_platform_unsafe_payload_paths(path):
    from piriview.batch.package_io import _safe_relative
    with pytest.raises(ValueError, match='unsafe'):
        _safe_relative(path)


def test_package_bounds_and_export_destination_race(tmp_path, monkeypatch):
    c = setup_batch(tmp_path); register(c, tmp_path, 0)
    destination = tmp_path / 'Study.piribatchproject'
    with monkeypatch.context() as patch:
        patch.setattr(transfer, 'MAX_PACKAGE_FILES', 1)
        with pytest.raises(ValueError, match='file count'):
            exported(c, tmp_path)
    assert not destination.exists()
    original = transfer.open_portable_project
    def collision(*args, **kwargs):
        result = original(*args, **kwargs)
        destination.mkdir(); (destination / 'marker').write_bytes(b'untouched')
        return result
    monkeypatch.setattr(transfer, 'open_portable_project', collision)
    with pytest.raises(OSError):
        exported(c, tmp_path)
    assert (destination / 'marker').read_bytes() == b'untouched'
    assert not (destination / 'manifest.json').exists()


def test_normal_originals_take_priority_and_cached_source_is_reverified(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); package = exported(c, tmp_path)
    local = transfer.import_project(package.root, tmp_path / 'Local.piribatch', RECIPIENT)
    _, resolver = local.read_case(case.case_id)
    assert Path(next(iter(resolver.paths.values()))) == tmp_path / 'case-0.nii'
    record = json.loads((local.data_root / 'source_locations.json').read_bytes())
    source = local.data_root / record['files'][0]['path']
    source.write_bytes(b'corrupt cache')
    assert not local.read_case(case.case_id)[1].unresolved()  # valid ordinary source still wins
    (tmp_path / 'case-0.nii').unlink()
    assert local.read_case(case.case_id)[1].unresolved()


def test_permissions_credentials_and_unrelated_files(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    store.update_members((Member(REVIEWER, ('reviewer',)),))
    store.assign_cases((case.case_id,), reviewer_id=REVIEWER.user_id)
    for name in ('credentials.json', '.batch-staging.tmp', 'preferences.json'):
        (store.data_root / name).write_text('must not transfer')
    external = store.data_root / 'external.piridataset'; external.mkdir()
    (external / 'manifest.json').write_text('separate artifact')
    with pytest.raises(ValueError, match='permission'):
        transfer.export_project(store, tmp_path / 'Denied.piribatchproject', REVIEWER)
    with pytest.raises(ValueError, match='authenticated'):
        transfer.import_project(tmp_path, tmp_path / 'Denied.piribatch', None)
    package = exported(c, tmp_path)
    assert not any('credentials' in f['path'] or 'preferences' in f['path'] or 'piridataset' in f['path']
                   or '.tmp' in f['path'] or '.lock' in f['path'] for f in package.manifest['files'])


def test_managed_source_corruption_and_traversal_never_fall_back_by_filename(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); package = exported(c, tmp_path)
    hide_originals(c.batch.store)
    local = transfer.import_project(package.root, tmp_path / 'Local.piribatch', RECIPIENT)
    path = local.data_root / 'source_locations.json'; record = json.loads(path.read_bytes())
    source = local.data_root / record['files'][0]['path']; source.write_bytes(b'wrong source')
    assert local.read_case(case.case_id)[1].unresolved()
    record['files'][0]['path'] = '_portable_sources/../../escape'
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='unsafe'):
        local.read_case(case.case_id)


def test_durable_statistics_and_inference_without_installed_models(batch, tmp_path, monkeypatch):
    from piriview.batch import inference, statistics
    from piriview.app import batch_statistics
    c, cases, runtime, models, workflows, job = batch
    run(batch); accept(batch)
    activate(c, c.batch.store.catalogue.case(cases[0].case_id))
    stroke(c, [(1., 1.)]); case = checkpoint(c); c.batch.end()
    stats = c.batch.create_statistics_job((case.case_id,), statistics.StatisticsPlan(
        ('image',), ('Target A',), metric_ids=('region_count', 'mean')))
    result_record = c.batch.run_statistics_job(stats)
    assert result_record['cases'][0]['status'] == 'succeeded'
    result = statistics.read_result(statistics.job_path(c.batch.store, stats), result_record['cases'][0])
    inference_record = inference.read_job(c.batch.store, job)
    package = exported(c, tmp_path); hide_originals(c.batch.store)
    shutil.rmtree(tmp_path / 'models')
    local = transfer.import_project(package.root, tmp_path / 'Local.piribatch', RECIPIENT)
    assert inference.read_job(local, job) == inference_record
    assert statistics.read_job(local, stats) == result_record
    assert statistics.read_result(statistics.job_path(local, stats), result_record['cases'][0]) == result
    from test_batch_permissions import session
    recipient = session(local, RECIPIENT)
    monkeypatch.setattr(batch_statistics, 'calculate_case', lambda *a, **k: pytest.fail('Recalculated retained result'))
    assert recipient.batch.run_statistics_job(stats) == result_record
    document, resolver = local.read_case(case.case_id)
    assert not resolver.resolve() and any(m.prediction_provenance for m in document.masks)
    # Unaccepted candidate evidence is still readable through its existing owner.
    from piriview.app.batch_inference import review_candidate
    pending, digest = review_candidate(local, job, cases[1].case_id)
    assert pending and digest


LOCAL_REVIEWER = UserIdentity('local:receiving-reviewer', REVIEWER.username)
SOURCE_ADMIN = UserIdentity('local:source-admin', 'Source administrator')
LOCAL_ADMIN = UserIdentity('local:receiving-admin', 'Receiving administrator')


def test_import_matches_team_and_assignments_without_rewriting_history(tmp_path):
    c = setup_batch(tmp_path)
    cases = tuple(register(c, tmp_path, i) for i in range(2))
    store = c.batch.store
    store.update_members((Member(REVIEWER, ('reviewer',)), Member(SOURCE_ADMIN, ('administrator',))))
    store.assign_cases((cases[0].case_id,), reviewer_id=REVIEWER.user_id)
    original_catalogue = store.catalogue
    original_bytes = store.path.read_bytes()
    package = exported(c, tmp_path)
    hide_originals(store)
    mapping = {REVIEWER.user_id: LOCAL_REVIEWER.user_id, SOURCE_ADMIN.user_id: LOCAL_ADMIN.user_id}
    local = transfer.import_project(package.root, tmp_path / 'Matched.piribatch', RECIPIENT,
        user_mapping=mapping, local_profiles=(RECIPIENT, LOCAL_REVIEWER, LOCAL_ADMIN),
        expected_catalogue_sha256=package.manifest['source_catalogue_sha256'])
    assert local.catalogue.definition.owner.user_id == RECIPIENT.user_id
    assert local.catalogue.members == (Member(LOCAL_REVIEWER, ('reviewer',)),
                                       Member(LOCAL_ADMIN, ('administrator',)))
    assert local.catalogue.cases == tuple(replace(case,
        reviewer_id=LOCAL_REVIEWER.user_id if case.reviewer_id else None)
        for case in original_catalogue.cases)
    reviewer_store = BatchStore.open(local.path, user=LOCAL_REVIEWER)
    assert tuple(c.case_id for c in reviewer_store.visible_cases()) == (cases[0].case_id,)
    assert reviewer_store.permits('edit', case_id=cases[0].case_id)
    assert not reviewer_store.permits('admin')
    assert not local.permits('read', user=REVIEWER)
    assert local.permits('admin', user=LOCAL_ADMIN)
    with pytest.raises(ValueError, match='permission'):
        reviewer_store.read_case(cases[1].case_id)
    for case in original_catalogue.cases:
        for cp in case.checkpoints:
            assert local.checkpoint_path(case.case_id, cp.file_id).read_bytes() == (
                store.checkpoint_path(case.case_id, cp.file_id).read_bytes())
    evidence = next((local.data_root / '_transfers').iterdir())
    assert (evidence / 'source.piribatch').read_bytes() == original_bytes
    assert json.loads((evidence / 'import.json').read_bytes())['user_mapping'] == mapping
    again = transfer.export_project(local, tmp_path / 'MatchedAgain.piribatchproject', RECIPIENT)
    reopened = transfer.import_project(again.root, tmp_path / 'MatchedAgain.piribatch', RECIPIENT,
        user_mapping={LOCAL_REVIEWER.user_id: LOCAL_REVIEWER.user_id,
                      LOCAL_ADMIN.user_id: LOCAL_ADMIN.user_id},
        local_profiles=(LOCAL_REVIEWER, LOCAL_ADMIN))
    assert reopened.catalogue.members == local.catalogue.members
    assert reopened.catalogue.cases == local.catalogue.cases


def test_unmapped_profiles_never_match_by_name_or_id(tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    store.update_members((Member(REVIEWER, ('reviewer',)),))
    store.assign_cases((case.case_id,), reviewer_id=REVIEWER.user_id)
    package = exported(c, tmp_path)
    local = transfer.import_project(package.root, tmp_path / 'Unmapped.piribatch', RECIPIENT,
        user_mapping={REVIEWER.user_id: None}, local_profiles=(REVIEWER, LOCAL_REVIEWER))
    assert not local.catalogue.members and local.catalogue.cases[0].reviewer_id is None
    evidence = next((local.data_root / '_transfers').iterdir())
    assert json.loads((evidence / 'import.json').read_bytes())['user_mapping'] == {REVIEWER.user_id: None}


@pytest.mark.parametrize('failure', ('unknown_source', 'unknown_target', 'owner_as_reviewer',
    'role_conflict', 'duplicate_profile', 'owner_profile_changed', 'changed_catalogue'))
def test_invalid_import_user_mapping_never_publishes(failure, tmp_path):
    c = setup_batch(tmp_path); case = register(c, tmp_path, 0); store = c.batch.store
    store.update_members((Member(REVIEWER, ('reviewer',)), Member(SOURCE_ADMIN, ('administrator',))))
    store.assign_cases((case.case_id,), reviewer_id=REVIEWER.user_id)
    package = exported(c, tmp_path)
    mapping = {REVIEWER.user_id: LOCAL_REVIEWER.user_id}
    profiles = (LOCAL_REVIEWER, LOCAL_ADMIN)
    pin = package.manifest['source_catalogue_sha256']
    if failure == 'unknown_source': mapping['local:missing'] = LOCAL_REVIEWER.user_id
    elif failure == 'unknown_target': mapping[REVIEWER.user_id] = 'local:missing'
    elif failure == 'owner_as_reviewer': mapping[REVIEWER.user_id] = RECIPIENT.user_id
    elif failure == 'role_conflict': mapping[SOURCE_ADMIN.user_id] = LOCAL_REVIEWER.user_id
    elif failure == 'duplicate_profile': profiles += (LOCAL_REVIEWER,)
    elif failure == 'owner_profile_changed': profiles += (UserIdentity(RECIPIENT.user_id, 'Changed'),)
    elif failure == 'changed_catalogue': pin = '0' * 64
    destination = tmp_path / 'Rejected.piribatch'
    with pytest.raises(ValueError):
        transfer.import_project(package.root, destination, RECIPIENT,
            user_mapping=mapping, local_profiles=profiles, expected_catalogue_sha256=pin)
    assert not destination.exists()
    assert not destination.with_name(destination.name + '.cases').exists()
    assert not list(tmp_path.glob('.piribatch-import-*'))


def test_multiple_source_reviewers_can_map_to_one_local_reviewer(tmp_path):
    c = setup_batch(tmp_path); store = c.batch.store
    other = UserIdentity('local:second-source-reviewer', 'Another reviewer')
    store.update_members((Member(REVIEWER, ('reviewer',)), Member(other, ('reviewer',)),
                          Member(SOURCE_ADMIN, ('administrator',))))
    members, reviewers = transfer.map_import_team(store.catalogue, RECIPIENT,
        {REVIEWER.user_id: LOCAL_REVIEWER.user_id, other.user_id: LOCAL_REVIEWER.user_id,
         SOURCE_ADMIN.user_id: RECIPIENT.user_id}, (LOCAL_REVIEWER,))
    assert members == (Member(LOCAL_REVIEWER, ('reviewer',)),)
    assert reviewers == {REVIEWER.user_id: LOCAL_REVIEWER.user_id,
                         other.user_id: LOCAL_REVIEWER.user_id,
                         SOURCE_ADMIN.user_id: RECIPIENT.user_id}
