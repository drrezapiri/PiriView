"""Backend-neutral experiment inputs/outputs and dataset variable discovery."""

from dataclasses import asdict, dataclass

ROLES = ("input", "target", "stratify", "group", "report", "ignore")
KINDS = ("image", "segmentation", "case_field")


@dataclass(frozen=True)
class TaskVariable:
    variable_id: str
    name: str
    kind: str
    value_type: str = ""

    def __post_init__(self):
        if (
            not isinstance(self.variable_id, str)
            or not 1 <= len(self.variable_id) <= 512
            or not isinstance(self.name, str)
            or not 1 <= len(self.name) <= 256
            or self.kind not in KINDS
            or self.value_type not in ("", "categorical", "scalar", "boolean", "text")
        ):
            raise ValueError("Invalid discovered task variable")


@dataclass(frozen=True)
class TaskAssignment:
    variable: TaskVariable
    role: str

    def __post_init__(self):
        if not isinstance(self.variable, TaskVariable) or self.role not in ROLES:
            raise ValueError("Invalid task role")
        if self.variable.kind != "case_field" and self.role not in (
            "input",
            "target",
            "ignore",
        ):
            raise ValueError("Image/segmentation roles must be Input, Target or Ignore")


@dataclass(frozen=True)
class TaskSignature:
    assignments: tuple[TaskAssignment, ...]

    def __post_init__(self):
        if (
            type(self.assignments) is not tuple
            or len(self.assignments) > 256
            or any(not isinstance(a, TaskAssignment) for a in self.assignments)
            or len({a.variable.variable_id for a in self.assignments})
            != len(self.assignments)
            or sum(a.role == "group" for a in self.assignments) > 1
            or sum(a.role == "stratify" for a in self.assignments) > 1
        ):
            raise ValueError(
                "Task variables must be unique; choose at most one Group and Stratify field"
            )

    def selected(self, role, kind=None):
        return tuple(
            a.variable
            for a in self.assignments
            if a.role == role and (kind is None or a.variable.kind == kind)
        )

    def to_dict(self):
        return {
            "schema_version": 1,
            "assignments": [asdict(a) for a in self.assignments],
        }

    @classmethod
    def from_dict(cls, value):
        if (
            not isinstance(value, dict)
            or set(value) != {"schema_version", "assignments"}
            or type(value["schema_version"]) is not int
            or value["schema_version"] != 1
            or not isinstance(value["assignments"], list)
        ):
            raise ValueError("Invalid task signature")
        if any(
            not isinstance(a, dict) or set(a) != {"variable", "role"}
            for a in value["assignments"]
        ):
            raise ValueError("Invalid task assignment")
        try:
            return cls(
                tuple(
                    TaskAssignment(TaskVariable(**a["variable"]), a["role"])
                    for a in value["assignments"]
                )
            )
        except (KeyError, TypeError) as error:
            raise ValueError("Invalid task signature") from error


def discover_variables(snapshot):
    """Union of recorded channels, meaningful label names and typed case fields.

    IDs are transport bindings; displayed names never expose segmentation filenames.
    Per-case availability/ambiguity is checked when building an executable task.
    """
    found = {}
    for detail in snapshot.metadata["cases"]:
        for image in detail["inputs"]:
            name = image["channel_id"]
            key = "image:" + name
            found[key] = TaskVariable(key, name, "image")
        for mask in detail["segmentations"]:
            for label in mask["labels"]:
                key = "segmentation:" + label["name"]
                found[key] = TaskVariable(key, label["name"], "segmentation")
        for field in detail.get("case_fields", ()):
            key = "field:" + field["field_id"]
            kind = {
                "scalar": "scalar",
                "number": "scalar",
                "integer": "scalar",
                "float": "scalar",
                "boolean": "boolean",
                "bool": "boolean",
                "choice": "categorical",
                "category": "categorical",
                "categorical": "categorical",
            }.get(field["kind"], "text")
            variable = TaskVariable(key, field["name"], "case_field", kind)
            if key in found and found[key] != variable:
                raise ValueError("Inconsistent case-field definitions in Dataset")
            found[key] = variable
    return tuple(found[key] for key in sorted(found))


def segmentation_mapping(snapshot, task):
    """Resolve each selected label to one unambiguous native mask per case."""
    labels = tuple(v.name for v in task.selected("target", "segmentation"))
    mapping = {}
    for case, detail in zip(snapshot.cases, snapshot.metadata["cases"]):
        sources = []
        for name in labels:
            matches = [
                mask["segmentation_id"]
                for mask in detail["segmentations"]
                if name in {label["name"] for label in mask["labels"]}
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"{detail['case_name']}: target {name} needs one unambiguous segmentation"
                )
            sources.append((name, matches[0]))
        mapping[case.case_id] = tuple(sources)
    return mapping
