from __future__ import annotations

from pathlib import Path
from dataclasses import replace
from typing import Iterable, Optional

import numpy as np
import pydicom
from pydicom.dataset import Dataset

from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.pet import PetValueUnits, is_pet_modality
from piriview.core.cancellation import check_cancel
from piriview.imaging.models import (
    DicomDiscoveryResult,
    DicomInstanceDescriptor,
    DicomSeriesDescriptor,
    LoadedImageDataset,
    PatientIdentity,
    Orientation6,
    Vector3,
)


class DicomPixelLoadError(RuntimeError):
    """Raised when a discovered DICOM series cannot be decoded into grayscale pixels."""


def _patient_identity(dataset):
    return PatientIdentity(*(str(getattr(dataset, tag, "") or "").strip()
                             for tag in ("PatientID", "PatientName", "StudyDate")))


def _safe_int(value) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _safe_float(value) -> Optional[float]:
    try:
        if value is None:
            return None
        if hasattr(value, "__len__") and not isinstance(value, (str, bytes)):
            value = value[0]
        result = float(value)
    except (TypeError, ValueError, IndexError):
        return None
    if not np.isfinite(result):
        return None
    return result


def _safe_positive_int(value, default: int = 1) -> int:
    parsed = _safe_int(value)
    if parsed is None or parsed < 1:
        return int(default)
    return parsed


def _float_tuple(value, length: int):
    if value is None:
        return None
    try:
        values = tuple(float(item) for item in value)
    except (TypeError, ValueError):
        return None
    if len(values) != length:
        return None
    return values


def _sequence_attribute(dataset: Dataset, sequence_name: str, attribute: str):
    try:
        sequence = getattr(dataset, sequence_name, None)
        if not sequence:
            return None
        return getattr(sequence[0], attribute, None)
    except (AttributeError, IndexError, TypeError):
        return None


def _shared_functional_group_attribute(dataset: Dataset, sequence_name: str, attribute: str):
    try:
        shared = getattr(dataset, "SharedFunctionalGroupsSequence", None)
        if not shared:
            return None
        return _sequence_attribute(shared[0], sequence_name, attribute)
    except (AttributeError, IndexError, TypeError):
        return None


def _per_frame_functional_group_attribute(
    dataset: Dataset,
    sequence_name: str,
    attribute: str,
    frame_index: int = 0,
):
    try:
        frames = getattr(dataset, "PerFrameFunctionalGroupsSequence", None)
        if not frames or frame_index < 0 or frame_index >= len(frames):
            return None
        return _sequence_attribute(frames[frame_index], sequence_name, attribute)
    except (AttributeError, IndexError, TypeError):
        return None


def _extract_orientation(dataset: Dataset) -> Optional[Orientation6]:
    value = getattr(dataset, "ImageOrientationPatient", None)
    if value is None:
        value = _shared_functional_group_attribute(
            dataset,
            "PlaneOrientationSequence",
            "ImageOrientationPatient",
        )
    if value is None:
        value = _per_frame_functional_group_attribute(
            dataset,
            "PlaneOrientationSequence",
            "ImageOrientationPatient",
            0,
        )
    parsed = _float_tuple(value, 6)
    return parsed if parsed is None else tuple(parsed)  # type: ignore[return-value]


def _extract_position(dataset: Dataset) -> Optional[Vector3]:
    value = getattr(dataset, "ImagePositionPatient", None)
    if value is None:
        value = _per_frame_functional_group_attribute(
            dataset,
            "PlanePositionSequence",
            "ImagePositionPatient",
            0,
        )
    if value is None:
        value = _shared_functional_group_attribute(
            dataset,
            "PlanePositionSequence",
            "ImagePositionPatient",
        )
    parsed = _float_tuple(value, 3)
    return parsed if parsed is None else tuple(parsed)  # type: ignore[return-value]


