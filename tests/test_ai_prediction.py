"""Original input, pending results, exact transport and catalog cancellation gates."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import threading
import time

import numpy as np
import pytest

from piriview.ai.runtime import RuntimeJobService, RuntimeError
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime.prediction import PredictionInput, stage_input, _hash
from piriview.ai.runtime.qualification import review_model
from piriview.core.quantities import ValueSemantics
from piriview.core.snapshots import QuantitativeSnapshot, immutable_array
from test_ai_execution_preflight import fixture_payload
from test_ai_model_qualification import response
from test_ai_registry import LocalModelRegistry
from test_ai_runtime import wait
from test_statistics_service import owners


def source(epoch=0, slice_index=None):
    affine = np.array([[0, -.7, 0, 12], [-.8, 0, 0, -53], [0, 0, 2.1, 101], [0, 0, 0, 1.]])
    values = immutable_array(np.arange(60, dtype=np.int16).reshape(3, 4, 5) - 30)
    snapshot = QuantitativeSnapshot('private-source-identity', 7, values, tuple(affine.flat),
                                    'private-source-identity', 'private-source-name')
    return PredictionInput(snapshot, epoch, slice_index, True)


def install(tmp_path, two_d=False, empty='failure'):
    payload, plans, dataset = fixture_payload()
    plans.update(transpose_forward=[2, 0, 1], transpose_backward=[1, 2, 0])
    component = payload['components'][0]
    component['empty_prediction_policy'] = empty
    if two_d:
        component['adapter']['configuration'] = '2d'
        component['inputs'][0]['spatial_dimensions'] = 2
        component['outputs'][0]['spatial_dimensions'] = 2
        config = plans['configurations'].pop('3d_fullres')
        config['patch_size'] = [8, 8]
        plans['configurations']['2d'] = config
        plans.update(transpose_forward=[0, 2, 1], transpose_backward=[0, 2, 1])
    path = tmp_path / 'source'
    path.mkdir()
    artifacts = []
    for role, name, data in [('checkpoint', 'checkpoint_best.pth', b'not executable model bytes'),
                             ('plans', 'plans.json', json.dumps(plans).encode()),
                             ('dataset_metadata', 'dataset.json', json.dumps(dataset).encode())]:
        (path / name).write_bytes(data)
        artifacts.append(dict(artifact_id='segment.'+role, role=role, path=name,
                              size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
    component['artifacts'] = artifacts
    (path / 'model.json').write_text(json.dumps(payload))
    registry = LocalModelRegistry(tmp_path / 'app')
    entry = registry.install(path)
    return registry, entry


class PredictionProcess:
    mode = 'success'
    stopped = False
    hook = None

    def __init__(self, argv, cwd, env, *, memory_bytes):
        assert memory_bytes == 16 * 1024**3
        assert argv[1:] == ['-I', str(runtime.MODEL_WORKER)]
        self.cwd = cwd
        request = json.loads((cwd / 'request.json').read_text())
        original = np.load(cwd / 'input.npy', allow_pickle=False)
        labels = (original > 0).astype(np.uint16)
        plans = json.loads((cwd / 'plans').read_text())
        shape = list(labels.shape)
        forward, backward = plans['transpose_forward'], plans['transpose_backward']
        transposed = [shape[i] for i in forward]
        if self.mode == 'empty':
            labels[:] = 0
        if self.mode == 'unknown_labels':
            labels[:] = 44
        np.save(cwd / 'labels.npy', labels, allow_pickle=False)
        result = response(request, argv[0])
        patch = plans['configurations'][request['model']['component']['adapter']['configuration']]['patch_size']
        result['smoke']['output_shape'] = [1, 2, *patch]
        result.update(patient_data_used=True, check='prediction_passed')
        result['versions']['nnunetv2'] = '2.8.1'
        result['prediction'] = dict(source_sha256=request['source']['sha256'], sha256=_hash(cwd/'labels.npy'),
            size_bytes=(cwd/'labels.npy').stat().st_size, shape=shape, affine_lps=request['source']['affine_lps'],
            dtype='uint16', preprocessing_passes=1, accumulation_device='cpu', transpose_forward=forward,
            transpose_backward=backward, shape_before_cropping=transposed, crop_bbox=[[0, n] for n in transposed],
            shape_after_cropping=transposed, preprocessed_shape=transposed)
        if self.mode == 'wrong_affine':
            result['prediction']['affine_lps'][2][3] += 1
        elif self.mode == 'double_preprocess':
            result['prediction']['preprocessing_passes'] = 2
        elif self.mode == 'wrong_source':
            result['prediction']['source_sha256'] = 'b'*64
        elif self.mode == 'wrong_inverse':
            result['prediction']['transpose_backward'] = forward
        elif self.mode == 'bad_extent':
            result['prediction']['preprocessed_shape'] = [2**32, 2**32, 2**32]
        elif self.mode == 'bad_crop':
            result['prediction']['crop_bbox'][0][1] += 1
        elif self.mode == 'changed_input':
            (cwd / 'input.npy').write_bytes(b'changed')
        elif self.mode == 'changed_output':
            (cwd / 'labels.npy').write_bytes(b'changed')
        elif self.mode == 'unavailable':
            result.update(check='unavailable', prediction=None, smoke=None, message='Unsupported reference API')
        (cwd / 'result.json').write_text(json.dumps(result))
        if self.hook:
            type(self).hook()

    def poll(self):
        return None if self.mode == 'hang' and not self.stopped else 7 if self.mode == 'crash' else 0

    def stop(self):
        type(self).stopped = True

    def close(self):
        pass


@pytest.fixture
def prediction_service(tmp_path, monkeypatch):
    registry, entry = install(tmp_path)
    service = RuntimeJobService(tmp_path/'app', 'initiator')
    interpreter = tmp_path/'python.exe'
    interpreter.write_bytes(b'trusted interpreter')
    service.configure(interpreter, trusted=True)
    PredictionProcess.mode, PredictionProcess.hook, PredictionProcess.stopped = 'success', None, False
    monkeypatch.setattr(runtime, 'OwnedProcess', PredictionProcess)
    yield service, registry, entry
    service.shutdown()


def submit(fixture, **kwargs):
    service, registry, entry = fixture
    return service.submit_prediction(registry, review_model(registry, entry.install_id, 'segment'),
                                     source(service.prediction_epoch), trusted=True,
                                     expected_config=service.configuration(), **kwargs)


def test_original_values_full_affine_and_pending_only(prediction_service):
    service, registry, entry = prediction_service
    before = registry.load_record(entry.install_id)
    job = wait(service, submit(prediction_service, device='cuda:0'))
    assert job.state == 'succeeded', job.message
    pending = service.pending_prediction(job.job_id)
    assert pending is not None
    expected = source()
    np.testing.assert_array_equal(pending.labels.values, expected.snapshot.values > 0)
    np.testing.assert_array_equal(pending.labels.affine, np.array(expected.snapshot.affine).reshape(4, 4))
    assert not pending.labels.values.flags.writeable
    assert pending.labels.coverage == 'full_volume'
    assert job.result['inference_ready'] is False
    assert registry.load_record(entry.install_id) == before
    assert not list(service.jobs_root.iterdir())
    history = json.dumps(job.result)
    assert 'private-source' not in history
    with sqlite3.connect(service.root/'runtime.sqlite3') as db:
        assert db.execute('SELECT COUNT(*) FROM model_consents').fetchone()[0] == 1
    service.discard_prediction(job.job_id)
    assert service.pending_prediction(job.job_id) is None


@pytest.mark.parametrize('mode', ['wrong_affine', 'double_preprocess', 'wrong_source', 'wrong_inverse',
                                 'bad_crop', 'bad_extent', 'changed_input', 'changed_output', 'unknown_labels',
                                 'empty', 'crash', 'unavailable', 'hang'])
def test_invalid_or_failed_prediction_has_no_pending_result(prediction_service, mode):
    service = prediction_service[0]
    PredictionProcess.mode = mode
    job = wait(service, submit(prediction_service, timeout_seconds=.1))
    assert job.state == 'failed', job.message
    assert service.pending_prediction(job.job_id) is None
    assert not list(service.jobs_root.iterdir())


def test_slice_keeps_true_position_and_limited_coverage(tmp_path, monkeypatch):
    registry, entry = install(tmp_path, two_d=True)
    with_service = RuntimeJobService(tmp_path/'app', 'reviewer')
    try:
        executable = tmp_path/'python.exe'; executable.write_bytes(b'trusted')
        with_service.configure(executable, trusted=True)
        monkeypatch.setattr(runtime, 'OwnedProcess', PredictionProcess)
        PredictionProcess.mode, PredictionProcess.hook = 'success', None
        review = review_model(registry, entry.install_id, 'segment')
        selected = source(slice_index=2)
        job_id = with_service.submit_prediction(registry, review, selected, trusted=True, expected_config=with_service.configuration())
        job = wait(with_service, job_id)
        assert job.state == 'succeeded', job.message
        pending = with_service.pending_prediction(job_id)
        assert pending.labels.values.shape == (1, 4, 5)
        assert pending.labels.source_shape == (3, 4, 5)
        assert pending.labels.coverage == 'single_slice'
        assert pending.labels.affine[2, 3] == pytest.approx(105.2)
    finally:
        with_service.shutdown()


def test_workspace_barrier_stops_worker_and_rejects_stale_review(prediction_service):
    service, registry, entry = prediction_service
    imaging, _, _, _ = owners()
    imaging.add_catalog_barrier(service.invalidate_predictions)
    old = source(service.prediction_epoch)
    PredictionProcess.mode = 'hang'
    job_id = submit(prediction_service)
    deadline = time.monotonic()+3
    while not any(j.job_id == job_id and j.state == 'running' for j in service.jobs()):
        assert time.monotonic() < deadline
        time.sleep(.005)
    imaging.clear()
    assert PredictionProcess.stopped
    assert wait(service, job_id).state == 'cancelled'
    assert service.pending_prediction(job_id) is None
    with pytest.raises(RuntimeError, match='workspace changed'):
        service.submit_prediction(registry, review_model(registry, entry.install_id, 'segment'), old,
                                  trusted=True, expected_config=service.configuration())
    assert not list(service.jobs_root.iterdir())


def test_failed_barrier_preserves_catalog():
    imaging, _, _, _ = owners()
    before = imaging.workspace_snapshot()
    def block():
        raise RuntimeError('stop not confirmed')
    imaging.add_catalog_barrier(block)
    with pytest.raises(ValueError, match="Workspace change blocked"):
        imaging.clear()
    assert imaging.workspace_snapshot() == before
    with pytest.raises(ValueError, match="Workspace change blocked"):
        imaging.adopt_workspace(owners()[0])
    assert imaging.workspace_snapshot() == before


def test_hu_assertion_does_not_override_incompatible_source(prediction_service):
    service, registry, entry = prediction_service
    review = review_model(registry, entry.install_id, 'segment')
    original = source()
    with pytest.raises(ValueError, match='confirm'):
        replace(original, hu_confirmed=False).validate(review.description['component'])
    pet = replace(original.snapshot, semantics=ValueSemantics('activity_concentration', 'Bq/ml', 'Bq/ml', ('original',)))
    with pytest.raises(ValueError, match='different physical'):
        replace(original, snapshot=pet).validate(review.description['component'])
    # Unspecified source meaning stays unspecified after an explicit test-only review.
    original.validate(review.description['component'])
    assert original.snapshot.semantics.quantity == 'unknown'


def test_cancel_during_result_validation_never_publishes(prediction_service, monkeypatch):
    import piriview.ai.runtime.prediction as module
    validate = module.validate_prediction
    def cancel_after(*args):
        result = validate(*args)
        service = prediction_service[0]
        service.cancel(args[1]['job_id'])
        return result
    monkeypatch.setattr(module, 'validate_prediction', cancel_after)
    job = wait(prediction_service[0], submit(prediction_service))
    assert job.state == 'cancelled'
    assert prediction_service[0].pending_prediction(job.job_id) is None


def test_dialog_uses_review_and_closing_discards_pending(prediction_service, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from piriview.ui import ai_prediction as ui
    app = QApplication.instance() or QApplication([])
    service, registry, entry = prediction_service
    imaging, _, _, _ = owners()
    imaging.add_catalog_barrier(service.invalidate_predictions)
    monkeypatch.setattr(ui, 'run_import_task', lambda parent, message, action, **kwargs: action())
    dialog = ui.AIPredictionDialog(service, registry, entry.install_id, imaging)
    dialog.show()
    app.processEvents()
    dialog.prepare()
    assert not dialog.start_button.isEnabled()
    dialog.confirm.setChecked(True); dialog.trust.setChecked(True)
    assert dialog.start_button.isEnabled()
    dialog.start()
    job_id = dialog.job_id
    assert wait(service, job_id).state == 'succeeded'
    dialog.refresh()
    assert not dialog.preview.pixmap().isNull()
    dialog.close()
    assert service.pending_prediction(job_id) is None
    assert not dialog.timer.isActive()


@pytest.mark.parametrize("ensemble", [False, True])
def test_fixed_worker_preprocesses_once_and_inverts_crop_and_axis_order(tmp_path, monkeypatch, ensemble):
    """Framework boundary oracle: asymmetric source, cropped transpose and native restoration.

    This tests our calls/transport, not the installed framework's numerical accuracy.
    """
    from types import ModuleType, SimpleNamespace
    from contextlib import nullcontext
    from piriview.ai.runtime import model_worker
    selected = source()
    request = {'source': stage_input(selected, tmp_path, threading.Event()),
               'model': {'component': {'adapter': {'folds': ['0', '1'] if ensemble else ['0']}, 'artifacts': [], 'empty_prediction_policy': 'failure',
                                      'outputs': [{'labels': [{'value': 0}, {'value': 1}]}]}}}
    monkeypatch.chdir(tmp_path)
    calls = []
    manager = SimpleNamespace(transpose_forward=[2, 0, 1], transpose_backward=[1, 2, 0])
    config = SimpleNamespace(patch_size=[2, 2, 2], spacing=[.8, 2.1, .7])
    class Preprocessor:
        def __init__(self, **kwargs):
            pass
        def run_case_npy(self, values, segmentation, properties, pm, cm, dataset):
            calls.append('preprocess')
            np.testing.assert_array_equal(values[0], selected.snapshot.values)
            assert properties['spacing'] == pytest.approx([2.1, .7, .8])
            assert segmentation is None
            transformed = values.transpose(0, 3, 1, 2)
            properties.update(shape_before_cropping=transformed.shape[1:],
                              bbox_used_for_cropping=[[1, 4], [0, 3], [1, 3]],
                              shape_after_cropping_and_before_resampling=[3, 3, 2])
            return transformed[:, 1:4, :, 1:3].astype(np.float32), None, properties
    class Tensor:
        def __init__(self, value): self.value = value
        def cpu(self): return self
        def __iter__(self): return (Tensor(item) for item in self.value)
    def sliding(tensor):
        calls.append('predict')
        assert predictor.perform_everything_on_device is False
        return Tensor(tensor.value[0] > 0)
    def restore(logits, pm, cm, lm, properties, **kwargs):
        calls.append('inverse')
        assert kwargs == {'return_probabilities': False, 'num_threads_torch': 1}
        array = np.zeros(properties['shape_before_cropping'], dtype=np.uint8)
        array[1:4, :, 1:3] = logits.value
        return array.transpose(1, 2, 0)
    torch = ModuleType('torch')
    torch.inference_mode = nullcontext
    torch.from_numpy = Tensor
    torch.isfinite = lambda tensor: SimpleNamespace(all=lambda: SimpleNamespace(item=lambda: bool(np.isfinite(tensor.value).all())))
    monkeypatch.setitem(sys.modules, 'torch', torch)
    pre = ModuleType('nnunetv2.preprocessing.preprocessors.default_preprocessor')
    pre.DefaultPreprocessor = Preprocessor
    exp = ModuleType('nnunetv2.inference.export_prediction')
    exp.convert_predicted_logits_to_segmentation_with_correct_shape = restore
    monkeypatch.setitem(sys.modules, pre.__name__, pre)
    monkeypatch.setitem(sys.modules, exp.__name__, exp)
    predictor = SimpleNamespace(plans_manager=manager, configuration_manager=config, dataset_json={},
                                label_manager=None, predict_sliding_window_return_logits=sliding,
                                perform_everything_on_device=True)
    def predict_ensemble(tensor):
        calls.append('ensemble')
        return sliding(tensor)
    predictor.predict_logits_from_preprocessed_data = predict_ensemble
    report = model_worker.predict(request, predictor)
    assert calls == (['preprocess', 'ensemble', 'predict', 'inverse'] if ensemble else ['preprocess', 'predict', 'inverse'])
    actual = np.load('labels.npy', allow_pickle=False)
    assert [p.name for p in tmp_path.glob('labels*.npy')] == ['labels.npy']
    assert not list(tmp_path.glob('fold*'))
    expected = np.zeros((3, 4, 5), dtype=np.uint16)
    expected[:, 1:3, 1:4] = selected.snapshot.values[:, 1:3, 1:4] > 0
    np.testing.assert_array_equal(actual, expected)
    assert report['affine_lps'] == np.asarray(selected.snapshot.affine).reshape(4, 4).tolist()
    assert report['source_sha256'] == _hash('input.npy')


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows owned prediction worker integration')
def test_real_owned_prediction_failure_removes_staged_patient_input(tmp_path):
    registry, entry = install(tmp_path)
    service = RuntimeJobService(tmp_path/'app', 'windows-reviewer')
    try:
        service.configure(Path(sys.executable), trusted=True)
        review = review_model(registry, entry.install_id, 'segment')
        job_id = service.submit_prediction(registry, review, source(), trusted=True,
                                          expected_config=service.configuration(), timeout_seconds=30)
        deadline = time.monotonic()+40
        while time.monotonic() < deadline:
            job = next(j for j in service.jobs() if j.job_id == job_id)
            if job.state not in runtime.ACTIVE:
                break
            time.sleep(.02)
        assert job.state == 'failed', job.message
        assert service.pending_prediction(job_id) is None
    finally:
        service.shutdown()
    assert not list(service.jobs_root.iterdir())


def test_valid_empty_policy_and_shutdown_discard(tmp_path, monkeypatch):
    registry, entry = install(tmp_path, empty='valid_empty')
    service = RuntimeJobService(tmp_path/'app', 'reviewer')
    try:
        executable = tmp_path/'python.exe'; executable.write_bytes(b'trusted')
        service.configure(executable, trusted=True)
        monkeypatch.setattr(runtime, 'OwnedProcess', PredictionProcess)
        PredictionProcess.mode, PredictionProcess.hook = 'empty', None
        job = wait(service, submit((service, registry, entry)))
        assert job.state == 'succeeded', job.message
        assert not np.any(service.pending_prediction(job.job_id).labels.values)
        service.shutdown()
        assert service.pending_prediction(job.job_id) is None
    finally:
        service.shutdown()


def test_restart_removes_terminal_job_input_residue(tmp_path):
    from uuid import uuid4
    jobs = tmp_path/'ai'/'runtime'/'jobs'
    residue = jobs/str(uuid4())
    residue.mkdir(parents=True)
    (residue/'input.npy').write_bytes(b'previous owned input transport')
    service = RuntimeJobService(tmp_path, 'reviewer')
    try:
        assert not residue.exists()
    finally:
        service.shutdown()


def test_unconfirmed_stop_vetoes_project_adoption_before_navigation(monkeypatch):
    from types import SimpleNamespace
    from piriview.project import service as projects
    events = []
    def blocked(_):
        raise RuntimeError('worker tree still active')
    monkeypatch.setattr(projects, 'workspace_stamp', lambda *a: 'stamp')
    monkeypatch.setattr(projects, '_validate_workspace', lambda *a: None)
    monkeypatch.setattr(projects, 'validate_measurement_sources', lambda *a: None)
    prepared = SimpleNamespace(imaging=object(), segmentation=object(), navigation=object(),
                                   presentation=object(), measurements=SimpleNamespace(records=lambda: ()), vascular=None,
                                   workspace_state=None)
    imaging = SimpleNamespace(adopt_workspace=blocked)
    navigation = SimpleNamespace(adopt_workspace=lambda p: events.append('navigation'))
    with pytest.raises(RuntimeError, match='worker tree'):
        projects.commit_workspace(prepared, imaging, object(), navigation, 'stamp', object(), object())
    assert not events


def test_cleanup_precedes_success_and_cancel_during_cleanup_wins(prediction_service, monkeypatch):
    service = prediction_service[0]
    remove = runtime.shutil.rmtree
    def cancel_before_removal(path, *args, **kwargs):
        if path.parent == service.jobs_root:
            job_id = path.name
            assert service.pending_prediction(job_id) is None
            assert next(j for j in service.jobs() if j.job_id == job_id).state == 'validating'
            service.cancel(job_id)
        return remove(path, *args, **kwargs)
    monkeypatch.setattr(runtime.shutil, 'rmtree', cancel_before_removal)
    job = wait(service, submit(prediction_service))
    assert job.state == 'cancelled'
    assert service.pending_prediction(job.job_id) is None
    assert not list(service.jobs_root.iterdir())
