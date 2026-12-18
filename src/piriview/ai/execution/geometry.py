"""Original-grid transport and bounded workflow geometry (no ML or Qt).

Arrays are z/y/x; affines map x/y/z voxel centres to LPS millimetres.
Transport never windows, normalizes, pads or silently resamples an image.
"""
from dataclasses import dataclass
import hashlib
import json
import numpy as np

from piriview.core.snapshots import immutable_array
from piriview.core.prediction_provenance import MAX_PREDICTION_VOXELS as MAX_VOXELS


def validated_affine(value):
    affine = np.asarray(value, dtype=np.float64)
    if (affine.shape != (4, 4) or not np.isfinite(affine).all()
            or not np.allclose(affine[3], (0, 0, 0, 1), rtol=0, atol=1e-10)):
        raise ValueError("Invalid voxel-centre LPS-mm affine")
    spacing = np.linalg.norm(affine[:3, :3], axis=0)
    if np.any(spacing < 1e-6) or np.any(spacing > 10000):
        raise ValueError("Invalid spatial spacing")
    direction = affine[:3, :3] / spacing
    if not np.allclose(direction.T @ direction, np.eye(3), rtol=0, atol=1e-5):
        raise ValueError("Sheared grids require a separately reviewed resampling step")
    return affine


def geometry_digest(shape, affine):
    value = {"shape_zyx": list(shape), "affine_xyz_lps_mm": validated_affine(affine).tolist()}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def content_digest(values):
    values = np.asarray(values)
    if values.dtype.hasobject:
        raise ValueError("Object arrays are not image data")
    header = json.dumps([values.dtype.str, list(values.shape)], separators=(",", ":")).encode()
    digest = hashlib.sha256(header)
    # Called on a worker, never on the GUI-owned snapshot capture path.
    digest.update(memoryview(np.ascontiguousarray(values)).cast("B"))
    return digest.hexdigest()


@dataclass(frozen=True, eq=False)
class SpatialData:
    values: np.ndarray
    affine: np.ndarray
    source_shape: tuple[int, int, int]
    source_affine: tuple[float, ...]
    slice_index: int | None = None

    def __post_init__(self):
        values = np.asarray(self.values)
        if (values.ndim != 3 or not all(0 < n <= 16384 for n in values.shape)
                or values.size > MAX_VOXELS or values.dtype.kind not in "iuf"
                or not np.isfinite(values).all()):
            raise ValueError("Expected a bounded, finite original scalar volume")
        affine = validated_affine(self.affine)
        if (len(self.source_shape) != 3 or any(type(n) is not int or n <= 0 for n in self.source_shape)
                or np.prod(self.source_shape, dtype=object) > MAX_VOXELS):
            raise ValueError("Invalid source grid dimensions")
        source = validated_affine(np.asarray(self.source_affine).reshape(4, 4))
        expected = source.copy()
        shape = self.source_shape
        if self.slice_index is not None:
            if type(self.slice_index) is not int or not 0 <= self.slice_index < shape[0]:
                raise ValueError("Selected slice is outside its original source")
            expected[:3, 3] = source[:3, 3] + source[:3, 2] * self.slice_index
            shape = (1, *shape[1:])
        if values.shape != shape or not np.allclose(affine, expected, rtol=0, atol=1e-6):
            raise ValueError("Result grid does not match its declared source coverage")
        object.__setattr__(self, "values", immutable_array(values))
        object.__setattr__(self, "affine", immutable_array(affine))
        object.__setattr__(self, "source_shape", tuple(self.source_shape))
        object.__setattr__(self, "source_affine", tuple(float(v) for v in source.flat))

    @classmethod
    def original(cls, values, affine):
        return cls(values, affine, tuple(values.shape), tuple(np.asarray(affine).flat))

    @property
    def spacing_zyx(self):
        return tuple(float(v) for v in np.linalg.norm(self.affine[:3, :3], axis=0)[::-1])

    @property
    def coverage(self):
        return "full_volume" if self.slice_index is None else "single_slice"

    def with_labels(self, values, declared_labels, *, require_foreground=False):
        values = np.asarray(values)
        labels = tuple(declared_labels)
        if (not labels or any(type(v) is not int or not 0 <= v <= 65535 for v in labels)
                or len(set(labels)) != len(labels) or 0 not in labels):
            raise ValueError("Expected distinct uint16 label values including background")
        if values.shape != self.values.shape or values.dtype.kind not in "iuf":
            raise ValueError("Prediction has invalid shape or dtype")
        # Keep membership and integrality checks bounded even for a mapped,
        # full-size result. The declared label set is always within uint16.
        allowed = np.zeros(65536, dtype=bool)
        allowed[list(labels)] = True
        for start in range(0, values.size, 1024**2):
            block = values.flat[start:start + 1024**2]
            if (block.min() < 0 or block.max() > 65535 or
                    (block.dtype.kind == 'f' and (not np.isfinite(block).all() or np.any(block != np.floor(block)))) or
                    not allowed[block.astype(np.uint16, copy=False)].all()):
                raise ValueError("Prediction has invalid shape, noninteger or undeclared labels")
        if require_foreground and not np.any(values):
            raise ValueError("This workflow requires a nonempty prediction")
        return SpatialData(values.astype(np.uint16, copy=False), self.affine, self.source_shape,
                           self.source_affine, self.slice_index)


