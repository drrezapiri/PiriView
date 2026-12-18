"""AI-09 reference intake, leakage, persistence, permissions and UI safeguards."""
from dataclasses import replace
import json
from threading import Event

import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness, TargetRole, decode_record, encode_record
from piriview.ai.contracts.preparation import ExperimentCaseSelection, ExperimentOptions, SegmentationRecipe
from piriview.app.batch import DirectCaseSpec
from piriview.app.importing import ImportChoice, ImportRole
from piriview.batch.dataset import DatasetCaseSelection, create_dataset_snapshot
from piriview.batch.experiment import (freeze_experiment, open_experiment_dataset,
    preparation_environment, propose_partitions, review_experiment, verify_experiment)
from piriview.batch.models import Member
from piriview.batch.package import export_dataset_package
from piriview.batch.storage import BatchStore
from piriview.core.provenance import UserIdentity
from test_batch import setup_batch
from test_file_import import write_nifti


def dataset(tmp_path, *, count=4, partial=False, negative=(), role=TargetRole.REFERENCE,
            groups=None, duplicate_image=False, duplicate_mask=False, slices=False, cropped=False,
            multiclass=False):
    controller = setup_batch(tmp_path, labels=())
    paths = []
    for i in range(count):
        values = np.arange(60, dtype=np.int16).reshape(3, 4, 5) + (0 if duplicate_image else i * 100)
        if duplicate_image:
            values = values.astype((np.uint16, np.int32, np.float32, np.float64)[i])
        mask = np.zeros((2 if cropped else 3, 4, 1 if slices else 5), dtype=np.uint8)
        if i not in negative:
            mask.flat[:1 if duplicate_mask else i + 1] = 1
            if multiclass:
                mask.flat[-1] = 2
        image = write_nifti(tmp_path / f'image{i}.nii', values)
        affine = np.eye(4)
        if slices:
            affine[2, 3] = i
        annotation = write_nifti(tmp_path / f'mask{i}.nii', mask, affine)
        labels = {'1': 'Lesion', **({'2': 'Organ'} if multiclass else {})}
        (tmp_path / f'mask{i}_labels.json').write_text(json.dumps({'labels': labels}))
        paths.extend((image, annotation))
    scan = controller.scan_import(paths)
    choices, specs = [], []
    for i in range(count):
        image = next(item for item in scan.candidates if item.name == f'image{i}.nii')
        mask = next(item for item in scan.candidates if item.name == f'mask{i}.nii')
        choices.extend((ImportChoice(image.key, ImportRole.IMAGE, reviewed=True),
                        ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True)))
        specs.append(DirectCaseSpec(image.key, f'External pair {i}', groups[i] if groups else f'Patient {i}'))
    cases = controller.batch.add_associated_cases(scan, choices, specs)
    store = controller.batch.store
    for case in cases:
        store.review_case(case.case_id, 'ready', controller.current_user)
    selections = tuple(DatasetCaseSelection(case.case_id,
        TargetCompleteness.PARTIAL if partial else TargetCompleteness.COMPLETE_NEGATIVE if i in negative
        else TargetCompleteness.COMPLETE_POSITIVE, role) for i, case in enumerate(cases))
    path, snapshot = create_dataset_snapshot(store, selections, controller.current_user,
        tmp_path / 'source.piridataset.json', 'external-annotations')
    choices = tuple(ExperimentCaseSelection(record.case_id, detail['segmentations'][0]['segmentation_id'],
        ('train', 'validation', 'test', 'external')[i % 4])
        for i, (record, detail) in enumerate(zip(snapshot.cases, snapshot.metadata['cases'])))
    options = ExperimentOptions(SegmentationRecipe(('image',), ('Lesion',)), choices, 42, True,
                                str(tmp_path / 'future-training'))
    return controller, path, snapshot, options


def test_imported_references_freeze_verify_without_redraw_or_viewer_mutation(tmp_path):
    c, path, snapshot, options = dataset(tmp_path)
    stamp = c.project_stamp()
    environment = preparation_environment()
    raw = path.read_bytes()
    review = c.batch.review_experiment(path, options, environment)
    assert review['summary']['train']['label_positive_cases']['Lesion'] == 1
    assert review['fit_partition'] == review['augmentation_partition'] == 'train'
    assert review['backend_generation'] == 'blocked_until_AI10_adapter_validation'
    assert all(case['role'] == 'reference' for case in review['cases'])
    assert all(case['labels'][0]['source_value'] == 1 for case in review['cases'])
    with pytest.raises(TypeError):
        review['summary']['train']['cases'] = 100
    target = tmp_path / 'frozen.piriexperiment.json'
    result, experiment = c.batch.freeze_experiment(target, review, environment, confirmed=True)
    assert c.batch.verify_experiment(result, environment) == experiment
    assert decode_record(target.read_bytes()) == experiment
    assert not (tmp_path / 'future-training').exists()
    assert c.project_stamp() == stamp and path.read_bytes() == raw
    assert all(len(case.checkpoints) == 1 for case in c.batch.store.catalogue.cases)
    assert experiment.initialization.mode.value == 'scratch'
    with pytest.raises(FileExistsError):
        c.batch.freeze_experiment(target, review, environment, confirmed=True)


