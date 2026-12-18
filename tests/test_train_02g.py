"""Flexible persisted partition strategies and live, durable per-fold output."""

import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox
from test_import_ui import app  # noqa: F401
from test_train_02c import configured, fields_snapshot, preprocessed
from test_train_02d import execution
from test_train_02e import checkpoint, fixture, wait

from piriview.ai.contracts.folds import (
    Fold,
    FoldPlan,
    PartitionStrategy,
    generate_fold_plan,
    validate_plan,
)
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.setup import manual_plan
from piriview.ai.experiments.state import ExperimentConfiguration, ExperimentState
from piriview.ai.training import nnunet_entry
from piriview.ai.training.folds import FoldRunStore, configuration_identity
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.log import runtime_failure_message
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService
from piriview.ui.ai_experiment import AIExperimentDialog
from piriview.ui import ai_experiment_partition as partition_ui


def until(condition, timeout=6):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def data(count=6):
    return fields_snapshot([f"p{i}" for i in range(count)], ["A"] * count)


def custom(snapshot):
    cases = tuple(c.case_id for c in snapshot.cases)
    return FoldPlan(
        (
            Fold(cases[1:], cases[:1]),
            Fold(cases[1:], cases[:1]),
        ),
        strategy=PartitionStrategy.CUSTOM,
        manual=True,
    )


def test_standard_rotation_single_and_custom_integrity():
    snapshot = data()
    standard = generate_fold_plan(snapshot, k=3)
    assert standard.strategy is PartitionStrategy.KFOLD and len(standard.folds) == 3
    assert sorted(c for f in standard.folds for c in f.validation) == sorted(
        c.case_id for c in snapshot.cases
    )
    single = generate_fold_plan(snapshot, strategy=PartitionStrategy.SINGLE_SPLIT)
    assert single.strategy is PartitionStrategy.SINGLE_SPLIT and len(single.folds) == 1
    plan = custom(snapshot)
    assert validate_plan(snapshot, plan) == plan
    assert not any("c5" in f.validation for f in plan.folds)
    with pytest.raises(ValueError, match="exactly once"):
        replace(plan, strategy=PartitionStrategy.KFOLD)
    with pytest.raises(ValueError, match="one partition"):
        replace(plan, strategy=PartitionStrategy.SINGLE_SPLIT)
    with pytest.raises(ValueError, match="outside"):
        validate_plan(snapshot, replace(plan, folds=(Fold(("unknown",), ("c0",)),)))
    with pytest.raises(ValueError, match="every Dataset"):
        validate_plan(snapshot, replace(plan, folds=(Fold(("c1",), ("c0",)),)))
    with pytest.raises(ValueError, match="unique"):
        Fold(("c1", "c1"), ("c0",))
    with pytest.raises(ValueError, match="overlap"):
        Fold(("c0",), ("c0",))


@pytest.mark.parametrize("strategy", list(PartitionStrategy))
def test_reproducible_generation_and_group_protection(strategy):
    snapshot = fields_snapshot(["a", "a", "b", "b", "c", "c", "d", "d"], ["A"] * 8)
    k = 1 if strategy is PartitionStrategy.SINGLE_SPLIT else 3
    plan = generate_fold_plan(snapshot, k=k, strategy=strategy, grouping_field="group")
    assert plan == generate_fold_plan(
        snapshot, k=k, strategy=strategy, grouping_field="group"
    )
    assert FoldPlan.from_dict(plan.to_dict()).strategy is strategy
    assert len(plan.folds) == k
    assignments = tuple(
        {
            c.case_id: "validation" if c.case_id in f.validation else "train"
            for c in snapshot.cases
        }
        for f in plan.folds
    )
    bad = [dict(a) for a in assignments]
    bad[0]["c0"] = "validation" if bad[0]["c1"] == "train" else "train"
    # Validate leakage in a Custom plan too (without the CV rotation guard).
    with pytest.raises(ValueError, match="Related"):
        manual_plan(snapshot, replace(plan, strategy=PartitionStrategy.CUSTOM), bad)


