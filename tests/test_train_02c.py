"""TRAIN-02C discovery, lifecycle, task/fold persistence and shared preprocessing."""

from dataclasses import replace
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox
from test_import_ui import app as experiment_app_fixture  # noqa: F401
from test_train_dataset_companion import exported, inventory
from test_train_02a import _runtime

from piriview.ai.contracts.task import (
    TaskAssignment,
    TaskSignature,
    TaskVariable,
    discover_variables,
)
from piriview.ai.contracts.folds import (
    Fold,
    FoldPlan,
    generate_fold_plan,
    validate_plan,
)
from piriview.ai.experiments.state import ExperimentState, ExperimentConfiguration
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.document import ExperimentDocument, companion_path
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training.nnunet import NNUNetBackendAdapter
from piriview.ai.training.local_engine import LocalNNUNetEngine
from piriview.ai.training.service import TrainingExecutionService
from piriview.ui import ai_experiment as ui
from piriview.ui import ai_experiment_preparation as editor_ui


def configured(tmp_path, **kwargs):
    _, _, data, _ = exported(tmp_path, **kwargs)
    state = ExperimentState()
    state.restore_experiments(data, (), None)
    state.begin_experiment("Baseline")
    task = TaskSignature(
        tuple(
            TaskAssignment(
                v,
                "input"
                if v.kind == "image"
                else "target"
                if v.kind == "segmentation"
                else "ignore",
            )
            for v in discover_variables(data.snapshot)
        )
    )
    state.configure_task(task, generate_fold_plan(data.snapshot, k=2))
    return state


def preprocessed(state, version="2.8.1"):
    backend = NNUNetBackendAdapter()
    workspace = backend.materialize(
        state.dataset, state.pipeline, backend_version=version
    )
    settings = read_single_model_pipeline(state.pipeline)[2]
    root = workspace.preprocessed / workspace.dataset_folder
    root.mkdir()
    (root / "dataset.json").write_text("{}")
    (root / "nnUNetPlans.json").write_text(
        json.dumps(
            {
                "configurations": {
                    "3d_fullres": {
                        "batch_size": 2,
                        "spacing": [1., 1., 1.],
                        "patch_size": [8, 8, 8],
                        "data_identifier": "nnUNetPlans_3d_fullres",
                    }
                }
            }
        )
    )
    images = root / "nnUNetPlans_3d_fullres"
    images.mkdir()
    for c in (*workspace.train_cases, *workspace.validation_cases):
        (images / (c + ".npz")).write_bytes(("image-data-" + c).encode())
    backend.mark_preprocessed(workspace, settings)
    return backend, workspace, settings


def fields_snapshot(groups, strata):
    cases = tuple(
        SimpleNamespace(case_id=f"c{i}", patient_group_id=g)
        for i, g in enumerate(groups)
    )
    details = tuple(
        {
            "case_name": f"Case {i}",
            "case_fields": [
                {
                    "field_id": "group",
                    "name": "Patient",
                    "kind": "category",
                    "value": g,
                },
                {
                    "field_id": "diagnosis",
                    "name": "Diagnosis",
                    "kind": "category",
                    "value": s,
                },
                {"field_id": "age", "name": "Age", "kind": "scalar", "value": 40 + i},
            ],
            "inputs": [],
            "segmentations": [],
        }
        for i, (g, s) in enumerate(zip(groups, strata))
    )
    return SimpleNamespace(cases=cases, metadata={"cases": details})


def test_open_empty_legacy_or_absent_companion_creates_no_instance(tmp_path):
    _, _, data, _ = exported(tmp_path)
    document, entries, selected = DatasetExperimentsDocument.load(data)
    assert entries == () and selected is None
    before = inventory(data.path)
    companion_path(data.path).unlink()
    document, entries, selected = DatasetExperimentsDocument.load(data)
    assert entries == () and selected is None and document.file_sha256 is None
    assert inventory(data.path) == before
    assert not companion_path(data.path).exists()


