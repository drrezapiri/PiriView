"""Reproducible Training/Validation plans. No execution orchestration."""

from dataclasses import asdict, dataclass
from enum import Enum
from hashlib import sha256
import math

from .common import canonical_json


class PartitionStrategy(str, Enum):
    KFOLD = "kfold"
    SINGLE_SPLIT = "single_split"
    CUSTOM = "custom"


@dataclass(frozen=True)
class Fold:
    training: tuple[str, ...]
    validation: tuple[str, ...]

    def __post_init__(self):
        for cases in (self.training, self.validation):
            if (
                type(cases) is not tuple
                or not cases
                or any(not isinstance(c, str) or not c for c in cases)
                or len(set(cases)) != len(cases)
            ):
                raise ValueError(
                    "Each fold requires unique Training and Validation cases"
                )
        if set(self.training) & set(self.validation):
            raise ValueError("Training and Validation overlap")


@dataclass(frozen=True)
class FoldPlan:
    folds: tuple[Fold, ...]
    seed: int = 42
    grouping_field: str = ""
    stratification_field: str = ""
    validation_fraction: float = 0.2
    manual: bool = False
    strategy: PartitionStrategy = PartitionStrategy.SINGLE_SPLIT

    def __post_init__(self):
        if (
            type(self.folds) is not tuple
            or not 1 <= len(self.folds) <= 20
            or any(type(f) is not Fold for f in self.folds)
            or type(self.seed) is not int
            or not 0 <= self.seed < 2**31
            or not isinstance(self.grouping_field, str)
            or not isinstance(self.stratification_field, str)
            or type(self.validation_fraction) not in (float, int)
            or not 0 < self.validation_fraction < 1
            or type(self.manual) is not bool
            or type(self.strategy) is not PartitionStrategy
        ):
            raise ValueError("Invalid fold plan")
        cases = set(self.folds[0].training + self.folds[0].validation)
        if any(set(f.training + f.validation) != cases for f in self.folds):
            raise ValueError("Every fold must account for the same development cases")
        if self.strategy is PartitionStrategy.SINGLE_SPLIT and len(self.folds) != 1:
            raise ValueError("Single Training/Validation split requires one partition")
        if self.strategy is PartitionStrategy.KFOLD:
            if len(self.folds) < 2:
                raise ValueError("Standard K-fold requires at least two folds")
            held = [c for f in self.folds for c in f.validation]
            if len(held) != len(cases) or set(held) != cases:
                raise ValueError("K-fold validation must cover each case exactly once")

    @property
    def summary(self):
        if self.strategy is PartitionStrategy.KFOLD:
            return f"{len(self.folds)}-fold cross-validation"
        if self.strategy is PartitionStrategy.CUSTOM:
            return f"Custom / Manual · {len(self.folds)} partition(s)"
        f = self.folds[0]
        return f"Single split · Training: {len(f.training)} · Validation: {len(f.validation)}"

    def partition_label(self, index):
        if self.strategy is PartitionStrategy.SINGLE_SPLIT:
            return "Training / Validation"
        return f"{'Fold' if self.strategy is PartitionStrategy.KFOLD else 'Partition'} {index}"

    def to_dict(self):
        value = asdict(self)
        value["folds"] = [
            {"training": list(f.training), "validation": list(f.validation)}
            for f in self.folds
        ]
        if not self.manual:
            value.pop("manual")
        value["strategy"] = self.strategy.value
        return dict(schema_version=2, **value)

    def identity_dict(self):
        """Keep compatible pre-02G history/checkpoints at their existing identity.

        Schema 1 could represent only strict K-fold or one split. Custom strategy
        gets a distinct identity even if its current assignments happen to be CV.
        """
        value = self.to_dict()
        if self.strategy is not PartitionStrategy.CUSTOM:
            value.pop("strategy")
            value["schema_version"] = 1
        return value

    @classmethod
    def from_dict(cls, value):
        if isinstance(value, dict):
            value = dict(value, manual=value.get("manual", False))
            if value.get("schema_version") == 1 and "strategy" in value:
                raise ValueError("Schema-1 fold plans do not declare a strategy")
            # Explicit migration of the old, strictly validated schema. New plans
            # always serialize their selected strategy; never infer it on Run.
            if value.get("schema_version") == 1 and "strategy" not in value:
                folds = value.get("folds")
                value["strategy"] = (
                    "kfold"
                    if isinstance(folds, list) and len(folds) > 1
                    else "single_split"
                )
        if (
            not isinstance(value, dict)
            or set(value) != {"schema_version", *cls.__dataclass_fields__}
            or type(value["schema_version"]) is not int
            or value["schema_version"] not in (1, 2)
            or not isinstance(value["folds"], list)
        ):
            raise ValueError("Invalid fold plan")
        if any(
            not isinstance(f, dict)
            or set(f) != {"training", "validation"}
            or not isinstance(f["training"], list)
            or not isinstance(f["validation"], list)
            for f in value["folds"]
        ):
            raise ValueError("Invalid exact fold assignments")
        try:
            folds = tuple(
                Fold(tuple(f["training"]), tuple(f["validation"]))
                for f in value["folds"]
            )
            return cls(
                folds,
                value["seed"],
                value["grouping_field"],
                value["stratification_field"],
                value["validation_fraction"],
                value["manual"],
                PartitionStrategy(value["strategy"]),
            )
        except (KeyError, TypeError) as error:
            raise ValueError("Invalid fold plan") from error


