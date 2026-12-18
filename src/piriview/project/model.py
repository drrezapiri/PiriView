"""Versioned workspace records; original image bytes stay in source files."""
from dataclasses import dataclass, field
from piriview.vascular.models import VascularAnnotations
import re
from piriview.core.workspace import WorkspacePresentation
from piriview.imaging.models import DicomSeriesDescriptor
from piriview.imaging.file_models import FileSeriesDescriptor
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.relationships import CoordinateLink
from piriview.segmentation.models import LabelMap
from piriview.measurements.models import Annotation
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from piriview.three_d.models import SceneState
from piriview.core.provenance import DEFAULT_PROJECT_PROVENANCE, ProjectProvenance
from piriview.quantification.history import AnalysisArchive
from piriview.project.workspaces import WorkspaceState


@dataclass(frozen=True)
class SourceReference:
    key: str
    path: str
    relative_path: str | None
    size: int
    sha256: str

    def __post_init__(self):
        if (not isinstance(self.key, str) or not self.key or not isinstance(self.path, str) or not self.path
                or self.relative_path is not None and not isinstance(self.relative_path, str)
                or type(self.size) is not int or self.size < 0
                or not isinstance(self.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.sha256)):
            raise ValueError("Invalid project source reference")


@dataclass(frozen=True)
class SeriesRecord:
    descriptor: DicomSeriesDescriptor | FileSeriesDescriptor | FusionSeriesDescriptor
    file_keys: tuple[str, ...] = ()
    fingerprint: str | None = None
    calibration: tuple | None = None


@dataclass(frozen=True)
class ProjectDocument:
    sources: tuple[SourceReference, ...] = ()
    series: tuple[SeriesRecord, ...] = ()
    masks: tuple[LabelMap, ...] = ()
    links: tuple[CoordinateLink, ...] = ()
    navigation: dict = field(default_factory=dict)
    ui_state: WorkspacePresentation = field(default_factory=WorkspacePresentation)
    project_format_version: int = CURRENT_PROJECT_FORMAT_VERSION
    measurements: tuple[Annotation, ...] = ()
    segment_selection: tuple[str, int] | None = None
    three_d_scene: SceneState = field(default_factory=SceneState)
    project_provenance: ProjectProvenance = DEFAULT_PROJECT_PROVENANCE
    analyses: AnalysisArchive = field(default_factory=AnalysisArchive)
    vascular_annotations: VascularAnnotations = field(default_factory=VascularAnnotations)
    workspace_state: WorkspaceState | None = None
