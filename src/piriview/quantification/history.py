"""Bounded durable analysis records; no arrays, jobs or authentication sessions."""
from dataclasses import dataclass, replace

from piriview.core.provenance import Attribution
from piriview.core.quantities import ValueSemantics
from piriview.quantification.exporting import ExportRecord
from piriview.quantification.models import VolumeSpec
from piriview.quantification.runs import AnalysisResult, BindingRequest, retained_bytes


def _name(value):
    if type(value) is not str or not value.strip() or len(value) > 128 or any(ord(c) < 32 for c in value):
        raise ValueError("Use a nonempty statistics name of at most 128 characters")


@dataclass(frozen=True)
class AnalysisPreset:
    preset_id: str
    name: str
    scope: str
    axis: str
    first: int
    last: int
    include_dimensions: bool
    created_by: Attribution
    version: str = "1"
    include_distribution: bool = False
    histogram_bins: int = 64
    histogram_normalization: str = "count"
    metric_ids: tuple[str, ...] | None = None
    clinical_options: tuple | None = None

    def __post_init__(self):
        if self.clinical_options is not None:
            from .clinical import ClinicalOptions
            ClinicalOptions.from_record(self.clinical_options)
        if self.metric_ids is not None:
            from .registry import validate_metric_selection
            validate_metric_selection(self.metric_ids)
        if (type(self.include_distribution) is not bool or type(self.histogram_bins) is not int
                or not 1 <= self.histogram_bins <= 4096 or self.histogram_normalization not in ("count", "fraction", "density", "cumulative")):
            raise ValueError("Invalid distribution preset")
        _name(self.preset_id)
        _name(self.name)
        if (self.scope not in ("volume", "native_slice", "native_stack", "measurement", "oblique_plane")
                or self.axis not in ("x", "y", "z") or type(self.first) is not int
                or type(self.last) is not int or not 0 <= self.first <= self.last < 100000
                or type(self.include_dimensions) is not bool or self.version != "1"
                or not isinstance(self.created_by, Attribution)):
            raise ValueError("Invalid statistics preset")


@dataclass(frozen=True)
class RetainedAnalysis:
    name: str
    result: AnalysisResult
    retained_by: Attribution
    last_edited_by: Attribution
    exports: tuple[ExportRecord, ...] = ()
    region_dtypes: tuple[tuple[str, str], ...] = ()
    collection_key: str | None = None

    def __post_init__(self):
        _name(self.name)
        if self.collection_key is not None:
            import re
            if type(self.collection_key) is not str or not re.fullmatch(r"[0-9a-f]{64}", self.collection_key):
                raise ValueError("Invalid statistics collection key")
        if (not isinstance(self.result, AnalysisResult) or not isinstance(self.retained_by, Attribution)
                or not isinstance(self.last_edited_by, Attribution) or type(self.exports) is not tuple
                or len(self.exports) > 256 or any(not isinstance(e, ExportRecord) for e in self.exports)):
            raise ValueError("Invalid retained statistics record")
        result_digest = self.result.result_digest
        if (any(e.result_digest != result_digest for e in self.exports)
                or len({e.export_id for e in self.exports}) != len(self.exports)):
            raise ValueError("Invalid retained statistics record")
        regions = {r.region_key for r in self.result.spec.regions if r.owner_kind == "segmentation"}
        if (type(self.region_dtypes) is not tuple or len(self.region_dtypes) > len(regions)
                or any(type(pair) is not tuple or len(pair) != 2 or pair[0] not in regions
                       or pair[1] not in ("|u1", "|i1", "<u2", "<i2", "<u4", "<i4", "<u8", "<i8",
                                         ">u2", ">i2", ">u4", ">i4", ">u8", ">i8") for pair in self.region_dtypes)
                or len(dict(self.region_dtypes)) != len(self.region_dtypes)):
            raise ValueError("Invalid retained statistics region encodings")


@dataclass(frozen=True)
class AnalysisArchive:
    records: tuple[RetainedAnalysis, ...] = ()
    presets: tuple[AnalysisPreset, ...] = ()
    schema_version: str = "8.0"
    keep_previous_versions: bool = False

    def __post_init__(self):
        if (self.schema_version != "8.0" or type(self.keep_previous_versions) is not bool or type(self.records) is not tuple or type(self.presets) is not tuple
                or len(self.records) > 128 or len(self.presets) > 32
                or any(not isinstance(r, RetainedAnalysis) for r in self.records)
                or any(not isinstance(p, AnalysisPreset) for p in self.presets)):
            raise ValueError("Statistics history allows at most 128 results (including previous versions) and 32 presets")
        if (len({r.result.run_id for r in self.records}) != len(self.records)
                or len({p.preset_id for p in self.presets}) != len(self.presets)
                or len({p.name.casefold() for p in self.presets}) != len(self.presets)):
            raise ValueError("Duplicate statistics history/preset identity")
        if retained_bytes(self) > 64 * 1024**2:
            raise ValueError("Statistics history exceeds 64 MiB; remove a retained run first")


