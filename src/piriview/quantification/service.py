"""One serial worker, one replaceable pending request and bounded run retention.

Public methods are application-thread only. Workers touch immutable captures and
plain Python progress/completion data, never owners, Qt, files or live selection.
"""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from hashlib import sha256
from queue import Empty, Full, Queue
from threading import Event, get_ident
from time import monotonic
from uuid import uuid4
import logging
import traceback
import numpy as np
import weakref

from piriview import __version__
from piriview.core.provenance import Attribution, UserIdentity, utc_now_iso
from piriview.quantification.engine import calculate
from piriview.quantification.models import CalculationCancelled, CalculationError, Grid, Limits
from piriview.quantification.scopes import calculate_binding, resolved_scope, validate_binding
from piriview.quantification.history import AnalysisArchive, AnalysisPreset, RetainedAnalysis, requests_for, selection_key
from piriview.quantification.runs import (
    AnalysisResult, AnalysisSpec, RegionBinding, RevisionToken, SourceBinding,
    canonical_bytes, digest, retained_bytes,
)


@dataclass(frozen=True)
class JobStatus:
    run_id: str
    state: str
    progress: float = 0.0
    reason: str | None = None
    cache_hit: bool = False


@dataclass(frozen=True)
class _BindingValues:
    metrics: tuple
    warnings: tuple


@dataclass(frozen=True)
class _Request:
    run_id: str
    bindings: tuple
    stamp: tuple
    user: Attribution
    selection: int
    due: float
    region_dtypes: tuple = ()
    numerical_stamp: tuple = ()
    preview_of: str | None = None
    new_snapshot: bool = False


@dataclass
class _Active:
    request: _Request
    cancel: Event
    future: object
    progress: Queue
    cache_key: tuple


def _check(cancel):
    if cancel.is_set():
        raise CalculationCancelled()


def _fingerprint(lease, limits, cancel, *, dtype=None):
    """Hash immutable C-order bytes without a full-volume temporary."""
    _check(cancel)
    if not hasattr(lease, "values"):
        item = lease.item
        return digest((item.source_id, item.kind, item.points, item.extra_contours, item.plane, item.view))
    encoding = lease.values.dtype if dtype is None else np.dtype(dtype)
    header = canonical_bytes((encoding.str, lease.values.shape, lease.affine))
    hash_ = sha256(header)
    if encoding != lease.values.dtype:
        # Project mask storage is losslessly compacted. Reconstruct only the
        # original fingerprint encoding in bounded chunks, not a wide volume.
        bounds = np.iinfo(encoding)
        flat = lease.values.reshape(-1)
        for offset in range(0, flat.size, limits.chunk_positions):
            _check(cancel)
            block = flat[offset:offset + limits.chunk_positions]
            if int(block.min()) < bounds.min or int(block.max()) > bounds.max:
                raise ValueError("historical_mask_encoding_mismatch")
            hash_.update(memoryview(block.astype(encoding)).cast("B"))
        return hash_.hexdigest()
    view = memoryview(lease.values).cast("B")
    chunk_bytes = limits.chunk_positions * lease.values.dtype.itemsize
    for offset in range(0, len(view), chunk_bytes):
        _check(cancel)
        hash_.update(view[offset:offset + chunk_bytes])
    _check(cancel)
    return hash_.hexdigest()


