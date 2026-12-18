"""BATCH-E case field schema, revision evidence, comments and saved labels."""
from dataclasses import replace
import json
from uuid import uuid4

import numpy as np
import pytest

from piriview.app.batch_items import BatchItemsSession
from piriview.batch.models import CaseFieldDefinition, SCHEMA_VERSION, decode, encode
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot, load_dataset_snapshot
from piriview.batch.storage import BatchStore
from piriview.ai.contracts import TargetCompleteness
from test_batch import setup_batch, register, activate, checkpoint
from test_batch_permissions import REVIEWER, team, session
from test_file_import import write_nifti


def setup_fields(store):
    fields = (CaseFieldDefinition(uuid4().hex, 'Diagnosis', 'category',
                categories=('Unknown', 'Positive', 'Negative')),
              CaseFieldDefinition(uuid4().hex, 'Score', 'scalar', 'mm'))
    store.update_definition(replace(store.catalogue.definition, case_fields=fields))
    return fields


def test_schema_migration_type_validation_and_used_field_guards(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    definition, case_record = store.catalogue.definition, store.catalogue.case(case.case_id)
    payload = encode(store.catalogue)
    assert decode(payload) == store.catalogue
    assert not case_record.current.fields
    fields = setup_fields(store)
    assert decode(encode(store.catalogue)).definition.case_fields == fields
    for value in (True, float('nan'), 10 ** 500, '7'):
        with pytest.raises(ValueError, match='schema'):
            store.set_case_fields(case.case_id, {fields[1].field_id: value},
                                  user=owner.current_user, expected_checkpoint=case.current.file_id)
    changed = store.set_case_fields(case.case_id, {fields[1].field_id: 0,
        fields[0].field_id: 'Unknown'}, user=owner.current_user,
        expected_checkpoint=case.current.file_id)
    assert len(changed.checkpoints) == 2
    assert {v.field_id: v.value for v in changed.current.fields} == {
        fields[0].field_id: 'Unknown', fields[1].field_id: 0}
    assert changed.current.sha256 == case.current.sha256
    for revised in ((), (replace(fields[1], unit='cm'),),
                    (replace(fields[0], categories=('Positive', 'Negative')), fields[1]),
                    (replace(fields[0], kind='scalar', categories=()), fields[1])):
        with pytest.raises(ValueError, match='Used'):
            store.update_definition(replace(store.catalogue.definition, case_fields=revised))
    store.update_definition(replace(store.catalogue.definition,
        case_fields=(replace(fields[0], name='Result', categories=fields[0].categories + ('Equivocal',)), fields[1])))
    assert BatchStore.open(store.path, user=owner.current_user).catalogue.case(case.case_id) == changed


def test_field_edit_resets_approval_and_isolated_failure_and_noop(tmp_path):
    owner = setup_batch(tmp_path)
    cases = [register(owner, tmp_path, i) for i in (0, 1)]
    store = owner.batch.store
    field = setup_fields(store)[0]
    for case in cases:
        store.review_case(case.case_id, 'finalized', owner.current_user)
    prior = store.catalogue.case(cases[0].case_id)
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match='changed'):
        store.set_case_fields(prior.case_id, {field.field_id: 'Positive'},
            user=owner.current_user, expected_checkpoint=uuid4().hex)
    assert store.path.read_bytes() == before
    updated = store.set_case_fields(prior.case_id, {field.field_id: 'Positive'},
        user=owner.current_user, expected_checkpoint=prior.current.file_id)
    assert updated.workflow_state == 'saved' and len(updated.checkpoints) == 2
    assert store.catalogue.case(cases[1].case_id).workflow_state == 'finalized'
    assert store.set_case_fields(prior.case_id, {field.field_id: 'Positive'},
        user=owner.current_user, expected_checkpoint=updated.current.file_id) == updated
    assert len(store.catalogue.case(prior.case_id).checkpoints) == 2
    assert store.set_case_fields(prior.case_id, {field.field_id: None},
        user=owner.current_user, expected_checkpoint=updated.current.file_id).current.fields == ()


