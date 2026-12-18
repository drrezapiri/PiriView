"""Allowlisted metadata and cached geometry diagnostics; never decode pixels."""

from collections import Counter
from dataclasses import dataclass

import numpy as np
import pydicom

from piriview.imaging.geometry import frame_basis
from piriview.imaging.models import DicomSeriesDescriptor, LoadedImageDataset


# Deliberately omit identity tags, dates, source paths and arbitrary sequences.
# Descriptions and UIDs remain source metadata; this is not anonymization.
HEADER_FIELDS = (
    "SOPClassUID", "Modality", "ImageType", "Manufacturer", "ManufacturerModelName",
    "PatientPosition", "AnatomicalOrientationType", "FrameOfReferenceUID",
    "Rows", "Columns", "NumberOfFrames", "ImagePositionPatient",
    "ImageOrientationPatient", "PixelSpacing", "SliceThickness", "SpacingBetweenSlices",
    "PhotometricInterpretation", "RescaleSlope", "RescaleIntercept", "RescaleType",
    "Units", "SUVType",
)


def diagnostic_value(value: object) -> str:
    """Bound source text and keep one field on one line."""
    if value is None or isinstance(value, str) and not value.strip():
        return "(missing)"
    if isinstance(value, (float, np.floating)):
        return f"{value:.10g}"
    if isinstance(value, (tuple, list, np.ndarray, pydicom.multival.MultiValue)):
        return "[" + ", ".join(diagnostic_value(v) for v in value) + "]"
    text = " ".join(str(value).split())
    return text if len(text) <= 512 else text[:512] + "... (truncated)"


@dataclass(frozen=True)
class SeriesDiagnostics:
    dataset_id: str
    fields: tuple[tuple[str, str], ...]


def describe_series(series: DicomSeriesDescriptor,
                    loaded: LoadedImageDataset | None) -> SeriesDiagnostics:
    fields: list[tuple[str, str]] = []

    def add(name, value):
        fields.append((name, diagnostic_value(value)))

    add("SeriesDescription", series.description)
    add("Modality", series.modality)
    add("StudyInstanceUID", series.study_uid)
    add("SeriesInstanceUID", series.series_uid)
    add("SeriesNumber", series.series_number)
    add("Source files", series.file_count)
    add("Declared images", series.image_count)
    add("Pixels loaded", loaded is not None)
    if series.instances:
        try:
            header = pydicom.dcmread(series.instances[0].path, stop_before_pixels=True,
                                     specific_tags=list(HEADER_FIELDS), force=True)
        except Exception as error:
            # Exception messages may contain paths or source text. Retain the
            # cached report even if the removable source drive is unavailable.
            add("Representative header", f"Unavailable ({type(error).__name__})")
        else:
            add("Representative header", "First catalog source object only; not all frames")
            add("Header.TransferSyntaxUID", getattr(header.file_meta, "TransferSyntaxUID", None))
            for name in HEADER_FIELDS:
                add(f"Header.{name}", getattr(header, name, None))
    if loaded is None:
        add("Loaded geometry", "Not available. Assign this series to a viewport for a complete geometry report.")
        return SeriesDiagnostics(series.dataset_id, tuple(fields))

    add("Volume shape (slice, row, column)", loaded.volume.shape)
    add("Volume dtype", loaded.volume.dtype)
    add("PET source units", loaded.pet_units.label)
    add("Regular volume validation", loaded.mpr_unavailable_reason or "Passed")
    frames = loaded.frame_geometries
    add("Cached frame geometry count", len(frames))
    for name, attribute in (("FrameOfReferenceUID", "frame_of_reference_uid"),
                            ("ImageOrientationPatient", "orientation"),
                            ("PixelSpacing", "pixel_spacing")):
        counts = Counter(diagnostic_value(getattr(f, attribute)) for f in frames)
        add(f"Loaded {name} distinct values", len(counts))
        for value, count in counts.most_common(8):
            add(f"Loaded {name} ({count} frames)", value)
        if len(counts) > 8:
            add(f"Loaded {name} omitted values", len(counts) - 8)
    valid = 0
    for frame in frames:
        try:
            frame_basis(frame)
        except ValueError:
            continue
        valid += 1
    add("Frames with valid position/orientation/spacing", valid)
    for index in sorted({0, len(frames) // 2, len(frames) - 1}) if frames else ():
        frame = frames[index]
        add(f"Loaded frame {index + 1} position (mm)", frame.position)
        add(f"Loaded frame {index + 1} orientation", frame.orientation)
    if frames and valid == len(frames):
        _, row_step, column_step = frame_basis(frames[0])
        normal = np.cross(column_step, row_step)
        normal /= np.linalg.norm(normal)
        positions = np.asarray([f.position for f in frames])
        projected = positions @ normal
        add("Reference normal (first loaded frame)", normal)
        add("Projected position range (mm)", (projected.min(), projected.max()))
        if len(frames) > 1:
            differences = np.diff(projected)
            add("Projected adjacent steps min/median/max (mm)",
                (differences.min(), np.median(differences), differences.max()))
            add("Nonpositive projected steps", int(np.count_nonzero(differences <= 0)))
            residual = np.diff(positions, axis=0) - differences[:, None] * normal
            add("Largest adjacent in-plane shift (mm)", np.linalg.norm(residual, axis=1).max())
    geometry = loaded.mpr_geometry
    if geometry is not None:
        add("Volume origin (mm)", geometry.origin)
        add("Volume slice step (mm)", geometry.slice_step)
        add("Volume row step (mm)", geometry.row_step)
        add("Volume column step (mm)", geometry.column_step)
        add("Volume spacing (slice, row, column; mm)", geometry.spacing)
    return SeriesDiagnostics(series.dataset_id, tuple(fields))
