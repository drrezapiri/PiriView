"""Allowlisted, framework-independent segmentation preparation options (AI-09)."""

from dataclasses import asdict, dataclass
import re
from .folds import FoldPlan


def validate_device_preference(value):
    if not isinstance(value, str) or (
        value not in ("automatic", "cpu")
        and re.fullmatch(r"cuda:(0|[1-9][0-9]?)", value) is None
    ):
        raise ValueError("Choose Automatic, CPU or an explicit CUDA device")
    return value


PARTITIONS = ("train", "validation", "test", "external", "excluded")
COMPLETE = ("complete_positive", "complete_negative")


def _text(value, label):
    if (
        not isinstance(value, str)
        or not value.strip()
        or value != value.strip()
        or len(value) > 256
    ):
        raise ValueError(f"Choose an explicit {label} (1–256 characters)")
    return value


def _keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError("Unsupported or incomplete experiment preparation options")


@dataclass(frozen=True)
class SegmentationRecipe:
    """Names map to contiguous output values 1..N; zero is background, never missing."""

    channels: tuple[str, ...]
    labels: tuple[str, ...]
    task: str = "binary"
    dimensionality: str = "3d"
    normalization: str = "none"
    augmentation: str = "none"

    def __post_init__(self):
        for values, name in (
            (self.channels, "ordered channel"),
            (self.labels, "foreground label"),
        ):
            if not isinstance(values, tuple) or not 1 <= len(values) <= 16:
                raise ValueError(f"Choose 1–16 {name}s")
            for value in values:
                _text(value, name)
            if len({value.casefold() for value in values}) != len(values):
                raise ValueError(f"Duplicate {name}")
        if self.task not in ("binary", "multiclass") or (self.task == "binary") != (
            len(self.labels) == 1
        ):
            raise ValueError(
                "Binary tasks require one foreground label; multiclass tasks require two or more"
            )
        if self.dimensionality not in ("3d", "2d_axial"):
            raise ValueError(
                "Choose whole native 3D or a per-case native axial 2D slice"
            )
        if self.normalization not in (
            "none",
            "training_zscore",
        ) or self.augmentation not in ("none", "training_mirror"):
            raise ValueError(
                "Unsupported preprocessing or augmentation; arbitrary trainer options are not accepted"
            )

    def to_dict(self):
        return dict(schema_version=1, **asdict(self))

    @classmethod
    def from_dict(cls, value):
        _keys(
            value,
            (
                "schema_version",
                "channels",
                "labels",
                "task",
                "dimensionality",
                "normalization",
                "augmentation",
            ),
        )
        if type(value["schema_version"]) is not int or value["schema_version"] != 1:
            raise ValueError("Unsupported segmentation recipe version")
        if not isinstance(value["channels"], list) or not isinstance(
            value["labels"], list
        ):
            raise ValueError("Recipe channels and labels must be ordered lists")
        return cls(
            tuple(value["channels"]),
            tuple(value["labels"]),
            value["task"],
            value["dimensionality"],
            value["normalization"],
            value["augmentation"],
        )