def test_explicit_strategy_codec_migrates_only_old_strict_schema():
    for k in (1, 3):
        plan = generate_fold_plan(data(), k=k)
        legacy = plan.identity_dict()
        assert legacy["schema_version"] == 1 and "strategy" not in legacy
        restored = FoldPlan.from_dict(legacy)
        assert restored == plan and restored.identity_dict() == legacy
        new = restored.to_dict()
        assert new["schema_version"] == 2 and new["strategy"] == plan.strategy.value
        new.pop("strategy")
        with pytest.raises(ValueError):
            FoldPlan.from_dict(new)
    value = custom(data()).to_dict()
    value["strategy"] = "future_unrecognized_strategy"
    with pytest.raises(ValueError):
        FoldPlan.from_dict(value)


@pytest.mark.parametrize("strategy", list(PartitionStrategy))
def test_save_reopen_clone_and_exact_nnunet_handoff(tmp_path, strategy):
    state = configured(tmp_path)
    plan = (
        custom(state.dataset.snapshot)
        if strategy is PartitionStrategy.CUSTOM
        else generate_fold_plan(
            state.dataset.snapshot,
            k=1 if strategy is PartitionStrategy.SINGLE_SPLIT else 2,
            strategy=strategy,
        )
    )
    state.configure_task(state.configuration.task, plan)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document.save(state)
    _, entries, selected = DatasetExperimentsDocument.load(state.dataset)
    reopened = ExperimentState()
    reopened.restore_experiments(state.dataset, entries, selected)
    assert reopened.configuration.fold_plan == plan
    clone = reopened.clone_experiment("Exact copy")
    assert clone.configuration.fold_plan == plan
    assert clone.experiment_id != entries[0].experiment_id
    _, workspace, _ = preprocessed(state)
    engine = LocalNNUNetEngine(execution(tmp_path).runtime_service)
    store = FoldRunStore(
        state.selected_experiment,
        state.experiment_output(),
        engine.training_identity(state.dataset, state.pipeline),
    )
    assert len(store.records) == len(plan.folds)
    for index, fold in enumerate(plan.folds):
        pipeline = store.pipeline(index)
        binding, _, settings = read_single_model_pipeline(pipeline)
        engine.backend.write_split(workspace, settings, binding)
        emitted = json.loads(
            (
                workspace.preprocessed / workspace.dataset_folder / "splits_final.json"
            ).read_text()
        )
        names = {c.case_id: f"pv_{i:04d}" for i, c in enumerate(binding.cases, 1)}
        assert emitted == [
            {
                "train": [names[c] for c in f.training],
                "val": [names[c] for c in f.validation],
            }
            for f in plan.folds
        ]
        assert {c.case_id for c in binding.cases if c.partition == "validation"} == set(
            fold.validation
        )


def test_migrated_configuration_retains_checkpoint_history_identity(tmp_path):
    state = configured(tmp_path)
    engine = LocalNNUNetEngine(execution(tmp_path).runtime_service)
    previous = configuration_identity(
        state.selected_experiment,
        engine.training_identity(state.dataset, state.pipeline),
    )
    payload = state.configuration.to_dict()

    def legacy(value):
        if isinstance(value, dict):
            if "strategy" in value and "folds" in value:
                value.pop("strategy")
                value["schema_version"] = 1
            for v in value.values():
                legacy(v)
        elif isinstance(value, list):
            for v in value:
                legacy(v)

    legacy(payload)
    config = ExperimentConfiguration.from_dict(payload, dataset=state.dataset)
    entry = replace(state.selected_experiment, configuration=config)
    assert (
        configuration_identity(
            entry, engine.training_identity(state.dataset, config.pipeline)
        )
        == previous
    )
    state.configure_task(
        state.configuration.task,
        replace(config.fold_plan, strategy=PartitionStrategy.CUSTOM),
    )
    assert (
        configuration_identity(
            state.selected_experiment,
            engine.training_identity(state.dataset, state.pipeline),
        )
        != previous
    )


def partition_dialog(tmp_path, monkeypatch):
    state = configured(tmp_path)
    service = execution(tmp_path)
    monkeypatch.setattr(
        partition_ui, "run_batch_task", lambda parent, message, op, **kw: op(None)
    )
    dialog = AIExperimentDialog(state=state, execution_service=service)
    editor = partition_ui.PartitionDialog(dialog.preprocessing_view)
    return state, service, dialog, editor


