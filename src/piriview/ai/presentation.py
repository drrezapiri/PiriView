"""UI-neutral model catalogue presentation for AI-03."""

from __future__ import annotations

from dataclasses import dataclass

from piriview.ai.contracts import ModelPackage, PackageDraft
from piriview.ai.registry import (
    InstallationState,
    IntegrityState,
    LocalModelRegistry,
    RegistryEntry,
    RegistryError,
    RuntimeState,
)
from piriview.ai.workflows import LocalWorkflowRegistry, SelectedInput


@dataclass(frozen=True)
class ComponentCard:
    component_id: str
    task: str
    inputs: str
    outputs: str
    adapter: str
    artifacts: str
    capabilities: str


@dataclass(frozen=True)
class ModelCard:
    install_id: str
    package_id: str
    version: str
    display_name: str
    installation: str
    integrity: str
    runtime: str
    compatibility: str
    evidence: str
    enabled: bool
    is_default: bool
    can_enable: bool
    can_default: bool
    components: tuple[ComponentCard, ...]
    details: str
    unavailable_reason: str
    engine: str = "Not declared"
    task_summary: str = ""
    technical_details: str = ""


class AIRegistryPresenter:
    """Translate registry state into stable, filterable model cards."""

    FILTERS = ("all", "enabled", "drafts", "attention")

    def __init__(
        self,
        registry: LocalModelRegistry,
        profile_id: str,
        workflow_registry: LocalWorkflowRegistry | None = None,
    ):
        self.registry = registry
        self.profile_id = profile_id
        self.workflow_registry = workflow_registry
        self._input_context = SelectedInput("No image selected.", None, None)

    def set_input_context(self, selected: str | SelectedInput) -> None:
        self._input_context = (
            selected
            if isinstance(selected, SelectedInput)
            else SelectedInput(str(selected or "No image selected."), None, None)
        )

    def cards(
        self,
        *,
        search: str = "",
        state_filter: str = "all",
        version: str | None = None,
    ) -> tuple[ModelCard, ...]:
        if state_filter not in self.FILTERS:
            raise ValueError(f"Unknown AI model filter: {state_filter}")
        needle = search.strip().casefold()
        result: list[ModelCard] = []
        for entry in self.registry.list_entries():
            card = self.card(entry.install_id)
            searchable = " ".join(
                (
                    card.display_name,
                    card.package_id,
                    card.version,
                    *(component.task for component in card.components),
                )
            ).casefold()
            if needle and needle not in searchable:
                continue
            if version and card.version != version:
                continue
            if state_filter == "enabled" and not card.enabled:
                continue
            if state_filter == "drafts" and entry.state is not InstallationState.DRAFT:
                continue
            if state_filter == "attention" and (
                entry.state is InstallationState.INSTALLED
                and entry.integrity is IntegrityState.VERIFIED
                and entry.enabled
                and entry.runtime is RuntimeState.READY
            ):
                continue
            result.append(card)
        return tuple(result)

    def versions(self) -> tuple[str, ...]:
        return tuple(
            sorted({entry.model_version for entry in self.registry.list_entries()})
        )

    def card(self, install_id: str) -> ModelCard:
        entry = self.registry.get_entry(install_id)
        try:
            record = self.registry.load_record(install_id)
        except RegistryError as error:
            entry = self.registry.get_entry(install_id)
            return self._broken_card(entry, str(error))
        components = tuple(
            ComponentCard(
                component.component_id,
                component.task.replace("_", " ").title(),
                ", ".join(_port_text(port) for port in component.inputs),
                ", ".join(_port_text(port) for port in component.outputs),
                _adapter_text(component.adapter),
                ", ".join(_artifact_text(artifact) for artifact in component.artifacts)
                or "No artifacts declared",
                ", ".join(
                    f"{name.replace('_', ' ')}: {capability.status.value}"
                    for name, capability in component.capabilities.items()
                ),
            )
            for component in record.components
        )
        publisher = record.publisher_card
        evidence = (
            f"{publisher.status}; {len(publisher.references)} reference(s); "
            f"license: {publisher.license or 'not documented'}"
        )
        workflows = (
            ()
            if self.workflow_registry is None
            else self.workflow_registry.entries_for_package(entry.package_id)
        )
        if workflows:
            selected_workflow = max(workflows, key=lambda item: item.revision)
            compatibility = self.workflow_registry.compatibility(
                selected_workflow.workflow_id,
                selected_workflow.revision,
                self._input_context,
            ).message
        else:
            compatibility = (
                "Not configured — import a validated workflow revision in Model Manager. "
                f"Selected input context: {self._input_context.description}"
            )
        blockers = _execution_blockers(entry, record, has_workflow=bool(workflows))
        details = "\n".join(
            (
                f"Model: {entry.display_name}",
                f"Version: {entry.model_version}",
                f"Record type: {'Draft' if isinstance(record, PackageDraft) else 'Resolved package'}",
                f"Installed: {entry.installed_at}",
                f"Publisher: {', '.join(publisher.authors)}",
                f"Organization: {publisher.organization or 'not documented'}",
                f"License: {publisher.license or 'not documented'}",
                f"Evidence status: {publisher.status}",
                f"Intended use: {publisher.intended_use}",
                f"References: {len(publisher.references)}",
                *(f"  {reference}" for reference in publisher.references),
                f"Managed files: {entry.total_bytes} bytes",
                f"Required PiriView features: {', '.join(record.required_features) or 'none'}",
                *(
                    (
                        "Unresolved metadata:",
                        *(f"  {item}" for item in record.unresolved),
                    )
                    if isinstance(record, PackageDraft)
                    else ()
                ),
            )
        )
        if publisher.details:
            from piriview.ai.registry_presentation import readable_rows
            details += "\n\nModel card:\n" + "\n".join(readable_rows(publisher.details))
        if record.extensions.get("org.piriview.model"):
            from piriview.ai.registry_presentation import registry_text
            details += "\n\nRegistry / provenance:\n" + registry_text(record.extensions["org.piriview.model"])
        else:
            details += "\nAugmentation provenance: Legacy / not recorded"
        requirement = record.extensions.get("org.piriview.model", {}).get("engine", {})
        engine_id = requirement.get("engine_id")
        task = record.extensions.get("org.piriview.model", {}).get("task")
        if task:
            inputs = ", ".join(a["variable"]["name"] for a in task["assignments"] if a["role"] == "input")
            targets = ", ".join(a["variable"]["name"] for a in task["assignments"] if a["role"] == "target")
            task_summary = f"{inputs} → {targets}"
        else:
            task_summary = "; ".join(f"{c.inputs} → {c.outputs}" for c in components)
        engine_label = "Local nnU-Net" if engine_id == "local_nnunet" else engine_id or ", ".join(c.adapter for c in components)
        configuration = (record.extensions.get("org.piriview.model", {}).get("engine", {}) or {}).get("configuration")
        if configuration:
            from piriview.ai.registry_presentation import value_text
            engine_label += " · " + value_text(configuration)
        return ModelCard(
            entry.install_id,
            entry.package_id,
            entry.model_version,
            entry.display_name,
            entry.state.value.replace("_", " ").title(),
            entry.integrity.value.replace("_", " ").title(),
            entry.runtime.value.replace("_", " ").title(),
            compatibility,
            evidence,
            entry.enabled,
            self.registry.default_install_id(self.profile_id, entry.package_id)
            == entry.install_id,
            entry.state is InstallationState.INSTALLED
            and entry.integrity is IntegrityState.VERIFIED,
            entry.enabled and entry.integrity is IntegrityState.VERIFIED,
            components,
            details,
            " ".join(blockers),
            engine_label,
            task_summary,
            f"Package: {entry.package_id}\nOriginal folder: {entry.source_path or 'not recorded'}",
        )

    def _broken_card(self, entry: RegistryEntry, problem: str) -> ModelCard:
        return ModelCard(
            entry.install_id,
            entry.package_id,
            entry.model_version,
            entry.display_name,
            entry.state.value.replace("_", " ").title(),
            entry.integrity.value.replace("_", " ").title(),
            entry.runtime.value.replace("_", " ").title(),
            "Unavailable — the package record could not be verified.",
            "Unavailable — inspect the package integrity.",
            False,
            False,
            False,
            False,
            (),
            problem,
            "The package record is missing or changed. Verify or remove the installation.",
        )