def test_begin_multiple_instances_clone_exact_configuration_and_fresh_output(tmp_path):
    state = configured(tmp_path)
    first = state.selected_experiment
    data_before = inventory(state.dataset.path)
    state.set_training_settings(
        replace(
            read_single_model_pipeline(state.pipeline)[2],
            batch_size=2,
            device="cpu",
            fold=1,
        )
    )
    state.set_preparation(
        replace(
            state.configuration.preparation,
            recipe=replace(
                state.configuration.preparation.recipe, augmentation="training_mirror"
            ),
        )
    )
    original = state.configuration
    clone = state.clone_experiment("Baseline copy")
    assert (
        clone.experiment_id != first.experiment_id
        and clone.cloned_from == first.experiment_id
    )
    assert clone.configuration.task == original.task
    assert clone.configuration.fold_plan == original.fold_plan
    assert clone.configuration.preparation.cases == original.preparation.cases
    settings = read_single_model_pipeline(state.pipeline)[2]
    assert settings.batch_size == 2 and settings.device == "cpu" and settings.fold == 1
    assert clone.configuration.preparation.recipe.augmentation == "training_mirror"
    assert settings.output_directory != original.preparation.output_directory
    assert not Path(settings.output_directory).exists()
    assert inventory(state.dataset.path) == data_before
    state.set_training_settings(replace(settings, batch_size=3))
    state.select_experiment(first.experiment_id)
    assert state.configuration == original
    new = state.begin_experiment("Another")
    assert new.configuration.preparation is None and new.configuration.pipeline is None
    assert new.configuration.task is None and new.configuration.fold_plan is None
    assert len(state.experiments) == 3
    for e in state.experiments:
        assert (
            not {"logs", "checkpoints", "running", "results", "models"}
            & e.to_dict().keys()
        )


def test_collection_atomic_roundtrip_all_configs_selected_id_and_external_edit_guard(
    tmp_path,
):
    state = configured(tmp_path)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    state.clone_experiment("Copy")
    document = document.save(state)
    reopened, entries, selected = DatasetExperimentsDocument.load(state.dataset)
    restored = ExperimentState()
    restored.restore_experiments(state.dataset, entries, selected)
    assert (
        restored.experiments == state.experiments
        and selected == state.selected_experiment_id
    )
    assert reopened.file_sha256 == document.file_sha256
    raw = json.loads(document.path.read_text())
    assert raw["schema_version"] == 2 and all(
        "dataset" not in e["configuration"] for e in raw["experiments"]
    )
    document.path.write_text("{}")
    with pytest.raises(ValueError, match="outside this session"):
        document.save(state)


def test_existing_configured_02b_record_is_preserved_and_legacy_clone_reuses_without_copy(
    tmp_path,
):
    _, _, data, options = exported(tmp_path)
    state = ExperimentState()
    state.set_dataset(data)
    state.configure_preparation(options)
    doc, _ = ExperimentDocument.load(data)
    doc.save(state.configuration)
    _, entries, selected = DatasetExperimentsDocument.load(data)
    assert len(entries) == 1 and entries[0].configuration == state.configuration
    state.restore_experiments(data, entries, selected)
    original = state.configuration
    clone = state.clone_experiment("Legacy copy")
    assert (
        read_single_model_pipeline(clone.configuration.pipeline)[2].preprocessing_source
        == original.preparation.output_directory
    )
    assert not Path(clone.configuration.preparation.output_directory).exists()
    # A clone of accepted TRAIN-02A/B output still launches without new cache schema.
    from test_train_02a_controls import plans_output

    backend = NNUNetBackendAdapter()
    original_workspace = backend.materialize(data, original.pipeline)
    original_settings = read_single_model_pipeline(original.pipeline)[2]
    plans_output(original_workspace)
    backend.mark_preprocessed(original_workspace, original_settings)
    before = inventory(original_workspace.root)
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    assert engine.preprocessing_status(data, state.pipeline)[0]
    assert engine.planned_batch_size(state.pipeline) == 2
    launch = engine.prepare("train", data, state.pipeline)
    assert launch.workspace.root != original_workspace.root
    assert launch.workspace.raw == original_workspace.raw
    assert inventory(original_workspace.root) == before
    assert launch.argv[-1] == "cuda" or launch.argv[-1] == "cpu"