def test_partition_ui_single_custom_independent_tabs_save_reopen(
    app, tmp_path, monkeypatch  # noqa: F811
):  # noqa: F811
    state, service, dialog, editor = partition_dialog(tmp_path, monkeypatch)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail(str(a[-1])))
    try:
        editor.method.setCurrentIndex(editor.method.findData("single_split"))
        editor.regenerate()
        assert state.configuration.fold_plan.strategy is PartitionStrategy.SINGLE_SPLIT
        assert (
            editor.tabs.count() == 1
            and editor.tabs.tabText(0) == "Training / Validation"
        )
        editor.method.setCurrentIndex(editor.method.findData("custom"))
        # Explicit generation replaces the displayed draft only after confirmation.
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
        )
        editor.k.setValue(2)
        editor.regenerate()
        editor.edit.setChecked(True)
        cases = [c for c, _ in editor.rows]
        for rows in editor.fold_rows:
            for c, combo in rows:
                combo.setCurrentIndex(1 if c == cases[0] else 0)
        assert dict(editor.fold_rows[0])[cases[0]].currentData() == "validation"
        assert dict(editor.fold_rows[1])[cases[0]].currentData() == "validation"
        editor.save_partition()
        plan = state.configuration.fold_plan
        assert plan.strategy is PartitionStrategy.CUSTOM and plan.manual
        assert plan.folds[0] == plan.folds[1]
        doc, _, _ = DatasetExperimentsDocument.load(state.dataset)
        doc.save(state)
        _, entries, _ = DatasetExperimentsDocument.load(state.dataset)
        assert entries[0].configuration.fold_plan == plan
        clone = state.clone_experiment("Custom clone")
        assert clone.configuration.fold_plan == plan
        assert editor.tabs.tabText(1) == "Partition 1"
    finally:
        editor.deleteLater()
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_nonstandard_kfold_edit_offers_custom_without_losing_edits(
    app, tmp_path, monkeypatch  # noqa: F811
):  # noqa: F811
    state, service, dialog, editor = partition_dialog(tmp_path, monkeypatch)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail(str(a[-1])))
    try:
        editor.edit.setChecked(True)
        # Duplicate a valid split without cross-tab coordination: valid Custom,
        # invalid strict K-fold, and no empty Training/Validation partitions.
        from PySide6.QtCore import QSignalBlocker

        for c, combo in editor.fold_rows[1]:
            with QSignalBlocker(combo):
                combo.setCurrentIndex(dict(editor.rows)[c].currentIndex())
        original = state.configuration
        questions = []
        monkeypatch.setattr(
            QMessageBox,
            "question",
            lambda *a: questions.append(a[2]) or QMessageBox.StandardButton.No,
        )
        editor.save_partition()
        assert state.configuration is original and questions
        before = tuple(
            tuple(combo.currentData() for _, combo in rows) for rows in editor.fold_rows
        )
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes
        )
        editor.save_partition()
        assert state.configuration.fold_plan.strategy is PartitionStrategy.CUSTOM
        assert (
            state.configuration.fold_plan.folds[0]
            == state.configuration.fold_plan.folds[1]
        )
        assert before == tuple(
            tuple(combo.currentData() for _, combo in rows) for rows in editor.fold_rows
        )
    finally:
        editor.deleteLater()
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_live_fold_log_persists_while_paused_other_selected_and_cancelled(
    app, tmp_path  # noqa: F811
):  # noqa: F811
    state, service, engine, _, processes = fixture(tmp_path, held=True)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    original = state.configuration.to_dict()
    try:
        service.start_folds(state, mode="selected", selected=(1,))
        until(lambda: service.snapshot().state == "running")
        view = dialog.run_view
        view.refresh_from_state()
        records = service.fold_records(state)
        path = Path(records[1]["log_path"])
        assert (
            view.fold_table.currentRow() == 1
            and "Epoch 2" in view.live_log.toPlainText()
        )
        assert processes[0].code is None
        view.fold_table.setCurrentCell(0, 1)
        assert not view.follow_fold.isChecked()
        with path.open("a", encoding="utf-8") as stream:
            stream.write("stdout while viewing another fold\nEpoch 17\n")
        until(lambda: service.fold_records(state)[1]["epoch"] == 17)
        disk = FoldRunStore(
            state.selected_experiment,
            state.experiment_output(),
            engine.training_identity(state.dataset, state.pipeline),
        )
        assert disk.records[1]["epoch"] == 17
        assert path.read_text().count("stdout while viewing another fold") == 1
        view.fold_table.setCurrentCell(1, 1)
        assert "stdout while viewing another fold" in view.live_log.toPlainText()
        view.pause_log.setChecked(True)
        frozen = view.live_log.toPlainText()
        with path.open("a", encoding="utf-8") as stream:
            stream.write("stderr root error during pause\nMemoryError: test\n")
        view.refresh_from_state()
        assert view.live_log.toPlainText() == frozen and processes[0].code is None
        assert "MemoryError" in path.read_text()
        view.pause_log.setChecked(False)
        assert "MemoryError" in view.live_log.toPlainText()
        service.cancel()
        view.refresh_from_state()
        assert "Cancellation requested" in view.live_log.toPlainText()
        assert wait(service).state == "cancelled"
        view.refresh_from_state()
        assert "Training process terminated" in view.live_log.toPlainText()
        assert path.read_text().count("stdout while viewing another fold") == 1
        assert state.configuration.to_dict() == original
        reopened = TrainingExecutionService(engine.runtime_service, engine=engine)
        try:
            assert reopened.fold_records(state)[1]["log_path"] == str(path)
            assert (
                "MemoryError"
                in Path(reopened.fold_records(state)[1]["log_path"]).read_text()
            )
        finally:
            reopened.shutdown()
    finally:
        service.shutdown()
        dialog.deleteLater()
        app.processEvents()


