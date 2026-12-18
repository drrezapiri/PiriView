"""Engine lifecycle, portable device preferences and confirmed TRAIN termination."""
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from test_import_ui import app  # noqa: F401
from test_train_02a import _prepared, _runtime, _wait
from test_train_02a_controls import plans_output
from test_ai_runtime import wait

from piriview.ai.engine import create_engine_registry
from piriview.ai.experiments import ExperimentState, ExperimentConfiguration
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.pipeline import NNUNetTrainingSettings, build_single_model_pipeline, read_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService, TrainingJobSnapshot
from piriview.ai.runtime import service as runtime_module
from piriview.ai.runtime.service import RuntimeJobService
from piriview.ai.runtime.owned import OwnedProcess
from piriview.ui.ai_engines import AIEnginesDialog
from piriview.ui.ai_experiment import AIExperimentDialog


@pytest.mark.parametrize('preference,expected', [('automatic', 'cuda:1'), ('cpu', 'cpu'), ('cuda:3', 'cuda:3')])
def test_device_resolution_and_registry_use_qualified_devices(tmp_path, preference, expected):
    runtime = _runtime(tmp_path)
    runtime.device_qualification = lambda: {'versions': {'nnunetv2': '2.8.1'}, 'hardware': {
        'cpu_available': True, 'cuda_devices': [
            {'device_id': 'cuda:1', 'name': 'GPU A', 'memory_bytes': 6 * 1024**3},
            {'device_id': 'cuda:3', 'name': 'GPU B', 'memory_bytes': 12 * 1024**3}], 'errors': []}}
    registry = create_engine_registry(runtime)
    assert registry is create_engine_registry(runtime)
    assert len(registry.enumerate()) == 1
    engine = registry.resolve('local_nnunet', 'nnunet.v2')
    assert registry.capabilities('local_nnunet').resolve(preference).device_id == expected
    assert engine.status().ready and engine.status().version == '2.8.1'
    with pytest.raises(ValueError): engine.resolve_device('cuda:0')
    with pytest.raises(ValueError): registry.resolve('future_engine', 'nnunet.v2')
    with pytest.raises(ValueError): registry.resolve('local_nnunet', 'other.backend')


