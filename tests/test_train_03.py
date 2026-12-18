"""AUG-07 domain, headless sample integrity and TRAIN lifecycle integration."""

from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest
from test_import_ui import app  # noqa: F401
from test_train_02c import configured, preprocessed
from test_train_02e import fixture, wait
from test_train_02h import completed, ready_draft

from piriview.ai.training.augmentation import (
    AugmentationConfiguration as Config,
    Operation,
    OPERATIONS,
    OperationRegistry,
    PresetStore,
)
from piriview.ai.training.array_augmentation import apply_recipe, EXECUTORS
from piriview.ai.training.nnunet_augmentation import snapshot, validate_local
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training.folds import FoldRunStore
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.state import ExperimentConfiguration
from piriview.ai.experiments.setup import readiness
from piriview.ai.contracts.codec import decode_record
from piriview.ai.contracts.common import thaw_json
from piriview.ai.registry_presentation import registry_section
from piriview.ui.ai_experiment import AIExperimentDialog


def custom(*ids, seed=12345):
    return Config(
        mode="custom",
        recipe_id="test.recipe",
        name="Mild CT augmentation",
        operations=tuple(Operation.defaults(key) for key in ids),
        seed_mode="explicit",
        seed=seed,
    )


def set_recipe(state, recipe):
    state.set_training_settings(
        replace(read_single_model_pipeline(state.pipeline)[2], augmentation=recipe)
    )


def test_saved_aug07_overrides_legacy_nonexecuting_declaration(tmp_path):
    from test_train_02a import _prepared
    from piriview.ai.training.pipeline import build_single_model_pipeline
    from piriview.ai.training.nnunet import NNUNetBackendAdapter

    _, _, dataset, options, settings = _prepared(tmp_path)
    options = replace(
        options, recipe=replace(options.recipe, augmentation="training_mirror")
    )
    adapter = NNUNetBackendAdapter()
    with pytest.raises(ValueError, match="augmentation"):
        adapter.validate(
            dataset, build_single_model_pipeline(dataset, options, settings)
        )
    for recipe in (Config(), Config(mode="none"), custom("rotation")):
        adapter.validate(
            dataset,
            build_single_model_pipeline(
                dataset, options, replace(settings, augmentation=recipe)
            ),
        )


def test_unknown_legacy_augmentation_mapping_is_readable_and_preserved():
    from piriview.ai.registry_presentation import readable_rows

    evidence = {
        "augmentation": {"publisher_transform": "external.legacy", "options": [1, 2]}
    }
    assert readable_rows(evidence) == ["Augmentation\nLegacy / not recorded"]
    raw = "\n".join(readable_rows(evidence, technical=True))
    assert "external.legacy" in raw and "1, 2" in raw
    assert evidence["augmentation"]["options"] == [1, 2]


def sample():
    labels = np.zeros((1, 17, 17, 17), dtype=np.int16)
    labels[:, 4:12, 5:11, 4:10] = 3
    labels[:, 6:9, 7:9, 6:9] = 255
    labels[:, 0] = -1
    return (labels == 3).astype(np.float32), labels


def test_controlled_registry_execution_coverage_and_duplicate_ids():
    assert {d.operation_id for d in OPERATIONS.definitions()} == set(EXECUTORS)
    assert all(
        "image" in d.supported_types and d.backend for d in OPERATIONS.definitions()
    )
    with pytest.raises(ValueError, match="Duplicate"):
        OperationRegistry([OPERATIONS.get("rotation")] * 2)


@pytest.mark.parametrize(
    "probability", [-0.01, 1.01, float("nan"), float("inf"), True, "1"]
)
def test_probability_validation(probability):
    with pytest.raises(ValueError, match="Probability"):
        replace(Operation.defaults("rotation"), probability=probability)


@pytest.mark.parametrize(
    "parameters",
    [
        {"degrees": [2, 1]},
        {"degrees": [-181, 0]},
        {"degrees": [0, float("nan")]},
        {"bogus": [0, 1]},
    ],
)
def test_parameter_validation(parameters):
    with pytest.raises(ValueError):
        replace(Operation.defaults("rotation"), parameters=parameters)