def test_discovery_meaningful_labels_and_typed_fields_and_backend_neutral_signatures(
    tmp_path,
):
    state = configured(tmp_path, multiclass=True)
    variables = discover_variables(state.dataset.snapshot)
    assert {v.name for v in variables if v.kind == "segmentation"} == {
        "Lesion",
        "Organ",
    }
    assert [v.name for v in variables if v.kind == "image"] == ["image"]
    assert len(state.configuration.task.selected("target")) == 2
    fields = discover_variables(fields_snapshot(["p", "q"], ["A", "B"]))
    assert {v.name: v.value_type for v in fields} == {
        "Age": "scalar",
        "Diagnosis": "categorical",
        "Patient": "categorical",
    }
    outputs = (
        TaskVariable("image:reconstructed", "Reconstructed image", "image"),
        TaskVariable("field:boolean", "Boolean", "case_field", "boolean"),
    )
    task = TaskSignature(
        (TaskAssignment(outputs[0], "target"), TaskAssignment(outputs[1], "input"))
    )
    assert TaskSignature.from_dict(task.to_dict()) == task
    assert "nnunet" not in json.dumps(task.to_dict()).lower()


@pytest.mark.parametrize(
    "role", ["input", "target", "stratify", "group", "report", "ignore"]
)
def test_future_case_field_roles_persist_without_creating_unsupported_execution(
    tmp_path, role
):
    state = configured(tmp_path)
    snapshot = state.dataset.snapshot
    metadata = dict(snapshot.metadata)
    details = [
        dict(
            d,
            case_fields=[
                {
                    "field_id": "dx",
                    "name": "Diagnosis",
                    "kind": "category",
                    "value": "A" if i < 2 else "B",
                }
            ],
        )
        for i, d in enumerate(metadata["cases"])
    ]
    metadata["cases"] = details
    data = replace(state.dataset, snapshot=replace(snapshot, metadata=metadata))
    state = ExperimentState()
    state.restore_experiments(data, (), None)
    state.begin_experiment("Fields")
    variables = discover_variables(data.snapshot)
    assignments = [
        TaskAssignment(
            v,
            role
            if v.kind == "case_field"
            else "input"
            if v.kind == "image"
            else "target",
        )
        for v in variables
    ]
    task = TaskSignature(tuple(assignments))
    plan = generate_fold_plan(data.snapshot, k=2)
    state.configure_task(task, plan)
    restored = ExperimentConfiguration.from_dict(
        state.configuration.to_dict(), dataset=data
    )
    assert restored.task == task and restored.fold_plan == plan
    if role in ("input", "target"):
        assert restored.pipeline is None


def test_single_split_and_kfold_are_deterministic_and_do_not_create_test_partition():
    snapshot = fields_snapshot(["a", "b", "c", "d", "e", "f"], ["A"] * 6)
    plan = generate_fold_plan(snapshot, seed=19)
    assert len(plan.folds) == 5
    assert plan == generate_fold_plan(
        SimpleNamespace(
            cases=tuple(reversed(snapshot.cases)),
            metadata={"cases": tuple(reversed(snapshot.metadata["cases"]))},
        ),
        seed=19,
    )
    assert len({f.validation for f in plan.folds}) == 5
    assert sorted(c for f in plan.folds for c in f.validation) == sorted(
        c.case_id for c in snapshot.cases
    )
    single = generate_fold_plan(snapshot, k=1, seed=19)
    assert len(single.folds) == 1 and len(single.folds[0].validation) == 2
    assert FoldPlan.from_dict(plan.to_dict()) == plan
    with pytest.raises(ValueError):
        Fold(("a",), ("a",))


