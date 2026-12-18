"""AI-06C: owned DAGs, all-or-nothing adoption and runtime-independent projects."""
from dataclasses import replace
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from piriview.ai.contracts import WorkflowRevision
from piriview.ai.runtime import RuntimeJobService
from piriview.ai.runtime import service as runtime
from piriview.ai.runtime.prediction import PredictionInput
from piriview.ai.runtime.qualification import review_model
from piriview.ai.runtime.workflow import review_workflow
from piriview.ai.workflows import LocalWorkflowRegistry
from piriview.ai.execution.adoption import prepare_adoption
from piriview.core.provenance import Attribution, UserIdentity
from piriview.app.controller import ViewerController
from piriview.navigation import NavigationService
from piriview.project.model import ProjectDocument
from piriview.project.serializer import ProjectSerializer
from piriview.project.codec import to_manifest, from_manifest
from piriview.project.migrations import migrate_project_dict
from test_ai_prediction import install, PredictionProcess, source
from test_ai_runtime import wait
from test_statistics_service import owners

# AuthenticationService issues opaque local:<uuid hex> IDs, not package slugs.
USER = UserIdentity('local:12345678123442348234123456789abc', 'Researcher')


def configured(tmp_path, two_stage=True):
    composite = tmp_path / 'composite'
    composite.mkdir()
    components = []
    for folder, two_d in [('localize', False), ('tissue', True)][:2 if two_stage else 1]:
        base = tmp_path / folder
        base.mkdir()
        models, entry = install(base, two_d)
        record = models.load_record(entry.install_id).to_dict()
        component = record['components'][0]
        component['component_id'] = folder
        for artifact in component['artifacts']:
            target = composite / folder / artifact['path']
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(entry.managed_path / artifact['path'], target)
            artifact['path'] = folder + '/' + artifact['path']
            artifact['artifact_id'] = folder + '.' + artifact['role']
        components.append(component)
    record['components'] = components
    (composite/'model.json').write_text(json.dumps(record))
    models = type(models)(tmp_path/'app')
    entry = models.install(composite)
    ref = dict(package_id=record['package_id'], model_version=record['model_version'], package_sha256=None)
    nodes = [dict(node_id='first', operation='model.infer', operation_version=1, parameters={},
                  component=dict(ref, component_id='localize'))]
    edges = [{'from': 'input.image', 'to': 'first.image'}]
    outputs = [dict(name='volume', kind='labelmap', required=True, spatial_dimensions=3, **{'from': 'first.labels'})]
    if two_stage:
        nodes += [dict(node_id='choose', operation='geometry.select_label_slice', operation_version=1,
                       parameters=dict(target_label='target', slice_rule='extent_midpoint_nearest_even', manual_slice_override=None)),
                  dict(node_id='second', operation='model.infer', operation_version=1, parameters={},
                       component=dict(ref, component_id='tissue'))]
        edges += [{'from': 'input.image', 'to': 'choose.image'}, {'from': 'first.labels', 'to': 'choose.labels'},
                  {'from': 'choose.image', 'to': 'second.image'}]
        outputs += [dict(name='slice', kind='labelmap', required=True, spatial_dimensions=2, **{'from': 'second.labels'}),
                    dict(name='plane', kind='plane', required=True, spatial_dimensions=2, **{'from': 'choose.plane'})]
    payload = dict(format='piriview.ai', schema_version='2.0', kind='workflow', required_features=[], extensions={},
                   workflow_id='generic', revision=1, parent_revision=None, display_name='Generic CT workflow',
                   inputs=components[0]['inputs'], outputs=outputs, nodes=list(reversed(nodes)), edges=edges,
                   parameters={}, policies={'output_adoption': 'review_new_owners'})
    workflows = LocalWorkflowRegistry(tmp_path/'app', models)
    workflows.register(WorkflowRevision.from_dict(payload))
    return models, entry, workflows


@pytest.fixture
def environment(tmp_path, monkeypatch):
    models, entry, workflows = configured(tmp_path)
    service = RuntimeJobService(tmp_path/'app', USER.user_id)
    python = tmp_path/'python.exe'; python.write_bytes(b'fake interpreter')
    service.configure(python, trusted=True)
    PredictionProcess.mode, PredictionProcess.hook, PredictionProcess.stopped = 'success', None, False
    monkeypatch.setattr(runtime, 'OwnedProcess', PredictionProcess)
    yield service, models, entry, workflows
    service.shutdown()


