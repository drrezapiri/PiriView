"""Durable folds, engine-owned continuation, safe queueing and independent deletion."""

import json
import os
import sys
import threading
import time
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QGroupBox, QMessageBox
from test_import_ui import app  # noqa: F401
from test_train_02a import _runtime
from test_train_02c import configured, preprocessed

from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.deletion import cleanup_experiment
from piriview.ai.runtime.owned import OwnedProcess
from piriview.ai.training import nnunet_entry, worker
from piriview.ai.training.folds import FoldRunStore
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService
from piriview.ui.ai_experiment import AIExperimentDialog


def checkpoint(path, ownership=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("checkpoint/data.pkl", b"test owned metadata")
    if ownership is not None:
        nnunet_entry.write_checkpoint_evidence(path, ownership, 3)


def wait(service):
    deadline = time.monotonic() + 8
    while service.busy():
        assert time.monotonic() < deadline, service.snapshot()
        time.sleep(0.01)
    return service.snapshot()


def fixture(tmp_path, *, failing=None, held=False, stopped=None):
    state = configured(tmp_path)
    preprocessed(state)
    state.record_verification(state.dataset, succeeded=True)
    state.set_training_settings(
        replace(read_single_model_pipeline(state.pipeline)[2], epochs=3, batch_size=2)
    )
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    calls, processes = [], []

    class Process:
        def __init__(self, argv, cwd, env, **limits):
            cwd = Path(argv[3]) if len(argv) == 4 else cwd
            request = json.loads((cwd / "request.json").read_text())
            args = request["argv"]
            fold = int(args[3])
            calls.append((fold, args, request))
            self.code = None if held else 1 if fold == failing else 0
            self.stopped = False
            processes.append(self)
            (cwd / "nnunet.log").write_text(f"Fold {fold}\nEpoch 2\n", encoding="utf-8")
            settings = engine.backend.validate(
                state.dataset, service._fold_store.pipeline(fold)
            )[2]
            model = engine._training_locations(
                state.dataset, service._fold_store.pipeline(fold)
            )[2]
            checkpoint(
                model
                / (
                    "checkpoint_latest.pth"
                    if held or fold == failing
                    else "checkpoint_final.pth"
                ),
                service._fold_store.ownership(fold),
            )
            (cwd / "result.json").write_text(
                json.dumps(
                    dict(operation="train", protocol=1, returncode=self.code or 0)
                )
            )
            assert (
                settings.epochs == 3
                and settings.batch_size == 2
                and settings.device == "automatic"
            )

        def poll(self):
            return self.code

        def stop(self):
            if stopped is not None:
                assert stopped.wait(5)
            self.code = self.code if self.code is not None else -1
            self.stopped = True

        def close(self):
            assert self.stopped

    service = TrainingExecutionService(
        engine.runtime_service, engine=engine, process_factory=Process
    )
    return state, service, engine, calls, processes


def test_saved_plan_sequential_completion_skip_reload_models_logs(tmp_path):
    state, service, engine, calls, processes = fixture(tmp_path)
    original = state.configuration.to_dict()
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document.save(state)
    try:
        assert [r["state"] for r in service.fold_records(state)] == [
            "pending",
            "pending",
        ]
        service.start_folds(state, mode="all")
        assert wait(service).state == "succeeded"
        records = service.fold_records(state)
        assert [r["state"] for r in records] == ["completed", "completed"]
        assert [c[0] for c in calls] == [0, 1] and all(p.stopped for p in processes)
        assert records[0]["log_path"] != records[1]["log_path"]
        assert all(
            r["artifacts"] and f"fold_{r['fold']}" in r["artifacts"][0] for r in records
        )
        assert all(r["epoch"] == 3 for r in records)
        assert state.configuration.to_dict() == original
        with pytest.raises(ValueError, match="No eligible"):
            service.start_folds(state, mode="all")
        new = TrainingExecutionService(engine.runtime_service, engine=engine)
        assert [r["state"] for r in new.fold_records(state)] == [
            "completed",
            "completed",
        ]
        new.shutdown()
        _, entries, _ = DatasetExperimentsDocument.load(state.dataset)
        assert entries[0].configuration.to_dict() == original
    finally:
        service.shutdown()


def test_selected_fold_and_failure_stop_later_pending(tmp_path):
    state, service, _, calls, _ = fixture(tmp_path, failing=0)
    try:
        service.start_folds(state, mode="all")
        assert wait(service).state == "failed"
        assert [r["state"] for r in service.fold_records(state)] == [
            "failed",
            "pending",
        ]
        assert not service.fold_records(state)[0]["artifacts"] and [
            c[0] for c in calls
        ] == [0]
        with pytest.raises(ValueError, match="explicit"):
            service.start_folds(state, mode="all")
        service.start_folds(state, mode="selected", selected=(1,))
        assert wait(service).state == "succeeded" and [c[0] for c in calls] == [0, 1]
        assert service.fold_records(state)[0]["state"] == "failed"
    finally:
        service.shutdown()


def test_cancel_waits_for_tree_confirmation_preserves_config_checkpoint_and_pending(
    tmp_path,
):
    stopped = threading.Event()
    state, service, _, calls, processes = fixture(tmp_path, held=True, stopped=stopped)
    original = state.configuration.to_dict()
    try:
        service.start_folds(state, mode="all")
        deadline = time.monotonic() + 5
        while service.snapshot().state != "running":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        service.cancel()
        assert service.snapshot().state == "cancelling"
        assert service.fold_records(state)[0]["state"] == "cancelling"
        with pytest.raises(RuntimeError, match="current"):
            service.start_folds(state)
        assert not processes[0].stopped
        stopped.set()
        assert wait(service).state == "cancelled" and processes[0].stopped
        records = service.fold_records(state)
        assert [r["state"] for r in records] == ["cancelled", "pending"]
        assert records[0]["resumable"] and not records[0]["artifacts"]
        assert state.configuration.to_dict() == original and len(calls) == 1
        text = Path(records[0]["log_path"]).read_text()
        assert (
            "Cancellation requested" in text and "Training process terminated" in text
        )
    finally:
        stopped.set()
        service.shutdown()


@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "preparing",
        "running",
        "cancelling",
        "completed",
        "failed",
        "cancelled",
        "interrupted",
    ],
)
def test_persist_states_and_recover_only_stale_active(tmp_path, status):
    state, service, engine, _, _ = fixture(tmp_path)
    store = service._history(state)
    store.update(0, state=status)
    reopened = TrainingExecutionService(engine.runtime_service, engine=engine)
    try:
        expected = (
            "interrupted"
            if status in {"preparing", "running", "cancelling"}
            else status
        )
        records = reopened.fold_records(state)
        assert records[0]["state"] == expected and not records[0]["resumable"]
        assert records[1]["state"] == "pending"
    finally:
        reopened.shutdown()
        service.shutdown()


