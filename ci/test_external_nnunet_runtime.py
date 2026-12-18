"""Mandatory engine-enabled CI test. Run explicitly with the configured engine Python."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import time
from tempfile import mkdtemp
from threading import Event

import nibabel as nib
import numpy as np

from piriview.ai.builder import single_component_workflow
from piriview.ai.external_nnunet import discover, prepare_external
from piriview.ai.registry import LocalModelRegistry
from piriview.ai.runtime import RuntimeJobService, model_worker
from piriview.ai.runtime.service import ACTIVE
from piriview.ai.runtime.prediction import PendingPrediction, PredictionInput, stage_input, validate_prediction
from piriview.ai.runtime.qualification import review_model, stage_model, validate_model_result
from piriview.ai.runtime.workflow import execute_workflow, review_workflow
from piriview.ai.workflows import LocalWorkflowRegistry
from piriview.imaging.file_loader import image_dataset, load_file
from piriview.imaging.service import ImagingService
from piriview.ai.execution.adoption import prepare_adoption
from piriview.app.controller import ViewerController
from piriview.core.provenance import Attribution, UserIdentity
from piriview.navigation import NavigationService
from piriview.segmentation.service import SegmentationService


def dicom_source(dicom_dir, data, *, mono):
    imaging = ImagingService()
    dicom_dir.mkdir()
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid
    study, series, frame = generate_uid(), generate_uid(), generate_uid()
    for index in (2, 0, 1):
        path = dicom_dir/f'{2-index}.dcm'
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID, meta.MediaStorageSOPInstanceUID = CTImageStorage, generate_uid()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset(str(path), {}, file_meta=meta, preamble=bytes(128))
        ds.SOPClassUID, ds.SOPInstanceUID = CTImageStorage, meta.MediaStorageSOPInstanceUID
        ds.Modality, ds.StudyInstanceUID, ds.SeriesInstanceUID, ds.FrameOfReferenceUID = 'CT', study, series, frame
        ds.SeriesDescription, ds.InstanceNumber = 'Synthetic CT', index + 1
        ds.ImageType = ['ORIGINAL', 'PRIMARY', 'AXIAL'] + (['VMI'] if mono else [])
        ds.RescaleType = 'HU'
        ds.ImagePositionPatient = [12, -53, 101 + 2.125*index]
        ds.ImageOrientationPatient, ds.PixelSpacing = [0, 1, 0, -1, 0, 0], [1, 1]
        ds.Rows, ds.Columns = data.shape[1:]
        ds.SamplesPerPixel, ds.PhotometricInterpretation = 1, 'MONOCHROME2'
        ds.BitsAllocated, ds.BitsStored, ds.HighBit, ds.PixelRepresentation = 16, 16, 15, 1
        ds.RescaleSlope, ds.RescaleIntercept = 1, -1024
        ds.PixelData = (data[index] + 1024).astype('<i2').tobytes()
        ds.save_as(path, enforce_file_format=True)
    imaging.discover_dicom_folder(dicom_dir)
    source_id = 'dicom:' + series
    imaging.load_series(source_id)
    snapshot = imaging.acquire_quantitative_snapshot(source_id, imaging.catalog_revision)
    assert (snapshot.semantics.quantity, snapshot.semantics.unit_code) == ('attenuation', 'HU')
    return imaging, PredictionInput(snapshot, 0, None, True)


def test_real_paused_checkpoint_loading_and_whole_volume_workflow(tmp_path):
    engine = Path(os.environ['PIRIVIEW_TEST_NNUNET_PYTHON']).absolute()
    fixture = Path(__file__).resolve().parents[1]/'tests'/'external_nnunet_fixture.py'
    subprocess.run([engine, '-I', fixture, tmp_path], check=True, timeout=150)
    result = discover(tmp_path/'Dataset101_SyntheticLungs')
    registry = LocalModelRegistry(tmp_path/'app')
    def register(filename):
        candidate = prepare_external(registry, result, {'0': filename})
        draft = candidate.draft(registry)
        draft['fields'].update(authors='Synthetic tester', intended_use='Research check')
        return candidate.register(registry, draft, candidate.technical_metadata(), lambda: False)

    entry = register('checkpoint_best.pth')
    review = review_model(registry, entry.install_id, 'model')
    workflows = LocalWorkflowRegistry(tmp_path/'app', registry)
    entry_wf = workflows.register(single_component_workflow(registry.load_record(entry.install_id),
                                   workflow_id='lung-research', display_name='Synthetic lung model'))
    workflow = review_workflow(workflows, entry_wf.workflow_id, entry_wf.revision)
    rng = np.random.default_rng(101)
    data = rng.integers(-900, 400, size=(3, 20, 24), dtype=np.int16)
    data[2] = data[0]
    affine = np.array([[0, -1, 0, 12], [1, 0, 0, -53], [0, 0, 2.125, 101], [0, 0, 0, 1.]])
    imaging, source = dicom_source(tmp_path/'monoenergetic', data, mono=True)
    _, ordinary = dicom_source(tmp_path/'ordinary', data, mono=False)
    nifti_path = tmp_path/'synthetic-ct.nii.gz'
    ras_affine = np.diag([-1, -1, 1, 1]) @ affine
    nib.save(nib.Nifti1Image(data.T.astype(np.float32), ras_affine), nifti_path)
    volume, = load_file(nifti_path)
    files = ImagingService()
    files.commit_import([volume.descriptor], [image_dataset(volume)], replace_workspace=True,
                        expected_revision=files.catalog_revision)
    nifti = PredictionInput(files.acquire_quantitative_snapshot(volume.descriptor.dataset_id,
                            files.catalog_revision), 0, hu_confirmed=True)
    for candidate in (source, ordinary, nifti):
        candidate.validate(review.description['component'])
        np.testing.assert_array_equal(candidate.snapshot.values, data)
        np.testing.assert_array_equal(np.asarray(candidate.snapshot.affine).reshape(4, 4), affine)
    snapshot = source.snapshot

    def run_worker(model, image=None, *, expected_failure=None):
        operation = 'model.predict' if image else 'model.qualify'
        directory = Path(mkdtemp(prefix=operation + '-', dir=tmp_path))
        stage_model(registry, model, directory, Event())
        request = dict(protocol=3 if image else 2, operation=operation, job_id='synthetic',
                       model=model.description, review_sha256=model.sha256, device='cpu')
        if image:
            request['source'] = stage_input(image, directory, Event())
        (directory/'request.json').write_text(json.dumps(request), encoding='utf-8')
        subprocess.run([engine, '-I', model_worker.__file__], cwd=directory, check=True, timeout=180)
        evidence = json.loads((directory/'result.json').read_text(encoding='utf-8'))
        if expected_failure:
            if image:
                assert validate_prediction(evidence, request, engine, directory, image) is None
            else:
                validate_model_result(evidence, request, engine, directory)
            assert evidence['check'] == 'unavailable' and evidence['smoke'] is None
            assert expected_failure in evidence['message']
            assert not (directory/'labels.npy').exists()
            return
        assert evidence['message'] is None, evidence['message']
        assert evidence['smoke']['trainer'] == 'nnUNetTrainer_100epochs'
        if image:
            labels = validate_prediction(evidence, request, engine, directory, image)
            return PendingPrediction('synthetic', 0, image, labels, json.dumps(evidence))
        validate_model_result(evidence, request, engine, directory)
        assert evidence['check'] == 'model_smoke_passed'

    if os.name == 'nt':
        # Exercise the real job owner, explicit trust and pending-result path on Windows.
        user = UserIdentity('local:12345678123442348234123456789abc', 'Researcher')
        controller = ViewerController(NavigationService(), imaging, user=user, segmentation=SegmentationService())
        service = RuntimeJobService(tmp_path/'app', user.user_id)
        try:
            service.configure(engine, trusted=True)
            consent = dict(trusted=True, expected_config=service.configuration(), timeout_seconds=180)

            def wait(job_id):
                deadline = time.monotonic() + 210
                while time.monotonic() < deadline:
                    job = next(j for j in service.jobs() if j.job_id == job_id)
                    if job.state not in ACTIVE:
                        assert job.state == 'succeeded', job.message
                        return job
                    time.sleep(.1)
                raise AssertionError(f'Job {job_id} timed out')

            consent_job = wait(service.submit_model(registry, review, **consent))
            assert consent_job.result['smoke']['trainer'] == 'nnUNetTrainer_100epochs'
            job = wait(service.submit_workflow(workflows, workflow, source, **consent))
            outputs = service.pending_predictions(job.job_id)
            assert outputs and not controller.segmentation.maps()
            service.discard_prediction(job.job_id)
            direct = wait(service.submit_prediction(registry, review, source, initiated_by=Attribution.capture(user), **consent))
            outputs = service.pending_predictions(direct.job_id)
            prepared = prepare_adoption(outputs, Attribution.capture(user), controller.segmentation.revision)
            installed, = controller.accept_ai_predictions(service, prepared)
            np.testing.assert_array_equal(controller.segmentation.get(installed).values, outputs[0].labels.values)
            assert not service.pending_predictions(direct.job_id)
        finally:
            service.shutdown()
    else:
        run_worker(review)
        outputs, _ = execute_workflow(workflow, source, lambda _, model, image: run_worker(model, image), lambda: False)
    labels = outputs[0].labels
    assert labels.coverage == 'full_volume' and labels.values.shape == data.shape
    np.testing.assert_array_equal(labels.affine, np.asarray(snapshot.affine).reshape(4, 4))
    np.testing.assert_array_equal(labels.values[0], labels.values[2])
    assert np.any(labels.values[0] != labels.values[1])
    np.testing.assert_array_equal(source.snapshot.values, data)

    for equivalent in (ordinary, nifti):
        predictions, _ = execute_workflow(workflow, equivalent, lambda _, model, image: run_worker(model, image), lambda: False)
        np.testing.assert_array_equal(predictions[0].labels.values, labels.values)
        np.testing.assert_array_equal(predictions[0].labels.affine, labels.affine)
        np.testing.assert_array_equal(equivalent.snapshot.values, data)

    # Exercise the resampling refusal without allocating the projected volume.
    coarse_affine = affine.copy()
    coarse_affine[:3, :2] *= 1000
    coarse = replace(source, snapshot=replace(snapshot, affine=tuple(coarse_affine.flat)))
    coarse.validate(review.description['component'])
    run_worker(review, coarse, expected_failure='1024 MiB scalar limit')

    # The latest fixture contains opaque bytes. Import may hash it, only trusted
    # loading can identify its invalid content, and best must never be substituted.
    bad = register('checkpoint_latest.pth')
    run_worker(review_model(registry, bad.install_id, 'model'),
               expected_failure='Cannot load the selected checkpoint for fold 0')
