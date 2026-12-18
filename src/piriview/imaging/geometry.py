"""Patient geometry for source-aligned orthogonal MPR (no Qt or navigation)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


Vector3 = tuple[float, float, float]
Orientation6 = tuple[float, float, float, float, float, float]


@dataclass(frozen=True)
class FrameGeometry:
    """Geometry of one decoded frame, in the same order as the pixel volume.

    DICOM IOP[:3] advances the column index; IOP[3:] advances the row index.
    PixelSpacing is (row spacing, column spacing). Missing values stay missing.
    """

    position: Vector3 | None = None
    orientation: Orientation6 | None = None
    pixel_spacing: tuple[float, float] | None = None
    frame_of_reference_uid: str = ""


@dataclass(frozen=True)
class PlaneGeometry:
    origin: Vector3
    row_step: Vector3
    column_step: Vector3
    frame_of_reference_uid: str = ""

    def patient_point(self, row: float, column: float) -> Vector3:
        return tuple(
            self.origin[i] + row * self.row_step[i] + column * self.column_step[i]
            for i in range(3)
        )

    def pixel_coordinates(self, point: Vector3) -> tuple[float, float, float]:
        delta = _finite_point(point) - self.origin
        steps = np.column_stack((self.row_step, self.column_step))
        coordinates, _, rank, _ = np.linalg.lstsq(steps, delta, rcond=None)
        if rank != 2:
            raise ValueError("Plane geometry is degenerate")
        distance = float(np.linalg.norm(delta - steps @ coordinates))
        return float(coordinates[0]), float(coordinates[1]), distance


@dataclass(frozen=True)
class VolumeGeometry:
    origin: Vector3
    slice_step: Vector3
    row_step: Vector3
    column_step: Vector3
    frame_of_reference_uid: str = ""

    def patient_point(self, index: float, row: float, column: float) -> Vector3:
        return tuple(
            self.origin[i] + index * self.slice_step[i]
            + row * self.row_step[i] + column * self.column_step[i]
            for i in range(3)
        )

    def voxel_coordinates(self, point: Vector3) -> Vector3:
        steps = np.column_stack((self.slice_step, self.row_step, self.column_step))
        coordinates = np.linalg.solve(steps, _finite_point(point) - self.origin)
        return tuple(float(v) for v in coordinates)

    @property
    def spacing(self) -> tuple[float, float, float]:
        return tuple(float(np.linalg.norm(step)) for step in (
            self.slice_step, self.row_step, self.column_step
        ))


def _finite_point(point: Vector3) -> np.ndarray:
    value = np.asarray(point, dtype=float)
    if value.shape != (3,) or not np.isfinite(value).all():
        raise ValueError("Patient point must contain three finite coordinates")
    return value


def frame_basis(frame: FrameGeometry) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if frame.position is None or frame.orientation is None or frame.pixel_spacing is None:
        raise ValueError("MPR needs ImagePositionPatient, ImageOrientationPatient and PixelSpacing on every frame.")
    position = np.asarray(frame.position, dtype=float)
    orientation = np.asarray(frame.orientation, dtype=float)
    spacing = np.asarray(frame.pixel_spacing, dtype=float)
    if (position.shape != (3,) or orientation.shape != (6,) or spacing.shape != (2,)
            or not all(np.isfinite(v).all() for v in (position, orientation, spacing))
            or np.any(spacing <= 0)):
        raise ValueError("MPR source geometry contains invalid coordinates or pixel spacing.")
    column_direction, row_direction = orientation[:3], orientation[3:]
    if (not np.isclose(np.linalg.norm(column_direction), 1.0, atol=1e-4, rtol=0)
            or not np.isclose(np.linalg.norm(row_direction), 1.0, atol=1e-4, rtol=0)
            or abs(np.dot(column_direction, row_direction)) > 1e-4):
        raise ValueError("MPR source direction cosines must be orthonormal.")
    return position, row_direction * spacing[0], column_direction * spacing[1]


def validate_volume_geometry(frames: tuple[FrameGeometry, ...]) -> VolumeGeometry:
    """Accept a regular parallel stack; never invent spacing from SliceThickness.

    Oblique orthogonal stacks retain their source axes. Sheared/tilted gantry
    stacks and irregular or repeated positions need a later resampling service.
    Tolerances allow DICOM decimal rounding (0.01 mm, 0.1% step spacing).
    """
    if len(frames) < 2:
        raise ValueError("MPR needs at least two spatially located source slices.")
    origin, row_step, column_step = frame_basis(frames[0])
    positions = []
    frame_uid = frames[0].frame_of_reference_uid
    for frame in frames:
        position, row, column = frame_basis(frame)
        if (not np.allclose(row, row_step, rtol=1e-4, atol=1e-5)
                or not np.allclose(column, column_step, rtol=1e-4, atol=1e-5)):
            raise ValueError("MPR source frames have inconsistent orientation or pixel spacing.")
        if frame.frame_of_reference_uid != frame_uid:
            raise ValueError("MPR source frames have inconsistent FrameOfReferenceUID values.")
        positions.append(position)
    normal = np.cross(column_step, row_step)
    normal /= np.linalg.norm(normal)
    offsets = np.asarray(positions) - origin
    coordinates = offsets @ normal
    differences = np.diff(coordinates)
    if np.any(differences <= 1e-6):
        raise ValueError("MPR needs distinct, physically ordered slices; repeated positions are unsupported.")
    spacing = float(np.median(differences))
    if (not np.allclose(differences, spacing, rtol=1e-3, atol=0.01)
            or not np.allclose(coordinates, np.arange(len(frames)) * spacing, rtol=0, atol=0.01)):
        raise ValueError("MPR source slice spacing is irregular; resampling is required.")
    if not np.allclose(offsets, coordinates[:, None] * normal, rtol=0, atol=0.01):
        raise ValueError("MPR source stack is sheared (for example gantry tilt); resampling is required.")
    return VolumeGeometry(
        tuple(origin), tuple(normal * spacing), tuple(row_step), tuple(column_step), frame_uid
    )
