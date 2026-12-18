"""PiriView AI schema-2.0 contracts.

Importing this package loads no Qt, VTK, PyTorch, MONAI or nnU-Net modules.
"""

from .codec import decode_record, encode_record
from .common import (
    ContractError, MigrationRequiredError, UnsupportedRecordError,
    ValidationIssue, canonical_json, record_digest, strict_json_loads,
)
from .dataset import (
    CaseRecord, ContentReference, DatasetSnapshot, SplitAssignment,
    TargetCompleteness, TargetRecord, TargetRole,
)
from .experiment import (
    EvaluationCase, EvaluationCaseStatus, EvaluationRecord, Initialization,
    InitializationMode, TrainingExperiment,
)
from .package import (
    AdapterSpec, ArtifactSpec, CapabilityDeclaration, CapabilityStatus,
    ModelComponent, ModelPackage, PackageDraft, PortKind, PortSpec,
)
from .ports import RecordRepository, RuntimeAdapter
from .run import (
    InputBinding, OutputDescriptor, RunRequest, RunResult, RunStatus,
    RuntimeDescriptor, SessionBinding, WorkflowReference,
)
from .workflow import ParameterSpec, WorkflowRevision, validate_workflow
from .stage import PipelineStageSpec
from .stage_configuration import DatasetInputConfiguration, TrainingStageConfiguration
from .pipeline_io import (
    PipelineArtifactType, PipelinePortSpec, validate_pipeline_port_compatibility,
)
from .pipeline import PipelineConnectionSpec, PipelineSpec
from .pipeline_validation import PipelineValidationResult, validate_pipeline

__all__ = [
    "AdapterSpec", "ArtifactSpec", "CapabilityDeclaration", "CapabilityStatus",
    "CaseRecord", "ContentReference", "ContractError", "DatasetSnapshot",
    "EvaluationCase", "EvaluationCaseStatus", "EvaluationRecord", "Initialization",
    "InitializationMode", "InputBinding", "MigrationRequiredError", "ModelComponent",
    "ModelPackage", "OutputDescriptor", "PackageDraft", "ParameterSpec",
    "PipelineArtifactType", "PipelineConnectionSpec", "PipelinePortSpec", "PipelineSpec",
    "PipelineStageSpec", "PipelineValidationResult", "DatasetInputConfiguration",
    "TrainingStageConfiguration", "PortKind", "PortSpec",
    "RecordRepository", "RunRequest", "RunResult", "RunStatus", "RuntimeAdapter",
    "RuntimeDescriptor", "SessionBinding", "SplitAssignment", "TargetCompleteness",
    "TargetRecord", "TargetRole", "TrainingExperiment", "UnsupportedRecordError",
    "ValidationIssue", "WorkflowReference", "WorkflowRevision", "canonical_json",
    "decode_record", "encode_record", "record_digest", "strict_json_loads",
    "validate_pipeline", "validate_pipeline_port_compatibility", "validate_workflow",
]