def _frame_geometry(dataset: Dataset, frame_index: int, frame_count: int) -> FrameGeometry:
    """Read enhanced per-frame geometry before shared or classic attributes."""
    def attribute(sequence: str, name: str):
        value = _per_frame_functional_group_attribute(dataset, sequence, name, frame_index)
        if value is None:
            value = _shared_functional_group_attribute(dataset, sequence, name)
        if value is None:
            # A top-level position cannot locate every frame of a multiframe object.
            if name == "ImagePositionPatient" and frame_count > 1:
                return None
            value = getattr(dataset, name, None)
        return value

    return FrameGeometry(
        position=_float_tuple(attribute("PlanePositionSequence", "ImagePositionPatient"), 3),
        orientation=_float_tuple(attribute("PlaneOrientationSequence", "ImageOrientationPatient"), 6),
        pixel_spacing=_float_tuple(attribute("PixelMeasuresSequence", "PixelSpacing"), 2),
        frame_of_reference_uid=str(getattr(dataset, "FrameOfReferenceUID", "") or ""),
    )


def _physical_frame_order(geometries: list[FrameGeometry]) -> list[int]:
    """Order enhanced/classic frames together, keeping pixels and metadata paired."""
    order = list(range(len(geometries)))
    if not geometries or any(g.position is None or g.orientation is None for g in geometries):
        return order
    orientation = np.asarray(geometries[0].orientation, dtype=float)
    if not np.isfinite(orientation).all():
        return order
    normal = np.cross(orientation[:3], orientation[3:])
    if np.linalg.norm(normal) <= 1e-6:
        return order
    for geometry in geometries:
        if (not np.isfinite(geometry.position).all()
                or not np.allclose(geometry.orientation, orientation, rtol=0, atol=1e-4)):
            return order
    return sorted(order, key=lambda i: float(np.dot(geometries[i].position, normal)))


def _cross(first: tuple[float, float, float], second: tuple[float, float, float]) -> Vector3:
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _normal_from_orientation(orientation: Orientation6) -> Vector3:
    row = (orientation[0], orientation[1], orientation[2])
    column = (orientation[3], orientation[4], orientation[5])
    return _cross(row, column)


def _dot(first: Vector3, second: Vector3) -> float:
    return first[0] * second[0] + first[1] * second[1] + first[2] * second[2]


def _ordered_instances(
    instances: Iterable[DicomInstanceDescriptor],
) -> tuple[DicomInstanceDescriptor, ...]:
    items = list(instances)
    if len(items) < 2:
        return tuple(items)

    reference_orientation = next(
        (item.image_orientation_patient for item in items if item.image_orientation_patient is not None),
        None,
    )
    if reference_orientation is not None and all(
        item.image_position_patient is not None for item in items
    ):
        normal = _normal_from_orientation(reference_orientation)
        magnitude_squared = _dot(normal, normal)
        if magnitude_squared > 1e-12:
            return tuple(
                sorted(
                    items,
                    key=lambda item: (
                        _dot(item.image_position_patient, normal),  # type: ignore[arg-type]
                        item.path,
                    ),
                )
            )

    if all(item.instance_number is not None for item in items):
        return tuple(
            sorted(
                items,
                key=lambda item: (int(item.instance_number), item.path),  # type: ignore[arg-type]
            )
        )

    return tuple(sorted(items, key=lambda item: item.path))


def _series_sort_key(series: DicomSeriesDescriptor):
    number_missing = series.series_number is None
    number = series.series_number if series.series_number is not None else 0
    return (
        number_missing,
        number,
        series.modality.casefold(),
        series.description.casefold(),
        series.series_uid,
    )


def discover_dicom_series(
    folder: str | Path,
    *,
    recursive: bool = True,
) -> DicomDiscoveryResult:
    """Discover DICOM series without loading pixel data.

    Files are grouped by StudyInstanceUID + SeriesInstanceUID. Within a classic
    image series, physical ImagePositionPatient along the orientation normal is
    preferred over InstanceNumber. Enhanced/multiframe geometry is also probed
    from Shared/PerFrameFunctionalGroupsSequence, matching the mature donor
    application's geometry handling assumptions.
    """

    root = Path(folder).expanduser().resolve()
    if not root.exists():
        raise FileNotFoundError(str(root))
    if not root.is_dir():
        raise NotADirectoryError(str(root))

    candidates = root.rglob("*") if recursive else root.glob("*")
    paths = sorted(path for path in candidates if path.is_file())

    return discover_dicom_paths(paths, root)


