"""Validate saved run/source/output bindings without consulting model installations."""
import json

from piriview.ai.contracts import RunRequest, RunResult, WorkflowRevision, record_digest
from piriview.ai.execution.geometry import content_digest, geometry_digest


def validate_saved_prediction(provenance, values, affine):
    if provenance is None:
        return
    evidence = json.loads(provenance.evidence_json)
    if not {'run_request', 'run_result', 'workflow', 'workflow_sha256'} <= set(evidence):
        raise ValueError('Saved prediction lacks its canonical run records')
    request = RunRequest.from_dict(evidence['run_request'])
    result = RunResult.from_dict(evidence['run_result'])
    workflow = WorkflowRevision.from_dict(evidence['workflow'])
    if (request.run_id != provenance.run_id or result.run_id != provenance.run_id
            or result.status.value != 'succeeded' or len(request.inputs) != 1
            or request.initiated_by != provenance.initiated_by
            or request.workflow.sha256 != record_digest(workflow)
            or evidence['workflow_sha256'] != request.workflow.sha256):
        raise ValueError('Saved prediction run/workflow identity is inconsistent')
    binding = request.inputs[0]
    if (binding.source_id, binding.content_sha256, binding.geometry_sha256) != (
            provenance.source_id, provenance.source_content_sha256, provenance.source_geometry_sha256):
        raise ValueError('Saved prediction run does not match its source binding')
    pins = {n.node_id: n.component.package_sha256 for n in workflow.nodes if n.component is not None}
    if dict(request.package_digests) != pins:
        raise ValueError('Saved prediction package pins do not match the workflow')
    outputs = [o for o in result.outputs if o.port == provenance.output_id]
    declared = [o for o in workflow.outputs if o.name == provenance.output_id and o.kind.value == 'labelmap']
    if len(outputs) != 1 or len(declared) != 1:
        raise ValueError('Saved prediction output is missing or ambiguous')
    output = outputs[0]
    if (output.reference_id != provenance.run_id + ':' + provenance.output_id
            or output.coverage != provenance.coverage
            or output.geometry_sha256 != geometry_digest(values.shape, affine)):
        raise ValueError('Saved prediction output geometry/coverage is inconsistent')
    if provenance.last_edited_by is None and output.content_sha256 != content_digest(values):
        raise ValueError('Unedited prediction mask differs from its original run output')
