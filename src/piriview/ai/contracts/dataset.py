"""Immutable dataset snapshots and leakage-safe split assignments."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping

from piriview.core.provenance import Attribution, attribution_from_dict

from .common import (
    ContractError, base_record, digest, envelope, freeze_json, issue, positive_integer,
    record_identifier, require_keys, require_object, required_text, string_tuple,
    thaw_json, utc_timestamp,
)


class TargetRole(str, Enum):
    REFERENCE = "reference"
    PREDICTION = "prediction"
    REVIEWED_CORRECTION = "reviewed_correction"


class TargetCompleteness(str, Enum):
    UNSPECIFIED = "unspecified"
    MISSING = "missing"
    PARTIAL = "partial"
    COMPLETE_POSITIVE = "complete_positive"
    COMPLETE_NEGATIVE = "complete_negative"


def _enum(enum_type, value: Any, pointer: str):
    try:
        return enum_type(value)
    except ContractError:
        raise
    except (TypeError, ValueError) as error:
        raise issue("invalid_enum", pointer, f"Expected one of: {', '.join(item.value for item in enum_type)}.") from error


def attribution_to_dict(value: Attribution) -> dict[str, str]:
    return {
        "user_id": value.user_id, "username": value.username,
        "recorded_at": value.recorded_at, "origin": value.origin,
    }


def parse_attribution(value: Any, pointer: str) -> Attribution:
    value = require_object(value, pointer)
    try:
        result = attribution_from_dict(dict(value))
        if result.recorded_at:
            utc_timestamp(result.recorded_at, pointer + "/recorded_at")
        return result
    except ContractError:
        raise
    except (TypeError, ValueError) as error:
        raise issue("invalid_attribution", pointer, "Expected an immutable creator attribution.") from error


@dataclass(frozen=True)
class ContentReference:
    reference_id: str
    sha256: str
    geometry_sha256: str | None = None

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "ContentReference":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"reference_id", "sha256"}, optional={"geometry_sha256"}, pointer=pointer)
        return cls(
            record_identifier(payload["reference_id"], pointer + "/reference_id"),
            digest(payload["sha256"], pointer + "/sha256"),
            digest(payload.get("geometry_sha256"), pointer + "/geometry_sha256", optional=True),
        )

    def to_dict(self) -> dict[str, Any]:
        result = {"reference_id": self.reference_id, "sha256": self.sha256}
        if self.geometry_sha256 is not None:
            result["geometry_sha256"] = self.geometry_sha256
        return result


@dataclass(frozen=True)
class TargetRecord:
    reference_id: str | None
    annotation_revision: int | None
    role: TargetRole
    completeness: TargetCompleteness
    coverage: str | None

    def __post_init__(self) -> None:
        values = (self.reference_id, self.annotation_revision, self.coverage)
        if self.completeness is TargetCompleteness.MISSING and any(item is not None for item in values):
            raise issue("invalid_missing_target", "", "Missing targets cannot reference annotation content or coverage.")
        if self.completeness is not TargetCompleteness.MISSING and any(item is None for item in values):
            raise issue("incomplete_target_record", "", "Present targets require reference, revision and coverage.")

    @classmethod
    def from_dict(cls, payload: Any, pointer: str) -> "TargetRecord":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"reference_id", "annotation_revision", "role", "completeness", "coverage"}, pointer=pointer)
        reference_id = None if payload["reference_id"] is None else record_identifier(payload["reference_id"], pointer + "/reference_id")
        revision = None if payload["annotation_revision"] is None else positive_integer(payload["annotation_revision"], pointer + "/annotation_revision")
        coverage = None if payload["coverage"] is None else required_text(payload["coverage"], pointer + "/coverage")
        return cls(reference_id, revision, _enum(TargetRole, payload["role"], pointer + "/role"), _enum(TargetCompleteness, payload["completeness"], pointer + "/completeness"), coverage)

    def to_dict(self) -> dict[str, Any]:
        return {
            "reference_id": self.reference_id, "annotation_revision": self.annotation_revision,
            "role": self.role.value, "completeness": self.completeness.value,
            "coverage": self.coverage,
        }


@dataclass(frozen=True)
class CaseRecord:
    case_id: str
    patient_group_id: str | None
    inputs: Mapping[str, ContentReference]
    targets: Mapping[str, TargetRecord]

    @classmethod
    def from_dict(cls, payload: Any, pointer: str, *, allow_empty_inputs=False) -> "CaseRecord":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"case_id", "patient_group_id", "inputs", "targets"}, pointer=pointer)
        inputs = require_object(payload["inputs"], pointer + "/inputs")
        targets = require_object(payload["targets"], pointer + "/targets")
        if not inputs and not (allow_empty_inputs and targets and any(
                isinstance(t, Mapping) and t.get('reference_id') for t in targets.values())):
            raise issue("empty_collection", pointer + "/inputs", "A case requires at least one input.")
        return cls(
            record_identifier(payload["case_id"], pointer + "/case_id"),
            None if payload["patient_group_id"] is None else record_identifier(payload["patient_group_id"], pointer + "/patient_group_id"),
            MappingProxyType({record_identifier(key, pointer + "/inputs"): ContentReference.from_dict(value, f"{pointer}/inputs/{key}") for key, value in inputs.items()}),
            MappingProxyType({record_identifier(key, pointer + "/targets"): TargetRecord.from_dict(value, f"{pointer}/targets/{key}") for key, value in targets.items()}),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id, "patient_group_id": self.patient_group_id,
            "inputs": {key: value.to_dict() for key, value in self.inputs.items()},
            "targets": {key: value.to_dict() for key, value in self.targets.items()},
        }


@dataclass(frozen=True)
class SplitAssignment:
    train_groups: tuple[str, ...]
    validation_groups: tuple[str, ...]
    test_groups: tuple[str, ...]

    def __post_init__(self) -> None:
        groups = self.train_groups + self.validation_groups + self.test_groups
        if len(groups) != len(set(groups)):
            raise issue("group_leakage", "", "A patient group may appear in only one partition.")

    @classmethod
    def from_dict(cls, payload: Any, pointer: str = "/split") -> "SplitAssignment":
        payload = require_object(payload, pointer)
        require_keys(payload, required={"train_groups", "validation_groups", "test_groups"}, pointer=pointer)
        return cls(
            string_tuple(payload["train_groups"], pointer + "/train_groups"),
            string_tuple(payload["validation_groups"], pointer + "/validation_groups"),
            string_tuple(payload["test_groups"], pointer + "/test_groups"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "train_groups": list(self.train_groups),
            "validation_groups": list(self.validation_groups),
            "test_groups": list(self.test_groups),
        }


@dataclass(frozen=True)
class DatasetSnapshot:
    dataset_id: str
    revision: int
    created_at: str
    created_by: Attribution
    cases: tuple[CaseRecord, ...]
    split: SplitAssignment
    content_sha256: str
    metadata: Mapping[str, Any]
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    KIND = "dataset_snapshot"

    def __post_init__(self) -> None:
        case_ids = [case.case_id.casefold() for case in self.cases]
        if len(case_ids) != len(set(case_ids)):
            raise issue("duplicate_case", "/cases", "Case identifiers must be unique.")
        known_groups = {case.patient_group_id for case in self.cases if case.patient_group_id is not None}
        assigned = set(self.split.train_groups + self.split.validation_groups + self.split.test_groups)
        unknown = sorted(assigned - known_groups)
        if unknown:
            raise issue("unknown_split_group", "/split", "Split references unknown groups: " + ", ".join(unknown) + ".")
        ungrouped = sorted(case.case_id for case in self.cases if case.patient_group_id is None)
        if ungrouped and 'batch_dataset_v4' not in self.required_features:
            raise issue("missing_patient_group", "/cases", "Snapshot splitting requires patient groups for: " + ", ".join(ungrouped) + ".")

    @classmethod
    def from_dict(cls, payload: Any) -> "DatasetSnapshot":
        payload = require_object(payload)
        features, ext = envelope(payload, cls.KIND, required={"dataset_id", "revision", "created_at", "created_by", "cases", "split", "content_sha256", "metadata"}, supported_features={'batch_dataset_v4'})
        cases = payload["cases"]
        if not isinstance(cases, list) or not cases:
            raise issue("empty_collection", "/cases", "Dataset snapshot requires cases.")
        return cls(
            record_identifier(payload["dataset_id"], "/dataset_id"),
            positive_integer(payload["revision"], "/revision"),
            utc_timestamp(payload["created_at"], "/created_at"),
            parse_attribution(payload["created_by"], "/created_by"),
            tuple(CaseRecord.from_dict(item, f"/cases/{index}",
                  allow_empty_inputs='batch_dataset_v4' in features) for index, item in enumerate(cases)),
            SplitAssignment.from_dict(payload["split"]),
            digest(payload["content_sha256"], "/content_sha256"),
            freeze_json(require_object(payload["metadata"], "/metadata"), "/metadata"),
            features, ext,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **base_record(self, self.KIND), "dataset_id": self.dataset_id,
            "revision": self.revision, "created_at": self.created_at,
            "created_by": attribution_to_dict(self.created_by),
            "cases": [case.to_dict() for case in self.cases],
            "split": self.split.to_dict(), "content_sha256": self.content_sha256,
            "metadata": thaw_json(self.metadata),
        }
