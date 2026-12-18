"""Shared experiment/TRAIN configuration and transient input status.

Internal dict conversion supplies serialization readiness, not a new project format.
Dataset restoration requires the caller's explicitly imported portable input.
"""

from dataclasses import dataclass, replace
from enum import Enum

from piriview.ai.contracts.common import canonical_json, thaw_json
from piriview.ai.contracts.folds import FoldPlan
from piriview.ai.contracts.pipeline import PipelineSpec
from piriview.ai.contracts.preparation import ExperimentOptions
from piriview.ai.contracts.task import TaskSignature

from .dataset import ExperimentDataset


def _dataset_reference(dataset):
    if dataset is None:
        return None
    snapshot = dataset.snapshot
    return dict(
        path=str(dataset.path),
        dataset_id=snapshot.dataset_id,
        revision=snapshot.revision,
        content_sha256=snapshot.content_sha256,
        package_schema_version=dataset.package_schema_version,
        manifest_sha256=dataset.manifest_sha256,
    )


@dataclass(frozen=True)
class ExperimentConfiguration:
    """Serializable configuration; retains one input reference, never dataset copies.

    Preparation remains the reviewed AI-09 declaration. Once Local nnU-Net creates its
    canonical single-model pipeline, that pipeline is the executable authority and
    preparation edits rebuild it atomically. Arbitrary TRAIN-01 drafts remain
    independent and are never silently rewritten.
    """

    dataset: ExperimentDataset | None = None
    preparation: ExperimentOptions | None = None
    pipeline: PipelineSpec | None = None
    task: TaskSignature | None = None
    fold_plan: FoldPlan | None = None

    def __post_init__(self):
        if self.pipeline is not None and type(self.pipeline) is not PipelineSpec:
            raise ValueError("Choose a typed PipelineSpec or None")
        if self.dataset is not None and (
            not isinstance(self.dataset, ExperimentDataset)
            or self.dataset.package_schema_version is None
            or self.dataset.manifest_sha256 is None
        ):
            raise ValueError(
                "Choose an independently imported portable Experiment dataset"
            )
        if self.fold_plan is not None:
            from piriview.ai.contracts.folds import validate_plan

            if self.dataset is None:
                raise ValueError("Fold plan requires a Dataset")
            validate_plan(self.dataset.snapshot, self.fold_plan)
        if self.task is not None:
            from piriview.ai.contracts.task import TaskSignature, discover_variables

            if not isinstance(self.task, TaskSignature) or self.dataset is None:
                raise ValueError("Task definition requires an imported Dataset")
            available = set(discover_variables(self.dataset.snapshot))
            if any(a.variable not in available for a in self.task.assignments):
                raise ValueError("Task variable is outside this Dataset")
        if (
            isinstance(self.preparation, ExperimentOptions)
            and self.preparation.fold_plan is not None
        ):
            from piriview.ai.contracts.folds import validate_plan

            validate_plan(self.dataset.snapshot, self.preparation.fold_plan)
            if (
                self.fold_plan is not None
                and self.fold_plan != self.preparation.fold_plan
            ):
                raise ValueError("Experiment fold plans are inconsistent")
            if self.pipeline is not None:
                from piriview.ai.training.pipeline import read_single_model_pipeline

                _, _, setting = read_single_model_pipeline(self.pipeline)
                if setting.fold >= len(self.preparation.fold_plan.folds):
                    raise ValueError("Selected fold is outside the stored plan")
                fold = self.preparation.fold_plan.folds[setting.fold]
                if {
                    c.case_id for c in self.preparation.cases if c.partition == "train"
                } != set(fold.training) or {
                    c.case_id
                    for c in self.preparation.cases
                    if c.partition == "validation"
                } != set(fold.validation):
                    raise ValueError(
                        "Preparation does not match the selected exact fold"
                    )
        if self.preparation is None:
            if (
                self.pipeline is not None
                and self.pipeline.pipeline_id == "single-model"
            ):
                raise ValueError(
                    "Single-model TRAIN pipeline requires reviewed preparation"
                )
            return
        if not isinstance(self.preparation, ExperimentOptions) or self.dataset is None:
            raise ValueError(
                "Preparation requires a Dataset and validated ExperimentOptions"
            )
        details = {
            case.case_id: detail
            for case, detail in zip(
                self.dataset.snapshot.cases, self.dataset.snapshot.metadata["cases"]
            )
        }
        for selection in self.preparation.cases:
            detail = details.get(selection.case_id)
            if detail is None:
                raise ValueError("Preparation references a case outside this Dataset")
            if selection.partition != "excluded" and selection.segmentation_id not in {
                mask["segmentation_id"] for mask in detail["segmentations"]
            }:
                raise ValueError(
                    "Preparation references a segmentation outside this Dataset case"
                )
            for _, segment in selection.label_sources:
                if segment not in {
                    mask["segmentation_id"] for mask in detail["segmentations"]
                }:
                    raise ValueError(
                        "Selected target segmentation is outside this Dataset"
                    )

        if self.pipeline is not None and self.pipeline.pipeline_id == "single-model":
            from piriview.ai.training.pipeline import (
                build_single_model_pipeline,
                read_single_model_pipeline,
            )

            _, _, settings = read_single_model_pipeline(self.pipeline)
            if self.pipeline != build_single_model_pipeline(
                self.dataset, self.preparation, settings
            ):
                raise ValueError(
                    "Single-model TRAIN pipeline is inconsistent with Experiment input or preparation"
                )
        # Geometry/task/group-leakage/readiness checks remain in their existing owners.

    def to_dict(self):
        """Configuration only: no snapshot duplication, verification or live resources."""
        value = dict(
            dataset=_dataset_reference(self.dataset),
            preparation=None
            if self.preparation is None
            else thaw_json(self.preparation.to_dict()),
        )
        if self.pipeline is not None:
            value["pipeline"] = self.pipeline.to_dict()
        if self.task is not None:
            value["task"] = self.task.to_dict()
        if self.fold_plan is not None:
            value["fold_plan"] = self.fold_plan.to_dict()
        return value

    @classmethod
    def from_dict(cls, value, *, dataset=None):
        """Bind configuration to an explicitly imported input; performs no file IO.

        This must not resolve a latest-version index silently, open Batch, or trust
        serialized snapshot data as a replacement for portable-package verification.
        """
        if (
            not isinstance(value, dict)
            or not {"dataset", "preparation"} <= set(value)
            or set(value) - {"dataset", "preparation", "pipeline", "task", "fold_plan"}
        ):
            raise ValueError("Unsupported experiment configuration fields")
        cls(dataset)  # Validate the bound input before reading its identity.
        # Canonical JSON distinguishes booleans/numbers as well as reference identity.
        if canonical_json(value["dataset"]) != canonical_json(
            _dataset_reference(dataset)
        ):
            raise ValueError(
                "Configuration requires the same explicitly imported Dataset"
            )
        preparation = (
            None
            if value["preparation"] is None
            else ExperimentOptions.from_dict(value["preparation"])
        )
        pipeline = (
            None
            if value.get("pipeline") is None
            else PipelineSpec.from_dict(value["pipeline"])
        )
        from piriview.ai.contracts.task import TaskSignature

        task = (
            None
            if value.get("task") is None
            else TaskSignature.from_dict(value["task"])
        )
        from piriview.ai.contracts.folds import FoldPlan

        plan = (
            None
            if value.get("fold_plan") is None
            else FoldPlan.from_dict(value["fold_plan"])
        )
        return cls(dataset, preparation, pipeline, task, plan)


