"""Pinned typed DAG execution; invoked only by the existing serial runtime owner."""
from dataclasses import dataclass, replace
import json

from piriview.ai.contracts import PortKind, record_digest, validate_workflow
from piriview.ai.execution.geometry import select_label_slice
from .prediction import PredictionInput
from .qualification import canonical, review_model


@dataclass(frozen=True)
class WorkflowReview:
    workflow_id: str
    revision: int
    description_json: str
    models: tuple

    @property
    def sha256(self):
        import hashlib
        return hashlib.sha256(self.description_json.encode()).hexdigest()

    @property
    def description(self):
        return json.loads(self.description_json)


def review_workflow(registry, workflow_id, revision):
    workflow = registry.load(workflow_id, revision)
    if (len(workflow.inputs) != 1 or workflow.inputs[0].kind is not PortKind.IMAGE
            or workflow.inputs[0].spatial_dimensions != 3 or len(workflow.nodes) > 8):
        raise ValueError('Execution supports one original 3D CT input and at most eight nodes.')
    if not any(o.kind is PortKind.LABELMAP for o in workflow.outputs):
        raise ValueError('A workflow must declare a labelmap output for review.')
    if any(o.kind not in {PortKind.LABELMAP, PortKind.PLANE} for o in workflow.outputs):
        raise ValueError('Only labelmaps and selected planes are supported workflow outputs.')
    policies = dict(workflow.policies)
    if 'scientific_warning' in policies and (not isinstance(policies['scientific_warning'], str)
                                            or len(policies['scientific_warning']) > 4096):
        raise ValueError('Workflow scientific warning must be bounded text.')
    supported = {'missing_target': 'stop_for_review', 'ambiguous_numbering': 'stop_for_review',
                 'empty_tissue_prediction': 'failure', 'output_adoption': 'review_new_owners'}
    if any(k != 'scientific_warning' and (k not in supported or v != supported[k])
           for k, v in policies.items()):
        raise ValueError('Workflow policy is unsupported; no policy is silently ignored.')
    packages, models = {}, []
    entries = registry.model_registry.list_entries()
    for node in workflow.nodes:
        if node.operation_version != 1:
            raise ValueError('Unsupported workflow operation version.')
        if node.operation != 'model.infer':
            continue
        ref = node.component
        matches = [e for e in entries if (e.package_id, e.model_version, e.package_sha256) ==
                   (ref.package_id, ref.model_version, ref.package_sha256)]
        if len(matches) != 1:
            raise ValueError('The exact pinned workflow package is missing or ambiguous. Configure a new revision.')
        entry = matches[0]
        try:
            model = review_model(registry.model_registry, entry.install_id, ref.component_id)
        except ValueError as error:
            raise ValueError(f'Stage {node.node_id}: {ref.component_id} in {ref.package_id} v{ref.model_version}. '
                             f'{error}\nTo use a repaired package, open Model Manager → Duplicate / configure workflow, '
                             'choose its installed version for each affected stage, and save a new revision.') from error
        packages[(ref.package_id, ref.model_version)] = registry.model_registry.load_record(entry.install_id)
        models.append((node.node_id, model))
    if not models:
        raise ValueError('A workflow must contain a model inference node.')
    validate_workflow(workflow, packages)
    result = WorkflowReview(workflow_id, revision, canonical({
        'workflow': workflow.to_dict(), 'workflow_sha256': record_digest(workflow),
        'models': {node: {'install_id': model.install_id, 'review': model.description,
                          'review_sha256': model.sha256} for node, model in models}}), tuple(models))
    if len(result.description_json.encode()) > 512 * 1024 or len(workflow.outputs) > 16:
        raise ValueError('Workflow exceeds the review limit (512 KiB / 16 outputs).')
    return result


def check_workflow_review(registry, review):
    if review_workflow(registry, review.workflow_id, review.revision) != review:
        raise ValueError('Workflow or model files changed since review; review again.')


def execute_workflow(review, source, infer, cancelled):
    """Dispatch fixed v1 operations in dependency order, never manifest code.

    infer runs one fresh owned model prediction and returns a private candidate.
    Intermediate predictions are not published and cannot be accepted individually.
    """
    from piriview.ai.contracts import WorkflowRevision
    workflow = WorkflowRevision.from_dict(review.description['workflow'])
    images = {f'input.{workflow.inputs[0].name}': source}
    labels, planes, completed, stages = {}, {}, set(), []
    incoming = {e.target: e.source for e in workflow.edges}
    models = dict(review.models)
    remaining = list(workflow.nodes)
    while remaining:
        if cancelled():
            raise ValueError('Workflow cancelled or source workspace changed.')
        ready = next((n for n in remaining if all(e.source.split('.')[0] in completed | {'input'}
                      for e in workflow.edges if e.target.split('.')[0] == n.node_id)), None)
        if ready is None:
            raise ValueError('Workflow dependencies cannot be resolved.')
        node = ready
        if node.operation == 'model.infer':
            model = models[node.node_id]
            component = model.description['component']
            image = images[incoming[f"{node.node_id}.{component['inputs'][0]['name']}"]]
            image.validate(component)
            pending = infer(node.node_id, model, image)
            if (workflow.policies.get('empty_tissue_prediction') == 'failure'
                    and image.slice_index is not None and not pending.labels.values.any()):
                raise ValueError('Workflow requires a nonempty selected-slice prediction.')
            labels[f"{node.node_id}.{component['outputs'][0]['name']}"] = pending
            stages.append({'node_id': node.node_id, 'evidence': json.loads(pending.evidence_json)})
        elif node.operation == 'geometry.select_label_slice':
            original = images[incoming[f'{node.node_id}.image']]
            segmentation = labels[incoming[f'{node.node_id}.labels']]
            parameters = {k: workflow.parameters[v[1:]].value if isinstance(v, str) and v.startswith('$') else v
                          for k, v in node.parameters.items()}
            names = [(v['value'], v['name']) for v in json.loads(segmentation.evidence_json)
                     ['model']['component']['outputs'][0]['labels']]
            selected = select_label_slice(original.spatial(), segmentation.labels, names,
                                          parameters['target_label'], parameters['slice_rule'],
                                          parameters.get('manual_slice_override'))
            images[f'{node.node_id}.image'] = replace(original, slice_index=selected.slice_index)
            planes[f'{node.node_id}.plane'] = {
                'slice_index': selected.slice_index, 'coverage': 'single_slice',
                'affine_xyz_lps_mm': selected.affine.tolist(), 'parameters': parameters}
            stages.append({'node_id': node.node_id, 'selection': planes[f'{node.node_id}.plane']})
        else:
            raise ValueError('Unsupported workflow operation.')
        completed.add(node.node_id)
        remaining.remove(node)
    outputs, selected_planes = [], {}
    for output in workflow.outputs:
        if output.kind is PortKind.LABELMAP:
            outputs.append(replace(labels[output.source], output_id=output.name))
        else:
            selected_planes[output.name] = planes[output.source]
    return tuple(outputs), {'workflow': workflow.to_dict(), 'workflow_sha256': review.description['workflow_sha256'],
                            'stages': stages, 'selected_planes': selected_planes}
