from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
from piriview.core.snapshots import immutable_array
from piriview.core.quantities import ValueSemantics

from piriview.core.models import DatasetDescriptor
from piriview.imaging.geometry import FrameGeometry, VolumeGeometry, validate_volume_geometry
from piriview.imaging.pet import PetValueUnits


Vector3 = tuple[float, float, float]
Orientation6 = tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class PatientIdentity:
    patient_id: str = ""
    patient_name: str = ""
    study_date: str = ""


@dataclass(frozen=True)
class DicomInstanceDescriptor:
    """Metadata needed to identify and order one DICOM object without pixel data."""

    path: str
    sop_instance_uid: str
    instance_number: Optional[int] = None
    image_position_patient: Optional[Vector3] = None
    image_orientation_patient: Optional[Orientation6] = None
    number_of_frames: int = 1

    @property
    def image_count(self) -> int:
        return max(1, int(self.number_of_frames or 1))


@dataclass(frozen=True)
class DicomSeriesDescriptor:
    """One discovered DICOM series and its physically ordered source objects."""

    dataset_id: str
    study_uid: str
    series_uid: str
    source_root: str
    modality: str = ""
    description: str = ""
    series_number: Optional[int] = None
    instances: tuple[DicomInstanceDescriptor, ...] = ()

    @property
    def file_count(self) -> int:
        return len(self.instances)

    @property
    def image_count(self) -> int:
        return sum(instance.image_count for instance in self.instances)

    def to_dataset_descriptor(self) -> DatasetDescriptor:
        return DatasetDescriptor(
            dataset_id=self.dataset_id,
            source_type="dicom",
            source_path=self.source_root,
            series_uid=self.series_uid,
            study_uid=self.study_uid,
            modality=self.modality,
            description=self.description,
        )


@dataclass(frozen=True)
class DicomDiscoveryResult:
    """Summary returned by a DICOM folder discovery pass."""

    root_path: str
    series: tuple[DicomSeriesDescriptor, ...]
    scanned_files: int
    ignored_files: int
    notices: tuple[str, ...] = ()

    @property
    def series_count(self) -> int:
        return len(self.series)

    @property
    def image_count(self) -> int:
        return sum(item.image_count for item in self.series)

    @classmethod
    def empty(cls, root_path: str | Path) -> "DicomDiscoveryResult":
        return cls(
            root_path=str(Path(root_path).expanduser().resolve()),
            series=(),
            scanned_files=0,
            ignored_files=0,
        )


@dataclass
class LoadedImageDataset:
    """Pixel volume owned by the imaging subsystem.

    The volume axis order is always (slice, row, column). Pixel values are kept
    as modality values after DICOM rescale transforms, so CT data remain in
    Hounsfield units when the source metadata supplies the standard rescale.
    """

    dataset_id: str
    modality: str
    description: str
    volume: np.ndarray
    window_center: Optional[float] = None
    window_width: Optional[float] = None
    photometric_interpretation: str = "MONOCHROME2"
    frame_geometries: tuple[FrameGeometry, ...] = ()
    pet_units: PetValueUnits = field(default_factory=PetValueUnits)
    identity: PatientIdentity = field(default_factory=PatientIdentity)
    value_semantics: ValueSemantics = field(default_factory=ValueSemantics)
    quantitative_calibration: object = None
    masked_metadata: dict | None = None
    source_value_semantics: ValueSemantics | None = None
    dicom_hu_conflict: str | None = None
    nifti_geometry_warning: str = ""
    mpr_geometry: VolumeGeometry | None = field(default=None, init=False)
    mpr_unavailable_reason: str = field(default="", init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.value_semantics, ValueSemantics):
            raise ValueError("Invalid original-value semantics")
        if self.source_value_semantics is not None:
            if not isinstance(self.source_value_semantics, ValueSemantics):
                raise ValueError("Invalid source-value semantics")
            self.value_semantics = self.source_value_semantics
        from .calibration import QuantitativeCalibration
        if self.quantitative_calibration is not None:
            if type(self.quantitative_calibration) is not QuantitativeCalibration:
                raise ValueError("Invalid quantitative calibration")
            self.value_semantics = self.quantitative_calibration.semantics
        array = np.asarray(self.volume)
        if array.ndim != 3:
            raise ValueError("LoadedImageDataset volume must have shape (slice, row, column)")
        if array.shape[0] < 1 or array.shape[1] < 1 or array.shape[2] < 1:
            raise ValueError("LoadedImageDataset volume dimensions must be non-zero")
        self.volume = immutable_array(array)
        if self.frame_geometries and len(self.frame_geometries) != self.slice_count:
            raise ValueError("Frame geometry count must match the pixel volume")
        try:
            self.mpr_geometry = validate_volume_geometry(self.frame_geometries)
        except ValueError as error:
            self.mpr_unavailable_reason = str(error)

    @property
    def slice_count(self) -> int:
        return int(self.volume.shape[0])

    @property
    def rows(self) -> int:
        return int(self.volume.shape[1])

    @property
    def columns(self) -> int:
        return int(self.volume.shape[2])

    @property
    def invert_grayscale(self) -> bool:
        return str(self.photometric_interpretation or "").upper() == "MONOCHROME1"

    def slice(self, slice_index: int) -> np.ndarray:
        index = int(slice_index)
        if index < 0 or index >= self.slice_count:
            raise IndexError(index)
        return self.volume[index]

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.volume.shape

    def plane_pixels(self, orientation: str, index: int) -> np.ndarray:
        if orientation == "axial":
            return self.slice(index)
        if orientation == "coronal":
            return self.volume[::-1, index, :]
        return self.volume[::-1, :, index]
