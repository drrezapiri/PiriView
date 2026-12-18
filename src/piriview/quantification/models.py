"""Immutable native-volume calculation contracts, below the future run envelope.

Arrays are borrowed only for a synchronous call. The caller MUST keep both arrays
stable throughout validation/calculation. Read-only flags alone are not a lease.
STAT-03 will supply owner-issued snapshots and revision-guarded asynchronous jobs.
"""
from dataclasses import dataclass, field
import math
import numpy as np
from piriview.core.quantities import ValueSemantics
from .registry import BASIC_METRICS, resolve


def _text(value, name):
    if type(value) is not str or not value or len(value) > 128:
        raise ValueError(f"Invalid {name}")


@dataclass(frozen=True)
class Grid:
    shape_zyx: tuple[int, int, int]
    affine_xyz_to_lps_mm: tuple[float, ...]

    def __post_init__(self):
        if type(self.shape_zyx) is not tuple or len(self.shape_zyx) != 3 or any(
            type(n) is not int or n <= 0 for n in self.shape_zyx
        ):
            raise ValueError("Grid requires three positive integer dimensions")
        if type(self.affine_xyz_to_lps_mm) is not tuple or len(self.affine_xyz_to_lps_mm) != 16:
            raise ValueError("Grid requires a 16-value row-major affine")
        if any(type(v) not in (float, int) or not math.isfinite(v) for v in self.affine_xyz_to_lps_mm):
            raise ValueError("Affine must be finite")
        if self.affine_xyz_to_lps_mm[12:] != (0, 0, 0, 1):
            raise ValueError("Affine must have homogeneous last row (0,0,0,1)")
        with np.errstate(over="ignore", invalid="ignore", under="ignore"):
            determinant = abs(float(np.linalg.det(self.matrix[:3, :3])))
        if not math.isfinite(determinant) or determinant <= 0:
            raise ValueError("Affine must have finite positive voxel volume")

    @property
    def matrix(self):
        return np.array(self.affine_xyz_to_lps_mm, dtype=np.float64).reshape(4, 4)


@dataclass(frozen=True)
class MetricRequest:
    metric_id: str
    method_version: str = "1"

    def __post_init__(self):
        resolve(self.metric_id, self.method_version)


@dataclass(frozen=True)
class VolumeSpec:
    region_key: str
    label_value: int
    source_key: str | None = None
    scope_id: str = "volume"
    metrics: tuple[MetricRequest, ...] = field(
        default_factory=lambda: tuple(MetricRequest(k) for k in BASIC_METRICS))
    semantics: ValueSemantics = field(default_factory=ValueSemantics)
    sampling_policy: str = "native_exact"
    coverage_policy: str = "require_complete"
    schema_version: str = "1.0"

    def __post_init__(self):
        _text(self.region_key, "region key")
        _text(self.scope_id, "scope ID")
        if self.source_key is not None:
            _text(self.source_key, "source key")
        if type(self.label_value) is not int or not 0 <= self.label_value <= 2**64-1:
            raise ValueError("Label must be a nonnegative integer")
        if type(self.metrics) is not tuple or not self.metrics or any(type(m) is not MetricRequest for m in self.metrics):
            raise ValueError("Metrics must be an immutable nonempty request tuple")
        if len(set(self.metrics)) != len(self.metrics):
            raise ValueError("Duplicate metric request")
        if type(self.semantics) is not ValueSemantics:
            raise ValueError("Typed scalar semantics required")
        if self.schema_version != "1.0" or self.sampling_policy not in ("native_exact", "mapped_linear_v1") or self.coverage_policy != "require_complete":
            raise ValueError("Unsupported statistics schema/sampling/coverage policy")


@dataclass(frozen=True, eq=False)
class VolumeInputs:
    labels: np.ndarray
    region_grid: Grid
    source: np.ndarray | None = None
    source_grid: Grid | None = None
    reviewed_source_key: str | None = None
    sampler: object = None  # Typed private ScalarSampler; never serialized.
    # The adapter supplies the source identity explicitly reviewed for this mask.
    # Equal shapes/affines do not establish that coordinate relationship.


@dataclass(frozen=True)
class Limits:
    max_positions: int = 128 * 1024**2
    chunk_positions: int = 262_144
    max_quantile_samples: int = 8 * 1024**2
    max_work_bytes: int = 512 * 1024**2
    # Owner buffers are already resident immutable storage.  This ceiling limits
    # how much old storage a whole-volume worker may keep alive while an owner is
    # replaced; it is not a working-buffer allocation budget.
    max_input_bytes: int = 8 * 1024**3

    def __post_init__(self):
        ceilings = (128*1024**2, 262_144, 8*1024**2, 512*1024**2, 8*1024**3)
        for value, ceiling in zip(vars(self).values(), ceilings):
            if type(value) is not int or not 0 < value <= ceiling:
                raise ValueError("Limits may be tightened but not exceed v1 ceilings")


@dataclass(frozen=True)
class MetricResult:
    source_key: str | None
    region_key: str
    scope_id: str
    metric_id: str
    method_version: str
    value: int | float | None
    unit_code: str
    status: str = "ok"
    reason: str | None = None

    def __post_init__(self):
        definition = resolve(self.metric_id, self.method_version)
        for name in ("region_key", "scope_id", "unit_code"):
            _text(getattr(self, name), name)
        if self.source_key is not None:
            _text(self.source_key, "source key")
        if self.reason is not None:
            _text(self.reason, "reason")
        if self.status == "ok":
            if type(self.value) not in (int, float) or not math.isfinite(self.value) or self.reason is not None:
                raise ValueError("Successful metric requires a finite value and no reason")
            if definition.value_type == "integer" and type(self.value) is not int:
                raise ValueError("Counts must be integers")
        elif self.status not in ("unavailable", "error") or self.value is not None or not self.reason:
            raise ValueError("Missing/error metric requires null and a reason")


@dataclass(frozen=True)
class VolumeResult:
    spec: VolumeSpec
    region_grid: Grid
    source_grid: Grid | None
    metrics: tuple[MetricResult, ...]
    warnings: tuple[str, ...] = ()

    def __post_init__(self):
        if type(self.spec) is not VolumeSpec or type(self.region_grid) is not Grid:
            raise ValueError("Invalid volume result metadata")
        if (self.spec.source_key is None) != (self.source_grid is None):
            raise ValueError("Result source binding/grid mismatch")
        if self.source_grid is not None and type(self.source_grid) is not Grid:
            raise ValueError("Invalid source grid")
        if type(self.metrics) is not tuple or len(self.metrics) != len(self.spec.metrics):
            raise ValueError("Result must retain every requested metric")
        for item, request in zip(self.metrics, self.spec.metrics):
            if type(item) is not MetricResult or (
                item.source_key, item.region_key, item.scope_id, item.metric_id, item.method_version
            ) != (self.spec.source_key, self.spec.region_key, self.spec.scope_id,
                  request.metric_id, request.method_version):
                raise ValueError("Result metric/binding mismatch")
        if type(self.warnings) is not tuple or len(self.warnings) > 32:
            raise ValueError("Invalid result warnings")
        for warning in self.warnings:
            _text(warning, "warning")

    def metric(self, metric_id: str) -> MetricResult:
        return next(item for item in self.metrics if item.metric_id == metric_id)


@dataclass(frozen=True)
class ValidationReport:
    errors: tuple[str, ...] = ()

    @property
    def ok(self):
        return not self.errors


class CalculationError(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


class CalculationCancelled(Exception):
    """Cooperative pure-call cancellation; no worker lifecycle claim."""