class DatasetVerification(str, Enum):
    NOT_CHECKED = "not_checked"
    VERIFIED = "verified"
    FAILED = "failed"


class ExperimentState:
    """Single shared owner. Frozen configuration and transient status are separate.

    Mutations validate candidates before replacing committed configuration. Callers
    serialize configuration only. UI/worker handles belong to external execution/
    presentation owners; no callbacks or process machinery are stored here.
    The orchestration caller serializes commits; workers consume frozen inputs
    and return outcomes associated with the captured input reference.
    """

    def __init__(self, configuration=None):
        if configuration is not None and not isinstance(
            configuration, ExperimentConfiguration
        ):
            raise ValueError("Choose a validated ExperimentConfiguration")
        self._configuration = (
            configuration if configuration is not None else ExperimentConfiguration()
        )
        self._verification = DatasetVerification.NOT_CHECKED
        self._experiments = ()
        self.selected_experiment_id = None

    @property
    def configuration(self):
        return self._configuration

    @property
    def dataset(self):
        return self._configuration.dataset

    @property
    def verification(self):
        return self._verification

    @property
    def pipeline(self):
        return self._configuration.pipeline

    def set_dataset(self, dataset):
        """Clear input-bound preparation and an executable input-bound pipeline."""
        preparation = (
            self.configuration.preparation if dataset == self.dataset else None
        )
        pipeline = self.configuration.pipeline
        if dataset != self.dataset and _is_single_model_pipeline(pipeline):
            pipeline = None
        candidate = replace(
            self.configuration,
            dataset=dataset,
            preparation=preparation,
            pipeline=pipeline,
            task=self.configuration.task if dataset == self.dataset else None,
            fold_plan=self.configuration.fold_plan if dataset == self.dataset else None,
        )
        if dataset != self.dataset:
            self._experiments = ()
            self.selected_experiment_id = None
        self._commit(candidate)
        self._verification = DatasetVerification.NOT_CHECKED

    def set_preparation(self, preparation):
        pipeline = self.configuration.pipeline
        if _is_single_model_pipeline(pipeline):
            from piriview.ai.training.pipeline import (
                build_single_model_pipeline,
                read_single_model_pipeline,
            )

            _, _, settings = read_single_model_pipeline(pipeline)
            settings = replace(
                settings,
                device=preparation.device,
                output_directory=preparation.output_directory,
            )
            pipeline = build_single_model_pipeline(self.dataset, preparation, settings)
        candidate = replace(
            self.configuration, preparation=preparation, pipeline=pipeline
        )
        self._commit(candidate)

    def configure_preparation(self, preparation):
        """Commit AI Experiment review and its executable graph in one transaction."""
        from piriview.ai.training.pipeline import (
            build_single_model_pipeline,
            read_single_model_pipeline,
            suggested_settings,
        )

        if _is_single_model_pipeline(self.pipeline):
            _, _, current = read_single_model_pipeline(self.pipeline)
            settings = replace(
                current,
                device=preparation.device,
                output_directory=preparation.output_directory,
            )
        else:
            settings = suggested_settings(self.dataset, preparation)
        pipeline = build_single_model_pipeline(self.dataset, preparation, settings)
        self._commit(
            ExperimentConfiguration(
                self.dataset,
                preparation,
                pipeline,
                self.configuration.task,
                self.configuration.fold_plan,
            )
        )

    def restore_configuration(self, configuration):
        """Adopt a verified companion without briefly replacing the input with a draft."""
        if not isinstance(configuration, ExperimentConfiguration):
            raise ValueError("Choose a validated ExperimentConfiguration")
        self._configuration = configuration
        self._verification = DatasetVerification.NOT_CHECKED

    def set_pipeline(self, pipeline):
        """Commit an immutable structural draft; input, preparation and status stay owned here."""
        candidate = replace(self.configuration, pipeline=pipeline)
        self._commit(candidate)

    def configure_single_model(self, settings):
        """Commit one canonical executable pipeline from the current domain input."""
        from piriview.ai.training.pipeline import build_single_model_pipeline

        pipeline = build_single_model_pipeline(
            self.dataset, self.configuration.preparation, settings
        )
        self._commit(replace(self.configuration, pipeline=pipeline))

    def set_training_settings(self, settings):
        """Select an existing exact fold; never generate a partition at Run time."""
        from piriview.ai.training.pipeline import (
            build_single_model_pipeline,
            read_single_model_pipeline,
        )

        current_settings = read_single_model_pipeline(self.pipeline)[2]
        if (settings.configuration != current_settings.configuration or
                settings.representation_mode != current_settings.representation_mode or
                settings.slice_field_ids != current_settings.slice_field_ids):
            # Move new representations to the normal owned cache; retain all legacy
            # source/output artifacts instead of overwriting a sibling configuration.
            settings = replace(settings, preprocessing_source="",
                preprocessing_directory=settings.preprocessing_directory or str(self.work_root() / "preprocessing"))
        prep = replace(
            self.configuration.preparation,
            device=settings.device,
            output_directory=settings.output_directory,
        )
        if prep.fold_plan is not None:
            if settings.fold >= len(prep.fold_plan.folds):
                raise ValueError("Selected fold is outside the stored plan")
            fold = prep.fold_plan.folds[settings.fold]
            prep = replace(
                prep,
                cases=tuple(
                    replace(
                        c,
                        partition="validation"
                        if c.case_id in fold.validation
                        else "train",
                    )
                    for c in prep.cases
                ),
            )
        pipeline = build_single_model_pipeline(self.dataset, prep, settings)
        self._commit(replace(self.configuration, preparation=prep, pipeline=pipeline))

    @property
    def experiments(self):
        return self._experiments

    @property
    def selected_experiment(self):
        return next(
            (
                e
                for e in self._experiments
                if e.experiment_id == self.selected_experiment_id
            ),
            None,
        )

    def commit_configuration(self, configuration):
        if (
            not isinstance(configuration, ExperimentConfiguration)
            or configuration.dataset is not self.dataset
        ):
            raise ValueError("Commit requires the same imported Dataset")
        self._commit(configuration)

    def _commit(self, configuration):
        if self.selected_experiment_id is not None:
            self._experiments = tuple(
                replace(e, configuration=configuration)
                if e.experiment_id == self.selected_experiment_id
                else e
                for e in self._experiments
            )
        self._configuration = configuration

    def restore_experiments(self, dataset, entries, selected_id):
        from .collection import ExperimentEntry

        ids = {e.experiment_id for e in entries}
        if (
            len(ids) != len(entries)
            or any(
                not isinstance(e, ExperimentEntry) or e.configuration.dataset != dataset
                for e in entries
            )
            or selected_id is not None
            and selected_id not in ids
        ):
            raise ValueError("Invalid dataset experiment collection")
        config = next(
            (e.configuration for e in entries if e.experiment_id == selected_id),
            ExperimentConfiguration(dataset),
        )
        self._configuration = config
        self._experiments = tuple(entries)
        self.selected_experiment_id = selected_id
        self._verification = DatasetVerification.NOT_CHECKED

    def select_experiment(self, experiment_id):
        entry = next(
            (e for e in self.experiments if e.experiment_id == experiment_id), None
        )
        if entry is None:
            raise ValueError("Choose an existing experiment")
        self.selected_experiment_id = experiment_id
        self._configuration = entry.configuration

    def begin_experiment(self, name):
        from uuid import uuid4

        from .collection import ExperimentEntry

        if self.dataset is None:
            raise ValueError("Open a Dataset first")
        if len(self.experiments) >= 100:
            raise ValueError("At most 100 experiments per Dataset")
        entry = ExperimentEntry(
            str(uuid4()), name.strip(), ExperimentConfiguration(self.dataset)
        )
        self._experiments = (*self.experiments, entry)
        self.select_experiment(entry.experiment_id)
        return entry

    def experiment_output(self, experiment_id=None):
        identity = experiment_id or self.selected_experiment_id
        if identity is None:
            raise ValueError("Begin or select an experiment")
        return self.work_root() / "experiments" / identity

    def work_root(self):
        return self.dataset.path.with_name(self.dataset.path.name + ".piriview_ai")

    def clone_experiment(self, name):
        from uuid import uuid4

        from .collection import ExperimentEntry

        original = self.selected_experiment
        if original is None:
            raise ValueError("Select an experiment to clone")
        if len(self.experiments) >= 100:
            raise ValueError("At most 100 experiments per Dataset")
        identity = str(uuid4())
        config = original.configuration
        prep = config.preparation
        if prep is not None:
            prep = replace(prep, output_directory=str(self.experiment_output(identity)))
            pipeline = config.pipeline
            if _is_single_model_pipeline(pipeline):
                from piriview.ai.training.pipeline import (
                    build_single_model_pipeline,
                    read_single_model_pipeline,
                )

                settings = read_single_model_pipeline(pipeline)[2]
                source = settings.preprocessing_source or (
                    settings.output_directory
                    if not settings.preprocessing_directory
                    else ""
                )
                settings = replace(
                    settings,
                    output_directory=prep.output_directory,
                    preprocessing_source=(source if settings.representation_mode == "whole_volume" else ""),
                )
                pipeline = build_single_model_pipeline(self.dataset, prep, settings)
            config = replace(config, preparation=prep, pipeline=pipeline)
        entry = ExperimentEntry(identity, name.strip(), config, original.experiment_id)
        from .results import clone_registry_semantics
        clone_registry_semantics(self.experiment_output(original.experiment_id), self.experiment_output(identity))
        self._experiments = (*self.experiments, entry)
        self.select_experiment(identity)
        return entry

    def rename_experiment(self, name):
        if self.selected_experiment is None:
            raise ValueError("Select an experiment")
        renamed = replace(self.selected_experiment, name=name.strip())
        self._experiments = tuple(
            renamed if e.experiment_id == renamed.experiment_id else e
            for e in self.experiments
        )

    def delete_experiment(self):
        """Remove one configuration; clones are independent, provenance is retained."""
        entry = self.selected_experiment
        if entry is None:
            raise ValueError("Select an experiment")
        remaining = tuple(
            e for e in self.experiments if e.experiment_id != entry.experiment_id
        )
        verification = self._verification
        self.restore_experiments(
            self.dataset, remaining, remaining[0].experiment_id if remaining else None
        )
        self._verification = verification
        return entry

    def configure_task(self, task, fold_plan):
        from piriview.ai.contracts.folds import validate_plan
        from piriview.ai.contracts.preparation import (
            ExperimentCaseSelection,
            SegmentationRecipe,
        )
        from piriview.ai.contracts.task import segmentation_mapping

        if self.selected_experiment is None:
            raise ValueError("Begin or select an experiment")
        validate_plan(self.dataset.snapshot, fold_plan)
        ExperimentConfiguration(self.dataset, task=task)
        inputs = task.selected("input")
        targets = task.selected("target")
        if not inputs or not targets:
            raise ValueError("Select at least one Input and Target")
        supported = all(v.kind == "image" for v in inputs) and all(
            v.kind == "segmentation" for v in targets
        )
        if not supported:
            self._commit(
                ExperimentConfiguration(self.dataset, task=task, fold_plan=fold_plan)
            )
            return
        mapping = segmentation_mapping(self.dataset.snapshot, task)
        old = self.configuration.preparation
        output = str(self.experiment_output()) if old is None else old.output_directory
        from piriview.ai.training.pipeline import read_single_model_pipeline

        current_settings = (
            None
            if self.pipeline is None
            else read_single_model_pipeline(self.pipeline)[2]
        )
        index = (
            current_settings.fold
            if current_settings is not None
            and self.configuration.fold_plan == fold_plan
            else 0
        )
        fold = fold_plan.folds[index]
        cases = tuple(
            ExperimentCaseSelection(
                c.case_id,
                mapping[c.case_id][0][1],
                "validation" if c.case_id in fold.validation else "train",
                label_sources=mapping[c.case_id],
            )
            for c in self.dataset.snapshot.cases
        )
        recipe = SegmentationRecipe(
            tuple(v.name for v in inputs),
            tuple(v.name for v in targets),
            "binary" if len(targets) == 1 else "multiclass",
            normalization="training_zscore",
        )
        prep = ExperimentOptions(
            recipe,
            cases,
            fold_plan.seed,
            False,
            output,
            "automatic" if old is None else old.device,
            False,
            fold_plan,
        )
        from piriview.ai.training.pipeline import (
            build_single_model_pipeline,
            read_single_model_pipeline,
            suggested_settings,
        )

        settings = (
            suggested_settings(self.dataset, prep)
            if self.pipeline is None
            else read_single_model_pipeline(self.pipeline)[2]
        )
        settings = replace(
            settings,
            fold=index,
            device=prep.device,
            output_directory=output,
            preprocessing_directory=str(self.work_root() / "preprocessing"),
            preprocessing_source="",
        )
        config = ExperimentConfiguration(
            self.dataset,
            prep,
            build_single_model_pipeline(self.dataset, prep, settings),
            task,
            fold_plan,
        )
        self._commit(config)

    def record_verification(self, dataset, *, succeeded):
        """Ignore a late result for a replaced input; status is never serialized."""
        if type(succeeded) is not bool:
            raise ValueError("Verification outcome must be a boolean")
        if dataset is None or dataset is not self.dataset:
            return False
        self._verification = (
            DatasetVerification.VERIFIED if succeeded else DatasetVerification.FAILED
        )
        return True


def _is_single_model_pipeline(pipeline):
    if pipeline is None:
        return False
    try:
        from piriview.ai.training.pipeline import read_single_model_pipeline

        read_single_model_pipeline(pipeline)
        return True
    except ValueError:
        return False