def _execute(captured, request, epochs, cached, limits, cancel, progress, compute, candidates=()):
    _check(cancel)
    started = utc_now_iso()
    reusable = None
    performed_work = False
    values, histograms, hashes = (cached if cached is not None else (None, None, None))
    if values is None:
        for binding in captured:
            validate_binding(binding, limits)
        fingerprints = {}
        hashes = []
        for binding in captured:
            pair = []
            for lease in (binding.region, binding.source):
                if lease is None:
                    pair.append(None)
                else:
                    if lease.owner_key not in fingerprints:
                        fingerprints[lease.owner_key] = _fingerprint(lease, limits, cancel)
                    pair.append(fingerprints[lease.owner_key])
            hashes.append(tuple(pair))
        hashes = tuple(hashes)
        reusable = None
        for entry in candidates:
            candidate = entry.result
            encodings = dict(entry.region_dtypes)
            sources = {s.source_key:s for s in candidate.spec.sources}
            regions = {r.region_key:r for r in candidate.spec.regions}
            scopes = {s.scope_id:s for s in candidate.spec.scopes}
            try:
                if all((_fingerprint(b.region, limits, cancel, dtype=encodings[b.request.volume.region_key])
                        if hasattr(b.region, "values") and b.request.volume.region_key in encodings
                        and b.region.values.dtype.str != encodings[b.request.volume.region_key] else region_hash)
                       == regions[b.request.volume.region_key].geometry_fingerprint
                       and (not b.source or (source_hash == sources[b.request.volume.source_key].content_fingerprint
                            and b.source_grid == sources[b.request.volume.source_key].grid
                            and b.source.semantics == sources[b.request.volume.source_key].semantics))
                       and resolved_scope(b) == scopes[b.request.volume.scope_id]
                       for b, (region_hash, source_hash) in zip(captured, hashes)):
                    _check(cancel)
                    if selection_key(requests_for(candidate)) == selection_key(request.bindings) and not request.preview_of and not request.new_snapshot:
                        return candidate, None  # preserve original calculation/provenance
                    reusable = candidate
                    break
            except (ValueError, KeyError):
                continue  # changed label encoding/content is a cache miss, not a failed calculation
        if request.preview_of and reusable is None:
            raise CalculationError("stale_inputs")
        resolved_histogram = None
        if captured[0].request.histogram and captured[0].request.histogram.mode == "shared_equal_width":
            from .histogram import shared_histogram_spec
            resolved_histogram = shared_histogram_spec(captured, captured[0].request.histogram, limits, cancel.is_set)
        per_source_histograms = {}
        if captured[0].request.histogram and captured[0].request.histogram.mode == "per_source_equal_width":
            from .histogram import shared_histogram_spec
            for identity in dict.fromkeys(b.request.dataset_id for b in captured):
                group = tuple(b for b in captured if b.request.dataset_id == identity)
                per_source_histograms[identity] = (replace(captured[0].request.histogram,mode="auto_equal_width") if len(group)==1
                    else shared_histogram_spec(group, captured[0].request.histogram, limits, cancel.is_set))
        values, histograms = [], []
        for index, binding in enumerate(captured):
            _check(cancel)
            remaining = limits.max_work_bytes - retained_bytes((captured, values)) - 65536
            if remaining <= 0:
                raise CalculationError("resource_limit")
            work_limits = replace(limits, max_work_bytes=remaining)
            resolved = per_source_histograms.get(binding.request.dataset_id, resolved_histogram)
            numerical_binding = (replace(binding, request=replace(binding.request, histogram=resolved))
                                 if resolved else binding)
            from .registry import HISTOGRAM_METRICS
            key = (binding.request.volume.source_key, binding.request.volume.region_key, binding.request.volume.scope_id)
            prior = {m.metric_id:m for m in reusable.metrics if (m.source_key,m.region_key,m.scope_id) == key and m.reason != "not_selected"} if reusable else {}
            same_bins = bool(reusable and replace(reusable.spec.histogram, normalization="count") ==
                             replace(binding.request.histogram, normalization="count")) if reusable and reusable.spec.histogram and binding.request.histogram else bool(reusable and reusable.spec.histogram == binding.request.histogram)
            missing = tuple(m for m in binding.request.volume.metrics if m.metric_id not in prior
                            or (m.metric_id in HISTOGRAM_METRICS and not same_bins))
            prior_histogram = next((h for h in reusable.histograms if (h.source_key,h.region_key,h.scope_id) == key), None) if reusable and same_bins else None
            if missing:
                performed_work = True
                partial = replace(numerical_binding, request=replace(numerical_binding.request,
                    volume=replace(numerical_binding.request.volume, metrics=missing)))
                value, histogram = calculate_binding(partial, cancel.is_set,
                    lambda p: progress((index + p) / len(captured)), limits=work_limits, compute=compute)
                prior.update({m.metric_id:m for m in value.metrics})
                warnings = value.warnings
            else:
                from .histogram import calculate_histogram
                from .scopes import native_inputs
                histogram = prior_histogram
                if binding.request.histogram and histogram is None:
                    performed_work = True
                    if binding.request.resolved_scope.kind == "oblique_plane":
                        from .spatial import plane_inputs
                        inputs, coverage = plane_inputs(binding, cancel.is_set, work_limits), None
                        work_limits = replace(work_limits, max_work_bytes=work_limits.max_work_bytes-inputs.labels.nbytes)
                    elif binding.request.measurement_id:
                        from .measurement import measurement_inputs
                        inputs, coverage, _ = measurement_inputs(binding, cancel.is_set, work_limits)
                    else:
                        inputs, coverage = native_inputs(binding), None
                    histogram = calculate_histogram(binding.request.volume, numerical_binding.request.histogram,
                        inputs, cancel.is_set, limits=work_limits)
                    if coverage is not None and coverage[1]:
                        histogram = replace(histogram,status="unavailable",reason="incomplete_coverage")
                warnings = reusable.warnings if reusable else ()
            value = _BindingValues(
                tuple(prior[m.metric_id] for m in binding.request.volume.metrics), warnings)
            values.append(value)
            if histogram is not None:
                histograms.append(histogram)
        values, histograms = tuple(values), tuple(histograms)
    _check(cancel)
    sources, regions, scopes = {}, {}, {}
    for binding, (region_hash, source_hash) in zip(captured, hashes):
        request_spec = binding.request.volume
        if binding.source:
            source = binding.source
            sources[request_spec.source_key] = SourceBinding(
                request_spec.source_key, source.owner_id, None, source_hash, source.revision,
                binding.source_grid, source.semantics)
        region = binding.region
        regions[request_spec.region_key] = RegionBinding(
            request_spec.region_key, "measurement" if binding.request.measurement_id else "segmentation",
            region.owner_id, None if binding.request.measurement_id else request_spec.label_value,
            binding.request.measurement_id, region.revision, region_hash,
            None if binding.request.spatial else request_spec.source_key, region.creator,
            getattr(region, "last_edited_by", None))
        scopes[request_spec.scope_id] = resolved_scope(binding)
    spec = AnalysisSpec("spec:" + uuid4().hex, tuple(sources.values()), tuple(regions.values()),
                        tuple(scopes.values()), tuple((b.request.volume.source_key,
                        b.request.volume.region_key, b.request.volume.scope_id) for b in captured),
                        tuple(dict.fromkeys(m for b in captured for m in b.request.volume.metrics)),
                        preset_id=captured[0].request.preset_id, preset_version=captured[0].request.preset_version,
                        histogram=captured[0].request.histogram,
                        sampling_policy="per_scope" if any(b.request.measurement_id or b.request.spatial for b in captured) else "native_exact",
                        extensions=(("source_modalities_v1", tuple((key, next(b.source_modality for b in captured
                            if b.request.volume.source_key == key)) for key in sources)),)
                        + (("region_names_v1", tuple(dict.fromkeys(
                            (b.request.volume.region_key, *b.region_names) for b in captured if not b.request.measurement_id))),)
                        + ((("spatial_sampling_v1", tuple((b.request.volume.source_key, b.request.volume.region_key,
                              b.request.volume.scope_id, b.request.spatial.record()) for b in captured if b.request.spatial)),)
                           if any(b.request.spatial for b in captured) else ())
                        + ((("clinical_sampling_v1", tuple((b.request.volume.source_key, b.request.volume.region_key,
                              b.request.volume.scope_id, b.request.clinical.record()) for b in captured if b.request.clinical)),)
                           if any(b.request.clinical for b in captured) else ())
                        + ((("binding_metrics_v1", tuple((b.request.volume.source_key, b.request.volume.region_key,
                              b.request.volume.scope_id, tuple((m.metric_id, m.method_version) for m in b.request.volume.metrics))
                              for b in captured)),) if any(b.request.volume.metrics != captured[0].request.volume.metrics for b in captured) else ()))
    token = RevisionToken(epochs[0], request.stamp[2][0], request.stamp[2][1], epochs[1],
                          tuple((s.source_key, s.revision, s.content_fingerprint) for s in spec.sources),
                          tuple((r.region_key, r.revision, r.geometry_fingerprint) for r in spec.regions),
                          tuple(s.semantics for s in spec.sources), spec.spec_digest)
    # Preserve rectangular result tables without executing unselected metrics.
    from .models import MetricResult
    from .registry import resolve
    flattened = []
    for binding, value in zip(captured, values):
        present = {(m.metric_id, m.method_version): m for m in value.metrics}
        key = (binding.request.volume.source_key, binding.request.volume.region_key, binding.request.volume.scope_id)
        for metric in spec.metrics:
            result_metric = present.get((metric.metric_id, metric.method_version))
            if result_metric is None:
                unit = resolve(metric.metric_id).unit_rule
                if unit in ('source', 'source_squared', 'filtered_source'):
                    unit = binding.request.volume.semantics.unit_code + ('^2' if unit == 'source_squared' else '')
                result_metric = MetricResult(*key, metric.metric_id, metric.method_version, None,
                                             unit, 'unavailable', 'not_selected')
            flattened.append(result_metric)
    preserve = reusable and not performed_work and not request.new_snapshot
    result = AnalysisResult(request.run_id, spec, reusable.started_at if preserve else started,
                            reusable.finished_at if preserve else utc_now_iso(),
                            reusable.analysis_user if preserve else request.user,
                            __version__, token,
                            tuple((key, next(b.source.name for b in captured
                                  if b.request.volume.source_key == key)) for key in sources),
                            tuple((key, next(b.region.name for b in captured
                                  if b.request.volume.region_key == key)) for key in regions),
                            tuple(flattened),
                            tuple(dict.fromkeys(w for value in values for w in value.warnings)),
                            histograms=histograms)
    if len(result.metrics) > 100000 or retained_bytes(result) > 64 * 1024**2:
        raise CalculationError("result_limit")
    # Exercise the finite canonical contract before anything can be adopted.
    result.result_digest
    _check(cancel)
    return result, (values, histograms, hashes)


