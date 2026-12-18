"""Native export and project-to-experiment integration keep existing owners."""
from dataclasses import replace
import json
from pathlib import Path
from threading import Event

import nibabel as nib
import numpy as np
import pytest

from piriview.ai.contracts import TargetCompleteness, TargetRole
from piriview.batch.dataset import DatasetCaseSelection
from piriview.batch.exporting import export_cases
from piriview.core.provenance import UserIdentity
from piriview.project.exporting import export_project_files
from piriview.project.service import capture_workspace
from piriview.project.sources import hash_file
from test_batch_experiment import dataset
from test_project import rich_workspace
from test_batch_inference import batch, run, accept


def capture_case(controller, case):
    document, resolver = controller.batch.store.read_case(case.case_id)
    prepared = controller.prepare_project(document, resolver)
    return capture_workspace(prepared.imaging, prepared.segmentation, prepared.navigation,
        prepared.presentation, prepared.measurements, prepared.three_d,
        prepared.project_provenance, controller.current_user, prepared.analyses)


@pytest.mark.parametrize('cropped', [False, True])
def test_export_cases_preserves_separate_native_grids_values_labels_and_checksums(tmp_path, cropped):
    c, _, _, _ = dataset(tmp_path, count=2, cropped=cropped, partial=cropped, multiclass=True)
    cases = c.batch.store.catalogue.cases
    before = c.project_stamp(), c.batch.store.path.read_bytes()
    target = c.batch.export_case_files(tuple(case.case_id for case in cases), tmp_path / 'export',
                                      include_names=True, binary_masks=True)
    project = json.loads((target / 'project_manifest.json').read_text())
    assert len(project['cases']) == 2
    for entry, case in zip(project['cases'], cases):
        folder = target / entry['folder']
        document, _ = c.batch.store.read_case(case.case_id)
        manifest = json.loads((folder / 'case_manifest.json').read_text())
        assert hash_file(folder / 'case_manifest.json') == entry['manifest_sha256']
        assert manifest['context']['checkpoint_sha256'] == case.current.sha256
        assert manifest['context']['case_name'] == case.name
        assert manifest['images'][0]['channel'] == 'image'
        image_stem = Path(document.series[0].descriptor.source_path).stem
        assert manifest['images'][0]['file'] == f'images/{image_stem}.nii.gz'
        image = nib.load(folder / manifest['images'][0]['file'])
        original = nib.load(document.series[0].descriptor.source_path)
        np.testing.assert_array_equal(np.asarray(image.dataobj), np.asarray(original.dataobj))
        output = manifest['segmentations'][0]
        mask = nib.load(folder / output['file'])
        np.testing.assert_array_equal(np.asarray(mask.dataobj).transpose(2, 1, 0), document.masks[0].values)
        np.testing.assert_allclose(mask.affine, np.diag([-1., -1., 1., 1.]) @ document.masks[0].affine)
        assert (mask.shape != image.shape) is cropped
        assert output['reference_image'] == manifest['images'][0]['file']
        labels = json.loads((folder / output['labels_file']).read_text())
        assert labels['labels'] == {'1': 'Lesion', '2': 'Organ'}
        assert all(label['origin'] == 'imported' for label in output['labels'])
        for binary in output['binary_masks']:
            values = np.asarray(nib.load(folder / binary['file']).dataobj).transpose(2, 1, 0)
            np.testing.assert_array_equal(values, document.masks[0].values == binary['source_label_value'])
        for path, sha in manifest['sha256'].items():
            assert hash_file(folder / path) == sha
    assert (c.project_stamp(), c.batch.store.path.read_bytes()) == before
    with pytest.raises(FileExistsError):
        c.batch.export_case_files((cases[0].case_id,), target)


def test_project_menu_export_uses_captured_workspace_without_changing_live_project(tmp_path):
    c, _, _, _ = dataset(tmp_path, count=1)
    capture = capture_case(c, c.batch.store.catalogue.cases[0])
    before = c.project_stamp(), c.projects.path
    target = export_project_files(capture, tmp_path / 'single')
    assert sorted(path.name for path in target.iterdir()) == ['case_001']
    manifest = json.loads((target / 'case_001' / 'case_manifest.json').read_text())
    assert len(manifest['images']) == len(manifest['segmentations']) == 1
    assert manifest['names_included'] is False
    assert manifest['segmentations'][0]['name'] == 'Segmentation 1'
    assert (c.project_stamp(), c.projects.path) == before


