"""Backend-neutral configuration values used by executable TRAIN stages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from .common import (
    digest,
    freeze_json,
    issue,
    nonnegative_integer,
    record_identifier,
    require_keys,
    require_object,
    required_text,
    thaw_json,
)
from .preparation import ExperimentCaseSelection
from .folds import FoldPlan


@dataclass(frozen=True)
class DatasetInputConfiguration:
    """Identity and reviewed selection for one immutable experiment input.

    The portable bytes remain owned by ``ExperimentDataset``. This value binds a
    pipeline to those bytes without copying a snapshot or storing filesystem paths.
    """

    dataset_id: str
    revision: int
    content_sha256: str
    manifest_sha256: str
    cases: tuple[ExperimentCaseSelection, ...]
    seed: int
    patient_groups_reviewed: bool
    undeclared_references_reviewed: bool = False
    fold_plan: FoldPlan | None = None

    def __post_init__(self) -> None:
        required_text(self.dataset_id, "/dataset_id", maximum=256)
        nonnegative_integer(self.revision, "/revision")
        digest(self.content_sha256, "/content_sha256")
        digest(self.manifest_sha256, "/manifest_sha256")
        if type(self.cases) is not tuple or not self.cases:
            raise issue(
                "invalid_cases",
                "/cases",
                "Choose at least one immutable case selection.",
            )
        if any(type(case) is not ExperimentCaseSelection for case in self.cases):
            raise issue(
                "invalid_cases", "/cases", "Expected typed experiment case selections."
            )
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise issue("duplicate_case", "/cases", "Case selections must be unique.")
        nonnegative_integer(self.seed, "/seed")
        if self.seed >= 2**31:
            raise issue(
                "invalid_seed", "/seed", "Seed must be smaller than 2147483648."
            )
        if type(self.patient_groups_reviewed) is not bool:
            raise issue(
                "invalid_groups",
                "/patient_groups_reviewed",
                "Expected a boolean legacy grouping flag.",
            )
        if self.fold_plan is not None:
            from .folds import FoldPlan

            if type(self.fold_plan) is not FoldPlan:
                raise ValueError("Choose a validated fold plan")
        if type(self.undeclared_references_reviewed) is not bool:
            raise issue(
                "invalid_review",
                "/undeclared_references_reviewed",
                "Expected a boolean reference review.",
            )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "schema_version": 1,
            "dataset_id": self.dataset_id,
            "revision": self.revision,
            "content_sha256": self.content_sha256,
            "manifest_sha256": self.manifest_sha256,
            "cases": [case.to_dict() for case in self.cases],
            "seed": self.seed,
            "patient_groups_reviewed": self.patient_groups_reviewed,
        }
        if self.undeclared_references_reviewed:
            result["undeclared_references_reviewed"] = True
        if self.fold_plan is not None:
            result["fold_plan"] = self.fold_plan.to_dict()
        return result

    @classmethod
    def from_dict(cls, payload: Any) -> DatasetInputConfiguration:
        payload = require_object(payload)
        require_keys(
            payload,
            required={
                "schema_version",
                "dataset_id",
                "revision",
                "content_sha256",
                "manifest_sha256",
                "cases",
                "seed",
                "patient_groups_reviewed",
            },
            optional={"undeclared_references_reviewed", "fold_plan"},
        )
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise issue(
                "unsupported_schema",
                "/schema_version",
                "Expected dataset input schema 1.",
            )
        if type(payload["cases"]) is not list:
            raise issue("invalid_type", "/cases", "Expected a JSON array.")
        try:
            cases = tuple(
                ExperimentCaseSelection.from_dict(case) for case in payload["cases"]
            )
        except ValueError as error:
            raise issue("invalid_cases", "/cases", str(error)) from error
        return cls(
            payload["dataset_id"],
            payload["revision"],
            payload["content_sha256"],
            payload["manifest_sha256"],
            cases,
            payload["seed"],
            payload["patient_groups_reviewed"],
            payload.get("undeclared_references_reviewed", False),
            None
            if payload.get("fold_plan") is None
            else FoldPlan.from_dict(payload["fold_plan"]),
        )


@dataclass(frozen=True)
class TrainingStageConfiguration:
    """Opaque parameters plus logical backend/optional execution-engine identities.

    Generic TRAIN code validates only identities and JSON shape. An engine/backend
    implementation owns all interpretation, environment resolution and readiness.
    """

    backend_id: str
    parameters: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    engine_id: str | None = None

    def __post_init__(self) -> None:
        record_identifier(self.backend_id, "/backend_id")
        if self.engine_id is not None:
            record_identifier(self.engine_id, "/engine_id")
        frozen = freeze_json(self.parameters, "/parameters")
        if not isinstance(frozen, Mapping):
            raise issue("invalid_type", "/parameters", "Expected a JSON object.")
        object.__setattr__(self, "parameters", frozen)

    def to_dict(self) -> dict[str, Any]:
        value = {
            "schema_version": 1,
            "backend_id": self.backend_id,
            "parameters": thaw_json(self.parameters),
        }
        if self.engine_id is not None:
            value["engine_id"] = self.engine_id
        return value

    @classmethod
    def from_dict(cls, payload: Any) -> TrainingStageConfiguration:
        payload = require_object(payload)
        require_keys(
            payload,
            required={"schema_version", "backend_id", "parameters"},
            optional={"engine_id"},
        )
        if type(payload["schema_version"]) is not int or payload["schema_version"] != 1:
            raise issue(
                "unsupported_schema",
                "/schema_version",
                "Expected training configuration schema 1.",
            )
        return cls(
            payload["backend_id"],
            require_object(payload["parameters"], "/parameters"),
            payload.get("engine_id"),
        )
