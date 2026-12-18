"""TRAIN-04 contracts, actual mask comparisons, deployment and inference order."""
from dataclasses import replace
from threading import Event
from unittest.mock import Mock
import json

import nibabel as nib
import numpy as np
import pytest
from PySide6.QtCore import Qt, QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication

from piriview.ai.contracts import ModelPackage, decode_record, record_digest
from piriview.ai.contracts.package import PortSpec
from piriview.ai.postprocessing import (
    FEATURE, PostprocessingOperation, PostprocessingRecipe, apply_array, apply_prediction,
)
from piriview.ai.execution.geometry import SpatialData
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime.qualification import review_model
from piriview.ai.registry import RegistryError
from piriview.core.snapshots import immutable_array
from piriview.core.provenance import Attribution, UserIdentity
from piriview.ui.ai_experiment import AIExperimentDialog
from piriview.ui.ai_postprocessing import PostprocessingDialog
from piriview.ui.ai_models import AIModelManagerDialog
from test_train_02h import completed, ready_draft
from test_ai_prediction import prediction_service, PredictionProcess, source  # noqa: F401
from test_ai_runtime import wait


@pytest.fixture(scope="session")
def app():
    # Keep the native application alive through all modules that reuse it. Flush
    # pending widget destruction while Python signal owners are still available.
    application = QApplication.instance() or QApplication([])
    yield application
    for widget in application.topLevelWidgets():
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    application.processEvents()


def dispose(widget, app):
    """Flush owned widget destruction before a module-scoped QApplication exits."""
    widget.close()
    widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def output(name="segmentation", dimensions=3):
    return PortSpec.from_dict(dict(name=name, kind="labelmap", spatial_dimensions=dimensions, required=True,
        labels=[dict(value=0, name="background"), dict(value=1, name="Aorta"),
                dict(value=2, name="Thrombus"), dict(value=255, name="ignore")]), "/outputs/0")


def recipe(name="segmentation", labels=(1,)):
    return PostprocessingRecipe((PostprocessingOperation(name, labels),))


def mask(shape=(5, 7, 9)):
    values = np.zeros(shape, np.int16)
    values[1:3, 1:3, 1:3] = 1
    values[-1, -1, -1] = 1
    values[0, 0, 0] = 2
    values[0, 0, 1] = 255
    values[0, 0, 2] = -1
    return values


@pytest.mark.parametrize("configured", [PostprocessingRecipe(), recipe(),
    PostprocessingRecipe((PostprocessingOperation("second", (1, 2), enabled=False),))])
def test_recipe_round_trip_target_and_identity(configured):
    restored = PostprocessingRecipe.from_dict(json.loads(json.dumps(configured.to_dict())))
    assert restored == configured and restored.fingerprint == configured.fingerprint
    assert PostprocessingRecipe.from_dict(None) == PostprocessingRecipe()
    if configured.operations:
        assert restored.operations[0].output == configured.operations[0].output
        assert restored.operations[0].labels == configured.operations[0].labels


def test_fingerprint_changes_on_behavior_not_display_names():
    first = recipe()
    assert first.fingerprint != recipe(labels=(2,)).fingerprint
    assert first.fingerprint != recipe(name="second").fingerprint
    assert first.fingerprint != PostprocessingRecipe((replace(first.operations[0], enabled=False),)).fingerprint
    two = PostprocessingRecipe((first.operations[0], PostprocessingOperation("second", (2,))))
    assert two.fingerprint != PostprocessingRecipe(tuple(reversed(two.operations))).fingerprint


@pytest.mark.parametrize("change", [dict(version=2), dict(operation_id="unknown"),
    dict(parameters={"connectivity": "full"}), dict(labels=(0,)), dict(enabled=1)])
def test_unsupported_operation_parameters_and_labels_fail_closed(change):
    with pytest.raises((ValueError, TypeError)):
        replace(recipe().operations[0], **change)


@pytest.mark.parametrize("labels", [(255,), (42,)])
def test_recipe_rejects_ignore_or_missing_label(labels):
    with pytest.raises(ValueError, match="protected|missing"):
        recipe(labels=labels).validate_outputs((output(),))


def test_output_targeting_and_nonsegmentation_exclusion():
    recipe("second").validate_outputs((output(), output("second")))
    with pytest.raises(ValueError, match="missing"):
        recipe("second").validate_outputs((output(),))
    category = PortSpec.from_dict(dict(name="category", kind="category", required=True,
                                     spatial_dimensions=None, classes=["yes", "no"]), "/output")
    with pytest.raises(ValueError, match="incompatible"):
        recipe("category").validate_outputs((category,))