def test_checkpoint_resume_identity_changed_settings_clone_and_backend_flag(tmp_path):
    state, service, engine, calls, _ = fixture(tmp_path, failing=0)
    try:
        service.start_folds(state, mode="selected", selected=(0,))
        wait(service)
        store = service._history(state)
        record = store.records[0]
        assert record["resumable"]
        launch = engine.prepare(
            "train",
            state.dataset,
            store.pipeline(0),
            ownership=store.ownership(0),
            resume=record["checkpoint"],
        )
        assert launch.argv[-1] == "--c"
        request = json.loads((launch.workspace.root / "request.json").read_text())
        assert request["resume_checkpoint"] == record["checkpoint"]["path"]
        (launch.workspace.root / "cancel.request").write_text("cancel")
        (launch.workspace.root / "result.json").write_text("stale result")
        engine.prepare(
            "train",
            state.dataset,
            store.pipeline(0),
            ownership=store.ownership(0),
            resume=record["checkpoint"],
        )
        assert not (launch.workspace.root / "cancel.request").exists()
        assert not (launch.workspace.root / "result.json").exists()
        store.update(0, state="running")
        reopened = TrainingExecutionService(
            engine.runtime_service,
            engine=engine,
            process_factory=service.process_factory,
        )
        assert reopened.fold_records(state)[0]["state"] == "interrupted"
        # Use the reopened store with the same fake engine/process helper.
        service._histories.clear()
        service.start_folds(state, mode="selected", selected=(0,), action="resume")
        wait(service)
        assert calls[-1][1][-1] == "--c"
        reopened.shutdown()
        original = state.selected_experiment
        source = record["checkpoint"]["path"]
        changed = replace(
            original,
            configuration=replace(
                original.configuration, task=original.configuration.task
            ),
        )
        wrong = dict(store.ownership(0), fold=1)
        assert (
            engine.inspect_training(state.dataset, store.pipeline(0), wrong)[
                "checkpoint"
            ]
            is None
        )
        state.set_training_settings(
            replace(read_single_model_pipeline(state.pipeline)[2], epochs=4)
        )
        assert service.fold_records(state)[0]["state"] == "pending"
        state.clone_experiment("Clone")
        assert (
            not service.fold_records(state)[0]["checkpoint"] and Path(source).is_file()
        )
        assert changed.experiment_id == original.experiment_id
    finally:
        service.shutdown()


