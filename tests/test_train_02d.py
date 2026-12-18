"""TRAIN-02D setup clarity, registered models, explicit settings and execution gates."""

import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox
from test_import_ui import app  # noqa: F401
from test_train_02a import _runtime
from test_train_02c import configured, fields_snapshot, preprocessed
from test_train_dataset_companion import exported

from piriview.ai.contracts.folds import FoldPlan, generate_fold_plan
from piriview.ai.contracts.task import (
    TaskAssignment,
    TaskSignature,
    TaskVariable,
    discover_variables,
)
from piriview.ai.engine import create_engine_registry
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.setup import (
    manual_plan,
    partition_warnings,
    preprocessing_status,
    readiness,
    registered_model,
)
from piriview.ai.training import nnunet_entry, worker
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training.service import TrainingExecutionService
from piriview.ai.training_models import (
    TaskPortCapability,
    TrainingModelCapability,
)
from piriview.ui import ai_experiment as ui
from piriview.ui import ai_experiment_partition as partition_ui


def execution(tmp_path):
    return TrainingExecutionService(_runtime(tmp_path))


def test_central_engine_catalog_filters_real_and_future_signatures(tmp_path):
    state = configured(tmp_path)
    registry = create_engine_registry(_runtime(tmp_path))
    task = state.configuration.task
    models = registry.training_models(task, installed_only=True)
    assert (
        {m.configuration for m in models} == {"3d_fullres", "2d", "3d_lowres"}
        and models[0].model_id == "nnunet_3d_fullres"
        and models[0].default_epochs == 1000
    )
    assert registered_model(registry, state.configuration) == models[0]
    future = TaskSignature(
        (
            task.assignments[0],
            TaskAssignment(
                TaskVariable(
                    "field:diagnosis", "Diagnosis", "case_field", "categorical"
                ),
                "target",
            ),
        )
    )
    assert registry.training_models(future, installed_only=True) == ()
    cap = TrainingModelCapability(
        (
            TaskPortCapability("image"),
            TaskPortCapability("case_field", 1, 2, ("scalar",)),
        ),
        (TaskPortCapability("case_field", 1, 1, ("categorical",)),),
    )
    assert not cap.matches(future)
    augmented = TaskSignature(
        (
            *future.assignments,
            TaskAssignment(
                TaskVariable("field:age", "Age", "case_field", "scalar"), "input"
            ),
        )
    )
    assert cap.matches(augmented)
    assert not create_engine_registry(None).training_models(task, installed_only=True)


def test_manual_plan_roundtrip_group_guard_stratification_warning_and_regeneration():
    data = fields_snapshot(
        ["a", "a", "b", "b", "c", "c", "d", "d"],
        ["X", "X", "X", "X", "Y", "Y", "Y", "Y"],
    )
    plan = generate_fold_plan(
        data, k=2, stratification_field="diagnosis", grouping_field="group"
    )
    membership = {
        c.case_id: i
        for i, f in enumerate(plan.folds)
        for c in data.cases
        if c.case_id in f.validation
    }
    bad = dict(membership)
    bad["c0"] = 1 - bad["c1"]
    with pytest.raises(ValueError, match="Related"):
        manual_plan(data, plan, bad)
    manual = manual_plan(
        data, plan, {c.case_id: 0 if i < 4 else 1 for i, c in enumerate(data.cases)}
    )
    assert manual.manual and FoldPlan.from_dict(manual.to_dict()) == manual
    assert partition_warnings(data, manual)
    assert (
        generate_fold_plan(
            data, k=2, stratification_field="diagnosis", grouping_field="group"
        )
        == plan
    )
    single = generate_fold_plan(data, k=1)
    assigned = {
        c.case_id: "validation" if i < 2 else "train" for i, c in enumerate(data.cases)
    }
    assert len(manual_plan(data, single, assigned).folds) == 1
    with pytest.raises(ValueError):
        manual_plan(data, single, {c.case_id: "test" for c in data.cases})


def test_preprocessing_product_states_epoch_settings_do_not_change_identity(tmp_path):
    state = configured(tmp_path)
    service = execution(tmp_path)
    assert preprocessing_status(service, state.configuration).state == "Required"
    backend, workspace, settings = preprocessed(state)
    original = backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
    assert preprocessing_status(service, state.configuration).state == "Ready"
    state.set_training_settings(
        replace(settings, epochs=7, batch_size=2, model_id="nnunet_3d_fullres")
    )
    assert (
        backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
        == original
    )
    assert preprocessing_status(service, state.configuration).state == "Ready"
    state.set_training_settings(
        replace(read_single_model_pipeline(state.pipeline)[2], preprocessing_revision=1)
    )
    assert preprocessing_status(service, state.configuration).state == "Needs update"
    service.shutdown()


@pytest.mark.parametrize("value", [0, -1, True, "5", 100001])
def test_invalid_epoch_override_fails_closed(tmp_path, value):
    state = configured(tmp_path)
    with pytest.raises(ValueError, match="Epochs"):
        replace(read_single_model_pipeline(state.pipeline)[2], epochs=value)


