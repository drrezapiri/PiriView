"""Engine-neutral deployment contracts using the existing common model package."""

from dataclasses import dataclass
from pathlib import Path

from piriview.ai.contracts.package import ModelComponent


@dataclass(frozen=True)
class DeploymentStrategy:
    strategy_id: str
    name: str
    minimum_folds: int = 1
    maximum_folds: int = 1
    requires_all: bool = False
    recommended: bool = False
    description: str = ""

    def validate(self, selected, completed, planned):
        if (not isinstance(selected, (tuple, list)) or
                any(type(i) is not int for i in selected) or
                len(set(selected)) != len(selected) or
                not self.minimum_folds <= len(selected) <= self.maximum_folds):
            raise ValueError("Select the number of folds supported by this deployment strategy.")
        if not set(selected) <= set(completed):
            raise ValueError("Only compatible Completed folds with verified artifacts can be deployed.")
        if self.requires_all and set(selected) != set(range(planned)):
            raise ValueError("This deployment requires every planned fold to be Completed.")


@dataclass(frozen=True)
class DeploymentBundle:
    """A provider builds components; the common registry owns durable copies."""
    components: tuple[ModelComponent, ...]
    sources: dict[str, Path]
    configuration: dict


@dataclass(frozen=True)
class FoldOutputContext:
    record: dict
    pipeline: object
    ownership: dict


@dataclass(frozen=True)
class TrainingResultsContext:
    identity: str
    root: Path
    engine: object
    plan: object
    folds: tuple[FoldOutputContext, ...]
    experiment_name: str = ""