def test_grouping_and_stratification_and_impossible_requests():
    snapshot = fields_snapshot(
        ["a", "a", "b", "c", "d", "e", "f", "g"],
        ["A", "A", "A", "A", "B", "B", "B", "B"],
    )
    plan = generate_fold_plan(
        snapshot, k=2, grouping_field="group", stratification_field="diagnosis"
    )
    assert validate_plan(snapshot, plan) == plan
    for f in plan.folds:
        assert ("c0" in f.validation) == ("c1" in f.validation)
        assert {"A", "B"} == {
            snapshot.metadata["cases"][int(c[1:])]["case_fields"][1]["value"]
            for c in f.validation
        }
    with pytest.raises(ValueError, match="each category"):
        generate_fold_plan(snapshot, k=4, stratification_field="diagnosis")
    mixed = fields_snapshot(["a", "a", "b", "c"], ["A", "B", "A", "B"])
    with pytest.raises(ValueError, match="mixed"):
        generate_fold_plan(mixed, k=2, stratification_field="diagnosis")
    small = fields_snapshot(["a", "a"], ["A", "A"])
    with pytest.raises(ValueError, match="independent"):
        generate_fold_plan(small)
    with pytest.raises(ValueError, match="missing"):
        generate_fold_plan(snapshot, grouping_field="missing")


def test_preprocessing_fingerprint_excludes_training_and_fold_metadata(tmp_path):
    state = configured(tmp_path)
    backend = NNUNetBackendAdapter()
    original = backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
    current = read_single_model_pipeline(state.pipeline)[2]
    state.set_training_settings(
        replace(
            current, batch_size=2, device="cpu", trainer="nnUNetTrainer_1epoch", fold=1
        )
    )
    state.set_preparation(replace(state.configuration.preparation, seed=91))
    assert (
        backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
        == original
    )
    assert (
        backend.preprocessing_fingerprint(state.dataset, state.pipeline, "different")
        != original
    )
    state.set_preparation(
        replace(
            state.configuration.preparation,
            recipe=replace(
                state.configuration.preparation.recipe, normalization="none"
            ),
        )
    )
    assert (
        backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
        != original
    )


def test_shared_cache_clone_private_splits_logs_and_results_and_file_integrity(
    tmp_path,
):
    state = configured(tmp_path)
    backend, shared, settings = preprocessed(state)
    original_entry = state.selected_experiment
    cache_before = inventory(shared.root)
    binding = read_single_model_pipeline(state.pipeline)[0]
    first = backend.training_workspace(shared, settings, binding)
    backend.write_split(first, settings, binding)
    splits = json.loads(
        (first.preprocessed / first.dataset_folder / "splits_final.json").read_text()
    )
    assert len(splits) == 2 and splits[0]["val"] != splits[1]["val"]
    checkpoint = first.results / "partial.pth"
    checkpoint.write_bytes(b"partial")
    first.log_path.write_text("original log")
    state.clone_experiment("Copy")
    clone_settings = read_single_model_pipeline(state.pipeline)[2]
    same = backend.materialize(state.dataset, state.pipeline, backend_version="2.8.1")
    assert (
        same.root == shared.root
        and backend.preprocessing_status(state.dataset, state.pipeline, "2.8.1")[0]
    )
    clone = backend.training_workspace(
        same, clone_settings, read_single_model_pipeline(state.pipeline)[0]
    )
    assert (
        clone.root != first.root
        and not clone.log_path.exists()
        and not tuple(clone.results.iterdir())
    )
    bulk = next((shared.preprocessed / shared.dataset_folder).rglob("*.npz"))
    relative = bulk.relative_to(shared.preprocessed)
    assert os.path.samefile(bulk, first.preprocessed / relative) and os.path.samefile(
        bulk, clone.preprocessed / relative
    )
    assert inventory(shared.root) == cache_before
    assert checkpoint.read_bytes() == b"partial"
    (clone.preprocessed / clone.dataset_folder / "splits_final.json").write_text(
        "clone only"
    )
    assert (
        json.loads(
            (
                first.preprocessed / first.dataset_folder / "splits_final.json"
            ).read_text()
        )
        == splits
    )
    state.select_experiment(original_entry.experiment_id)
    assert state.configuration.preparation.output_directory == settings.output_directory
    bulk.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed"):
        backend.require_preprocessed(shared, settings)