def requests_for(result):
    """Recover exact recorded bindings, never the current viewport/selection."""
    spec = result.spec
    sources = {s.source_key: s for s in spec.sources}
    regions = {r.region_key: r for r in spec.regions}
    scopes = {s.scope_id: s for s in spec.scopes}
    from .spatial import recorded_sampling
    sampling = recorded_sampling(spec)
    from .clinical import recorded_clinical
    clinical = recorded_clinical(spec)
    from .selection import recorded_metrics
    metrics = recorded_metrics(spec)
    requests = []
    for source_key, region_key, scope_id in spec.bindings:
        source, region, scope = sources.get(source_key), regions[region_key], scopes[scope_id]
        spatial = sampling.get((source_key, region_key, scope_id))
        volume = VolumeSpec(region_key, region.label_value if region.owner_kind == "segmentation" else 1,
                            source_key, scope_id, metrics[(source_key, region_key, scope_id)],
                            source.semantics if source else ValueSemantics(),
                            sampling_policy="mapped_linear_v1" if spatial else "native_exact")
        requests.append(BindingRequest(volume,
            region.owner_id if region.owner_kind == "segmentation" else None,
            source.dataset_id if source else None, spec.histogram, scope,
            region.measurement_id, spec.preset_id, spec.preset_version, spatial, clinical.get((source_key, region_key, scope_id))))
    return tuple(requests)


def verify_archive(archive, inputs):
    """Off-thread content verification during staged open; never runs a metric.

    Missing inputs remain unverified. Changed content/geometry/semantics is stale.
    Returns plain statuses; live revision stamps are captured only after adoption.
    """
    from threading import Event
    from piriview.quantification.models import Limits
    from piriview.quantification.scopes import resolved_scope
    from piriview.quantification.service import _fingerprint
    statuses, fingerprints = [], {}
    limits, cancel = Limits(), Event()
    for entry in archive.records:
        result = entry.result
        encodings = dict(entry.region_dtypes)
        try:
            captured = inputs.capture(requests_for(result), limits, compact_scopes=True, enforce_resources=False)
            sources = {s.source_key: s for s in result.spec.sources}
            regions = {r.region_key: r for r in result.spec.regions}
            scopes = {s.scope_id: s for s in result.spec.scopes}
            matches = True
            for binding in captured:
                request = binding.request.volume
                for lease, expected, dtype in ((binding.region, regions[request.region_key].geometry_fingerprint,
                                               encodings.get(request.region_key)),
                                              (binding.source, sources[request.source_key].content_fingerprint
                                               if request.source_key else None, None)):
                    if lease is None:
                        continue
                    # Cropped snapshots use their own shape/affine owner key.
                    key = (lease.owner_key, dtype)
                    if key not in fingerprints:
                        fingerprints[key] = _fingerprint(lease, limits, cancel, dtype=dtype)
                    matches &= fingerprints[key] == expected
                if binding.source:
                    source = sources[request.source_key]
                    matches &= source.grid == binding.source_grid and source.semantics == binding.source.semantics
                matches &= resolved_scope(binding) == scopes[request.scope_id]
            statuses.append((result.run_id, "current" if matches else "stale"))
        except (ValueError, KeyError):
            statuses.append((result.run_id, "unverified"))
    return tuple(statuses)


def selection_key(bindings, *, inputs_only=False):
    """Stable logical calculation slot; content revisions belong to freshness.

    Preset names/IDs and resolved physical coordinates are not calculation choices.
    Native coordinates are checked separately; saved ROI geometry is fingerprinted.
    """
    from .runs import digest
    records = []
    for b in bindings:
        scope = b.resolved_scope
        kind = "measurement" if b.measurement_id else scope.kind
        records.append((b.segmentation_id, b.measurement_id, b.dataset_id, b.volume.region_key,
                        b.volume.label_value, b.volume.source_key, kind, None if b.measurement_id else scope.scope_id, scope.axis, scope.indices,
                        None if inputs_only else b.volume.metrics, b.volume.semantics, None if inputs_only else b.histogram,
                        b.volume.sampling_policy, b.volume.coverage_policy))
        if b.clinical is not None:
            records[-1] += (b.clinical.record(),)
        if b.spatial is not None:
            records[-1] += (b.spatial.record(), scope.plane_origin_lps_mm, scope.row_step_mm, scope.column_step_mm)
    return digest(tuple(sorted(records, key=lambda v: repr(v))))


def result_groups(archive):
    """Latest entry first in each group; legacy duplicates remain older versions."""
    groups = {}
    for entry in archive.records:
        groups.setdefault(entry.collection_key or selection_key(requests_for(entry.result)), []).append(entry)
    return tuple(tuple(reversed(entries))
                 for entries in groups.values())
