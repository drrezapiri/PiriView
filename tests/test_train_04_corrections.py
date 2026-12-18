"""Reviewed TRAIN-04 registry inclusion and ordered shared mask processing."""
from dataclasses import replace
import json
from unittest.mock import Mock

import numpy as np
import pytest
from PySide6.QtCore import Qt

from piriview.ai import postprocessing as processing
from piriview.ai.postprocessing import PostprocessingOperation, PostprocessingRecipe
from piriview.ai.experiments.registry_sections import SECTIONS, selection
from piriview.ai.contracts import decode_record
from piriview.ai.execution.geometry import SpatialData
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime.qualification import review_model
from piriview.ui.ai_postprocessing import PostprocessingDialog
from piriview.ui.ai_experiment import AIExperimentDialog
from test_train_04 import app, candidate, configure, native_predictions, recipe, output, dispose, install_processing  # noqa: F401
from test_train_02h import ready_draft
from test_ai_prediction import prediction_service, PredictionProcess, source  # noqa: F401
from test_ai_runtime import wait


def operation(operation_id, *, labels=(1,), **parameters):
    definition = next(d for d in processing.DEFINITIONS if d.operation_id == operation_id)
    return PostprocessingOperation("segmentation", labels, operation_id, parameters={**definition.default_parameters, **parameters})


def values():
    raw = np.zeros((13, 13, 13), np.int16)
    raw[3:10, 3:10, 3:10] = 1
    raw[6, 6, 6] = 0
    raw[0, 0, 0] = 1
    raw[6, 6, 7] = 2
    raw[6, 7, 6] = 255
    raw[-1, -1, -1] = -1
    return raw


@pytest.mark.parametrize("definition", processing.DEFINITIONS, ids=lambda d: d.operation_id)
def test_every_operation_round_trip_determinism_labels_and_raw_preservation(definition):
    configured = PostprocessingRecipe((operation(definition.operation_id),))
    restored = PostprocessingRecipe.from_dict(json.loads(json.dumps(configured.to_dict())))
    assert configured == restored and configured.fingerprint == restored.fingerprint
    configured.validate_outputs((output(),))
    raw = values(); before = raw.copy()
    first = processing.apply_array(raw, configured, "segmentation", spacing=(1., 1., 1.))
    second = processing.apply_array(raw, restored, "segmentation", spacing=(1., 1., 1.))
    assert first.shape == raw.shape and first.dtype == raw.dtype
    assert np.array_equal(first, second) and np.array_equal(raw, before)
    unrelated = np.isin(raw, [2, 255, -1])
    assert np.array_equal(first[unrelated], raw[unrelated])
    assert set(np.unique(first)) <= {0, 1, 2, 255, -1}


@pytest.mark.parametrize("operation_id,key,bad", [
    ("keep_largest_components", "number", 0), ("keep_largest_components", "number", 1.5),
    ("keep_largest_components", "number", True), ("remove_small_components", "threshold", -1),
    ("remove_small_components", "threshold", float('nan')), ("remove_small_components", "unit", "voxels"),
    ("remove_small_components_voxels", "threshold", .5), ("binary_closing", "radius_mm", 0),
    ("binary_opening", "radius_mm", float('inf')), ("binary_erosion", "unit", "voxels"),
    ("fill_holes", "extent", "slice_wise"),
])
def test_parameter_validation(operation_id, key, bad):
    with pytest.raises(ValueError):
        operation(operation_id, **{key: bad})


def test_largest_n_and_equal_size_ties_preserve_independent_labels():
    raw = np.zeros((10, 10), np.uint16)
    raw[0, :3] = 1; raw[4, :2] = 1; raw[7, :2] = 1; raw[-1, -1] = 1
    raw[3, 0] = raw[6, 0] = 2
    configured = PostprocessingRecipe((operation("keep_largest_components", number=2),))
    final = processing.apply_array(raw, configured, "segmentation")
    assert np.count_nonzero(final == 1) == 5
    assert np.all(final[4, :2] == 1) and np.all(final[7, :2] == 0)
    assert np.array_equal(final[raw == 2], raw[raw == 2])


