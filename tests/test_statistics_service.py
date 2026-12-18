"""STAT-03 owner stability, bounded scheduling and adoption races."""
from dataclasses import FrozenInstanceError, asdict, replace
from threading import Event, get_ident
from time import monotonic, sleep
import json
import numpy as np
import pytest

from piriview.core.provenance import UserIdentity
from piriview.core.snapshots import immutable_array
from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.service import ImagingService
from piriview.imaging.file_models import FileSeriesDescriptor
from piriview.imaging.workspace import ImagingWorkspace
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.segmentation.service import SegmentationService
from piriview.quantification import CalculationError, Limits, VolumeSpec, calculate
from piriview.quantification.adapters import OwnerInputs
from piriview.quantification.runs import BindingRequest, HistogramSpec, canonical_bytes, digest
from piriview.quantification.service import StatisticsService

USER = UserIdentity("u", "First")


def owners():
    raw = np.arange(12, dtype=np.int16).reshape(2, 2, 3)
    frames = tuple(FrameGeometry((0., 0., float(z)), (1., 0., 0., 0., 1., 0.), (1., 1.), "frame") for z in range(2))
    image = LoadedImageDataset("image", "CT", "Original", raw, frame_geometries=frames)
    descriptor = FileSeriesDescriptor("image", "test.nii", "nifti", "Original", 2)
    imaging = ImagingService.from_workspace(ImagingWorkspace((descriptor,), (image,), ()))
    labels = np.ones(raw.shape, dtype=np.uint8)
    mask = LabelMap("seg", "", "Mask", labels, np.eye(4), "image", (SegmentLabel(1, "Region", (255, 0, 0)),), "native")
    segmentation = SegmentationService(USER)
    segmentation.commit((mask,), replace_workspace=True)
    return imaging, segmentation, raw, labels


def request(label=1, key="r", source=True):
    return (BindingRequest(VolumeSpec(key, label, "s" if source else None), "seg", "image" if source else None),)


@pytest.fixture
def service():
    imaging, segmentation, _, _ = owners()
    value = StatisticsService(OwnerInputs(imaging, segmentation))
    value.DEBOUNCE_SECONDS = 0
    yield value
    value.close()
    drain(value)


def drain(service, timeout=4):
    end = monotonic() + timeout
    changes = []
    while service.busy:
        changes.extend(service.poll())
        assert monotonic() < end, "worker did not acknowledge cancellation/completion"
        sleep(.002)
    return changes


def test_constructor_closes_writable_aliases_and_metadata_reuses_bytes():
    imaging, segmentation, raw, labels = owners()
    image = imaging.acquire_quantitative_snapshot("image", imaging.catalog_revision)
    mask = segmentation.acquire_quantitative_snapshot("seg", segmentation.revision, 1)
    raw[:] = 99
    labels[:] = 0
    assert image.values.flat[0] == 0 and mask.values.all()
    for array in (image.values, mask.values, segmentation.get("seg").affine):
        with pytest.raises(ValueError):
            array.flags.writeable = True
    before = segmentation.get("seg")
    assert replace(before, name="Renamed").values is before.values
    assert immutable_array(image.values) is image.values


def test_owner_lease_survives_real_edit_undo_redo_and_replacement():
    imaging, segmentation, _, _ = owners()
    lease = segmentation.acquire_quantitative_snapshot("seg", segmentation.revision, 1)
    segmentation.select(("seg", 1))
    segmentation.delete_segment(("seg", 1))
    assert lease.values.sum() == 12 and segmentation.get("seg").values.sum() == 0
    segmentation.history()
    assert segmentation.get("seg").values.sum() == 12
    segmentation.history(redo=True)
    segmentation.commit((), replace_workspace=True)
    imaging.clear()
    assert lease.values.sum() == 12


def test_capture_is_zero_copy_and_rejects_drafts_bad_revisions_and_source_guesses(service):
    captured = service.inputs.capture(request())
    assert np.shares_memory(captured[0].source.values, service.inputs.imaging.loaded_dataset("image").volume)
    assert np.shares_memory(captured[0].region.values, service.inputs.segmentation.get("seg").values)
    with pytest.raises(ValueError, match="stale_segmentation"):
        service.inputs.segmentation.acquire_quantitative_snapshot("seg", -1, 1)
    with pytest.raises(CalculationError, match="source_not_loaded"):
        service.inputs.capture((replace(request()[0], dataset_id="other"),))
    with pytest.raises(CalculationError, match="resource_limit"):
        service.inputs.capture(request(), Limits(max_input_bytes=10))
    with pytest.raises(CalculationError, match="duplicate_binding"):
        service.inputs.capture(request() * 2)
    with pytest.raises(CalculationError, match="binding_limit"):
        service.inputs.capture(request() * 257)


