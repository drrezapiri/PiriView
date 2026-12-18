"""Canonical three-stage single-model pipeline used by TRAIN-02A."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from piriview.ai.contracts import (
    DatasetInputConfiguration,
    PipelineArtifactType,
    PipelineConnectionSpec,
    PipelinePortSpec,
    PipelineSpec,
    PipelineStageSpec,
    TrainingStageConfiguration,
)
from piriview.ai.contracts.common import thaw_json
from piriview.ai.engine import LOCAL_NNUNET_ENGINE_ID
from .augmentation import AugmentationConfiguration

BACKEND_ID = "nnunet.v2"
DATASET_STAGE_ID = "dataset.input"
PREPROCESSING_STAGE_ID = "preprocessing.nnunet"
TRAINING_STAGE_ID = "training.single"
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,127}")
_DATASET_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,49}")


def _port(port_id, name, kind, schema):
    return PipelinePortSpec(port_id, name, PipelineArtifactType(kind, schema))


@dataclass(frozen=True)
class NNUNetTrainingSettings:
    """Validated nnU-Net-specific parameters carried by a generic TRAIN stage."""

    dataset_number: int
    dataset_name: str
    configuration: str = "3d_fullres"
    trainer: str = "nnUNetTrainer"
    plans_identifier: str = "nnUNetPlans"
    fold: int = 0
    device: str = "automatic"
    output_directory: str = ""
    batch_size: int | None = None
    preprocessing_directory: str = ""
    preprocessing_revision: int = 0
    preprocessing_source: str = ""
    epochs: int | None = None
    model_id: str | None = None
    augmentation: AugmentationConfiguration | None = None
    representation_mode: str = "whole_volume"
    slice_field_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if self.representation_mode not in {"whole_volume", "selected_slices"}:
            raise ValueError("Unsupported 2D data representation")
        if (self.representation_mode == "selected_slices" and
                (self.configuration != "2d" or not self.slice_field_ids)):
            raise ValueError("Selected slices require nnU-Net 2D and at least one Text field")
        if (not isinstance(self.slice_field_ids, tuple) or
                (self.representation_mode == "whole_volume" and bool(self.slice_field_ids)) or
                len(self.slice_field_ids) > 32 or
                len(set(self.slice_field_ids)) != len(self.slice_field_ids) or
                any(not isinstance(v, str) or not v.startswith("field:") for v in self.slice_field_ids)):
            raise ValueError("Choose distinct Text case fields for selected slices")
        if self.augmentation is not None and not isinstance(self.augmentation, AugmentationConfiguration):
            raise ValueError("Choose a validated augmentation configuration")
        if type(self.dataset_number) is not int or not 1 <= self.dataset_number <= 999:
            raise ValueError("nnU-Net dataset number must be between 1 and 999")
        if not isinstance(self.dataset_name, str) or not _DATASET_NAME.fullmatch(
            self.dataset_name
        ):
            raise ValueError(
                "nnU-Net dataset name must start with a letter and contain only letters, digits or underscores"
            )
        if self.epochs is not None and (
            type(self.epochs) is not int or not 1 <= self.epochs <= 100000
        ):
            raise ValueError(
                "Epochs must be Model default or an integer from 1 to 100000"
            )
        if not isinstance(self.configuration, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_]{0,127}", self.configuration):
            raise ValueError("Choose a safe nnU-Net configuration identifier")
        if self.model_id is not None and self.model_id != "nnunet_" + self.configuration:
            raise ValueError("Unknown Local nnU-Net training model")
        for value, label in (
            (self.trainer, "trainer"),
            (self.plans_identifier, "plans identifier"),
        ):
            if not isinstance(value, str) or not _TOKEN.fullmatch(value):
                raise ValueError(f"Choose a safe nnU-Net {label} name")
        if self.plans_identifier != "nnUNetPlans":
            raise ValueError("Local nnU-Net supports the standard nnUNetPlans identifier")
        if type(self.fold) is not int or not 0 <= self.fold <= 19:
            raise ValueError("Choose one nnU-Net fold from 0 to 19")
        if (
            type(self.preprocessing_revision) is not int
            or not 0 <= self.preprocessing_revision <= 1000000
        ):
            raise ValueError("Invalid preprocessing revision")
        if self.preprocessing_directory and (
            not isinstance(self.preprocessing_directory, str)
            or not Path(self.preprocessing_directory).is_absolute()
        ):
            raise ValueError("Choose an absolute preprocessing cache directory")
        from piriview.ai.contracts.preparation import validate_device_preference

        validate_device_preference(self.device)
        if self.batch_size is not None and (
            type(self.batch_size) is not int or not 1 <= self.batch_size <= 128
        ):
            raise ValueError("Batch size must be Automatic or an integer from 1 to 128")
        path = Path(self.output_directory).expanduser()
        if not self.output_directory.strip() or not path.is_absolute():
            raise ValueError("Choose an absolute TRAIN output directory")

    def to_stage_configuration(self):
        parameters = {
            "dataset_number": self.dataset_number,
            "dataset_name": self.dataset_name,
            "configuration": self.configuration,
            "trainer": self.trainer,
            "plans_identifier": self.plans_identifier,
            "fold": self.fold,
            "device": self.device,
            "output_directory": self.output_directory,
        }
        if self.augmentation is not None:
            parameters["augmentation"] = self.augmentation.to_dict()
        if self.representation_mode != "whole_volume":
            parameters["representation_mode"] = self.representation_mode
            parameters["slice_field_ids"] = list(self.slice_field_ids)
        if self.epochs is not None:
            parameters["epochs"] = self.epochs
        if self.model_id is not None:
            parameters["model_id"] = self.model_id
        if self.batch_size is not None:
            parameters["batch_size"] = self.batch_size
        if self.preprocessing_directory:
            if not Path(self.preprocessing_directory).is_absolute():
                raise ValueError("Preprocessing cache directory must be absolute")
            parameters["preprocessing_directory"] = self.preprocessing_directory
        if self.preprocessing_revision:
            parameters["preprocessing_revision"] = self.preprocessing_revision
        if self.preprocessing_source:
            if not Path(self.preprocessing_source).is_absolute():
                raise ValueError("Preprocessing source must be absolute")
            parameters["preprocessing_source"] = self.preprocessing_source
        return TrainingStageConfiguration(
            BACKEND_ID, parameters, LOCAL_NNUNET_ENGINE_ID
        )

    @classmethod
    def from_stage_configuration(cls, value):
        if (
            type(value) is not TrainingStageConfiguration
            or value.backend_id != BACKEND_ID
        ):
            raise ValueError("The single-model pipeline requires the nnunet.v2 backend")
        parameters = thaw_json(value.parameters)
        expected = {
            "dataset_number",
            "dataset_name",
            "configuration",
            "trainer",
            "plans_identifier",
            "fold",
            "device",
            "output_directory",
        }
        if (
            set(parameters)
            - {
                "batch_size",
                "augmentation",
                "epochs",
                "model_id",
                "preprocessing_directory",
                "preprocessing_revision",
                "preprocessing_source",
                "representation_mode",
                "slice_field_ids",
            }
            != expected
        ):
            raise ValueError("Unsupported or incomplete nnU-Net training parameters")
        if "augmentation" in parameters:
            parameters["augmentation"] = AugmentationConfiguration.from_dict(parameters["augmentation"])
        if "slice_field_ids" in parameters:
            if not isinstance(parameters["slice_field_ids"], list):
                raise ValueError("Invalid selected slice field IDs")
            parameters["slice_field_ids"] = tuple(parameters["slice_field_ids"])
        return cls(**parameters)


def _dataset_configuration(dataset, preparation):
    snapshot = dataset.snapshot
    return DatasetInputConfiguration(
        snapshot.dataset_id,
        snapshot.revision,
        snapshot.content_sha256,
        dataset.manifest_sha256,
        preparation.cases,
        preparation.seed,
        preparation.patient_groups_reviewed,
        preparation.undeclared_references_reviewed,
        preparation.fold_plan,
    )


def build_single_model_pipeline(dataset, preparation, settings):
    """Build the only executable TRAIN-02A shape from immutable domain values."""
    if dataset is None or preparation is None:
        raise ValueError("Dataset and reviewed preparation are required")
    if not isinstance(settings, NNUNetTrainingSettings):
        raise TypeError("Choose validated nnU-Net training settings")
    dataset_out = _port(
        "dataset", "Published Dataset", "dataset.published", "piriview.dataset.v2"
    )
    prep_in = _port(
        "dataset", "Published Dataset", "dataset.published", "piriview.dataset.v2"
    )
    prepared_out = _port(
        "prepared", "nnU-Net representation", "dataset.preprocessed", "nnunet.v2"
    )
    training_in = _port(
        "prepared", "nnU-Net representation", "dataset.preprocessed", "nnunet.v2"
    )
    model_out = _port("model", "Candidate model", "model.candidate", "nnunet.v2")
    stages = (
        PipelineStageSpec(
            DATASET_STAGE_ID,
            "dataset",
            "Experiment Dataset",
            _dataset_configuration(dataset, preparation),
            outputs=(dataset_out,),
        ),
        PipelineStageSpec(
            PREPROCESSING_STAGE_ID,
            "preprocessing",
            "nnU-Net preprocessing",
            preparation.recipe,
            inputs=(prep_in,),
            outputs=(prepared_out,),
        ),
        PipelineStageSpec(
            TRAINING_STAGE_ID,
            "training",
            "Single-model training",
            settings.to_stage_configuration(),
            inputs=(training_in,),
            outputs=(model_out,),
        ),
    )
    connections = (
        PipelineConnectionSpec(
            DATASET_STAGE_ID, "dataset", PREPROCESSING_STAGE_ID, "dataset"
        ),
        PipelineConnectionSpec(
            PREPROCESSING_STAGE_ID, "prepared", TRAINING_STAGE_ID, "prepared"
        ),
    )
    pipeline = PipelineSpec(
        "single-model", "Single-model nnU-Net training", stages, connections
    )
    report = pipeline.validate()
    if report.errors or report.warnings:
        raise ValueError("Canonical single-model pipeline is structurally incomplete")
    return pipeline


def read_single_model_pipeline(pipeline):
    """Validate the executable shape and return its three typed configurations."""
    if type(pipeline) is not PipelineSpec:
        raise ValueError("Configure a typed TRAIN pipeline before execution")
    report = pipeline.validate()
    if report.errors or report.warnings:
        messages = "; ".join(
            issue.message for issue in (*report.errors, *report.warnings)
        )
        raise ValueError("TRAIN structural validation failed: " + messages)
    if tuple(stage.stage_id for stage in pipeline.stages) != (
        DATASET_STAGE_ID,
        PREPROCESSING_STAGE_ID,
        TRAINING_STAGE_ID,
    ):
        raise ValueError(
            "Local nnU-Net executes exactly one Dataset → Preprocessing → Training pipeline"
        )
    expected_connections = {
        (DATASET_STAGE_ID, "dataset", PREPROCESSING_STAGE_ID, "dataset"),
        (PREPROCESSING_STAGE_ID, "prepared", TRAINING_STAGE_ID, "prepared"),
    }
    actual = {
        (c.source_stage_id, c.source_port_id, c.target_stage_id, c.target_port_id)
        for c in pipeline.connections
    }
    if actual != expected_connections:
        raise ValueError(
            "Local nnU-Net pipeline connections do not match the executable single-model shape"
        )
    dataset = pipeline.get_stage(DATASET_STAGE_ID).configuration
    recipe = pipeline.get_stage(PREPROCESSING_STAGE_ID).configuration
    settings = NNUNetTrainingSettings.from_stage_configuration(
        pipeline.get_stage(TRAINING_STAGE_ID).configuration
    )
    if type(dataset) is not DatasetInputConfiguration:
        raise ValueError("Dataset stage has no immutable input binding")
    from piriview.ai.contracts.preparation import SegmentationRecipe

    if type(recipe) is not SegmentationRecipe:
        raise ValueError("Preprocessing stage has no segmentation recipe")
    return dataset, recipe, settings


def update_single_model_pipeline(
    pipeline, *, dataset=None, preparation=None, settings=None
):
    """Rebuild atomically; no stage/UI/runtime copy is independently patched."""
    _, _, current_settings = read_single_model_pipeline(pipeline)
    if dataset is None or preparation is None:
        raise ValueError("Dataset and preparation are required to update this pipeline")
    settings = settings or current_settings
    return build_single_model_pipeline(dataset, preparation, settings)


def suggested_settings(dataset, preparation):
    raw = re.sub(r"[^A-Za-z0-9_]+", "_", dataset.snapshot.dataset_id).strip("_")
    name = (raw or "PiriViewDataset")[:50]
    if not name[0].isalpha():
        name = ("PiriView_" + name)[:50]
    number = 500 + int(dataset.snapshot.content_sha256[:8], 16) % 400
    return NNUNetTrainingSettings(
        number,
        name,
        configuration="3d_fullres",
        device=preparation.device,
        output_directory=preparation.output_directory,
        augmentation=AugmentationConfiguration(),
    )
