"""Whole TRAIN graph diagnostics, independent of execution and presentation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import ContractError, Severity, ValidationIssue
from .pipeline import PipelineSpec


@dataclass(frozen=True)
class PipelineValidationResult:
    """Structural errors and saveable incompleteness; never runtime readiness.

    Pointers address the schema-1 declaration arrays, whose stable IDs are retained
    in the pipeline. Consumers can resolve these references without display names.
    An error-free report does not establish configured trainers, bound data,
    supported stage implementations, runtime qualification or permission to run.
    """

    issues: tuple[ValidationIssue, ...] = ()

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == Severity.ERROR)

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.severity == Severity.WARNING)

    @property
    def is_structurally_valid(self) -> bool:
        return not self.errors


def validate_pipeline(value: Any) -> PipelineValidationResult:
    """Validate a PipelineSpec or its serialized dict without loading any data.

    Reuse the exact stage/config/port/container codecs for local invariants. Invalid
    records return their existing fail-fast ContractError diagnostics; global graph
    checks only run after local coherence is established. No alternative schema,
    implicit conversion, configuration registry or backend lookup is introduced.
    Cycles are errors. Required-input gaps, empty graphs and isolated stages are
    warnings so coherent work-in-progress graphs remain saveable. Serialization
    itself does not certify a DAG; even an invalid cyclic draft can be inspected
    and round-tripped for repair without changing identities.
    """
    try:
        pipeline = PipelineSpec.from_dict(value.to_dict() if type(value) is PipelineSpec else value)
    except ContractError as error:
        return PipelineValidationResult(error.issues)

    issues = []
    if not pipeline.stages:
        issues.append(ValidationIssue("empty_pipeline", Severity.WARNING, "/stages",
                                      "The pipeline has no stages yet."))
    incoming = set()
    incident = set()
    adjacency = {stage.stage_id: [] for stage in pipeline.stages}
    for index, connection in enumerate(pipeline.connections):
        incoming.add((connection.target_stage_id, connection.target_port_id))
        incident.update((connection.source_stage_id, connection.target_stage_id))
        adjacency[connection.source_stage_id].append((connection.target_stage_id, index))
    for index, stage in enumerate(pipeline.stages):
        for port_index, port in enumerate(stage.inputs):
            if port.required and (stage.stage_id, port.port_id) not in incoming:
                issues.append(ValidationIssue("missing_required_input", Severity.WARNING,
                    f"/stages/{index}/inputs/{port_index}",
                    f"Required input {stage.stage_id}/{port.port_id} has no producer."))
        if len(pipeline.stages) > 1 and stage.stage_id not in incident:
            issues.append(ValidationIssue("disconnected_stage", Severity.WARNING,
                f"/stages/{index}", f"Stage {stage.stage_id} has no incident connections."))

    # Iterative DFS reports back-edge witnesses, not an execution order or planner.
    # No recursion limit on long drafts; declaration order makes diagnostics stable.
    visited = set()
    active = {}
    path = []
    for stage in pipeline.stages:
        if stage.stage_id in visited:
            continue
        visited.add(stage.stage_id)
        active[stage.stage_id] = 0
        path.append(stage.stage_id)
        stack = [iter(adjacency[stage.stage_id])]
        while stack:
            edge = next(stack[-1], None)
            if edge is None:
                stack.pop()
                del active[path.pop()]
                continue
            target, index = edge
            if target in active:
                witness = (*path[active[target]:], target)
                issues.append(ValidationIssue("pipeline_cycle", Severity.ERROR,
                    f"/connections/{index}", "Prohibited dataflow cycle: " + " → ".join(witness) + "."))
            elif target not in visited:
                visited.add(target)
                active[target] = len(path)
                path.append(target)
                stack.append(iter(adjacency[target]))
    return PipelineValidationResult(tuple(issues))
