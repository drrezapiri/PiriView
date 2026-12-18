"""Conservative migration of donor schema-1.1 nnU-Net folders."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import stat
from typing import Any, Mapping

from piriview.ai.contracts import ContractError, PackageDraft, strict_json_loads

from .models import ArtifactInspection, RegistryProblem


MAX_DISCOVERY_FILES = 100_000
MAX_DISCOVERY_DEPTH = 16


@dataclass(frozen=True)
class LegacyMigration:
    record: PackageDraft | None
    artifacts: tuple[ArtifactInspection, ...]
    problems: tuple[RegistryProblem, ...]
    warnings: tuple[RegistryProblem, ...]


@dataclass(frozen=True)
class _DetectedStage:
    checkpoint: Path
    plans: Path
    dataset: Path
    dataset_id: str
    dataset_name: str
    trainer_folder: str
    configuration: str
    fold: str


def migrate_legacy_folder(source_root: Path, payload: Mapping[str, Any]) -> LegacyMigration:
    """Map a donor manifest and exact detected files to a non-runnable draft.

    The migration never imports Python or deserializes a checkpoint. It requires
    the manifest's exact stage/configuration/fold/checkpoint claims to match one
    discovered candidate and copies only that checkpoint plus its JSON context.
    """

    problems: list[RegistryProblem] = []
    warnings: list[RegistryProblem] = [RegistryProblem(
        "legacy_manifest_migrated",
        "Donor schema 1.1 was normalized as a draft; runtime qualification remains required.",
        "model.json",
    )]
    if payload.get("schema_version") != "1.1":
        return LegacyMigration(None, (), (
            RegistryProblem("unsupported_legacy_schema", "Only donor schema 1.1 can be migrated."),
        ), ())
    package_id = _identifier(payload.get("model_id"), "imported_model")
    version = str(payload.get("version") or "1.0").strip()
    display_name = str(payload.get("display_name") or package_id).strip()
    if not version or len(version) > 128:
        problems.append(RegistryProblem("invalid_legacy_version", "Legacy model version is invalid."))
    expected_stages = _expected_stages(payload)
    if not expected_stages:
        problems.append(RegistryProblem(
            "legacy_pipeline_missing",
            "The donor manifest does not declare exact pipeline or detected stages.",
        ))
        return LegacyMigration(None, (), tuple(problems), tuple(warnings))
    detected, discovery_problems, ignored_imported_sources = _discover_stages(source_root)
    problems.extend(discovery_problems)
    if ignored_imported_sources:
        warnings.append(RegistryProblem(
            "legacy_imported_source_ignored",
            "Ignored donor ImportedSource mirror trees during checkpoint discovery: "
            + ", ".join(ignored_imported_sources),
        ))
    selected: list[tuple[Mapping[str, Any], _DetectedStage]] = []
    for index, expected in enumerate(expected_stages):
        matches = [candidate for candidate in detected if _stage_matches(expected, candidate)]
        if len(matches) != 1:
            code = "legacy_stage_missing" if not matches else "legacy_stage_ambiguous"
            candidates = ""
            if matches:
                candidates = " Competing paths: " + "; ".join(
                    _relative(source_root, match.checkpoint) for match in matches
                )
            problems.append(RegistryProblem(
                code,
                f"Legacy stage {index + 1} matched {len(matches)} exact artifact sets; expected one."
                + candidates,
            ))
        else:
            selected.append((expected, matches[0]))
    if problems:
        return LegacyMigration(None, (), tuple(problems), tuple(warnings))

    artifacts: list[ArtifactInspection] = []
    components: list[dict[str, Any]] = []
    unresolved = [
        "A PiriView runtime profile has not been independently qualified for these legacy artifacts.",
        "Legacy migration preserves metadata but does not grant trust or prove scientific applicability.",
    ]
    for index, (expected, stage) in enumerate(selected, start=1):
        component_id = _identifier(expected.get("stage_id"), f"stage_{index}")
        dataset_payload = _read_json_object(stage.dataset)
        if dataset_payload is None:
            problems.append(RegistryProblem(
                "legacy_dataset_metadata_invalid",
                f"Stage {index} dataset.json is not a valid bounded JSON object.",
                _relative(source_root, stage.dataset),
            ))
            continue
        labels = _labels(dataset_payload.get("labels"))
        channels = _channels(
            dataset_payload.get("channel_names", dataset_payload.get("modality"))
        )
        if not labels:
            problems.append(RegistryProblem(
                "legacy_labels_missing",
                f"Stage {index} dataset.json does not declare usable labels.",
                _relative(source_root, stage.dataset),
            ))
            continue
        if not channels:
            problems.append(RegistryProblem(
                "legacy_channels_missing",
                f"Stage {index} dataset.json does not declare usable input channels.",
                _relative(source_root, stage.dataset),
            ))
            continue
        normalized_artifacts = []
        for role, source, filename in (
            ("checkpoint", stage.checkpoint, stage.checkpoint.name),
            ("plans", stage.plans, "plans.json"),
            ("dataset_metadata", stage.dataset, "dataset.json"),
        ):
            source_relative = _relative(source_root, source)
            managed_relative = f"components/{component_id}/{filename}"
            size, digest = _hash(source)
            artifact_id = f"{component_id}.{role}"
            normalized_artifacts.append({
                "artifact_id": artifact_id,
                "role": role,
                "path": managed_relative,
                "size_bytes": size,
                "sha256": digest,
            })
            artifacts.append(ArtifactInspection(
                artifact_id, managed_relative, role, size, digest, source_relative
            ))
        dimensions = _stage_dimensions(expected, stage)
        components.append({
            "component_id": component_id,
            "task": "segmentation",
            "inputs": [{
                "name": "image",
                "kind": "image",
                "required": True,
                "spatial_dimensions": dimensions,
                "channels": channels,
                "geometry": "original_reviewed_grid",
            }],
            "outputs": [{
                "name": "labels",
                "kind": "labelmap",
                "required": True,
                "spatial_dimensions": dimensions,
                "labels": labels,
                "geometry": "same_as:image",
                "coverage": "whole_input",
            }],
            "adapter": {
                "id": "nnunet.v2",
                "api_version": 1,
                "framework": "nnunetv2",
                "qualified_runtime_profile": None,
                "dataset_id": stage.dataset_id,
                "configuration": stage.configuration,
                "folds": [stage.fold],
                "checkpoint_name": stage.checkpoint.name,
                "preprocessing_owner": "adapter",
            },
            "artifacts": normalized_artifacts,
            "capabilities": {
                "infer": {
                    "status": "supported",
                    "reason": "Legacy publisher declaration; runtime and artifacts still require qualification.",
                },
                "train_from_scratch": {
                    "status": "undocumented", "reason": "No complete training recipe supplied."
                },
                "initialize_pretrained": {
                    "status": "undocumented", "reason": "Compatibility was not established."
                },
                "resume_checkpoint": {
                    "status": "undocumented", "reason": "Optimizer/runtime state was not established."
                },
            },
        })
        settings = documented_execution_settings(payload, expected)
        if "test_time_augmentation" in settings:
            components[-1]["adapter"]["test_time_augmentation"] = settings["test_time_augmentation"]
        if "empty_prediction_policy" in settings:
            components[-1]["empty_prediction_policy"] = settings["empty_prediction_policy"]
    if problems:
        return LegacyMigration(None, (), tuple(problems), tuple(warnings))

    scientific = payload.get("scientific_registry")
    scientific = scientific if isinstance(scientific, Mapping) else {}
    definition = scientific.get("definition")
    definition = definition if isinstance(definition, Mapping) else {}
    publisher = _publisher_card(payload, scientific, definition)
    if publisher["license"] is None:
        unresolved.append("Model license and redistribution permission are undocumented.")
        warnings.append(RegistryProblem(
            "license_undocumented",
            "The legacy manifest does not document a license; no redistribution right is inferred.",
        ))
    draft_payload = {
        "format": "piriview.ai",
        "schema_version": "2.0",
        "kind": "package_draft",
        "required_features": [],
        "extensions": {
            "org.piriview.legacy": {
                "source_schema": "1.1",
                "registry_target": str(payload.get("registry_target") or ""),
                "manifest_origin": str(payload.get("manifest_origin") or "legacy_model_json"),
            }
        },
        "package_id": package_id,
        "model_version": version,
        "display_name": display_name,
        "publisher_card": publisher,
        "components": components,
        "lineage": {"parent_packages": [], "experiment_ref": None},
        "unresolved": unresolved,
    }
    try:
        record = PackageDraft.from_dict(draft_payload)
    except ContractError as error:
        problems.extend(
            RegistryProblem(issue.code, issue.message, issue.pointer)
            for issue in error.issues
        )
        record = None
    return LegacyMigration(record, tuple(artifacts), tuple(problems), tuple(warnings))


def documented_execution_settings(payload, stage):
    """Normalize exact donor declarations only; unknown prose stays undocumented."""
    settings = {}
    tta = stage.get("test_time_augmentation")
    if type(tta) is bool:
        settings["test_time_augmentation"] = tta
    elif isinstance(tta, str) and tta.strip().casefold() == "disabled (--disable_tta)":
        settings["test_time_augmentation"] = False
    scientific = payload.get("scientific_registry")
    definition = scientific.get("definition") if isinstance(scientific, Mapping) else None
    outputs = definition.get("outputs") if isinstance(definition, Mapping) else None
    policy = stage.get("empty_prediction_policy")
    if policy is None and isinstance(outputs, Mapping):
        policy = outputs.get("empty_prediction_policy")
    if isinstance(policy, str):
        normalized = policy.strip().casefold()
        if normalized in {"failure", "no l3 or empty stage 2 result is failure"}:
            settings["empty_prediction_policy"] = "failure"
        elif normalized == "valid_empty":
            settings["empty_prediction_policy"] = "valid_empty"
    return settings


def recover_legacy_settings(record, payload):
    """Return edited metadata for review; never change an installed record or trust."""
    if (payload.get("schema_version") != "1.1"
            or _identifier(payload.get("model_id"), "imported_model") != record.package_id):
        raise ValueError("Source manifest does not match this legacy package.")
    stages = _expected_stages(payload)
    data = record.to_dict()
    for component in data["components"]:
        adapter = component["adapter"]
        matches = [stage for index, stage in enumerate(stages, start=1)
                   if _identifier(stage.get("stage_id"), f"stage_{index}") == component["component_id"]
                   and str(stage.get("dataset")) == str(adapter.get("dataset_id"))
                   and stage.get("configuration") == adapter.get("configuration")
                   and [str(stage.get("fold"))] == adapter.get("folds")
                   and stage.get("checkpoint") == adapter.get("checkpoint_name")]
        if len(matches) != 1:
            raise ValueError("Source stage identity/configuration/fold/checkpoint is missing or ambiguous.")
        for key, value in documented_execution_settings(payload, matches[0]).items():
            target = adapter if key == "test_time_augmentation" else component
            if key in target and target[key] is not None and (
                    type(target[key]) is not type(value) or target[key] != value):
                raise ValueError(f"Existing {key} conflicts with the source; review it explicitly.")
            target[key] = value
    return data


def _expected_stages(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    pipeline = payload.get("pipeline")
    stages = pipeline.get("stages") if isinstance(pipeline, Mapping) else None
    if not isinstance(stages, list) or not stages:
        scientific = payload.get("scientific_registry")
        definition = scientific.get("definition") if isinstance(scientific, Mapping) else None
        nested = definition.get("pipeline") if isinstance(definition, Mapping) else None
        stages = nested.get("stages") if isinstance(nested, Mapping) else None
    if not isinstance(stages, list) or not stages:
        stages = payload.get("detected_stages")
    return [stage for stage in stages if isinstance(stage, Mapping)] if isinstance(stages, list) else []


def _discover_stages(
    root: Path,
) -> tuple[list[_DetectedStage], list[RegistryProblem], list[str]]:
    search_root = root / "nnUNet_results"
    if not search_root.is_dir():
        search_root = root
    candidates: list[_DetectedStage] = []
    problems: list[RegistryProblem] = []
    ignored_imported_sources: list[str] = []
    seen_files = 0
    for directory, directory_names, filenames in os.walk(search_root, followlinks=False):
        current = Path(directory)
        try:
            relative_depth = len(current.relative_to(search_root).parts)
        except ValueError:
            problems.append(RegistryProblem("unsafe_legacy_path", "Legacy discovery escaped its root."))
            break
        if relative_depth > MAX_DISCOVERY_DEPTH:
            directory_names[:] = []
            continue
        safe_directories = []
        for name in directory_names:
            if name.casefold() == "importedsource":
                ignored_imported_sources.append(_relative(root, current / name))
                continue
            info = (current / name).lstat()
            if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
                problems.append(RegistryProblem(
                    "unsafe_source_link", "Legacy nnU-Net discovery encountered a linked directory.",
                    _relative(root, current / name),
                ))
            else:
                safe_directories.append(name)
        directory_names[:] = safe_directories
        seen_files += len(filenames)
        if seen_files > MAX_DISCOVERY_FILES:
            problems.append(RegistryProblem(
                "legacy_discovery_limit", "Legacy folder contains too many files to inspect safely."
            ))
            break
        for filename in filenames:
            if filename not in {"checkpoint_final.pth", "checkpoint_best.pth"}:
                continue
            checkpoint = current / filename
            info = checkpoint.lstat()
            if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode) or _is_reparse(info):
                problems.append(RegistryProblem(
                    "unsafe_source_link", "Legacy checkpoint is not a safe regular file.",
                    _relative(root, checkpoint),
                ))
                continue
            plans = _find_context(checkpoint.parent, search_root, "plans.json")
            dataset = _find_context(checkpoint.parent, search_root, "dataset.json")
            if plans is None or dataset is None:
                continue
            parts = checkpoint.relative_to(search_root).parts
            dataset_name = next((part for part in reversed(parts) if re.match(r"^Dataset\d+_", part)), "")
            trainer = next((part for part in reversed(parts) if "__" in part), "")
            fold_part = next((part for part in reversed(parts) if part.startswith("fold_")), "")
            match = re.match(r"^Dataset(\d+)_", dataset_name)
            dataset_id = str(int(match.group(1))) if match else ""
            configuration = trainer.split("__")[-1] if trainer else ""
            candidates.append(_DetectedStage(
                checkpoint, plans, dataset, dataset_id, dataset_name, trainer,
                configuration, fold_part[5:] if fold_part else "",
            ))
    return candidates, problems, sorted(set(ignored_imported_sources), key=str.casefold)


def _stage_dimensions(expected: Mapping[str, Any], detected: _DetectedStage) -> int:
    declared = str(expected.get("dimensionality") or "").strip().casefold()
    if declared.startswith("2") or detected.configuration.casefold() == "2d":
        return 2
    return 3


def _find_context(start: Path, boundary: Path, name: str) -> Path | None:
    current = start
    while True:
        candidate = current / name
        if candidate.exists():
            info = candidate.lstat()
            if stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode) and not _is_reparse(info):
                return candidate
            return None
        if current == boundary:
            return None
        if boundary not in current.parents:
            return None
        current = current.parent


def _stage_matches(expected: Mapping[str, Any], detected: _DetectedStage) -> bool:
    pairs = (
        (expected.get("dataset"), detected.dataset_id),
        (expected.get("dataset_name"), detected.dataset_name),
        (expected.get("trainer_folder"), detected.trainer_folder),
        (expected.get("configuration"), detected.configuration),
        (expected.get("fold"), detected.fold),
        (expected.get("checkpoint"), detected.checkpoint.name),
    )
    checked = 0
    for expected_value, detected_value in pairs:
        text = str(expected_value or "").strip()
        if text:
            checked += 1
            if text != detected_value:
                return False
    return checked >= 3 and bool(str(expected.get("checkpoint") or "").strip())


def _labels(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, Mapping):
        return []
    result: list[tuple[int, str]] = []
    for key, item in value.items():
        if isinstance(item, int) and not isinstance(item, bool):
            result.append((item, str(key)))
        elif str(key).isdigit():
            result.append((int(str(key)), str(item)))
    return [
        {"value": number, "name": name or f"label_{number}"}
        for number, name in sorted(set(result))
        if number >= 0
    ]


def _channels(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, Mapping):
        return []
    ordered: list[tuple[int, str]] = []
    for key, item in value.items():
        if str(key).isdigit():
            ordered.append((int(str(key)), str(item)))
        elif str(item).isdigit():
            ordered.append((int(str(item)), str(key)))
    result = []
    for index, name in sorted(ordered):
        is_ct = name.strip().casefold() in {"ct", "computed tomography"}
        result.append({
            "name": _token(name, f"channel_{index}"),
            "quantity": "ct_attenuation" if is_ct else "image_intensity",
            "unit": "HU" if is_ct else "unknown",
        })
    return result


def _publisher_card(
    payload: Mapping[str, Any], scientific: Mapping[str, Any], definition: Mapping[str, Any]
) -> dict[str, Any]:
    developer = str(
        definition.get("developer") or scientific.get("developer") or "Undocumented"
    ).strip()
    references = []
    for candidate in (
        definition.get("publication"), scientific.get("publication"),
        definition.get("reference"), scientific.get("reference"),
    ):
        if isinstance(candidate, str) and candidate.strip() and candidate.strip() not in references:
            references.append(candidate.strip())
    intended_use = str(
        definition.get("intended_purpose")
        or scientific.get("intended_purpose")
        or payload.get("task")
        or "Legacy intended use is undocumented."
    ).strip()
    details: dict[str, Any] = {}
    for key in ("training", "annotation", "validation", "limitations"):
        value = definition.get(key, scientific.get(key))
        if isinstance(value, (Mapping, list)):
            details[key] = value
    return {
        "authors": [developer],
        "organization": definition.get("organization") or scientific.get("organization"),
        "license": payload.get("license") or definition.get("license") or scientific.get("license"),
        "references": references,
        "status": str(definition.get("status") or scientific.get("status") or "experimental"),
        "intended_use": intended_use,
        **details,
    }


def _read_json_object(path: Path) -> Mapping[str, Any] | None:
    try:
        value = strict_json_loads(path.read_bytes())
    except (OSError, ContractError):
        return None
    return value if isinstance(value, Mapping) else None


def _hash(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while block := handle.read(4 * 1024 * 1024):
            size += len(block)
            digest.update(block)
    return size, digest.hexdigest()


def _relative(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _identifier(value: Any, fallback: str) -> str:
    text = re.sub(r"[^a-z0-9._-]+", "_", str(value or fallback).strip().lower())
    text = text.strip("._-") or fallback
    if text.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL"}:
        return fallback
    return text[:128]


def _token(value: Any, fallback: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or fallback).strip())
    return (text.strip("_-") or fallback)[:128]


def _is_reparse(info: os.stat_result) -> bool:
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(flag and getattr(info, "st_file_attributes", 0) & flag)
