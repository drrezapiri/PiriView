"""Read-only setup readiness shared by Experiment views; no runtime implementation."""

from dataclasses import dataclass

from piriview.ai.contracts.folds import Fold, FoldPlan, _field, validate_plan
from piriview.ai.training.pipeline import read_single_model_pipeline
from piriview.ai.training_models import effective_task


def effective_plan(configuration):
    plan = configuration.fold_plan
    prep = configuration.preparation
    if plan is not None:
        return plan
    if prep is None:
        return None
    if prep.fold_plan is not None:
        return prep.fold_plan
    # An accepted legacy single split is one plan, never pretend repeated copies are CV.
    return FoldPlan(
        (
            Fold(
                tuple(c.case_id for c in prep.cases if c.partition == "train"),
                tuple(c.case_id for c in prep.cases if c.partition == "validation"),
            ),
        ),
        seed=prep.seed,
    )


def manual_plan(snapshot, template, assignments):
    if isinstance(assignments, (tuple, list)):
        if len(assignments) != len(template.folds):
            raise ValueError("Assign every saved partition")
        cases = {c.case_id for c in snapshot.cases}
        folds = []
        for assignment in assignments:
            if not isinstance(assignment, dict) or set(assignment) != cases:
                raise ValueError("Assign every Dataset case in every partition")
            if any(v not in {"train", "validation"} for v in assignment.values()):
                raise ValueError("Choose Training or Validation for each case")
            folds.append(
                Fold(
                    tuple(sorted(c for c, v in assignment.items() if v == "train")),
                    tuple(
                        sorted(c for c, v in assignment.items() if v == "validation")
                    ),
                )
            )
        from dataclasses import replace

        return validate_plan(
            snapshot, replace(template, folds=tuple(folds), manual=True)
        )
    if set(assignments) != {c.case_id for c in snapshot.cases}:
        raise ValueError("Assign every Dataset case")
    count = len(template.folds)
    allowed = {"train", "validation"} if count == 1 else set(range(count))
    if any(
        v not in allowed or (count > 1 and type(v) is not int)
        for v in assignments.values()
    ):
        raise ValueError(
            "Choose one Training/Validation assignment or validation fold per case"
        )
    cases = set(assignments)
    folds = tuple(
        Fold(
            tuple(sorted(cases - {c for c, v in assignments.items() if v == held})),
            tuple(sorted(c for c, v in assignments.items() if v == held)),
        )
        for held in (["validation"] if count == 1 else range(count))
    )
    return validate_plan(
        snapshot,
        FoldPlan(
            folds,
            template.seed,
            template.grouping_field,
            template.stratification_field,
            template.validation_fraction,
            manual=True,
            strategy=template.strategy,
        ),
    )


def partition_warnings(snapshot, plan):
    if not plan.stratification_field:
        return ()
    categories = {
        c.case_id: _field(d, plan.stratification_field)
        for c, d in zip(snapshot.cases, snapshot.metadata["cases"])
    }
    all_values = set(categories.values())
    warnings = []
    for i, fold in enumerate(plan.folds):
        if any(
            {categories[c] for c in membership} != all_values
            for membership in (fold.training, fold.validation)
        ):
            warnings.append(
                f"Fold {i}: at least one stratification category is absent from Training or Validation."
            )
    return tuple(warnings)


def partition_status(configuration):
    """Validate saved membership; legacy explicit held-out cases stay held out."""
    try:
        plan = effective_plan(configuration)
        if plan is None:
            return "Not generated"
        snapshot = configuration.dataset.snapshot
        prep = configuration.preparation
        if (
            configuration.fold_plan is None
            and prep is not None
            and prep.fold_plan is None
        ):
            from types import SimpleNamespace

            ids = set(plan.folds[0].training + plan.folds[0].validation)
            pairs = [
                (c, d)
                for c, d in zip(snapshot.cases, snapshot.metadata["cases"])
                if c.case_id in ids
            ]
            snapshot = SimpleNamespace(
                cases=tuple(c for c, d in pairs),
                metadata={"cases": tuple(d for c, d in pairs)},
            )
        validate_plan(snapshot, plan)
        return "Ready"
    except (ValueError, TypeError, AttributeError):
        return "Needs attention"