def test_complete_run_hashes_attribution_order_and_no_live_pointers(service):
    run = service.submit(request(), USER)
    drain(service)
    assert service.status(run).state == "succeeded"
    result = service.result(run)
    assert result.metrics[6].value == 5.5
    assert result.analysis_user.user_id == "u"
    assert result.input_token.spec_digest == result.spec.spec_digest
    assert result.spec.sources[0].content_fingerprint != result.spec.regions[0].geometry_fingerprint
    assert service.freshness(run) == "current" and service.visible_run_id == run
    json.dumps(asdict(result), allow_nan=False)
    assert len(result.result_digest) == 64
    with pytest.raises(FrozenInstanceError):
        result.run_id = "changed"
    assert b'NaN' not in canonical_bytes(result)


def test_digest_normalizes_negative_zero_rejects_nonfinite_and_preserves_order():
    assert digest({"b": -0.0, "a": 1}) == digest({"a": 1, "b": 0.0})
    assert digest((1, 2)) != digest((2, 1))
    with pytest.raises(ValueError):
        digest(float("nan"))


def test_reuse_preserves_original_run_and_analysis_user(service):
    calls = []
    def compute(*args, **kwargs):
        calls.append(get_ident())
        return calculate(*args, **kwargs)
    service.compute = compute
    first = service.submit(request(), USER)
    drain(service)
    second = service.submit(request(), UserIdentity("b", "Second"))
    drain(service)
    a, b = service.result(first), service.result(second)
    assert len(calls) == 1 and calls[0] != get_ident()
    assert service.status(second).cache_hit
    assert a is b and first == second
    assert a.result_digest == b.result_digest
    assert b.analysis_user.username == "First"
    assert a.metrics[0] is b.metrics[0]
    assert service.cache_usage[0] == 1


def test_histogram_uses_same_snapshot_and_is_reused_by_numerical_cache(service):
    binding = replace(request()[0], histogram=HistogramSpec(bin_count=4))
    first = service.submit((binding,), USER)
    drain(service)
    second = service.submit((binding,), USER)
    drain(service)
    a, b = service.result(first), service.result(second)
    assert a.spec.histogram == HistogramSpec(bin_count=4)
    assert a.histograms[0].finite_count == 12
    assert sum(a.histograms[0].counts) == 12
    assert service.status(second).cache_hit
    assert a.histograms[0] is b.histograms[0]


def test_first_palette_histogram_rejects_multi_region_request(service):
    first = replace(request()[0], histogram=HistogramSpec())
    second = replace(request(key="another")[0], histogram=HistogramSpec())
    with pytest.raises(CalculationError, match="histogram_comparison_requires_shared_bins"):
        service.submit((first, second), USER)


def test_debounce_coalesces_without_pinning_pending(service):
    now = [0.]
    service.clock = lambda: now[0]
    service.DEBOUNCE_SECONDS = .2
    first = service.submit(request(), USER)
    now[0] = .15
    second = service.submit(request(), USER)
    now[0] = .3
    service.poll()
    assert service.status(first).state == "cancelled"
    assert service.status(second).state == "queued"
    assert not any(hasattr(v, "values") for v in vars(service._pending).values())
    now[0] = .36
    drain(service)
    assert service.status(second).state == "succeeded"


