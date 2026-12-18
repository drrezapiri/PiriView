"""Nonexecuting portable package authoring and declared-port workflow generation."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import os
from pathlib import Path
import shutil
import tempfile

from .contracts import (
    ModelPackage, PackageDraft, WorkflowRevision, decode_record, encode_record,
    record_digest, validate_workflow,
)
from .registry import LocalModelRegistry, RegistryError
from .registry.service import (
    _artifact_topology_problems, _copy_verified, _flush_directory,
    _hash_regular_file, _safe_directory, _safe_source_file, _safe_artifact_source,
)

PackageRecord = ModelPackage | PackageDraft
_COMMAND_KEYS = frozenset({
    "command", "commands", "runner", "shell", "argv", "executable",
    "script", "python_code", "install_command", "download_command",
})


def validate_package(payload: bytes | str | Mapping) -> PackageRecord:
    """Use the canonical codec; executable declarations are not authorable."""
    if isinstance(payload, Mapping):
        import json
        payload = json.dumps(payload, allow_nan=False)
    record = decode_record(payload)
    if not isinstance(record, (ModelPackage, PackageDraft)):
        raise RegistryError("builder_kind", "Select a package or package-draft JSON.")

    def check(value):
        if isinstance(value, Mapping):
            if any(str(key).casefold() in _COMMAND_KEYS for key in value):
                raise RegistryError("builder_command", "Executable manifest commands are not accepted.")
            for item in value.values():
                check(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                check(item)

    for component in record.components:
        check(component.adapter.to_dict())
    check(record.extensions)
    artifacts = [artifact for component in record.components for artifact in component.artifacts]
    problems = _artifact_topology_problems(artifacts)
    if problems:
        raise RegistryError(problems[0].code, problems[0].message)
    return record


def derive_package(source: PackageRecord, payload: Mapping) -> PackageRecord:
    """An edited installed card is a new version, never an in-place mutation."""
    candidate = validate_package(payload)
    if record_digest(candidate) == record_digest(source):
        return source
    if candidate.package_id != source.package_id:
        raise RegistryError("builder_identity", "A derived version must retain its package ID.")
    if candidate.model_version == source.model_version:
        raise RegistryError("builder_version", "Choose a new model version for changed package metadata.")
    data = candidate.to_dict()
    data["lineage"]["parent_package"] = {
        "package_id": source.package_id, "model_version": source.model_version,
        "sha256": record_digest(source),
    }
    return validate_package(data)


def single_component_workflow(
    package: PackageRecord, *, workflow_id: str, display_name: str,
) -> WorkflowRevision:
    """Generate wiring only when there is no stage-order decision to guess."""
    package = validate_package(package.to_dict())
    if len(package.components) != 1:
        raise RegistryError(
            "builder_multistage", "Multistage packages require an explicitly reviewed workflow JSON."
        )
    component = package.components[0]
    workflow = WorkflowRevision.from_dict({
        "format": "piriview.ai", "schema_version": "2.0", "kind": "workflow",
        "required_features": [], "extensions": {}, "workflow_id": workflow_id,
        "revision": 1, "parent_revision": None, "display_name": display_name,
        "inputs": [port.to_dict() for port in component.inputs],
        "outputs": [
            {"name": port.name, "kind": port.kind.value, "required": port.required,
             "spatial_dimensions": port.spatial_dimensions, "from": "model." + port.name}
            for port in component.outputs
        ],
        "nodes": [{"node_id": "model", "operation": "model.infer", "operation_version": 1,
                   "component": {"package_id": package.package_id,
                                 "model_version": package.model_version,
                                 "component_id": component.component_id,
                                 "package_sha256": record_digest(package)}, "parameters": {}}],
        "edges": [{"from": "input." + port.name, "to": "model." + port.name}
                  for port in component.inputs],
        "parameters": {}, "policies": {"output_adoption": "review_new_owners"},
    })
    validate_workflow(workflow, {(package.package_id, package.model_version): package})
    return workflow


class ModelPackageBuilder:
    """Reuse registry verification; export only explicit files to a new folder."""

    def __init__(self, registry: LocalModelRegistry):
        self.registry = registry

    def recover_imported_settings(self, install_id: str, candidate: PackageRecord) -> PackageRecord:
        """Create an editor-only child draft using exact retained source declarations."""
        from .registry.legacy import recover_legacy_settings
        original = self.registry.load_record(install_id)
        if not isinstance(original, PackageDraft) or not isinstance(candidate, PackageDraft):
            raise RegistryError("builder_draft", "Recovery is available for imported drafts only.")
        source = self.registry.load_legacy_source_manifest(install_id)
        data = recover_legacy_settings(candidate, source)
        if data == candidate.to_dict():
            return candidate
        if data["model_version"] == original.model_version:
            versions = {entry.model_version for entry in self.registry.list_entries()
                        if entry.package_id == original.package_id}
            index = 1
            while f"{original.model_version}.metadata{index}" in versions:
                index += 1
            data["model_version"] = f"{original.model_version}.metadata{index}"
        return derive_package(original, data)

    def fingerprint_declared_files(self, record: PackageRecord, source_root: Path) -> PackageRecord:
        """Fill sizes/hashes for explicit paths; never infer a role or load weights."""
        record = validate_package(record.to_dict())
        source = _safe_directory(Path(source_root))
        data = record.to_dict()
        total = 0
        for component in data["components"]:
            for artifact in component["artifacts"]:
                if artifact["path"] is None:
                    raise RegistryError("builder_path", "Declare each artifact's package-relative path first.")
                path = _safe_source_file(source, artifact["path"])
                size = path.stat().st_size
                if size > self.registry.max_artifact_bytes or total + size > self.registry.max_package_bytes:
                    raise RegistryError("builder_size", "Declared files exceed registry size limits.")
                artifact["size_bytes"], artifact["sha256"] = _hash_regular_file(path)
                total += artifact["size_bytes"]
        return validate_package(data)

    def export_folder(
        self, record: PackageRecord, source_root: Path, destination: Path, *,
        privacy_license_reviewed: bool = False,
        cancel_requested: Callable[[], bool] = lambda: False,
        artifact_sources: Mapping[str, Path] | None = None,
    ) -> Path:
        if not privacy_license_reviewed:
            raise RegistryError("builder_review", "Review privacy and permission to export before continuing.")
        record = validate_package(record.to_dict())
        source = _safe_directory(Path(source_root))
        target = Path(destination).absolute()
        if target.exists() or target.is_symlink():
            raise RegistryError("builder_exists", "Choose a new, nonexistent export folder.")
        parent = _safe_directory(target.parent)
        target = parent / target.name
        if target.is_relative_to(source) or target.is_relative_to(self.registry.root):
            raise RegistryError("builder_destination", "Export outside the source and managed AI folders.")
        specs = [a for c in record.components for a in c.artifacts]
        if artifact_sources is not None and set(artifact_sources) != {a.artifact_id for a in specs}:
            raise RegistryError("artifact_sources_invalid", "Supply exactly the declared artifact sources.")
        if not specs or any(not a.resolved for a in specs):
            raise RegistryError("builder_artifacts", "Every deployment artifact needs an explicit path, size and hash.")
        total = sum(a.size_bytes for a in specs)
        if total > self.registry.max_package_bytes or any(
            a.size_bytes > self.registry.max_artifact_bytes for a in specs
        ):
            raise RegistryError("builder_size", "Declared artifacts exceed registry size limits.")
        if shutil.disk_usage(parent).free < total + 16 * 1024**2:
            raise RegistryError("builder_disk", "Insufficient space for a staged export.")
        # The temporary directory is an exact generated child owned by this call.
        stage = Path(tempfile.mkdtemp(prefix=".piriview-package-", dir=parent))
        try:
            for artifact in specs:
                if cancel_requested():
                    raise RegistryError("builder_cancelled", "Package export cancelled.")
                source_file = (_safe_source_file(source, artifact.path) if artifact_sources is None
                               else _safe_artifact_source(artifact_sources[artifact.artifact_id]))
                output = stage / artifact.path
                output.parent.mkdir(parents=True, exist_ok=True)
                _copy_verified(source_file, output, expected_size=artifact.size_bytes,
                               expected_sha256=artifact.sha256, cancel_requested=cancel_requested)
            with (stage / "model.json").open("xb") as stream:
                stream.write(encode_record(record))
                stream.flush()
                os.fsync(stream.fileno())
            inspection = self.registry.inspect_import(stage)
            if not inspection.cataloguable:
                raise RegistryError("builder_verification", "; ".join(p.message for p in inspection.problems))
            if cancel_requested():
                raise RegistryError("builder_cancelled", "Package export cancelled.")
            if target.exists() or target.is_symlink():
                raise RegistryError("builder_exists", "The export destination appeared during copying.")
            os.rename(stage, target)
            _flush_directory(parent)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return target
