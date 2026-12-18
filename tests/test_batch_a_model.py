"""Schema 4 item, workflow and deterministic legacy migration contracts."""
from dataclasses import replace
import json
import unittest
from hashlib import sha256

from piriview.batch.models import (Binding, Case, Catalogue, Checkpoint, Definition,
                                   Member, ReviewRecord, decode, encode, definition_digest)
from piriview.core.provenance import Attribution, UserIdentity


OWNER = UserIdentity('local:owner', 'Owner')
REVIEWER = UserIdentity('local:reviewer', 'Reviewer')
AUTHOR = Attribution.capture(OWNER)
ID = '1' * 32
SHA = 'a' * 64


def make_case(images=1, segmentations=(), fusion=False, **changes):
    definition = Definition(ID, 'Study', AUTHOR, required_channels=())
    bindings = tuple(Binding(f'channel{i}', f'image{i}', sha256(f'image{i}'.encode()).hexdigest())
                     for i in range(images))
    item = Case('2' * 32, 'Case', '', bindings, (Checkpoint('3' * 32, SHA, AUTHOR),),
                definition_digest(definition), segmentation_ids=tuple(segmentations),
                fusion_pair=('image0', 'image1') if fusion else None, **changes)
    return definition, item


class BatchAModelTests(unittest.TestCase):
    def test_valid_item_structures_and_separate_segmentation_objects(self):
        for images, segments, fusion in ((1, (), False), (1, ('a',), False),
                                         (2, (), True), (2, ('a', 'b'), True),
                                         (0, ('a', 'b'), False)):
            with self.subTest(images=images, segments=segments):
                definition, case = make_case(images, segments, fusion)
                restored = decode(encode(Catalogue(definition, (case,))))
                self.assertEqual(restored.cases[0].segmentation_ids, segments)
                self.assertEqual(restored.cases[0].fusion_pair, case.fusion_pair)

    def test_unconfigured_two_images_and_empty_item_rejected(self):
        for kwargs in ({'images': 2}, {'images': 0}):
            with self.assertRaises(ValueError):
                make_case(**kwargs)

    def test_revisions_and_exact_checkpoint_workflow(self):
        definition, case = make_case()
        ready = ReviewRecord('4' * 32, 'ready', AUTHOR, case.current.file_id)
        case = replace(case, workflow_state='ready', reviews=(ready,))
        self.assertEqual(case.status, 'Ready')
        returned = ReviewRecord('5' * 32, 'return_saved', AUTHOR, case.current.file_id)
        saved = replace(case, workflow_state='saved', reviews=(ready, returned))
        self.assertEqual(len(saved.checkpoints), 1)
        self.assertEqual(saved.reviews[0], ready)
        finalized = ReviewRecord('6' * 32, 'finalized', AUTHOR, case.current.file_id)
        final = replace(saved, workflow_state='finalized', reviews=saved.reviews + (finalized,))
        self.assertEqual(final.status, 'Finalized')
        revised = replace(final, checkpoints=final.checkpoints + (Checkpoint('7' * 32, SHA, AUTHOR),),
                          workflow_state='saved')
        self.assertEqual(revised.status, 'Saved')
        self.assertEqual(revised.reviews, final.reviews)
        self.assertEqual(decode(encode(Catalogue(definition, (revised,)))), Catalogue(definition, (revised,)))

    def test_legacy_multi_image_marker_and_state_mapping(self):
        definition, case = make_case()
        raw = json.loads(encode(Catalogue(definition, (case,))))
        raw['schema_version'] = 3
        entry = raw['cases'][0]
        entry['bindings'].extend({**entry['bindings'][0], 'dataset_id': f'image{i}',
                                  'channel_id': f'channel{i}',
                                  'content_id': sha256(f'image{i}'.encode()).hexdigest()} for i in (1, 2, 3))
        for checkpoint in entry['checkpoints']:
            checkpoint.pop('bindings')  # pre-BATCH-D checkpoints had only case-level evidence
        for field in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility'):
            entry.pop(field)
        entry['annotators'] = []
        entry['reviewers'] = []
        raw['members'] = []
        for old, expected in (('registered', 'saved'), ('in_progress', 'saved'),
                              ('ready', 'saved'), ('changes_requested', 'saved'),
                              ('approved', 'ready')):
            with self.subTest(legacy=old):
                entry['workflow_state'] = old
                original = json.dumps(raw).encode()
                migrated = decode(original)
                item = migrated.cases[0]
                self.assertEqual(item.workflow_state, expected)
                self.assertNotEqual(item.workflow_state, 'finalized')
                self.assertEqual(item.structure_compatibility, 'legacy_needs_structure_review')
                self.assertEqual(len(item.bindings), 4)
                self.assertIsNone(item.fusion_pair)
                self.assertEqual(decode(original), migrated)
                self.assertEqual(decode(encode(migrated)), migrated)

    def test_legacy_role_mapping_is_bounded(self):
        definition, case = make_case()
        raw = json.loads(encode(Catalogue(definition, (case,))))
        raw['schema_version'] = 3
        raw['members'] = [dict(user=dict(user_id='local:annotator', username='Annotator'), roles=['annotator']),
                          dict(user=dict(user_id=REVIEWER.user_id, username=REVIEWER.username),
                               roles=['annotator', 'reviewer'])]
        entry = raw['cases'][0]
        for field in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility'):
            entry.pop(field)
        entry['annotators'] = ['local:annotator', REVIEWER.user_id]
        entry['reviewers'] = [REVIEWER.user_id]
        migrated = decode(json.dumps(raw).encode())
        self.assertEqual(migrated.members, (Member(REVIEWER, ('reviewer',)),))
        self.assertEqual(migrated.cases[0].reviewer_id, REVIEWER.user_id)

    def test_legacy_ready_record_is_evidence_not_current_finalization(self):
        definition, case = make_case()
        raw = json.loads(encode(Catalogue(definition, (case,))))
        raw['schema_version'] = 3
        entry = raw['cases'][0]
        for field in ('reviewer_id', 'segmentation_ids', 'fusion_pair', 'structure_compatibility'):
            entry.pop(field)
        entry.update(annotators=[], reviewers=[], workflow_state='ready')
        entry['reviews'] = [dict(review_id='4' * 32, action='ready', recorded_by={
            'user_id': AUTHOR.user_id, 'username': AUTHOR.username,
            'recorded_at': AUTHOR.recorded_at, 'origin': AUTHOR.origin},
            checkpoint_file_id=case.current.file_id, note='', requirements_confirmed=False,
            requirements_sha256=None)]
        migrated = decode(json.dumps(raw).encode()).cases[0]
        self.assertEqual(migrated.workflow_state, 'saved')
        self.assertEqual(migrated.reviews[0].action, 'legacy_ready')


if __name__ == '__main__':
    unittest.main()