def test_patient_groups_deterministic_and_external_studies_stay_together(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, count=5, groups=('A', 'B', 'C', 'D', 'A'))
    partition = propose_partitions(snapshot, 19)
    assert partition[snapshot.cases[0].case_id] == partition[snapshot.cases[4].case_id]
    assert partition == propose_partitions(replace(snapshot, cases=tuple(reversed(snapshot.cases))), 19)
    held = propose_partitions(snapshot, 19, external=(snapshot.cases[0].case_id,))
    assert held[snapshot.cases[0].case_id] == held[snapshot.cases[4].case_id] == 'external'
    cases = list(options.cases); cases[4] = replace(cases[4], partition='validation')
    with pytest.raises(ValueError, match='patient group leakage'):
        review_experiment(path, c.batch.store, replace(options, cases=tuple(cases)), preparation_environment())
    with pytest.raises(ValueError, match='three independent'):
        propose_partitions(snapshot, 19, excluded=tuple(case.case_id for case in snapshot.cases[2:]))


@pytest.mark.parametrize('change,match', [
    ({'channels': ('unknown',)}, 'mapped recipe channel'),
    ({'labels': ('Wrong label',)}, 'explicit matching name'),
    ({'dimensionality': '2d_axial'}, 'valid, complete native axial slice'),
])
def test_explicit_channel_label_and_2d_mappings(tmp_path, change, match):
    c, path, snapshot, options = dataset(tmp_path)
    with pytest.raises(ValueError, match=match):
        review_experiment(path, c.batch.store, replace(options, recipe=replace(options.recipe, **change)), preparation_environment())


def test_partial_3d_does_not_become_complete_but_explicit_2d_is_supported(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, partial=True)
    environment = preparation_environment()
    with pytest.raises(ValueError, match='complete whole-grid'):
        review_experiment(path, c.batch.store, options, environment)
    cases = tuple(replace(case, slice_index=0, slice_completeness='complete_positive', slice_reviewed=True)
                  for case in options.cases)
    # Imported masks differ across volumes but each happens to mark the same z=0 pixel.
    # Keeping all positive-mask duplicates across splits is intentionally rejected.
    two_d = replace(options, cases=cases, recipe=replace(options.recipe, dimensionality='2d_axial'))
    with pytest.raises(ValueError, match='Duplicate decoded'):
        review_experiment(path, c.batch.store, two_d, environment)
    cases = list(cases)
    # z=1..3 are negative in different cases; negatives are explicit, not inferred from missing coverage.
    for i in (1, 2, 3):
        cases[i] = replace(cases[i], slice_index=4, slice_completeness='complete_negative')
    review = review_experiment(path, c.batch.store, replace(two_d, cases=tuple(cases)), environment)
    assert review['cases'][0]['source_completeness'] == 'partial'
    assert review['cases'][0]['coverage']['kind'] == 'native_axial_slice'
    assert review['summary']['test']['complete_negative'] == 1
    bad = list(cases); bad[1] = replace(bad[1], slice_index=500)
    with pytest.raises(ValueError, match='valid, complete native axial slice'):
        review_experiment(path, c.batch.store, replace(two_d, cases=tuple(bad)), environment)


def test_identical_empty_masks_are_valid_explicit_negatives(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, negative=(1, 2, 3))
    review = review_experiment(path, c.batch.store, options, preparation_environment())
    assert review['summary']['validation']['complete_negative'] == 1
    assert review['summary']['test']['complete_negative'] == 1


def test_nonempty_annotation_duplicates_across_partitions_fail(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, duplicate_mask=True)
    with pytest.raises(ValueError, match='Duplicate decoded'):
        review_experiment(path, c.batch.store, options, preparation_environment())


def test_equivalent_images_with_different_numeric_encodings_cannot_leak(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, duplicate_image=True)
    with pytest.raises(ValueError, match='Duplicate decoded'):
        review_experiment(path, c.batch.store, options, preparation_environment())


