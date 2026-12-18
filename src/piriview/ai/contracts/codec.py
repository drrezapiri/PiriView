"""Strict schema-2.0 dispatch and canonical serialization."""

from __future__ import annotations

from typing import Any

from .common import (
    FORMAT, SCHEMA_VERSION, MigrationRequiredError, Severity, UnsupportedRecordError,
    ValidationIssue, canonical_json, require_object, strict_json_loads,
)
from .dataset import DatasetSnapshot
from .experiment import EvaluationRecord, TrainingExperiment
from .package import ModelPackage, PackageDraft
from .run import RunRequest, RunResult
from .workflow import WorkflowRevision


RECORD_TYPES = {
    PackageDraft.KIND: PackageDraft,
    ModelPackage.KIND: ModelPackage,
    WorkflowRevision.KIND: WorkflowRevision,
    DatasetSnapshot.KIND: DatasetSnapshot,
    RunRequest.KIND: RunRequest,
    RunResult.KIND: RunResult,
    TrainingExperiment.KIND: TrainingExperiment,
    EvaluationRecord.KIND: EvaluationRecord,
}


def decode_record(data: str | bytes) -> Any:
    payload = strict_json_loads(data)
    if payload.get("schema_version") == "1.1":
        raise MigrationRequiredError(ValidationIssue(
            "legacy_manifest", Severity.ERROR, "/schema_version",
            "Legacy donor schema 1.1 requires explicit migration and review.",
            "Complete the missing fields before importing.",
        ))
    if payload.get("format") != FORMAT:
        raise UnsupportedRecordError(ValidationIssue(
            "unsupported_format", Severity.ERROR, "/format", f"Expected {FORMAT!r}.",
        ))
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise UnsupportedRecordError(ValidationIssue(
            "unsupported_schema", Severity.ERROR, "/schema_version",
            f"Schema {payload.get('schema_version')!r} is unsupported; expected {SCHEMA_VERSION}.",
        ))
    kind = payload.get("kind")
    model = RECORD_TYPES.get(kind)
    if model is None:
        raise UnsupportedRecordError(ValidationIssue(
            "unsupported_kind", Severity.ERROR, "/kind", f"Record kind {kind!r} is unsupported.",
        ))
    return model.from_dict(require_object(payload))


def encode_record(record: Any) -> bytes:
    if not isinstance(record, tuple(RECORD_TYPES.values())):
        raise TypeError("Unsupported AI contract record")
    return canonical_json(record)