def test_unknown_operation_and_recipe_versions_rejected():
    with pytest.raises(ValueError, match="Unsupported augmentation operation"):
        Operation.defaults("keep_largest_component")
    with pytest.raises(ValueError, match="version"):
        Config(mapping_version="future.unknown")
    with pytest.raises(ValueError):
        Config(recipe_version=True)
    with pytest.raises(ValueError):
        Config.from_dict({**custom().to_dict(), "callback": "evil"})


def test_round_trip_order_enable_probability_seed_exact():
    recipe = custom("gamma", "rotation", "brightness")
    recipe = replace(
        recipe,
        operations=(
            replace(recipe.operations[0], enabled=False),
            *recipe.operations[1:],
        ),
    )
    restored = Config.from_dict(json.loads(json.dumps(recipe.to_dict())))
    assert restored == recipe and restored.fingerprint == recipe.fingerprint
    assert [o.operation_id for o in restored.operations] == [
        "gamma",
        "rotation",
        "brightness",
    ]
    with pytest.raises(TypeError):
        restored.operations[0].parameters["gamma"] = (1, 2)


def test_presets_snapshot_readonly_duplicate_rename_delete(tmp_path):
    store = PresetStore(tmp_path / "presets.json")
    original = custom("rotation", "gaussian_noise")
    key = store.save(original)
    experiment = store.load(key)
    store.save(replace(original, operations=()), key)
    assert experiment == original and experiment.operations
    duplicate = store.duplicate(key, "Other")
    store.rename(duplicate, "Renamed")
    assert store.load(duplicate).name == "Renamed"
    store.delete(key)
    assert key not in store.all()
    for builtin in store.BUILTINS:
        with pytest.raises(ValueError, match="read-only"):
            store.delete(builtin)
        with pytest.raises(ValueError, match="read-only"):
            store.rename(builtin, "Changed")
        with pytest.raises(ValueError, match="read-only"):
            store.save(original, builtin)
    assert not list(tmp_path.rglob("*.nii*"))


@pytest.mark.parametrize("mode", ["automatic", "explicit"])
def test_seed_policy_stable_distinct_fold_streams(mode):
    recipe = replace(
        custom("gaussian_noise"),
        seed_mode=mode,
        seed=None if mode == "automatic" else 0,
    )
    restored = Config.from_dict(recipe.to_dict())
    assert recipe.effective_seed == restored.effective_seed
    assert recipe.fold_seed(0) == restored.fold_seed(0) != recipe.fold_seed(1)
    assert snapshot(recipe, 0) == snapshot(restored, 0)
    assert "not universal bitwise" in snapshot(recipe, 0)["determinism"]


@pytest.mark.parametrize("seed", [-1, 2147483648, True, 1.2])
def test_invalid_seeds(seed):
    with pytest.raises(ValueError, match="seed"):
        Config(seed_mode="explicit", seed=seed)


@pytest.mark.parametrize(
    "key",
    [d.operation_id for d in OPERATIONS.definitions() if d.category == "Intensity"],
)
def test_intensity_image_only_label_and_ignore_integrity(key):
    image, labels = sample()
    image += np.random.default_rng(4).normal(0, 0.1, image.shape).astype(np.float32)
    operation = replace(Operation.defaults(key), probability=1)
    recipe = replace(custom(), operations=(operation,))
    result, target = apply_recipe(recipe, image, labels, np.random.default_rng(2))
    assert np.array_equal(target, labels)
    assert not np.array_equal(result, image)
    assert np.isfinite(result).all()
    assert result.dtype == image.dtype
    assert np.array_equal(labels, sample()[1])  # sources unchanged


@pytest.mark.parametrize(
    "key,parameters",
    [("rotation", {"degrees": [90, 90]}), ("scaling", {"factor": [1.2, 1.2]})],
)
def test_geometry_consistency_discrete_labels_ignore(key, parameters):
    image, labels = sample()
    recipe = replace(custom(), operations=(Operation(key, 1, parameters),))
    output, target = apply_recipe(recipe, image, labels, np.random.default_rng(1))
    assert set(np.unique(target)) <= {-1, 0, 3, 255}
    assert 255 in target
    if key == "rotation":
        assert -1 in target
    assert np.mean(output[target == 3]) > 0.7
    assert not np.array_equal(target, labels)