def discover_dicom_paths(paths: Iterable[Path], source_root: str | Path = "", *, cancel=None) -> DicomDiscoveryResult:
    """Discover exactly the selected files; never expand to their neighbours."""
    root = Path(source_root or ".").expanduser().resolve()

    groups: dict[tuple[str, str], dict[str, object]] = {}
    scanned_files = 0
    ignored_files = 0

    for path in paths:
        check_cancel(cancel)
        scanned_files += 1
        try:
            dataset = pydicom.dcmread(
                str(path),
                stop_before_pixels=True,
                force=True,
                defer_size=1024,
            )
        except Exception:
            ignored_files += 1
            continue

        study_uid = str(getattr(dataset, "StudyInstanceUID", "") or "").strip()
        series_uid = str(getattr(dataset, "SeriesInstanceUID", "") or "").strip()
        sop_uid = str(getattr(dataset, "SOPInstanceUID", "") or "").strip()

        if not study_uid or not series_uid or not sop_uid:
            ignored_files += 1
            continue

        key = (study_uid, series_uid)
        group = groups.setdefault(
            key,
            {
                "study_uid": study_uid,
                "series_uid": series_uid,
                "modality": str(getattr(dataset, "Modality", "") or "").strip(),
                "description": str(
                    getattr(dataset, "SeriesDescription", "") or ""
                ).strip(),
                "series_number": _safe_int(getattr(dataset, "SeriesNumber", None)),
                "instances": {},
            },
        )

        if not group["modality"]:
            group["modality"] = str(getattr(dataset, "Modality", "") or "").strip()
        if not group["description"]:
            group["description"] = str(
                getattr(dataset, "SeriesDescription", "") or ""
            ).strip()
        if group["series_number"] is None:
            group["series_number"] = _safe_int(getattr(dataset, "SeriesNumber", None))

        instance = DicomInstanceDescriptor(
            path=str(path),
            sop_instance_uid=sop_uid,
            instance_number=_safe_int(getattr(dataset, "InstanceNumber", None)),
            image_position_patient=_extract_position(dataset),
            image_orientation_patient=_extract_orientation(dataset),
            number_of_frames=_safe_positive_int(
                getattr(dataset, "NumberOfFrames", 1),
                default=1,
            ),
        )

        instance_map = group["instances"]
        assert isinstance(instance_map, dict)
        instance_map.setdefault(sop_uid, instance)

    discovered: list[DicomSeriesDescriptor] = []
    for (study_uid, series_uid), group in groups.items():
        instance_map = group["instances"]
        assert isinstance(instance_map, dict)
        instances = _ordered_instances(instance_map.values())
        discovered.append(
            DicomSeriesDescriptor(
                dataset_id=f"dicom:{series_uid}",
                study_uid=study_uid,
                series_uid=series_uid,
                source_root=str(root),
                modality=str(group["modality"]),
                description=str(group["description"]),
                series_number=group["series_number"],  # type: ignore[arg-type]
                instances=instances,
            )
        )

    discovered.sort(key=_series_sort_key)
    return DicomDiscoveryResult(
        root_path=str(root),
        series=tuple(discovered),
        scanned_files=scanned_files,
        ignored_files=ignored_files,
    )


def merge_dicom_descriptors(first: DicomSeriesDescriptor, second: DicomSeriesDescriptor):
    """Union pending objects only; never resize an already published dataset."""
    if (first.study_uid, first.series_uid) != (second.study_uid, second.series_uid):
        raise ValueError("Only objects from the same study/series can be combined")
    objects = {item.sop_instance_uid: item for item in first.instances}
    objects.update((item.sop_instance_uid, item) for item in second.instances)
    return replace(first, instances=_ordered_instances(objects.values()))


def dicom_import_grid(descriptor: DicomSeriesDescriptor):
    """Header-only grid for import suggestions; final decode still validates pixels."""
    from piriview.imaging.geometry import validate_volume_geometry
    geometries, shape = [], None
    for instance in descriptor.instances:
        header = pydicom.dcmread(instance.path, stop_before_pixels=True, force=True, defer_size=1024)
        size = (int(header.Rows), int(header.Columns))
        if shape is not None and shape != size:
            raise ValueError("DICOM frame dimensions differ")
        shape = size
        geometries.extend(_frame_geometry(header, index, instance.image_count)
                          for index in range(instance.image_count))
    order = _physical_frame_order(geometries)
    geometry = validate_volume_geometry(tuple(geometries[index] for index in order))
    return (len(geometries), *shape), geometry