def test_unqualified_or_broken_engine_is_not_ready(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.device_qualification = lambda: None
    engine = LocalNNUNetEngine(runtime)
    assert engine.status().state == 'needs_setup'
    with pytest.raises(ValueError, match='AI Engines'): engine.resolve_device('automatic')
    Path(runtime.configuration()['interpreter']).write_bytes(b'changed')
    assert engine.status().state == 'broken'
    assert LocalNNUNetEngine(None).status().state == 'not_installed'


def test_automatic_cpu_fallback_and_gpu_launch_preserve_saved_preference(tmp_path):
    _, _, dataset, options, settings = _prepared(tmp_path)
    options = replace(options, device='automatic')
    settings = replace(settings, device='automatic')
    pipeline = build_single_model_pipeline(dataset, options, settings)
    assert read_single_model_pipeline(pipeline)[2].device == 'automatic'
    runtime = _runtime(tmp_path); engine = LocalNNUNetEngine(runtime)
    assert engine.resolve_device('automatic').device_id == 'cpu'
    adapter = NNUNetBackendAdapter(); workspace = adapter.materialize(dataset, pipeline)
    plans_output(workspace); adapter.mark_preprocessed(workspace, settings)
    runtime.device_qualification = lambda: {'hardware': {'cpu_available': True, 'errors': [], 'cuda_devices': [
        {'device_id': 'cuda:2', 'name': 'GPU 2', 'memory_bytes': 6 * 1024**3}]}}
    encoded = pipeline.to_json()
    launch = engine.prepare('train', dataset, pipeline)
    assert launch.resolved_device == 'cuda:2'
    assert launch.environment['CUDA_VISIBLE_DEVICES'] == '2'
    assert launch.argv[-1] == 'cuda'
    assert pipeline.to_json() == encoded
    assert 'resolved_device' not in encoded.decode()
    restored = ExperimentConfiguration.from_dict(ExperimentConfiguration(dataset, options, pipeline).to_dict(), dataset=dataset)
    assert restored.preparation.device == 'automatic'
    assert read_single_model_pipeline(restored.pipeline)[2].device == 'automatic'


@pytest.mark.parametrize('value', [None, True, 0, 'cuda', 'cuda:-1', 'cuda:01', 'cuda:100'])
def test_invalid_device_modes_fail_closed(tmp_path, value):
    with pytest.raises(ValueError):
        NNUNetTrainingSettings(731, 'Test', device=value, output_directory=str(tmp_path / 'output'))


def _cancellable(tmp_path, process_factory):
    _, _, dataset, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(dataset, options, settings)
    adapter = NNUNetBackendAdapter(); workspace = adapter.materialize(dataset, pipeline)
    plans_output(workspace); adapter.mark_preprocessed(workspace, settings)
    service = TrainingExecutionService(_runtime(tmp_path), process_factory=process_factory)
    return service, dataset, pipeline, workspace


def _running(service):
    deadline = time.monotonic() + 10
    while service.snapshot().state != 'running':
        assert time.monotonic() < deadline, service.snapshot()
        time.sleep(.01)


def test_cancel_waits_for_tree_and_resource_release_blocks_overlap_and_keeps_config(tmp_path):
    stop_entered, permit_stop, closed = threading.Event(), threading.Event(), threading.Event()
    class Process:
        def __init__(self, *args, **kwargs): self.running = True
        def poll(self): return None if self.running else 1
        def stop(self):
            stop_entered.set()
            assert permit_stop.wait(5)
            self.running = False
        def close(self): closed.set()
    service, dataset, pipeline, workspace = _cancellable(tmp_path, Process)
    encoded = pipeline.to_json()
    checkpoint = workspace.results / 'checkpoint_latest.pth'; checkpoint.write_bytes(b'partial')
    service.start_training(dataset, pipeline); _running(service)
    service.cancel()
    assert service.snapshot().state == 'cancelling'
    assert stop_entered.wait(5)
    assert service.snapshot().state == 'cancelling' and not closed.is_set()
    with pytest.raises(RuntimeError, match='current TRAIN'): service.start_training(dataset, pipeline)
    assert 'Cancellation requested' in workspace.log_path.read_text()
    assert 'process terminated' not in workspace.log_path.read_text()
    permit_stop.set()
    assert _wait(service).state == 'cancelled' and closed.is_set()
    assert 'Training process terminated.' in workspace.log_path.read_text()
    assert checkpoint.read_bytes() == b'partial' and pipeline.to_json() == encoded
    assert 'partial files' in service.snapshot().message
    service.shutdown()


def test_stop_failure_never_reports_cancelled_or_releases_execution(tmp_path):
    class Process:
        def __init__(self, *args, **kwargs): pass
        def poll(self): return None
        def stop(self): raise TimeoutError('tree still alive')
        def close(self): pytest.fail('Do not release unconfirmed ownership')
    service, dataset, pipeline, _ = _cancellable(tmp_path, Process)
    service.start_training(dataset, pipeline); _running(service); service.cancel()
    deadline = time.monotonic() + 5
    while service._shutdown_error is None:
        assert time.monotonic() < deadline
        time.sleep(.01)
    assert service.snapshot().state == 'cancelling' and service.busy()
    with pytest.raises(RuntimeError, match='unconfirmed'): service.shutdown()
    with pytest.raises(RuntimeError): service.start_training(dataset, pipeline)


@pytest.mark.parametrize('operation', ['train', 'preprocess'])
def test_cancel_terminates_a_real_subprocess_at_service_boundary(tmp_path, operation):
    processes = []
    class TestProcess:
        def __init__(self, argv, cwd, env, **limits):
            self.process = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
            processes.append(self.process)
        def poll(self): return self.process.poll()
        def stop(self):
            if self.process.poll() is None: self.process.terminate()
            self.process.wait(timeout=5)
        def close(self): pass
    service, dataset, pipeline, workspace = _cancellable(tmp_path, TestProcess)
    if operation == 'preprocess':
        (workspace.root / 'piriview_preprocessed.json').unlink()
    try:
        (service.start_training if operation == 'train' else service.start_preprocessing)(dataset, pipeline)
        _running(service); service.cancel()
        assert _wait(service).state == 'cancelled'
        assert processes and processes[0].poll() is not None
    finally:
        for process in processes:
            if process.poll() is None: process.kill(); process.wait()
        service.shutdown()


@pytest.mark.skipif(os.name != 'nt', reason='Real Windows TRAIN Job Object child termination')
def test_windows_train_cancel_confirms_actual_descendants(tmp_path):
    processes = []
    script = tmp_path / 'tree.py'
    script.write_text("import subprocess, sys, time\nfrom pathlib import Path\np=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])\nPath('child.pid').write_text(str(p.pid))\ntime.sleep(60)\n")
    def factory(argv, cwd, env, **limits):
        process = OwnedProcess([sys.executable, '-I', str(script)], cwd, env, **limits)
        processes.append(process)
        return process
    service, dataset, pipeline, workspace = _cancellable(tmp_path, factory)
    try:
        service.start_training(dataset, pipeline); _running(service)
        deadline = time.monotonic() + 5
        while not (workspace.root / 'child.pid').exists():
            assert time.monotonic() < deadline
            time.sleep(.02)
        service.cancel(); assert _wait(service).state == 'cancelled'
        assert processes[0]._job is None and processes[0]._process is None
    finally:
        service.shutdown()


def test_management_and_training_ui_separate_details_advanced_and_configuration(app, tmp_path):  # noqa: F811
    runtime = _runtime(tmp_path); registry = create_engine_registry(runtime)
    manager = AIEnginesDialog(registry)
    assert manager.table.rowCount() == 1 and manager.details.isHidden()
    assert 'Ready' in manager.summary.text()
    assert runtime.configuration()['interpreter'] not in manager.summary.text()
    assert runtime.configuration()['interpreter'] in manager.details.toPlainText()
    _, _, dataset, options, settings = _prepared(tmp_path)
    options = replace(options, device='automatic'); settings = replace(settings, device='automatic')
    state = ExperimentState(ExperimentConfiguration(dataset, options)); state.configure_single_model(settings)
    service = TrainingExecutionService(runtime, engine_registry=registry)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    setup = dialog.training_setup_view
    assert setup.advanced.isHidden() and setup.device.currentData() == 'automatic'
    assert setup.batch_size.parent() is setup.advanced
    assert setup.device_summary.text() == 'Automatic → CPU (cpu)'
    setup.device.setCurrentIndex(setup.device.findData('cpu'))
    assert state.configuration.preparation.device == 'automatic' and setup.dirty
    assert setup.save_settings()
    assert state.configuration.preparation.device == 'cpu'
    assert registry is dialog.execution_service.engines
    dialog.close(); manager.close(); dialog.deleteLater(); manager.deleteLater(); app.processEvents()


def test_active_dialog_close_escape_and_accept_require_confirmed_stop(app, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QMessageBox
    calls = []
    class Execution:
        def busy(self): return True
        def snapshot(self): return TrainingJobSnapshot('train', 'running')
        def stop_active(self): calls.append('stop'); raise RuntimeError('not confirmed')
    dialog = AIExperimentDialog(execution_service=Execution())
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.No)
    dialog.show(); app.processEvents()
    dialog.reject(); dialog.accept(); dialog.close()
    assert dialog.isVisible() and not calls
    assert not dialog._confirm_close() and not calls
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: None)
    monkeypatch.setattr('piriview.ui.background.run_import_task', lambda parent, message, operation, **kw: operation())
    assert not dialog._confirm_close() and calls == ['stop']
    dialog.deleteLater(); app.processEvents()