def test_native_single_planes_are_case_specific_not_broadcast(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, partial=True, slices=True)
    selections = tuple(replace(case, slice_index=i, slice_completeness='complete_positive', slice_reviewed=True)
                       for i, case in enumerate(options.cases))
    options = replace(options, recipe=replace(options.recipe, dimensionality='2d_axial'), cases=selections)
    review = review_experiment(path, c.batch.store, options, preparation_environment())
    assert [case['coverage']['slice_index'] for case in review['cases']] == [0, 1, 2, 3]
    selections = list(selections); selections[1] = replace(selections[1], slice_index=0)
    with pytest.raises(ValueError, match='exact selected native plane'):
        review_experiment(path, c.batch.store, replace(options, cases=tuple(selections)), preparation_environment())


def test_cropped_roi_is_not_whole_2d_plane(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, partial=True, slices=True, cropped=True)
    selections = tuple(replace(case, slice_index=i, slice_completeness='complete_positive', slice_reviewed=True)
                       for i, case in enumerate(options.cases))
    options = replace(options, recipe=replace(options.recipe, dimensionality='2d_axial'), cases=selections)
    with pytest.raises(ValueError, match='cropped ROI'):
        review_experiment(path, c.batch.store, options, preparation_environment())


def test_multiclass_label_semantics_and_unmapped_foreground(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, multiclass=True)
    with pytest.raises(ValueError, match='Unmapped foreground'):
        review_experiment(path, c.batch.store, options, preparation_environment())
    options = replace(options, recipe=replace(options.recipe, labels=('Organ', 'Lesion'), task='multiclass'))
    review = review_experiment(path, c.batch.store, options, preparation_environment())
    assert [item['source_value'] for item in review['cases'][0]['labels']] == [2, 1]
    assert [item['output_value'] for item in review['cases'][0]['labels']] == [1, 2]


def test_missing_annotation_is_excluded_not_background(tmp_path):
    c, _, snapshot, options = dataset(tmp_path, negative=(3,))
    path, _ = create_dataset_snapshot(c.batch.store, tuple(DatasetCaseSelection(case.case_id,
        TargetCompleteness.MISSING if i == 3 else TargetCompleteness.COMPLETE_POSITIVE)
        for i, case in enumerate(c.batch.store.catalogue.cases)), c.current_user,
        tmp_path / 'missing.piridataset.json', 'missing-target')
    with pytest.raises(ValueError, match='Missing annotations'):
        review_experiment(path, c.batch.store, options, preparation_environment())
    choices = list(options.cases)
    choices[3] = replace(choices[3], partition='excluded', exclusion_reason='No reference target')
    review = review_experiment(path, c.batch.store, replace(options, cases=tuple(choices)), preparation_environment())
    assert review['summary']['excluded']['missing'] == 1


def test_snapshot_self_hash_cannot_bypass_checkpoint_ownership_evidence(tmp_path):
    from piriview.batch.experiment import fingerprint
    c, path, snapshot, options = dataset(tmp_path)
    payload = snapshot.to_dict()
    payload['metadata']['cases'][0]['segmentations'][0]['content_sha256'] = '0' * 64
    payload['content_sha256'] = fingerprint({key: payload[key] for key in ('dataset_id', 'revision', 'cases', 'metadata')})
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match='does not match its owned checkpoint'):
        review_experiment(path, c.batch.store, options, preparation_environment())


def test_predictions_rejected_corrections_need_exact_approval(tmp_path):
    c, path, snapshot, options = dataset(tmp_path, role=TargetRole.PREDICTION)
    with pytest.raises(ValueError, match='Predictions cannot'):
        review_experiment(path, c.batch.store, options, preparation_environment())
    correction_path, _ = create_dataset_snapshot(c.batch.store,
        tuple(DatasetCaseSelection(case.case_id, TargetCompleteness.COMPLETE_POSITIVE,
                                   TargetRole.REVIEWED_CORRECTION) for case in c.batch.store.catalogue.cases),
        c.current_user, tmp_path / 'corrections.piridataset.json', 'corrections')
    assert review_experiment(correction_path, c.batch.store, options, preparation_environment())
    for case in c.batch.store.catalogue.cases:
        c.batch.store.review_case(case.case_id, 'finalized', c.current_user)
    assert review_experiment(correction_path, c.batch.store, options, preparation_environment())


def test_freeze_requires_review_and_invalidates_changed_environment_and_files(tmp_path):
    c, path, snapshot, options = dataset(tmp_path)
    environment = preparation_environment()
    review = review_experiment(path, c.batch.store, options, environment)
    target = tmp_path / 'new.piriexperiment.json'
    with pytest.raises(ValueError, match='Explicitly approve'):
        freeze_experiment(target, c.batch.store, review, environment)
    with pytest.raises(ValueError, match='changed since review'):
        freeze_experiment(target, c.batch.store, review, dict(environment, numpy='changed'), confirmed=True)
    image = tmp_path / 'image0.nii'
    image.write_bytes(image.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='missing or changed'):
        freeze_experiment(target, c.batch.store, review, environment, confirmed=True)
    assert not target.exists()


