"""Safe, local-only model package inspection and registry lifecycle."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
from uuid import uuid4

from piriview.ai.contracts import (
    ContractError,
    ModelPackage,
    PackageDraft,
    decode_record,
    encode_record,
    record_digest,
    strict_json_loads,
)

from .legacy import migrate_legacy_folder
from .locking import RegistryMutationLock
from .models import (
    ArtifactInspection,
    ImportInspection,
    InstallationState,
    IntegrityState,
    RecoveryAction,
    RegistryChange,
    RegistryEntry,
    RegistryError,
    RegistryProblem,
    RuntimeState,
)
from .storage import SQLiteRegistryStore


MANIFEST_NAME = "model.json"
COPY_CHUNK_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_ARTIFACT_BYTES = 128 * 1024**3
DEFAULT_MAX_PACKAGE_BYTES = 256 * 1024**3


class LocalModelRegistry:
    """Own the user-local package store and its SQLite catalogue.

    ``application_data_root`` is supplied by application composition. The service
    creates only its ``ai`` child and never scans or imports another location
    implicitly.
    """

    def __init__(
        self,
        application_data_root: Path,
        *,
        max_artifact_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
        max_package_bytes: int = DEFAULT_MAX_PACKAGE_BYTES,
        mutation_timeout_seconds: float = 5.0,
        clock: Callable[[], datetime] | None = None,
        active_pin_checker: Callable[[str], bool] | None = None,
    ):
        self.root = Path(application_data_root).expanduser().resolve() / "ai"
        self.packages_root = self.root / "packages"
        self.staging_root = self.root / "staging"
        self.trash_root = self.root / "trash"
        self.profiles_root = self.root / "profiles"
        for directory in (
            self.root, self.packages_root, self.staging_root,
            self.trash_root, self.profiles_root,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        self.store = SQLiteRegistryStore(self.root / "registry.sqlite3")
        self.max_artifact_bytes = int(max_artifact_bytes)
        self.max_package_bytes = int(max_package_bytes)
        if self.max_artifact_bytes < 0 or self.max_package_bytes < 0:
            raise ValueError("Registry byte limits must be non-negative.")
        self._mutation_timeout_seconds = mutation_timeout_seconds
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._active_pin_checker = active_pin_checker or (lambda _install_id: False)
        self._listeners: list[Callable[[RegistryChange], None]] = []

    def subscribe(self, listener: Callable[[RegistryChange], None]) -> Callable[[], None]:
        """Subscribe a future UI presenter without introducing a Qt dependency."""

        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def inspect_import(self, source_root: Path, *, artifact_sources=None, cancel_requested=None) -> ImportInspection:
        source_root = Path(source_root).expanduser()
        manifest_path = source_root / MANIFEST_NAME
        problems: list[RegistryProblem] = []
        warnings: list[RegistryProblem] = []
        artifacts: list[ArtifactInspection] = []
        record: ModelPackage | PackageDraft | None = None
        package_sha256: str | None = None
        source_manifest_sha256: str | None = None
        migrated_legacy = False

        try:
            source_root = _safe_directory(source_root)
            manifest_path = _safe_source_file(source_root, MANIFEST_NAME)
            manifest_bytes = manifest_path.read_bytes()
            source_manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
            raw = strict_json_loads(manifest_bytes)
            if isinstance(raw, Mapping) and raw.get("schema_version") == "1.1":
                migration = migrate_legacy_folder(source_root, raw)
                record = migration.record
                artifacts.extend(migration.artifacts)
                problems.extend(migration.problems)
                warnings.extend(migration.warnings)
                package_sha256 = None if record is None else record_digest(record)
                migrated_legacy = True
            else:
                decoded = decode_record(manifest_bytes)
                if isinstance(decoded, (ModelPackage, PackageDraft)):
                    record = decoded
                    package_sha256 = record_digest(decoded)
            if record is None and not problems:
                problems.append(RegistryProblem(
                    "unsupported_manifest_kind",
                    "model.json must contain a PiriView package or package draft.",
                    MANIFEST_NAME,
                ))
        except RegistryError as error:
            problems.append(RegistryProblem(error.code, str(error), MANIFEST_NAME))
        except ContractError as error:
            problems.extend(
                RegistryProblem(issue.code, issue.message, issue.pointer or MANIFEST_NAME)
                for issue in error.issues
            )
        except OSError as error:
            problems.append(RegistryProblem(
                "manifest_unreadable", f"model.json could not be read: {error}.", MANIFEST_NAME
            ))

        if isinstance(record, PackageDraft):
            warnings.append(RegistryProblem(
                "package_unresolved",
                "This package remains a non-runnable draft until its unresolved fields are reviewed.",
                MANIFEST_NAME,
            ))
        if isinstance(record, (PackageDraft, ModelPackage)):
            if record.publisher_card.license is None:
                warnings.append(RegistryProblem(
                    "license_undocumented",
                    "The publisher did not document a license. Import does not grant redistribution rights.",
                ))
            artifact_specs = [
                artifact
                for component in record.components
                for artifact in component.artifacts
            ]
            problems.extend(_artifact_topology_problems(artifact_specs))
            blocked_paths = {
                problem.path.casefold()
                for problem in problems
                if problem.path is not None
            }
            for component in record.components:
                if component.adapter.adapter_id != "nnunet.v2":
                    warnings.append(RegistryProblem(
                        "runtime_adapter_unavailable",
                        f"Adapter {component.adapter.adapter_id!r} is catalogued but has no qualified PiriView runtime yet.",
                    ))
                if migrated_legacy:
                    continue
                for artifact in component.artifacts:
                    try:
                        if artifact.path is None or artifact.size_bytes is None or artifact.sha256 is None:
                            raise RegistryError(
                                "artifact_unresolved",
                                f"Artifact {artifact.artifact_id!r} is unresolved.",
                            )
                        if artifact.path.casefold() in blocked_paths:
                            continue
                        candidate = _artifact_source(source_root, artifact, artifact_sources)
                        actual_size, actual_sha = _hash_regular_file(candidate, cancel_requested)
                        if actual_size != artifact.size_bytes:
                            raise RegistryError(
                                "artifact_size_mismatch",
                                f"Artifact {artifact.artifact_id!r} has {actual_size} bytes; "
                                f"the manifest declares {artifact.size_bytes}.",
                            )
                        if actual_sha != artifact.sha256:
                            raise RegistryError(
                                "artifact_digest_mismatch",
                                f"Artifact {artifact.artifact_id!r} does not match its declared SHA-256.",
                            )
                        if actual_size > self.max_artifact_bytes:
                            raise RegistryError(
                                "artifact_too_large",
                                f"Artifact {artifact.artifact_id!r} exceeds the configured import limit.",
                            )
                        artifacts.append(ArtifactInspection(
                            artifact.artifact_id, artifact.path, artifact.role,
                            actual_size, actual_sha,
                        ))
                    except RegistryError as error:
                        problems.append(RegistryProblem(error.code, str(error), artifact.path))
                    except OSError as error:
                        problems.append(RegistryProblem(
                            "artifact_unreadable",
                            f"Artifact {artifact.artifact_id!r} could not be read: {error}.",
                            artifact.path,
                        ))

        required_bytes = sum(item.size_bytes for item in artifacts)
        if required_bytes > self.max_package_bytes:
            problems.append(RegistryProblem(
                "package_too_large", "Selected artifacts exceed the configured package limit."
            ))

        ignored = _ignored_top_level_entries(source_root, artifacts)
        return ImportInspection(
            source_root=source_root,
            manifest_path=manifest_path,
            record=record,
            package_sha256=package_sha256,
            source_manifest_sha256=source_manifest_sha256,
            artifacts=tuple(artifacts),
            required_bytes=required_bytes,
            problems=tuple(problems),
            warnings=tuple(_deduplicate_problems(warnings)),
            ignored_top_level_entries=ignored,
        )

    def install(
        self,
        source_root: Path,
        *,
        cancel_requested: Callable[[], bool] | None = None,
        artifact_sources: Mapping[str, Path] | None = None,
        reuse_identical: bool = False,
    ) -> RegistryEntry:
        cancel_requested = cancel_requested or (lambda: False)
        with self._mutation_lock():
            inspection = self.inspect_import(source_root, artifact_sources=artifact_sources,
                                             cancel_requested=cancel_requested if reuse_identical else None)
            if not inspection.cataloguable:
                first = inspection.problems[0] if inspection.problems else None
                raise RegistryError(
                    "import_not_installable" if first is None else first.code,
                    "The model package cannot be installed."
                    if first is None else first.message,
                )
            assert isinstance(inspection.record, (ModelPackage, PackageDraft))
            assert inspection.package_sha256 is not None
            package = inspection.record
            for entry in self.list_entries() if artifact_sources is not None else ():
                if (entry.display_name.strip().casefold() == package.display_name.strip().casefold()
                        and entry.model_version == package.model_version
                        and entry.package_id != package.package_id):
                    raise RegistryError("model_name_version_conflict",
                                        "This model name/version already exists. Choose another version.")
            existing = self.store.find_identity(
                package.package_id, package.model_version, root=self.root
            )
            if existing is not None:
                if artifact_sources is not None and not reuse_identical:
                    raise RegistryError("model_name_version_conflict",
                                        "This model name/version already exists. Choose another version.")
                if existing.package_sha256 == inspection.package_sha256:
                    integrity, state = self._inspect_managed(existing, cancel_requested)
                    self.store.set_integrity(
                        existing.install_id, integrity, state, self._timestamp()
                    )
                    return self.get_entry(existing.install_id)
                raise RegistryError(
                    "package_version_conflict",
                    "A different package already uses this package ID and model version.",
                )

            operation_id = str(uuid4())
            install_id = str(uuid4())
            stage_relpath = f"staging/{operation_id}"
            final_relpath = f"packages/{install_id}"
            trash_relpath = f"trash/{operation_id}"
            timestamp = self._timestamp()
            self.store.reserve_operation(
                operation_id=operation_id,
                operation_kind="install",
                install_id=install_id,
                package_id=package.package_id,
                model_version=package.model_version,
                package_sha256=inspection.package_sha256,
                stage_relpath=stage_relpath,
                final_relpath=final_relpath,
                trash_relpath=trash_relpath,
                timestamp=timestamp,
            )
            stage_path = _owned_path(self.root, stage_relpath)
            final_path = _owned_path(self.root, final_relpath)
            try:
                if stage_path.exists() or final_path.exists():
                    raise RegistryError(
                        "managed_path_collision", "A generated registry path already exists."
                    )
                stage_path.mkdir(parents=False, exist_ok=False)
                self.store.update_operation(operation_id, "copying", self._timestamp())
                for artifact in inspection.artifacts:
                    if cancel_requested():
                        raise RegistryError("import_cancelled", "Model import was cancelled.")
                    if artifact_sources is None:
                        source = _safe_source_file(inspection.source_root,
                                                   artifact.source_relative_path or artifact.relative_path)
                    else:
                        source = _safe_artifact_source(artifact_sources[artifact.artifact_id])
                    destination = _owned_path(stage_path, artifact.relative_path)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    _copy_verified(
                        source,
                        destination,
                        expected_size=artifact.size_bytes,
                        expected_sha256=artifact.sha256,
                        cancel_requested=cancel_requested,
                    )
                if cancel_requested():
                    raise RegistryError("import_cancelled", "Model registration was cancelled before publication.")
                current_manifest = inspection.manifest_path.read_bytes()
                if hashlib.sha256(current_manifest).hexdigest() != inspection.source_manifest_sha256:
                    raise RegistryError(
                        "source_changed_during_import",
                        "model.json changed while the package was being copied.",
                    )
                manifest_bytes = encode_record(package)
                _write_new_file(stage_path / MANIFEST_NAME, manifest_bytes)
                _write_import_evidence(
                    stage_path,
                    source_root=inspection.source_root,
                    source_manifest=current_manifest,
                    normalized_package_sha256=inspection.package_sha256,
                    migrated_legacy=isinstance(package, PackageDraft)
                    and "org.piriview.legacy" in package.extensions,
                    imported_at=self._timestamp(),
                )
                _flush_directory_tree(stage_path)
                self.store.update_operation(operation_id, "staged", self._timestamp())
                if cancel_requested():
                    raise RegistryError("import_cancelled", "Model registration was cancelled before publication.")
                os.replace(stage_path, final_path)
                _flush_directory(final_path.parent)
                self.store.update_operation(operation_id, "renamed", self._timestamp())
                installed_at = self._timestamp()
                entry = RegistryEntry(
                    install_id=install_id,
                    package_id=package.package_id,
                    model_version=package.model_version,
                    package_sha256=inspection.package_sha256,
                    display_name=package.display_name,
                    managed_path=final_path,
                    source_path=str(inspection.source_root) if artifact_sources is None else None,
                    state=(
                        InstallationState.INSTALLED
                        if isinstance(package, ModelPackage)
                        else InstallationState.DRAFT
                    ),
                    integrity=IntegrityState.VERIFIED,
                    runtime=RuntimeState.UNCONFIGURED,
                    enabled=isinstance(package, ModelPackage),
                    installed_at=installed_at,
                    updated_at=installed_at,
                    total_bytes=inspection.required_bytes,
                )
                self.store.register_installation(
                    entry=entry,
                    managed_relpath=final_relpath,
                    artifacts=inspection.artifacts,
                    operation_id=operation_id,
                )
            except Exception as error:
                if stage_path.exists():
                    trash_path = _owned_path(self.root, trash_relpath)
                    if not trash_path.exists():
                        os.replace(stage_path, trash_path)
                if not final_path.exists():
                    code = error.code if isinstance(error, RegistryError) else "import_failed"
                    self.store.update_operation(operation_id, "aborted", self._timestamp(), code)
                raise
            self._emit(RegistryChange(
                "installed" if isinstance(package, ModelPackage) else "draft_catalogued",
                install_id,
            ))
            return entry

    def register_package(self, package: ModelPackage, artifact_sources: Mapping[str, Path], *,
                         cancel_requested=None, reuse_identical=False) -> RegistryEntry:
        """Finalize an authored common package with one verified durable artifact copy.

        The temporary directory contains only the manifest. Artifacts go directly
        from their declared sources into the existing atomic installation staging.
        No checkpoint is executed and no experiment-owned path becomes a dependency.
        """
        package = ModelPackage.from_dict(package.to_dict())
        expected = {a.artifact_id for c in package.components for a in c.artifacts}
        if set(artifact_sources) != expected:
            raise RegistryError("artifact_sources_invalid", "Supply exactly the declared artifact sources.")
        with tempfile.TemporaryDirectory(prefix="authored-", dir=self.staging_root) as directory:
            root = Path(directory)
            (root / MANIFEST_NAME).write_bytes(encode_record(package))
            return self.install(root, artifact_sources=artifact_sources,
                                cancel_requested=cancel_requested, reuse_identical=reuse_identical)

    def list_entries(self) -> tuple[RegistryEntry, ...]:
        return self.store.list_entries(root=self.root)

    def get_entry(self, install_id: str) -> RegistryEntry:
        entry = self.store.get_entry(install_id, root=self.root)
        if entry is None:
            raise RegistryError("installation_missing", "Model installation was not found.")
        return entry

    def load_record(self, install_id: str) -> ModelPackage | PackageDraft:
        """Read one managed package record without loading model code or weights."""

        entry = self.get_entry(install_id)
        try:
            manifest = _safe_source_file(entry.managed_path, MANIFEST_NAME)
            record = decode_record(manifest.read_bytes())
        except (OSError, ContractError, RegistryError) as error:
            missing = (
                isinstance(error, FileNotFoundError)
                or isinstance(error, RegistryError) and error.code == "artifact_missing"
            )
            self._record_integrity_failure(install_id, entry.state, missing=missing)
            raise RegistryError(
                "manifest_missing" if missing else "manifest_changed",
                "The managed model manifest is missing."
                if missing else "The managed model manifest could not be verified safely.",
            ) from error
        if (
            not isinstance(record, (ModelPackage, PackageDraft))
            or record_digest(record) != entry.package_sha256
        ):
            self._record_integrity_failure(install_id, entry.state, missing=False)
            raise RegistryError(
                "manifest_changed", "The managed model manifest failed its integrity check."
            )
        return record

    def load_legacy_source_manifest(self, install_id: str) -> Mapping:
        """Read bounded retained import evidence as untrusted publisher claims."""
        record = self.load_record(install_id)
        entry = self.get_entry(install_id)
        if "org.piriview.legacy" not in record.extensions:
            raise RegistryError("legacy_evidence", "This package has no legacy import evidence.")
        values = []
        for name in ("evidence.json", "source-model.json"):
            path = _safe_source_file(entry.managed_path, "_import/" + name)
            with path.open("rb") as stream:
                content = stream.read(2 * 1024**2 + 1)
            if len(content) > 2 * 1024**2:
                raise RegistryError("legacy_evidence", "Import evidence exceeds 2 MiB.")
            values.append(content)
        evidence, source = (strict_json_loads(value) for value in values)
        if (not isinstance(evidence, dict) or not isinstance(source, dict)
                or evidence.get("format") != "piriview.ai.import-evidence"
                or evidence.get("version") != 1 or evidence.get("legacy_migration") is not True
                or evidence.get("normalized_package_sha256") != entry.package_sha256
                or evidence.get("source_manifest_sha256") != hashlib.sha256(values[1]).hexdigest()):
            raise RegistryError("legacy_evidence", "Retained source evidence does not match this import.")
        return source

    def set_enabled(self, install_id: str, enabled: bool) -> RegistryEntry:
        with self._mutation_lock():
            entry = self.get_entry(install_id)
            if enabled and (
                entry.state is not InstallationState.INSTALLED
                or entry.integrity is not IntegrityState.VERIFIED
            ):
                raise RegistryError(
                    "installation_not_verified",
                    "Only an installed package with verified artifacts can be enabled.",
                )
            self.store.set_enabled(install_id, enabled, self._timestamp())
        self._emit(RegistryChange("enabled" if enabled else "disabled", install_id))
        return self.get_entry(install_id)

    def set_default(self, profile_id: str, install_id: str) -> None:
        profile_id = _profile_identifier(profile_id)
        with self._mutation_lock():
            entry = self.get_entry(install_id)
            if not entry.enabled or entry.integrity is not IntegrityState.VERIFIED:
                raise RegistryError(
                    "default_not_eligible", "A disabled or unverified installation cannot be the default."
                )
            self.store.set_default(profile_id, entry.package_id, install_id)
        self._emit(RegistryChange("default_changed", install_id))

    def default_install_id(self, profile_id: str, package_id: str) -> str | None:
        return self.store.default_install_id(_profile_identifier(profile_id), package_id)

    def verify_integrity(self, install_id: str) -> RegistryEntry:
        with self._mutation_lock():
            entry = self.get_entry(install_id)
            integrity, state = self._inspect_managed(entry)
            self.store.set_integrity(install_id, integrity, state, self._timestamp())
        updated = self.get_entry(install_id)
        self._emit(RegistryChange("integrity_checked", install_id))
        return updated

    def resolve_artifact(self, install_id: str, artifact_id: str) -> Path:
        """Return one verified managed file, rechecking it at the use boundary."""

        entry = self.get_entry(install_id)
        artifact = next(
            (item for item in self.store.artifacts_for(install_id) if item.artifact_id == artifact_id),
            None,
        )
        if artifact is None:
            raise RegistryError("artifact_missing", "Model artifact was not found in the registry.")
        try:
            candidate = _safe_source_file(entry.managed_path, artifact.relative_path)
            actual_size, actual_sha = _hash_regular_file(candidate)
        except (OSError, RegistryError) as error:
            missing = (
                isinstance(error, FileNotFoundError)
                or isinstance(error, RegistryError) and error.code == "artifact_missing"
            )
            self._record_integrity_failure(install_id, entry.state, missing=missing)
            raise RegistryError(
                "artifact_missing" if missing else "artifact_changed",
                "The managed artifact is missing."
                if missing else "The managed artifact could not be verified safely.",
            ) from error
        if (actual_size, actual_sha) != (artifact.size_bytes, artifact.sha256):
            self._record_integrity_failure(install_id, entry.state, missing=False)
            raise RegistryError("artifact_changed", "The managed artifact failed its integrity check.")
        return candidate

    def remove(self, install_id: str) -> Path:
        """Move only the owned installation to recoverable trash."""

        with self._mutation_lock():
            entry = self.get_entry(install_id)
            if self._active_pin_checker(install_id):
                raise RegistryError(
                    "installation_pinned", "An active AI job is using this installation."
                )
            if self.store.has_default(install_id):
                raise RegistryError(
                    "installation_is_default", "Choose another default before removing this installation."
                )
            _assert_direct_child(entry.managed_path, self.packages_root)
            operation_id = str(uuid4())
            trash_relpath = f"trash/{operation_id}"
            final_relpath = f"packages/{install_id}"
            self.store.reserve_operation(
                operation_id=operation_id,
                operation_kind="remove",
                install_id=install_id,
                package_id=entry.package_id,
                model_version=entry.model_version,
                package_sha256=entry.package_sha256,
                stage_relpath=None,
                final_relpath=final_relpath,
                trash_relpath=trash_relpath,
                timestamp=self._timestamp(),
            )
            self.store.mark_removing(install_id, self._timestamp())
            trash_path = _owned_path(self.root, trash_relpath)
            try:
                os.replace(entry.managed_path, trash_path)
                _flush_directory(trash_path.parent)
                self.store.finish_removal(install_id, operation_id, self._timestamp())
            except Exception:
                self.store.update_operation(
                    operation_id, "recovery_required", self._timestamp(), "remove_failed"
                )
                raise
        self._emit(RegistryChange("removed", install_id))
        return trash_path

    def recover(self) -> tuple[RecoveryAction, ...]:
        """Reconcile interrupted journals without making partial data runnable."""

        actions: list[RecoveryAction] = []
        with self._mutation_lock():
            for operation in self.store.incomplete_operations():
                operation_id = str(operation["operation_id"])
                kind = str(operation["operation_kind"])
                if kind == "install":
                    action = self._recover_install(operation)
                elif kind == "remove":
                    action = self._recover_remove(operation)
                else:
                    self.store.update_operation(
                        operation_id, "aborted", self._timestamp(), "unknown_operation"
                    )
                    action = RecoveryAction(
                        operation_id, "aborted", "Unknown journal operation was disabled."
                    )
                actions.append(action)
        if actions:
            self._emit(RegistryChange("recovered", None))
        return tuple(actions)

    def diagnostic_summary(self) -> dict[str, object]:
        entries = self.list_entries()
        return {
            "registry_schema": 1,
            "installation_count": len(entries),
            "installations": [
                {
                    "install_id": entry.install_id,
                    "package_id": entry.package_id,
                    "model_version": entry.model_version,
                    "state": entry.state.value,
                    "integrity": entry.integrity.value,
                    "runtime": entry.runtime.value,
                    "enabled": entry.enabled,
                }
                for entry in entries
            ],
        }

    def _inspect_managed(
        self, entry: RegistryEntry, cancel_requested=None
    ) -> tuple[IntegrityState, InstallationState]:
        if not entry.managed_path.exists():
            return IntegrityState.MISSING_ARTIFACT, InstallationState.MISSING
        try:
            manifest_path = _safe_source_file(entry.managed_path, MANIFEST_NAME)
            record = decode_record(manifest_path.read_bytes())
            if (
                not isinstance(record, (ModelPackage, PackageDraft))
                or record_digest(record) != entry.package_sha256
            ):
                return IntegrityState.CHANGED, entry.state
            for artifact in self.store.artifacts_for(entry.install_id):
                candidate = _safe_source_file(entry.managed_path, artifact.relative_path)
                if _hash_regular_file(candidate, cancel_requested) != (artifact.size_bytes, artifact.sha256):
                    return IntegrityState.CHANGED, entry.state
        except RegistryError as error:
            if error.code == "import_cancelled":
                raise
            if error.code == "artifact_missing":
                return IntegrityState.MISSING_ARTIFACT, InstallationState.MISSING
            return IntegrityState.CHANGED, entry.state
        except FileNotFoundError:
            return IntegrityState.MISSING_ARTIFACT, InstallationState.MISSING
        except (OSError, ContractError):
            return IntegrityState.CHANGED, entry.state
        state = (
            InstallationState.INSTALLED
            if isinstance(record, ModelPackage)
            else InstallationState.DRAFT
        )
        return IntegrityState.VERIFIED, state

    def _recover_install(self, operation: dict[str, object]) -> RecoveryAction:
        operation_id = str(operation["operation_id"])
        install_id = str(operation["install_id"])
        stage = _optional_owned_path(self.root, operation.get("stage_relpath"))
        final = _optional_owned_path(self.root, operation.get("final_relpath"))
        trash = _optional_owned_path(self.root, operation.get("trash_relpath"))
        existing = self.store.get_entry(install_id, root=self.root)
        if existing is not None:
            self.store.update_operation(operation_id, "complete", self._timestamp())
            return RecoveryAction(operation_id, "completed", "Existing installation retained.")
        if final is not None and final.exists():
            try:
                inspection = self.inspect_import(final)
                if not inspection.cataloguable:
                    raise RegistryError("recovery_verification_failed", "Final package is not valid.")
                assert isinstance(inspection.record, (ModelPackage, PackageDraft))
                assert inspection.package_sha256 is not None
                if inspection.package_sha256 != operation.get("package_sha256"):
                    raise RegistryError("recovery_digest_mismatch", "Final package digest changed.")
                timestamp = self._timestamp()
                entry = RegistryEntry(
                    install_id, inspection.record.package_id,
                    inspection.record.model_version, inspection.package_sha256,
                    inspection.record.display_name, final, _read_evidence_source(final),
                    (
                        InstallationState.INSTALLED
                        if isinstance(inspection.record, ModelPackage)
                        else InstallationState.DRAFT
                    ),
                    IntegrityState.VERIFIED,
                    RuntimeState.UNCONFIGURED,
                    isinstance(inspection.record, ModelPackage),
                    timestamp, timestamp,
                    inspection.required_bytes,
                )
                self.store.register_installation(
                    entry=entry,
                    managed_relpath=str(operation["final_relpath"]),
                    artifacts=inspection.artifacts,
                    operation_id=operation_id,
                )
                return RecoveryAction(
                    operation_id, "registered", "Verified final directory was registered."
                )
            except Exception:
                if trash is not None and not trash.exists():
                    os.replace(final, trash)
                self.store.update_operation(
                    operation_id, "aborted", self._timestamp(), "recovery_verification_failed"
                )
                return RecoveryAction(
                    operation_id, "quarantined", "Unverified final directory was moved to trash."
                )
        if stage is not None and stage.exists():
            if trash is not None and not trash.exists():
                os.replace(stage, trash)
            self.store.update_operation(
                operation_id, "aborted", self._timestamp(), "partial_staging"
            )
            return RecoveryAction(
                operation_id, "quarantined", "Partial staging directory was moved to trash."
            )
        self.store.update_operation(
            operation_id, "aborted", self._timestamp(), "installation_missing"
        )
        return RecoveryAction(operation_id, "aborted", "No recoverable installation was found.")

    def _recover_remove(self, operation: dict[str, object]) -> RecoveryAction:
        operation_id = str(operation["operation_id"])
        install_id = str(operation["install_id"])
        final = _optional_owned_path(self.root, operation.get("final_relpath"))
        trash = _optional_owned_path(self.root, operation.get("trash_relpath"))
        if trash is not None and trash.exists() and (final is None or not final.exists()):
            self.store.finish_removal(install_id, operation_id, self._timestamp())
            return RecoveryAction(operation_id, "completed", "Removal in trash was finalized.")
        self.store.update_operation(
            operation_id, "aborted", self._timestamp(), "remove_not_completed"
        )
        return RecoveryAction(
            operation_id, "aborted", "Owned package remained in place; removal was cancelled."
        )

    def _mutation_lock(self) -> RegistryMutationLock:
        return RegistryMutationLock(
            self.root / "registry.lock", timeout_seconds=self._mutation_timeout_seconds
        )

    def _record_integrity_failure(
        self,
        install_id: str,
        current_state: InstallationState,
        *,
        missing: bool,
    ) -> None:
        changed = False
        with self._mutation_lock():
            entry = self.get_entry(install_id)
            integrity = (
                IntegrityState.MISSING_ARTIFACT if missing else IntegrityState.CHANGED
            )
            state = InstallationState.MISSING if missing else current_state
            changed = (
                entry.integrity is not integrity
                or entry.state is not state
                or entry.enabled
            )
            if changed:
                self.store.set_integrity(
                    install_id, integrity, state, self._timestamp()
                )
        if changed:
            self._emit(RegistryChange("integrity_changed", install_id))

    def _timestamp(self) -> str:
        value = self._clock()
        if value.tzinfo is None:
            raise ValueError("Registry clock must return a timezone-aware datetime.")
        return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

    def _emit(self, change: RegistryChange) -> None:
        for listener in tuple(self._listeners):
            listener(change)


def _safe_directory(path: Path) -> Path:
    try:
        info = path.lstat()
    except OSError as error:
        raise RegistryError("source_missing", "The selected model folder does not exist.") from error
    if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
        raise RegistryError("unsafe_source_link", "The selected model folder cannot be a link.")
    if not stat.S_ISDIR(info.st_mode):
        raise RegistryError("source_not_directory", "Select a model folder, not a file.")
    return path.resolve(strict=True)


def _safe_artifact_source(path):
    path = Path(path).expanduser().absolute()
    for parent in path.parents:
        info = parent.lstat()
        if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
            raise RegistryError("unsafe_source_link", "Artifact source ancestors cannot be links.")
    return _safe_source_file(path.parent, path.name)


def _artifact_source(root, artifact, sources):
    if sources is None:
        return _safe_source_file(root, artifact.path)
    if artifact.artifact_id not in sources:
        raise RegistryError("artifact_source_missing", "A declared artifact source is missing.")
    return _safe_artifact_source(sources[artifact.artifact_id])


def _safe_source_file(root: Path, relative_path: str) -> Path:
    relative = PurePosixPath(relative_path)
    candidate = root.joinpath(*relative.parts)
    _ensure_contained(candidate, root)
    current = root
    for part in relative.parts:
        current = current / part
        try:
            info = current.lstat()
        except OSError as error:
            raise RegistryError(
                "artifact_missing", f"Required package file {relative_path!r} is missing."
            ) from error
        if stat.S_ISLNK(info.st_mode) or _is_reparse(info):
            raise RegistryError(
                "unsafe_source_link", f"Package path {relative_path!r} contains a link."
            )
    if not stat.S_ISREG(info.st_mode):
        raise RegistryError(
            "artifact_not_regular_file", f"Package path {relative_path!r} is not a regular file."
        )
    return current


def _hash_regular_file(path: Path, cancel_requested=None) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while block := handle.read(COPY_CHUNK_BYTES):
            if cancel_requested and cancel_requested():
                raise RegistryError("import_cancelled", "Model import was cancelled.")
            size += len(block)
            digest.update(block)
    return size, digest.hexdigest()


def _copy_verified(
    source: Path,
    destination: Path,
    *,
    expected_size: int,
    expected_sha256: str,
    cancel_requested: Callable[[], bool],
) -> None:
    before = source.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise RegistryError("artifact_not_regular_file", "Model artifact is not a regular file.")
    digest = hashlib.sha256()
    copied = 0
    try:
        with source.open("rb") as reader, destination.open("xb") as writer:
            while block := reader.read(COPY_CHUNK_BYTES):
                if cancel_requested():
                    raise RegistryError("import_cancelled", "Model import was cancelled.")
                writer.write(block)
                digest.update(block)
                copied += len(block)
            writer.flush()
            os.fsync(writer.fileno())
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    after = source.stat(follow_symlinks=False)
    identity_before = (
        before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns
    )
    identity_after = (
        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns
    )
    if identity_before != identity_after:
        destination.unlink(missing_ok=True)
        raise RegistryError(
            "source_changed_during_import", "A model artifact changed while it was being copied."
        )
    if copied != expected_size or digest.hexdigest() != expected_sha256:
        destination.unlink(missing_ok=True)
        raise RegistryError(
            "artifact_verification_failed", "A copied model artifact failed integrity verification."
        )


def _write_new_file(path: Path, content: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def _write_import_evidence(
    stage_path: Path,
    *,
    source_root: Path,
    source_manifest: bytes,
    normalized_package_sha256: str,
    migrated_legacy: bool,
    imported_at: str,
) -> None:
    evidence_dir = stage_path / "_import"
    evidence_dir.mkdir(exist_ok=False)
    payload = json.dumps(
        {
            "format": "piriview.ai.import-evidence",
            "version": 1,
            "source_root": str(source_root),
            "source_manifest_sha256": hashlib.sha256(source_manifest).hexdigest(),
            "normalized_package_sha256": normalized_package_sha256,
            "legacy_migration": migrated_legacy,
            "imported_at": imported_at,
            "trust_granted": False,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    _write_new_file(evidence_dir / "evidence.json", payload)
    _write_new_file(evidence_dir / "source-model.json", source_manifest)


def _read_evidence_source(package_path: Path) -> str | None:
    try:
        payload = json.loads((package_path / "_import" / "evidence.json").read_text("utf-8"))
        value = payload.get("source_root")
        return value if isinstance(value, str) else None
    except (OSError, ValueError, TypeError):
        return None


def _ignored_top_level_entries(
    source_root: Path, artifacts: list[ArtifactInspection]
) -> tuple[str, ...]:
    try:
        selected = {MANIFEST_NAME.casefold()}
        selected.update(
            PurePosixPath(item.source_relative_path or item.relative_path).parts[0].casefold()
            for item in artifacts
        )
        return tuple(sorted(
            (item.name for item in source_root.iterdir() if item.name.casefold() not in selected),
            key=str.casefold,
        ))
    except OSError:
        return ()


def _deduplicate_problems(problems: list[RegistryProblem]) -> list[RegistryProblem]:
    seen: set[tuple[str, str, str | None]] = set()
    result: list[RegistryProblem] = []
    for problem in problems:
        key = (problem.code, problem.message, problem.path)
        if key not in seen:
            seen.add(key)
            result.append(problem)
    return result


def _artifact_topology_problems(artifact_specs) -> list[RegistryProblem]:
    result: list[RegistryProblem] = []
    paths = [
        PurePosixPath(artifact.path)
        for artifact in artifact_specs
        if artifact.path is not None
    ]
    for path in paths:
        if path.parts[0].casefold() in {MANIFEST_NAME.casefold(), "_import"}:
            result.append(RegistryProblem(
                "reserved_artifact_path",
                f"Artifact path {path.as_posix()!r} uses a registry-reserved location.",
                path.as_posix(),
            ))
    for index, left in enumerate(paths):
        left_parts = tuple(part.casefold() for part in left.parts)
        for right in paths[index + 1:]:
            right_parts = tuple(part.casefold() for part in right.parts)
            shorter, longer = sorted((left_parts, right_parts), key=len)
            if len(shorter) < len(longer) and longer[:len(shorter)] == shorter:
                for conflict in (left, right):
                    result.append(RegistryProblem(
                        "artifact_path_topology",
                        "One artifact path cannot be the parent directory of another artifact.",
                        conflict.as_posix(),
                    ))
    return _deduplicate_problems(result)


def _owned_path(root: Path, relative_path: str) -> Path:
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        raise RegistryError("unsafe_managed_path", "Registry journal contains an unsafe path.")
    candidate = root.joinpath(*relative.parts)
    _ensure_contained(candidate, root)
    return candidate


def _optional_owned_path(root: Path, value: object) -> Path | None:
    return None if value is None else _owned_path(root, str(value))


def _ensure_contained(candidate: Path, root: Path) -> None:
    candidate_absolute = Path(os.path.abspath(candidate))
    root_absolute = Path(os.path.abspath(root))
    try:
        common = Path(os.path.commonpath((candidate_absolute, root_absolute)))
    except ValueError as error:
        raise RegistryError("unsafe_path", "Package path escapes its allowed root.") from error
    if os.path.normcase(common) != os.path.normcase(root_absolute):
        raise RegistryError("unsafe_path", "Package path escapes its allowed root.")


def _assert_direct_child(candidate: Path, parent: Path) -> None:
    if candidate.parent != parent or candidate.name in {"", ".", ".."}:
        raise RegistryError("unsafe_removal_target", "Refusing to remove an unsafe path.")


def _is_reparse(info: os.stat_result) -> bool:
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(flag and getattr(info, "st_file_attributes", 0) & flag)


def _flush_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _flush_directory_tree(root: Path) -> None:
    for directory, _, _ in os.walk(root, topdown=False):
        _flush_directory(Path(directory))


def _profile_identifier(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 256:
        raise RegistryError("invalid_profile_id", "Profile ID must be non-empty and at most 256 characters.")
    return value
