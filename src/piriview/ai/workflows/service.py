"""Durable immutable workflow revisions and typed configuration (AI-04)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import os
from pathlib import Path
import re
from uuid import uuid4

from piriview.ai.contracts import (
    ContractError,
    ModelPackage,
    PackageDraft,
    WorkflowRevision,
    decode_record,
    encode_record,
    record_digest,
    validate_workflow,
)
from piriview.ai.registry import LocalModelRegistry, RegistryError
from piriview.ai.registry.locking import RegistryMutationLock

from .models import (
    SelectedInput,
    WorkflowChange,
    WorkflowCompatibility,
    WorkflowEntry,
    WorkflowError,
)


class LocalWorkflowRegistry:
    """Store schema-2 workflow records as immutable canonical JSON files."""

    def __init__(
        self,
        application_data_root: Path,
        model_registry: LocalModelRegistry,
        *,
        mutation_timeout_seconds: float = 5.0,
    ):
        self.ai_root = Path(application_data_root).expanduser().resolve() / "ai"
        self.root = self.ai_root / "workflows"
        self.staging_root = self.ai_root / "workflow-staging"
        self.root.mkdir(parents=True, exist_ok=True)
        self.staging_root.mkdir(parents=True, exist_ok=True)
        self.model_registry = model_registry
        self._mutation_timeout_seconds = mutation_timeout_seconds
        self._listeners: list[Callable[[WorkflowChange], None]] = []

    def subscribe(self, listener: Callable[[WorkflowChange], None]) -> Callable[[], None]:
        self._listeners.append(listener)

        def unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def import_file(self, source: Path) -> WorkflowEntry:
        try:
            record = decode_record(Path(source).read_bytes())
        except OSError as error:
            raise WorkflowError("workflow_unreadable", f"Workflow JSON could not be read: {error}.") from error
        except ContractError as error:
            raise WorkflowError("workflow_invalid", str(error)) from error
        if not isinstance(record, WorkflowRevision):
            raise WorkflowError("workflow_kind_invalid", "The selected JSON is not a workflow revision.")
        return self.register(record)

    def register(self, workflow: WorkflowRevision) -> WorkflowEntry:
        with self._mutation_lock():
            pinned, packages = self._pin_and_validate(workflow)
            canonical = encode_record(pinned)
            digest = record_digest(pinned)
            destination = self._revision_path(pinned.workflow_id, pinned.revision)
            if destination.exists():
                try:
                    existing = decode_record(destination.read_bytes())
                except (OSError, ContractError) as error:
                    raise WorkflowError(
                        "workflow_record_changed",
                        "The existing workflow revision cannot be verified.",
                    ) from error
                if isinstance(existing, WorkflowRevision) and record_digest(existing) == digest:
                    return self._entry(existing, destination)
                raise WorkflowError(
                    "workflow_revision_conflict",
                    "A different workflow already uses this ID and revision.",
                )
            self._validate_lineage(pinned)
            destination.parent.mkdir(parents=True, exist_ok=True)
            stage = self.staging_root / f"{uuid4()}.json"
            try:
                with stage.open("xb") as handle:
                    handle.write(canonical)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(stage, destination)
                _flush_directory(destination.parent)
            finally:
                if stage.exists():
                    stage.unlink()
        entry = WorkflowEntry(
            pinned.workflow_id,
            pinned.revision,
            pinned.parent_revision,
            pinned.display_name,
            digest,
            destination,
            packages,
        )
        self._emit(WorkflowChange("registered", pinned.workflow_id, pinned.revision))
        return entry

    def duplicate(
        self,
        workflow_id: str,
        revision: int,
        *,
        display_name: str,
        parameter_values: Mapping[str, object],
        component_replacements: Mapping[str, dict] | None = None,
    ) -> WorkflowEntry:
        source = self.load(workflow_id, revision)
        unknown = sorted(set(parameter_values) - set(source.parameters))
        if unknown:
            raise WorkflowError(
                "unknown_workflow_parameter",
                "Unknown workflow parameter(s): " + ", ".join(unknown) + ".",
            )
        payload = source.to_dict()
        payload["revision"] = self.next_revision(workflow_id)
        payload["parent_revision"] = source.revision
        payload["display_name"] = str(display_name).strip()
        replacements = dict(component_replacements or {})
        nodes = {node.node_id: node for node in source.nodes if node.component is not None}
        if set(replacements) - set(nodes):
            raise WorkflowError('workflow_replacement_invalid', 'A replacement refers to an unknown model stage.')
        from piriview.ai.contracts.workflow import ComponentReference
        from piriview.ai.execution.preflight import inspect_package
        for node_id, replacement in replacements.items():
            try:
                ref = ComponentReference.from_dict(replacement, '/component_replacements/' + node_id)
                previous = nodes[node_id].component
                if (ref.package_id, ref.component_id) != (previous.package_id, previous.component_id) or ref.package_sha256 is None:
                    raise ValueError('Choose an exact installed version of the same package and component.')
                entries = [e for e in self.model_registry.list_entries() if
                           (e.package_id, e.model_version, e.package_sha256) ==
                           (ref.package_id, ref.model_version, ref.package_sha256)]
                if len(entries) != 1:
                    raise ValueError('The reviewed replacement is missing, changed or ambiguous.')
                report = inspect_package(self.model_registry, entries[0].install_id)
                check = next((c for c in report.components if c.component_id == ref.component_id), None)
                component = next((c for c in self.model_registry.load_record(entries[0].install_id).components
                                  if c.component_id == ref.component_id), None)
                if check is None or check.problems or component is None or check.artifacts_verified != len(component.artifacts):
                    raise ValueError('Complete replacement preparation first: ' + '; '.join(
                        check.problems if check else ('Component is missing.',)))
            except (ValueError, RegistryError) as error:
                raise WorkflowError('workflow_replacement_invalid', f'Stage {node_id}: {error}') from error
            next(n for n in payload['nodes'] if n['node_id'] == node_id)['component'] = ref.to_dict()
        for name, value in parameter_values.items():
            payload["parameters"][name]["value"] = value
        try:
            configured = WorkflowRevision.from_dict(payload)
        except ContractError as error:
            raise WorkflowError("workflow_configuration_invalid", str(error)) from error
        return self.register(configured)

    def replacement_options(self, workflow: WorkflowRevision) -> dict[str, tuple[dict, ...]]:
        """Offer exact references without altering pins or claiming runtime readiness."""
        records = []
        for entry in self.model_registry.list_entries():
            try:
                records.append((entry, self.model_registry.load_record(entry.install_id)))
            except RegistryError:
                continue
        result = {}
        for node in workflow.nodes:
            if node.component is None:
                continue
            ref = node.component
            result[node.node_id] = tuple(dict(package_id=e.package_id, model_version=e.model_version,
                component_id=ref.component_id, package_sha256=e.package_sha256)
                for e, record in records if e.package_id == ref.package_id and
                any(c.component_id == ref.component_id for c in record.components) and
                (e.model_version, e.package_sha256) != (ref.model_version, ref.package_sha256))
        return result

    def export_file(
        self,
        workflow_id: str,
        revision: int,
        destination: Path,
        *,
        overwrite: bool = False,
    ) -> Path:
        record = self.load(workflow_id, revision)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "wb" if overwrite else "xb"
        try:
            with target.open(mode) as handle:
                handle.write(encode_record(record))
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError as error:
            raise WorkflowError("workflow_export_exists", "The export file already exists.") from error
        except OSError as error:
            raise WorkflowError("workflow_export_failed", f"Workflow could not be exported: {error}.") from error
        return target

    def list_entries(self) -> tuple[WorkflowEntry, ...]:
        entries: list[WorkflowEntry] = []
        for path in sorted(self.root.glob("*/*.json"), key=lambda item: item.as_posix().casefold()):
            try:
                record = decode_record(path.read_bytes())
            except (OSError, ContractError):
                continue
            if isinstance(record, WorkflowRevision) and path == self._revision_path(
                record.workflow_id, record.revision
            ):
                entries.append(self._entry(record, path))
        return tuple(sorted(entries, key=lambda item: (item.display_name.casefold(), item.workflow_id, -item.revision)))

    def load(self, workflow_id: str, revision: int) -> WorkflowRevision:
        path = self._revision_path(workflow_id, revision)
        try:
            record = decode_record(path.read_bytes())
        except FileNotFoundError as error:
            raise WorkflowError("workflow_missing", "Workflow revision was not found.") from error
        except (OSError, ContractError) as error:
            raise WorkflowError("workflow_record_changed", "Workflow revision could not be verified.") from error
        if not isinstance(record, WorkflowRevision):
            raise WorkflowError("workflow_kind_invalid", "Stored workflow record has the wrong kind.")
        return record

    def next_revision(self, workflow_id: str) -> int:
        revisions = [item.revision for item in self.list_entries() if item.workflow_id == workflow_id]
        return max(revisions, default=0) + 1

    def entries_for_package(self, package_id: str) -> tuple[WorkflowEntry, ...]:
        marker = package_id + "@"
        return tuple(
            entry for entry in self.list_entries()
            if any(reference.startswith(marker) for reference in entry.package_versions)
        )

    def compatibility(
        self,
        workflow_id: str,
        revision: int,
        selected: SelectedInput,
    ) -> WorkflowCompatibility:
        workflow = self.load(workflow_id, revision)
        required = tuple(port for port in workflow.inputs if port.required)
        if selected.kind is None or selected.spatial_dimensions is None:
            return WorkflowCompatibility(
                "unknown",
                f"Not evaluated — {selected.description} has incomplete typed metadata.",
            )
        if len(required) != 1:
            return WorkflowCompatibility(
                "incompatible",
                f"Incompatible — this workflow requires {len(required)} explicit inputs; the palette binds one selected item.",
            )
        expected = required[0]
        if (expected.kind, expected.spatial_dimensions) != (
            selected.kind,
            selected.spatial_dimensions,
        ):
            return WorkflowCompatibility(
                "incompatible",
                "Incompatible — workflow expects "
                f"{expected.kind.value} {expected.spatial_dimensions}D, but the selection is "
                f"{selected.kind.value} {selected.spatial_dimensions}D.",
            )
        if expected.geometry and not selected.geometry_reviewed:
            return WorkflowCompatibility(
                "incompatible",
                "Incompatible — the workflow requires reviewed source geometry.",
            )
        if expected.channels and selected.quantity:
            channel = expected.channels[0]
            if channel.quantity != selected.quantity or (
                selected.unit and channel.unit != selected.unit
            ):
                return WorkflowCompatibility(
                    "incompatible",
                    "Incompatible — selected quantity/unit does not match the workflow input.",
                )
        return WorkflowCompatibility(
            "compatible",
            f"Compatible — {selected.description} matches {expected.kind.value} {expected.spatial_dimensions}D input {expected.name!r}.",
        )

    def _pin_and_validate(
        self, workflow: WorkflowRevision
    ) -> tuple[WorkflowRevision, tuple[str, ...]]:
        packages = self._package_map()
        payload = workflow.to_dict()
        package_versions: set[str] = set()
        for index, node in enumerate(payload["nodes"]):
            component = node.get("component")
            if component is None:
                continue
            key = (component["package_id"], component["model_version"])
            package = packages.get(key)
            if package is None:
                raise WorkflowError(
                    "workflow_package_missing",
                    f"Exact package {key[0]} version {key[1]} is not installed and verifiable.",
                )
            digest = record_digest(package)
            declared = component.get("package_sha256")
            if declared is not None and declared != digest:
                raise WorkflowError(
                    "workflow_package_digest_mismatch",
                    f"Package digest does not match node {index + 1}.",
                )
            component["package_sha256"] = digest
            package_versions.add(f"{key[0]}@{key[1]}")
        try:
            pinned = WorkflowRevision.from_dict(payload)
            validate_workflow(pinned, packages)
        except ContractError as error:
            raise WorkflowError("workflow_invalid", str(error)) from error
        return pinned, tuple(sorted(package_versions))

    def _package_map(self) -> dict[tuple[str, str], ModelPackage | PackageDraft]:
        result: dict[tuple[str, str], ModelPackage | PackageDraft] = {}
        for entry in self.model_registry.list_entries():
            try:
                package = self.model_registry.load_record(entry.install_id)
            except RegistryError:
                continue
            result[(package.package_id, package.model_version)] = package
        return result

    def _validate_lineage(self, workflow: WorkflowRevision) -> None:
        if workflow.revision == 1 and workflow.parent_revision is not None:
            raise WorkflowError("workflow_parent_invalid", "Workflow revision 1 cannot have a parent.")
        if workflow.revision > 1:
            if workflow.parent_revision is None:
                raise WorkflowError("workflow_parent_missing", "Later workflow revisions require a parent revision.")
            self.load(workflow.workflow_id, workflow.parent_revision)

    def _entry(self, workflow: WorkflowRevision, path: Path) -> WorkflowEntry:
        package_versions = tuple(sorted({
            f"{node.component.package_id}@{node.component.model_version}"
            for node in workflow.nodes if node.component is not None
        }))
        return WorkflowEntry(
            workflow.workflow_id,
            workflow.revision,
            workflow.parent_revision,
            workflow.display_name,
            record_digest(workflow),
            path,
            package_versions,
        )

    def _revision_path(self, workflow_id: str, revision: int) -> Path:
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
            raise WorkflowError("workflow_revision_invalid", "Workflow revision must be positive.")
        if (
            not isinstance(workflow_id, str)
            or not re.fullmatch(r"[a-z0-9](?:[a-z0-9._-]{0,126}[a-z0-9])?", workflow_id)
            or workflow_id in {".", ".."}
        ):
            raise WorkflowError("workflow_id_invalid", "Workflow ID is invalid.")
        return self.root / workflow_id / f"{revision}.json"

    def _mutation_lock(self) -> RegistryMutationLock:
        return RegistryMutationLock(
            self.ai_root / "registry.lock",
            timeout_seconds=self._mutation_timeout_seconds,
        )

    def _emit(self, change: WorkflowChange) -> None:
        for listener in tuple(self._listeners):
            listener(change)


def _flush_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