def test_export_cancellation_and_changed_source_do_not_publish_partial_folders(tmp_path, monkeypatch):
    import piriview.batch.exporting as exporting
    c, _, _, _ = dataset(tmp_path, count=2)
    ids = tuple(case.case_id for case in c.batch.store.catalogue.cases)
    cancel = Event(); cancel.set()
    with pytest.raises(ValueError, match='cancelled'):
        export_cases(c.batch.store, ids, tmp_path / 'cancelled', cancel=cancel)
    assert not (tmp_path / 'cancelled').exists()
    original = exporting.write_case_files
    def changed(document, resolver, *args, **kwargs):
        result = original(document, resolver, *args, **kwargs)
        with open(document.series[0].descriptor.source_path, 'ab') as stream:
            stream.write(b'changed after export')
        return result
    monkeypatch.setattr(exporting, 'write_case_files', changed)
    with pytest.raises(ValueError, match='changed'):
        export_cases(c.batch.store, ids, tmp_path / 'changed')
    assert not (tmp_path / 'changed').exists()
    assert not list(tmp_path.glob('.piriview-export-*'))


def test_export_checks_permissions_before_writing(tmp_path):
    c, _, _, _ = dataset(tmp_path, count=1)
    c.batch.store.user = UserIdentity('unauthorized', 'Other user')
    with pytest.raises(ValueError):
        export_cases(c.batch.store, (c.batch.store.catalogue.cases[0].case_id,), tmp_path / 'denied')
    assert not (tmp_path / 'denied').exists()


def test_batch_project_load_and_selected_case_snapshot_leave_active_catalogue_unchanged(tmp_path):
    c, _, _, _ = dataset(tmp_path, count=3)
    original_store = c.batch.store
    stamp = c.project_stamp()
    other = c.batch.experiment_project(original_store.path)
    selected = other.store.catalogue.cases[1]
    snapshot = other.experiment_project_cases((DatasetCaseSelection(selected.case_id,
        TargetCompleteness.COMPLETE_POSITIVE, TargetRole.REFERENCE),), 'selected-project')
    assert snapshot.path.is_file()
    assert len(snapshot.snapshot.cases) == 1
    assert snapshot.snapshot.metadata['cases'][0]['batch_case_id'] == selected.case_id
    assert other.experiment_dataset(snapshot.path).snapshot == snapshot.snapshot
    assert c.batch.store is original_store and c.project_stamp() == stamp
    assert not c.batch.active and other.viewer is c


def test_project_snapshot_still_requires_finalization_and_explicit_roles(tmp_path):
    c, _, _, _ = dataset(tmp_path, count=1)
    case = c.batch.store.catalogue.cases[0]
    c.batch.store.review_case(case.case_id, 'return_saved', c.current_user)
    with pytest.raises(ValueError):
        c.batch.experiment_project_cases((DatasetCaseSelection(case.case_id,
            TargetCompleteness.COMPLETE_POSITIVE),), 'unready')
    assert not list(c.batch.store.data_root.glob('datasets/*.piridataset.json'))


def test_multi_image_export_preserves_pet_values_and_coordinate_links(rich_workspace, tmp_path):
    c, ids, _, presentation = rich_workspace
    capture = c.capture_project(presentation)
    target = export_project_files(capture, tmp_path / 'multichannel') / 'case_001'
    manifest = json.loads((target / 'case_manifest.json').read_text())
    assert len(manifest['images']) == 2  # CT + PET; virtual fusion is not a scalar source.
    assert manifest['coordinate_links']
    for item in manifest['images']:
        source = c.imaging.loaded_dataset(item['dataset_id'])
        np.testing.assert_array_equal(np.asarray(nib.load(target / item['file']).dataobj).transpose(2, 1, 0), source.volume)
    assert len(manifest['segmentations']) == len(capture.masks)


def test_ai_outputs_remain_predictions_with_individual_captured_planes(batch, tmp_path):
    c, cases, *_ = batch
    run(batch); accept(batch)
    target = c.batch.export_case_files((cases[0].case_id,), tmp_path / 'predictions') / 'case_001'
    record = json.loads((target / 'case_manifest.json').read_text())
    predictions = [m for m in record['segmentations'] if m['prediction_provenance']]
    assert len(predictions) == 2
    assert [m['shape_zyx'][0] for m in predictions] == [5, 1]
    assert predictions[0]['prediction_provenance']['slice_index'] is None
    assert predictions[1]['prediction_provenance']['slice_index'] is not None
    assert all(label['origin'] == 'ai_prediction' for mask in predictions for label in mask['labels'])
    assert record['context']['review_status'] != 'Approved'


def test_batch_case_with_only_an_image_omits_segmentation_directory(tmp_path):
    from piriview.app.batch import DirectCaseSpec
    from test_batch import setup_batch
    from test_file_import import write_nifti

    c = setup_batch(tmp_path, labels=())
    scan = c.scan_import([write_nifti(tmp_path/'image.nii')])
    candidate, = scan.candidates
    case, = c.batch.add_direct_cases(scan, [DirectCaseSpec(candidate.key, 'Synthetic')])
    root = c.batch.export_case_files([case.case_id], tmp_path/'export') / 'case_001'
    assert {p.name for p in root.iterdir()} == {'case_manifest.json', 'images'}
    record = json.loads((root/'case_manifest.json').read_text())
    assert record['segmentations'] == []
    assert (root/record['images'][0]['file']).is_file()