def nifti_transport(data):
    """Return x/y/z values and voxel-centre RAS-mm affine, without resampling."""
    return data.values.transpose(2, 1, 0), np.diag([-1., -1., 1., 1.]) @ data.affine


def validate_nifti_labels(source, values_xyz, affine_ras, declared_labels, *, units="mm", require_foreground=False):
    if units != "mm":
        raise ValueError("Output spatial units must explicitly be millimetres")
    affine = np.diag([-1., -1., 1., 1.]) @ validated_affine(affine_ras)
    if not np.allclose(affine, source.affine, rtol=0, atol=1e-5):
        raise ValueError("Prediction affine does not match the requested source grid")
    values = np.asarray(values_xyz)
    if values.ndim != 3:
        raise ValueError("Prediction must contain exactly three spatial dimensions")
    return source.with_labels(values.transpose(2, 1, 0), declared_labels,
                              require_foreground=require_foreground)


def select_label_slice(image, labels, label_names, target_label, rule, manual_slice_override=None):
    """Return a one-slice image; a missing/ambiguous named label always stops."""
    if (image.slice_index is not None or labels.slice_index is not None
            or image.values.shape != labels.values.shape
            or not np.allclose(image.affine, labels.affine, rtol=0, atol=1e-6)
            or image.source_shape != labels.source_shape or image.source_affine != labels.source_affine):
        raise ValueError("Slice selection requires label and image on the same full source grid")
    matches = [value for value, name in label_names if name == target_label and value != 0]
    if len(matches) != 1:
        raise ValueError("Target label is missing or ambiguously named; no fallback is permitted")
    counts = np.count_nonzero(labels.values == matches[0], axis=(1, 2))
    occupied = np.flatnonzero(counts)
    if not len(occupied):
        raise ValueError("Target vertebra is absent; review numbering or select another study")
    if rule == "voxel_centroid_nearest_even":
        position = float(np.dot(np.arange(len(counts), dtype=np.float64), counts) / counts.sum())
    elif rule == "extent_midpoint_nearest_even":
        position = (int(occupied[0]) + int(occupied[-1])) / 2
    else:
        raise ValueError("Unsupported slice-selection rule")
    k = int(round(position))
    if manual_slice_override is not None:
        if type(manual_slice_override) is not int or not 0 <= manual_slice_override < len(counts):
            raise ValueError("Manual slice override is outside the source")
        k = manual_slice_override
    affine = image.affine.copy()
    affine[:3, 3] += affine[:3, 2] * k
    return SpatialData(image.values[k:k + 1], affine, image.source_shape, image.source_affine, k)
