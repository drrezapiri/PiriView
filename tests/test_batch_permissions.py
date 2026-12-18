"""Local project authorization, migration and exact checkpoint review safeguards."""
from dataclasses import replace
import json
from types import SimpleNamespace

import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness, TargetRole
from piriview.batch.models import Member, decode, encode
from piriview.batch.storage import BatchStore
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot, _case_content
from piriview.batch.package import export_dataset_package
from piriview.core.provenance import UserIdentity
from piriview.core.workspace import WorkspacePresentation
from piriview.app.controller import ViewerController
from piriview.navigation.service import NavigationService
from piriview.project.service import prepare_workspace
from test_batch import setup_batch, register, activate, checkpoint
from test_file_import import controller
from test_segment_editing import stroke


ANNOTATOR = UserIdentity('local:annotator', 'Annotator')
REVIEWER = UserIdentity('local:reviewer', 'Reviewer')
OUTSIDER = UserIdentity('local:outsider', 'Local user')  # same name != owner identity


def team(tmp_path):
    owner = setup_batch(tmp_path)
    cases = tuple(register(owner, tmp_path, i) for i in range(2))
    store = owner.batch.store
    store.update_members((Member(REVIEWER, ('reviewer',)),))
    store.assign_cases((cases[0].case_id,), reviewer_id=REVIEWER.user_id)
    return owner, cases


def session(store, user):
    navigation = NavigationService()
    navigation.select_cell(0)
    c = ViewerController(navigation, user=user)
    c.batch.attach(BatchStore.open(store.path, user=user))
    return c


def test_owner_migration_and_exact_identity_fail_closed(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    for version in (1, 2):
        payload = json.loads(encode(owner.batch.store.catalogue))
        payload['schema_version'] = version
        payload.pop('members')
        for record in payload['cases']:
            for field in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility'):
                record.pop(field)
        migrated = decode(json.dumps(payload).encode())
        assert not migrated.members and migrated.cases[0].case_id == case.case_id
        assert decode(encode(migrated)) == migrated
    with pytest.raises(ValueError, match='permission'):
        BatchStore.open(owner.batch.store.path, user=OUTSIDER)
    anonymous = BatchStore.open(owner.batch.store.path)
    with pytest.raises(ValueError, match='permission'):
        anonymous.remove_case(case.case_id)
    with pytest.raises(ValueError, match='permission'):
        anonymous.read_case(case.case_id)
    with pytest.raises(ValueError, match='authenticated owner'):
        BatchStore.create(tmp_path / 'other.piribatch', owner.batch.store.catalogue.definition, user=OUTSIDER)


@pytest.mark.parametrize('operation', ['definition', 'rename', 'remove', 'reorder', 'members', 'assign'])
def test_non_admin_cannot_bypass_ui_admin_checks(tmp_path, operation):
    owner, cases = team(tmp_path)
    store = BatchStore.open(owner.batch.store.path, user=REVIEWER)
    original = store.path.read_bytes()
    calls = {
        'definition': lambda: store.update_definition(replace(store.catalogue.definition, name='Hijack')),
        'rename': lambda: store.update_case(cases[0].case_id, name='Hijack', patient_id='X'),
        'remove': lambda: store.remove_case(cases[0].case_id),
        'reorder': lambda: store.reorder(cases[1].case_id, -1),
        'members': lambda: store.update_members(()),
        'assign': lambda: store.assign_cases((cases[1].case_id,), reviewer_id=REVIEWER.user_id),
    }
    with pytest.raises(ValueError, match='permission'):
        calls[operation]()
    assert store.path.read_bytes() == original


def test_assigned_reviewer_save_ready_and_admin_finalize_exact_checkpoint(tmp_path):
    owner, cases = team(tmp_path)
    reviewer = session(owner.batch.store, REVIEWER)
    activate(reviewer, cases[0])
    stroke(reviewer, [(1., 1.)])
    saved = checkpoint(reviewer)
    assert saved.current.saved_by.user_id == REVIEWER.user_id
    ready = reviewer.batch.store.review_case(saved.case_id, 'ready', REVIEWER)
    with pytest.raises(ValueError, match='permission'):
        reviewer.batch.store.review_case(saved.case_id, 'finalized', REVIEWER)
    admin = BatchStore.open(owner.batch.store.path, user=owner.current_user)
    approved = admin.review_case(saved.case_id, 'finalized', owner.current_user)
    assert approved.reviews[-1].checkpoint_file_id == ready.current.file_id
    assert approved.reviews[-1].recorded_by.user_id == owner.current_user.user_id
    inspector = session(admin, REVIEWER)
    activate(inspector, approved)
    before = inspector.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='permission'):
        inspector.batch.store.require('edit', case_id=approved.case_id)
    assert inspector.batch.store.path.read_bytes() == before
    editor = session(inspector.batch.store, owner.current_user)
    activate(editor, approved)
    editor.segmentation.select((approved.target_map_id, 1))
    stroke(editor, [(2., 2.)])
    revised = checkpoint(editor)
    assert revised.workflow_state == 'saved'
    assert revised.reviews == approved.reviews


def test_unassigned_case_and_mixed_review_are_rejected_atomically(tmp_path):
    owner, cases = team(tmp_path)
    c = session(owner.batch.store, REVIEWER)
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='permission'):
        c.batch.store.review_cases(tuple(x.case_id for x in cases), 'ready', REVIEWER)
    assert c.batch.store.path.read_bytes() == before
    with pytest.raises(ValueError, match='permission'):
        c.batch.read_case(cases[1].case_id)