def _functional_group_rescale(
    dataset: Dataset,
    *,
    frame_index: Optional[int],
) -> tuple[Optional[float], Optional[float]]:
    """Return enhanced-DICOM rescale parameters when present."""

    containers = []
    if frame_index is not None:
        try:
            frames = getattr(dataset, "PerFrameFunctionalGroupsSequence", None)
            if frames and 0 <= frame_index < len(frames):
                containers.append(frames[frame_index])
        except (TypeError, IndexError):
            pass

    try:
        shared = getattr(dataset, "SharedFunctionalGroupsSequence", None)
        if shared:
            containers.append(shared[0])
    except (TypeError, IndexError):
        pass

    for container in containers:
        try:
            sequence = getattr(container, "PixelValueTransformationSequence", None)
            if not sequence:
                continue
            item = sequence[0]
        except (AttributeError, TypeError, IndexError):
            continue

        slope = _safe_float(getattr(item, "RescaleSlope", None))
        intercept = _safe_float(getattr(item, "RescaleIntercept", None))
        if slope is not None or intercept is not None:
            return slope, intercept

    return None, None


def _rescale_parameters(
    dataset: Dataset,
    *,
    frame_index: Optional[int] = None,
) -> tuple[float, float]:
    slope, intercept = _functional_group_rescale(
        dataset,
        frame_index=frame_index,
    )
    if slope is None:
        slope = _safe_float(getattr(dataset, "RescaleSlope", None))
    if intercept is None:
        intercept = _safe_float(getattr(dataset, "RescaleIntercept", None))
    return (
        1.0 if slope is None else float(slope),
        0.0 if intercept is None else float(intercept),
    )


def _window_defaults(dataset: Dataset) -> tuple[Optional[float], Optional[float]]:
    center = _safe_float(getattr(dataset, "WindowCenter", None))
    width = _safe_float(getattr(dataset, "WindowWidth", None))
    if width is not None and width <= 0:
        width = None
    return center, width


def _rescale_type(dataset, frame_index):
    kind = _per_frame_functional_group_attribute(dataset, "PixelValueTransformationSequence", "RescaleType", frame_index)
    if kind is None:
        kind = _shared_functional_group_attribute(dataset, "PixelValueTransformationSequence", "RescaleType")
    return getattr(dataset, "RescaleType", "") if kind is None else kind


def _material_labels(dataset):
    image_type = getattr(dataset, "ImageType", ()) or ()
    if isinstance(image_type, str):
        image_type = image_type.split("\\")
    return {str(v).strip().upper() for v in image_type}.intersection(
        {"IODINE", "WATER", "MAT_SPECIFIC", "MATERIAL DENSITY", "GSI MD"})


def _material_semantics(dataset, frame_index):
    """Use only the delivered image, public Image Type and frame rescale attributes."""
    from piriview.core.quantities import ValueSemantics
    units = {'G/CM3': 'g/cm3', 'MG/CM3': 'mg/cm3', 'MG/ML': 'mg/mL', 'UG/CM3': 'ug/cm3'}
    unit = units.get(str(_rescale_type(dataset, frame_index) or '').strip().upper())
    if not unit and not _material_labels(dataset):
        return None
    # Missing transforms must not acquire units from the decoder's 1/0 fallback.
    slope, intercept = _functional_group_rescale(dataset, frame_index=frame_index)
    slope = _safe_float(getattr(dataset, "RescaleSlope", None)) if slope is None else slope
    intercept = _safe_float(getattr(dataset, "RescaleIntercept", None)) if intercept is None else intercept
    if not unit or slope is None or slope <= 0 or intercept is None:
        return ValueSemantics(evidence=('Material image with unspecified or conflicting units',))
    return ValueSemantics('mass_density', unit, unit,
                          ('Applied DICOM RescaleSlope/Intercept and explicit RescaleType',))


def _pet_frame_units(dataset: Dataset, frame_index: int) -> PetValueUnits:
    """Read units of the applied rescale, never units from an unapplied RWVM.

    Classic PET uses Units. Enhanced rescale can state its output in RescaleType.
    Conflicting declarations remain explicit rather than borrowing the first frame.
    """
    declared = str(getattr(dataset, "Units", "") or "").strip().upper()
    transformed = _per_frame_functional_group_attribute(
        dataset, "PixelValueTransformationSequence", "RescaleType", frame_index,
    )
    if transformed is None:
        transformed = _shared_functional_group_attribute(dataset, "PixelValueTransformationSequence", "RescaleType")
    if transformed is None:
        transformed = getattr(dataset, "RescaleType", "")
    transformed = str(transformed or "").strip().upper()
    if transformed == "US":
        transformed = ""  # explicitly unspecified
    if declared and transformed and declared != transformed:
        return PetValueUnits(consistent=False)
    suv_type = str(getattr(dataset, "SUVType", "") or "").strip().upper()
    return PetValueUnits(declared or transformed, suv_type)