def _port_text(port) -> str:
    dimensions = (
        "" if port.spatial_dimensions is None else f" {port.spatial_dimensions}D"
    )
    requirement = "required" if port.required else "optional"
    details: list[str] = []
    if port.channels:
        details.append(
            "channels "
            + "/".join(
                f"{channel.name} [{channel.quantity}; {channel.unit}]"
                for channel in port.channels
            )
        )
    if port.labels:
        details.append(
            "labels " + "/".join(f"{label.value}:{label.name}" for label in port.labels)
        )
    if port.quantity is not None:
        details.append(f"{port.quantity}; {port.unit}")
    if port.geometry is not None:
        details.append(f"geometry {port.geometry}")
    if port.coverage is not None:
        details.append(f"coverage {port.coverage}")
    suffix = "" if not details else "; " + "; ".join(details)
    return f"{port.name}: {port.kind.value}{dimensions} ({requirement}{suffix})"


def _adapter_text(adapter) -> str:
    parts = [f"{adapter.adapter_id} API {adapter.api_version}"]
    if adapter.framework:
        parts.append(adapter.framework)
    parts.append(
        "runtime profile " + (adapter.qualified_runtime_profile or "not documented")
    )
    return "; ".join(parts)


def _artifact_text(artifact) -> str:
    size = (
        "unresolved" if artifact.size_bytes is None else f"{artifact.size_bytes} bytes"
    )
    return f"{artifact.artifact_id} [{artifact.role}; {size}]"


def _execution_blockers(
    entry: RegistryEntry,
    record: ModelPackage | PackageDraft,
    *,
    has_workflow: bool = False,
) -> tuple[str, ...]:
    blockers: list[str] = []
    if isinstance(record, PackageDraft):
        blockers.append("Package metadata is unresolved.")
    if entry.state is not InstallationState.INSTALLED:
        blockers.append(f"Installation state is {entry.state.value}.")
    if entry.integrity is not IntegrityState.VERIFIED:
        blockers.append(f"Integrity state is {entry.integrity.value}.")
    if not entry.enabled:
        blockers.append("The model is disabled.")
    if entry.runtime is not RuntimeState.READY:
        blockers.append(
            "No qualified runtime is ready. Check AI Engines."
        )
    if not has_workflow:
        blockers.append("No configured workflow is available. Configure a workflow first.")
    blockers.append("Use a qualified model workflow for execution.")
    return tuple(blockers)