def test_reuse_skips_runtime_and_changed_preprocess_creates_separate_cache(tmp_path):
    state = configured(tmp_path)
    backend, shared, settings = preprocessed(state)
    engine = LocalNNUNetEngine(_runtime(tmp_path))

    def forbidden(*args, **kwargs):
        pytest.fail("Compatible reuse must not launch a subprocess")

    service = TrainingExecutionService(
        engine.runtime_service, engine=engine, process_factory=forbidden
    )
    assert (
        service.start_preprocessing(state.dataset, state.pipeline).state == "succeeded"
    )
    first = shared.root
    state.set_training_settings(replace(settings, preprocessing_revision=1))
    assert not backend.preprocessing_status(state.dataset, state.pipeline, "2.8.1")[0]
    second = backend.materialize(state.dataset, state.pipeline, backend_version="2.8.1")
    assert first != second.root and (first / "piriview_preprocessed.json").is_file()
    service.shutdown()


def test_existing_engine_receives_valid_cloned_request_and_batch_override(tmp_path):
    state = configured(tmp_path)
    backend, shared, settings = preprocessed(state)
    state.clone_experiment("Copy")
    state.set_training_settings(
        replace(read_single_model_pipeline(state.pipeline)[2], batch_size=2, fold=1)
    )
    engine = LocalNNUNetEngine(_runtime(tmp_path))
    launch = engine.prepare("train", state.dataset, state.pipeline)
    assert launch.argv[1:4] == (str(settings.dataset_number), "3d_fullres", "1")
    assert "PiriViewBatch2" in launch.argv and launch.environment[
        "nnUNet_results"
    ] == str(launch.workspace.results)
    assert launch.workspace.raw == shared.raw
    assert (
        json.loads(
            (
                launch.workspace.preprocessed
                / launch.workspace.dataset_folder
                / "splits_final.json"
            ).read_text()
        )[1]["val"]
        != json.loads(
            (
                launch.workspace.preprocessed
                / launch.workspace.dataset_folder
                / "splits_final.json"
            ).read_text()
        )[0]["val"]
    )