def _transfer_syntax_text(dataset: Dataset) -> str:
    try:
        return str(dataset.file_meta.TransferSyntaxUID)
    except Exception:
        return "unknown"


def _decode_grayscale_frames(
    dataset: Dataset,
    *,
    source_path: str,
) -> list[np.ndarray]:
    samples_per_pixel = _safe_positive_int(
        getattr(dataset, "SamplesPerPixel", 1),
        default=1,
    )
    if samples_per_pixel != 1:
        raise DicomPixelLoadError(
            f"Only grayscale DICOM images are supported in this checkpoint: {source_path}"
        )

    try:
        raw = np.asarray(dataset.pixel_array)
    except Exception as error:
        raise DicomPixelLoadError(
            "Could not decode DICOM pixel data "
            f"({source_path}; transfer syntax {_transfer_syntax_text(dataset)}): {error}"
        ) from error

    if raw.ndim == 2:
        raw_frames = [raw]
    elif raw.ndim == 3:
        raw_frames = [raw[index] for index in range(raw.shape[0])]
    else:
        raise DicomPixelLoadError(
            f"Unsupported DICOM pixel array shape {tuple(raw.shape)}: {source_path}"
        )

    frames: list[np.ndarray] = []
    for frame_index, frame in enumerate(raw_frames):
        slope, intercept = _rescale_parameters(
            dataset,
            # Enhanced objects can contain one frame; its functional group still
            # takes precedence over top-level rescale metadata.
            frame_index=frame_index,
        )
        values = np.asarray(frame, dtype=np.float32)
        if slope != 1.0:
            values = values * np.float32(slope)
        if intercept != 0.0:
            values = values + np.float32(intercept)
        frames.append(np.ascontiguousarray(values, dtype=np.float32))
    return frames


def load_dicom_preview(series: DicomSeriesDescriptor) -> LoadedImageDataset:
    """Decode one representative frame, without loading or caching the volume."""
    from pydicom.pixels import pixel_array

    remaining = series.image_count // 2
    for instance in series.instances:
        if remaining < instance.image_count:
            break
        remaining -= instance.image_count
    else:
        raise DicomPixelLoadError("Series contains no preview frame")
    header = pydicom.dcmread(instance.path, stop_before_pixels=True, force=True, defer_size=1024)
    if int(getattr(header, "SamplesPerPixel", 1)) != 1:
        raise DicomPixelLoadError("Only grayscale DICOM previews are supported")
    raw = pixel_array(instance.path, index=remaining)
    if raw.ndim != 2:
        raise DicomPixelLoadError("Preview frame must be a scalar image")
    slope, intercept = _rescale_parameters(header, frame_index=remaining)
    pixels = np.asarray(raw, dtype=np.float32) * np.float32(slope) + np.float32(intercept)
    center, width = _window_defaults(header)
    return LoadedImageDataset(series.dataset_id, series.modality, series.description,
        pixels[None, ...], center, width, str(getattr(header, "PhotometricInterpretation", "MONOCHROME2")),
        (_frame_geometry(header, remaining, instance.image_count),), _pet_frame_units(header, remaining),
        identity=_patient_identity(header),
        source_value_semantics=_material_semantics(header, remaining))