def _field(detail, field_id):
    field = next(
        (f for f in detail.get("case_fields", ()) if f["field_id"] == field_id), None
    )
    if field is None or field.get("value") is None or field.get("value") == "":
        raise ValueError(
            f"{detail['case_name']}: grouping/stratification field is missing"
        )
    if field.get("kind") == "text":
        raise ValueError("Text case fields cannot be used for grouping or stratification")
    return canonical_json(field["value"]).decode()


def validate_plan(snapshot, plan):
    if not isinstance(plan, FoldPlan):
        raise ValueError("Choose a validated fold plan")
    cases = {c.case_id for c in snapshot.cases}
    for fold in plan.folds:
        references = set(fold.training + fold.validation)
        if references - cases:
            raise ValueError("Partition references a case outside this Dataset")
        if references != cases:
            raise ValueError("Fold plan must account for every Dataset case")
    for fold in plan.folds:
        memberships = {}
        for case, detail in zip(snapshot.cases, snapshot.metadata["cases"]):
            # Always protect recorded patient identity, in addition to an explicit group.
            keys = [("patient", case.patient_group_id)] if case.patient_group_id else []
            if plan.grouping_field:
                keys.append(("field", _field(detail, plan.grouping_field)))
            partition = case.case_id in fold.validation
            for key in keys:
                if key in memberships and memberships[key] != partition:
                    raise ValueError(
                        "Related patient/group cases cannot cross Training and Validation"
                    )
                memberships[key] = partition
    return plan


