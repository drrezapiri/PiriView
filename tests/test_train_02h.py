"""Results, engine-owned candidates and common durable AI Models handoff."""

import json
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox
from test_import_ui import app  # noqa: F401
from test_ai_execution_preflight import fixture_payload
from test_ai_registry import package_payload
from test_train_02e import fixture, wait
from test_ai_model_qualification import model_service  # noqa: F401

from piriview.ai.contracts import ModelPackage
from piriview.ai.contracts.package import PortSpec
from piriview.ai.contracts.common import thaw_json
from piriview.ai.experiments.collection import DatasetExperimentsDocument
from piriview.ai.experiments.deletion import cleanup_experiment
from piriview.ai.experiments.results import ExperimentResultsService, REGISTRY_NAMESPACE, REQUIRED_FIELDS
from piriview.ai.model_candidate import DeploymentStrategy
from piriview.ai.registry import LocalModelRegistry, RegistryError
from piriview.ai.runtime.qualification import review_model
from piriview.ai.training.service import TrainingExecutionService
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ui.ai_experiment import AIExperimentDialog
from piriview.ui.ai_models import AIModelManagerDialog


def completed(tmp_path, *, strategy=None, augmentation=None, legacy=False, **kwargs):
    state, execution, engine, calls, processes = fixture(tmp_path, **kwargs)
    if augmentation is not None or legacy:
        state.set_training_settings(replace(read_single_model_pipeline(state.pipeline)[2], augmentation=augmentation))
    if strategy is not None:
        from piriview.ai.contracts.folds import generate_fold_plan, PartitionStrategy
        from test_train_02g import custom
        plan = custom(state.dataset.snapshot) if strategy is PartitionStrategy.CUSTOM else generate_fold_plan(
            state.dataset.snapshot, k=1 if strategy is PartitionStrategy.SINGLE_SPLIT else 2, strategy=strategy)
        state.configure_task(state.configuration.task, plan)
    execution.start_folds(state, mode="all")
    wait(execution)
    context = execution.results_context(state)
    for binding in context.folds:
        _, _, model = engine._training_locations(state.dataset, binding.pipeline)
        _, plans, metadata = fixture_payload()
        recipe = state.configuration.preparation.recipe
        metadata["channel_names"] = {str(i): "PiriViewZScore_" + name for i, name in enumerate(recipe.channels)}
        metadata["labels"] = {"background": 0, **{name: i for i, name in enumerate(recipe.labels, 1)}}
        model.parent.mkdir(parents=True, exist_ok=True)
        (model.parent / "plans.json").write_text(json.dumps(plans), encoding="utf-8")
        (model.parent / "dataset.json").write_text(json.dumps(metadata), encoding="utf-8")
        summary = model / "validation" / "summary.json"
        summary.parent.mkdir(parents=True, exist_ok=True)
        index = binding.record["fold"]
        validation = {c.case_id for c in read_single_model_pipeline(binding.pipeline)[0].cases if c.partition == "validation"}
        value = dict(foreground_mean=dict(Dice=0.8 + index * 0.1, IoU=0.7 + index * 0.1),
                     mean={"1": dict(Dice=0.8 + index * 0.1, IoU=0.7 + index * 0.1)},
                     metric_per_case=[dict(reference_file=f"D:\\reference\\pv_{i:04d}.nii.gz", metrics={})
                                      for i, c in enumerate(state.dataset.snapshot.cases, 1) if c.case_id in validation])
        summary.write_text(json.dumps(value), encoding="utf-8")
    registry = LocalModelRegistry(tmp_path / "models-app")
    results = ExperimentResultsService(execution, registry)
    return state, execution, engine, results, registry


def ready_draft(results, context, fold=0):
    draft = results.draft(context)
    draft["strategy"] = "single_fold"
    draft["selected"] = [fold]
    draft["fields"].update(name="Synthetic segmentation", version="1", authors="Test researcher",
                            intended_use="Synthetic testing only", training_population="Synthetic development cases",
                            intended_population="Synthetic target cases")
    results.save_draft(context, draft)
    return draft


def test_results_completed_metrics_mean_sd_correct_fold_binding(tmp_path):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        assert report["completed"] == report["planned"] == 2
        assert [r["metrics"]["Dice"] for r in report["folds"]] == [0.8, 0.9]
        assert report["aggregate"]["Dice"]["mean"] == pytest.approx(0.85)
        assert report["aggregate"]["Dice"]["sd"] == pytest.approx(0.05)
        assert report["aggregate"]["Dice"]["folds"] == [0, 1]
        assert all(r["model_available"] for r in report["folds"])
        assert "out-of-fold" in report["coverage"]
        assert Path(report["folds"][1]["result"]["metric_source"]).parts[-3:] == (
            "fold_1", "validation", "summary.json")
    finally:
        execution.shutdown()


@pytest.mark.parametrize("status", ["pending", "failed", "cancelled", "interrupted", "running", "cancelling"])
def test_noncompleted_metrics_and_deployment_excluded(tmp_path, status):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        store = execution._history(state)
        store.update(1, state=status)
        context, report = results.inspect(state)
        assert report["completed"] == 1
        assert report["folds"][1]["metrics"] == {}
        assert not report["folds"][1]["model_available"]
        assert report["aggregate"]["Dice"] == dict(count=1, mean=0.8, sd=0.0, folds=[0])
        draft = ready_draft(results, context, 1)
        with pytest.raises(ValueError, match="Completed"):
            results.candidate(state, context, report, draft)
        draft["selected"] = [0]
        assert results.candidate(state, context, report, draft).configuration["folds"] == [0]
    finally:
        execution.shutdown()