def test_none_disabled_zero_probability_and_configuration_replay():
    image, labels = sample()
    for recipe in [
        Config(mode="none"),
        replace(
            custom("rotation"),
            operations=(replace(Operation.defaults("rotation"), enabled=False),),
        ),
        replace(
            custom("gaussian_noise"),
            operations=(replace(Operation.defaults("gaussian_noise"), probability=0),),
        ),
    ]:
        a, b = apply_recipe(recipe, image, labels, np.random.default_rng(1))
        assert np.array_equal(a, image) and np.array_equal(b, labels)
    recipe = custom("rotation", "gaussian_noise", "gamma")
    recipe = replace(
        recipe, operations=tuple(replace(o, probability=1) for o in recipe.operations)
    )
    first = apply_recipe(
        recipe, image, labels, np.random.default_rng(recipe.fold_seed(0))
    )
    second = apply_recipe(
        recipe, image, labels, np.random.default_rng(recipe.fold_seed(0))
    )
    assert all(np.array_equal(a, b) for a, b in zip(first, second))
    reversed_recipe = replace(recipe, operations=tuple(reversed(recipe.operations)))
    third = apply_recipe(
        reversed_recipe, image, labels, np.random.default_rng(recipe.fold_seed(0))
    )
    assert not np.array_equal(first[0], third[0])


def test_unsupported_patterns_and_native_dispatch():
    image, labels = sample()
    with pytest.raises(ValueError, match="aligned"):
        apply_recipe(custom(), image, labels[..., 1:], np.random.default_rng())
    with pytest.raises(ValueError, match="Native engine"):
        apply_recipe(Config(), image, labels, np.random.default_rng())
    with pytest.raises(ValueError, match="case-field"):
        validate_local(custom(), input_types=("image", "case_field"))
    with pytest.raises(ValueError, match="custom trainers"):
        validate_local(custom(), trainer="CustomTrainer")
    validate_local(
        custom(),
        input_types=("image", "image"),
        output_types=("segmentation", "segmentation"),
    )