def run_workflow(environment, input=None):
    service, models, entry, workflows = environment
    review = review_workflow(workflows, 'generic', 1)
    job_id = service.submit_workflow(workflows, review, input or source(service.prediction_epoch),
        trusted=True, expected_config=service.configuration(), initiated_by=Attribution.capture(USER))
    return wait(service, job_id)


def test_dag_topology_and_two_dimensional_coverage(environment):
    service, _, _, _ = environment
    job = run_workflow(environment)
    assert job.state == 'succeeded', job.message
    outputs = service.pending_predictions(job.job_id)
    assert [p.output_id for p in outputs] == ['volume', 'slice']
    assert outputs[0].labels.values.shape == (3, 4, 5)
    assert outputs[1].labels.values.shape == (1, 4, 5)
    assert outputs[1].labels.slice_index == 2  # occupied slices 1..2 -> nearest-even 2
    np.testing.assert_array_equal(outputs[1].labels.affine[:3, 3], [12, -53, 105.2])
    evidence = json.loads(outputs[0].run_evidence_json)
    assert [stage['node_id'] for stage in evidence['stages']] == ['first', 'choose', 'second']
    assert evidence['selected_planes']['plane']['slice_index'] == 2
    assert not list(service.jobs_root.iterdir())
    assert 'private-source' not in json.dumps(job.result)
    assert service.pending_prediction(job.job_id) is outputs[0]


@pytest.mark.parametrize('mode', ['empty', 'crash', 'wrong_affine'])
def test_failed_stage_publishes_no_partial_outputs(environment, monkeypatch, mode):
    service, _, _, _ = environment
    calls = []
    class SecondFails(PredictionProcess):
        def __init__(self, *args, **kwargs):
            calls.append(True)
            self.mode = 'success' if len(calls) == 1 else mode
            super().__init__(*args, **kwargs)
    monkeypatch.setattr(runtime, 'OwnedProcess', SecondFails)
    job = run_workflow(environment)
    assert job.state == 'failed', job.message
    assert not service.pending_predictions(job.job_id)
    assert not list(service.jobs_root.iterdir())


def test_cancel_between_nodes_and_missing_target_stop(environment, monkeypatch):
    service, _, _, _ = environment
    class EmptyFirst(PredictionProcess):
        mode = 'empty'
    monkeypatch.setattr(runtime, 'OwnedProcess', EmptyFirst)
    job = run_workflow(environment)
    assert job.state == 'failed' and not service.pending_predictions(job.job_id)
    monkeypatch.setattr(runtime, 'OwnedProcess', PredictionProcess)
    PredictionProcess.hook = lambda: service.cancel(service.jobs()[0].job_id)
    job = run_workflow(environment)
    assert job.state == 'cancelled' and not service.pending_predictions(job.job_id)


def controller_input(service):
    imaging, segmentation, _, _ = owners()
    controller = ViewerController(NavigationService(), imaging, user=USER, segmentation=segmentation)
    snapshot = imaging.acquire_quantitative_snapshot('image', imaging.catalog_revision)
    return controller, PredictionInput(snapshot, service.prediction_epoch, None, True)


def test_accept_all_atomic_existing_masks_and_duplicate_guard(environment):
    service, _, _, _ = environment
    controller, input = controller_input(service)
    before = controller.segmentation.maps()[0]
    job = run_workflow(environment, input)
    assert job.state == 'succeeded', job.message
    pending = service.pending_predictions(job.job_id)
    prepared = prepare_adoption(pending, Attribution.capture(USER), controller.segmentation.revision)
    ids = controller.accept_ai_predictions(service, prepared)
    assert len(ids) == 2 and controller.segmentation.get(before.segmentation_id) is before
    assert not service.pending_predictions(job.job_id)
    with pytest.raises(runtime.RuntimeError, match='already accepted'):
        controller.accept_ai_predictions(service, prepared)
    with pytest.raises(ValueError, match='already accepted'):
        controller.segmentation.accept_prediction_maps(prepared.maps, controller.segmentation.revision)
    for item in prepared.maps:
        assert item.created_by.user_id == USER.user_id
        assert item.prediction_provenance.initiated_by.username == 'Researcher'
    assert len(controller.segmentation.maps()) == 3


@pytest.mark.parametrize('change', ['segmentation', 'source', 'cancel', 'session'])
def test_stale_acceptance_changes_no_live_owner(environment, change):
    service, _, _, _ = environment
    controller, input = controller_input(service)
    job = run_workflow(environment, input)
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    if change == 'segmentation':
        controller.segmentation.set_label_visible('seg', 1, False)
    elif change == 'source':
        controller.imaging.clear()
    elif change == 'cancel':
        service.discard_prediction(job.job_id)
    else:
        controller.current_user = UserIdentity('other', 'Other')
    count = len(controller.segmentation.maps())
    with pytest.raises((ValueError, runtime.RuntimeError)):
        controller.accept_ai_predictions(service, prepared)
    assert len(controller.segmentation.maps()) == count