def test_copied_dataset_works_when_originals_unavailable_and_detects_package_changes(tmp_path):
    c, path, snapshot, options = dataset(tmp_path)
    package = export_dataset_package(path, c.batch.store, tmp_path / 'copy.piridataset', c.current_user)
    for original in tmp_path.glob('image*.nii'):
        original.rename(original.with_suffix('.offline'))
    environment = preparation_environment()
    review = review_experiment(package.root, c.batch.store, options, environment)
    assert review['retention'] == 'copied_originals'
    target, _ = freeze_experiment(tmp_path / 'frozen.piriexperiment.json', c.batch.store,
                                   review, environment, confirmed=True)
    assert verify_experiment(target, c.batch.store, environment)
    copied = package.cases[0].source_paths[0][1]
    copied.write_bytes(copied.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='missing or changed'):
        verify_experiment(target, c.batch.store, environment)


def test_permissions_and_exclusion_boundaries(tmp_path):
    c, path, snapshot, options = dataset(tmp_path)
    user = UserIdentity('local:reviewer', 'Reviewer')
    store = c.batch.store
    store.update_members((Member(user, ('reviewer',)),))
    store.assign_cases((store.catalogue.cases[0].case_id,), reviewer_id=user.user_id)
    limited = BatchStore.open(store.path, user=user)
    with pytest.raises(ValueError, match='permission denied'):
        open_experiment_dataset(path, limited)
    cases = list(options.cases)
    cases[3] = replace(cases[3], partition='excluded', exclusion_reason='External acquisition not in this task')
    review = review_experiment(path, store, replace(options, cases=tuple(cases)), preparation_environment())
    assert review['summary']['excluded']['cases'] == 1
    assert review['cases'][3]['exclusion_reason']
    with pytest.raises(ValueError, match='Account for every'):
        review_experiment(path, store, replace(options, cases=options.cases[:3]), preparation_environment())


def test_cancellation_no_publication_and_output_never_replaced(tmp_path):
    c, path, snapshot, options = dataset(tmp_path)
    environment = preparation_environment()
    review = review_experiment(path, c.batch.store, options, environment)
    cancelled = Event(); cancelled.set()
    with pytest.raises(Exception, match='cancel'):
        freeze_experiment(tmp_path / 'cancelled.piriexperiment.json', c.batch.store,
                          review, environment, confirmed=True, cancel=cancelled)
    assert not (tmp_path / 'cancelled.piriexperiment.json').exists()
    (tmp_path / 'future-training').mkdir()
    with pytest.raises(ValueError, match='replacement is never allowed'):
        review_experiment(path, c.batch.store, options, environment)


def test_strict_recipe_and_options_fail_closed(tmp_path):
    with pytest.raises(ValueError, match='arbitrary trainer'):
        SegmentationRecipe(('image',), ('Lesion',), normalization='custom_python')
    with pytest.raises(ValueError, match='Duplicate ordered'):
        SegmentationRecipe(('image', 'Image'), ('Lesion',))
    with pytest.raises(ValueError, match='Binary tasks'):
        SegmentationRecipe(('image',), ('A', 'B'))
    # TRAIN-02G made this a legacy boolean, not a mandatory review gate.
    # Dataset-derived patient-group leakage is still rejected by review_experiment.
    for invalid in (None, 0, 1, 'false'):
        with pytest.raises(ValueError, match='Invalid legacy grouping flag'):
            ExperimentOptions(SegmentationRecipe(('image',), ('A',)),
                (ExperimentCaseSelection('case', 'map', 'train'),), 42, invalid, str(tmp_path / 'output'))
    options = ExperimentOptions(SegmentationRecipe(('image',), ('A',)),
        (ExperimentCaseSelection('case', 'map', 'train'),), 42, False, str(tmp_path / 'output'))
    assert ExperimentOptions.from_dict(json.loads(json.dumps(options.to_dict()))).patient_groups_reviewed is False
    payload = json.loads(json.dumps(SegmentationRecipe(('image',), ('A',)).to_dict()))
    payload['trainer_code'] = 'print(1)'
    with pytest.raises(ValueError, match='Unsupported or incomplete'):
        SegmentationRecipe.from_dict(payload)


def test_frozen_record_tampering_is_rejected(tmp_path):
    c, path, snapshot, options = dataset(tmp_path)
    environment = preparation_environment()
    review = review_experiment(path, c.batch.store, options, environment)
    target, record = freeze_experiment(tmp_path / 'record.piriexperiment.json', c.batch.store,
                                       review, environment, confirmed=True)
    payload = record.to_dict()
    payload['parameters']['summary']['train']['cases'] = 99
    target.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match='no longer matches'):
        verify_experiment(target, c.batch.store, environment)