def test_physical_volume_uses_spacing_and_voxels_are_separate():
    raw = np.zeros((7, 7, 7), np.uint16)
    raw[1:3, 1:3, 1:3] = 1; raw[-1, -1, -1] = 1
    configured = PostprocessingRecipe((operation("remove_small_components", threshold=.002),))
    fine = processing.apply_array(raw, configured, "segmentation", spacing=(1., 1., 1.))
    coarse = processing.apply_array(raw, configured, "segmentation", spacing=(2., 2., 2.))
    assert np.count_nonzero(fine) == 8 and np.count_nonzero(coarse) == 9
    voxels = PostprocessingRecipe((operation("remove_small_components_voxels", threshold=2),))
    assert np.array_equal(fine, processing.apply_array(raw, voxels, "segmentation", spacing=(2., 2., 2.)))
    with pytest.raises(ValueError, match="spacing"):
        processing.apply_array(raw, configured, "segmentation")
    with pytest.raises(ValueError, match="incompatible"):
        configured.validate_outputs((output(dimensions=2),))


def test_volumetric_holes_and_label_conflicts():
    raw = values()
    configured = PostprocessingRecipe((operation("fill_holes"),))
    final = processing.apply_array(raw, configured, "segmentation")
    assert final[6, 6, 6] == 1
    assert final[6, 6, 7] == 2 and final[6, 7, 6] == 255
    assert final[0, 0, 0] == 1 and final[1, 1, 1] == 0
    tube = np.zeros((11, 13, 13), np.uint8)
    tube[:, 3:10, 3:10] = 1; tube[:, 6, 6] = 0
    volume = processing.apply_array(tube, configured, "segmentation")
    plane = processing.apply_array(tube[5], configured, "segmentation")
    assert np.all(volume[:, 6, 6] == 0)  # Open to the 3D boundary, not enclosed.
    assert plane[6, 6] == 1  # Enclosed in a declared 2D cross-section.


def test_open_close_erosion_dilation_and_anisotropic_radius():
    raw = values()
    def run(name, spacing=(1., 1., 1.)):
        return processing.apply_array(raw, PostprocessingRecipe((operation(name),)), "segmentation", spacing=spacing)
    assert run("binary_opening")[0, 0, 0] == 0
    assert run("binary_closing")[6, 6, 6] == 1
    assert np.count_nonzero(run("binary_erosion") == 1) < np.count_nonzero(raw == 1)
    assert np.count_nonzero(run("binary_dilation") == 1) > np.count_nonzero(raw == 1)
    seed = np.zeros((9, 9, 9), np.uint8); seed[4, 4, 4] = 1
    configured = PostprocessingRecipe((operation("binary_dilation", radius_mm=1.1),))
    expanded = processing.apply_array(seed, configured, "segmentation", spacing=(3., 1., 1.))
    assert expanded[4, 4, 5] == 1 and expanded[3, 4, 4] == expanded[5, 4, 4] == 0


def test_physical_operations_preserve_spatial_geometry(candidate):
    state, _, _, service, _ = candidate
    context, draft = configure(candidate)
    bundle = service.candidate(state, context, service.inspect(state)[1], draft)
    configured = PostprocessingRecipe((operation("remove_small_components", threshold=.002),))
    component = replace(bundle.components[0], postprocessing=configured)
    raw = np.zeros((7, 7, 7), np.uint16); raw[1:3, 1:3, 1:3] = 1; raw[-1, -1, -1] = 1
    affine = np.diag([2., 3., 4., 1.]); affine[:3, 3] = [17., -80., 23.]
    spatial = SpatialData.original(raw, affine)
    final, _ = processing.apply_prediction(spatial, component.to_dict())
    assert np.array_equal(final.values, raw)  # One voxel is 24 mm³, above 2 mm³.
    assert np.array_equal(final.affine, spatial.affine) and final.source_shape == spatial.source_shape
    assert processing.spatial_spacing(affine) == (4., 3., 2.)
    bad = affine.copy(); bad[0, 1] = .5
    with pytest.raises(ValueError, match="Sheared|sheared|orthogonal"):
        processing.spatial_spacing(bad)


def test_order_changes_actual_output_and_fingerprint():
    # Filling a large hollow object makes it larger than the initially larger
    # solid component. LCC before/after filling therefore selects different objects.
    raw = np.zeros((15, 15, 25), np.uint8)
    raw[2:9, 2:9, 2:9] = 1; raw[3:8, 3:8, 3:8] = 0
    raw[2:8, 2:9, 15:21] = 1  # 252 > hollow 218, but < filled 343.
    fill, lcc = operation("fill_holes"), operation("keep_largest_component")
    first, second = PostprocessingRecipe((fill, lcc)), PostprocessingRecipe((lcc, fill))
    assert first.fingerprint != second.fingerprint
    a = processing.apply_array(raw, first, "segmentation")
    b = processing.apply_array(raw, second, "segmentation")
    assert a[5, 5, 5] == 1 and a[5, 5, 18] == 0
    assert b[5, 5, 5] == 0 and b[5, 5, 18] == 1


