"""Individual segment history and reviewed replacement of legacy workflow pins."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import json
import shutil

import pytest
from PySide6.QtWidgets import QApplication, QDialog

from test_ai_adoption import environment, controller_input, run_workflow, USER
from test_ai_runtime import wait
from piriview.ai.contracts import WorkflowRevision
from piriview.ai.runtime.workflow import review_workflow
from piriview.ai.execution.adoption import prepare_adoption
from piriview.ai.workflows import WorkflowError
from piriview.core.provenance import Attribution
from piriview.project.codec import to_manifest, from_manifest
from piriview.project.model import ProjectDocument
from piriview.project.migrations import migrate_project_dict
from piriview.segmentation.details import segment_details


def accepted(environment):
    service, *_ = environment
    controller, source = controller_input(service)
    job = run_workflow(environment, source)
    assert job.state == 'succeeded', job.message
    prepared = prepare_adoption(service.pending_predictions(job.job_id), Attribution.capture(USER), controller.segmentation.revision)
    controller.accept_ai_predictions(service, prepared)
    return controller, prepared.maps[0]


def test_manual_segment_beside_ai_has_independent_origin_and_history(environment):
    controller, original = accepted(environment)
    service = controller.segmentation
    ai = original.labels[0]
    manual_id = service.create_segment(original.target_dataset_id, original.values.shape, original.affine,
                                       'Manual next to AI', map_id=original.segmentation_id)
    current, manual = service.label(manual_id)
    assert manual.origin == 'manual'
    assert segment_details(current, manual)['prediction'] is None
    assert segment_details(current, current.labels[0])['prediction']['run_id'] == original.prediction_provenance.run_id
    assert current.labels[0].last_edited_by is None
    service.update_label(manual_id, name='Manual renamed')
    current, manual = service.label(manual_id)
    assert manual.last_edited_by.user_id == USER.user_id
    assert current.labels[0].last_edited_by is None
    assert segment_details(current, current.labels[0])['prediction']['last_edited_by'] is None
    service.history()
    assert service.label(manual_id)[1].name == 'Manual next to AI'
    assert service.label(manual_id)[1].last_edited_by is None
    service.history(redo=True)
    assert service.label(manual_id)[1].last_edited_by is not None
    saved = service.get(original.segmentation_id)
    payload = json.loads(json.dumps(to_manifest(ProjectDocument(masks=(saved,)))))
    restored = from_manifest(payload, {'masks/0.npy': saved.values})
    mask = next(m for m in restored.masks if m.segmentation_id == original.segmentation_id)
    assert mask.labels == service.get(original.segmentation_id).labels
    assert segment_details(mask, mask.labels[-1])['prediction'] is None
    assert segment_details(mask, mask.labels[0])['prediction'] is not None


def test_details_route_selects_label_and_disables_container(environment, monkeypatch):
    from piriview.ui.segmentation_controls import SegmentationControls
    from piriview.ui.prediction_details import show_prediction_details
    app = QApplication.instance() or QApplication([])
    controller, mask = accepted(environment)
    controls = SegmentationControls()
    controls.set_state(0, [(mask.segmentation_id, mask.name, mask.association, mask.labels, mask.created_by)])
    selected = []
    controls.prediction_details_requested.connect(selected.append)
    root = controls.tree.topLevelItem(0)
    controls.tree.setCurrentItem(root)
    assert not controls.prediction_details_button.isEnabled()
    controls.tree.setCurrentItem(root.child(0))
    assert controls.prediction_details_button.isEnabled()
    controls.prediction_details_button.click()
    assert selected == [(mask.segmentation_id, mask.labels[0].value)]
    titles = []
    monkeypatch.setattr(QDialog, 'exec', lambda d: titles.append(d.windowTitle()))
    show_prediction_details(controls, mask, mask.labels[0])
    assert titles == ['Segmentation details — ' + mask.labels[0].name]
    controls.close(); controls.deleteLater(); app.processEvents()


def test_migration_does_not_invent_individual_ai_origin(environment):
    _, mask = accepted(environment)
    payload = json.loads(json.dumps(to_manifest(ProjectDocument(masks=(mask,)))))
    payload['project_format_version'] = 22
    migrated = migrate_project_dict(payload)
    assert migrated['project_format_version'] == CURRENT_PROJECT_FORMAT_VERSION
    assert migrated['masks'][0]['prediction_provenance'] == payload['masks'][0]['prediction_provenance']
    assert all(l['origin'] == 'unknown' and l['last_edited_by'] is None for l in migrated['masks'][0]['labels'])
    restored = from_manifest(migrated, {'masks/0.npy': mask.values}).masks[0]
    details = segment_details(restored, restored.labels[0])
    assert details['prediction'] is None and details['legacy_note']
    with pytest.raises(ValueError, match='requires saved prediction'):
        replace(mask, prediction_provenance=None)


def legacy_workflow(environment, tmp_path):
    _, models, prepared, workflows = environment
    folder = tmp_path / 'legacy-model'
    shutil.copytree(prepared.managed_path, folder)
    payload = models.load_record(prepared.install_id).to_dict()
    payload['model_version'] = '0.legacy'
    for component in payload['components']:
        component['adapter'].pop('test_time_augmentation')
        component['empty_prediction_policy'] = None
    (folder / 'model.json').write_text(json.dumps(payload))
    legacy = models.install(folder)
    graph = workflows.load('generic', 1).to_dict()
    graph['workflow_id'] = 'legacy_case'
    for node in graph['nodes']:
        if node['operation'] == 'model.infer':
            node['component'].update(model_version=legacy.model_version, package_sha256=legacy.package_sha256)
    workflows.register(WorkflowRevision.from_dict(graph))
    return workflows.load('legacy_case', 1)


def test_reviewed_replacement_runs_both_models_and_preserves_old_revision(environment, tmp_path):
    from piriview.ui.ai_models import WorkflowConfigureDialog
    app = QApplication.instance() or QApplication([])
    service, models, prepared, workflows = environment
    original = legacy_workflow(environment, tmp_path)
    with pytest.raises(ValueError, match='Stage .*0.legacy.*Complete component preparation'):
        review_workflow(workflows, 'legacy_case', 1)
    dialog = WorkflowConfigureDialog(original, replacement_options=workflows.replacement_options(original))
    assert dialog.component_replacements() == {}
    for editor in dialog.model_editors.values():
        index = next(i for i in range(editor.count()) if editor.itemData(i)['package_sha256'] == prepared.package_sha256)
        editor.setCurrentIndex(index)
    child = workflows.duplicate('legacy_case', 1, display_name='Repaired pipeline', parameter_values={},
                                component_replacements=dialog.component_replacements())
    assert workflows.load('legacy_case', 1) == original
    assert child.parent_revision == 1
    review = review_workflow(workflows, child.workflow_id, child.revision)
    assert len(review.models) == 2
    controller, source = controller_input(service)
    job = wait(service, service.submit_workflow(workflows, review, source, trusted=True,
                 expected_config=service.configuration(), initiated_by=Attribution.capture(USER)))
    assert job.state == 'succeeded', job.message
    outputs = service.pending_predictions(job.job_id)
    assert [p.labels.coverage for p in outputs] == ['full_volume', 'single_slice']
    assert len(json.loads(outputs[0].run_evidence_json)['stages']) == 3
    dialog.close(); dialog.deleteLater(); app.processEvents()


def test_replacement_rejects_changed_hash_unknown_node_and_wrong_component(environment):
    _, _, _, workflows = environment
    source = workflows.load('generic', 1)
    original = next(n for n in source.nodes if n.component is not None)
    for node, changes in [(original.node_id, {'package_sha256': 'f' * 64}),
                          ('absent', {}), (original.node_id, {'component_id': 'wrong'})]:
        ref = {**original.component.to_dict(), **changes}
        with pytest.raises(WorkflowError):
            workflows.duplicate('generic', 1, display_name='Invalid replacement', parameter_values={}, component_replacements={node: ref})
    assert len(workflows.list_entries()) == 1
