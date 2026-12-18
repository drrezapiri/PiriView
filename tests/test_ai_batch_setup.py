"""Synthetic setup reuse is conditional evidence, not a durable trust cache."""
from copy import deepcopy
import json
import os
import platform
import sys
from types import SimpleNamespace
from uuid import uuid4
import pytest
from piriview.ai.runtime import model_worker as worker
from piriview.ai.runtime.setup import qualification_record, validate_setup


def test_worker_skips_only_synthetic_forward_after_loading_exact_model(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    plans = {'configurations': {'3d_fullres': {'patch_size': [2, 2, 2]}}}
    (tmp_path / 'plans').write_text(json.dumps(plans)); (tmp_path / 'dataset_metadata').write_text(json.dumps({'labels': {'background': 0, 'target': 1}}))
    calls = []
    class Network:
        def load_state_dict(self, weights, strict):
            assert weights == {'weight': 1} and strict is True
            calls.append('weights')
        def to(self, device): calls.append('device'); return self
        def eval(self): return self
        def __call__(self, tensor): pytest.fail('Synthetic forward was not reused')
    torch = SimpleNamespace(set_num_threads=lambda _: None, device=lambda _: SimpleNamespace(type='cpu'),
        version=SimpleNamespace(cuda=None), backends=SimpleNamespace(cudnn=SimpleNamespace(version=lambda: None)),
        load=lambda *a, **k: calls.append('load'), inference_mode=lambda: (_ for _ in ()).throw(ValueError('fresh synthetic requested')))
    monkeypatch.setitem(sys.modules, 'torch', torch)
    monkeypatch.setitem(sys.modules, 'nnunetv2.inference.predict_from_raw_data', SimpleNamespace(nnUNetPredictor=lambda **k: SimpleNamespace(manual_initialization=lambda *a: calls.append('initialize'))))
    monkeypatch.setitem(sys.modules, 'nnunetv2.utilities.plans_handling.plans_handler', SimpleNamespace(PlansManager=lambda _: SimpleNamespace(get_configuration=lambda _: None)))
    monkeypatch.setattr(worker, 'check_checkpoint', lambda *a: ({'weight': 1}, None))
    monkeypatch.setattr(worker, 'build_network', lambda *a: Network())
    hardware = dict(type='cpu', name=platform.processor() or platform.machine() or 'unknown', logical_cpus=os.cpu_count(),
                    index=None, uuid=None, total_memory=None, capability=None, cuda_runtime=None, cudnn=None)
    prior = dict(hardware=hardware)
    component = dict(adapter=dict(configuration='3d_fullres', test_time_augmentation=False, folds=['0']), artifacts=[])
    evidence, predictor = worker.smoke(component, 'cpu', return_predictor=True, prior=prior)
    assert evidence is prior and calls == ['device', 'load', 'weights', 'initialize']
    prior['hardware']['name'] = 'Different hardware'
    with pytest.raises(ValueError, match='fresh synthetic requested'):
        worker.smoke(component, 'cpu', return_predictor=True, prior=prior)


@pytest.mark.parametrize('change', [None, 'versions', 'inventory_sha256', 'python', 'platform'])
def test_worker_reuses_only_matching_software_identity(tmp_path, monkeypatch, change):
    monkeypatch.chdir(tmp_path)
    model = {'component': {}}
    request = dict(protocol=4, operation='model.predict', job_id=str(uuid4()), model=model,
        review_sha256=worker.hashlib.sha256(worker.canonical(model).encode()).hexdigest(), device='cpu', source={}, setup=None)
    monkeypatch.setattr(worker.importlib.metadata, 'version', lambda _: '2.8.1')
    monkeypatch.setattr(worker, 'inventory', lambda **k: 'a' * 64)
    priors = []
    def smoke(*a, prior=None, **k):
        priors.append(prior)
        return prior if prior else {'hardware': {'type': 'cpu'}}, object()
    monkeypatch.setattr(worker, 'smoke', smoke)
    monkeypatch.setattr(worker, 'predict', lambda *a: {})
    (tmp_path / 'request.json').write_text(json.dumps(request)); worker.main()
    first = json.loads((tmp_path / 'result.json').read_text())
    request['setup'] = qualification_record(first)
    if change: request['setup'][change] = {'torch': 'changed'} if change == 'versions' else 'changed'
    request['job_id'] = str(uuid4())
    (tmp_path / 'request.json').write_text(json.dumps(request)); worker.main()
    second = json.loads((tmp_path / 'result.json').read_text())
    assert second['setup_reused'] is (change is None)
    assert (priors[-1] is not None) is (change is None)
    validate_setup(second, request)


def test_parent_rejects_forged_reuse_identity():
    prior = dict(python='3.12', platform='linux', versions={}, inventory_sha256='a'*64, smoke={}, qualified_job_id=str(uuid4()))
    result = {k: deepcopy(v) for k, v in prior.items() if k != 'qualified_job_id'}
    result.update(setup_reused=True, setup_origin=prior['qualified_job_id'])
    validate_setup(result, {'setup': prior})
    result['inventory_sha256'] = 'b'*64
    with pytest.raises(ValueError, match='differs'): validate_setup(result, {'setup': prior})
    with pytest.raises(ValueError, match='differs'): validate_setup(result, {'setup': None})


def test_runtime_inventory_detects_same_version_file_edits(tmp_path, monkeypatch):
    path = tmp_path / 'module.py'; path.write_text('initial')
    distribution = SimpleNamespace(metadata={'Name': 'Example'}, version='1', _path=tmp_path,
                                   files=('module.py',), locate_file=lambda _: path)
    monkeypatch.setattr(worker.importlib.metadata, 'distributions', lambda: [distribution])
    before = worker.inventory(files=True)
    path.write_text('changed module bytes')
    assert worker.inventory(files=True) != before


@pytest.fixture
def missing_launcher(tmp_path, monkeypatch):
    site = tmp_path / 'envs' / 'lung_ai' / 'Lib' / 'site-packages'
    site.mkdir(parents=True)
    item = '../../../bin/qdarkstyle'
    distribution = SimpleNamespace(metadata={'Name': 'QDarkStyle'}, version='1', _path=site,
                                   files=(item,), locate_file=lambda name: site / name)
    monkeypatch.setattr(worker.importlib.metadata, 'distributions', lambda: [distribution])
    return distribution, (site / item).resolve()


@pytest.mark.parametrize('parent_exists', [False, True])
def test_runtime_inventory_tracks_missing_metadata_entries(missing_launcher, parent_exists):
    distribution, launcher = missing_launcher
    if parent_exists:
        launcher.parent.mkdir()
    missing = worker.inventory(files=True)
    assert worker.inventory(files=True) == missing
    files = distribution.files
    distribution.files = ()
    assert worker.inventory(files=True) != missing
    distribution.files = ('../../../bin/another-missing-launcher',)
    assert worker.inventory(files=True) != missing
    distribution.files = files
    launcher.parent.mkdir(exist_ok=True)
    launcher.write_text('repaired launcher')
    present = worker.inventory(files=True)
    assert present != missing
    launcher.unlink()
    assert worker.inventory(files=True) == missing


@pytest.mark.parametrize('error', [PermissionError('denied'), OSError('unreadable')])
def test_runtime_inventory_does_not_suppress_other_io_errors(missing_launcher, error):
    distribution, _ = missing_launcher
    def stat():
        raise error
    distribution.locate_file = lambda _: SimpleNamespace(stat=stat)
    with pytest.raises(type(error), match=str(error)):
        worker.inventory(files=True)


@pytest.fixture
def batch_worker_with_missing_launcher(tmp_path, monkeypatch, missing_launcher):
    monkeypatch.chdir(tmp_path)
    model = {'component': {}}
    request = dict(protocol=4, operation='model.predict', model=model,
        review_sha256=worker.hashlib.sha256(worker.canonical(model).encode()).hexdigest(),
        device='cpu', source={}, setup=None)
    monkeypatch.setattr(worker.importlib.metadata, 'version', lambda _: '2.8.1')
    def smoke(*args, prior=None, **kwargs):
        return prior if prior else {'hardware': {'type': 'cpu'}}, object()
    monkeypatch.setattr(worker, 'smoke', smoke)
    monkeypatch.setattr(worker, 'predict', lambda *args: {'output': 'test prediction'})
    def run(setup=None):
        request.update(job_id=str(uuid4()), setup=setup)
        (tmp_path / 'request.json').write_text(json.dumps(request))
        worker.main()
        result = json.loads((tmp_path / 'result.json').read_text())
        validate_setup(result, request)
        return result
    return run, missing_launcher[1]


def test_batch_worker_requalifies_when_missing_launcher_changes(batch_worker_with_missing_launcher):
    run, launcher = batch_worker_with_missing_launcher
    first = run()
    assert first['check'] == 'prediction_passed' and not first['setup_reused']
    same = run(qualification_record(first))
    assert same['check'] == 'prediction_passed' and same['setup_reused']
    launcher.parent.mkdir()
    launcher.write_text('repaired launcher')
    repaired = run(qualification_record(same))
    assert repaired['check'] == 'prediction_passed' and not repaired['setup_reused']
    launcher.unlink()
    removed = run(qualification_record(repaired))
    assert removed['check'] == 'prediction_passed' and not removed['setup_reused']
    assert removed['inventory_sha256'] == first['inventory_sha256']


def test_batch_worker_rejects_inventory_changes_during_prediction(batch_worker_with_missing_launcher, monkeypatch):
    run, launcher = batch_worker_with_missing_launcher
    first = run()
    assert first['check'] == 'prediction_passed'
    def predict(*args):
        launcher.parent.mkdir()
        launcher.write_text('installed during prediction')
        return {'output': 'must be rejected'}
    monkeypatch.setattr(worker, 'predict', predict)
    result = run(qualification_record(first))
    assert result['check'] == 'unavailable'
    assert 'inventory changed' in result['message']
    assert result['prediction'] is None and result['smoke'] is None
    assert not result['setup_reused'] and result['setup_origin'] is None


def test_missing_required_module_still_blocks_batch_prediction(tmp_path, monkeypatch, missing_launcher):
    monkeypatch.chdir(tmp_path)
    model = {'component': {}}
    request = dict(protocol=4, operation='model.predict', job_id=str(uuid4()), model=model,
        review_sha256=worker.hashlib.sha256(worker.canonical(model).encode()).hexdigest(),
        device='cpu', source={}, setup=None)
    monkeypatch.setattr(worker.importlib.metadata, 'version', lambda _: '2.8.1')
    monkeypatch.setitem(sys.modules, 'torch', None)
    monkeypatch.setattr(worker, 'predict', lambda *args: pytest.fail('Missing torch must block prediction'))
    (tmp_path / 'request.json').write_text(json.dumps(request))
    worker.main()
    result = json.loads((tmp_path / 'result.json').read_text())
    assert result['check'] == 'unavailable'
    assert 'ModuleNotFoundError' in result['message'] and 'torch' in result['message']
    assert result['prediction'] is None and result['smoke'] is None
    assert not result['setup_reused'] and result['setup_origin'] is None