def test_active_review_fields_save_in_same_revision_and_comments_never_reset(tmp_path):
    owner, cases = team(tmp_path)
    store = owner.batch.store
    fields = setup_fields(store)
    reviewer_store = BatchStore.open(store.path, user=REVIEWER)
    current = reviewer_store.catalogue.case(cases[0].case_id)
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match='permission'):
        reviewer_store.set_case_fields(current.case_id, {fields[0].field_id: 'Positive'},
            user=REVIEWER, expected_checkpoint=current.current.file_id)
    assert store.path.read_bytes() == before
    reviewer = session(store, REVIEWER)
    activate(reviewer, current)
    reviewer.batch.pending_case_fields[fields[1].field_id] = 0
    assert reviewer.batch.content_dirty()
    # A normal review Save commits the field value together with the checkpoint.
    saved = checkpoint(reviewer)
    assert saved.current.fields[0].value == 0 and saved.current.fields[0].recorded_by.user_id == REVIEWER.user_id
    reviewer.batch.end()
    comment = reviewer.batch.store.add_comment(saved.case_id, 'Review note', user=REVIEWER)
    assert comment.recorded_by.user_id == REVIEWER.user_id
    ready = reviewer.batch.store.review_case(saved.case_id, 'ready', REVIEWER)
    owner_store = BatchStore.open(store.path, user=owner.current_user)
    cp = ready.current
    owner_store.add_comment(ready.case_id, 'Administrator review', user=owner.current_user)
    assert owner_store.catalogue.case(ready.case_id).current == cp
    assert owner_store.catalogue.case(ready.case_id).workflow_state == 'ready'
    finalized = owner_store.review_case(ready.case_id, 'finalized', owner.current_user)
    before = owner_store.path.read_bytes()
    with pytest.raises(ValueError, match='permission'):
        reviewer_store = BatchStore.open(store.path, user=REVIEWER)
        reviewer_store.add_comment(finalized.case_id, 'late comment', user=REVIEWER)
    assert owner_store.path.read_bytes() == before
    owner_store.add_comment(finalized.case_id, 'Final note', user=owner.current_user)
    assert BatchStore.open(store.path, user=owner.current_user).catalogue.case(finalized.case_id).workflow_state == 'finalized'


def test_blank_label_duplicate_skip_and_semantic_edits(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    mask_id = case.segmentation_ids[0]
    store.review_case(case.case_id, 'finalized', owner.current_user)
    before = store.catalogue.case(case.case_id)
    assert store.edit_label(case.case_id, mask_id, 'add', name='Target A',
        user=owner.current_user, expected_checkpoint=before.current.file_id) is None
    assert store.catalogue.case(case.case_id) == before
    updated = store.edit_label(case.case_id, mask_id, 'add', name='New label', color=(4, 5, 6),
        user=owner.current_user, expected_checkpoint=before.current.file_id)
    assert updated.workflow_state == 'saved' and len(updated.checkpoints) == 2
    new_label = next(label for label in store.case_outline(case.case_id).segmentations[0].labels
                     if label.name == 'New label')
    assert new_label.color == (4, 5, 6)
    renamed = store.edit_label(case.case_id, mask_id, 'rename', value=new_label.value, name='Renamed',
        user=owner.current_user, expected_checkpoint=updated.current.file_id)
    deleted = store.edit_label(case.case_id, mask_id, 'delete', value=new_label.value,
        user=owner.current_user, expected_checkpoint=renamed.current.file_id)
    assert all(label.name != 'Renamed' for label in store.case_outline(case.case_id).segmentations[0].labels)
    assert len(deleted.checkpoints) == 4


def test_dataset_freezes_only_selected_typed_fields(tmp_path):
    owner = setup_batch(tmp_path)
    case = register(owner, tmp_path, 0)
    store = owner.batch.store
    category, scalar = setup_fields(store)
    updated = store.set_case_fields(case.case_id, {category.field_id: 'Negative',
        scalar.field_id: 0}, user=owner.current_user, expected_checkpoint=case.current.file_id)
    store.review_case(updated.case_id, 'finalized', owner.current_user)
    path, snapshot = create_dataset_snapshot(store,
        (DatasetCaseSelection(case.case_id, TargetCompleteness.PARTIAL,
                              field_ids=(scalar.field_id,)),), owner.current_user,
        tmp_path / 'fields.piridataset.json', 'field-dataset')
    frozen = snapshot.metadata['cases'][0]['case_fields']
    assert len(frozen) == 1 and frozen[0]['kind'] == 'scalar' and frozen[0]['value'] == 0
    assert frozen[0]['unit'] == 'mm' and frozen[0]['recorded_by']['user_id'] == owner.current_user.user_id
    assert load_dataset_snapshot(path).metadata['cases'][0]['case_fields'][0]['value'] == 0
    store.add_comment(case.case_id, 'after dataset', user=owner.current_user)
    assert load_dataset_snapshot(path).metadata['cases'][0]['case_fields'] == snapshot.metadata['cases'][0]['case_fields']


def test_bulk_blank_labels_skip_duplicates_without_affecting_other_cases(tmp_path):
    owner = setup_batch(tmp_path)
    first, second = [register(owner, tmp_path, index) for index in (0, 1)]
    store = owner.batch.store
    first_before = store.catalogue.case(first.case_id)
    second_before = store.catalogue.case(second.case_id)
    results = []
    for case in (first_before, second_before):
        results.append(store.edit_label(case.case_id, case.segmentation_ids[0], 'add',
            name='Target A' if case.case_id == first.case_id else 'New cohort label',
            user=owner.current_user, expected_checkpoint=case.current.file_id))
    assert results[0] is None
    assert store.catalogue.case(first.case_id) == first_before
    assert results[1].workflow_state == 'saved'
    assert len(results[1].checkpoints) == len(second_before.checkpoints) + 1


def test_selected_case_field_assignment_preserves_other_cases_and_schema_six(tmp_path):
    owner = setup_batch(tmp_path)
    first, second = [register(owner, tmp_path, index) for index in (0, 1)]
    store = owner.batch.store
    field = CaseFieldDefinition(uuid4().hex, 'Study arm', 'category', categories=('A', 'B'))
    store.review_case(second.case_id, 'finalized', owner.current_user)
    other = store.catalogue.case(second.case_id)
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)),
                            new_field_case_ids=(first.case_id,))
    assert store.catalogue.case(first.case_id).case_field_ids == (field.field_id,)
    assert store.catalogue.case(second.case_id) == other
    assert decode(encode(store.catalogue)) == store.catalogue
    new_case = register(owner, tmp_path, 2)
    assert not store.catalogue.case(new_case.case_id).case_field_ids
    current = store.catalogue.case(new_case.case_id)
    assigned = store.set_case_fields(new_case.case_id, {field.field_id: None},
        user=owner.current_user, expected_checkpoint=current.current.file_id)
    assert assigned.case_field_ids == (field.field_id,)
    assert len(assigned.checkpoints) == len(current.checkpoints)
    assert store.catalogue.case(second.case_id) == other

    legacy = json.loads(encode(store.catalogue))
    legacy['schema_version'] = 6
    for case in legacy['cases']:
        case.pop('case_field_ids')
    migrated = decode(json.dumps(legacy))
    assert SCHEMA_VERSION == 12
    assert all(case.case_field_ids == (field.field_id,) for case in migrated.cases)