def _worker(*args):
    # Future exceptions retain tracebacks and their input arrays. Return plain
    # failure data so even a destroyed GUI cannot leave leases in a traceback.
    try:
        return _execute(*args), None
    except CalculationCancelled:
        return None, "cancelled"
    except CalculationError as error:
        return None, error.reason
    except Exception:
        # Keep diagnostic text, never a traceback object holding voxel leases.
        logging.getLogger(__name__).error('Statistics calculation failed:\n%s', traceback.format_exc(limit=8))
        return None, "calculation_failed"


class StatisticsService:
    DEBOUNCE_SECONDS = .2
    CACHE_BYTES = 64 * 1024**2
    CACHE_ENTRIES = 32
    HISTORY_BYTES = 64 * 1024**2
    HISTORY_ENTRIES = 32
    STATUS_ENTRIES = 64

    def __init__(self, inputs, *, limits=Limits(), compute=calculate, clock=monotonic):
        self.inputs, self.limits, self.compute, self.clock = inputs, limits, compute, clock
        self._thread = get_ident()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="piriview-statistics")
        self._active = self._pending = None
        self._pending_capture = None
        self._statuses, self._results, self._cache = OrderedDict(), OrderedDict(), OrderedDict()
        self._changes = OrderedDict()
        self._cache_bytes = self._history_bytes = 0
        self._workspace_epoch = self._identity_epoch = self._selection = 0
        self._closed = False
        self._visible = None
        self._archive = AnalysisArchive()
        self._retained_requests = {}
        self._restored_freshness = {}
        self._archive_revision = 0
        self._storage_tokens = {}

    @property
    def archive(self):
        self._assert_thread()
        return self._archive

    @property
    def archive_revision(self):
        return self._archive_revision

    def restore_archive(self, archive, verified=()):
        self._assert_thread()
        if not isinstance(archive, AnalysisArchive):
            raise ValueError("Invalid statistics archive")
        self.invalidate()
        self._archive = archive
        self._archive_revision += 1
        self._retained_requests.clear()
        self._restored_freshness = dict(verified)
        for entry in archive.records:
            run_id = entry.result.run_id
            if self._restored_freshness.get(run_id) == "current":
                try:
                    bindings = requests_for(entry.result)
                    captured = self.inputs.capture(bindings, self.limits, enforce_resources=False)
                    self._retained_requests[run_id] = _Request(run_id, bindings, self._stamp(captured),
                        entry.result.analysis_user, self._selection, 0, entry.region_dtypes, self._numerical_stamp(captured))
                except (ValueError, KeyError):
                    self._restored_freshness[run_id] = "unverified"

    def set_keep_previous_versions(self, enabled):
        self._assert_thread()
        self._archive = replace(self._archive, keep_previous_versions=enabled)
        self._archive_revision += 1

    def _collect(self, result, request):
        actor = request.user
        key = selection_key(request.bindings)
        records = self._archive.records
        old = [r for r in records if (r.collection_key or selection_key(requests_for(r.result))) == key
               or selection_key(requests_for(r.result)) == key]
        if not self._archive.keep_previous_versions and not request.new_snapshot:
            # Older deliberately retained versions stay. Only replace the latest slot.
            latest = old[-1] if old else None
            records = tuple(r for r in records if r is not latest)
        entry = RetainedAnalysis(old[-1].name if old else (dict(result.region_metadata).get(result.spec.bindings[0][1], "Statistics")[:100]
                                       + (f" + {len(result.spec.bindings)-1} rows" if len(result.spec.bindings)>1 else "")),
                                 result, actor, actor, region_dtypes=request.region_dtypes,
                                 collection_key=old[-1].collection_key if old else None)
        self._archive = replace(self._archive, records=(*records, entry))
        self._archive_revision += 1
        retained = {r.result.run_id for r in self._archive.records}
        self._retained_requests = {k: v for k, v in self._retained_requests.items() if k in retained}
        self._restored_freshness = {k: v for k, v in self._restored_freshness.items() if k in retained}
        self._retained_requests[result.run_id] = request

    def _storage_identity(self, lease):
        if not hasattr(lease, "values"):
            return digest((lease.item.source_id, lease.item.kind, lease.item.points,
                           lease.item.extra_contours, lease.item.plane, lease.item.view))
        root = lease.values
        while isinstance(root.base, np.ndarray):
            root = root.base
        key = id(root)
        existing = self._storage_tokens.get(key)
        if existing is None or existing[0]() is not root:
            token = uuid4().hex
            def expired(ref, key=key):
                if self._storage_tokens.get(key, (None,))[0] is ref:
                    self._storage_tokens.pop(key, None)
            self._storage_tokens[key] = weakref.ref(root, expired), token
        return (self._storage_tokens[key][1], lease.values.shape, lease.values.dtype.str,
                lease.affine, lease.anchor_id, lease.semantics)

    def _numerical_stamp(self, captured):
        return tuple((self._storage_identity(b.region),
                      self._storage_identity(b.source) if b.source else None, resolved_scope(b)) for b in captured)

    def _numerically_current(self, request):
        try:
            return not self._closed and request.numerical_stamp == self._numerical_stamp(
                self.inputs.capture(request.bindings, self.limits, enforce_resources=False))
        except (ValueError, KeyError):
            return False

    def matching_result(self, bindings):
        self._assert_thread()
        key = selection_key(bindings)
        for entry in reversed(self._archive.records):
            if selection_key(requests_for(entry.result)) == key and self.freshness(entry.result.run_id) == "current":
                return entry.result
        return None

    def retain(self, result, user, name=None, export=None):
        self._assert_thread()
        if not isinstance(result, AnalysisResult):
            raise ValueError("Only a completed result can be retained")
        actor = Attribution.capture(user)
        old = next((r for r in self._archive.records if r.result.run_id == result.run_id), None)
        if old is not None and old.result.result_digest != result.result_digest:
            raise ValueError("Retained run identity/content collision")
        transient = self._results.get(result.run_id)
        encodings = transient[1].region_dtypes if transient else ()
        entry = old or RetainedAnalysis(name or result.finished_at + " · " + str(len(result.spec.bindings)) + " rows",
                                       result, actor, actor, region_dtypes=encodings)
        if name is not None:
            entry = replace(entry, name=name, last_edited_by=actor)
        if export is not None:
            entry = replace(entry, exports=(*entry.exports, export), last_edited_by=actor)
        records = tuple(entry if r.result.run_id == result.run_id else r for r in self._archive.records)
        archive = replace(self._archive, records=records if old else (*records, entry))
        self._archive = archive
        self._archive_revision += 1
        if result.run_id in self._results:
            self._retained_requests[result.run_id] = self._results[result.run_id][1]
        return entry

    def rename_retained(self, run_id, name, user):
        self._assert_thread()
        if not any(r.result.run_id == run_id for r in self._archive.records):
            raise KeyError(run_id)
        self._archive = replace(self._archive, records=tuple(
            replace(r, name=name, last_edited_by=Attribution.capture(user)) if r.result.run_id == run_id else r
            for r in self._archive.records))
        self._archive_revision += 1

    def remove_retained(self, run_id):
        self._assert_thread()
        self._archive = replace(self._archive, records=tuple(r for r in self._archive.records if r.result.run_id != run_id))
        self._retained_requests.pop(run_id, None)
        self._restored_freshness.pop(run_id, None)
        self._archive_revision += 1

    def save_preset(self, name, scope, axis, first, last, include_dimensions, user, *, include_distribution=False, histogram_bins=64, histogram_normalization="count", metric_ids=None, clinical_options=None):
        self._assert_thread()
        preset = AnalysisPreset("preset:" + uuid4().hex, name, scope, axis, first, last,
                                include_dimensions, Attribution.capture(user), include_distribution=include_distribution,
                                histogram_bins=histogram_bins, histogram_normalization=histogram_normalization, metric_ids=metric_ids, clinical_options=clinical_options)
        self._archive = replace(self._archive, presets=(*self._archive.presets, preset))
        self._archive_revision += 1
        return preset

    def remove_preset(self, preset_id):
        self._assert_thread()
        self._archive = replace(self._archive, presets=tuple(p for p in self._archive.presets if p.preset_id != preset_id))
        self._archive_revision += 1

    def _assert_thread(self):
        if get_ident() != self._thread:
            raise RuntimeError("Statistics service belongs to the application thread")

    @property
    def busy(self):
        return self._active is not None or self._pending is not None

    @property
    def accepts_run(self):
        """A replacement may queue as soon as cooperative cancellation starts."""
        return not self._closed and self._pending is None and (self._active is None or self._active.cancel.is_set())

    @property
    def cache_usage(self):
        return len(self._cache), self._cache_bytes

    @property
    def visible_run_id(self):
        self._assert_thread()
        if self._visible and self.freshness(self._visible) != "current":
            self._visible = None
        return self._visible

    def _stamp(self, captured):
        return (self._workspace_epoch, self._identity_epoch, self.inputs.revisions,
                tuple(binding.stamp for binding in captured))

    def _current(self, request):
        if self._closed:
            return False
        if request.new_snapshot:
            return (self._workspace_epoch, self._identity_epoch) == request.stamp[:2]
        try:
            return self._stamp(self.inputs.capture(
                request.bindings, self.limits, enforce_resources=False)) == request.stamp
        except (CalculationError, ValueError, KeyError):
            return False

    def submit(self, bindings, user, *, selection_generation=0, preview_of=None, new_snapshot=False):
        self._assert_thread()
        if self._closed:
            raise RuntimeError("statistics_closed")
        if not isinstance(user, UserIdentity) or type(selection_generation) is not int or selection_generation < 0:
            raise ValueError("invalid_analysis_context")
        # Interactive Run pins immutable owner leases now, before debounce or
        # later selection/calibration edits. No full-volume copies or scans.
        captured = self.inputs.capture(bindings, self.limits, enforce_resources=new_snapshot)
        if type(new_snapshot) is not bool or (new_snapshot and preview_of):
            raise ValueError("Invalid snapshot request")
        if new_snapshot and len(self._archive.records) >= 128:
            raise ValueError("Results is full. Close a result tab before running again.")
        if preview_of is not None and (self.freshness(preview_of) != "current"
                or selection_key(requests_for(self.result(preview_of)), inputs_only=True) != selection_key(bindings, inputs_only=True)):
            raise ValueError("Histogram editing requires the unchanged original inputs")
        matching = self.matching_result(bindings) if preview_of is None and not new_snapshot else None
        if matching is not None:
            self.detach_selection(selection_generation)
            self._visible = matching.run_id
            self._set_status(JobStatus(matching.run_id, "succeeded", 1.0, cache_hit=True))
            # Even an identical prior status must be delivered to a new selection.
            self._changes[matching.run_id] = self._statuses[matching.run_id]
            return matching.run_id
        request = _Request("run:" + uuid4().hex, bindings, self._stamp(captured), Attribution.capture(user),
                           selection_generation, self.clock() + self.DEBOUNCE_SECONDS,
                           tuple(dict.fromkeys((b.request.volume.region_key, b.region.values.dtype.str)
                                               for b in captured if hasattr(b.region, "values"))), self._numerical_stamp(captured), preview_of, new_snapshot)
        if self._pending:
            self.cancel(self._pending.run_id, reason="superseded")
        if self._active:
            self.cancel(self._active.request.run_id, reason="superseded")
        self._selection = selection_generation
        self._visible = None
        self._pending = request
        self._pending_capture = captured if new_snapshot else None
        self._set_status(JobStatus(request.run_id, "queued"))
        return request.run_id

    def apply_histogram_preview(self, preview_run_id, original_run_id, user):
        """Commit a completed verified preview atomically; keep prior versions by policy."""
        self._assert_thread()
        result, request, _ = self._results[preview_run_id]
        if request.preview_of != original_run_id or not self._current(request) or self.freshness(original_run_id) != "current":
            raise ValueError("Inputs changed; calculate a current result before editing its histogram")
        original = next((e for e in self._archive.records if e.result.run_id == original_run_id), None)
        if original is None:
            raise ValueError("The original Results entry has been removed")
        actor = Attribution.capture(user)
        key = original.collection_key or selection_key(requests_for(original.result))
        entry = RetainedAnalysis(original.name, result, actor, actor, region_dtypes=request.region_dtypes, collection_key=key)
        records = tuple(replace(e, collection_key=key) if e.result.run_id == original_run_id else e
                        for e in self._archive.records
                        if self._archive.keep_previous_versions or e.result.run_id != original_run_id)
        archive = replace(self._archive, records=(*records, entry))
        self._archive = archive
        self._archive_revision += 1
        self._retained_requests[result.run_id] = request
        if not self._archive.keep_previous_versions:
            self._retained_requests.pop(original_run_id, None)
            self._restored_freshness.pop(original_run_id, None)
        return result

    def _set_status(self, status):
        if self._statuses.get(status.run_id) == status:
            return
        self._statuses[status.run_id] = status
        self._changes[status.run_id] = status
        while len(self._statuses) > self.STATUS_ENTRIES:
            oldest = next(key for key, value in self._statuses.items()
                          if value.state in ("succeeded", "cancelled", "failed"))
            self.release(oldest)

    def status(self, run_id):
        self._assert_thread()
        return self._statuses[run_id]

    def result(self, run_id):
        self._assert_thread()
        retained = next((r.result for r in self._archive.records if r.result.run_id == run_id), None)
        if retained is not None:
            return retained
        return self._results[run_id][0]

    def freshness(self, run_id):
        self._assert_thread()
        if run_id in self._retained_requests:
            return "current" if self._numerically_current(self._retained_requests[run_id]) else "stale"
        if any(r.result.run_id == run_id for r in self._archive.records):
            return self._restored_freshness.get(run_id, "unverified")
        entry = self._results.get(run_id)
        return "unverified" if entry is None else ("current" if self._numerically_current(entry[1]) else "stale")

    def detach_selection(self, generation):
        self._assert_thread()
        self._selection = generation
        self._visible = None
        if self._active and not self._active.request.new_snapshot:
            self.cancel(self._active.request.run_id, reason="selection_changed")
        if self._pending and not self._pending.new_snapshot:
            self.cancel(self._pending.run_id, reason="selection_changed")

    def cancel(self, run_id, *, reason="cancelled"):
        self._assert_thread()
        if self._pending and self._pending.run_id == run_id:
            self._pending = None
            self._pending_capture = None
            self._set_status(JobStatus(run_id, "cancelled", reason=reason))
        elif self._active and self._active.request.run_id == run_id:
            self._active.cancel.set()
            self._set_status(replace(self.status(run_id), state="cancelling", reason=reason))

    def invalidate(self, *, identity=False, preserve_snapshots=False):
        self._assert_thread()
        if not preserve_snapshots or identity:
            self._workspace_epoch += 1
        if identity:
            self._identity_epoch += 1
        self._visible = None
        if self._pending and (identity or not preserve_snapshots or not self._pending.new_snapshot):
            self.cancel(self._pending.run_id, reason="stale_inputs")
        if self._active and (identity or not preserve_snapshots or not self._active.request.new_snapshot):
            self.cancel(self._active.request.run_id, reason="stale_inputs")
        self._cache.clear()
        self._cache_bytes = 0

    def release(self, run_id):
        self._assert_thread()
        if ((self._active and self._active.request.run_id == run_id) or
                (self._pending and self._pending.run_id == run_id)):
            raise ValueError("cancel_and_wait_before_release")
        entry = self._results.pop(run_id, None)
        if entry:
            self._history_bytes -= entry[2]
        self._statuses.pop(run_id, None)
        self._changes.pop(run_id, None)
        if self._visible == run_id:
            self._visible = None

    def _put_cache(self, key, payload):
        size = retained_bytes((key, payload)) + 512
        if size > self.CACHE_BYTES:
            return
        previous = self._cache.pop(key, None)
        if previous:
            self._cache_bytes -= previous[1]
        self._cache[key] = payload, size
        self._cache_bytes += size
        while len(self._cache) > self.CACHE_ENTRIES or self._cache_bytes > self.CACHE_BYTES:
            _, (_, removed) = self._cache.popitem(last=False)
            self._cache_bytes -= removed

    def poll(self):
        self._assert_thread()
        active = self._active
        if active:
            request = active.request
            if not self._current(request):
                self.cancel(request.run_id, reason="stale_inputs")
            try:
                value = active.progress.get_nowait()
                if self.status(request.run_id).state == "running":
                    self._set_status(replace(self.status(request.run_id), progress=min(value, .99)))
            except Empty:
                pass
            if active.future.done():
                try:
                    outcome, reason = active.future.result()
                    if reason == "cancelled":
                        raise CalculationCancelled()
                    if reason:
                        raise CalculationError(reason)
                    result, payload = outcome
                    if active.cancel.is_set() or not self._current(request) or (not request.new_snapshot and request.selection != self._selection):
                        raise CalculationCancelled()
                    size = retained_bytes((result, request)) + 512
                    if size > self.HISTORY_BYTES:
                        raise CalculationError("result_limit")
                    self._results[request.run_id] = result, request, size
                    self._history_bytes += size
                    while len(self._results) > self.HISTORY_ENTRIES or self._history_bytes > self.HISTORY_BYTES:
                        oldest = next(iter(self._results))
                        self.release(oldest)
                    collection_reason = None
                    reused = result.run_id != request.run_id
                    if request.preview_of:
                        pass  # transient preview; only explicit Apply edits the archive
                    elif reused:
                        self._retained_requests[result.run_id] = request
                    else:
                        try:
                            self._collect(result, request)
                        except ValueError:
                            if request.new_snapshot:
                                self._history_bytes -= self._results.pop(request.run_id)[2]
                                raise CalculationError('collection_full')
                            collection_reason = "collection_full"
                    if payload is not None:
                        self._put_cache(active.cache_key, payload)
                    self._visible = request.run_id
                    self._set_status(replace(self.status(request.run_id), state="succeeded", progress=1.0, reason=collection_reason,
                                             cache_hit=reused or self.status(request.run_id).cache_hit))
                except CalculationCancelled:
                    self._set_status(replace(self.status(request.run_id), state="cancelled",
                                             reason=self.status(request.run_id).reason or "cancelled"))
                except Exception as error:
                    cancelled = active.cancel.is_set() or not self._current(request)
                    self._set_status(replace(self.status(request.run_id),
                        state="cancelled" if cancelled else "failed",
                        reason=("stale_inputs" if cancelled else
                                error.reason if isinstance(error, CalculationError) else "calculation_failed")))
                self._active = None  # release after the worker has actually exited
        if self._pending and self._active is None and self.clock() >= self._pending.due:
            request, self._pending = self._pending, None
            captured, self._pending_capture = self._pending_capture, None
            if not self._current(request):
                self._set_status(JobStatus(request.run_id, "cancelled", reason="stale_inputs"))
            else:
                try:
                    if captured is None:
                        captured = self.inputs.capture(request.bindings, self.limits, compact_scopes=True)
                except (ValueError, KeyError) as error:
                    self._set_status(JobStatus(request.run_id, 'failed', reason=getattr(error, 'reason', str(error))))
                    changed = tuple(self._changes.values())
                    self._changes.clear()
                    return changed
                key = (request.stamp, digest(request.bindings), self.limits, __version__)
                cached = self._cache.get(key)
                if cached:
                    self._cache.move_to_end(key)
                cancel, queue = Event(), Queue(maxsize=1)
                last = [-float("inf")]
                def progress(value):
                    now = monotonic()
                    if now - last[0] < .1:
                        return
                    last[0] = now
                    try:
                        queue.get_nowait()
                    except Empty:
                        pass
                    try:
                        queue.put_nowait(value)
                    except Full:
                        pass
                self._set_status(JobStatus(request.run_id, "running", cache_hit=cached is not None))
                future = self._executor.submit(_worker, captured, request,
                    (self._workspace_epoch, self._identity_epoch), cached[0] if cached else None,
                    self.limits, cancel, progress, self.compute,
                    tuple(e for e in reversed(self._archive.records)
                          if (e.result.run_id == request.preview_of if request.preview_of else
                              selection_key(requests_for(e.result), inputs_only=True) == selection_key(request.bindings, inputs_only=True))))
                self._active = _Active(request, cancel, future, queue, key)
        changed = tuple(self._changes.values())
        self._changes.clear()
        return changed

    def close(self):
        """Detach delivery immediately; cooperative worker owns leases until exit."""
        self._assert_thread()
        if not self._closed:
            self.invalidate(identity=True)
            self._closed = True
            self._results.clear()
            self._history_bytes = 0
            self._executor.shutdown(wait=False, cancel_futures=True)