def test_revocation_rejects_stale_session_without_losing_live_edits(tmp_path):
    owner, cases = team(tmp_path)
    c = session(owner.batch.store, REVIEWER)
    activate(c, cases[0])
    stroke(c, [(1., 1.)])
    stamp = c.project_stamp()
    current = BatchStore.open(owner.batch.store.path, user=owner.current_user)
    current.assign_cases((cases[0].case_id,), reviewer_id=None)
    current.update_members(())
    before = current.path.read_bytes()
    with pytest.raises(ValueError, match='another process'):
        checkpoint(c)
    assert c.project_stamp() == stamp and c.batch.active
    assert current.path.read_bytes() == before
    with pytest.raises(ValueError, match='permission'):
        BatchStore.open(current.path, user=REVIEWER)


def test_invalid_roles_assignments_and_ownership_changes_are_atomic(tmp_path):
    owner, cases = team(tmp_path)
    store = owner.batch.store
    before = store.path.read_bytes()
    for action in (lambda: store.assign_cases((cases[0].case_id,), reviewer_id=ANNOTATOR.user_id),
                   lambda: store.assign_cases(('0' * 32,), reviewer_id=REVIEWER.user_id),
                   lambda: store.update_definition(replace(store.catalogue.definition, project_id='0' * 32))):
        with pytest.raises(ValueError):
            action()
        assert store.path.read_bytes() == before
    with pytest.raises(ValueError):
        Member(ANNOTATOR, ('unknown',))
    with pytest.raises(ValueError):
        Member(ANNOTATOR, ('reviewer', 'reviewer'))


def test_additional_administrator_keeps_explicit_assignment_until_unassigned(tmp_path):
    owner, cases = team(tmp_path)
    store = owner.batch.store
    store.update_members((Member(REVIEWER, ('administrator',)),))
    admin = BatchStore.open(store.path, user=REVIEWER)
    admin.update_case(cases[1].case_id, name='Administrator update', patient_id='P2')
    store = BatchStore.open(store.path, user=owner.current_user)
    store.update_members((Member(REVIEWER, ('reviewer',)),))
    assert store.catalogue.cases[0].reviewer_id == REVIEWER.user_id
    store.assign_cases((cases[0].case_id,), reviewer_id=None)
    assert all(case.reviewer_id is None for case in store.catalogue.cases)
    assert admin.catalogue.definition.owner.user_id == owner.current_user.user_id


def test_requirements_acknowledgement_pinned_and_configuration_changes_detected(tmp_path):
    owner = setup_batch(tmp_path, coverage_requirement='Whole target reviewed')
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    with pytest.raises(ValueError, match='Confirm'):
        store.review_case(case.case_id, 'ready', owner.current_user)
    ready = store.review_case(case.case_id, 'ready', owner.current_user, requirements_confirmed=True)
    assert ready.reviews[-1].requirements_confirmed
    assert ready.reviews[-1].requirements_sha256
    store.update_definition(replace(store.catalogue.definition, completion_requirement='Second check'))
    assert store.catalogue.definition.revision == 2
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match='requirements changed'):
        store.review_case(case.case_id, 'finalized', owner.current_user)
    assert store.path.read_bytes() == before
    assert store.catalogue.case(case.case_id).workflow_state == 'ready'


def test_export_is_permission_checked_and_revocation_blocks_old_snapshot(tmp_path):
    owner, cases = team(tmp_path)
    store = owner.batch.store
    store.review_case(cases[0].case_id, 'ready', owner.current_user)
    selection = (DatasetCaseSelection(cases[0].case_id, TargetCompleteness.COMPLETE_NEGATIVE),)
    destination = tmp_path / 'snapshot.piridataset.json'
    with pytest.raises(ValueError, match='permission'):
        create_dataset_snapshot(store, selection, ANNOTATOR, destination, 'dataset-test')
    assert not destination.exists()
    path, _ = create_dataset_snapshot(store, selection, REVIEWER, destination, 'dataset-test')
    store.assign_cases((cases[0].case_id,), reviewer_id=None)
    with pytest.raises(ValueError, match='permission'):
        export_dataset_package(path, store, tmp_path / 'package', REVIEWER)
    assert not (tmp_path / 'package').exists()


@pytest.mark.parametrize('positive', [False, True])
@pytest.mark.parametrize('ai', [False, True])
def test_partial_grid_never_becomes_complete_volume(tmp_path, positive, ai):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    document, resolver = owner.batch.store.read_case(case.case_id)
    prepared = prepare_workspace(document, resolver)
    mask = document.masks[0]
    # Use the content validator directly to exercise both imported partial grids
    # and explicit AI slice coverage without fabricating a qualified runtime.
    partial = SimpleNamespace(values=np.full((1,) + mask.values.shape[1:], int(positive), dtype=mask.values.dtype),
                              affine=mask.affine, image_associations=mask.image_associations,
                              prediction_provenance=SimpleNamespace(slice_index=0) if ai else None,
                              labels=mask.labels)
    fake = SimpleNamespace(series=document.series, sources=document.sources, masks=(partial,))
    completeness = TargetCompleteness.COMPLETE_POSITIVE if positive else TargetCompleteness.COMPLETE_NEGATIVE
    with pytest.raises(ValueError, match='partial coverage'):
        _case_content(case, case.current, fake, prepared,
                      DatasetCaseSelection(case.case_id, completeness, TargetRole.REVIEWED_CORRECTION))


def test_navigation_only_inspection_is_not_annotation_change(tmp_path):
    owner, cases = team(tmp_path)
    reviewer = session(owner.batch.store, REVIEWER)
    activate(reviewer, cases[0])
    reviewer.set_slice(0, (reviewer.navigation.state(0).slice_index + 1) % 3)
    assert reviewer.batch.dirty(WorkspacePresentation())
    assert not reviewer.batch.content_dirty()
    stroke(reviewer, [(1., 1.)])
    assert reviewer.batch.content_dirty()