def generate_fold_plan(
    snapshot,
    *,
    k=None,
    seed=42,
    validation_fraction=0.2,
    grouping_field="",
    stratification_field="",
    strategy=None,
):
    """Stable group-level allocation; stratification requires homogeneous groups.

    Explicit impossible stratification is rejected, never silently downgraded.
    Automatic K is at most five and adapts to independent groups/class counts.
    """
    if strategy is None:
        strategy = PartitionStrategy.SINGLE_SPLIT if k == 1 else PartitionStrategy.KFOLD
    if type(strategy) is not PartitionStrategy:
        raise ValueError("Choose a partition strategy")
    if strategy is PartitionStrategy.SINGLE_SPLIT:
        if k not in (None, 1):
            raise ValueError("Single split does not have multiple folds")
        k = 1
    if strategy is PartitionStrategy.KFOLD and k == 1:
        raise ValueError("Standard K-fold requires at least two folds")
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Invalid partition seed")
    if type(validation_fraction) not in (int, float) or not 0 < validation_fraction < 1:
        raise ValueError("Validation fraction must be between zero and one")
    if strategy is PartitionStrategy.CUSTOM:
        if type(k) is not int or not 1 <= k <= 20:
            raise ValueError("Choose 1–20 custom partitions")
        # An explicit automatic starting point for Custom: reproducible independent
        # splits, with no promise of validation rotation or complete CV coverage.
        folds = tuple(
            generate_fold_plan(
                snapshot,
                k=1,
                seed=(seed + i) % 2**31,
                validation_fraction=validation_fraction,
                grouping_field=grouping_field,
                stratification_field=stratification_field,
                strategy=PartitionStrategy.SINGLE_SPLIT,
            ).folds[0]
            for i in range(k)
        )
        return validate_plan(
            snapshot,
            FoldPlan(
                folds,
                seed,
                grouping_field,
                stratification_field,
                validation_fraction,
                strategy=strategy,
            ),
        )
    # Connected components combine patient IDs and explicitly selected group IDs.
    cases = {c.case_id: c for c in snapshot.cases}
    parents = {c: c for c in cases}

    def root(c):
        while parents[c] != c:
            c = parents[c]
        return c

    identifiers = {}
    details = {c.case_id: d for c, d in zip(snapshot.cases, snapshot.metadata["cases"])}
    for case in snapshot.cases:
        keys = [("patient", case.patient_group_id)] if case.patient_group_id else []
        if grouping_field:
            keys.append(("field", _field(details[case.case_id], grouping_field)))
        for key in keys:
            if key in identifiers:
                a, b = root(case.case_id), root(identifiers[key])
                parents[max(a, b)] = min(a, b)
            identifiers[key] = case.case_id
    groups = {}
    for case in sorted(cases):
        groups.setdefault(root(case), []).append(case)
    strata = {}
    for group, members in groups.items():
        values = (
            {_field(details[c], stratification_field) for c in members}
            if stratification_field
            else {""}
        )
        if len(values) != 1:
            raise ValueError(
                "Stratification requires one category per patient/group; group contains mixed values"
            )
        strata.setdefault(next(iter(values)), []).append(group)
    if k is None:
        k = min(5, len(groups), min(map(len, strata.values())))
    if strategy is PartitionStrategy.KFOLD and type(k) is int and k < 2:
        raise ValueError("Not enough independent groups/categories for Standard K-fold")
    if type(k) is not int or not 1 <= k <= 20 or len(groups) < max(2, k):
        raise ValueError("Not enough independent groups for the requested fold plan")
    if any(len(s) < (2 if k == 1 else k) for s in strata.values()):
        raise ValueError(
            "Not enough independent groups in each category for stratification"
        )
    buckets = [[] for _ in range(2 if k == 1 else k)]
    for category, members in sorted(strata.items()):
        members.sort(
            key=lambda g: (sha256(canonical_json([seed, category, g])).hexdigest(), g)
        )
        if k == 1:
            count = min(
                len(members) - 1, max(1, math.ceil(len(members) * validation_fraction))
            )
            for i, g in enumerate(members):
                buckets[int(i < count)].extend(groups[g])
        else:
            sizes = [0] * k
            for g in members:
                i = min(range(k), key=lambda n: (sizes[n], len(buckets[n]), n))
                buckets[i].extend(groups[g])
                sizes[i] += len(groups[g])
    all_cases = set(cases)
    held = buckets[1:] if k == 1 else buckets
    folds = tuple(
        Fold(tuple(sorted(all_cases - set(v))), tuple(sorted(v))) for v in held
    )
    return validate_plan(
        snapshot,
        FoldPlan(
            folds,
            seed,
            grouping_field,
            stratification_field,
            validation_fraction,
            strategy=strategy,
        ),
    )