def test_completion_does_not_duplicate_streamed_content(tmp_path):
    state, service, engine, _, processes = fixture(tmp_path, held=True)
    try:
        service.start_folds(state, mode="selected", selected=(0,))
        until(lambda: service.snapshot().state == "running")
        path = Path(service.fold_records(state)[0]["log_path"])
        with path.open("a") as stream:
            stream.write("unique output before exit\n")
        until(
            lambda: (
                engine.read_output(
                    SimpleNamespace(workspace=SimpleNamespace(log_path=path))
                )[0].count("unique output before exit")
                == 1
            )
        )
        model = engine._training_locations(
            state.dataset, service._fold_store.pipeline(0)
        )[2]
        checkpoint(model / "checkpoint_final.pth", service._fold_store.ownership(0))
        processes[0].code = 0
        assert wait(service).state == "succeeded"
        assert path.read_text().count("unique output before exit") == 1
    finally:
        service.shutdown()


def test_interrupted_reopen_retains_partial_log(tmp_path):
    state, service, engine, _, _ = fixture(tmp_path)
    store = service._history(state)
    path = store.fold_root(0) / "partial.log"
    path.parent.mkdir(parents=True)
    path.write_text("Epoch 0\nlast live line before interruption\n")
    store.update(0, state="running", log_path=str(path), epoch=0)
    reopened = TrainingExecutionService(engine.runtime_service, engine=engine)
    try:
        record = reopened.fold_records(state)[0]
        assert record["state"] == "interrupted" and record["log_path"] == str(path)
        assert "last live line" in Path(record["log_path"]).read_text()
    finally:
        reopened.shutdown()
        service.shutdown()


def test_actual_spawn_stdout_stderr_visible_before_child_exit(tmp_path):
    # Use a real Python spawn worker with inherited -I: no nnU-Net/GPU dependency.
    source = tmp_path / "spawn_log.py"
    release = tmp_path / "release"
    source.write_text(f"""import multiprocessing, runpy, sys, time
from pathlib import Path
runpy.run_path({str(Path(nnunet_entry.__file__).resolve())!r}, run_name="stream_setup")
def worker():
    print("spawn stdout before exit · µ")
    sys.stderr.write("ImportError: The paging file is too small for this operation to complete.\\n")
    while not Path({str(release)!r}).exists():
        time.sleep(.02)
if __name__ == "__main__":
    child = multiprocessing.get_context("spawn").Process(target=worker)
    child.start()
    child.join()
""", encoding="utf-8")
    path = tmp_path / "live.log"
    with path.open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-I", "-u", str(source)],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            until(lambda: "paging file is too small" in path.read_text(encoding="utf-8"))
            assert process.poll() is None
            assert "spawn stdout before exit · µ" in path.read_text(encoding="utf-8")
        finally:
            release.touch()
            process.wait(timeout=8)
    assert process.returncode == 0