def test_registry_mandatory_autofill_empty_edit_and_persist(app, candidate, tmp_path):  # noqa: F811
    state, execution, _, service, registry = candidate
    context, _ = service.inspect(state)
    ready_draft(service, context)
    dialog = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
    dialog._execution_timer.stop()
    reopened = None
    try:
        view = dialog.candidate_view
        for section in SECTIONS:
            if section.mandatory:
                assert view.sections[section.title].isChecked() and not view.sections[section.title].isEnabled()
        assert view.sections['Dataset provenance'].isChecked()
        assert 'Name:' in view.technical_fields['dataset'].toPlainText()
        assert 'Case count: 4' in view.technical_fields['dataset'].toPlainText()
        view.fields['authors'].clear()
        assert view.sections['Authors / ownership'].isChecked()
        assert 'Needs input' in view.section_status['Authors / ownership'].text()
        view.fields['authors'].setText('Test author')
        license_box = view.sections['License / source']
        assert not license_box.isChecked() and 'Empty' in view.section_status['License / source'].text()
        view.fields['license'].setText('Research-only test license')
        assert license_box.isChecked() and 'Complete' in view.section_status['License / source'].text()
        view.sections['Dataset provenance'].setChecked(False)
        license_box.setChecked(False)
        saved = service.draft(context)
        assert saved['registry_inclusion']['dataset'] is False and saved['registry_inclusion']['license'] is False
        assert saved['fields']['license'] == 'Research-only test license'
        reopened = AIExperimentDialog(state=state, execution_service=execution, model_registry=registry)
        reopened._execution_timer.stop()
        assert not reopened.candidate_view.sections['Dataset provenance'].isChecked()
        assert not reopened.candidate_view.sections['License / source'].isChecked()
        assert reopened.candidate_view.fields['license'].text() == 'Research-only test license'
        package = service.package(state, context, service.inspect(state)[1], saved,
                                  service.candidate(state, context, service.inspect(state)[1], saved))
        assert 'dataset' not in package.registry_metadata.details
        assert package.publisher_card.license is None
        assert package.registry_metadata.details['validation']['aggregate']
        assert package.registry_metadata.details['deployment']['folds'] == (0,)
        folder = service.save_model(state, saved, tmp_path / 'excluded-registry-model')
        exported = decode_record((folder / 'model.json').read_bytes())
        entry = service.register(state, service.draft(context))
        assert exported == registry.load_record(entry.install_id)
        assert 'dataset' not in exported.registry_metadata.details
        assert exported.publisher_card.license is None
        assert service.draft(context)['fields']['license'] == 'Research-only test license'
    finally:
        if reopened:
            dispose(reopened, app)
        dispose(dialog, app)


def test_legacy_draft_defaults_and_explicit_choices_are_distinct(candidate):
    state, _, _, service, _ = candidate
    context, report = service.inspect(state)
    draft = ready_draft(service, context)
    legacy = dict(draft); legacy.pop('registry_inclusion'); legacy['schema_version'] = 3
    legacy['fields']['license'] = 'Preserved content'
    (context.root / 'candidate.json').write_text(json.dumps(legacy))
    restored = service.draft(context)
    metadata = service.technical_metadata(state, context, report, draft=restored)
    defaults = selection(restored, metadata)
    assert restored['schema_version'] == 4 and restored['registry_inclusion'] is None
    assert defaults['license'] and defaults['dataset']
    explicit = dict(restored, registry_inclusion=dict(defaults, license=False))
    service.save_draft(context, explicit)
    assert selection(service.draft(context), metadata)['license'] is False
    bad = dict(explicit, registry_inclusion=dict(defaults, deployment=False))
    with pytest.raises(ValueError, match='Mandatory'):
        service.save_draft(context, bad)


