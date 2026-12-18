"""Immutable native-volume run envelopes and PiriView canonical JSON digests.

These records are transient. They are not a project schema or an export writer.
"""
from dataclasses import asdict, dataclass, fields, is_dataclass
from hashlib import sha256
import json
import math
import sys
from piriview.core.provenance import Attribution
from piriview.core.quantities import ValueSemantics
from piriview.quantification.models import Grid, MetricRequest, MetricResult, VolumeSpec


def canonical_bytes(value):
    def normalize(item):
        if is_dataclass(item):
            return normalize(asdict(item))
        if isinstance(item, dict):
            return {key: normalize(val) for key, val in item.items()}
        if isinstance(item, (tuple, list)):
            return [normalize(val) for val in item]
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError("nonfinite_canonical_value")
            return 0.0 if item == 0 else item
        return item
    return json.dumps(normalize(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(value):
    return sha256(canonical_bytes(value)).hexdigest()


def retained_bytes(value):
    """Conservative deep Python-object accounting; shared objects counted once."""
    seen = set()
    def size(item):
        if id(item) in seen:
            return 0
        seen.add(id(item))
        result = sys.getsizeof(item)
        if is_dataclass(item):
            result += sys.getsizeof(vars(item)) + sum(size(getattr(item, f.name)) for f in fields(item))
        elif isinstance(item, (tuple, list)):
            result += sum(size(v) for v in item)
        return result
    return size(value)


class _ImmutableRecord:
    def __post_init__(self):
        def check(item):
            if is_dataclass(item):
                for field in fields(item):
                    check(getattr(item, field.name))
            elif isinstance(item, tuple):
                for value in item:
                    check(value)
            elif type(item) not in (str, int, float, bool, type(None)):
                raise ValueError("Run records require immutable typed values")
            elif isinstance(item, float) and not math.isfinite(item):
                raise ValueError("Run records require finite numbers")
        check(self)


@dataclass(frozen=True)
class HistogramSpec(_ImmutableRecord):
    mode: str = "auto_equal_width"
    edges: tuple[float, ...] | None = None
    bin_count: int = 64
    normalization: str = "count"

    def __post_init__(self):
        if self.mode not in ("fixed_edges", "auto_equal_width", "shared_equal_width", "per_source_equal_width"):
            raise ValueError("unsupported_histogram_mode")
        if type(self.bin_count) is not int or not 1 <= self.bin_count <= 4096:
            raise ValueError("invalid_histogram_bin_count")
        if self.normalization not in ("count", "fraction", "density", "cumulative"):
            raise ValueError("invalid_histogram_normalization")
        if self.mode in ("auto_equal_width", "shared_equal_width", "per_source_equal_width"):
            if self.edges is not None:
                raise ValueError("auto_histogram_has_fixed_edges")
        elif (type(self.edges) is not tuple or len(self.edges) != self.bin_count + 1
              or any(type(value) not in (int, float) or not math.isfinite(value)
                     for value in self.edges)
              or any(right <= left for left, right in zip(self.edges, self.edges[1:]))):
            raise ValueError("invalid_histogram_edges")
        super().__post_init__()


@dataclass(frozen=True)
class HistogramResult(_ImmutableRecord):
    source_key: str | None
    region_key: str
    scope_id: str
    method_version: str
    edges: tuple[float, ...]
    counts: tuple[int, ...]
    fractions: tuple[float | None, ...]
    densities: tuple[float | None, ...]
    finite_count: int
    underflow_count: int
    overflow_count: int
    status: str = "ok"
    reason: str | None = None

    def __post_init__(self):
        bins = len(self.counts)
        if (self.method_version != "1" or type(self.finite_count) is not int
                or type(self.underflow_count) is not int or type(self.overflow_count) is not int
                or min(self.finite_count, self.underflow_count, self.overflow_count) < 0
                or any(type(value) is not int or value < 0 for value in self.counts)
                or len(self.edges) not in (0, bins + 1)
                or len(self.fractions) != bins or len(self.densities) != bins):
            raise ValueError("invalid_histogram_result")
        if self.edges and (any(not math.isfinite(value) for value in self.edges)
                           or any(right <= left for left, right in zip(self.edges, self.edges[1:]))):
            raise ValueError("invalid_histogram_result")
        values = (*self.fractions, *self.densities)
        if any(value is not None and (not math.isfinite(value) or value < 0) for value in values):
            raise ValueError("invalid_histogram_result")
        if self.status == "ok":
            if self.reason is not None or not self.edges or sum(self.counts) + self.underflow_count + self.overflow_count != self.finite_count:
                raise ValueError("invalid_histogram_result")
        elif self.status != "unavailable" or not self.reason:
            raise ValueError("invalid_histogram_result")
        super().__post_init__()


    @property
    def cumulative_counts(self):
        from itertools import accumulate
        return tuple(accumulate(self.counts, initial=self.underflow_count))[1:]

    @property
    def cumulative_fractions(self):
        return tuple(n/self.finite_count for n in self.cumulative_counts) if self.status == "ok" and self.finite_count else (None,)*len(self.counts)


@dataclass(frozen=True)
class BindingRequest:
    volume: VolumeSpec
    segmentation_id: str | None
    dataset_id: str | None = None
    histogram: HistogramSpec | None = None
    scope: "Scope | None" = None
    measurement_id: str | None = None
    preset_id: str | None = None
    preset_version: str | None = None
    spatial: object = None
    clinical: object = None

    def __post_init__(self):
        if not isinstance(self.volume, VolumeSpec):
            raise ValueError("invalid_volume_spec")
        from .clinical import ClinicalSampling
        if self.clinical is not None and type(self.clinical) is not ClinicalSampling:
            raise ValueError("invalid_clinical_sampling")
        from .spatial import SpatialSampling
        if self.spatial is not None and type(self.spatial) is not SpatialSampling:
            raise ValueError("invalid_spatial_sampling")
        if (self.volume.sampling_policy == "mapped_linear_v1") != (self.spatial is not None):
            raise ValueError("spatial_sampling_required")
        for item in (self.segmentation_id, self.dataset_id, self.measurement_id):
            if item is not None and (not isinstance(item, str) or not item or len(item) > 128):
                raise ValueError("invalid_owner_id")
        if bool(self.segmentation_id) == bool(self.measurement_id) or (self.dataset_id is None) != (self.volume.source_key is None):
            raise ValueError("invalid_binding")
        if self.histogram is not None and not isinstance(self.histogram, HistogramSpec):
            raise ValueError("invalid_histogram_spec")
        if self.scope is not None and (not isinstance(self.scope, Scope) or self.scope.scope_id != self.volume.scope_id):
            raise ValueError("invalid_scope_binding")
        if self.measurement_id and (self.volume.label_value != 1):
            raise ValueError("invalid_measurement_binding")
        if (self.preset_id is None) != (self.preset_version is None) or any(
                v is not None and (type(v) is not str or not v or len(v) > 128)
                for v in (self.preset_id, self.preset_version)):
            raise ValueError("invalid_preset_reference")

    @property
    def resolved_scope(self):
        return self.scope or Scope(self.volume.scope_id)


@dataclass(frozen=True)
class SourceBinding(_ImmutableRecord):
    source_key: str
    dataset_id: str
    component_id: str | None
    content_fingerprint: str
    revision: int
    grid: Grid
    semantics: ValueSemantics


@dataclass(frozen=True)
class RegionBinding(_ImmutableRecord):
    region_key: str
    owner_kind: str
    owner_id: str
    label_value: int | None
    measurement_id: str | None
    revision: int
    geometry_fingerprint: str
    anchor_source_key: str | None
    creator: Attribution
    last_edited_by: Attribution | None = None


@dataclass(frozen=True)
class Scope(_ImmutableRecord):
    scope_id: str
    kind: str = "volume"
    axis: str | None = None
    indices: tuple[int, ...] = ()
    plane_origin_lps_mm: tuple | None = None
    row_step_mm: tuple | None = None
    column_step_mm: tuple | None = None
    slab_mode: str | None = None
    slab_thickness_mm: float | None = None
    sampling_method: str = "native_exact"
    measurement_view: object = None

    def __post_init__(self):
        if type(self.scope_id) is not str or not self.scope_id or len(self.scope_id) > 128:
            raise ValueError("invalid_scope_id")
        if self.kind not in ("volume", "native_slice", "native_stack", "measurement_plane", "measurement_slab", "oblique_plane"):
            raise ValueError("unsupported_scope")
        if type(self.indices) is not tuple or any(type(i) is not int or i < 0 for i in self.indices):
            raise ValueError("invalid_scope_indices")
        if self.kind.startswith("native_"):
            if self.axis not in ("x", "y", "z") or not 1 <= len(self.indices) <= 100000:
                raise ValueError("invalid_native_scope")
            if any(b != a + 1 for a, b in zip(self.indices, self.indices[1:])):
                raise ValueError("native_stack_requires_contiguous_indices")
            if self.kind == "native_slice" and len(self.indices) != 1:
                raise ValueError("native_slice_requires_one_index")
        elif self.axis is not None or self.indices:
            raise ValueError("unexpected_scope_indices")
        vectors = (self.plane_origin_lps_mm, self.row_step_mm, self.column_step_mm)
        if any(v is not None for v in vectors):
            if any(type(v) is not tuple or len(v) != 3 or any(type(x) not in (int, float) or not math.isfinite(x) for x in v) for v in vectors):
                raise ValueError("invalid_scope_plane")
        if self.kind == "oblique_plane" and (any(v is None for v in vectors) or self.sampling_method != "mapped_linear_v1"):
            raise ValueError("invalid_oblique_scope")
        if self.kind.startswith("measurement_"):
            from piriview.measurements.models import MeasurementView
            if not isinstance(self.measurement_view, MeasurementView):
                raise ValueError("saved_measurement_view_required")
            if any(v is None for v in vectors) or self.slab_mode not in ("Off", "MIP", "MinIP", "Average"):
                raise ValueError("invalid_measurement_scope")
            if type(self.slab_thickness_mm) not in (int, float) or not math.isfinite(self.slab_thickness_mm) or self.slab_thickness_mm <= 0:
                raise ValueError("invalid_measurement_slab")
            if (self.kind == "measurement_plane") != (self.slab_mode == "Off"):
                raise ValueError("invalid_measurement_slab")
        elif self.slab_mode is not None or self.slab_thickness_mm is not None:
            raise ValueError("unexpected_scope_slab")
        elif self.measurement_view is not None:
            raise ValueError("unexpected_measurement_view")
        if self.sampling_method not in ("native_exact", "saved_native_slab_v1", "saved_oblique_linear_v1", "mapped_linear_v1"):
            raise ValueError("unsupported_scope_sampling")
        super().__post_init__()


@dataclass(frozen=True)
class AnalysisSpec(_ImmutableRecord):
    spec_id: str
    sources: tuple[SourceBinding, ...]
    regions: tuple[RegionBinding, ...]
    scopes: tuple[Scope, ...]
    bindings: tuple[tuple[str | None, str, str], ...]
    metrics: tuple[MetricRequest, ...]
    schema_version: str = "1.0"
    preset_id: str | None = None
    preset_version: str | None = None
    histogram: HistogramSpec | None = None
    sampling_policy: str = "native_exact"
    coverage_policy: str = "require_complete"
    extensions: tuple = ()

    @property
    def spec_digest(self):
        payload = asdict(self)
        del payload["spec_id"]
        return digest(payload)

    def to_dict(self):
        return dict(asdict(self), spec_digest=self.spec_digest)


@dataclass(frozen=True)
class RevisionToken(_ImmutableRecord):
    workspace_epoch: int
    catalog_revision: int
    alignment_revision: int
    identity_session_epoch: int
    source_revisions: tuple[tuple[str, int, str], ...]
    region_revisions: tuple[tuple[str, int, str], ...]
    semantics: tuple[ValueSemantics, ...]
    spec_digest: str


@dataclass(frozen=True)
class AnalysisResult(_ImmutableRecord):
    run_id: str
    spec: AnalysisSpec
    started_at: str
    finished_at: str
    analysis_user: Attribution
    software_version: str
    input_token: RevisionToken
    source_metadata: tuple[tuple[str, str], ...]
    region_metadata: tuple[tuple[str, str], ...]
    metrics: tuple[MetricResult, ...]
    warnings: tuple[str, ...]
    schema_version: str = "1.0"
    histograms: tuple[HistogramResult, ...] = ()

    def _payload(self):
        return dict(asdict(self), spec=self.spec.to_dict())

    @property
    def result_digest(self):
        return digest(self._payload())

    def to_dict(self):
        return dict(self._payload(), result_digest=self.result_digest)