def test_shared_runtime_reservation_blocks_reconfigure_diagnostics_and_shutdown(tmp_path):
    service = RuntimeJobService(tmp_path, 'test-engine')
    interpreter = tmp_path / 'python.exe'; interpreter.write_bytes(b'interpreter')
    service.configure(interpreter, trusted=True)
    try:
        service.begin_training()
        with pytest.raises(Exception, match='TRAIN'): service.configure(interpreter, trusted=True)
        with pytest.raises(Exception, match='TRAIN'): service.submit('runtime.qualify_devices')
        with pytest.raises(Exception, match='TRAIN'): service.shutdown()
        assert service.engine_busy()
    finally:
        service.end_training(); service.shutdown()


def test_device_diagnostic_is_owned_validated_and_not_reused_after_reconfigure(tmp_path, monkeypatch):
    class Process:
        def __init__(self, argv, cwd, env, **limits):
            request = json.loads((cwd / 'request.json').read_text())
            result = {**request, 'python': '3.11', 'platform': 'win32', 'machine': 'AMD64', 'executable': argv[0],
                'versions': {name: '2.8.1' for name in ('nnunetv2', 'torch', 'numpy', 'scipy', 'SimpleITK')},
                'device': 'cpu', 'model_execution': False, 'framework_check': 'cpu_smoke_passed',
                'framework_message': None, 'inventory_sha256': 'a'*64,
                'hardware': {'cpu_available': True, 'cuda_devices': [], 'errors': []}}
            (cwd / 'result.json').write_text(json.dumps(result))
        def poll(self): return 0
        def stop(self): pass
        def close(self): pass
    monkeypatch.setattr(runtime_module, 'OwnedProcess', Process)
    service = RuntimeJobService(tmp_path, 'test-engine')
    interpreter = tmp_path / 'python.exe'; interpreter.write_bytes(b'interpreter')
    service.configure(interpreter, trusted=True)
    try:
        engine = create_engine_registry(service).get('local_nnunet')
        job = wait(service, engine.diagnose())
        assert job.state == 'succeeded' and engine.capabilities().cpu_available
        service.configure(interpreter, trusted=True)
        assert service.device_qualification() is None and not engine.capabilities().checked
    finally:
        service.shutdown()