def test_project_roundtrip_provenance_edit_and_migration(environment, tmp_path):
    service, models, entry, workflows = environment
    job = run_workflow(environment)
    maps = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), 0).maps
    document = ProjectDocument(masks=maps)
    path = tmp_path/'prediction.piriview'
    ProjectSerializer.save(document, path)
    service.discard_prediction(job.job_id)
    service.shutdown()  # Release the Windows lifetime lock before removing the installation.
    shutil.rmtree(models.root)
    restored = ProjectSerializer.load(path)
    from piriview.project.model import CURRENT_PROJECT_FORMAT_VERSION
    assert restored.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    for expected, actual in zip(maps, restored.masks):
        np.testing.assert_array_equal(actual.values, expected.values)
        np.testing.assert_array_equal(actual.affine, expected.affine)
        assert actual.prediction_provenance == expected.prediction_provenance
    payload = json.loads(json.dumps(to_manifest(document)))
    payload['project_format_version'] = 21
    migrated = migrate_project_dict(payload)
    assert all(mask['prediction_provenance'] is None for mask in migrated['masks'])
    assert payload['masks'][0]['prediction_provenance'] is not None


def test_project_rejects_wrong_coverage(environment):
    service, _, _, _ = environment
    job = run_workflow(environment)
    maps = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), 0).maps
    document = ProjectDocument(masks=maps)
    payload = json.loads(json.dumps(to_manifest(document)))
    payload['masks'][1]['prediction_provenance']['slice_index'] = 0
    arrays = {f'masks/{i}.npy': m.values for i, m in enumerate(maps)}
    with pytest.raises(ValueError, match='source coverage'):
        from_manifest(payload, arrays)


def test_workflow_review_rejects_changed_pin_and_unsupported_version(environment):
    service, models, entry, workflows = environment
    review = review_workflow(workflows, 'generic', 1)
    path = workflows.list_entries()[0].path
    payload = json.loads(path.read_text())
    payload['display_name'] += ' changed'
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match='changed since review'):
        service.submit_workflow(workflows, review, source(), trusted=True, expected_config=service.configuration())
    payload['nodes'][0]['operation_version'] = 2
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match='operation version'):
        review_workflow(workflows, 'generic', 1)


def test_single_component_adoption_uses_same_owner_contract(environment):
    service, models, entry, _ = environment
    controller, input = controller_input(service)
    job = wait(service, service.submit_prediction(models, review_model(models, entry.install_id, 'localize'), input,
        trusted=True, expected_config=service.configuration(), initiated_by=Attribution.capture(USER)))
    assert job.state == 'succeeded', job.message
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    controller.accept_ai_predictions(service, prepared)
    assert len(controller.segmentation.maps()) == 2


def test_workflow_ui_requires_each_output_then_accepts_and_close_retains(environment, monkeypatch):
    from piriview.ui import ai_prediction as ui
    app = QApplication.instance() or QApplication([])
    service, models, entry, workflows = environment
    controller, _ = controller_input(service)
    monkeypatch.setattr(ui, 'run_import_task', lambda parent, message, action, **kwargs: action())
    dialog = ui.AIPredictionDialog(service, models, entry.install_id, controller.imaging,
                                  controller=controller, workflow_registry=workflows, workflow_reference=('generic', 1))
    dialog.show(); app.processEvents()
    dialog.prepare()
    dialog.confirm.setChecked(True); dialog.trust.setChecked(True)
    dialog.start()
    job = wait(service, dialog.job_id)
    assert job.state == 'succeeded', job.message
    dialog.refresh()
    assert dialog.output.count() == 2 and not dialog.accept_button.isEnabled()
    dialog.output_reviewed.setChecked(True)
    assert not dialog.accept_button.isEnabled()
    dialog.output.setCurrentIndex(1)
    dialog.refresh()
    assert dialog.preview_slice.maximum() == 0 and not dialog.preview.pixmap().isNull()
    dialog.output_reviewed.setChecked(True)
    assert dialog.accept_button.isEnabled()
    dialog.accept_outputs()
    assert len(controller.segmentation.maps()) == 3
    dialog.close()
    assert len(controller.segmentation.maps()) == 3 and not service.pending_predictions(job.job_id)