def test_headless_import_requires_no_qt_viewer_batch():
    script = """
import importlib.abc, sys
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self, fullname, path=None, target=None):
  if fullname.startswith(('PySide6','piriview.ui','piriview.batch','piriview.app','torch','nnunetv2')): raise AssertionError(fullname)
sys.meta_path.insert(0,Guard())
from piriview.ai.training.augmentation import AugmentationConfiguration
from piriview.ai.training.array_augmentation import apply_recipe
import numpy as np
x=np.zeros((1,3,3,3),np.float32); y=np.zeros(x.shape,np.int16)
a,b=apply_recipe(AugmentationConfiguration(mode='none'),x,y,np.random.default_rng(1))
assert np.array_equal(x,a)
"""
    env = dict(os.environ)
    env["PYTHONPATH"] = (
        str(Path(__file__).resolve().parents[1] / "src")
        + os.pathsep
        + env.get("PYTHONPATH", "")
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_lifecycle_persist_clone_preprocessing_identity_checkpoint_reset(tmp_path):
    state = configured(tmp_path)
    preprocessed(state)
    settings = read_single_model_pipeline(state.pipeline)[2]
    recipe = custom("rotation", "gaussian_noise")
    set_recipe(state, recipe)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document.save(state)
    _, entries, _ = DatasetExperimentsDocument.load(state.dataset)
    assert (
        read_single_model_pipeline(entries[0].configuration.pipeline)[2].augmentation
        == recipe
    )
    from piriview.ai.training.nnunet import NNUNetBackendAdapter

    backend = NNUNetBackendAdapter()
    identity = backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
    store = FoldRunStore(state.selected_experiment, state.experiment_output(), {})
    store.update(0, state="completed", epoch=3)
    before = store.identity
    original = state.selected_experiment
    clone = state.clone_experiment("Augmented clone")
    assert clone.configuration.fold_plan == original.configuration.fold_plan
    assert (
        read_single_model_pipeline(clone.configuration.pipeline)[2].augmentation
        == recipe
    )
    assert (
        backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
        == identity
    )
    assert all(
        r["state"] == "pending"
        for r in FoldRunStore(clone, state.experiment_output(), {}).records
    )
    state.select_experiment(original.experiment_id)
    changed = replace(recipe, operations=(Operation.defaults("brightness"),))
    set_recipe(state, changed)
    assert (
        backend.preprocessing_fingerprint(state.dataset, state.pipeline, "2.8.1")
        == identity
    )
    new = FoldRunStore(state.selected_experiment, state.experiment_output(), {})
    assert new.identity != before and all(r["state"] == "pending" for r in new.records)
    assert store.records[0]["state"] == "completed"
    with pytest.raises(ValueError, match="checkpoint"):
        new.select("selected", (0,), action="resume")
    assert state.experiments[1].configuration == clone.configuration
    assert (
        settings.output_directory
        == read_single_model_pipeline(original.configuration.pipeline)[
            2
        ].output_directory
    )


def test_every_fold_request_same_saved_recipe_distinct_seed_and_saved_snapshot(
    tmp_path,
):
    state, execution, engine, calls, _ = fixture(tmp_path)
    recipe = custom("rotation", "brightness")
    set_recipe(state, recipe)
    try:
        execution.start_folds(state, mode="all")
        assert wait(execution).state == "succeeded"
        assert len(calls) == 2
        for i, _, request in calls:
            assert request["augmentation"] == snapshot(recipe, i)
        assert (
            calls[0][2]["augmentation"]["fold_seed"]
            != calls[1][2]["augmentation"]["fold_seed"]
        )
        store = execution._history(state)
        assert (
            json.loads(store.path.read_text())["augmentation"]["configuration"]
            == recipe.to_dict()
        )
        set_recipe(state, replace(recipe, seed=5678))
        assert all(r["state"] == "pending" for r in execution.fold_records(state))
    finally:
        execution.shutdown()


def test_ui_saved_unsaved_editor_order_persistence_and_run_block(app, tmp_path):  # noqa: F811
    state = configured(tmp_path)
    preprocessed(state)
    dialog = AIExperimentDialog(state=state)
    view = dialog.augmentation_view
    view.presets = PresetStore(tmp_path / "presets.json")
    try:
        assert not view.advanced.isChecked() and not view.dirty
        original = state.configuration
        view.mode.setCurrentIndex(view.mode.findData("custom"))
        view.advanced.setChecked(True)
        view.operation_choice.setCurrentIndex(
            view.operation_choice.findData("rotation")
        )
        view.add_operation()
        view.operation_choice.setCurrentIndex(
            view.operation_choice.findData("gaussian_noise")
        )
        view.add_operation()
        view.move_operation(-1)
        view.seed_mode.setCurrentIndex(view.seed_mode.findData("explicit"))
        view.seed.setValue(12345)
        assert view.dirty and state.configuration is original
        checks, _ = readiness(state, None, augmentation_unsaved=view.dirty)
        assert checks["Augmentation"] == "Unsaved changes"
        assert view.save_settings()
        saved = read_single_model_pipeline(state.pipeline)[2].augmentation
        assert [o.operation_id for o in saved.operations] == [
            "gaussian_noise",
            "rotation",
        ]
        assert saved.seed == 12345 and not view.dirty
        dialog.tabs.setCurrentIndex(5)
        dialog.tabs.setCurrentIndex(4)
        assert view.draft() == saved
        view.seed.setValue(9)
        assert view.dirty
        view.revert()
        assert view.draft() == saved
        reopened = ExperimentConfiguration.from_dict(
            state.configuration.to_dict(), dataset=state.dataset
        )
        assert read_single_model_pipeline(reopened.pipeline)[2].augmentation == saved
    finally:
        dialog.deleteLater()
        app.processEvents()


def test_registry_legacy_and_structured_save_registration_preserve_recipe(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path, legacy=True)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        data = results.technical_metadata(state, context, report, draft=draft)
        assert "Legacy / not recorded" in registry_section(data, "training")
        # Explicit AUG-07 run and matching fold artifacts are required; changing a
        # completed recipe cannot reuse the old candidate.
        set_recipe(state, custom("rotation", "gaussian_noise"))
        context, report = results.inspect(state)
        assert report["completed"] == 0
        with pytest.raises(ValueError, match="folds"):
            results.candidate(state, context, report, results.draft(context))
    finally:
        execution.shutdown()


def test_augmented_save_model_registration_identical_independent_provenance(tmp_path):
    recipe = custom("rotation", "gaussian_noise", "gamma")
    recipe = replace(
        recipe, operations=tuple(replace(o, probability=1) for o in recipe.operations)
    )
    state, execution, engine, results, registry = completed(
        tmp_path, augmentation=recipe
    )
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        results.save_model(state, draft, tmp_path / "exported")
        saved = decode_record((tmp_path / "exported" / "model.json").read_bytes())
        entry = results.register(state, draft)
        assert entry.package_sha256
        metadata = thaw_json(saved.extensions)["org.piriview.model"]["training"][
            "augmentation"
        ]
        assert metadata["configuration"] == recipe.to_dict()
        text = registry_section({"training": {"augmentation": metadata}}, "training")
        assert (
            "Mild CT augmentation" in text
            and "Seed: 12345" in text
            and "Rotation" in text
        )
        installed = registry.load_record(entry.install_id)
        assert installed == saved
        assert "mapping_version" in metadata["configuration"]
        # The snapshot remains sufficient without the source configuration.
        set_recipe(state, replace(recipe, seed=7))
        assert (
            thaw_json(installed.extensions)["org.piriview.model"]["training"][
                "augmentation"
            ]
            == metadata
        )
    finally:
        execution.shutdown()


def test_legacy_training_identity_exact_defaults_preserved(tmp_path):
    from dataclasses import asdict
    from piriview.ai.training.folds import configuration_identity, TRAINING_STAGE_ID
    from piriview.ai.contracts.common import record_digest
    from piriview.ai.experiments.setup import effective_plan

    state = configured(tmp_path)
    set_recipe(state, None)
    entry = state.selected_experiment
    config = state.configuration
    old = asdict(read_single_model_pipeline(config.pipeline)[2])
    old.pop("augmentation")
    old.pop("representation_mode")
    old.pop("slice_field_ids")
    for key in (
        "output_directory",
        "preprocessing_directory",
        "preprocessing_source",
        "fold",
    ):
        old.pop(key)
    stage = config.pipeline.get_stage(TRAINING_STAGE_ID)
    expected = record_digest(
        dict(
            experiment_id=entry.experiment_id,
            dataset=config.to_dict()["dataset"],
            task=config.task.to_dict(),
            fold_plan=effective_plan(config).identity_dict(),
            settings=old,
            seed=config.preparation.seed,
            recipe=config.preparation.recipe.to_dict(),
            engine_id=stage.configuration.engine_id,
            backend_id=stage.configuration.backend_id,
            preprocessing={},
        )
    )
    assert configuration_identity(entry, {}) == expected


def test_augmented_cancel_resume_keeps_snapshot(tmp_path):
    state, execution, engine, calls, _ = fixture(tmp_path, held=True)
    recipe = custom("gaussian_noise")
    set_recipe(state, recipe)
    try:
        execution.start_folds(state, mode="selected", selected=(0,))
        import time

        deadline = time.monotonic() + 8
        while not calls:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        execution.cancel()
        assert wait(execution).state == "cancelled"
        assert execution.fold_records(state)[0]["resumable"]
        execution.start_folds(state, mode="selected", selected=(0,), action="resume")
        deadline = time.monotonic() + 8
        while len(calls) < 2:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert (
            calls[0][2]["augmentation"]
            == calls[1][2]["augmentation"]
            == snapshot(recipe, 0)
        )
        execution.cancel()
        wait(execution)
    finally:
        execution.shutdown()


def test_new_experiment_records_recommended_default_recipe(tmp_path):
    state = configured(tmp_path)
    saved = read_single_model_pipeline(state.pipeline)[2].augmentation
    assert saved.mode == "engine_default" and saved.seed_mode == "automatic"
    restored = ExperimentConfiguration.from_dict(
        state.configuration.to_dict(), dataset=state.dataset
    )
    assert read_single_model_pipeline(restored.pipeline)[2].augmentation == saved


def test_parameter_error_cannot_silently_save_old_values_and_reset_recovers(
    app,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from PySide6.QtWidgets import QMessageBox
    from piriview.ui.ai_experiment_augmentation import AugmentationView

    state = configured(tmp_path)
    set_recipe(state, custom("rotation", "gaussian_noise"))
    view = AugmentationView(state, preset_path=tmp_path / "presets.json")
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[2]))
    try:
        view.advanced.setChecked(True)
        view.table.setCurrentCell(0, 0)
        saved = state.configuration
        view.range_low.setValue(30)
        assert view._parameter_error and not view.save_settings()
        view.table.setCurrentCell(1, 0)
        assert view.table.currentRow() == 0
        assert state.configuration is saved and messages
        view.reset_operation()
        assert not view._parameter_error
        assert view.save_settings()
    finally:
        view.deleteLater()
        app.processEvents()