def test_lcc_multilabel_ignore_geometry_and_determinism():
    raw = mask()
    saved = raw.copy()
    final = apply_array(raw, recipe(), "segmentation")
    assert np.count_nonzero(final == 1) == 8 and final[-1, -1, -1] == 0
    assert np.array_equal(final[raw != 1], raw[raw != 1])
    assert set(np.unique(final)) <= set(np.unique(raw))
    assert final.shape == raw.shape and final.dtype == raw.dtype
    assert np.array_equal(raw, saved) and not np.shares_memory(final, raw)
    assert np.array_equal(final, apply_array(raw, recipe(), "segmentation"))
    assert np.array_equal(raw, apply_array(raw, recipe(), "other"))


@pytest.mark.parametrize("dimensions", [2, 3])
def test_face_connectivity_and_first_raster_equal_size_ties(dimensions):
    raw = np.zeros((4,) * dimensions, np.uint16)
    raw[(0,) * dimensions] = raw[(1,) * dimensions] = 1
    final = apply_array(raw, recipe(), "segmentation")
    assert final[(0,) * dimensions] == 1 and np.count_nonzero(final) == 1


def test_selected_labels_are_not_merged_and_empty_masks_remain_empty():
    raw = np.zeros((5, 7), np.uint8)
    raw[0, :3], raw[-1, -1] = 1, 1
    raw[1, :2], raw[-1, -2] = 2, 2
    final = apply_array(raw, recipe(labels=(1, 2)), "segmentation")
    assert np.count_nonzero(final == 1) == 3 and np.count_nonzero(final == 2) == 2
    assert not np.any(apply_array(np.zeros_like(raw), recipe(), "segmentation"))


@pytest.mark.parametrize("values", [np.zeros((2, 2, 2), float), np.zeros((2,), np.uint8)])
def test_invalid_segmentation_data_rejected(values):
    with pytest.raises(ValueError, match="integer segmentation"):
        apply_array(values, recipe(), "segmentation")


def test_cancel_does_not_modify_raw_prediction():
    raw = mask()
    before = raw.copy()
    event = Event(); event.set()
    with pytest.raises(ValueError, match="cancel"):
        apply_array(raw, recipe(), "segmentation", event)
    assert np.array_equal(raw, before)


@pytest.fixture
def candidate(tmp_path):
    value = completed(tmp_path)
    try:
        yield value
    finally:
        value[1].shutdown()


def configure(candidate):
    state, execution, engine, service, registry = candidate
    context, report = service.inspect(state)
    draft = ready_draft(service, context)
    draft = service.save_postprocessing(state, context, draft, recipe())
    return context, draft


def native_predictions(candidate):
    state, execution, engine, service, _ = candidate
    context = execution.results_context(state)
    pairs = engine.validation_prediction_pairs(state.dataset, context.folds)
    affine = np.array([[.8, 0, 0, 11], [0, .9, 0, -8], [0, 0, 2., 51], [0, 0, 0, 1.]])
    reference = np.zeros((7, 7, 7), np.uint16)
    reference[1:3, 1:3, 1:3] = 1
    raw = reference.copy(); raw[-1, -1, -1] = 1
    for pair in pairs:
        for path, values in ((pair.prediction, raw), (pair.reference, reference)):
            path.parent.mkdir(parents=True, exist_ok=True)
            image = nib.Nifti1Image(values, affine)
            image.header.set_xyzt_units("mm")
            nib.save(image, path)
    return pairs


def test_saved_recipe_only_changes_deployment_not_train_or_folds(candidate):
    state, execution, engine, service, registry = candidate
    before_config = state.configuration
    before_records = execution.fold_records(state)
    _, before_report = service.inspect(state)
    context, draft = configure(candidate)
    _, after_report = service.inspect(state)
    assert state.configuration is before_config
    assert execution.fold_records(state) == before_records
    assert before_report["aggregate"] == after_report["aggregate"]
    assert [f["metrics"] for f in before_report["folds"]] == [f["metrics"] for f in after_report["folds"]]
    bundle = service.candidate(state, context, after_report, draft)
    assert bundle.configuration["folds"] == [0]
    assert bundle.components[0].postprocessing == recipe()
    assert len(bundle.components[0].outputs) == 1
    assert service.draft(context)["postprocessing"] == recipe().to_dict()