def test_restart_preserves_previous_attempt_and_no_completed_model_without_artifact(
    tmp_path,
):
    state, service, engine, _, _ = fixture(tmp_path, failing=0)
    try:
        service.start_folds(state, mode="selected", selected=(0,))
        wait(service)
        prior = service.fold_records(state)[0]["checkpoint"]["path"]
        service.start_folds(state, mode="selected", selected=(0,), action="restart")
        wait(service)
        assert service.fold_records(state)[0]["attempt"] == 1 and Path(prior).is_file()
        engine.inspect_training = lambda *a: dict(
            checkpoint=None, epoch=None, log_path=None, artifacts=[]
        )
        service.start_folds(state, mode="selected", selected=(1,))
        assert wait(service).state == "failed"
        assert not service.fold_records(state)[1]["artifacts"]
    finally:
        service.shutdown()


def test_engine_owned_resume_guard_refuses_fallback_and_restores_module(tmp_path):
    folder = tmp_path / "fold_0"
    selected = folder / "checkpoint_latest.pth"
    checkpoint(selected)
    trainer = SimpleNamespace(num_epochs=1000, output_folder=str(folder))
    seen = []

    def loader(
        trainer, continue_training, validation_only, pretrained_weights_file=None
    ):
        seen.append(str(selected))

    module = SimpleNamespace(
        get_trainer_from_args=lambda *a, **kw: trainer, maybe_load_checkpoint=loader
    )

    def entry():
        assert module.get_trainer_from_args().num_epochs == 3
        module.maybe_load_checkpoint(trainer, True, False)

    module.run_training_entry = entry
    nnunet_entry.run(
        3, ["803", "3d_fullres", "0", "--c"], module, resume_checkpoint=str(selected)
    )
    assert seen == [str(selected)] and module.maybe_load_checkpoint is loader
    selected.unlink()
    with pytest.raises(ValueError, match="fresh training refused"):
        nnunet_entry.run(
            3,
            ["803", "3d_fullres", "0", "--c"],
            module,
            resume_checkpoint=str(selected),
        )
    assert module.maybe_load_checkpoint is loader


def test_worker_resume_reaches_owned_guard_without_epoch_override(
    tmp_path, monkeypatch
):
    executable = tmp_path / "nnUNetv2_train.exe"
    executable.write_bytes(b"qualified command")
    selected = tmp_path / "model" / "checkpoint_latest.pth"
    checkpoint(selected)
    (tmp_path / "request.json").write_text(
        json.dumps(
            dict(
                protocol=1,
                operation="train",
                argv=[str(executable), "803", "3d_fullres", "0", "--c"],
                resume_checkpoint=str(selected),
            )
        )
    )
    calls = []

    class Child:
        def __init__(self, command, **kwargs):
            calls.append(command)

        def poll(self):
            return 0

        def wait(self):
            return 0

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker.subprocess, "Popen", Child)
    assert worker.main() == 0
    assert calls[0][4:8] == ["0", "--checkpoint", str(selected), "--"]
    assert calls[0][2] == "-u"
    assert Path(calls[0][3]).name == "nnunet_entry.py"