def test_cancel_is_nonterminal_until_worker_exit_and_only_latest_pending_runs(service):
    entered, exit_worker = Event(), Event()
    calls = []
    def compute(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert exit_worker.wait(3)
        return calculate(*args, **kwargs)
    service.compute = compute
    first = service.submit(request(), USER)
    service.poll()
    assert entered.wait(2)
    second = service.submit(request(), USER)
    third = service.submit(request(), USER)
    service.poll()
    assert service.status(first).state == "cancelling"
    assert service.status(second).state == "cancelled"
    assert service.status(third).state == "queued" and len(calls) == 1
    with pytest.raises(ValueError, match="wait"):
        service.release(first)
    exit_worker.set()
    drain(service)
    assert service.status(first).state == "cancelled"
    assert service.status(third).state == "succeeded" and len(calls) == 2


@pytest.mark.parametrize("mutation", ["edit", "undo", "redo", "catalog", "alignment", "workspace", "identity", "selection", "close"])
def test_late_success_never_adopted_after_invalidation(service, mutation):
    computed, exit_worker = Event(), Event()
    seg = service.inputs.segmentation
    if mutation in ("undo", "redo"):
        seg.select(("seg", 1))
        seg.update_label(("seg", 1), name="Changed")
        if mutation == "redo":
            seg.history()
    def compute(*args, **kwargs):
        result = calculate(*args, **kwargs)
        computed.set()
        assert exit_worker.wait(3)
        return result  # deliberately ignore cancellation after numerical completion
    service.compute = compute
    run = service.submit(request(), USER)
    service.poll()
    assert computed.wait(2)
    if mutation == "edit":
        seg.update_label(("seg", 1), name="Edited")
    elif mutation in ("undo", "redo"):
        seg.history(redo=mutation == "redo")
    elif mutation == "catalog":
        service.inputs.imaging.clear()
    elif mutation == "alignment":
        service.inputs.imaging.adopt_workspace(service.inputs.imaging)
    elif mutation in ("workspace", "identity"):
        service.invalidate(identity=mutation == "identity")
    elif mutation == "selection":
        service.detach_selection(1)
    else:
        service.close()
    exit_worker.set()
    drain(service)
    assert service.status(run).state == "cancelled"
    assert service.visible_run_id is None
    with pytest.raises(KeyError):
        service.result(run)
    assert service.cache_usage == (0, 0)


def test_historical_result_stays_immutable_but_freshness_changes(service):
    run = service.submit(request(), USER)
    drain(service)
    result = service.result(run)
    before = result.result_digest
    service.inputs.segmentation.update_label(("seg", 1), name="New name")
    assert service.freshness(run) == "current" and service.visible_run_id == run
    assert service.result(run).result_digest == before
    service.release(run)
    assert service.freshness(run) == "current"  # durable collection survives transient release


def test_cache_and_history_count_and_byte_eviction(service):
    service.CACHE_ENTRIES = service.HISTORY_ENTRIES = 2
    for index in range(4):
        run = service.submit(request(key=f"r{index}"), USER)
        drain(service)
    assert service.cache_usage[0] == 2 and len(service._results) == 2
    service.CACHE_BYTES = 1
    run = service.submit(request(key="new"), USER)
    drain(service)
    assert service.status(run).state == "succeeded"
    assert service.cache_usage[0] == 2  # oversized new entry is bypassed
    service.invalidate()
    assert service.cache_usage == (0, 0)


def test_failed_request_preserves_previous_result_and_never_caches(service):
    first = service.submit(request(), USER)
    drain(service)
    original = service.result(first)
    def fail(*args, **kwargs):
        raise MemoryError()
    service.compute = fail
    run = service.submit(request(key="different"), USER)
    drain(service)
    assert service.status(run).state == "failed"
    assert service.result(first) is original and service.cache_usage[0] == 1


def test_serial_multiple_labels_and_geometry_only(service):
    seg = service.inputs.segmentation
    item = seg.get("seg")
    seg.commit((replace(item, labels=item.labels + (SegmentLabel(2, "Empty", (0, 0, 255)),)),), replace_workspace=True)
    bindings = request(source=False) + request(2, "empty", source=False)
    run = service.submit(bindings, USER)
    drain(service)
    result = service.result(run)
    assert not result.spec.sources
    assert [m.value for m in result.metrics if m.metric_id == "region_count"] == [12, 0]
    assert all(m.reason == "no_source" for m in result.metrics if m.metric_id == "mean")


def test_worker_progress_is_coalesced_and_throttled(service):
    entered, finish = Event(), Event()
    def compute(spec, inputs, cancel, progress, **kwargs):
        for i in range(10000):
            progress(.1 + i / 20000)
        entered.set()
        assert finish.wait(3)
        return calculate(spec, inputs, cancel, limits=kwargs["limits"])
    service.compute = compute
    run = service.submit(request(), USER)
    service.poll()
    assert entered.wait(2)
    assert service._active.progress.qsize() == 1
    changes = service.poll()
    assert len(changes) == 1 and changes[0].progress == .1
    assert not service.poll()
    finish.set()
    drain(service)
    assert service.status(run).progress == 1


def test_actual_chunked_calculation_cancels_and_releases_owner_leases(record_property):
    import weakref
    import gc
    imaging, segmentation, _, _ = owners()
    values = np.ones((32, 256, 256), dtype=np.uint8)
    mask = replace(segmentation.get("seg"), values=values)
    segmentation.commit((), replace_workspace=True)
    segmentation.commit((mask,), replace_workspace=True)
    lease_ref = weakref.ref(segmentation.get("seg").values)
    service = StatisticsService(OwnerInputs(imaging, segmentation), limits=Limits(chunk_positions=64))
    service.DEBOUNCE_SECONDS = 0
    run = service.submit(request(source=False), USER)
    service.poll()
    start = monotonic()
    service.cancel(run)
    drain(service)
    cancelled_after = monotonic() - start
    assert service.status(run).state == "cancelled"
    assert cancelled_after < 1.0
    record_property("cancellation_seconds", cancelled_after)
    assert service.visible_run_id is None
    assert not service.busy
    cleanup_start = monotonic()
    segmentation.commit((), replace_workspace=True)
    del mask
    # Full cyclic GC includes unrelated Python/Qt objects accumulated by the
    # suite. It is a lease-lifetime check, not worker cancellation latency.
    gc.collect()
    assert lease_ref() is None
    record_property("lease_cleanup_seconds", monotonic()-cleanup_start)
    service.close()


def test_completed_but_undelivered_future_is_rechecked(service):
    run = service.submit(request(), USER)
    service.poll()
    service._active.future.result(timeout=3)
    service.inputs.segmentation.update_label(("seg", 1), name="After completion")
    drain(service)
    assert service.status(run).state == "cancelled"
    assert service.visible_run_id is None


def test_capture_blocks_mutable_replacement_instead_of_trusting_readonly_flags(service):
    image = service.inputs.imaging.loaded_dataset("image")
    replacement = image.volume.copy()
    replacement.flags.writeable = False
    image.volume = replacement
    with pytest.raises(CalculationError, match="not_immutable"):
        service.submit(request(), USER)


def test_retained_status_count_is_bounded(service):
    service.DEBOUNCE_SECONDS = 60
    for _ in range(100):
        latest = service.submit(request(), USER)
    assert len(service._statuses) <= service.STATUS_ENTRIES
    assert service.status(latest).state == "queued"
    service.cancel(latest)


def test_geometry_change_invalidates_fingerprints_and_numerical_cache(service):
    first = service.submit(request(source=False), USER)
    drain(service)
    seg = service.inputs.segmentation
    item = seg.get("seg")
    staged = SegmentationService(USER)
    staged.commit((replace(item, affine=np.diag([2., 2., 2., 1.])),), replace_workspace=True)
    seg.adopt_workspace(staged)
    second = service.submit(request(source=False), USER)
    drain(service)
    a, b = service.result(first), service.result(second)
    assert not service.status(second).cache_hit
    assert a.spec.regions[0].geometry_fingerprint != b.spec.regions[0].geometry_fingerprint
    assert next(m.value for m in b.metrics if m.metric_id == "volume_mm3") == pytest.approx(96)


def test_core_and_service_imports_never_import_qt_or_owner_modules():
    import subprocess
    import sys
    code = "import sys; import piriview.quantification.service; assert not any(k.startswith(('PySide6', 'piriview.ui', 'piriview.imaging', 'piriview.segmentation', 'piriview.project')) for k in sys.modules)"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_native_grid_mismatch_is_fatal_without_caching(service):
    seg = service.inputs.segmentation
    staged = SegmentationService(USER)
    staged.commit((replace(seg.get("seg"), affine=np.diag([2., 1., 1., 1.])),), replace_workspace=True)
    seg.adopt_workspace(staged)
    run = service.submit(request(), USER)
    drain(service)
    assert service.status(run).state == "failed"
    assert service.status(run).reason == "grid_mismatch"
    assert service.cache_usage == (0, 0)


def test_envelope_json_contains_verifiable_digests_and_refuses_mutable_fields(service):
    run = service.submit(request(), USER)
    drain(service)
    result = service.result(run)
    payload = result.to_dict()
    claimed = payload.pop("result_digest")
    assert digest(payload) == claimed
    spec = payload["spec"]
    claimed = spec.pop("spec_digest")
    spec.pop("spec_id")
    assert digest(spec) == claimed
    with pytest.raises(ValueError, match="immutable"):
        replace(result, warnings=[])


def test_lease_isolates_array_metadata_and_counts_shared_backing_once(service):
    snapshot = service.inputs.capture(request())[0]
    original = service.inputs.imaging.loaded_dataset("image").volume
    original.shape = (1, 2, 6)
    assert snapshot.source.values.shape == (2, 2, 3)
    assert snapshot.source.values.flat[-1] == 11
    original.shape = (2, 2, 3)
    # Two analyses of one immutable mask must not charge its storage twice.
    bindings = request(source=False) + (replace(request(source=False)[0], volume=VolumeSpec("alias", 1)),)
    captured = service.inputs.capture(bindings, Limits(max_input_bytes=12))
    assert len(captured) == 2 and captured[0].region.storage_key == captured[1].region.storage_key


def test_owner_semantics_are_explicit_and_semantics_changes_invalidate(service):
    from piriview.core.quantities import ValueSemantics
    image = service.inputs.imaging.loaded_dataset("image")
    first = service.submit(request(), USER)
    drain(service)
    image.value_semantics = ValueSemantics("attenuation", "HU", "HU", ("Explicit test calibration",))
    assert service.freshness(first) == "stale"
    with pytest.raises(CalculationError, match="semantics"):
        service.submit(request(), USER)
    binding = replace(request()[0], volume=replace(request()[0].volume, semantics=image.value_semantics))
    second = service.submit((binding,), USER)
    drain(service)
    assert not service.status(second).cache_hit
    assert next(m.unit_code for m in service.result(second).metrics if m.metric_id == "mean") == "HU"


def test_preview_redraw_shares_draft_storage_but_statistics_uses_committed(service):
    from piriview.segmentation.models import LabelMapPreview
    from types import SimpleNamespace
    seg = service.inputs.segmentation
    item = seg.get("seg")
    draft = item.values.copy()
    seg._stroke = SimpleNamespace(identity=("seg", 1), values=draft, cancel_event=None)
    preview = seg.display_map(item)
    assert isinstance(preview, LabelMapPreview)
    assert np.shares_memory(preview.values, draft)
    draft[:] = 0
    assert not preview.values.any()
    assert service.inputs.capture(request())[0].region.values.all()
    seg._stroke = None


def test_effect_result_is_frozen_on_worker_and_adopted_without_copy():
    from piriview.segmentation.effects import EffectResult
    pixels = np.ones((1, 2, 3), dtype=np.uint8)
    result = EffectResult(pixels, np.arange(6, dtype=np.int64), 6)
    pixels[:] = 0
    assert result.values.all()
    imaging, seg, _, _ = owners()
    item = replace(seg.get("seg"), values=result.values)
    assert item.values is result.values


def test_close_without_gui_drain_does_not_retain_arrays_in_future_tracebacks(service):
    import gc
    import weakref
    from piriview.quantification import CalculationCancelled
    entered, finish = Event(), Event()
    references = []
    def compute(spec, inputs, *args, **kwargs):
        references.append(weakref.ref(inputs.labels))
        entered.set()
        assert finish.wait(3)
        raise CalculationCancelled()
    service.compute = compute
    service.submit(request(), USER)
    service.poll()
    assert entered.wait(2)
    active = service._active
    service.close()
    finish.set()
    assert active.future.result(timeout=3) == (None, "cancelled")
    service._executor.shutdown(wait=True)
    gc.collect()
    assert active.future.exception() is None and references[0]() is None


def test_queued_cancellation_is_delivered_even_without_an_active_worker(service):
    service.DEBOUNCE_SECONDS = 60
    run = service.submit(request(), USER)
    assert service.poll()[0].state == "queued"
    service.cancel(run)
    changes = service.poll()
    assert [(s.run_id, s.state) for s in changes] == [(run, "cancelled")]
    assert not service.poll()


def test_running_job_never_reports_completion_before_result_adoption(service):
    entered, finish = Event(), Event()
    def compute(spec, inputs, cancel, progress, **kwargs):
        progress(1.)
        entered.set()
        assert finish.wait(3)
        return calculate(spec, inputs, cancel, limits=kwargs['limits'])
    service.compute=compute
    run=service.submit(request(),USER)
    service.poll()
    try:
        assert entered.wait(2)
        service.poll()
        assert service.status(run).state=='running'
        assert service.status(run).progress==.99
    finally:
        finish.set()
    drain(service)
    assert service.status(run).state=='succeeded'
    assert service.status(run).progress==1.
