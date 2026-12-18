"""TRAIN-02A single-model domain, nnU-Net adapter and execution boundary."""

import json
import shutil
import sys
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_batch_experiment import dataset
from test_import_ui import app  # noqa: F401 -- pytest fixture

from piriview.ai.contracts import (
    PipelineArtifactType,
    PipelinePortSpec,
    PipelineSpec,
    PipelineStageSpec,
    TrainingStageConfiguration,
)
from piriview.ai.experiments import (
    ExperimentConfiguration,
    ExperimentState,
    import_experiment_preparation,
    import_portable_dataset,
)
from piriview.ai.training import worker
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.pipeline import (
    NNUNetTrainingSettings,
    build_single_model_pipeline,
    read_single_model_pipeline,
)
from piriview.ai.training.service import TrainingExecutionService, TrainingJobSnapshot
from piriview.batch.experiment import preparation_environment
from piriview.batch.package import export_dataset_package


def _prepared(tmp_path):
    controller, snapshot_path, _, options = dataset(tmp_path, count=4)
    package = export_dataset_package(snapshot_path, controller.batch.store,
                                     tmp_path / "portable", controller.current_user)
    imported = import_portable_dataset(package.root)
    options = replace(options, output_directory=str(tmp_path / "train-output"),
                      recipe=replace(options.recipe, normalization="training_zscore",
                                     augmentation="none"))
    settings = NNUNetTrainingSettings(
        731, "PiriViewTest", trainer="nnUNetTrainer", fold=0,
        device=options.device, output_directory=options.output_directory)
    return controller, snapshot_path, imported, options, settings


def _runtime(tmp_path):
    environment = tmp_path / "runtime"
    scripts = environment / "Scripts"
    scripts.mkdir(parents=True)
    interpreter = environment / "python.exe"
    shutil.copyfile(sys.executable, interpreter)
    for name in ("nnUNetv2_plan_and_preprocess.exe", "nnUNetv2_train.exe"):
        (scripts / name).write_bytes(b"test executable\n#!" + str(interpreter).encode() + b"\r\n")
    digest = sha256(interpreter.read_bytes()).hexdigest()

    class Runtime:
        def device_qualification(self):
            return {"hardware": {"cpu_available": True, "cuda_devices": [], "errors": []},
                    "versions": {"nnunetv2": "2.8.1"}}
        def configuration(self):
            return {"interpreter": str(interpreter), "executable_sha": digest}
    return Runtime()


def _wait(service):
    deadline = time.monotonic() + 10
    while service.snapshot().state not in {"succeeded", "failed", "cancelled"}:
        assert time.monotonic() < deadline
        time.sleep(.01)
    return service.snapshot()