def test_real_source_project_reload_without_models_and_wrong_origin_rejected(environment, tmp_path):
    from test_file_import import open_images, write_nifti
    from test_project import save, reload_into
    from piriview.imaging.service import ImagingService
    from piriview.core.workspace import WorkspacePresentation
    service, models, entry, workflows = environment
    controller = ViewerController(NavigationService(), ImagingService(), user=USER)
    path = write_nifti(tmp_path/'original.nii.gz', affine=np.array([[0, -.7, 0, 12],[-.8, 0, 0, -53],[0, 0, 2.1, 101],[0, 0, 0, 1.]]))
    open_images(controller, [path])
    identity = controller.imaging.series()[0].dataset_id
    controller.assign_series_to_cell(identity, cell_id=0)
    controller.select_cell(0)
    snapshot = controller.imaging.acquire_quantitative_snapshot(identity, controller.imaging.catalog_revision)
    job = run_workflow(environment, PredictionInput(snapshot, service.prediction_epoch, None, True))
    assert job.state == 'succeeded', job.message
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    controller.accept_ai_predictions(service, prepared)
    before = controller.segmentation.maps()
    archive = tmp_path/'accepted.piriview'
    document, resolver = save(controller, archive)
    service.shutdown()  # Reopening must work after the runtime and models are gone.
    shutil.rmtree(models.root)
    reload_into(controller, archive)
    for expected, actual in zip(before, controller.segmentation.maps()):
        np.testing.assert_array_equal(expected.values, actual.values)
        np.testing.assert_array_equal(expected.affine, actual.affine)
        assert expected.prediction_provenance == actual.prediction_provenance
    assert len(controller.segmentation.maps()) == 2
    damaged = replace(document.masks[0], prediction_provenance=replace(document.masks[0].prediction_provenance,
                                                                                    source_content_sha256='f'*64))
    with pytest.raises(ValueError, match='restored original source'):
        controller.prepare_project(replace(document, masks=(damaged, *document.masks[1:])), resolver)
    assert len(controller.segmentation.maps()) == 2


def test_duplicate_in_batch_rejects_every_new_map(environment):
    service, _, _, _ = environment
    controller, input = controller_input(service)
    job = run_workflow(environment, input)
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    controller.segmentation.accept_prediction_maps((prepared.maps[1],), controller.segmentation.revision)
    revision = controller.segmentation.revision
    with pytest.raises(ValueError, match='already accepted'):
        controller.segmentation.accept_prediction_maps(prepared.maps, revision)
    assert controller.segmentation.revision == revision
    assert prepared.maps[0].segmentation_id not in {m.segmentation_id for m in controller.segmentation.maps()}


def test_edit_undo_retains_origin(environment):
    service, _, _, _ = environment
    controller, input = controller_input(service)
    job = run_workflow(environment, input)
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    identities = controller.accept_ai_predictions(service, prepared)
    original = controller.segmentation.get(identities[0])
    controller.segmentation.delete_segment((identities[0], 1))
    assert controller.segmentation.get(identities[0]).prediction_provenance.last_edited_by.user_id == USER.user_id
    controller.segmentation.history()
    np.testing.assert_array_equal(controller.segmentation.get(identities[0]).values, original.values)
    assert controller.segmentation.get(identities[0]).prediction_provenance == original.prediction_provenance


def test_acceptance_is_one_group_undo_redo_and_respects_history_budget(environment):
    service, _, _, _ = environment
    controller, input = controller_input(service)
    job = run_workflow(environment, input)
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    old_limit = controller.segmentation.HISTORY_BYTES
    controller.segmentation.HISTORY_BYTES = 1
    with pytest.raises(ValueError, match='undo budget'):
        controller.accept_ai_predictions(service, prepared)
    assert len(controller.segmentation.maps()) == 1 and service.pending_predictions(job.job_id)
    controller.segmentation.HISTORY_BYTES = old_limit
    controller.accept_ai_predictions(service, prepared)
    assert len(controller.segmentation.maps()) == 3
    controller.segmentation.history()
    assert len(controller.segmentation.maps()) == 1
    controller.segmentation.history(redo=True)
    assert len(controller.segmentation.maps()) == 3
    for m in prepared.maps:
        assert controller.segmentation.get(m.segmentation_id).prediction_provenance == m.prediction_provenance