def test_pending_queue_stop_finishes_current_fold_and_blocks_other_owner_recovery(
    tmp_path,
):
    state, service, engine, calls, processes = fixture(tmp_path, held=True)
    other = TrainingExecutionService(engine.runtime_service, engine=engine)
    try:
        service.start_folds(state, mode="all")
        deadline = time.monotonic() + 5
        while service.snapshot().state != "running":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        with pytest.raises(Exception, match="Another PiriView"):
            other.fold_records(state)
        assert service.fold_records(state)[0]["state"] == "running"
        service.stop_queue()
        pipeline = service._fold_store.pipeline(0)
        model = engine._training_locations(state.dataset, pipeline)[2]
        checkpoint(model / "checkpoint_final.pth", service._fold_store.ownership(0))
        processes[0].code = 0
        assert wait(service).state == "succeeded"
        assert [r["state"] for r in service.fold_records(state)] == [
            "completed",
            "pending",
        ]
        assert len(calls) == 1
        assert [r["state"] for r in other.fold_records(state)] == [
            "completed",
            "pending",
        ]
    finally:
        service.shutdown()
        other.shutdown()


def test_fold_launch_writes_exact_saved_splits_and_seed_changes_identity(tmp_path):
    state, service, engine, _, _ = fixture(tmp_path)
    try:
        store = service._history(state)
        original = state.configuration
        for i in range(2):
            launch = engine.prepare(
                "train", state.dataset, store.pipeline(i), ownership=store.ownership(i)
            )
            splits = json.loads(
                (
                    launch.workspace.preprocessed
                    / launch.workspace.dataset_folder
                    / "splits_final.json"
                ).read_text()
            )
            assert splits[0]["train"] == splits[1]["val"]
            assert len(splits[i]["train"]) == len(original.fold_plan.folds[i].training)
            assert launch.argv[3] == str(i) and "PiriViewBatch2Epochs3" in launch.argv
        assert state.configuration is original
        state.set_preparation(replace(state.configuration.preparation, seed=43))
        assert service._history(state).identity != store.identity
    finally:
        service.shutdown()


def test_invalid_history_paths_or_missing_checkpoint_refuse_resume(tmp_path):
    state, service, engine, _, _ = fixture(tmp_path)
    try:
        store = service._history(state)
        store.update(0, state="interrupted")
        with pytest.raises(ValueError, match="checkpoint"):
            store.select("selected", (0,), "resume")
        with pytest.raises(ValueError, match="explicit"):
            store.select("all")
        store.records[0]["log_path"] = str(tmp_path / "unrelated.log")
        store.save()
        with pytest.raises(ValueError, match="outside"):
            FoldRunStore(
                store.entry,
                state.experiment_output(),
                engine.training_identity(state.dataset, state.pipeline),
            )
    finally:
        service.shutdown()


def test_delete_original_preserves_clone_dataset_and_shared_preprocessing(tmp_path):
    state, service, _, _, _ = fixture(tmp_path)
    original = state.selected_experiment
    root = state.experiment_output()
    owned = root / "training" / "fold_0" / "checkpoint.pth"
    owned.parent.mkdir(parents=True)
    owned.write_bytes(b"partial")
    shared = Path(read_single_model_pipeline(state.pipeline)[2].preprocessing_directory)
    inventory = sorted(p.relative_to(shared) for p in shared.rglob("*"))
    clone = state.clone_experiment("Independent clone")
    state.select_experiment(original.experiment_id)
    removed = state.delete_experiment()
    cleanup_experiment(state, removed)
    assert state.selected_experiment == clone and not root.exists()
    assert (
        state.dataset.path.is_dir()
        and sorted(p.relative_to(shared) for p in shared.rglob("*")) == inventory
    )
    service.shutdown()


def test_legacy_clone_reference_prevents_preprocessing_deletion(tmp_path):
    state = configured(tmp_path)
    settings = read_single_model_pipeline(state.pipeline)[2]
    state.set_training_settings(replace(settings, preprocessing_directory=""))
    original = state.selected_experiment
    root = state.experiment_output()
    data = root / "nnUNet_preprocessed" / "data.npz"
    data.parent.mkdir(parents=True)
    data.write_bytes(b"shared legacy preprocessing")
    logs = root / "training" / "test.log"
    logs.parent.mkdir()
    logs.write_text("owned log")
    clone = state.clone_experiment("Legacy clone")
    state.select_experiment(original.experiment_id)
    cleanup_experiment(state, state.delete_experiment())
    assert state.selected_experiment == clone and data.is_file() and not logs.exists()