def test_ui_explicit_begin_clone_select_reopen_and_busy_guard(
    experiment_app_fixture,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    app = experiment_app_fixture
    _, _, data, _ = exported(tmp_path)
    monkeypatch.setattr(
        ui, "run_batch_task", lambda parent, message, operation, **kw: operation(None)
    )
    monkeypatch.setattr(
        editor_ui,
        "run_batch_task",
        lambda parent, message, operation, **kw: operation(None),
    )
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    execution = SimpleNamespace(
        busy=lambda: False,
        snapshot=lambda: SimpleNamespace(
            state="idle", operation=None, message="", log_path=None
        ),
        engine_status=lambda p: SimpleNamespace(
            ready=True, display_name="Local nnU-Net", message="Ready"
        ),
    )
    dialog = ui.AIExperimentDialog(execution_service=execution)
    reopened = ui.AIExperimentDialog()
    try:
        dialog.load_dataset(data.path)
        assert (
            not dialog.state.experiments
            and dialog.dataset_view.experiments_table.rowCount() == 0
        )
        assert not dialog.dataset_view.technical.isVisible()
        assert (
            str(data.path) not in dialog.identity.text()
            and data.manifest_sha256 not in dialog.identity.text()
        )
        dialog.dataset_view.begin_experiment("Baseline")
        editor = dialog.preprocessing_view.editor
        assert {v.name for v, _ in editor.rows} == {"image", "Lesion"}
        assert not hasattr(editor, "groups") and not hasattr(
            editor, "references_reviewed"
        )
        editor.k.setValue(2)
        editor.apply()
        assert not warnings
        first = dialog.state.selected_experiment
        dialog.dataset_view.clone_experiment("Baseline copy")
        assert dialog.state.configuration.fold_plan == first.configuration.fold_plan
        dialog.dataset_view.experiments_table.setCurrentCell(0, 0)
        assert dialog.state.selected_experiment_id == first.experiment_id
        execution.busy = lambda: True
        dialog.dataset_view.clone_experiment("Blocked")
        assert len(dialog.state.experiments) == 2 and warnings
        execution.busy = lambda: False
        reopened.load_dataset(data.path)
        assert reopened.state.experiments == dialog.state.experiments
        assert reopened.state.selected_experiment_id == first.experiment_id
    finally:
        dialog.deleteLater()
        reopened.deleteLater()
        app.processEvents()


def test_separate_native_segmentation_targets_compose_and_overlap_is_rejected():
    import numpy as np
    from piriview.segmentation.models import SegmentLabel
    from piriview.ai.contracts.preparation import ExperimentCaseSelection
    from piriview.ai.experiments.targets import selected_target_mask

    a = np.zeros((2, 3, 4), dtype=np.uint8)
    b = a.copy()
    a.flat[0] = 1
    b.flat[1] = 2
    masks = (
        SimpleNamespace(
            segmentation_id="a",
            values=a,
            affine=np.eye(4),
            labels=(SegmentLabel(1, "Aorta", (255, 0, 0)),),
            prediction_provenance=None,
        ),
        SimpleNamespace(
            segmentation_id="b",
            values=b,
            affine=np.eye(4),
            labels=(SegmentLabel(2, "Thrombus", (0, 255, 0)),),
            prediction_provenance=None,
        ),
    )
    selection = ExperimentCaseSelection(
        "c", "a", "train", label_sources=(("Aorta", "a"), ("Thrombus", "b"))
    )
    mask = selected_target_mask(
        SimpleNamespace(masks=masks),
        selection,
        ("Aorta", "Thrombus"),
        allow_subset=True,
    )
    assert mask.values.flat[0] == 1 and mask.values.flat[1] == 2
    b.flat[0] = 2
    with pytest.raises(ValueError, match="overlap"):
        selected_target_mask(
            SimpleNamespace(masks=masks),
            selection,
            ("Aorta", "Thrombus"),
            allow_subset=True,
        )
    assert ExperimentCaseSelection.from_dict(selection.to_dict()) == selection


def test_stored_fold_tampering_and_target_membership_fail_closed(tmp_path):
    state = configured(tmp_path)
    encoded = state.configuration.to_dict()
    encoded["preparation"]["cases"][0]["partition"] = (
        "validation"
        if encoded["preparation"]["cases"][0]["partition"] == "train"
        else "train"
    )
    with pytest.raises(ValueError, match="exact fold"):
        ExperimentConfiguration.from_dict(encoded, dataset=state.dataset)
    encoded = state.configuration.to_dict()
    encoded["preparation"]["cases"][0]["label_sources"][0][1] = "foreign-mask"
    with pytest.raises(ValueError, match="outside this Dataset"):
        ExperimentConfiguration.from_dict(encoded, dataset=state.dataset)


def test_missing_preprocessed_bulk_file_is_not_ready_to_reuse(tmp_path):
    state = configured(tmp_path)
    backend, shared, settings = preprocessed(state)
    next(shared.preprocessed.rglob("*.npz")).unlink()
    assert not backend.preprocessing_status(state.dataset, state.pipeline, "2.8.1")[0]
    with pytest.raises(ValueError, match="incomplete|missing"):
        backend.require_preprocessed(shared, settings)
