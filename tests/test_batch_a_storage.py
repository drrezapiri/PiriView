"""BATCH-A authoritative catalogue transactions; no viewer or pixel data needed."""
from dataclasses import replace
import json
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from types import SimpleNamespace

from piriview.batch.models import (Binding, Case, Checkpoint, Definition, Member,
                                   encode, definition_digest)
from piriview.batch.storage import BatchStore, scientific_checkpoint_equal
from piriview.core.provenance import Attribution, UserIdentity


ADMIN = UserIdentity('local:admin', 'Admin')
OTHER_ADMIN = UserIdentity('local:other-admin', 'Other Admin')
REVIEWER = UserIdentity('local:reviewer', 'Reviewer')


class BatchAStorageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        definition = Definition('1' * 32, 'Study', Attribution.capture(ADMIN),
                                required_channels=())
        self.store = BatchStore.create(Path(self.folder.name) / 'study.piribatch',
                                       definition, user=ADMIN)
        cases = tuple(Case(str(i) * 32, 'Case ' + str(i), '', (),
                           (Checkpoint(str(i + 2) * 32, 'a' * 64, Attribution.capture(ADMIN)),),
                           definition_digest(definition), segmentation_ids=('seg-' + str(i),))
                      for i in (2, 3))
        self.store._publish(replace(self.store.catalogue, cases=cases))
        self.case, self.other_case = cases

    def test_ready_finalize_direct_and_return_preserve_checkpoint_and_history(self):
        case_id = self.case.case_id
        ready = self.store.review_case(case_id, 'ready', ADMIN)
        self.assertEqual(ready.workflow_state, 'ready')
        returned = self.store.review_case(case_id, 'return_saved', ADMIN)
        self.assertEqual(returned.workflow_state, 'saved')
        self.assertEqual(returned.checkpoints, ready.checkpoints)
        self.assertEqual([r.action for r in returned.reviews], ['ready', 'return_saved'])
        self.assertEqual([r.checkpoint_file_id for r in returned.reviews],
                         [ready.current.file_id] * 2)
        self.assertEqual(returned.reviews[-1].recorded_by.user_id, ADMIN.user_id)
        final = self.store.review_case(case_id, 'finalized', ADMIN)
        self.assertEqual(final.workflow_state, 'finalized')
        returned = self.store.review_case(case_id, 'return_saved', ADMIN)
        self.assertEqual(returned.workflow_state, 'saved')
        self.assertEqual(returned.current, ready.current)
        self.assertEqual(BatchStore.open(self.store.path, user=ADMIN).catalogue.case(case_id), returned)

    def test_requirements_confirmation_matches_exact_transition(self):
        definition = replace(self.store.catalogue.definition,
                             coverage_requirement='Whole target reviewed')
        self.store.update_definition(definition)
        case_id = self.case.case_id
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            self.store.review_case(case_id, 'finalized', ADMIN)
        self.assertEqual(self.store.path.read_bytes(), before)
        finalized = self.store.review_case(case_id, 'finalized', ADMIN,
                                           requirements_confirmed=True)
        self.assertTrue(finalized.reviews[-1].requirements_confirmed)
        self.assertIsNotNone(finalized.reviews[-1].requirements_sha256)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already finalized'):
            self.store.review_case(case_id, 'finalized', ADMIN)
        self.assertEqual(self.store.path.read_bytes(), before)

    def test_ready_finalization_reuses_pinned_requirements_and_detects_change(self):
        definition = replace(self.store.catalogue.definition,
                             coverage_requirement='Whole target reviewed')
        self.store.update_definition(definition)
        case_id = self.case.case_id
        ready = self.store.review_case(case_id, 'ready', ADMIN,
                                       requirements_confirmed=True)
        finalized = self.store.review_case(case_id, 'finalized', ADMIN)
        self.assertEqual(finalized.workflow_state, 'finalized')
        self.assertEqual(finalized.current, ready.current)

        other_id = self.other_case.case_id
        self.store.review_case(other_id, 'ready', ADMIN, requirements_confirmed=True)
        changed = replace(self.store.catalogue.definition,
                          completion_requirement='Second check')
        self.store.update_definition(changed)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'requirements changed'):
            self.store.review_case(other_id, 'finalized', ADMIN)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.catalogue.case(other_id).workflow_state, 'ready')

    def test_mixed_bulk_finalization_is_atomic_and_confirms_only_saved_cases(self):
        definition = replace(self.store.catalogue.definition,
                             coverage_requirement='Whole target reviewed')
        self.store.update_definition(definition)
        ready = self.store.review_case(self.case.case_id, 'ready', ADMIN,
                                       requirements_confirmed=True)
        case_ids = (ready.case_id, self.other_case.case_id)
        before = self.store.path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            self.store.review_cases(case_ids, 'finalized', ADMIN)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual([self.store.catalogue.case(case_id).workflow_state
                          for case_id in case_ids], ['ready', 'saved'])
        finalized = self.store.review_cases(case_ids, 'finalized', ADMIN,
                                            requirements_confirmed=True)
        self.assertEqual([case.workflow_state for case in finalized],
                         ['finalized', 'finalized'])

    def test_assignment_visibility_permissions_and_demote(self):
        self.store.update_members((Member(REVIEWER, ('reviewer',)),
                                   Member(OTHER_ADMIN, ('administrator',))))
        self.store.assign_cases((self.case.case_id,), reviewer_id=REVIEWER.user_id)
        reader = BatchStore.open(self.store.path, user=REVIEWER)
        self.assertEqual(reader.visible_cases(), (reader.catalogue.case(self.case.case_id),))
        self.assertFalse(reader.permits('read', case_id=self.other_case.case_id))
        self.assertTrue(reader.permits('edit', case_id=self.case.case_id))
        self.store.review_case(self.case.case_id, 'finalized', ADMIN)
        reader = BatchStore.open(self.store.path, user=REVIEWER)
        self.assertFalse(reader.permits('edit', case_id=self.case.case_id))
        self.assertTrue(reader.permits('read', case_id=self.case.case_id))
        before = self.store.catalogue.case(self.case.case_id)
        self.store.assign_cases((self.case.case_id,), reviewer_id=None)
        self.assertEqual(self.store.catalogue.case(self.case.case_id).workflow_state, 'finalized')
        self.assertEqual(self.store.catalogue.case(self.case.case_id).reviews, before.reviews)
        self.store.assign_cases((self.case.case_id,), reviewer_id=REVIEWER.user_id)
        self.store.update_members((Member(OTHER_ADMIN, ('reviewer',)),))
        self.assertIsNone(self.store.catalogue.case(self.case.case_id).reviewer_id)
        self.assertTrue(self.store.permits('admin'))  # creator is the permanent Administrator
        self.assertFalse(BatchStore.open(self.store.path, user=OTHER_ADMIN).permits('admin'))

    def test_legacy_read_only_navigation_and_explicit_atomic_assignment_upgrade(self):
        self.store.update_members((Member(REVIEWER, ('reviewer',)),))
        raw = json.loads(self.store.path.read_bytes())
        raw['schema_version'] = 3
        for case in raw['cases']:
            for checkpoint in case['checkpoints']:
                checkpoint.pop('bindings')  # original schema 3 representation
            case['bindings'] = [dict(channel_id='image', dataset_id='source-' + case['case_id'],
                                     content_id=sha256(case['case_id'].encode()).hexdigest(),
                                     study_id='', series_id='')]
            for key in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility'):
                case.pop(key)
            case['annotators'] = []
            case['reviewers'] = []
            case['workflow_state'] = 'registered'
        self.store.path.write_text(json.dumps(raw))
        original = self.store.path.read_bytes()
        legacy = BatchStore.open(self.store.path, user=ADMIN)
        legacy.set_resume(self.case.case_id)
        with legacy.activating(self.case.case_id):
            pass
        self.assertEqual(self.store.path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, 'Upgrade legacy'):
            legacy.assign_cases((self.case.case_id,), reviewer_id=REVIEWER.user_id)
        self.assertEqual(self.store.path.read_bytes(), original)
        with patch('piriview.batch.storage.atomic_write', side_effect=OSError('failed')):
            with self.assertRaises(OSError):
                legacy.assign_cases((self.case.case_id,), reviewer_id=REVIEWER.user_id,
                                    upgrade_legacy=True)
        self.assertEqual(self.store.path.read_bytes(), original)
        self.assertIsNone(legacy.catalogue.case(self.case.case_id).reviewer_id)
        legacy.assign_cases((self.case.case_id,), reviewer_id=REVIEWER.user_id,
                            upgrade_legacy=True)
        self.assertEqual(self.store.path.with_name(self.store.path.name + '.schema3.bak').read_bytes(), original)
        self.assertEqual(BatchStore.open(self.store.path, user=ADMIN).catalogue.case(
            self.case.case_id).reviewer_id, REVIEWER.user_id)

    def test_checkpoint_comparison_excludes_inspection_but_detects_content(self):
        def archive(name, navigation, mask):
            path = Path(self.folder.name) / name
            with zipfile.ZipFile(path, 'w') as output:
                output.writestr('manifest.json', json.dumps({'navigation': navigation,
                    'ui_state': {'window': navigation}, 'project_provenance': {'time': navigation},
                    'masks': [{'segmentation_id': 'separate-object'}]}))
                output.writestr('masks/0.npy', mask)
            return path
        first = archive('first.piriview', 1, b'original mask')
        second = archive('second.piriview', 2, b'original mask')
        changed = archive('changed.piriview', 2, b'changed mask')
        self.assertTrue(scientific_checkpoint_equal(first, second))
        self.assertFalse(scientific_checkpoint_equal(first, changed))

    def test_legacy_multi_image_source_mutation_is_blocked_transactionally(self):
        bindings = tuple(Binding('channel' + str(i), 'source' + str(i),
                                 sha256(str(i).encode()).hexdigest()) for i in range(3))
        legacy = replace(self.case, bindings=bindings,
                         checkpoints=tuple(replace(cp, bindings=bindings) for cp in self.case.checkpoints),
                         structure_compatibility='legacy_needs_structure_review')
        self.store._publish(replace(self.store.catalogue,
            cases=(legacy, self.other_case)))
        before = self.store.path.read_bytes()
        capture = SimpleNamespace(project_provenance=SimpleNamespace(
            last_saved_by=Attribution.capture(ADMIN)))
        def staged(_capture, path):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b'staged checkpoint')
        with patch('piriview.batch.storage.save_workspace', side_effect=staged), \
             patch('piriview.batch.storage.ProjectSerializer.load', return_value=object(), create=True), \
             patch('piriview.batch.storage.source_bindings', return_value=bindings[:2]):
            with self.assertRaisesRegex(ValueError, 'Original case sources changed'):
                self.store.write_case(capture, user=ADMIN, case_id=legacy.case_id)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.catalogue.case(legacy.case_id).bindings, bindings)


if __name__ == '__main__':
    unittest.main()
