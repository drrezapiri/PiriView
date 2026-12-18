"""Presentation choices for routine inference; multistage packages need a workflow."""
from dataclasses import dataclass
from piriview.ai.registry import RegistryError


@dataclass(frozen=True)
class SegmentationChoice:
    title: str
    install_id: str | None = None
    component_id: str | None = None
    workflow_reference: tuple[str, int] | None = None
    two_d: bool = False


def segmentation_choices(registry, workflows):
    choices = []
    if workflows is not None:
        for entry in workflows.list_entries():
            choices.append(SegmentationChoice(
                f'{entry.display_name} · revision {entry.revision}',
                workflow_reference=(entry.workflow_id, entry.revision)))
    for entry in registry.list_entries():
        try:
            record = registry.load_record(entry.install_id)
        except RegistryError:
            continue
        if len(record.components) != 1:
            continue
        component = record.components[0]
        if component.task != 'segmentation':
            continue
        choices.append(SegmentationChoice(f'{record.display_name} · v{record.model_version}',
            entry.install_id, component.component_id,
            two_d=bool(component.inputs and component.inputs[0].spatial_dimensions == 2)))
    return tuple(choices)