def test_real_validation_comparison_preserves_raw_and_invalidates_recipe_and_files(candidate):
    state, execution, engine, service, _ = candidate
    context, draft = configure(candidate)
    pairs = native_predictions(candidate)
    original = {p.prediction: p.prediction.read_bytes() for p in pairs}
    _, reported = service.inspect(state)
    evaluation = service.evaluate_postprocessing(state, draft)
    assert evaluation["raw_aggregate"]["Dice"]["mean"] == pytest.approx(16 / 17)
    assert evaluation["postprocessed_aggregate"]["Dice"]["mean"] == 1
    assert evaluation["postprocessed_aggregate"]["IoU"]["mean"] == 1
    assert evaluation["raw_aggregate"]["Dice"]["folds"] == evaluation["postprocessed_aggregate"]["Dice"]["folds"] == [0, 1]
    assert all(p.read_bytes() == data for p, data in original.items())
    _, report = service.inspect(state)
    assert report["aggregate"] == reported["aggregate"]
    assert report["postprocessing"]["status"] == "Evaluated"
    changed = service.save_postprocessing(state, context, draft, PostprocessingRecipe())
    assert service.inspect(state)[1]["postprocessing"]["evaluation"] is None
    service.save_postprocessing(state, context, changed, recipe())
    assert service.inspect(state)[1]["postprocessing"]["status"] == "Evaluated"  # Exact recipe/input identity reusable.
    pairs[0].prediction.write_bytes(b"changed native prediction")
    assert service.inspect(state)[1]["postprocessing"]["evaluation"] is None


def test_missing_validation_predictions_clear_and_no_invented_metrics(candidate):
    state, _, _, service, _ = candidate
    context, draft = configure(candidate)
    with pytest.raises(ValueError, match="unavailable"):
        service.evaluate_postprocessing(state, draft)
    assert not (context.root / "postprocessing-evaluation.json").exists()
    assert service.inspect(state)[1]["postprocessing"]["status"] == "Needs evaluation"


def test_unsaved_recipe_cannot_be_evaluated_or_finalized(candidate, tmp_path):
    state, _, _, service, _ = candidate
    context, _ = service.inspect(state)
    draft = ready_draft(service, context)
    draft["postprocessing"] = recipe().to_dict()
    with pytest.raises(ValueError, match="Save postprocessing"):
        service.evaluate_postprocessing(state, draft)
    with pytest.raises(ValueError, match="Save postprocessing"):
        service.save_model(state, draft, tmp_path / "unsaved")
    assert not (tmp_path / "unsaved").exists()


def test_save_register_identical_recipe_frozen_model_and_legacy(candidate, tmp_path):
    state, execution, engine, service, registry = candidate
    context, draft = configure(candidate)
    native_predictions(candidate)
    service.evaluate_postprocessing(state, draft)
    draft["strategy"], draft["selected"] = "all_folds", [0, 1]
    service.save_draft(context, draft)
    folder = service.save_model(state, draft, tmp_path / "lcc.pirimodel")
    saved = decode_record((folder / "model.json").read_bytes())
    entry = service.register(state, service.draft(context))
    registered = registry.load_record(entry.install_id)
    assert saved == registered
    assert saved.required_features == (FEATURE,)
    assert saved.components[0].postprocessing == recipe()
    assert saved.registry_metadata.details["deployment"]["folds"] == (0, 1)
    assert saved.registry_metadata.details["validation"]["postprocessed"]["postprocessed_aggregate"]["Dice"]["mean"] == 1
    previous = record_digest(registered)
    changed = service.save_postprocessing(state, context, service.draft(context), PostprocessingRecipe())
    assert record_digest(registry.load_record(entry.install_id)) == previous
    with pytest.raises(RegistryError, match="another version"):
        service.register(state, changed)  # Same name/version cannot mutate existing deployment.
    changed["fields"]["version"] = "2"
    service.save_draft(context, changed)
    new = service.register(state, changed)
    assert registry.load_record(new.install_id).components[0].postprocessing is None