def test_canonical_run_records_and_scientific_acknowledgement(environment):
    from piriview.ai.contracts import decode_record, RunRequest, RunResult
    service, models, entry, workflows = environment
    path = workflows.list_entries()[0].path
    payload = json.loads(path.read_text())
    payload['policies']['scientific_warning'] = 'Experimental use outside the trained target requires separate evaluation.'
    path.write_text(json.dumps(payload))
    review = review_workflow(workflows, 'generic', 1)
    with pytest.raises(ValueError, match='scientific warning'):
        service.submit_workflow(workflows, review, source(), trusted=True, expected_config=service.configuration())
    assert not service.jobs()
    job = wait(service, service.submit_workflow(workflows, review, source(), trusted=True,
        expected_config=service.configuration(), scientific_acknowledged=True,
        initiated_by=Attribution.capture(USER), project_id='project-example'))
    assert job.state == 'succeeded', job.message
    pending = service.pending_predictions(job.job_id)
    evidence = json.loads(pending[0].run_evidence_json)
    request = decode_record(json.dumps(evidence['run_request']).encode())
    result = decode_record(json.dumps(evidence['run_result']).encode())
    assert isinstance(request, RunRequest) and isinstance(result, RunResult)
    assert request.session.session_id == service.session_id and request.session.project_id == 'project-example'
    assert request.initiated_by.user_id == USER.user_id
    assert {o.port for o in result.outputs} == {'volume', 'slice', 'plane'}
    assert evidence['scientific_warning_acknowledged'] is True


def test_saved_canonical_binding_cannot_be_replaced(environment):
    service, _, _, _ = environment
    job = run_workflow(environment)
    maps = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), 0).maps
    payload = json.loads(json.dumps(to_manifest(ProjectDocument(masks=maps))))
    payload['masks'][0]['prediction_provenance']['evidence']['run_request']['inputs'][0]['source_id'] = 'different-source'
    with pytest.raises(ValueError, match='source binding'):
        from_manifest(payload, {f'masks/{i}.npy': m.values for i, m in enumerate(maps)})


def test_main_window_wires_runtime_imaging_and_workflow_review(environment, monkeypatch):
    from piriview.ui.main_window import MainWindow
    from piriview.ui.ai_prediction import AIPredictionDialog
    app = QApplication.instance() or QApplication([])
    service, models, _, _ = environment
    window = MainWindow(user=USER, ai_registry=models, ai_runtime=service)
    seen = []
    def review_dialog(dialog):
        seen.append((dialog.controller, dialog.imaging, dialog.workflow_reference))
        dialog.done(0)
        return 0
    monkeypatch.setattr(AIPredictionDialog, 'exec', review_dialog)
    assert window.ai_palette.predict_button.isEnabled()
    assert window.ai_palette.run_button.isEnabled()
    window.ai_palette.run_button.click()
    assert seen == [(window.controller, window.imaging, ('generic', 1))]
    window.close()
    window.deleteLater()
    app.processEvents()


def test_workflow_selection_keeps_explicit_revision_on_viewer_refresh(environment):
    from piriview.ui.ai_models import AIModelPalette
    from piriview.ai.workflows import SelectedInput
    app = QApplication.instance() or QApplication([])
    service, models, entry, workflows = environment
    workflows.duplicate('generic', 1, display_name='New revision', parameter_values={})
    controller, _ = controller_input(service)
    palette = AIModelPalette(models, USER.user_id, runtime_service=service, imaging=controller.imaging, controller=controller)
    assert palette.workflow_selector.currentData() == ('generic', 2)
    older = next(i for i in range(palette.workflow_selector.count()) if palette.workflow_selector.itemData(i) == ('generic', 1))
    palette.workflow_selector.setCurrentIndex(older)
    palette.set_input_context(SelectedInput('Changed viewer selection', None, None))
    assert palette.workflow_selector.currentData() == ('generic', 1)
    assert palette.run_button.isEnabled()
    palette.shutdown(); palette.close()


def test_reassign_an_accepted_prediction_to_an_existing_label(environment):
    service, _, _, _ = environment
    c, image = controller_input(service)
    job = run_workflow(environment, image)
    s = c.segmentation
    review = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), s.revision)
    identity, _ = c.accept_ai_predictions(service, review)
    target = s.create_segment('image', s.get(identity).values.shape, s.get(identity).affine,
                              'Reviewed tissue', map_id=identity)
    mask, label = s.label(target)
    s.select((identity, 1))
    snapshot = s.calculate_elements()
    s.change_elements(snapshot, (snapshot.elements[0].value,), destination=(identity, label.label_id))
    edited = s.get(identity)
    assert edited.prediction_provenance == replace(mask.prediction_provenance, last_edited_by=Attribution.capture(USER))
    assert edited.labels[0].origin == 'ai_prediction'
    np.testing.assert_array_equal(edited.values == label.value, snapshot.labels == snapshot.elements[0].value)
    s.history()
    np.testing.assert_array_equal(s.get(identity).values, mask.values)
