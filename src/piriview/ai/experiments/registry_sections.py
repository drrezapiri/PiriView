"""Registry section inclusion and completeness; independent of Qt disclosure."""
from dataclasses import dataclass
from collections.abc import Mapping


@dataclass(frozen=True)
class RegistrySection:
    section_id: str
    title: str
    fields: tuple[str, ...] = ()
    metadata_key: str | None = None
    mandatory: bool = False


SECTIONS = (
    RegistrySection("identity", "Identity", ("name", "version", "description"), "identity", True),
    RegistrySection("authors", "Authors / ownership", ("authors", "institution", "contact"), mandatory=True),
    RegistrySection("intended_use", "Intended use", ("intended_use", "intended_population", "intended_setting", "limitations",
        "inclusion_criteria", "exclusion_criteria", "inclusion_exclusion", "notes"), mandatory=True),
    RegistrySection("training_population", "Training population", ("training_population",), "training_population"),
    RegistrySection("dataset", "Dataset provenance", metadata_key="dataset"),
    RegistrySection("task_io", "Task and typed I/O", metadata_key="task_io", mandatory=True),
    RegistrySection("engine", "Engine / backend", metadata_key="engine", mandatory=True),
    RegistrySection("preprocessing", "Preprocessing", metadata_key="preprocessing", mandatory=True),
    RegistrySection("training", "Training", metadata_key="training", mandatory=True),
    RegistrySection("validation", "Validation", metadata_key="validation", mandatory=True),
    RegistrySection("deployment", "Deployment", metadata_key="deployment", mandatory=True),
    RegistrySection("postprocessing", "Postprocessing", metadata_key="postprocessing", mandatory=True),
    RegistrySection("artifacts", "Artifacts / checksums", metadata_key="artifacts", mandatory=True),
    RegistrySection("software", "Software / reproducibility", metadata_key="software", mandatory=True),
    RegistrySection("license", "License / source", ("license", "source")),
)
REQUIRED_FIELDS = {"name": "Model name", "version": "Version", "authors": "Authors", "intended_use": "Intended use"}


def validate_inclusion(value):
    if value is None:
        return
    known = {s.section_id: s for s in SECTIONS}
    if (not isinstance(value, Mapping) or set(value) - set(known)
            or any(type(v) is not bool for v in value.values())):
        raise ValueError("Invalid registry section inclusion settings")
    if any(known[k].mandatory and not v for k, v in value.items()):
        raise ValueError("Mandatory registry sections cannot be excluded")


def has_content(value):
    if isinstance(value, Mapping):
        return any(has_content(v) for v in value.values())
    if isinstance(value, (tuple, list)):
        return any(has_content(v) for v in value)
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None  # Recorded zero/False are real values.


def section_content(section, fields, metadata):
    values = {k: fields.get(k, "") for k in section.fields}
    if section.metadata_key == "task_io":
        values.update(task=metadata.get("task"), typed_io=metadata.get("typed_io"))
    elif section.metadata_key:
        values["automatic"] = metadata.get(section.metadata_key)
    return values


def selection(draft, metadata):
    explicit = draft.get("registry_inclusion")
    validate_inclusion(explicit)
    explicit = explicit or {}
    fields = draft.get("fields", {})
    return {s.section_id: True if s.mandatory else explicit.get(s.section_id,
        has_content(section_content(s, fields, metadata))) for s in SECTIONS}


def completeness(section, fields, metadata):
    if any(not fields.get(k, "").strip() for k in section.fields if k in REQUIRED_FIELDS):
        return "Needs input"
    if not has_content(section_content(section, fields, metadata)):
        return "Needs attention" if section.mandatory else "Empty"
    if (section.section_id == "task_io" and not metadata.get("typed_io")
            or section.section_id == "artifacts" and not metadata.get("artifacts", {}).get("files")
            or section.section_id == "deployment" and not metadata.get("deployment", {}).get("method")):
        return "Needs attention"
    return "Complete"


def finalized_fields(draft, inclusion):
    fields = {k: v.strip() for k, v in draft["fields"].items()}
    for section in SECTIONS:
        if not inclusion[section.section_id]:
            for key in section.fields:
                fields[key] = ""
    return fields


def finalized_metadata(metadata, inclusion):
    result = dict(metadata, registry_inclusion=dict(inclusion))
    for section in SECTIONS:
        if not inclusion[section.section_id] and section.metadata_key:
            result.pop(section.metadata_key, None)
    return result