def test_ui_fold_overview_readiness_groups_delete_and_log_selection(
    app,  # noqa: F811
    tmp_path,
    monkeypatch,
):  # noqa: F811
    state, service, _, _, _ = fixture(tmp_path)
    service.start_folds(state, mode="all")
    wait(service)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document.save(state)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    try:
        dialog.dataset_view.document, _, _ = DatasetExperimentsDocument.load(
            state.dataset
        )
        run = dialog.run_view
        assert (
            run.fold_table.rowCount() == 2
            and run.fold_summary.text() == "2 / 2 folds completed"
        )
        assert (
            "#23865e" in run.readiness.text()
            and "✓ Task: Ready" in run.readiness.text()
        )
        assert run.start_button.text() == "Continue training"
        run.fold_table.setCurrentCell(1, 1)
        assert (
            "Fold 1" in run.live_log.toPlainText()
            and "Fold 0" not in run.live_log.toPlainText()
        )
        assert {
            b.title() for b in dialog.preprocessing_view.findChildren(QGroupBox)
        } == {"Task Definition", "Partition Definition", "Preprocessing"}
        assert (
            dialog.preprocessing_view.partition_button.text() == "Partition Definition"
        )
        original = state.selected_experiment_id
        state.clone_experiment("Keep clone")
        state.select_experiment(original)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
        )
        dialog.dataset_view.delete_experiment()
        assert (
            len(state.experiments) == 1
            and state.selected_experiment.name == "Keep clone"
        )
        _, entries, _ = DatasetExperimentsDocument.load(state.dataset)
        assert len(entries) == 1
    finally:
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object containment")
def test_real_fold_process_tree_cancel_on_windows(tmp_path):
    state = configured(tmp_path)
    preprocessed(state)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    processes = []

    def factory(argv, cwd, env, **limits):
        workspace = Path(argv[3]) if len(argv) == 4 else cwd
        marker = workspace / "child.pid"
        script = f"import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(300)']);open({str(marker)!r},'w').write(str(p.pid));time.sleep(300)"
        process = OwnedProcess([sys.executable, "-c", script], cwd, env, **limits)
        processes.append(process)
        return process

    service = TrainingExecutionService(
        engine.runtime_service, engine=engine, process_factory=factory
    )
    try:
        service.start_folds(state, mode="all")
        deadline = time.monotonic() + 20
        while (
            not service.snapshot().log_path
            or not Path(service.snapshot().log_path).with_name("child.pid").is_file()
        ):
            assert service.snapshot().state not in {"failed", "cancelled"}, (
                service.snapshot()
            )
            assert time.monotonic() < deadline, service.snapshot()
            time.sleep(0.01)
        service.cancel()
        assert wait(service).state == "cancelled"
        assert processes[0]._job is None and processes[0]._process is None
        assert service.fold_records(state)[1]["state"] == "pending"
    finally:
        service.shutdown()


def test_owned_trainer_checkpoint_evidence_and_foreign_checkpoint_rejected(tmp_path):
    state, service, engine, _, _ = fixture(tmp_path)
    try:
        store = service._history(state)
        engine.prepare(
            "train", state.dataset, store.pipeline(0), ownership=store.ownership(0)
        )
        folder = engine._training_locations(state.dataset, store.pipeline(0))[2]
        trainer = SimpleNamespace(
            num_epochs=1000,
            output_folder=str(folder),
            current_epoch=2,
            save_checkpoint=checkpoint,
        )
        module = SimpleNamespace(get_trainer_from_args=lambda *a, **kw: trainer)
        module.run_training_entry = lambda: (
            module.get_trainer_from_args().save_checkpoint(
                folder / "checkpoint_final.pth"
            )
        )
        nnunet_entry.run(
            3, ["803", "3d_fullres", "0"], module, ownership=store.ownership(0)
        )
        info = engine.inspect_training(
            state.dataset, store.pipeline(0), store.ownership(0)
        )
        assert info["checkpoint"] and info["completed_artifacts"] and info["epoch"] == 3
        path = Path(info["checkpoint"]["path"])
        evidence = json.loads(path.with_suffix(".piriview.json").read_text())
        evidence["ownership"] = store.ownership(1)
        path.with_suffix(".piriview.json").write_text(json.dumps(evidence))
        assert (
            engine.inspect_training(
                state.dataset, store.pipeline(0), store.ownership(0)
            )["checkpoint"]
            is None
        )
        with pytest.raises(ValueError, match="changed or is missing"):
            engine.prepare(
                "train",
                state.dataset,
                store.pipeline(0),
                ownership=store.ownership(0),
                resume=info["checkpoint"],
            )
    finally:
        service.shutdown()