def test_changed_configuration_has_no_stale_results_or_draft(tmp_path):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        state.set_training_settings(replace(read_single_model_pipeline(state.pipeline)[2], epochs=4))
        newer, report = results.inspect(state)
        assert newer.identity != context.identity and report["completed"] == 0
        assert report["aggregate"] == {}
        assert results.draft(newer)["fields"]["name"] == draft["fields"]["name"]
        assert results.draft(newer)["fields"]["authors"] == draft["fields"]["authors"]
        assert results.draft(newer)["saved"] is None and results.draft(newer)["registered"] is None
        with pytest.raises(ValueError, match="Configuration changed"):
            results.register(state, draft)
    finally:
        execution.shutdown()


def test_missing_nan_and_wrong_validation_cases_are_not_invented(tmp_path):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        source = Path(report["folds"][1]["result"]["metric_source"])
        payload = json.loads(source.read_text())
        payload["foreground_mean"]["Dice"] = float("nan")
        source.write_text(json.dumps(payload), encoding="utf-8")
        _, report = results.inspect(state)
        assert "Dice" not in report["folds"][1]["metrics"]
        assert report["aggregate"]["Dice"]["count"] == 1
        payload["metric_per_case"][0]["reference_file"] = "foreign.nii.gz"
        source.write_text(json.dumps(payload), encoding="utf-8")
        _, report = results.inspect(state)
        assert report["folds"][1]["metrics"] == {}
        assert "saved validation cases" in report["folds"][1]["validation"]
        source.unlink()
        _, report = results.inspect(state)
        assert report["folds"][1]["metrics"] == {}
    finally:
        execution.shutdown()


def test_engine_supported_strategy_and_subset_persistence(tmp_path):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        assert [s.strategy_id for s in engine.deployment_strategies()] == ["all_folds", "selected_folds", "single_fold"]
        draft = ready_draft(results, context, 1)
        assert results.draft(context)["selected"] == [1]
        bundle = results.candidate(state, context, report, draft)
        assert bundle.configuration["folds"] == [1]
        assert bundle.components[0].adapter.settings["folds"] == ("1",)
        draft["selected"] = [0, 1]
        with pytest.raises(ValueError, match="number of folds"):
            results.candidate(state, context, report, draft)
        draft["strategy"] = "unsupported_ensemble"
        with pytest.raises(ValueError, match="does not support"):
            results.candidate(state, context, report, draft)
        with pytest.raises(ValueError, match="every planned"):
            DeploymentStrategy("all", "All", 1, 20, requires_all=True).validate([0], [0], 2)
    finally:
        execution.shutdown()


def test_autofill_all_provenance_and_common_package(tmp_path):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context, 1)
        bundle = results.candidate(state, context, report, draft)
        package = results.package(state, context, report, draft, bundle)
        data = thaw_json(package.extensions[REGISTRY_NAMESPACE])
        assert data["engine"]["engine_id"] == "local_nnunet"
        assert data["engine"]["version"] == engine.training_identity(state.dataset, state.pipeline)["version"]
        assert data["task"] == state.configuration.task.to_dict()
        assert data["preprocessing"]["identity"]["representation"]
        assert data["dataset"]["content_sha256"] == state.dataset.snapshot.content_sha256
        assert data["training"]["parameters"]["epochs"] == 3
        assert data["training"]["parameters"]["batch_size"] == 2
        assert data["training"]["fold_plan"] == context.plan.to_dict()
        assert data["deployment"]["folds"] == [1]
        assert data["validation"]["aggregate"]["Dice"]["count"] == 2
        assert data["experiment_id"] == state.selected_experiment_id
        from piriview.ai.training.augmentation import provenance
        assert data["training"]["augmentation"] == provenance(read_single_model_pipeline(state.pipeline)[2].augmentation)
        assert len(package.components[0].artifacts) == 3
        assert all(a.sha256 and a.size_bytes and a.path for a in package.components[0].artifacts)
        assert package.publisher_card.details["training_population"] != package.publisher_card.details["intended_population"]
        assert ModelPackage.from_dict(package.to_dict()) == package
    finally:
        execution.shutdown()


@pytest.mark.parametrize("field", list(REQUIRED_FIELDS))
def test_required_fields_clear_optional_fields_optional(tmp_path, field):
    state, execution, engine, results, _ = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        bundle = results.candidate(state, context, report, draft)
        draft["fields"][field] = ""
        with pytest.raises(ValueError, match=REQUIRED_FIELDS[field]):
            results.package(state, context, report, draft, bundle)
        draft["fields"][field] = "Test"
        for optional in set(draft["fields"]) - set(REQUIRED_FIELDS):
            draft["fields"][optional] = ""
        assert results.package(state, context, report, draft, bundle)
    finally:
        execution.shutdown()


def test_partial_draft_and_results_reopen_without_mutating_experiment(tmp_path):
    state, execution, engine, results, _ = completed(tmp_path)
    context, report = results.inspect(state)
    config = state.configuration.to_dict()
    draft = results.draft(context)
    draft["selected"] = [1]
    draft["fields"]["description"] = "Half completed registry"
    results.save_draft(context, draft)
    document, _, _ = DatasetExperimentsDocument.load(state.dataset)
    document.save(state)
    execution.shutdown()
    _, entries, selected = DatasetExperimentsDocument.load(state.dataset)
    state.restore_experiments(state.dataset, entries, selected)
    reopened = TrainingExecutionService(engine.runtime_service, engine=engine)
    try:
        restored = ExperimentResultsService(reopened)
        context, report = restored.inspect(state)
        assert report["completed"] == 2 and report["aggregate"]["Dice"]["count"] == 2
        assert restored.draft(context)["fields"]["description"] == "Half completed registry"
        assert restored.draft(context)["selected"] == [1]
        assert state.configuration.to_dict() == config
    finally:
        reopened.shutdown()


