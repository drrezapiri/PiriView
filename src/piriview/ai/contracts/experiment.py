"""Training experiment and evaluation evidence contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from piriview.core.provenance import Attribution

from .common import (
    base_record, digest, envelope, finite_number, freeze_json, issue,
    record_identifier, require_keys, require_object, required_text, thaw_json,
    utc_timestamp, uuid_text,
)
from .dataset import attribution_to_dict, parse_attribution


class InitializationMode(str, Enum):
    SCRATCH = "scratch"
    PRETRAINED = "pretrained"
    RESUME = "resume"


@dataclass(frozen=True)
class Initialization:
    mode: InitializationMode
    parent_package_sha256: str | None
    checkpoint_sha256: str | None

    def __post_init__(self) -> None:
        if self.mode is InitializationMode.SCRATCH and (self.parent_package_sha256 is not None or self.checkpoint_sha256 is not None):
            raise issue("invalid_initialization", "", "Scratch initialization cannot reference parent weights.")
        if self.mode is InitializationMode.PRETRAINED and (self.parent_package_sha256 is None or self.checkpoint_sha256 is not None):
            raise issue("invalid_initialization", "", "Pretrained initialization requires one parent package digest.")
        if self.mode is InitializationMode.RESUME and self.checkpoint_sha256 is None:
            raise issue("invalid_initialization", "", "Resume initialization requires a checkpoint digest.")

    @classmethod
    def from_dict(cls, payload: Any, pointer: str = "/initialization") -> "Initialization":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"mode", "parent_package_sha256", "checkpoint_sha256"}, pointer=pointer)
        try:
            mode = InitializationMode(payload["mode"])
        except (TypeError, ValueError) as error:
            raise issue("invalid_enum", pointer + "/mode", "Expected scratch, pretrained or resume.") from error
        return cls(
            mode,
            digest(payload["parent_package_sha256"], pointer + "/parent_package_sha256", optional=True),
            digest(payload["checkpoint_sha256"], pointer + "/checkpoint_sha256", optional=True),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode.value, "parent_package_sha256": self.parent_package_sha256, "checkpoint_sha256": self.checkpoint_sha256}


@dataclass(frozen=True)
class TrainingExperiment:
    experiment_id: str
    created_at: str
    created_by: Attribution
    dataset_sha256: str
    split_sha256: str
    recipe_sha256: str
    runtime_sha256: str
    initialization: Initialization
    parameters: Mapping[str, Any]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "training_experiment"

    @classmethod
    def from_dict(cls, payload: Any) -> "TrainingExperiment":
        payload = require_object(payload)
        features, ext = envelope(payload, cls.KIND, required={"experiment_id", "created_at", "created_by", "dataset_sha256", "split_sha256", "recipe_sha256", "runtime_sha256", "initialization", "parameters"})
        return cls(
            uuid_text(payload["experiment_id"], "/experiment_id"),
            utc_timestamp(payload["created_at"], "/created_at"),
            parse_attribution(payload["created_by"], "/created_by"),
            digest(payload["dataset_sha256"], "/dataset_sha256"),
            digest(payload["split_sha256"], "/split_sha256"),
            digest(payload["recipe_sha256"], "/recipe_sha256"),
            digest(payload["runtime_sha256"], "/runtime_sha256"),
            Initialization.from_dict(payload["initialization"]),
            freeze_json(require_object(payload["parameters"], "/parameters"), "/parameters"),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "experiment_id": self.experiment_id,
            "created_at": self.created_at, "created_by": attribution_to_dict(self.created_by),
            "dataset_sha256": self.dataset_sha256, "split_sha256": self.split_sha256,
            "recipe_sha256": self.recipe_sha256, "runtime_sha256": self.runtime_sha256,
            "initialization": self.initialization.to_dict(), "parameters": thaw_json(self.parameters),
        }


class EvaluationCaseStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXCLUDED = "excluded"
    MISSING_TARGET = "missing_target"


@dataclass(frozen=True)
class EvaluationCase:
    case_id: str
    status: EvaluationCaseStatus
    metrics: Mapping[str, float]
    reason: str | None

    def __post_init__(self) -> None:
        if self.status is EvaluationCaseStatus.SUCCEEDED and (not self.metrics or self.reason is not None):
            raise issue("invalid_evaluation_case", "", "Successful cases require metrics and no failure reason.")
        if self.status is not EvaluationCaseStatus.SUCCEEDED and (self.metrics or self.reason is None):
            raise issue("invalid_evaluation_case", "", "Unscored cases require an explicit status reason and no metrics.")

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "EvaluationCase":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"case_id", "status", "metrics", "reason"}, pointer=pointer)
        try:
            status = EvaluationCaseStatus(payload["status"])
        except (TypeError, ValueError) as error:
            raise issue("invalid_enum", pointer + "/status", "Expected succeeded, failed, excluded or missing_target.") from error
        metrics = require_object(payload["metrics"], pointer + "/metrics")
        return cls(
            record_identifier(payload["case_id"], pointer + "/case_id"), status,
            MappingProxyType({record_identifier(key, pointer + "/metrics"): finite_number(value, f"{pointer}/metrics/{key}") for key, value in metrics.items()}),
            None if payload["reason"] is None else required_text(payload["reason"], pointer + "/reason", maximum=2048),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"case_id": self.case_id, "status": self.status.value, "metrics": dict(self.metrics), "reason": self.reason}


@dataclass(frozen=True)
class EvaluationRecord:
    evaluation_id: str
    evaluated_at: str
    experiment_sha256: str
    package_sha256: str
    dataset_sha256: str
    cases: tuple[EvaluationCase, ...]
    aggregate_metrics: Mapping[str, float]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "evaluation"

    @property
    def status_counts(self) -> Mapping[EvaluationCaseStatus, int]:
        counts = {status: 0 for status in EvaluationCaseStatus}
        for case in self.cases:
            counts[case.status] += 1
        return MappingProxyType(counts)

    def __post_init__(self) -> None:
        case_ids = [case.case_id.casefold() for case in self.cases]
        if not case_ids or len(case_ids) != len(set(case_ids)):
            raise issue("invalid_evaluation_cases", "/cases", "Evaluation cases must be non-empty and unique.")
        if not any(case.status is EvaluationCaseStatus.SUCCEEDED for case in self.cases):
            raise issue("no_successful_cases", "/cases", "Evaluation requires at least one successfully scored case.")

    @classmethod
    def from_dict(cls, payload: Any) -> "EvaluationRecord":
        payload = require_object(payload)
        features, ext = envelope(payload, cls.KIND, required={"evaluation_id", "evaluated_at", "experiment_sha256", "package_sha256", "dataset_sha256", "cases", "aggregate_metrics"})
        cases = payload["cases"]
        if not isinstance(cases, list):
            raise issue("invalid_type", "/cases", "Expected a JSON array.")
        aggregates = require_object(payload["aggregate_metrics"], "/aggregate_metrics")
        return cls(
            uuid_text(payload["evaluation_id"], "/evaluation_id"),
            utc_timestamp(payload["evaluated_at"], "/evaluated_at"),
            digest(payload["experiment_sha256"], "/experiment_sha256"),
            digest(payload["package_sha256"], "/package_sha256"),
            digest(payload["dataset_sha256"], "/dataset_sha256"),
            tuple(EvaluationCase.from_dict(item, f"/cases/{index}") for index, item in enumerate(cases)),
            MappingProxyType({record_identifier(key, "/aggregate_metrics"): finite_number(value, f"/aggregate_metrics/{key}") for key, value in aggregates.items()}),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "evaluation_id": self.evaluation_id,
            "evaluated_at": self.evaluated_at, "experiment_sha256": self.experiment_sha256,
            "package_sha256": self.package_sha256, "dataset_sha256": self.dataset_sha256,
            "cases": [case.to_dict() for case in self.cases],
            "aggregate_metrics": dict(self.aggregate_metrics),
        }
