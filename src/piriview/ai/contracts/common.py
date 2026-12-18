"""Shared immutable values and strict JSON helpers for PiriView AI contracts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
import hashlib
import json
import math
from pathlib import PurePosixPath
import re
from types import MappingProxyType
from typing import Any, Mapping
from uuid import UUID


FORMAT = "piriview.ai"
SCHEMA_VERSION = "2.0"
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_JSON_DEPTH = 32
MAX_GRAPH_NODES = 128
MAX_GRAPH_EDGES = 512
MAX_ARTIFACTS = 10_000
IDENTIFIER_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}")
TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
DIGEST_RE = re.compile(r"[0-9a-f]{64}")
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    severity: Severity
    pointer: str
    message: str
    resolution: str | None = None

    def to_dict(self) -> dict[str, Any]:
        result = {
            "code": self.code,
            "severity": self.severity.value,
            "pointer": self.pointer,
            "message": self.message,
        }
        if self.resolution is not None:
            result["resolution"] = self.resolution
        return result


class ContractError(ValueError):
    """A validation failure with stable machine-readable issues."""

    def __init__(self, *issues: ValidationIssue):
        if not issues:
            raise TypeError("ContractError requires at least one issue")
        self.issues = tuple(issues)
        super().__init__("; ".join(issue.message for issue in self.issues))


class UnsupportedRecordError(ContractError):
    pass


class MigrationRequiredError(ContractError):
    pass


def issue(code: str, pointer: str, message: str, resolution: str | None = None) -> ContractError:
    return ContractError(ValidationIssue(code, Severity.ERROR, pointer, message, resolution))


def require_object(value: Any, pointer: str = "") -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise issue("invalid_type", pointer, "Expected a JSON object.")
    return value


def require_keys(
    value: Mapping[str, Any],
    *,
    required: set[str],
    optional: set[str] = frozenset(),
    pointer: str = "",
) -> None:
    missing = sorted(required - set(value))
    unknown = sorted(set(value) - required - optional)
    issues = []
    if missing:
        issues.append(ValidationIssue(
            "missing_field", Severity.ERROR, pointer,
            "Missing required field(s): " + ", ".join(missing) + ".",
        ))
    if unknown:
        issues.append(ValidationIssue(
            "unknown_field", Severity.ERROR, pointer,
            "Unknown field(s): " + ", ".join(unknown) + ".",
            "Put optional namespaced data under extensions.",
        ))
    if issues:
        raise ContractError(*issues)


def required_text(value: Any, pointer: str, *, maximum: int = 512) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise issue("invalid_text", pointer, f"Expected non-empty text of at most {maximum} characters.")
    if any(char in value for char in "\x00\r\n\t"):
        raise issue("invalid_text", pointer, "Text contains a forbidden control character.")
    return value


def optional_text(value: Any, pointer: str, *, maximum: int = 4096) -> str | None:
    return None if value is None else required_text(value, pointer, maximum=maximum)


def record_identifier(value: Any, pointer: str) -> str:
    value = required_text(value, pointer, maximum=128)
    if not IDENTIFIER_RE.fullmatch(value) or value in {".", ".."}:
        raise issue(
            "invalid_identifier", pointer,
            "Expected a lowercase identifier containing letters, numbers, dots, underscores or hyphens.",
        )
    if value.split(".")[0].upper() in WINDOWS_RESERVED:
        raise issue("reserved_identifier", pointer, "Identifier conflicts with a reserved Windows name.")
    return value


def token(value: Any, pointer: str) -> str:
    value = required_text(value, pointer, maximum=128)
    if not TOKEN_RE.fullmatch(value):
        raise issue("invalid_token", pointer, "Expected letters, numbers, underscores or hyphens.")
    return value


def positive_integer(value: Any, pointer: str, *, maximum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise issue("invalid_integer", pointer, "Expected a positive integer.")
    if maximum is not None and value > maximum:
        raise issue("limit_exceeded", pointer, f"Value exceeds the limit of {maximum}.")
    return value


def nonnegative_integer(value: Any, pointer: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise issue("invalid_integer", pointer, "Expected a non-negative integer.")
    return value


def finite_number(value: Any, pointer: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise issue("invalid_number", pointer, "Expected a finite number.")
    return float(value)


def digest(value: Any, pointer: str, *, optional: bool = False) -> str | None:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not DIGEST_RE.fullmatch(value):
        raise issue("invalid_digest", pointer, "Expected a lowercase SHA-256 digest.")
    return value


def uuid_text(value: Any, pointer: str) -> str:
    value = required_text(value, pointer, maximum=36)
    try:
        parsed = UUID(value)
    except (ValueError, AttributeError) as error:
        raise issue("invalid_uuid", pointer, "Expected a UUID.") from error
    if str(parsed) != value:
        raise issue("invalid_uuid", pointer, "UUID must use canonical lowercase text.")
    return value


def utc_timestamp(value: Any, pointer: str) -> str:
    value = required_text(value, pointer, maximum=64)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise issue("invalid_timestamp", pointer, "Expected an ISO-8601 timestamp.") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise issue("invalid_timestamp", pointer, "Timestamp requires an explicit UTC offset.")
    if parsed.utcoffset().total_seconds() != 0:
        raise issue("invalid_timestamp", pointer, "Timestamp must be expressed in UTC.")
    return value


def artifact_path(value: Any, pointer: str) -> str:
    value = required_text(value, pointer, maximum=1024)
    if "\\" in value or ":" in value or "//" in value or value.startswith("/"):
        raise issue("unsafe_artifact_path", pointer, "Artifact path must be a relative POSIX path.")
    path = PurePosixPath(value)
    if not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise issue("unsafe_artifact_path", pointer, "Artifact path contains an unsafe segment.")
    for part in path.parts:
        if part.endswith((" ", ".")) or part.split(".")[0].upper() in WINDOWS_RESERVED:
            raise issue("unsafe_artifact_path", pointer, "Artifact path is unsafe on Windows.")
        if any(ord(char) < 32 for char in part):
            raise issue("unsafe_artifact_path", pointer, "Artifact path contains a control character.")
    return value


def freeze_json(value: Any, pointer: str = "") -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise issue("invalid_number", pointer, "JSON values must be finite.")
        return value
    if isinstance(value, Mapping):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise issue("invalid_key", pointer, "JSON object keys must be strings.")
            result[key] = freeze_json(item, f"{pointer}/{_pointer_part(key)}")
        return MappingProxyType(result)
    if isinstance(value, (list, tuple)):
        return tuple(freeze_json(item, f"{pointer}/{index}") for index, item in enumerate(value))
    raise issue("invalid_json_value", pointer, f"Unsupported JSON value type: {type(value).__name__}.")


def thaw_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw_json(item) for item in value]
    if isinstance(value, Enum):
        return value.value
    return value


def _pointer_part(value: str) -> str:
    return value.replace("~", "~0").replace("/", "~1")


def extensions(value: Any, pointer: str = "/extensions") -> Mapping[str, Any]:
    value = require_object(value, pointer)
    for key in value:
        if not isinstance(key, str) or "." not in key or key.startswith(".") or key.endswith("."):
            raise issue(
                "invalid_extension_name", pointer,
                "Extension keys must be namespaced, for example org.example.feature.",
            )
    return freeze_json(value, pointer)


def envelope(
    payload: Mapping[str, Any],
    kind: str,
    *,
    required: set[str],
    optional: set[str] = frozenset(),
    supported_features: set[str] = frozenset(),
) -> tuple[tuple[str, ...], Mapping[str, Any]]:
    base = {"format", "schema_version", "kind", "required_features", "extensions"}
    require_keys(payload, required=base | required, optional=optional)
    if payload["format"] != FORMAT:
        raise issue("unsupported_format", "/format", f"Expected {FORMAT}.")
    if payload["schema_version"] != SCHEMA_VERSION:
        raise UnsupportedRecordError(ValidationIssue(
            "unsupported_schema", Severity.ERROR, "/schema_version",
            f"Schema {payload['schema_version']!r} is not supported; expected {SCHEMA_VERSION}.",
        ))
    if payload["kind"] != kind:
        raise issue("invalid_kind", "/kind", f"Expected record kind {kind}.")
    features = string_tuple(payload["required_features"], "/required_features")
    if set(features) - supported_features:
        raise UnsupportedRecordError(ValidationIssue(
            "unsupported_required_feature", Severity.ERROR, "/required_features",
            "Required feature(s) are not supported: " + ", ".join(features) + ".",
        ))
    return features, extensions(payload["extensions"])


def string_tuple(value: Any, pointer: str, *, allow_empty: bool = True) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise issue("invalid_type", pointer, "Expected a JSON array.")
    result = tuple(required_text(item, f"{pointer}/{index}") for index, item in enumerate(value))
    if not allow_empty and not result:
        raise issue("empty_collection", pointer, "At least one item is required.")
    if len(set(result)) != len(result):
        raise issue("duplicate_value", pointer, "Values must be unique.")
    return result


def _duplicate_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise issue("duplicate_key", f"/{_pointer_part(key)}", f"Duplicate JSON key: {key}.")
        result[key] = value
    return result


def _bad_constant(value: str) -> None:
    raise issue("invalid_number", "", f"JSON constant {value} is not finite.")


def _depth(value: Any, level: int = 1) -> int:
    if isinstance(value, Mapping):
        return max((level, *(_depth(item, level + 1) for item in value.values())))
    if isinstance(value, list):
        return max((level, *(_depth(item, level + 1) for item in value)))
    return level


def strict_json_loads(data: str | bytes) -> Mapping[str, Any]:
    if isinstance(data, bytes):
        if len(data) > MAX_JSON_BYTES:
            raise issue("json_too_large", "", f"JSON exceeds {MAX_JSON_BYTES} bytes.")
        try:
            text = data.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise issue("invalid_utf8", "", "JSON must be valid UTF-8.") from error
    elif isinstance(data, str):
        text = data
        if len(text.encode("utf-8")) > MAX_JSON_BYTES:
            raise issue("json_too_large", "", f"JSON exceeds {MAX_JSON_BYTES} bytes.")
    else:
        raise TypeError("JSON input must be str or bytes")
    try:
        value = json.loads(text, object_pairs_hook=_duplicate_object, parse_constant=_bad_constant)
    except ContractError:
        raise
    except (json.JSONDecodeError, RecursionError) as error:
        raise issue("malformed_json", "", "Malformed JSON.") from error
    value = require_object(value)
    if _depth(value) > MAX_JSON_DEPTH:
        raise issue("json_too_deep", "", f"JSON nesting exceeds {MAX_JSON_DEPTH}.")
    return value


def canonical_json(value: Any) -> bytes:
    value = value.to_dict() if hasattr(value, "to_dict") else thaw_json(value)
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise issue("not_canonicalizable", "", "Value cannot be represented as canonical JSON.") from error


def record_digest(value: Any, *, exclude_field: str = "digest") -> str:
    value = value.to_dict() if hasattr(value, "to_dict") else thaw_json(value)
    if isinstance(value, Mapping):
        value = dict(value)
        value.pop(exclude_field, None)
    return hashlib.sha256(canonical_json(value)).hexdigest()


def base_record(record: Any, kind: str) -> dict[str, Any]:
    return {
        "format": FORMAT,
        "schema_version": SCHEMA_VERSION,
        "kind": kind,
        "required_features": list(record.required_features),
        "extensions": thaw_json(record.extensions),
    }