def test_registered_model_survives_experiment_deletion_reopen_and_config_changes(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        entry = results.register(state, draft)
        before = registry.load_record(entry.install_id).to_dict()
        assert entry.managed_path.is_relative_to(registry.packages_root)
        assert results.draft(context)["registered"]["install_id"] == entry.install_id
        # No model artifact is hard-linked to the mutable experiment outputs.
        source = next(iter(results.candidate(state, context, report, draft).sources.values()))
        source.write_bytes(b"changed later research checkpoint")
        assert registry.load_record(entry.install_id).to_dict() == before
        deleted = state.delete_experiment()
        cleanup_experiment(state, deleted)
        assert not context.root.exists()
        reopened = LocalModelRegistry(registry.root.parent)
        assert reopened.load_record(entry.install_id).to_dict() == before
        for component in reopened.load_record(entry.install_id).components:
            for artifact in component.artifacts:
                assert reopened.resolve_artifact(entry.install_id, artifact.artifact_id).is_file()
        review = review_model(reopened, entry.install_id, "model")
        assert review.description["engine_id"] == "local_nnunet"
        assert execution.engines.resolve_inference(review.description["component"], engine_id="local_nnunet") is engine
        with pytest.raises(ValueError, match="unavailable"):
            execution.engines.resolve_inference(review.description["component"], engine_id="unrelated_project")
    finally:
        execution.shutdown()


def test_duplicate_name_version_never_overwrites_and_new_version_works(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        draft = ready_draft(results, context)
        first = results.register(state, draft)
        original = registry.load_record(first.install_id).to_dict()
        with pytest.raises(RegistryError, match="already exists"):
            results.register(state, draft)
        draft["fields"]["version"] = "2"
        second = results.register(state, draft)
        assert first.install_id != second.install_id
        assert registry.load_record(first.install_id).to_dict() == original
        assert len(registry.list_entries()) == 2
    finally:
        execution.shutdown()


def test_cancelled_registration_does_not_publish_model(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        draft = ready_draft(results, context)
        cancel = Event()
        cancel.set()
        with pytest.raises(RegistryError, match="cancelled"):
            results.register(state, draft, cancel)
        assert registry.list_entries() == ()
        assert not results.draft(context)["registered"]
    finally:
        execution.shutdown()


@pytest.mark.parametrize("payload", [
    dict(name="image", kind="image", required=True, spatial_dimensions=3,
         channels=[dict(name="image", quantity="intensity", unit="unspecified")]),
    dict(name="category", kind="category", required=True, spatial_dimensions=None, classes=["A", "B"]),
    dict(name="score", kind="scalar", required=True, spatial_dimensions=None, quantity="score", unit="dimensionless"),
    dict(name="flag", kind="category", required=True, spatial_dimensions=None, classes=["false", "true"], target_definition="boolean"),
])
def test_generic_package_represents_multiple_typed_outputs(payload):
    port = PortSpec.from_dict(payload, "/outputs/1")
    value = package_payload(b"weights")
    value["components"][0]["outputs"].append(port.to_dict())
    assert len(ModelPackage.from_dict(value).components[0].outputs) == 2
    assert PortSpec.from_dict(port.to_dict(), "/output") == port


@pytest.mark.parametrize("field,value", [("schema_version", 2), ("engine", {"engine_id": "C:\\Python"}),
                                        ("deployment", None), ("task", {"bad": "signature"})])
def test_common_registry_metadata_rejects_incoherent_requirements(field, value):
    payload = package_payload(b"weights")
    metadata = dict(schema_version=1, source_type="external", engine=dict(engine_id="local_nnunet", backend_id="nnunet.v2"),
                    deployment=dict(strategy="single_fold", folds=[0]))
    metadata[field] = value
    payload["extensions"][REGISTRY_NAMESPACE] = metadata
    with pytest.raises(ValueError):
        ModelPackage.from_dict(payload)


def test_results_candidate_ui_registry_draft_handoff_and_models_details(app, tmp_path, monkeypatch):  # noqa: F811
    state, execution, engine, results, registry = completed(tmp_path)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: pytest.fail(str(a[-1])))
    monkeypatch.setattr("piriview.ui.ai_experiment_results.run_batch_task", lambda parent, message, operation, **kw: operation(Event()))
    dialog = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
    try:
        assert dialog.results_view.table.rowCount() == 2
        assert "0.8500" in dialog.results_view.summary.text()
        view = dialog.candidate_view
        view.strategy.setCurrentIndex(view.strategy.findData("single_fold"))
        view.folds.item(1).setCheckState(Qt.CheckState.Checked)
        for key, text in dict(name="UI model", version="1", authors="Test author", intended_use="Synthetic testing").items():
            view.fields[key].setText(text)
        assert view.add.isEnabled(), view.readiness.text()
        context, _ = results.inspect(state)
        assert results.draft(context)["fields"]["name"] == "UI model"
        assert results.draft(context)["selected"] == [1]
        dialog.results_view.table.selectRow(1)
        dialog.results_view.show_log()
        assert dialog.tabs.currentWidget() is dialog.run_view
        assert dialog.run_view.fold_table.currentRow() == 1
        assert "Fold 1" in dialog.run_view.live_log.toPlainText()
        view.register()
        assert not view.add.isEnabled()
        manager = AIModelManagerDialog(registry, "test")
        try:
            assert manager.table.rowCount() == 1
            manager.table.selectRow(0)
            assert manager.table.item(0, 6).text() == "Local nnU-Net · 3D Full Resolution"
            assert "→" in manager.table.item(0, 7).text()
            assert "org.piriview.model" in manager.raw_registry.toPlainText()
            assert "Configuration fingerprint" in manager.technical_details.toPlainText()
            assert "Folds used: 1" in manager.details.toPlainText()
            assert '"deployment"' not in manager.details.toPlainText()
        finally:
            manager.deleteLater()
    finally:
        dialog.deleteLater()
        app.processEvents()
        execution.shutdown()


def test_missing_changed_support_or_checkpoint_never_enters_candidate(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        bundle = results.candidate(state, context, report, draft)
        bundle.sources["plans"].unlink()
        with pytest.raises(ValueError, match="metadata|Completed"):
            results.candidate(state, context, report, draft)
        # Mutating the final checkpoint invalidates its ownership/hash evidence.
        bundle.sources["checkpoint"].write_bytes(b"invalid model")
        context, report = results.inspect(state)
        assert not report["folds"][0]["model_available"]
        with pytest.raises(ValueError, match="Completed"):
            results.candidate(state, context, report, draft)
        assert not registry.list_entries()
    finally:
        execution.shutdown()


def test_busy_execution_blocks_handoff_and_preserves_configuration(tmp_path, monkeypatch):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        draft = ready_draft(results, context)
        before = state.configuration.to_dict()
        monkeypatch.setattr(execution, "busy", lambda: True)
        with pytest.raises(ValueError, match="cleanup"):
            results.register(state, draft)
        assert state.configuration.to_dict() == before and not registry.list_entries()
        monkeypatch.setattr(execution, "busy", lambda: False)
    finally:
        execution.shutdown()


@pytest.mark.parametrize("strategy", ["single_split", "custom"])
def test_single_and_custom_results_keep_coverage_semantics_and_registration(tmp_path, strategy):
    from piriview.ai.contracts.folds import PartitionStrategy
    state, execution, engine, results, registry = completed(tmp_path, strategy=PartitionStrategy(strategy))
    try:
        context, report = results.inspect(state)
        assert report["partition_strategy"] == strategy
        assert report["completed"] == (1 if strategy == "single_split" else 2)
        assert "Single" in report["coverage"] if strategy == "single_split" else "not pooled" in report["coverage"]
        entry = results.register(state, ready_draft(results, context))
        metadata = registry.load_record(entry.install_id).registry_metadata
        assert metadata.details["training"]["fold_plan"]["strategy"] == strategy
        assert metadata.details["deployment"]["folds"] == (0,)
    finally:
        execution.shutdown()


def test_cancellation_after_copy_before_publish_does_not_register(tmp_path, monkeypatch):
    from piriview.ai.registry import service as registry_service
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        draft = ready_draft(results, context)
        cancel = Event()
        original = registry_service._flush_directory_tree
        def stop_after_copy(root):
            original(root)
            cancel.set()
        monkeypatch.setattr(registry_service, "_flush_directory_tree", stop_after_copy)
        with pytest.raises(RegistryError, match="before publication"):
            results.register(state, draft, cancel)
        assert not registry.list_entries()
        assert not list(registry.packages_root.iterdir())
    finally:
        execution.shutdown()


def test_registered_logical_engine_requirement_reaches_owned_model_runtime(model_service):  # noqa: F811
    from test_ai_runtime import wait as runtime_wait
    service, registry, old_entry, old_review = model_service
    original = registry.load_record(old_entry.install_id)
    payload = original.to_dict()
    payload["model_version"] = "2"
    payload["extensions"][REGISTRY_NAMESPACE] = dict(schema_version=1, source_type="piriview_trained",
        engine=dict(engine_id="local_nnunet", backend_id="nnunet.v2", version="2.8.1"),
        deployment=dict(strategy="single_fold", folds=[0]))
    sources = {a.artifact_id: registry.resolve_artifact(old_entry.install_id, a.artifact_id)
               for c in original.components for a in c.artifacts}
    entry = registry.register_package(ModelPackage.from_dict(payload), sources)
    review = review_model(registry, entry.install_id, "segment")
    assert review.description["engine_id"] == "local_nnunet"
    job = service.submit_model(registry, review, trusted=True, expected_config=service.configuration())
    assert runtime_wait(service, job).state == "succeeded"


def test_receipt_failure_reports_successful_independent_registration(tmp_path, monkeypatch):
    from piriview.ai.experiments.results import RegisteredModelReceiptError
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        draft = ready_draft(results, context)
        original_save = results.save_draft
        def failed_receipt(context, value):
            if value.get("registered"):
                raise OSError("Synthetic source receipt failure")
            original_save(context, value)
        monkeypatch.setattr(results, "save_draft", failed_receipt)
        with pytest.raises(RegisteredModelReceiptError) as error:
            results.register(state, draft)
        assert registry.get_entry(error.value.entry.install_id).managed_path.is_dir()
        assert "model is registered" in str(error.value)
    finally:
        execution.shutdown()


def test_all_folds_default_and_explicit_subset_preserve_validation(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = results.draft(context)
        assert draft['strategy'] == 'all_folds' and draft['selected'] == [0, 1]
        assert draft['fields']['name'] == state.selected_experiment.name
        assert draft['fields']['version'] == '1.0.0'
        draft['fields'].update(authors='Synthetic author', intended_use='Synthetic use')
        bundle = results.candidate(state, context, report, draft)
        assert bundle.configuration['ensemble'] == 'nnunet_mean_logits'
        assert bundle.components[0].adapter.settings['folds'] == ('0', '1')
        assert {a.path for a in bundle.components[0].artifacts} == {
            'plans.json', 'dataset.json', 'fold_0/checkpoint_final.pth', 'fold_1/checkpoint_final.pth'}
        baseline = report['aggregate']
        draft['strategy'], draft['selected'] = 'selected_folds', [1]
        results.save_draft(context, draft)
        package = results.package(state, context, report, draft, results.candidate(state, context, report, draft))
        assert package.registry_metadata.details['deployment']['folds'] == (1,)
        assert package.registry_metadata.details['validation']['aggregate']['Dice']['count'] == 2
        assert results.inspect(state)[1]['aggregate'] == baseline
        assert results.draft(context)['strategy'] == 'selected_folds'
        assert results.draft(context)['selected'] == [1]
    finally:
        execution.shutdown()


def test_incomplete_plan_requires_explicit_subset_and_all_folds_fails(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path, failing=1)
    try:
        context, report = results.inspect(state)
        draft = results.draft(context)
        assert draft['strategy'] == 'all_folds' and draft['selected'] == []
        draft['selected'] = [0]
        with pytest.raises(ValueError, match='every planned'):
            results.candidate(state, context, report, draft)
        draft['strategy'] = 'selected_folds'
        assert results.candidate(state, context, report, draft).configuration['folds'] == [0]
        draft['selected'] = [0, 1]
        with pytest.raises(ValueError, match='Completed'):
            results.candidate(state, context, report, draft)
    finally:
        execution.shutdown()


def test_each_ensemble_fold_revalidated_and_incompatible_plans_rejected(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = results.draft(context)
        bundle = results.candidate(state, context, report, draft)
        second = bundle.sources['checkpoint-1']
        metadata_path = second.parent.parent / 'plans.json'
        plans = json.loads(metadata_path.read_text())
        plans['changed_configuration'] = True
        metadata_path.write_text(json.dumps(plans))
        with pytest.raises(ValueError, match='incompatible'):
            results.candidate(state, context, report, draft)
        plans.pop('changed_configuration')
        metadata_path.write_text(json.dumps(plans))
        assert results.candidate(state, context, report, draft)
        second.write_bytes(b'changed selected checkpoint')
        with pytest.raises(ValueError, match='verified'):
            results.candidate(state, context, report, draft)
        context, report = results.inspect(state)
        assert not report['folds'][1]['model_available']
    finally:
        execution.shutdown()


def test_save_only_package_and_registration_use_identical_schema_and_digest(tmp_path):
    import hashlib
    from piriview.ai.contracts import decode_record, record_digest
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = results.draft(context)
        draft['fields'].update(authors='Synthetic author', intended_use='Testing', contact='test@example.invalid',
                               intended_setting='Research', inclusion_criteria='Synthetic', exclusion_criteria='None')
        path = results.save_model(state, draft, tmp_path / 'saved.pirimodel')
        assert not registry.list_entries()
        package = decode_record((path / 'model.json').read_bytes())
        assert package.registry_metadata.engine_id == 'local_nnunet'
        assert package.registry_metadata.details['identity']['finalized_at']
        assert package.registry_metadata.details['artifacts']['model_fingerprint']
        assert package.registry_metadata.details['training']['actual_devices']
        assert len(package.registry_metadata.details['software']['per_fold_runtime']) == 2
        assert package.publisher_card.details['contact'] == 'test@example.invalid'
        text = (path / 'model.json').read_text()
        assert str(tmp_path) not in text and 'python.exe' not in text
        for component in package.components:
            for artifact in component.artifacts:
                content = (path / artifact.path).read_bytes()
                assert len(content) == artifact.size_bytes
                assert hashlib.sha256(content).hexdigest() == artifact.sha256
        assert results.draft(context)['saved']['package_sha256'] == record_digest(package)
        entry = results.register(state, results.draft(context))
        assert registry.load_record(entry.install_id) == package
        assert entry.package_sha256 == record_digest(package)
        deleted = state.delete_experiment()
        cleanup_experiment(state, deleted)
        assert decode_record((path / 'model.json').read_bytes()) == package
        relocated = tmp_path / 'second-pc'
        import shutil
        shutil.copytree(path, relocated)
        second_registry = LocalModelRegistry(tmp_path / 'second-app')
        second_entry = second_registry.install(relocated)
        assert second_registry.load_record(second_entry.install_id) == package
        assert review_model(second_registry, second_entry.install_id, 'model').description['engine_id'] == 'local_nnunet'
    finally:
        execution.shutdown()


def test_saved_package_survives_experiment_receipt_write_failure(tmp_path, monkeypatch):
    from piriview.ai.contracts import decode_record
    from piriview.ai.experiments.results import SavedModelReceiptError
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        draft = ready_draft(results, context)
        save = results.save_draft
        def failing_receipt(context, value):
            if value.get('saved'):
                raise OSError('Receipt disk unavailable')
            save(context, value)
        monkeypatch.setattr(results, 'save_draft', failing_receipt)
        folder = tmp_path / 'durable.pirimodel'
        with pytest.raises(SavedModelReceiptError, match='model package is saved') as error:
            results.save_model(state, draft, folder)
        assert error.value.path == folder
        package = decode_record((folder / 'model.json').read_bytes())
        assert package.display_name == draft['fields']['name']
        assert registry.inspect_import(folder).installable
        assert not registry.list_entries()
        assert results.draft(context)['saved'] is None
    finally:
        execution.shutdown()


def test_save_model_without_local_catalogue_and_cancelled_export(tmp_path):
    from threading import Event
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        results.registry = None
        cancel = Event()
        cancel.set()
        with pytest.raises(RegistryError, match='cancelled'):
            results.save_model(state, draft, tmp_path / 'cancelled', cancel)
        assert not (tmp_path / 'cancelled').exists()
        assert not list(tmp_path.glob('.piriview-package-*'))
        folder = results.save_model(state, draft, tmp_path / 'independent')
        assert (folder / 'model.json').is_file() and not registry.list_entries()
        with pytest.raises(RegistryError, match='nonexistent'):
            results.save_model(state, draft, folder)
    finally:
        execution.shutdown()


def test_registry_sections_visible_prefill_semantic_draft_reopen_and_export(app, tmp_path, monkeypatch):  # noqa: F811
    from PySide6.QtWidgets import QFileDialog
    state, execution, engine, results, registry = completed(tmp_path)
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a: pytest.fail(str(a[-1])))
    monkeypatch.setattr('piriview.ui.ai_experiment_results.run_batch_task', lambda parent, message, operation, **kw: operation(Event()))
    dialog = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
    reopened = None
    try:
        view = dialog.candidate_view
        assert len(view.sections) == 15
        assert all(section.isChecked() for title, section in view.sections.items() if title != 'License / source')
        assert not view.sections['License / source'].isChecked()
        assert view.strategy.currentData() == 'all_folds'
        assert 'Technical registry information complete' in view.readiness.text()
        assert 'Local nnU-Net' in view.technical_fields['engine'].toPlainText()
        assert 'SHA-256' in view.details.toPlainText()
        assert '3D Full Resolution' in view.technical_fields['training'].toPlainText()
        assert not view.raw_registry.toPlainText()
        view.details_button.setChecked(True)
        view.details_panel.setCurrentWidget(view.raw_registry)
        assert 'configurations' in view.raw_registry.toPlainText()
        assert 'Method: nnU-Net multi-fold ensemble' in view.summary.text()
        assert 'One final prediction per declared output' in view.summary.text()
        assert all('"' not in field.toPlainText() for field in view.technical_fields.values())
        view.details_button.setChecked(True)
        assert view.details_panel.tabText(1) == 'Raw registry data'
        assert view.fields['name'].text() == state.selected_experiment.name
        view.fields['contact'].setText('test@example.invalid')
        view.strategy.setCurrentIndex(view.strategy.findData('selected_folds'))
        view.folds.item(0).setCheckState(Qt.CheckState.Unchecked)
        dialog.tabs.setCurrentWidget(dialog.results_view)
        dialog.tabs.setCurrentWidget(view)
        reopened = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
        view = reopened.candidate_view
        assert view.fields['contact'].text() == 'test@example.invalid'
        assert view._draft['selected'] == [1]
        assert view.strategy.currentData() == 'selected_folds'
        view.fields['authors'].setText('Synthetic author')
        view.fields['intended_use'].setText('Synthetic testing')
        assert view.save.isEnabled() and view.add.isEnabled()
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(tmp_path / 'ui-save.pirimodel'), ''))
        view.save_model()
        assert (tmp_path / 'ui-save.pirimodel' / 'model.json').is_file()
        assert not registry.list_entries()
        view.register()
        assert len(registry.list_entries()) == 1
    finally:
        if reopened:
            reopened.deleteLater()
        dialog.deleteLater()
        app.processEvents()
        execution.shutdown()


def test_schema_one_partial_draft_migrates_without_losing_manual_information(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, _ = results.inspect(state)
        legacy = dict(schema_version=1, identity=context.identity, strategy='single_fold', selected=[1],
                      fields={k: '' for k in ('name', 'version', 'description', 'training_population', 'intended_population',
                          'intended_use', 'limitations', 'inclusion_exclusion', 'authors', 'institution', 'notes', 'license', 'source')},
                      registered=None)
        legacy['fields']['description'] = 'Partially completed original registry'
        (context.root / 'candidate.json').write_text(json.dumps(legacy))
        draft = results.draft(context)
        assert draft['schema_version'] == 4 and draft['selected'] == [1]
        assert draft['fields']['description'] == legacy['fields']['description']
        assert draft['fields']['contact'] == ''
    finally:
        execution.shutdown()


@pytest.mark.parametrize('fault', [None, 'wrong_fold', 'different_axes', 'nonfinite'])
def test_multifold_owned_worker_stages_checks_and_qualifies_every_checkpoint(tmp_path, monkeypatch, fault):
    import sys
    from contextlib import nullcontext
    from types import ModuleType, SimpleNamespace
    from piriview.ai.runtime import model_worker
    from piriview.ai.runtime.qualification import stage_model
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = results.draft(context)
        draft['fields'].update(authors='Synthetic author', intended_use='Testing')
        entry = results.register(state, draft)
        review = review_model(registry, entry.install_id, 'model')
        component = review.description['component']
        stage = tmp_path / 'staged-model'
        stage.mkdir()
        stage_model(registry, review, stage, Event())
        assert (stage / 'checkpoint_fold_0').is_file() and (stage / 'checkpoint_fold_1').is_file()
        assert not (stage / 'checkpoint').exists()
        plans = json.loads((stage / 'plans').read_text())
        dataset = json.loads((stage / 'dataset_metadata').read_text())
        loads, forwards, initialization = [], [], []
        device = SimpleNamespace(type='cpu', index=None)
        class Tensor:
            def __init__(self, valid=True):
                self.shape, self.device, self.valid = (1, 2, 8, 8, 8), device, valid
        class Network:
            def to(self, value): return self
            def eval(self): return self
            def load_state_dict(self, weights, strict):
                assert strict is True
                self.fold = weights['fold']
            def __call__(self, value):
                forwards.append(self.fold)
                return Tensor(not (fault == 'nonfinite' and self.fold == 1))
        def load(name, **kwargs):
            loads.append(name)
            fold = int(name.rsplit('_', 1)[-1])
            return dict(trainer_name='nnUNetTrainer', init_args=dict(configuration='3d_fullres',
                        fold=0 if fault == 'wrong_fold' and fold == 1 else fold, plans=plans, dataset_json=dataset),
                        inference_allowed_mirroring_axes=[0] if fault == 'different_axes' and fold == 1 else None,
                        network_weights={'fold': fold})
        torch = ModuleType('torch')
        torch.load, torch.device, torch.Tensor = load, lambda name: device, Tensor
        torch.set_num_threads, torch.inference_mode = lambda count: None, nullcontext
        torch.zeros, torch.float32 = lambda *a, **kw: None, 'float32'
        torch.version = SimpleNamespace(cuda=None)
        torch.backends = SimpleNamespace(cudnn=SimpleNamespace(version=lambda: None))
        torch.isfinite = lambda t: SimpleNamespace(all=lambda: SimpleNamespace(item=lambda: t.valid))
        monkeypatch.setitem(sys.modules, 'torch', torch)
        monkeypatch.setattr(model_worker, 'build_network', lambda *a: Network())
        predictor_module = ModuleType('nnunetv2.inference.predict_from_raw_data')
        class Predictor:
            def __init__(self, **kw): pass
            def manual_initialization(self, network, manager, configuration, parameters, *args):
                initialization.append(parameters)
        predictor_module.nnUNetPredictor = Predictor
        manager_module = ModuleType('nnunetv2.utilities.plans_handling.plans_handler')
        class PlansManager:
            def __init__(self, value): pass
            def get_configuration(self, name): return None
        manager_module.PlansManager = PlansManager
        monkeypatch.setitem(sys.modules, predictor_module.__name__, predictor_module)
        monkeypatch.setitem(sys.modules, manager_module.__name__, manager_module)
        monkeypatch.chdir(stage)
        if fault:
            with pytest.raises(ValueError, match='fold|mirroring|nonfinite'):
                model_worker.smoke(component, 'cpu')
        else:
            evidence = model_worker.smoke(component, 'cpu')
            assert loads == ['checkpoint_fold_0', 'checkpoint_fold_1']
            assert forwards == [0, 1]
            assert initialization == [[{'fold': 0}, {'fold': 1}]]
            assert evidence['finite'] is True
            (stage / 'checkpoint_fold_1').write_bytes(b'corrupt after qualification')
            with pytest.raises(ValueError, match='changed'):
                model_worker.verify_artifacts(component)
    finally:
        execution.shutdown()


def test_population_summary_uses_recorded_fields_without_inventing_population():
    from types import SimpleNamespace
    from piriview.ai.experiments.results import population_summary
    fields = lambda age, center: [dict(field_id='age', name='Age', kind='scalar', unit='year', value=age),
                                 dict(field_id='center', name='Center', kind='category', value=center),
                                 dict(field_id='private', name='Free text', kind='text', value='do not export')]
    snapshot = SimpleNamespace(cases=[SimpleNamespace(case_id='a'), SimpleNamespace(case_id='b')],
                               metadata={'cases': [dict(case_fields=fields(40, 'Site A')), dict(case_fields=fields(60, 'Site B'))]})
    result = population_summary(snapshot, {'a', 'b'})
    assert result['case_count'] == 2
    assert result['case_field_summary']['age']['mean'] == 50
    assert result['case_field_summary']['center']['counts'] == {'Site A': 1, 'Site B': 1}
    assert 'private' not in result['case_field_summary'] and 'description' not in result


def test_common_registry_rejects_forged_artifact_summary(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        package = results.package(state, context, report, draft, results.candidate(state, context, report, draft))
        value = package.to_dict()
        value['extensions'][REGISTRY_NAMESPACE]['artifacts']['model_fingerprint'] = 'a' * 64
        with pytest.raises(ValueError, match='fingerprint'):
            ModelPackage.from_dict(value)
        value = package.to_dict()
        value['extensions'][REGISTRY_NAMESPACE]['artifacts']['files'].pop()
        with pytest.raises(ValueError, match='artifact metadata'):
            ModelPackage.from_dict(value)
    finally:
        execution.shutdown()


def test_portable_model_details_reports_missing_logical_engine(app, tmp_path):  # noqa: F811
    from piriview.ai.runtime import RuntimeJobService
    state, execution, engine, results, registry = completed(tmp_path)
    runtime = RuntimeJobService(tmp_path / 'clean-runtime', 'portable-reviewer')
    manager = None
    try:
        context, _ = results.inspect(state)
        results.register(state, ready_draft(results, context))
        manager = AIModelManagerDialog(registry, 'portable-reviewer', runtime_service=runtime)
        manager.table.selectRow(0)
        assert 'Required engine: Local nnU-Net (local_nnunet)' in manager.details.toPlainText()
        assert 'Status: Not installed' in manager.details.toPlainText()
        assert 'AI → AI Engines' in manager.details.toPlainText()
    finally:
        if manager:
            manager.deleteLater()
            app.processEvents()
        runtime.shutdown()
        execution.shutdown()


@pytest.mark.parametrize('port,expected', [
    ({'kind': 'image', 'name': 'image', 'channels': [{'name': 'CT'}]}, 'CT image — 1 channel'),
    ({'kind': 'labelmap', 'name': 'segmentation', 'labels': [{'name': 'Background', 'value': 0}, {'name': 'Aorta', 'value': 1}]}, 'Aorta segmentation'),
    ({'kind': 'category', 'name': 'Sex', 'classes': ['F', 'M']}, 'Sex — categorical case field (F, M)'),
    ({'kind': 'scalar', 'name': 'Maximum diameter', 'unit': 'mm'}, 'Maximum diameter — scalar case field (mm)'),
    ({'kind': 'category', 'name': 'Flag', 'target_definition': 'boolean'}, 'Flag — boolean case field'),
])
def test_readable_typed_ports_preserve_descriptors(port, expected):
    from copy import deepcopy
    from piriview.ai.registry_presentation import port_text
    before = deepcopy(port)
    assert port_text(port) == expected
    assert port == before


def test_readable_registry_formats_known_settings_and_unknowns_without_json():
    from piriview.ai.registry_presentation import registry_section, registry_text
    metadata = dict(preprocessing=dict(spacing=[2.5, 1.5, 1.5], normalization={'0': 'Z-score'},
                                       plans={'secret_hash': 'technical only'}),
                    training=dict(parameters=dict(configuration='3d_fullres', epochs=200, batch_size=1),
                                  requested_device_mode='automatic', actual_devices={'0': 'CUDA'},
                                  fold_plan=dict(strategy='kfold'), trainer='nnUNetTrainer'),
                    task=dict(assignments=[dict(role='input', variable=dict(name='Age', kind='case_field', value_type='scalar'))]),
                    deployment=dict(folds=[0, 2, 4], strategy='selected_folds',
                                    method=dict(name='Provider-defined inference', output_policy='final_per_declared_output')))
    assert 'Spacing: 2.5 × 1.5 × 1.5 mm' in registry_section(metadata, 'preprocessing')
    assert '3D Full Resolution' in registry_section(metadata, 'training')
    assert 'Configured epochs: 200' in registry_section(metadata, 'training')
    assert 'K-fold cross-validation' in registry_section(metadata, 'training')
    assert 'Age — scalar case field' in registry_section(metadata, 'task_io')
    assert 'Folds used: 0, 2, 4' in registry_section(metadata, 'deployment')
    assert 'Provider-defined inference' in registry_section(metadata, 'deployment')
    assert 'technical only' not in registry_text(metadata)
    assert 'technical only' in registry_text(metadata, technical=True)
    assert '{' not in registry_text(metadata)
    assert 'Unknown' in registry_section({}, 'engine')


def test_multifold_package_is_one_model_with_one_final_segmentation(app, tmp_path):  # noqa: F811
    from piriview.ai.contracts import decode_record
    state, execution, engine, results, registry = completed(tmp_path)
    manager = None
    try:
        context, report = results.inspect(state)
        baseline = json.dumps(report, sort_keys=True)
        draft = results.draft(context)
        draft['fields'].update(authors='Synthetic author', intended_use='Synthetic use')
        bundle = results.candidate(state, context, report, draft)
        assert bundle.configuration['engine_id'] == engine.descriptor.engine_id
        method = bundle.configuration['method']
        assert method['id'] == 'nnunet.v2.multifold'
        assert method['output_policy'] == 'final_per_declared_output'
        assert method['metadata']['combination'] == 'mean_prediction_logits'
        folder = results.save_model(state, draft, tmp_path / 'multi.pirimodel')
        saved = decode_record((folder / 'model.json').read_bytes())
        entry = results.register(state, results.draft(context))
        installed = registry.load_record(entry.install_id)
        assert saved == installed
        assert len(installed.components) == 1
        assert len(installed.components[0].outputs) == 1
        assert installed.components[0].outputs[0].kind.value == 'labelmap'
        assert installed.registry_metadata.details['deployment']['method']['id'] == method['id']
        assert installed.registry_metadata.details['deployment']['folds'] == (0, 1)
        assert len(registry.list_entries()) == 1
        manager = AIModelManagerDialog(registry, 'test')
        manager.table.selectRow(0)
        assert manager.table.rowCount() == 1
        assert 'nnU-Net multi-fold ensemble' in manager.details.toPlainText()
        assert 'One final prediction per declared output' in manager.details.toPlainText()
        assert 'Outputs: Lesion segmentation' in manager.details.toPlainText()
        from piriview.ai.runtime.model_worker import validate_deployment
        review = review_model(registry, entry.install_id, 'model')
        assert review.description['deployment'] == thaw_json(installed.registry_metadata.details['deployment'])
        validate_deployment(review.description)
        changed = review.description
        changed['deployment']['folds'] = [0]
        with pytest.raises(ValueError, match='deployment folds differ'):
            validate_deployment(changed)
        changed = review.description
        changed['deployment']['method']['id'] = 'generic.weight_average'
        with pytest.raises(ValueError, match='Unsupported nnU-Net deployment method'):
            validate_deployment(changed)
        changed = review.description
        changed['deployment']['method']['metadata']['combination'] = 'average_weights'
        with pytest.raises(ValueError, match='combination metadata differs'):
            validate_deployment(changed)
        assert '"folds"' not in manager.details.toPlainText()
        for strategy, selected in [('selected_folds', [1]), ('single_fold', [0])]:
            draft['strategy'], draft['selected'] = strategy, selected
            results.save_draft(context, draft)
            other = results.candidate(state, context, report, draft)
            assert other.configuration['folds'] == selected
            assert other.configuration['method']['id'] == 'nnunet.v2.single_fold'
            assert results.draft(context)['selected'] == selected
            assert json.dumps(results.inspect(state)[1], sort_keys=True) == baseline
    finally:
        if manager:
            manager.deleteLater()
            app.processEvents()
        execution.shutdown()


def test_future_multioutput_registry_does_not_multiply_outputs_by_fold():
    payload = package_payload(b'weights')
    payload['components'][0]['outputs'] += [
        dict(name='category', kind='category', required=True, spatial_dimensions=None, classes=['A', 'B']),
        dict(name='diameter', kind='scalar', required=True, spatial_dimensions=None, quantity='length', unit='mm')]
    payload['extensions'][REGISTRY_NAMESPACE] = dict(
        schema_version=1, source_type='external', engine=dict(engine_id='future_engine', backend_id='nnunet.v2'),
        deployment=dict(engine_id='future_engine', strategy='selected_folds', folds=[0, 2, 4],
                        method=dict(id='future_engine.combination', name='Engine-defined combination',
                                    output_policy='final_per_declared_output', metadata={'provider_option': 'example'})))
    package = ModelPackage.from_dict(payload)
    assert len(package.components) == 1 and len(package.components[0].outputs) == 3
    assert ModelPackage.from_dict(package.to_dict()) == package
    assert package.registry_metadata.details['deployment']['method']['id'] == 'future_engine.combination'
    payload['extensions'][REGISTRY_NAMESPACE]['deployment']['method']['output_policy'] = 'per_fold'
    with pytest.raises(ValueError, match='one final prediction'):
        ModelPackage.from_dict(payload)
    payload['extensions'][REGISTRY_NAMESPACE]['deployment']['method']['output_policy'] = 'final_per_declared_output'
    payload['extensions'][REGISTRY_NAMESPACE]['deployment']['engine_id'] = 'other_engine'
    with pytest.raises(ValueError, match='match the registry engine'):
        ModelPackage.from_dict(payload)


def test_readable_logical_inputs_preserve_exact_transport_descriptor():
    from copy import deepcopy
    from piriview.ai.registry_presentation import io_rows
    metadata = dict(task=dict(assignments=[dict(role='input', variable=dict(name='CT', kind='image'))]),
                    typed_io=[dict(inputs=[dict(name='image', kind='image', channels=[dict(name='PiriViewZScore_CT')])], outputs=[])])
    before = deepcopy(metadata)
    assert 'Inputs: CT image — 1 channel' in io_rows(metadata)
    assert metadata == before


def test_registry_rejects_logical_signature_disagreement(tmp_path):
    state, execution, engine, results, registry = completed(tmp_path)
    try:
        context, report = results.inspect(state)
        draft = ready_draft(results, context)
        package = results.package(state, context, report, draft, results.candidate(state, context, report, draft))
        payload = package.to_dict()
        payload['extensions'][REGISTRY_NAMESPACE]['typed_io'][0]['outputs'] *= 2
        with pytest.raises(ValueError, match='logical component signatures'):
            ModelPackage.from_dict(payload)
    finally:
        execution.shutdown()