def test_saved_epochs_reach_owned_worker_and_private_plan_without_cache_mutation(
    tmp_path,
):
    state = configured(tmp_path)
    backend, shared, settings = preprocessed(state)
    source = (
        shared.preprocessed / shared.dataset_folder / "nnUNetPlans.json"
    ).read_bytes()
    state.set_training_settings(
        replace(settings, epochs=3, batch_size=2, model_id="nnunet_3d_fullres")
    )
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    launch = engine.prepare("train", state.dataset, state.pipeline)
    request = json.loads((launch.workspace.root / "request.json").read_text())
    assert request["epochs"] == 3 and "PiriViewBatch2Epochs3" in request["argv"]
    assert (
        shared.preprocessed / shared.dataset_folder / "nnUNetPlans.json"
    ).read_bytes() == source
    seen = []
    trainer = SimpleNamespace(num_epochs=1000)
    factory = lambda *a, **kw: trainer
    module = SimpleNamespace(get_trainer_from_args=factory)

    def entry():
        seen.append((module.get_trainer_from_args().num_epochs, tuple(sys.argv)))

    module.run_training_entry = entry
    old = sys.argv
    nnunet_entry.run(3, request["argv"][1:], module)
    assert seen[0][0] == 3 and seen[0][1][0] == "nnUNetv2_train"
    assert module.get_trainer_from_args is factory and sys.argv is old


def test_epoch_worker_uses_qualified_python_and_owned_entrypoint(tmp_path, monkeypatch):
    executable = tmp_path / "nnUNetv2_train.exe"
    executable.write_bytes(b"test")
    (tmp_path / "request.json").write_text(
        json.dumps(
            {
                "protocol": 1,
                "operation": "train",
                "argv": [str(executable), "803", "3d_fullres", "0"],
                "epochs": 5,
            }
        )
    )
    calls = []

    class Child:
        def __init__(self, argv, **kwargs):
            calls.append(argv)

        def poll(self):
            return 0

        def wait(self):
            return 0

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(worker.subprocess, "Popen", Child)
    assert worker.main() == 0
    assert (
        calls[0][:3] == [sys.executable, "-I", "-u"]
        and Path(calls[0][3]).name == "nnunet_entry.py"
        and calls[0][4] == "5"
    )
    assert "nnunet_entry.py" in (tmp_path / "nnunet.log").read_text()