def test_ui_selected_fold_execution_reaches_saved_request(app, tmp_path):  # noqa: F811
    from PySide6.QtCore import Qt

    state, service, _, calls, _ = fixture(tmp_path)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    try:
        run = dialog.run_view
        run.fold_mode.setCurrentIndex(run.fold_mode.findData("selected"))
        assert not run.start_button.isEnabled()
        run.fold_table.item(1, 0).setCheckState(Qt.CheckState.Checked)
        assert run.start_button.isEnabled()
        run.start_training()
        wait(service)
        run.refresh_from_state()
        assert [c[0] for c in calls] == [1]
        assert [r["state"] for r in service.fold_records(state)] == [
            "pending",
            "completed",
        ]
    finally:
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_delete_active_experiment_stops_tree_before_removing_owned_artifacts(
    app,  # noqa: F811
    tmp_path,
    monkeypatch,
):  # noqa: F811
    from piriview.ui import ai_experiment as ui

    state, service, _, _, processes = fixture(tmp_path, held=True)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document.save(state)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    dialog.dataset_view.document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    root = state.experiment_output()
    try:
        service.start_folds(state, mode="all")
        deadline = time.monotonic() + 5
        while service.snapshot().state != "running":
            assert time.monotonic() < deadline
            time.sleep(0.01)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
        )
        monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail(str(a[-1])))
        monkeypatch.setattr(
            ui,
            "run_batch_task",
            lambda parent, msg, operation, **kwargs: operation(None),
        )
        dialog.dataset_view.delete_experiment()
        assert processes[0].stopped and not service.busy() and not root.exists()
        assert not state.experiments and state.dataset.path.is_dir()
    finally:
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_windows_long_workspace_uses_short_launch_directory_without_moving_outputs(
    tmp_path, monkeypatch
):
    from piriview.ai.training import local_engine as local_module

    deep = tmp_path / ("a" * 80) / ("b" * 80) / ("c" * 80)
    deep.mkdir(parents=True)
    engine = LocalNNUNetEngine(None)
    calls = []
    monkeypatch.setattr(local_module, "os", SimpleNamespace(name="nt"))
    launch = SimpleNamespace(
        interpreter=Path(sys.executable),
        workspace=SimpleNamespace(root=deep),
        environment={},
    )

    def process(argv, cwd, environment, **limits):
        assert len(str(cwd)) <= 240
        calls.append((argv, cwd))
        return "owned process"

    assert engine.start(launch, process) == "owned process"
    assert calls[0][0][3] == str(deep) and calls[0][1] in deep.parents
    assert deep.exists()


def test_explicit_workspace_worker_keeps_child_launch_directory_short(
    tmp_path, monkeypatch
):
    workspace = tmp_path / ("a" * 90) / ("b" * 90) / ("c" * 90)
    workspace.mkdir(parents=True)
    executable = tmp_path / "nnUNetv2_train.exe"
    executable.write_bytes(b"qualified command")
    (workspace / "request.json").write_text(
        json.dumps(
            dict(
                protocol=1,
                operation="train",
                argv=[str(executable), "803", "3d_fullres", "0"],
            )
        )
    )
    directories = []

    class Child:
        def __init__(self, command, **kwargs):
            directories.append(kwargs["cwd"])

        def poll(self):
            return 0

        def wait(self):
            return 0

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker.subprocess, "Popen", Child)
    assert worker.main(workspace) == 0
    assert directories == [tmp_path] and (workspace / "result.json").is_file()
    assert (workspace / "nnunet.log").is_file() and not (
        tmp_path / "result.json"
    ).exists()
