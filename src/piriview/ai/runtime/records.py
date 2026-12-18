"""Construct AI-01 run records from captured inputs and verified worker evidence."""
from dataclasses import asdict, replace
import hashlib
import json
from uuid import NAMESPACE_URL, uuid5

from piriview.ai.contracts import RunRequest, RunResult, record_digest, WorkflowRevision
from piriview.ai.execution.geometry import content_digest, geometry_digest
from .qualification import canonical


def single_workflow(registry, review):
    entry = registry.get_entry(review.install_id)
    component = review.description['component']
    return WorkflowRevision.from_dict(dict(
        format='piriview.ai', schema_version='2.0', kind='workflow', required_features=[], extensions={},
        workflow_id='reference.single_component', revision=1, parent_revision=None,
        display_name='Reviewed single component: ' + component['component_id'], inputs=component['inputs'],
        outputs=[dict(name=o['name'], kind=o['kind'], required=o['required'], spatial_dimensions=o['spatial_dimensions'],
                      **{'from': 'model.' + o['name']}) for o in component['outputs']],
        nodes=[dict(node_id='model', operation='model.infer', operation_version=1, parameters={},
                    component=dict(package_id=entry.package_id, model_version=entry.model_version,
                                   package_sha256=entry.package_sha256, component_id=component['component_id']))],
        edges=[{'from': 'input.' + p['name'], 'to': 'model.' + p['name']} for p in component['inputs']],
        parameters={}, policies={'output_adoption': 'review_new_owners'})).to_dict()


def bind_run_records(outputs, evidence, workflow, config, session_id, profile_id, finished_at):
    first = outputs[0]
    snapshot = first.source.snapshot
    raw = json.loads(first.evidence_json)
    workflow_hash = record_digest(WorkflowRevision.from_dict(workflow))
    fingerprint = hashlib.sha256(canonical(evidence).encode()).hexdigest()
    envelope = dict(format='piriview.ai', schema_version='2.0', required_features=[], extensions={})
    request = RunRequest.from_dict(dict(envelope, kind='run_request', run_id=first.job_id,
        submitted_at=config['submitted_at'], initiated_by=asdict(first.initiated_by),
        session=dict(session_id=session_id, workspace_id=str(uuid5(NAMESPACE_URL, session_id + ':' + str(first.epoch))),
                     project_id=config.get('project_id'), owner_revisions={'imaging': snapshot.revision}),
        workflow=dict(workflow_id=workflow['workflow_id'], revision=workflow['revision'], sha256=workflow_hash),
        package_digests={n['node_id']: n['component']['package_sha256']
                         for n in workflow['nodes'] if n['operation'] == 'model.infer'},
        runtime=dict(adapter_id='nnunet.v2', adapter_version='1', framework='nnunetv2',
                     framework_version=raw['versions']['nnunetv2'], device=raw['device'], profile_id=profile_id,
                     fingerprint_sha256=fingerprint, probed_at=finished_at),
        inputs=[dict(port=workflow['inputs'][0]['name'], source_id=snapshot.owner_id,
                     content_sha256=first.source_content_sha256, geometry_sha256=first.source_geometry_sha256,
                     quantity=snapshot.semantics.quantity, unit=snapshot.semantics.unit_code,
                     coverage='full_volume' if config['source'].slice_index is None else 'single_slice')],
        parameters={k: v['value'] for k, v in workflow['parameters'].items()}))
    descriptors = []
    for p in outputs:
        transform = json.loads(p.evidence_json)['prediction']
        descriptors.append(dict(port=p.output_id, reference_id=p.job_id + ':' + p.output_id,
            content_sha256=content_digest(p.labels.values), geometry_sha256=geometry_digest(p.labels.values.shape, p.labels.affine),
            coverage=p.labels.coverage, transform_sha256=hashlib.sha256(canonical(transform).encode()).hexdigest()))
    for name, plane in evidence.get('selected_planes', {}).items():
        digest = hashlib.sha256(canonical(plane).encode()).hexdigest()
        descriptors.append(dict(port=name, reference_id=first.job_id + ':' + name, content_sha256=digest,
            geometry_sha256=geometry_digest((1, *snapshot.values.shape[1:]), plane['affine_xyz_lps_mm']),
            coverage='single_slice', transform_sha256=digest))
    result = RunResult.from_dict(dict(envelope, kind='run_result', run_id=first.job_id, status='succeeded',
                                     finished_at=finished_at, outputs=descriptors, error_code=None, message=None))
    record = canonical({**evidence, 'workflow': workflow, 'workflow_sha256': workflow_hash,
                        'run_request': request.to_dict(), 'run_result': result.to_dict()})
    return tuple(replace(p, run_evidence_json=record) for p in outputs)