def test_single_model_pipeline_is_typed_serializable_and_dataset_bound(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    binding, recipe, restored_settings = read_single_model_pipeline(pipeline)

    assert tuple(stage.kind for stage in pipeline.stages) == ("dataset", "preprocessing", "training")
    assert len(pipeline.connections) == 2 and not pipeline.validate().issues
    assert binding.dataset_id == imported.snapshot.dataset_id
    assert binding.content_sha256 == imported.snapshot.content_sha256
    assert binding.manifest_sha256 == imported.manifest_sha256
    assert binding.cases == options.cases and recipe == options.recipe
    assert restored_settings == settings
    assert PipelineSpec.from_json(pipeline.to_json()) == pipeline
    assert str(imported.path) not in pipeline.to_json().decode()
    configuration = ExperimentConfiguration(imported, options, pipeline)
    assert ExperimentConfiguration.from_dict(
        configuration.to_dict(), dataset=imported) == configuration
    with pytest.raises(ValueError, match="requires reviewed preparation"):
        ExperimentConfiguration(imported, None, pipeline)
    with pytest.raises(ValueError, match="inconsistent"):
        ExperimentConfiguration(imported, replace(options, seed=options.seed + 1), pipeline)


def test_authoritative_pipeline_tracks_preparation_fold_trainer_device_and_output(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.configure_single_model(settings)
    original = state.pipeline
    state.set_training_settings(replace(settings, fold=3, trainer="nnUNetTrainer"))
    assert read_single_model_pipeline(state.pipeline)[2].fold == 3
    assert read_single_model_pipeline(state.pipeline)[2].trainer == "nnUNetTrainer"
    assert state.pipeline is not original

    changed = replace(options, seed=99, device="cuda:0",
                      output_directory=str(tmp_path / "other-output"))
    state.set_preparation(changed)
    binding, recipe, mapped = read_single_model_pipeline(state.pipeline)
    assert binding.seed == 99 and binding.cases == changed.cases
    assert mapped.device == "cuda:0" and mapped.output_directory == changed.output_directory
    assert recipe is changed.recipe


def test_portable_preparation_record_binds_without_batch_execution_dependency(tmp_path):
    controller, source, imported, options, _ = _prepared(tmp_path)
    # Publish the already reviewed AI-09 declaration, then bind only its immutable
    # record to the independently imported portable bytes.
    original = replace(options, output_directory=str(tmp_path / "published-output"))
    review = controller.batch.review_experiment(source, original, preparation_environment())
    record = tmp_path / "reviewed.piriexperiment.json"
    controller.batch.freeze_experiment(record, review, preparation_environment(), confirmed=True)
    loaded = import_experiment_preparation(record, imported)
    assert loaded == original


def test_backend_materializes_native_nnunet_raw_data_without_batch_workspace(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    workspace = NNUNetBackendAdapter().materialize(imported, pipeline)

    dataset_root = workspace.raw / workspace.dataset_folder
    dataset_json = json.loads((dataset_root / "dataset.json").read_text())
    assert dataset_json["channel_names"] == {"0": "PiriViewZScore_image"}
    assert dataset_json["labels"] == {"background": 0, "Lesion": 1}
    assert dataset_json["numTraining"] == 2
    assert len(tuple((dataset_root / "imagesTr").glob("*_0000.nii.gz"))) == 2
    assert len(tuple((dataset_root / "labelsTr").glob("*.nii.gz"))) == 2
    assert workspace.train_cases == ("pv_0001",)
    assert workspace.validation_cases == ("pv_0002",)
    assert not any("batch" in str(path).casefold() for path in workspace.root.rglob("*"))
    (dataset_root / "dataset.json").write_text("{}")
    with pytest.raises(ValueError, match="raw input changed"):
        NNUNetBackendAdapter().materialize(imported, pipeline)


def test_backend_rejects_unimplemented_preprocessing_and_augmentation(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    adapter = NNUNetBackendAdapter()
    for recipe, message in (
        (replace(options.recipe, normalization="none"), "z-score"),
        (replace(options.recipe, augmentation="training_mirror"), "augmentation"),
    ):
        pipeline = build_single_model_pipeline(imported, replace(options, recipe=recipe), settings)
        with pytest.raises(ValueError, match=message):
            adapter.validate(imported, pipeline)


def test_execution_service_maps_real_cli_arguments_and_preserves_changed_fold(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.record_verification(imported, succeeded=True)
    state.configure_single_model(settings)
    commands = []

    class Process:
        def __init__(self, argv, cwd, env, **limits):
            request = json.loads((cwd / "request.json").read_text())
            commands.append((request["operation"], request["argv"], dict(env), limits))
            if request["operation"] == "preprocess":
                folder = f"Dataset{settings.dataset_number:03d}_{settings.dataset_name}"
                prepared = Path(env["nnUNet_preprocessed"]) / folder
                prepared.mkdir(parents=True)
                (prepared / "nnUNetPlans.json").write_text("{}")
                (prepared / "dataset.json").write_text("{}")
            (cwd / "result.json").write_text(json.dumps({
                "protocol": 1, "operation": request["operation"], "returncode": 0}))
        def poll(self): return 0
        def stop(self): pass
        def close(self): pass

    service = TrainingExecutionService(_runtime(tmp_path), process_factory=Process)
    assert _wait_after(service, lambda: service.start_preprocessing(imported, state.pipeline)).state == "succeeded"
    state.set_training_settings(replace(settings, fold=2, trainer="nnUNetTrainer"))
    assert _wait_after(service, lambda: service.start_training(imported, state.pipeline)).state == "succeeded"
    assert commands[0][0] == "preprocess"
    assert commands[0][1][1:] == ["-d", "731", "-c", "3d_fullres", "--verify_dataset_integrity"]
    assert commands[1][0] == "train"
    assert commands[1][1][1:4] == ["731", "3d_fullres", "2"]
    assert commands[1][1][4:] == ["-tr", "nnUNetTrainer", "-p", "nnUNetPlans", "-device", "cpu"]
    assert commands[1][2]["nnUNet_raw"].endswith("nnUNet_raw")
    split = json.loads((Path(options.output_directory) / "nnUNet_preprocessed" /
                        "Dataset731_PiriViewTest" / "splits_final.json").read_text())
    assert split[2] == {"train": ["pv_0001"], "val": ["pv_0002"]}


def _wait_after(service, start):
    start()
    return _wait(service)


def test_structurally_invalid_pipeline_never_reaches_process_factory(tmp_path):
    _, _, imported, _, _ = _prepared(tmp_path)
    calls = []
    required = PipelinePortSpec("input", "Input", PipelineArtifactType("dataset"))
    invalid = PipelineSpec("invalid", "Invalid", (
        PipelineStageSpec("train", "training", "Train", inputs=(required,)),))
    service = TrainingExecutionService(_runtime(tmp_path), process_factory=lambda *a, **k: calls.append(a))
    with pytest.raises(ValueError, match="structural validation"):
        service.start_training(imported, invalid)
    assert not calls and service.snapshot().state == "idle"


def test_training_cancellation_stops_owned_process_boundary(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    stopped = []

    class Process:
        def __init__(self, argv, cwd, env, **limits):
            self.running = True
        def poll(self): return None if self.running else 1
        def stop(self):
            self.running = False
            stopped.append(True)
        def close(self): pass

    # Precreate the representation expected by a training launch; cancellation
    # then exercises only the process owner, not an expensive nnU-Net run.
    adapter = NNUNetBackendAdapter()
    runtime = _runtime(tmp_path)
    workspace = adapter.materialize(imported, pipeline)
    prepared = workspace.preprocessed / workspace.dataset_folder
    prepared.mkdir(parents=True)
    (prepared / "nnUNetPlans.json").write_text("{}")
    (prepared / "dataset.json").write_text("{}")
    adapter.mark_preprocessed(workspace, settings)
    service = TrainingExecutionService(runtime, process_factory=Process)
    service.start_training(imported, pipeline)
    deadline = time.monotonic() + 5
    while service.snapshot().state != "running" and time.monotonic() < deadline:
        time.sleep(.01)
    assert service.cancel()
    assert _wait(service).state == "cancelled"
    assert stopped


def test_isolated_worker_allows_only_the_expected_nnunet_executable(tmp_path, monkeypatch):
    executable = tmp_path / "nnUNetv2_train.exe"
    executable.write_bytes(b"entrypoint")
    argv = [str(executable), "731", "3d_fullres", "0", "-tr", "nnUNetTrainer",
            "-p", "nnUNetPlans", "-device", "cpu"]
    (tmp_path / "request.json").write_text(json.dumps({
        "protocol": 1, "operation": "train", "argv": argv}))
    called = []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker.subprocess, "Popen",
        lambda value, **kwargs: called.append((value, kwargs)) or SimpleNamespace(poll=lambda: 0, wait=lambda: 0))
    assert worker.main() == 0
    assert called[0][0] == argv and called[0][1]["shell"] is False
    assert json.loads((tmp_path / "result.json").read_text())["returncode"] == 0

    (tmp_path / "request.json").write_text(json.dumps({
        "protocol": 1, "operation": "train", "argv": [str(tmp_path / "cmd.exe"), "/c", "whoami"]}))
    (tmp_path / "cmd.exe").write_bytes(b"not allowed")
    with pytest.raises(ValueError, match="allowlisted"):
        worker.main()


def test_nnunet_configuration_is_backend_specific_not_generic_stage_logic(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    stage = pipeline.get_stage("training.single")
    assert stage.configuration.backend_id == "nnunet.v2"
    assert stage.configuration.engine_id == "local_nnunet"
    assert not hasattr(stage, "fold") and not hasattr(stage, "trainer")
    assert NNUNetTrainingSettings.from_stage_configuration(stage.configuration) == settings


def test_default_local_engine_resolves_runtime_outside_pipeline_and_translates_without_qt(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    serialized = pipeline.to_json().decode()
    runtime = _runtime(tmp_path)
    engine = LocalNNUNetEngine(runtime)

    status = engine.status()
    assert status.engine_id == "local_nnunet" and status.ready
    assert status.environment == runtime.configuration()["interpreter"]
    assert runtime.configuration()["interpreter"] not in serialized
    assert "Aorta" not in serialized and "local_nnunet" in serialized

    launch = engine.prepare("preprocess", imported, pipeline)
    assert launch.argv[1:] == (
        "-d", "731", "-c", "3d_fullres", "--verify_dataset_integrity")
    assert launch.interpreter == Path(runtime.configuration()["interpreter"])
    assert launch.workspace.root == Path(options.output_directory)
    with pytest.raises(ValueError, match="lowercase identifier"):
        TrainingStageConfiguration("nnunet.v2", {}, r"D:\\AnotherResearchProject")


def test_execution_service_uses_registered_piriview_engine_not_project_directory(tmp_path):
    _, _, imported, options, settings = _prepared(tmp_path)
    pipeline = build_single_model_pipeline(imported, options, settings)
    service = TrainingExecutionService(_runtime(tmp_path))
    status = service.engine_status(pipeline)
    assert status.engine_id == "local_nnunet"
    assert service._engine(pipeline).descriptor.backend_ids == ("nnunet.v2",)
    assert imported.path != Path(status.environment).parent


def test_staged_ui_edits_domain_pipeline_and_run_uses_that_pipeline(app, tmp_path):  # noqa: F811
    from piriview.ui.ai_experiment import AIExperimentDialog
    _, _, imported, options, settings = _prepared(tmp_path)
    state = ExperimentState(ExperimentConfiguration(imported, options))
    state.record_verification(imported, succeeded=True)
    state.configure_single_model(settings)

    class Execution:
        def capabilities(self, pipeline):
            from piriview.ai.engine import AIEngineCapabilities, AIComputeDevice
            return AIEngineCapabilities(True, (AIComputeDevice("cuda:0", "Test GPU"),), True)
        def __init__(self): self.calls = []
        def snapshot(self): return TrainingJobSnapshot()
        def engine_status(self, pipeline):
            return SimpleNamespace(engine_id="local_nnunet", display_name="PiriView Local nnU-Net",
                                   ready=True, environment="C:/PiriViewEngine/python.exe",
                                   message="Configured local environment.")
        def start_preprocessing(self, dataset, pipeline): self.calls.append(("preprocess", dataset, pipeline))
        def start_training(self, dataset, pipeline): self.calls.append(("train", dataset, pipeline))
        def cancel(self): return False

    from piriview.ai.engine import create_engine_registry
    from piriview.ai.experiments.collection import ExperimentEntry
    from uuid import uuid4
    entry=ExperimentEntry(str(uuid4()),"Existing training",state.configuration)
    state.restore_experiments(imported,(entry,),entry.experiment_id)
    state.record_verification(imported,succeeded=True)
    execution = Execution()
    execution.engines=create_engine_registry(_runtime(tmp_path))
    execution.preprocessing_status=lambda dataset,pipeline:(True,"Ready",Path(options.output_directory))
    dialog = AIExperimentDialog(state=state, execution_service=execution)
    try:
        setup = dialog.training_setup_view
        setup.fold.setValue(4)
        setup.trainer.setText("nnUNetTrainer")
        setup.trainer.editingFinished.emit()
        assert setup.dirty and read_single_model_pipeline(state.pipeline)[2].fold == 0
        assert not dialog.run_view.start_button.isEnabled()
        assert setup.save_settings()
        _, _, committed = read_single_model_pipeline(state.pipeline)
        assert committed.fold == 4 and committed.trainer == "nnUNetTrainer"
        assert setup.epochs.text() == "1000 · Model default"
        assert dialog.run_view.start_button.isEnabled()
        assert "PiriView Local nnU-Net" in dialog.run_view.engine_summary.text()
        assert "C:/PiriViewEngine/python.exe" not in dialog.run_view.engine_summary.text()
        dialog.preprocessing_view.run_preprocessing()
        dialog.run_view.start_training()
        assert [item[0] for item in execution.calls] == ["preprocess", "train"]
        assert all(item[1] is imported and item[2] is state.pipeline for item in execution.calls)
    finally:
        dialog.deleteLater(); app.processEvents()