@dataclass(frozen=True)
class ExperimentCaseSelection:
    case_id: str
    segmentation_id: str
    partition: str
    exclusion_reason: str = ""
    slice_index: int | None = None
    slice_completeness: str = ""
    slice_reviewed: bool = False
    label_sources: tuple[tuple[str, str], ...] = ()

    def __post_init__(self):
        _text(self.case_id, "snapshot case identity")
        if self.partition not in PARTITIONS:
            raise ValueError(
                "Choose a partition or an explicit exclusion for every case"
            )
        if self.partition == "excluded":
            _text(self.exclusion_reason, "exclusion reason")
        else:
            _text(self.segmentation_id, "reference segmentation")
            if self.exclusion_reason:
                raise ValueError("Included cases cannot have an exclusion reason")
        if (
            type(self.label_sources) is not tuple
            or len(self.label_sources) > 16
            or any(
                type(pair) is not tuple
                or len(pair) != 2
                or any(not isinstance(v, str) or not v for v in pair)
                for pair in self.label_sources
            )
            or len({pair[0] for pair in self.label_sources}) != len(self.label_sources)
        ):
            raise ValueError("Invalid selected segmentation target bindings")
        if self.slice_index is not None and (
            type(self.slice_index) is not int or self.slice_index < 0
        ):
            raise ValueError("A native slice index must be a non-negative integer")
        if (
            self.slice_completeness not in ("", *COMPLETE)
            or type(self.slice_reviewed) is not bool
        ):
            raise ValueError("Invalid per-case 2D completeness review")

    def to_dict(self):
        value = asdict(self)
        if not self.label_sources:
            value.pop("label_sources")
        else:
            value["label_sources"] = [list(pair) for pair in self.label_sources]
        return value

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError("Invalid case selection")
        value = dict(value)
        value.setdefault("label_sources", [])
        _keys(value, cls.__dataclass_fields__)
        if not isinstance(value["label_sources"], list):
            raise ValueError("Invalid target bindings")
        value["label_sources"] = tuple(tuple(p) for p in value["label_sources"])
        return cls(**value)


@dataclass(frozen=True)
class ExperimentOptions:
    recipe: SegmentationRecipe
    cases: tuple[ExperimentCaseSelection, ...]
    seed: int
    patient_groups_reviewed: bool
    output_directory: str
    device: str = "automatic"
    undeclared_references_reviewed: bool = False
    fold_plan: FoldPlan | None = None

    def __post_init__(self):
        if not isinstance(self.recipe, SegmentationRecipe):
            raise ValueError("Choose a validated segmentation recipe")
        if not isinstance(self.cases, tuple) or not 1 <= len(self.cases) <= 1000:
            raise ValueError("Select 1–1000 frozen cases")
        if any(not isinstance(case, ExperimentCaseSelection) for case in self.cases):
            raise ValueError("Invalid experiment case selection")
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("Duplicate experiment case")
        if type(self.seed) is not int or not 0 <= self.seed < 2**31:
            raise ValueError("Seed must be an integer between 0 and 2147483647")
        if type(self.patient_groups_reviewed) is not bool:
            raise ValueError("Invalid legacy grouping flag")
        if self.fold_plan is not None:
            from .folds import FoldPlan

            if type(self.fold_plan) is not FoldPlan:
                raise ValueError("Choose a validated fold plan")
        if (
            not isinstance(self.output_directory, str)
            or not self.output_directory.strip()
        ):
            raise ValueError("Choose an explicit new training output directory")
        validate_device_preference(self.device)
        if type(self.undeclared_references_reviewed) is not bool:
            raise ValueError("Reference review must be an explicit boolean")

    def to_dict(self):
        result = dict(
            recipe=self.recipe.to_dict(),
            cases=[case.to_dict() for case in self.cases],
            seed=self.seed,
            patient_groups_reviewed=self.patient_groups_reviewed,
            output_directory=self.output_directory,
            device=self.device,
        )
        if self.undeclared_references_reviewed:
            result["undeclared_references_reviewed"] = True
        if self.fold_plan is not None:
            result["fold_plan"] = self.fold_plan.to_dict()
        return result

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError("Invalid experiment preparation options")
        value = dict(value)
        value.setdefault("undeclared_references_reviewed", False)
        value.setdefault("fold_plan", None)
        _keys(value, cls.__dataclass_fields__)
        if not isinstance(value["cases"], list):
            raise ValueError("Experiment cases must be a list")
        return cls(
            SegmentationRecipe.from_dict(value["recipe"]),
            tuple(ExperimentCaseSelection.from_dict(item) for item in value["cases"]),
            value["seed"],
            value["patient_groups_reviewed"],
            value["output_directory"],
            value["device"],
            value["undeclared_references_reviewed"],
            None
            if value["fold_plan"] is None
            else FoldPlan.from_dict(value["fold_plan"]),
        )