def test_device_worker_reports_only_gpus_that_pass_framework_checks(monkeypatch):
    from types import SimpleNamespace
    from piriview.ai.runtime.worker import qualify_devices
    class Tensor:
        grad = 2
        def __mul__(self, other): return self
        def sum(self): return self
        def backward(self): pass
    class DeviceContext:
        def __enter__(self): pass
        def __exit__(self, *args): pass
    def properties(index):
        if index == 1: raise RuntimeError('unsupported GPU')
        return SimpleNamespace(name=f'GPU {index}', total_memory=6 * 1024**3)
    cuda = SimpleNamespace(is_available=lambda: True, device_count=lambda: 3,
        synchronize=lambda device: None, get_device_properties=properties,
        device=lambda index: DeviceContext(), empty_cache=lambda: None)
    torch = SimpleNamespace(cuda=cuda, device=lambda text: text, ones=lambda *a, **kw: Tensor(),
        equal=lambda a,b: a == b, full_like=lambda value,n: n)
    monkeypatch.setitem(sys.modules, 'torch', torch)
    hardware = qualify_devices()
    assert [device['device_id'] for device in hardware['cuda_devices']] == ['cuda:0', 'cuda:2']
    assert hardware['cpu_available'] and 'unsupported GPU' in hardware['errors'][0]


def test_main_menu_reuses_engine_registry_and_existing_inference_surface(app, monkeypatch):  # noqa: F811
    from piriview.ui.main_window import MainWindow
    window = MainWindow()
    try:
        assert window.ai_engines_action.text() == 'AI Engines…'
        assert window.ai_training.engines is window.ai_engines
        window.ai_inference_action.trigger()
        assert window.tool_palettes.current_key() == 'ai'
        seen = []
        monkeypatch.setattr(AIExperimentDialog, 'exec', lambda dialog: seen.append(dialog.execution_service) or 0)
        window.ai_experiment_action.trigger()
        assert seen == [window.ai_training]
    finally:
        window.close(); window.deleteLater(); app.processEvents()


def test_relocated_windows_launcher_cannot_execute_another_python(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from piriview.ai.training import local_engine as local_module
    runtime = _runtime(tmp_path); engine = LocalNNUNetEngine(runtime)
    monkeypatch.setattr(local_module, 'os', SimpleNamespace(name='nt'))
    assert engine.status().ready
    command = Path(runtime.configuration()['interpreter']).parent / 'Scripts' / 'nnUNetv2_train.exe'
    command.write_bytes(b'entrypoint\n#!C:\\OtherResearchProject\\python.exe\r\n')
    assert engine.status().state == 'broken'
    assert 'configured Python' in engine.status().details
    with pytest.raises(ValueError, match='configured Python'): engine.resolve_environment()