def test_reviewer_cannot_assign_project_field_to_an_unassigned_case(tmp_path):
    owner, cases = team(tmp_path)
    store = owner.batch.store
    field = CaseFieldDefinition(uuid4().hex, 'Study arm', 'category', categories=('A',))
    store.update_definition(replace(store.catalogue.definition, case_fields=(field,)),
                            new_field_case_ids=(cases[1].case_id,))
    reviewer = session(store, REVIEWER)
    first = reviewer.batch.store.catalogue.case(cases[0].case_id)
    activate(reviewer, first)
    reviewer.batch.pending_case_fields[field.field_id] = 'A'
    with pytest.raises(ValueError, match='Administrator can add a field'):
        checkpoint(reviewer)
    assert not store.catalogue.case(first.case_id).case_field_ids


def test_add_first_label_to_image_only_case_creates_native_mask_and_saved_revision(tmp_path):
    owner = setup_batch(tmp_path, labels=())
    first, other = (register(owner, tmp_path, index) for index in (0, 1))
    store = owner.batch.store
    assert not first.segmentation_ids
    store.review_case(first.case_id, 'finalized', owner.current_user)
    prior = store.catalogue.case(first.case_id)
    with pytest.raises(ValueError, match='reference'):
        store.edit_label(first.case_id, None, 'add', name='First label',
            reference_dataset_id='unknown', user=owner.current_user,
            expected_checkpoint=prior.current.file_id)
    assert store.catalogue.case(first.case_id) == prior
    result = store.edit_label(first.case_id, None, 'add', name='First label',
        color=(4, 5, 6), user=owner.current_user, expected_checkpoint=prior.current.file_id)
    assert result.workflow_state == 'saved' and len(result.checkpoints) == len(prior.checkpoints) + 1
    assert result.bindings == prior.bindings and len(result.segmentation_ids) == 1
    assert store.catalogue.case(other.case_id) == other
    document, _ = store.read_case(first.case_id)
    mask = document.masks[0]
    assert mask.target_dataset_id == first.bindings[0].dataset_id
    assert mask.values.size == 60
    assert not mask.values.any()
    assert [(label.name, label.color) for label in mask.labels] == [('First label', (4, 5, 6))]
    assert BatchStore.open(store.path, user=owner.current_user).case_outline(first.case_id).segmentations


def test_add_label_requires_a_saved_image_even_with_existing_segmentation(tmp_path):
    owner = setup_batch(tmp_path, labels=())
    scan = owner.scan_import([write_nifti(tmp_path / 'labels.nii',
                              np.ones((3, 4, 5), np.uint8))])
    candidate = scan.candidates[0]
    scan = replace(scan, candidates=(replace(candidate,
        file_volume=replace(candidate.file_volume,
                            label_info=((1, 'Region', None, False, False),))),))
    created, errors = BatchItemsSession(owner.batch, scan).add_ready()
    assert not errors and len(created) == 1
    case = created[0]
    assert not case.bindings and case.segmentation_ids
    original = owner.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Add an image'):
        owner.batch.store.edit_label(case.case_id, case.segmentation_ids[0], 'add',
            name='Extra', user=owner.current_user, expected_checkpoint=case.current.file_id)
    assert owner.batch.store.path.read_bytes() == original
