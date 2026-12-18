"""Registered training choices and task capabilities, separate from runtime hardware."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TaskPortCapability:
    kind: str
    minimum: int = 1
    maximum: int = 1
    value_types: tuple[str, ...] = ()

    def __post_init__(self):
        if self.kind not in {"image", "segmentation", "case_field"}:
            raise ValueError("Unsupported task capability kind")
        if (
            type(self.minimum) is not int
            or type(self.maximum) is not int
            or not 0 <= self.minimum <= self.maximum <= 128
        ):
            raise ValueError("Declare bounded task capability counts")
        if type(self.value_types) is not tuple or set(self.value_types) - {
            "categorical",
            "scalar",
            "boolean",
            "text",
        }:
            raise ValueError("Declare supported case-field value types")

    def accepts(self, variable):
        return variable.kind == self.kind and (
            not self.value_types or variable.value_type in self.value_types
        )


@dataclass(frozen=True)
class TrainingModelCapability:
    inputs: tuple[TaskPortCapability, ...]
    targets: tuple[TaskPortCapability, ...]

    def __post_init__(self):
        for rules in (self.inputs, self.targets):
            if (
                type(rules) is not tuple
                or not rules
                or any(type(r) is not TaskPortCapability for r in rules)
            ):
                raise ValueError("Declare typed input and target capabilities")
            for i, first in enumerate(rules):
                if any(
                    first.kind == other.kind
                    and (
                        not first.value_types
                        or not other.value_types
                        or set(first.value_types) & set(other.value_types)
                    )
                    for other in rules[i + 1 :]
                ):
                    raise ValueError("Task capability rules must not overlap")

    def matches(self, task):
        if task is None:
            return False
        for role, rules in (("input", self.inputs), ("target", self.targets)):
            variables = task.selected(role)
            if not variables or any(
                not any(r.accepts(v) for r in rules) for v in variables
            ):
                return False
            if any(
                not r.minimum <= sum(r.accepts(v) for v in variables) <= r.maximum
                for r in rules
            ):
                return False
        return True


@dataclass(frozen=True)
class TrainingModelDescriptor:
    engine_id: str
    model_id: str
    name: str
    backend_id: str
    capability: TrainingModelCapability
    default_epochs: int | None
    configuration: str | None = None
    default_trainer: str | None = None
    description: str = ""
    state: str = "Available"
    reason: str = ""
    supported: bool = True
    training_dimensions: int | None = None
    plan: tuple[tuple[str, object], ...] = ()
    is_default: bool = False

    def __post_init__(self):
        from piriview.ai.contracts.common import record_identifier, required_text

        for value in (self.engine_id, self.model_id, self.backend_id):
            record_identifier(value, "/training_model/identity")
        required_text(self.name, "/training_model/name", maximum=128)
        if type(self.capability) is not TrainingModelCapability:
            raise ValueError("Declare a typed training model capability")
        if self.default_epochs is not None and (
            type(self.default_epochs) is not int
            or not 1 <= self.default_epochs <= 100000
        ):
            raise ValueError("Declare a bounded model epoch default")


def effective_task(configuration):
    """Read legacy prepared experiments without rewriting their saved configuration."""
    if configuration.task is not None:
        return configuration.task
    prep = configuration.preparation
    if prep is None or configuration.dataset is None:
        return None
    from piriview.ai.contracts.task import (
        TaskAssignment,
        TaskSignature,
        discover_variables,
    )

    variables = discover_variables(configuration.dataset.snapshot)
    return TaskSignature(
        tuple(
            TaskAssignment(
                v,
                "input"
                if v.kind == "image" and v.name in prep.recipe.channels
                else "target"
                if v.kind == "segmentation" and v.name in prep.recipe.labels
                else "ignore",
            )
            for v in variables
        )
    )