def registered_model(registry, configuration):
    from piriview.ai.contracts import TrainingStageConfiguration

    if configuration.pipeline is None:
        return None
    stages = [
        s.configuration
        for s in configuration.pipeline.stages
        if type(s.configuration) is TrainingStageConfiguration
    ]
    if len(stages) != 1:
        return None
    stage = stages[0]
    models = tuple(
        m
        for m in registry.training_models(effective_task(configuration))
        if m.engine_id == (stage.engine_id or registry.default_engine_id)
        and m.backend_id == stage.backend_id
        and m.configuration == stage.parameters.get("configuration")
    )
    return next(
        (m for m in models if stage.parameters.get("model_id") in (None, m.model_id)),
        None,
    )


@dataclass(frozen=True)
class PreparationStatus:
    state: str
    message: str
    path: object = None


def preprocessing_status(execution, configuration):
    if (
        configuration.pipeline is None
        or execution is None
        or not hasattr(execution, "preprocessing_status")
    ):
        return PreparationStatus("Required", "Preprocessing has not been confirmed")
    try:
        ready, message, path = execution.preprocessing_status(
            configuration.dataset, configuration.pipeline
        )
        if ready:
            return PreparationStatus("Ready", message, path)
        # A changed recipe creates a different fingerprint; distinguish older completed caches.
        settings = read_single_model_pipeline(configuration.pipeline)[2]
        from pathlib import Path

        base = (
            Path(settings.preprocessing_directory)
            if settings.preprocessing_directory
            else None
        )
        prior = (
            base is not None
            and base.is_dir()
            and any(base.glob("*/piriview_preprocessed.json"))
        )
        needs_update = (
            prior or "changed" in message.lower() or "incomplete" in message.lower()
        )
        return PreparationStatus(
            "Needs update" if needs_update else "Required", message, path
        )
    except (ValueError, OSError, KeyError, TypeError) as error:
        return PreparationStatus("Needs update", str(error))


def readiness(state, execution, *, unsaved=False, augmentation_unsaved=False, disk_saved=True):
    config = state.configuration
    checks = {}
    checks["Experiment"] = (
        "Selected" if state.selected_experiment is not None else "Not selected"
    )
    task = effective_task(config)
    checks["Task"] = (
        "Ready"
        if task and task.selected("input") and task.selected("target")
        else "Not defined"
    )
    checks["Partition"] = partition_status(config)
    checks["Dataset"] = (
        "Verified" if state.verification.value == "verified" else "Needs verification"
    )
    checks["Preprocessing"] = preprocessing_status(execution, config).state
    model = None
    if execution is not None and hasattr(execution, "engines"):
        try:
            model = registered_model(execution.engines, config)
        except (ValueError, AttributeError):
            pass
    checks["Model"] = "Selected" if model is not None else "Not selected"
    checks["Training settings"] = (
        "Unsaved"
        if unsaved or not disk_saved
        else "Ready"
        if config.pipeline is not None
        else "Not configured"
    )
    try:
        if execution is not None and hasattr(execution,"validate_augmentation"):
            execution.validate_augmentation(config)
        checks["Augmentation"] = "Unsaved changes" if augmentation_unsaved else "Ready"
    except (ValueError,AttributeError) as error:
        checks["Augmentation"] = "Needs attention: " + str(error)
    try:
        engine = execution.engine_status(config.pipeline)
        checks["AI engine"] = "Ready" if engine.ready else "Needs setup"
        if (
            engine.ready
            and config.pipeline is not None
            and hasattr(execution, "capabilities")
        ):
            settings = read_single_model_pipeline(config.pipeline)[2]
            execution.capabilities(config.pipeline).resolve(settings.device)
    except (ValueError, AttributeError):
        checks["AI engine"] = "Needs setup / device qualification"
    acceptable = {"Ready", "Selected", "Verified"}
    return checks, all(v in acceptable for v in checks.values())