def test_recipe_feature_and_metadata_mismatch_fail_closed(candidate):
    state, _, _, service, _ = candidate
    context, draft = configure(candidate)
    report = service.inspect(state)[1]
    package = service.package(state, context, report, draft, service.candidate(state, context, report, draft))
    payload = package.to_dict(); payload["required_features"] = []
    with pytest.raises(ValueError, match="required"):
        ModelPackage.from_dict(payload)
    payload = package.to_dict(); payload["components"][0]["postprocessing"]["operations"][0]["version"] = 99
    with pytest.raises(ValueError, match="unavailable"):
        ModelPackage.from_dict(payload)
    payload = package.to_dict(); payload["extensions"]["org.piriview.model"]["postprocessing"]["recipe_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="fingerprint"):
        ModelPackage.from_dict(payload)


def test_editor_unsaved_explicit_save_and_cancel(app, candidate):  # noqa: F811
    state, _, _, service, _ = candidate
    context, _ = service.inspect(state)
    draft = ready_draft(service, context)
    callback = Mock(side_effect=lambda r: service.save_postprocessing(state, context, draft, r))
    editor = PostprocessingDialog(service.postprocessing_outputs(state, context), PostprocessingRecipe(), callback)
    try:
        assert not editor.save.isEnabled()
        editor.labels.item(0).setCheckState(Qt.CheckState.Checked)
        editor.add_operation()
        assert editor.status.text() == "Unsaved changes" and editor.save.isEnabled()
        assert service.draft(context)["postprocessing"] == PostprocessingRecipe().to_dict()
        editor.commit()
        assert callback.call_count == 1 and editor.saved_draft["postprocessing"] == recipe().to_dict()
        second = PostprocessingDialog(service.postprocessing_outputs(state, context), recipe(), callback)
        second.reset_recipe(); second.reject()
        assert service.draft(context)["postprocessing"] == recipe().to_dict()
        dispose(second, app)
    finally:
        dispose(editor, app)


def test_models_results_readable_registry_reopen_and_idle_no_lcc(app, candidate, monkeypatch):  # noqa: F811
    state, execution, engine, service, registry = candidate
    context, draft = configure(candidate)
    native_predictions(candidate)
    service.evaluate_postprocessing(state, draft)
    dialog = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
    dialog._execution_timer.stop()
    try:
        assert "Keep largest connected component" in dialog.candidate_view.postprocessing_summary.text()
        assert "Evaluated" in dialog.candidate_view.postprocessing_summary.text()
        assert dialog.results_view.comparison.rowCount() > 0
        assert "postprocessed" in dialog.results_view.postprocessing_status.text().casefold() or "Evaluated" in dialog.results_view.postprocessing_status.text()
        assert "Recipe:" in dialog.candidate_view.technical_fields["postprocessing"].toPlainText()
        assert '"operations"' not in dialog.candidate_view.technical_fields["postprocessing"].toPlainText()
        execute = Mock(side_effect=AssertionError("LCC ran during UI interaction"))
        monkeypatch.setattr('piriview.ai.postprocessing.apply_array', execute)
        for _ in range(3):
            for i in range(dialog.tabs.count()):
                dialog.tabs.setCurrentIndex(i); dialog.poll_execution()
            dialog.refresh_from_state()
        assert execute.call_count == 0
        entry = service.register(state, draft)
        manager = AIModelManagerDialog(registry, "test")
        manager.table.selectRow(0)
        assert "Keep largest connected component" in manager.details.toPlainText()
        dispose(manager, app)
    finally:
        dispose(dialog, app)


def install_processing(registry, entry, *, multifold=False, processing=None):
    package = registry.load_record(entry.install_id)
    # TRAIN models name the logical output segmentation, not the transport's
    # historical default labels. Adoption must retain that declared name.
    component = replace(package.components[0], outputs=(replace(package.components[0].outputs[0], name="segmentation"),))
    processing = processing if processing is not None else recipe(component.outputs[0].name)
    sources = {a.artifact_id: entry.managed_path / a.path for a in component.artifacts}
    if multifold:
        checkpoint = next(a for a in component.artifacts if a.role == "checkpoint")
        copies = [replace(checkpoint, artifact_id=f"checkpoint-{i}", path=f"fold_{i}/checkpoint_best.pth") for i in (0, 1)]
        del sources[checkpoint.artifact_id]
        sources.update({a.artifact_id: entry.managed_path / checkpoint.path for a in copies})
        component = replace(component, artifacts=tuple(a for a in component.artifacts if a.role != "checkpoint") + tuple(copies),
                            adapter=replace(component.adapter, settings={**component.adapter.settings, "folds": ("0", "1")}))
    component = replace(component, postprocessing=processing)
    package = replace(package, model_version="lcc-2", components=(component,), required_features=(FEATURE,))
    return registry.register_package(package, sources)


@pytest.mark.parametrize("multifold", [False, True])
def test_registered_inference_automatic_after_combined_output_once(prediction_service, monkeypatch, multifold):  # noqa: F811
    service, registry, old = prediction_service
    entry = install_processing(registry, old, multifold=multifold)
    events = []
    class Engine(PredictionProcess):
        def __init__(self, argv, cwd, env, **kwargs):
            request = json.loads((cwd / "request.json").read_text())
            assert len(request["model"]["component"]["adapter"]["folds"]) == (2 if multifold else 1)
            events.append("combined_engine_output" if multifold else "engine_output")
            super().__init__(argv, cwd, env, **kwargs)
    monkeypatch.setattr(runtime, "OwnedProcess", Engine)
    from piriview.ai import postprocessing
    def process(*args, **kwargs):
        events.append("postprocessing")
        return original(*args, **kwargs)
    original = postprocessing.apply_array
    monkeypatch.setattr(postprocessing, "apply_array", process)
    input_ = source(service.prediction_epoch)
    values = np.full(input_.snapshot.values.shape, -10, np.int16)
    values[0, :2, :2] = 10; values[-1, -1, -1] = 10
    input_ = replace(input_, snapshot=replace(input_.snapshot, values=immutable_array(values)))
    job = wait(service, service.submit_prediction(registry, review_model(registry, entry.install_id, 'segment'),
        input_, trusted=True, expected_config=service.configuration(),
        initiated_by=Attribution.capture(UserIdentity('initiator', 'Researcher'))))
    assert job.state == "succeeded", job.message
    pending = service.pending_predictions(job.job_id)
    assert len(pending) == 1 and np.count_nonzero(pending[0].labels.values) == 4
    assert pending[0].output_id == "segmentation"
    assert events == ["combined_engine_output" if multifold else "engine_output", "postprocessing"]
    assert np.array_equal(pending[0].labels.affine, input_.spatial().affine)
    assert job.result["postprocessing"]["raw_content_sha256"] != job.result["postprocessing"]["final_content_sha256"]
    from piriview.ai.execution.adoption import prepare_adoption
    from piriview.ai.execution.provenance import validate_saved_prediction
    adopted = prepare_adoption(pending, Attribution.capture(UserIdentity('reviewer', 'Reviewer')), 0).maps[0]
    validate_saved_prediction(adopted.prediction_provenance, adopted.values, adopted.affine)


def test_inference_processing_failure_never_publishes_raw_output(prediction_service, monkeypatch):  # noqa: F811
    service, registry, old = prediction_service
    entry = install_processing(registry, old)
    monkeypatch.setattr('piriview.ai.postprocessing.apply_array', Mock(side_effect=ValueError("Required processing failed")))
    job = wait(service, service.submit_prediction(registry, review_model(registry, entry.install_id, 'segment'),
        source(service.prediction_epoch), trusted=True, expected_config=service.configuration()))
    assert job.state == "failed" and "Required processing failed" in job.message
    assert not service.pending_predictions(job.job_id)


def test_spatial_processing_public_signature_and_raw_retained(candidate):
    state, _, _, service, _ = candidate
    context, draft = configure(candidate)
    bundle = service.candidate(state, context, service.inspect(state)[1], draft)
    values = np.zeros((5, 5, 5), np.uint16); values[0, :2, :2] = 1; values[-1, -1, -1] = 1
    affine = np.diag([.7, .8, 2., 1.]); affine[:3, 3] = [14., -50., 23.]
    raw = SpatialData.original(values, affine)
    final, evidence = apply_prediction(raw, bundle.components[0].to_dict())
    assert np.count_nonzero(raw.values) == 5 and np.count_nonzero(final.values) == 4
    assert final.source_affine == raw.source_affine and final.source_shape == raw.source_shape
    assert evidence["position"] == "after_engine_logical_output"


def test_results_inspection_failure_clears_previous_comparison(app, candidate, monkeypatch):  # noqa: F811
    state, execution, _, service, registry = candidate
    _, draft = configure(candidate)
    native_predictions(candidate)
    service.evaluate_postprocessing(state, draft)
    dialog = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
    dialog._execution_timer.stop()
    try:
        assert dialog.results_view.comparison.rowCount() > 0
        monkeypatch.setattr(dialog.results_service, "inspect", Mock(side_effect=ValueError("Changed experiment")))
        dialog.results_view.refresh_from_state()
        assert dialog.results_view.comparison.rowCount() == 0
        assert not dialog.results_view.postprocessing_button.isEnabled()
    finally:
        dispose(dialog, app)
