"""Resource-intensive synthetic CPU integration. Run explicitly on a suitable host."""
import json
import os
from pathlib import Path
import subprocess
from threading import Event
from uuid import uuid4

import nibabel as nib
import numpy as np

from piriview.ai.execution.adoption import prepare_adoption
from piriview.ai.execution.geometry import content_digest, geometry_digest
from piriview.ai.external_nnunet import discover, prepare_external
from piriview.ai.postprocessing import apply_prediction
from piriview.ai.registry import LocalModelRegistry
from piriview.ai.runtime import model_worker
from piriview.ai.runtime.prediction import PendingPrediction, PredictionInput, stage_input, validate_prediction
from piriview.ai.runtime.qualification import review_model, stage_model
from piriview.core.prediction_provenance import PredictionProvenance
from piriview.core.provenance import Attribution, UserIdentity
from piriview.imaging.file_loader import image_dataset, load_file
from piriview.imaging.service import ImagingService
from piriview.segmentation.service import SegmentationService


def test_dense_517_slice_nifti_predict_accept_undo(tmp_path):
    engine = Path(os.environ['PIRIVIEW_TEST_NNUNET_PYTHON']).absolute()
    fixture = Path(__file__).resolve().parents[1]/'tests'/'external_nnunet_fixture.py'
    subprocess.run([engine, '-I', fixture, tmp_path, '--reference-volume'], check=True, timeout=150)
    registry = LocalModelRegistry(tmp_path/'app')
    candidate = prepare_external(registry, discover(tmp_path/'Dataset101_SyntheticLungs'), {'0': 'checkpoint_best.pth'})
    draft = candidate.draft(registry)
    draft['fields'].update(authors='Synthetic tester', intended_use='Research verification')
    entry = candidate.register(registry, draft, candidate.technical_metadata(), lambda: False)
    review = review_model(registry, entry.install_id, 'model')
    # Every slice and border contains nonzero HU. Stock preprocessing must see
    # the entire grid. Alternating planes make lost/reordered slices observable.
    ras = np.diag([-.794922, -.794922, .625, 1.])
    ras[:3, 3] = [12, -17, 31]
    plane = np.random.default_rng(101).uniform(-850, 350, size=(512, 512)).astype(np.float32)
    data = np.empty((517, 512, 512), np.float32)
    data[::2] = plane
    data[1::2] = -plane
    path = tmp_path/'full-ct.nii'
    nib.save(nib.Nifti1Image(data.T, ras), path)
    del data
    volume, = load_file(path)
    imaging = ImagingService()
    imaging.commit_import([volume.descriptor], [image_dataset(volume)], replace_workspace=True,
                          expected_revision=imaging.catalog_revision)
    snapshot = imaging.acquire_quantitative_snapshot(volume.descriptor.dataset_id, imaging.catalog_revision)
    del volume
    source = PredictionInput(snapshot, 0, hu_confirmed=True)
    source.validate(review.description['component'])
    affine = np.asarray(snapshot.affine).reshape(4, 4)
    np.testing.assert_allclose(affine, np.diag([-1, -1, 1, 1]) @ ras, rtol=1e-7)
    np.testing.assert_array_equal(snapshot.values[0], plane)
    np.testing.assert_array_equal(snapshot.values[1], -plane)
    np.testing.assert_array_equal(snapshot.values[-1], plane)
    digest = content_digest(snapshot.values)
    user = Attribution.capture(UserIdentity('local:12345678123442348234123456789abc', 'Researcher'))
    job_id = str(uuid4())
    stage_model(registry, review, tmp_path, Event())
    request = dict(protocol=3, operation='model.predict', job_id=job_id, model=review.description,
                   review_sha256=review.sha256, device='cpu', source=stage_input(source, tmp_path, Event()))
    (tmp_path/'request.json').write_text(json.dumps(request))
    subprocess.run([engine, '-I', model_worker.__file__], cwd=tmp_path, check=True, timeout=1800)
    result = json.loads((tmp_path/'result.json').read_text())
    assert result['check'] == 'prediction_passed', result['message']
    assert result['prediction']['preprocessed_shape'] == [517, 512, 512]
    assert result['prediction']['crop_bbox'] == [[0, 517], [0, 512], [0, 512]]
    labels = validate_prediction(result, request, engine, tmp_path, source)
    np.testing.assert_array_equal(labels.affine, affine)
    assert np.any(labels.values[0] != labels.values[1])
    for index, predicted in enumerate(labels.values):
        np.testing.assert_array_equal(predicted, labels.values[index % 2])
    assert content_digest(snapshot.values) == digest
    result['model'] = review.description
    labels, _ = apply_prediction(labels, review.description['component'])
    pending = PendingPrediction(job_id, 0, source, labels, json.dumps(result), initiated_by=user,
                                source_content_sha256=digest, source_geometry_sha256=geometry_digest(labels.values.shape, affine))
    segments = SegmentationService()
    prepared = prepare_adoption((pending,), user, segments.revision)
    key, = segments.accept_prediction_maps(prepared.maps, segments.revision)
    mask = segments.get(key)
    assert mask.values.nbytes == 135_528_448
    np.testing.assert_array_equal(mask.values, labels.values)
    recorded = PredictionProvenance.from_dict(mask.prediction_provenance.to_dict())
    recorded.validate_grid(mask.values.shape, mask.affine, mask.target_dataset_id)
    segments.history()
    assert not segments.maps()
    segments.history(redo=True)
    assert segments.get(key) is mask
