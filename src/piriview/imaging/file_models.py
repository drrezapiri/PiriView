"""Typed file sources and non-quantitative grid/canvas references."""
from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from piriview.core.models import DatasetDescriptor
from piriview.imaging.geometry import FrameGeometry, VolumeGeometry
from piriview.imaging.pet import PetValueUnits


class ImageKind(str, Enum):
    SCALAR = "Scalar image"
    COLOR = "Color image"
    SEGMENTATION = "Segmentation only"


@dataclass(frozen=True)
class FileSeriesDescriptor:
    dataset_id: str
    source_path: str
    source_format: str
    description: str
    image_count: int
    kind: ImageKind = ImageKind.SCALAR
    component: tuple[int, ...] = ()
    notes: tuple[str, ...] = ()
    modality: str = "IMAGE"
    series_number: int | None = None
    series_uid: str = ""
    study_uid: str = ""
    ct_modality_reviewed: bool = False
    export_metadata_digest: str = ""

    def __post_init__(self):
        if (not isinstance(self.export_metadata_digest, str) or self.export_metadata_digest
                and (self.source_format != "nifti" or len(self.export_metadata_digest) != 64
                     or any(c not in "0123456789abcdef" for c in self.export_metadata_digest))):
            raise ValueError("Invalid NIfTI export metadata identity")
        if type(self.ct_modality_reviewed) is not bool or (self.ct_modality_reviewed and
                (self.modality != "CT" or self.source_format != "nifti" or self.kind != ImageKind.SCALAR)):
            raise ValueError("Reviewed CT identity requires a scalar NIfTI source")

    @property
    def file_count(self):
        return 1

    def to_dataset_descriptor(self):
        return DatasetDescriptor(self.dataset_id, self.source_format, self.source_path,
                                 modality=self.modality, description=self.description)


@dataclass
class GridReference:
    """A segmentation canvas or color image. Deliberately has no scalar volume.

    Masks remain owned by segmentation. A canvas allocates only the requested
    neutral 2D plane, so opening a mask never creates a false intensity dataset.
    """
    dataset_id: str
    description: str
    shape: tuple[int, int, int]
    frame_geometries: tuple[FrameGeometry, ...] = ()
    mpr_geometry: VolumeGeometry | None = None
    kind: ImageKind = ImageKind.SEGMENTATION
    color_frames: np.ndarray | None = None
    modality: str = "SEG"
    mpr_unavailable_reason: str = "No physical volume geometry"
    window_center: float = 32
    window_width: float = 64
    invert_grayscale: bool = False
    pet_units: PetValueUnits = field(default_factory=PetValueUnits)

    def __post_init__(self):
        if self.mpr_geometry is not None:
            self.mpr_unavailable_reason = ""

    @property
    def slice_count(self):
        return self.shape[0]

    @property
    def rows(self):
        return self.shape[1]

    @property
    def columns(self):
        return self.shape[2]

    def plane_pixels(self, orientation: str, index: int) -> np.ndarray:
        axis = ("axial", "coronal", "sagittal").index(orientation)
        if not 0 <= index < self.shape[axis]:
            raise IndexError(index)
        shape = tuple(size for i, size in enumerate(self.shape) if i != axis)
        return np.full(shape, 32, dtype=np.uint8)