def test_editor_new_selection_parameters_advanced_order_and_unsaved(app):  # noqa: F811
    callback = Mock()
    editor = PostprocessingDialog((output(),), PostprocessingRecipe(), callback)
    try:
        normal = [editor.operation.itemData(i)[0] for i in range(editor.operation.count())]
        assert 'binary_erosion' not in normal and 'binary_dilation' not in normal
        assert 'remove_small_components_voxels' not in normal
        assert {'keep_largest_component', 'keep_largest_components', 'remove_small_components',
                'fill_holes', 'binary_opening', 'binary_closing'} <= set(normal)
        editor.labels.item(0).setCheckState(Qt.CheckState.Checked)
        editor.add_operation()
        index = next(i for i in range(editor.operation.count()) if editor.operation.itemData(i)[0] == 'keep_largest_components')
        editor.operation.setCurrentIndex(index); editor.add_operation()
        assert editor.table.currentRow() == 1 and 'number' in editor.parameters
        editor.parameters['number'].setValue(3)
        assert editor.operations[1].parameters['number'] == 3
        editor.move(-1)
        assert editor.operations[0].operation_id == 'keep_largest_components'
        assert editor.status.text() == 'Unsaved changes' and callback.call_count == 0
        editor.advanced.setChecked(True)
        assert 'binary_erosion' in [editor.operation.itemData(i)[0] for i in range(editor.operation.count())]
        editor.commit()
        assert callback.call_count == 1 and callback.call_args.args[0].operations[0].parameters['number'] == 3
    finally:
        dispose(editor, app)


def test_parameter_order_changes_stale_only_processed_metrics_and_packages(candidate, tmp_path):
    state, execution, _, service, registry = candidate
    context, draft = configure(candidate)
    native_predictions(candidate)
    configured = PostprocessingRecipe((operation('remove_small_components', threshold=.002), operation('fill_holes')))
    draft = service.save_postprocessing(state, context, draft, configured)
    before = execution.fold_records(state); configuration = state.configuration
    report = service.inspect(state)[1]
    evaluated = service.evaluate_postprocessing(state, draft)
    assert evaluated['postprocessed_aggregate']['Dice']['mean'] == 1
    changed = PostprocessingRecipe((operation('remove_small_components', threshold=.02), operation('fill_holes')))
    draft = service.save_postprocessing(state, context, draft, changed)
    assert service.inspect(state)[1]['postprocessing']['evaluation'] is None
    assert service.inspect(state)[1]['aggregate'] == report['aggregate']
    assert execution.fold_records(state) == before and state.configuration is configuration
    assert configured.fingerprint != changed.fingerprint
    changed = PostprocessingRecipe(tuple(reversed(changed.operations)))
    draft = service.save_postprocessing(state, context, draft, changed)
    folder = service.save_model(state, draft, tmp_path / 'ordered-model')
    saved = decode_record((folder / 'model.json').read_bytes())
    entry = service.register(state, service.draft(context))
    assert saved == registry.load_record(entry.install_id)
    assert saved.components[0].postprocessing == changed
    assert saved.registry_metadata.details['deployment']['folds'] == (0,)
    assert len(saved.components[0].outputs) == 1


def test_multifold_inference_executes_each_operation_after_engine_combination(prediction_service, monkeypatch):  # noqa: F811
    service, registry, old = prediction_service
    configured = PostprocessingRecipe((operation('keep_largest_components', number=2),
        operation('keep_largest_component'), operation('fill_holes')))
    entry = install_processing(registry, old, multifold=True, processing=configured)
    events = []
    class Engine(PredictionProcess):
        def __init__(self, argv, cwd, env, **kwargs):
            events.append('combined_engine_output')
            super().__init__(argv, cwd, env, **kwargs)
    monkeypatch.setattr(runtime, 'OwnedProcess', Engine)
    def tracked(definition):
        def execute(*args):
            events.append(definition.operation_id)
            return definition.execute_mask(*args)
        return replace(definition, execute_mask=execute)
    monkeypatch.setattr(processing, 'DEFINITIONS', tuple(tracked(d) for d in processing.DEFINITIONS))
    job = wait(service, service.submit_prediction(registry, review_model(registry, entry.install_id, 'segment'),
        source(service.prediction_epoch), trusted=True, expected_config=service.configuration()))
    assert job.state == 'succeeded', job.message
    assert events == ['combined_engine_output', *[o.operation_id for o in configured.operations]]
    assert len(service.pending_predictions(job.job_id)) == 1
    assert job.result['postprocessing']['recipe'] == configured.to_dict()
