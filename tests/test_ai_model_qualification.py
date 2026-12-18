"""Exact model consent/staging, owned-job failures and fixed worker contracts."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from piriview.ai.runtime import RuntimeJobService, RuntimeError
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime import model_worker
from piriview.ai.runtime.qualification import review_model, check_review, stage_model, validate_model_result
from test_ai_execution_preflight import install_fixture
from test_ai_runtime import wait


def response(request, executable):
    hardware = dict(type="cpu", name="test CPU", logical_cpus=4, index=None, uuid=None,
                    total_memory=None, capability=None, cuda_runtime=None, cudnn=None)
    if request["device"].startswith("cuda:"):
        hardware.update(type="cuda", name="test GPU", index=int(request["device"].split(":")[1]),
                        uuid="test-device-id", total_memory=8 * 1024**3, capability=[8, 6], cuda_runtime="12.8")
    return {**{k: request[k] for k in ("protocol", "operation", "job_id", "review_sha256", "device")},
            "executable": executable, "python": "3.12.0", "platform": "win32",
            "versions": {name: "1.0" for name in model_worker.PACKAGES}, "inventory_sha256": "a" * 64,
            "check": "model_smoke_passed", "message": None, "patient_data_used": False, "inference_ready": False,
            "smoke": {"hardware": hardware, "output_shape": [1, 2, 8, 8, 8], "finite": True, "dtype": "float32",
                      "trainer": "nnUNetTrainer", "peak_cuda_bytes": 1024 if hardware["type"] == "cuda" else None}}


class ModelProcess:
    mode = "success"
    stopped = 0
    hook = None

    def __init__(self, argv, cwd, env, *, memory_bytes):
        assert argv[1:] == ["-I", str(runtime.MODEL_WORKER)]
        assert memory_bytes == 16 * 1024**3
        assert "PYTHONPATH" not in env and "CUDA_VISIBLE_DEVICES" not in env
        self.cwd = cwd
        request = json.loads((cwd / "request.json").read_text())
        assert (cwd / "checkpoint").read_bytes() == b"not executable model bytes"
        result = response(request, argv[0])
        if self.mode == "wrong_device":
            result["smoke"]["hardware"]["type"] = "cuda"
        elif self.mode == "wrong_shape":
            result["smoke"]["output_shape"][-1] = 7
        elif self.mode == "wrong_identity":
            result["review_sha256"] = "b" * 64
        elif self.mode == "inference_claim":
            result["inference_ready"] = True
        elif self.mode == "unavailable":
            result.update(check="unavailable", message="CUDA unavailable", smoke=None)
        if self.hook:
            type(self).hook()
        (cwd / "result.json").write_text(json.dumps(result))

    def poll(self):
        return None if self.mode == "hang" else 7 if self.mode == "crash" else 0

    def stop(self):
        type(self).stopped += 1

    def close(self):
        pass


@pytest.fixture
def model_service(tmp_path, monkeypatch):
    registry, entry, source = install_fixture(tmp_path)
    ModelProcess.mode, ModelProcess.stopped, ModelProcess.hook = "success", 0, None
    monkeypatch.setattr(runtime, "OwnedProcess", ModelProcess)
    service = RuntimeJobService(tmp_path / "app", "reviewer")
    executable = tmp_path / "python.exe"
    executable.write_bytes(b"trusted synthetic interpreter")
    service.configure(executable, trusted=True)
    review = review_model(registry, entry.install_id, "segment")
    yield service, registry, entry, review
    service.shutdown()


def submit(fixture, **kwargs):
    service, registry, _, review = fixture
    return service.submit_model(registry, review, trusted=True, expected_config=service.configuration(), **kwargs)


@pytest.mark.parametrize("device", ["cpu", "cuda:0", "cuda:2"])
def test_exact_consent_and_historical_result_never_enable_inference(model_service, device):
    service, registry, entry, review = model_service
    before = registry.load_record(entry.install_id)
    job = wait(service, submit(model_service, device=device))
    assert job.state == "succeeded", job.message
    assert job.result["inference_ready"] is False
    assert job.result["qualification"] == "historical_model_smoke_only"
    assert job.result["review_sha256"] == review.sha256
    assert job.result["device"] == device
    assert registry.load_record(entry.install_id) == before
    assert registry.get_entry(entry.install_id) == entry
    with sqlite3.connect(service.root / "runtime.sqlite3") as db:
        saved = db.execute("SELECT profile_id, review_sha256, executable_sha256, device FROM model_consents WHERE job_id=?", (job.job_id,)).fetchone()
    assert saved == ("reviewer", review.sha256, service.configuration()["executable_sha"], device)
    assert not list(service.jobs_root.iterdir())
    assert ModelProcess.stopped


@pytest.mark.parametrize("mode", ["wrong_device", "wrong_shape", "wrong_identity", "inference_claim", "crash", "hang", "unavailable"])
def test_model_failure_cannot_adopt_pass_evidence(model_service, mode):
    ModelProcess.mode = mode
    service = model_service[0]
    job = wait(service, submit(model_service, timeout_seconds=0.1))
    assert job.state == "failed"
    assert job.result is None or job.result["check"] == "unavailable"
    assert not list(service.jobs_root.iterdir())
    assert ModelProcess.stopped


@pytest.mark.parametrize('mode', ['success', 'unavailable'])
@pytest.mark.parametrize('cancel', [False, True])
def test_model_completion_waits_for_cleanup(model_service, monkeypatch, mode, cancel):
    service = model_service[0]
    ModelProcess.mode = mode
    remove = runtime.shutil.rmtree
    observed = []
    def check_cleanup(path, *args, **kwargs):
        if path.parent == service.jobs_root:
            observed.append(next(j for j in service.jobs() if j.job_id == path.name).state)
            if cancel:
                service.cancel(path.name)
        return remove(path, *args, **kwargs)
    monkeypatch.setattr(runtime.shutil, 'rmtree', check_cleanup)
    job = wait(service, submit(model_service))
    assert observed == ['validating']
    assert job.state == ('cancelled' if cancel else 'succeeded' if mode == 'success' else 'failed')
    assert not list(service.jobs_root.iterdir())


def test_trust_and_engine_binding_are_mandatory(model_service):
    service, registry, _, review = model_service
    with pytest.raises(RuntimeError, match="trust"):
        service.submit_model(registry, review)
    with pytest.raises(RuntimeError, match="engine changed"):
        service.submit_model(registry, review, trusted=True, expected_config={})
    with pytest.raises(RuntimeError):
        service.submit("model.qualify")
    with pytest.raises(ValueError, match="explicit CUDA"):
        submit(model_service, device="cuda; run something")
    assert not service.jobs()


def test_review_is_immutable_and_changed_weights_prevent_launch(model_service):
    service, registry, entry, review = model_service
    review.description["component"]["adapter"]["configuration"] = "2d"
    assert review.description["component"]["adapter"]["configuration"] == "3d_fullres"
    (entry.managed_path / "checkpoint_best.pth").write_bytes(b"changed")
    with pytest.raises(ValueError):
        submit(model_service)
    assert not service.jobs()


@pytest.mark.parametrize("change", ["weights", "interpreter", "disable"])
def test_changes_during_worker_invalidate_evidence(model_service, change):
    service, registry, entry, _ = model_service
    def mutate():
        if change == "weights":
            (entry.managed_path / "checkpoint_best.pth").write_bytes(b"changed")
        elif change == "interpreter":
            Path(service.configuration()["interpreter"]).write_bytes(b"replacement")
        else:
            registry.set_enabled(entry.install_id, False)
    ModelProcess.hook = mutate
    job = wait(service, submit(model_service))
    assert job.state == "failed" and job.result is None


def test_cancel_and_shutdown_own_active_and_queued_model_jobs(model_service):
    ModelProcess.mode = "hang"
    service = model_service[0]
    first, second = submit(model_service), submit(model_service)
    service.cancel(second)
    service.shutdown()
    states = {j.job_id: j.state for j in service.jobs()}
    assert states[first] == states[second] == "cancelled"
    assert not list(service.jobs_root.iterdir())


def test_prepared_draft_can_be_reviewed_without_promotion(tmp_path):
    registry, entry, source = install_fixture(tmp_path)
    payload = json.loads((source / "model.json").read_text())
    payload.update(kind="package_draft", unresolved=["Runtime not yet qualified"])
    payload["components"][0]["adapter"]["qualified_runtime_profile"] = None
    (source / "model.json").write_text(json.dumps(payload))
    from piriview.ai.registry import LocalModelRegistry
    other = LocalModelRegistry(tmp_path / "draft-app")
    draft = other.install(source)
    review = review_model(other, draft.install_id, "segment")
    assert review.component_id == "segment" and not draft.enabled
    assert other.get_entry(draft.install_id) == draft


@pytest.mark.parametrize("field,value", [("trainer_name", "CustomTrainer"), ("configuration", "2d"),
                                         ("fold", 1), ("plans", {}), ("dataset_json", {})])
def test_checkpoint_must_match_all_reviewed_training_declarations(field, value):
    component = {"adapter": {"configuration": "3d_fullres", "folds": ["0"], "test_time_augmentation": False}}
    plans, dataset = {"configurations": "test"}, {"labels": "test"}
    checkpoint = {"trainer_name": "nnUNetTrainer", "init_args": {"configuration": "3d_fullres", "fold": 0,
                  "plans": plans, "dataset_json": dataset}, "network_weights": {"test": 1}}
    assert model_worker.check_checkpoint(checkpoint, component, plans, dataset)[0] == {"test": 1}
    if field == "trainer_name":
        checkpoint[field] = value
    else:
        checkpoint["init_args"][field] = value
    with pytest.raises(ValueError):
        model_worker.check_checkpoint(checkpoint, component, plans, dataset)


def test_worker_missing_dependencies_is_bounded_actionable_failure(model_service, tmp_path):
    service, registry, _, review = model_service
    work = tmp_path / "worker-test"
    work.mkdir()
    stage_model(registry, review, work, service._cancel)
    request = dict(protocol=2, operation="model.qualify", job_id="fixed-test", model=review.description,
                   review_sha256=review.sha256, device="cpu")
    (work / "request.json").write_text(json.dumps(request))
    # -S deliberately removes site packages: exercise the actual fixed script's
    # missing dependency protocol independently of each test computer's ML setup.
    completed = subprocess.run([sys.executable, "-I", "-S", str(runtime.MODEL_WORKER)], cwd=work, timeout=20, capture_output=True)
    assert completed.returncode == 0, completed.stderr.decode()
    result = json.loads((work / "result.json").read_text())
    validate_model_result(result, request, Path(sys.executable), work)
    assert result["check"] == "unavailable" and "PackageNotFoundError" in result["message"]


def test_changed_private_copy_is_rejected(model_service, monkeypatch):
    original = ModelProcess.__init__
    def changed(self, argv, cwd, env, *, memory_bytes):
        original(self, argv, cwd, env, memory_bytes=memory_bytes)
        (cwd / "checkpoint").write_bytes(b"changed private bytes")
    monkeypatch.setattr(ModelProcess, "__init__", changed)
    job = wait(model_service[0], submit(model_service))
    assert job.state == "failed" and job.result is None


def test_ui_requires_review_and_exact_trust_and_resets_on_device_change(model_service, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from piriview.ui import ai_qualification as ui
    app = QApplication.instance() or QApplication([])
    service, registry, entry, _ = model_service
    monkeypatch.setattr(ui, "run_import_task", lambda parent, message, action, **kwargs: action())
    dialog = ui.AIModelQualificationDialog(service, registry, entry.install_id)
    dialog.show()
    app.processEvents()
    assert not dialog.start_button.isEnabled()
    dialog.prepare()
    assert dialog.review is not None and not dialog.start_button.isEnabled()
    assert entry.package_sha256 in dialog.report.toPlainText()
    dialog.trust.setChecked(True)
    assert dialog.start_button.isEnabled()
    dialog.device.setCurrentIndex(1)
    assert dialog.review is None and not dialog.trust.isChecked()
    dialog.prepare()
    dialog.trust.setChecked(True)
    dialog.start()
    job = wait(service, dialog.job_id)
    dialog.refresh()
    assert job.state == "succeeded" and "Historical test only" in dialog.report.toPlainText()
    dialog.prepare()
    assert dialog.job_id is None and "Review SHA-256" in dialog.report.toPlainText()
    dialog.close()
    assert not dialog.timer.isActive()


def test_fixed_constructor_accepts_stock_types_without_dynamic_imports(monkeypatch):
    from types import ModuleType, SimpleNamespace
    module = ModuleType("dynamic_network_architectures.architectures.unet")
    module.PlainConvUNet = lambda **kwargs: kwargs
    module.ResidualEncoderUNet = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, module.__name__, module)
    torch = SimpleNamespace(nn=SimpleNamespace(Conv2d=object(), Conv3d=object(), InstanceNorm2d=object(),
                                              InstanceNorm3d=object(), LeakyReLU=object()))
    architecture = dict(network_class_name=module.__name__ + ".PlainConvUNet",
                        arch_kwargs=dict(conv_op="torch.nn.modules.conv.Conv3d", norm_op="torch.nn.modules.instancenorm.InstanceNorm3d",
                                         dropout_op=None, nonlin="torch.nn.LeakyReLU"),
                        _kw_requires_import=["conv_op", "norm_op", "dropout_op", "nonlin"])
    result = model_worker.build_network(torch, {"architecture": architecture}, 2)
    assert result["conv_op"] is torch.nn.Conv3d and result["nonlin"] is torch.nn.LeakyReLU
    assert result["input_channels"] == 1 and result["num_classes"] == 2 and result["deep_supervision"] is False
    architecture["arch_kwargs"]["conv_op"] = "untrusted.module.Conv3d"
    with pytest.raises(KeyError):
        model_worker.build_network(torch, {"architecture": architecture}, 2)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process-tree ownership integration")
def test_real_owned_model_worker_reports_failure_and_cleans_up(tmp_path):
    registry, entry, _ = install_fixture(tmp_path)
    service = RuntimeJobService(tmp_path / "app", "windows-reviewer")
    try:
        service.configure(Path(sys.executable), trusted=True)
        review = review_model(registry, entry.install_id, "segment")
        job_id = service.submit_model(registry, review, trusted=True, expected_config=service.configuration(), timeout_seconds=30)
        import time
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            job = next(j for j in service.jobs() if j.job_id == job_id)
            if job.state not in runtime.ACTIVE:
                break
            time.sleep(0.02)
        assert job.state == "failed", job.message
        assert job.result and job.result["check"] == "unavailable"
        assert job.result["inference_ready"] is False
    finally:
        service.shutdown()
    assert not list(service.jobs_root.iterdir())