def load_dicom_series(series: DicomSeriesDescriptor, *, cancel=None) -> LoadedImageDataset:
    """Load one discovered DICOM series into a grayscale modality-value volume."""

    check_cancel(cancel)
    if not series.instances:
        raise DicomPixelLoadError("The selected DICOM series contains no instances")

    frames: list[np.ndarray] = []
    geometries: list[FrameGeometry] = []
    pet_units: list[PetValueUnits] = []
    calibrations = []
    source_semantics = []
    materials = set()
    has_hu_type = False
    non_hu_type = None
    first_dataset: Optional[Dataset] = None
    expected_shape: Optional[tuple[int, int]] = None

    for instance in series.instances:
        check_cancel(cancel)
        try:
            dataset = pydicom.dcmread(str(instance.path), force=True, defer_size=1024)
        except Exception as error:
            raise DicomPixelLoadError(
                f"Could not read DICOM file {instance.path}: {error}"
            ) from error

        if first_dataset is None:
            first_dataset = dataset

        materials.update(_material_labels(dataset) & {"IODINE", "WATER"})
        if len(materials) > 1:
            raise DicomPixelLoadError("DICOM series mixes different materials. Export separate series.")
        decoded = _decode_grayscale_frames(
            dataset,
            source_path=str(instance.path),
        )
        for frame_index, frame in enumerate(decoded):
            shape = (int(frame.shape[0]), int(frame.shape[1]))
            if expected_shape is None:
                expected_shape = shape
            elif shape != expected_shape:
                raise DicomPixelLoadError(
                    "DICOM series contains inconsistent pixel dimensions: "
                    f"expected {expected_shape}, found {shape} in {instance.path}"
                )
            frames.append(frame)
            geometries.append(_frame_geometry(dataset, frame_index, len(decoded)))
            semantics = _material_semantics(dataset, frame_index)
            source_semantics.append(semantics)
            if is_pet_modality(series.modality):
                pet_units.append(_pet_frame_units(dataset, frame_index))
                from .calibration import dicom_pet_calibration
                calibrations.append(dicom_pet_calibration(dataset, pet_units[-1]))
            elif str(series.modality).upper() == "CT":
                from .calibration import QuantitativeCalibration
                kind = str(_rescale_type(dataset, frame_index) or "").strip().upper()
                if kind == "HU":
                    has_hu_type = True
                elif kind and non_hu_type is None:
                    non_hu_type = kind
                slope, intercept = _functional_group_rescale(dataset, frame_index=frame_index)
                slope = _safe_float(getattr(dataset, "RescaleSlope", None)) if slope is None else slope
                intercept = _safe_float(getattr(dataset, "RescaleIntercept", None)) if intercept is None else intercept
                calibrations.append(QuantitativeCalibration("ct_hu", "DICOM applied rescale explicitly declares HU", "DICOM metadata")
                    if semantics is None and kind == "HU" and slope is not None and slope > 0 and intercept is not None else None)

    if not frames or first_dataset is None:
        raise DicomPixelLoadError("No decodable DICOM image frames were found")

    center, width = _window_defaults(first_dataset)
    photometric = str(
        getattr(first_dataset, "PhotometricInterpretation", "MONOCHROME2")
        or "MONOCHROME2"
    ).strip()

    order = _physical_frame_order(geometries)
    if any(s is not None for s in source_semantics) and any(s != source_semantics[0] for s in source_semantics):
        raise DicomPixelLoadError('DICOM material units differ between frames; export consistent separate series')
    calibration = calibrations[0] if calibrations and all(c == calibrations[0] for c in calibrations) else None
    # Keep original contraindications even if the resident unit is unknown or
    # the user subsequently supplies a calibration. Review cannot turn MD into CT.
    modality = str(series.modality).strip().upper()
    hu_conflict = None
    if modality != 'CT':
        hu_conflict = f"DICOM modality {modality!r} is incompatible with a CT channel"
    elif any(s is not None for s in source_semantics):
        hu_conflict = "DICOM material data cannot establish CT attenuation"
    elif non_hu_type is not None:
        hu_conflict = f"DICOM RescaleType declares {non_hu_type!r} for this series"
    elif has_hu_type and calibration is None:
        hu_conflict = "the series does not have consistent applied HU calibration across frames"

    return LoadedImageDataset(
        dataset_id=series.dataset_id,
        modality=series.modality,
        description=series.description,
        volume=np.stack([frames[index] for index in order], axis=0).astype(np.float32, copy=False),
        frame_geometries=tuple(geometries[index] for index in order),
        window_center=center,
        window_width=width,
        photometric_interpretation=photometric,
        pet_units=(pet_units[0] if pet_units and all(unit == pet_units[0] for unit in pet_units)
                   else PetValueUnits(consistent=not pet_units)),
        identity=_patient_identity(first_dataset),
        quantitative_calibration=calibration,
        dicom_hu_conflict=hu_conflict,
        source_value_semantics=source_semantics[0] if source_semantics else None,
    )