@pytest.mark.parametrize(
    "error, expected",
    [
        (
            "ImportError: The paging file is too small for this operation to complete.\nRuntimeError: One or more background workers are no longer alive",
            "Windows memory/page-file",
        ),
        ("OSError: [WinError 1455] test", "Windows memory/page-file"),
        ("torch.OutOfMemoryError: CUDA out of memory", "CUDA out of memory"),
        ("MemoryError: allocation", "System memory"),
        (
            "ModuleNotFoundError: No module named 'required_module'",
            "AI runtime dependency",
        ),
        (
            "RuntimeError: One or more background workers are no longer alive",
            "An AI background worker",
        ),
    ],
)
def test_root_error_classification_precedes_secondary_worker_death(
    tmp_path, error, expected
):
    path = tmp_path / "nnunet.log"
    path.write_text(
        "=== train ===\n" + error + "\nOSError: [WinError 6] The handle is invalid\n"
    )
    assert runtime_failure_message(path, "train").startswith(expected)
    with path.open("a") as stream:
        stream.write("=== train ===\nRuntimeError: unrelated failure\n")
    assert runtime_failure_message(path, "train").startswith("nnU-Net failed")


def test_engine_utf8_cursor_and_epoch_parser_are_bounded(tmp_path):
    path = tmp_path / "nnunet.log"
    launch = SimpleNamespace(workspace=SimpleNamespace(log_path=path))
    path.write_bytes(b"start \xe2\x82")
    text, cursor = LocalNNUNetEngine.read_output(launch)
    assert text == "start " and cursor == 6
    with path.open("ab") as stream:
        stream.write(b"\xac\n2026-10-07 23:50:32.0: Epoch 7\n")
    assert LocalNNUNetEngine.read_output(launch, cursor)[0].startswith("€")
    assert LocalNNUNetEngine.training_progress(launch) == 7
    path.write_text("Not an Epoch 900\nerror quoting Epoch 800\n")
    assert LocalNNUNetEngine.training_progress(launch) is None
    path.write_text("Epoch 7")
    assert LocalNNUNetEngine.training_progress(launch) is None


@pytest.mark.parametrize("strategy", list(PartitionStrategy))
def test_each_strategy_executes_saved_runs_through_local_engine(tmp_path, strategy):
    state, service, _, calls, _ = fixture(tmp_path)
    plan = (
        custom(state.dataset.snapshot)
        if strategy is PartitionStrategy.CUSTOM
        else generate_fold_plan(
            state.dataset.snapshot,
            k=1 if strategy is PartitionStrategy.SINGLE_SPLIT else 2,
            strategy=strategy,
        )
    )
    state.configure_task(state.configuration.task, plan)
    before = state.configuration.to_dict()
    try:
        service.start_folds(state, mode="all")
        assert wait(service).state == "succeeded"
        assert [c[0] for c in calls] == list(range(len(plan.folds)))
        assert all(r["state"] == "completed" for r in service.fold_records(state))
        assert state.configuration.to_dict() == before
    finally:
        service.shutdown()


def test_run_dialog_timer_shows_output_before_completion(app, tmp_path):  # noqa: F811
    state, service, _, _, processes = fixture(tmp_path, held=True)
    dialog = AIExperimentDialog(state=state, execution_service=service)
    dialog.tabs.setCurrentWidget(dialog.run_view)
    try:
        service.start_folds(state, mode="selected", selected=(0,))

        def visible():
            app.processEvents()
            return "Epoch 2" in dialog.run_view.live_log.toPlainText()

        until(visible)
        path = Path(service.fold_records(state)[0]["log_path"])
        with path.open("a") as stream:
            stream.write("additional output on application timer\n")

        def appended():
            app.processEvents()
            return (
                "additional output on application timer"
                in dialog.run_view.live_log.toPlainText()
            )

        until(appended)
        assert processes[0].code is None and service.snapshot().state == "running"
    finally:
        service.shutdown()
        dialog.deleteLater()
        app.processEvents()