def test_dataset_inspection_separate_experiments_and_incompatible_model_action(
    app,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(ui, "run_batch_task", lambda parent, msg, op, **kw: op(None))
    _, _, data, _ = exported(tmp_path)
    service = execution(tmp_path)
    dialog = ui.AIExperimentDialog(execution_service=service)
    try:
        dialog.load_dataset(data.path)
        assert [dialog.tabs.tabText(i) for i in range(2)] == ["Dataset", "Experiments"]
        assert (
            not dialog.state.experiments
            and dialog.table.parent() is dialog.dataset_view
        )
        assert dialog.table.rowCount() == len(data.snapshot.cases)
        assert dialog.dataset_view.begin_button.text() == "New experiment"
        assert dialog.experiments_view.table.parent() is dialog.experiments_view
        assert not dialog.run_view.start_button.isEnabled()
        called = []
        dialog.training_setup_view.open_engines = lambda: called.append(True)
        dialog.training_setup_view.engines_action.click()
        assert called
        dialog.dataset_view.begin_experiment("Incompatible draft")
        task = TaskSignature(
            tuple(
                TaskAssignment(
                    v,
                    "target"
                    if v.kind == "image"
                    else "input"
                    if v.kind == "segmentation"
                    else "ignore",
                )
                for v in discover_variables(dialog.dataset.snapshot)
            )
        )
        dialog.state.configure_task(
            task, generate_fold_plan(dialog.dataset.snapshot, k=1)
        )
        dialog.refresh_from_state()
        assert dialog.training_setup_view.model.count() == 0
        assert (
            dialog.training_setup_view.empty.text()
            == "No compatible installed training model."
        )
        assert not dialog.training_setup_view.engines_action.isHidden()
        assert not dialog.run_view.start_button.isEnabled()
    finally:
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_partition_human_assignments_manual_save_reopen_and_regenerate(
    app,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    state = configured(tmp_path)
    service = execution(tmp_path)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document = document.save(state)
    monkeypatch.setattr(
        partition_ui, "run_batch_task", lambda parent, msg, op, **kw: op(None)
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail(str(a[-1])))
    dialog = ui.AIExperimentDialog(state=state, execution_service=service)
    editor = partition_ui.PartitionDialog(dialog.preprocessing_view)
    try:
        assert (
            editor.table.columnCount() == 2
            and editor.tabs.count() == 2
            and editor.table.item(0, 0).text()
            == state.dataset.snapshot.metadata["cases"][0]["case_name"]
        )
        original = state.configuration.fold_plan
        for row, (case, combo) in enumerate(editor.rows):
            assert editor.table.cellWidget(row, 1).currentText() == (
                "Validation" if case in original.folds[0].validation else "Training"
            )
        editor.edit.setChecked(True)
        for case, combo in editor.rows:
            dict(editor.fold_rows[1])[case].setCurrentIndex(
                1
            ) if combo.currentData() == "validation" else combo.setCurrentIndex(1)
        unchanged = state.configuration
        dialog.training_setup_view.epoch_override.setValue(5)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Cancel
        )
        editor.save_partition()
        assert state.configuration is unchanged and dialog.training_setup_view.dirty
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard
        )
        editor.save_partition()
        assert read_single_model_pipeline(state.pipeline)[2].epochs is None
        assert state.configuration.fold_plan.manual
        assert state.configuration.fold_plan.folds[0] == original.folds[1]
        assert "Ready" in dialog.preprocessing_view.partition_status.text()
        doc, _, _ = DatasetExperimentsDocument.load(state.dataset)
        doc.save(state)
        _, entries, selected = DatasetExperimentsDocument.load(state.dataset)
        assert entries[0].configuration.fold_plan == state.configuration.fold_plan
        editor.regenerate()
        assert state.configuration.fold_plan == original
    finally:
        editor.deleteLater()
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_explicit_settings_gate_clone_and_reopen_saved_authority(
    app,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail(str(a[-1])))
    state = configured(tmp_path)
    preprocessed(state)
    state.record_verification(state.dataset, succeeded=True)
    service = execution(tmp_path)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document = document.save(state)
    dialog = ui.AIExperimentDialog(state=state, execution_service=service)
    try:
        dialog.dataset_view.document = document
        dialog.dataset_view._saved_collection = (
            state.experiments,
            state.selected_experiment_id,
        )
        setup = dialog.training_setup_view
        run = dialog.run_view
        assert (
            setup.epochs.text() == "1000 · Model default"
            and setup.workspace.text() == "Baseline"
        )
        assert setup.output.parent() is not setup.settings
        assert (
            run.start_button.isEnabled()
            and "Preprocessing: Ready" in run.readiness.text()
        )
        original = state.configuration
        setup.epoch_override.setValue(7)
        setup.batch_size.setValue(2)
        setup.device.setCurrentIndex(setup.device.findData("cpu"))
        assert (
            setup.dirty
            and state.configuration is original
            and not run.start_button.isEnabled()
        )
        assert "Training settings: Unsaved" in run.readiness.text()
        for tab in (4, 0, 5, 3):
            dialog.tabs.setCurrentIndex(tab)
        assert setup.epoch_override.value() == 7 and state.configuration is original
        assert setup.save_settings()
        settings = read_single_model_pipeline(state.pipeline)[2]
        assert (
            settings.epochs == 7
            and settings.batch_size == 2
            and settings.device == "cpu"
        )
        assert setup.epochs.text() == "7 · Manual" and run.start_button.isEnabled()
        _, entries, selected = DatasetExperimentsDocument.load(state.dataset)
        assert selected == state.selected_experiment_id
        assert (
            read_single_model_pipeline(entries[0].configuration.pipeline)[2] == settings
        )
        clone = state.clone_experiment("Copy")
        dialog.refresh_from_state()
        assert read_single_model_pipeline(clone.configuration.pipeline)[2].epochs == 7
        assert setup.workspace.text() == "Copy"
        saved = state.configuration
        setup.epoch_override.setValue(9)
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Cancel
        )
        assert not setup.confirm_discard() and state.configuration is saved
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard
        )
        assert (
            setup.confirm_discard()
            and setup.epoch_override.value() == 7
            and state.configuration is saved
        )
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[-1]))
        monkeypatch.setattr(
            QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Save
        )
        monkeypatch.setattr(
            DatasetExperimentsDocument,
            "save",
            lambda *a: (_ for _ in ()).throw(OSError("disk unavailable")),
        )
        setup.epoch_override.setValue(9)
        assert not dialog._confirm_close()
        assert dialog.dataset_view.save_error == "disk unavailable" and warnings
        assert not run.start_button.isEnabled()
    finally:
        dialog.deleteLater()
        service.shutdown()
        app.processEvents()


def test_run_gate_missing_prerequisites_and_service_receives_saved_request(tmp_path):
    state = configured(tmp_path)
    service = execution(tmp_path)
    state.record_verification(state.dataset, succeeded=True)
    checks, ready = readiness(state, service)
    assert not ready and checks["Preprocessing"] == "Required"
    preprocessed(state)
    assert readiness(state, service)[1]
    assert not readiness(state, service, unsaved=True)[1]
    assert not readiness(state, service, disk_saved=False)[1]
    state.set_training_settings(
        replace(read_single_model_pipeline(state.pipeline)[2], device="cuda:3")
    )
    checks, ready = readiness(state, service)
    assert not ready and "device qualification" in checks["AI engine"]
    state.restore_experiments(state.dataset, (), None)
    checks, ready = readiness(state, service)
    assert (
        not ready
        and checks["Experiment"] == "Not selected"
        and checks["Model"] == "Not selected"
    )
    service.shutdown()
