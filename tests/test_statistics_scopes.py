"""STAT-05: native slicing, exact aggregates, physical area and immutable ROI runs."""
from dataclasses import replace
from threading import Event
import math
import numpy as np
import pytest

from piriview.app.statistics import measurement_binding
from piriview.core.slab import SlabSettings
from piriview.measurements.models import RoiAnnotation, MeasurementView, MeasurementDisplay
from piriview.measurements.service import MeasurementService
from piriview.measurements.recall import geometry_for_view
from piriview.quantification.adapters import OwnerInputs
from piriview.quantification.models import CalculationError, Limits, MetricRequest, VolumeSpec
from piriview.quantification.registry import SCOPED_METRICS
from piriview.quantification.runs import BindingRequest, Scope, digest
from piriview.quantification.scopes import calculate_binding
from piriview.quantification.service import StatisticsService
from test_statistics_service import owners, USER, drain
from test_rois import roi_controller, roi
from test_measurement_interactions import oblique_ruler


def scoped_request(kind, axis, indices, source=True):
    scope = Scope("test-scope", kind, axis, indices)
    spec = VolumeSpec("r", 1, "s" if source else None, scope_id=scope.scope_id,
                      metrics=tuple(MetricRequest(k) for k in SCOPED_METRICS))
    return BindingRequest(spec, "seg", "image" if source else None, scope=scope)


@pytest.mark.parametrize("axis,indices,expected,area", [
    ("z", (1,), list(range(6, 12)), 6),
    ("y", (1,), [3, 4, 5, 9, 10, 11], 6),
    ("x", (1,), [1, 4, 7, 10], 4),
])
def test_native_slices_use_correct_array_axis_and_preserve_original_source_grid(axis, indices, expected, area):
    imaging, segmentation, _, _ = owners()
    service = StatisticsService(OwnerInputs(imaging, segmentation))
    service.DEBOUNCE_SECONDS = 0
    try:
        request = scoped_request("native_slice", axis, indices)
        run = service.submit((request,), USER)
        drain(service)
        assert service.status(run).state == "succeeded", service.status(run)
        result = service.result(run)
        rows = {m.metric_id: m for m in result.metrics}
        assert rows["mean"].value == pytest.approx(sum(expected)/len(expected))
        assert rows["median"].value == pytest.approx(float(np.median(expected)))
        assert rows["variance_population"].value == pytest.approx(float(np.var(expected)))
        assert rows["area_mm2"].value == area
        assert rows["region_count"].unit_code == "pixel"
        assert rows["volume_mm3"].reason == "not_applicable_to_scope"
        assert result.spec.sources[0].grid.shape_zyx == (2, 2, 3)
        assert result.spec.scopes[0].indices == indices
        assert result.spec.scopes[0].row_step_mm is not None
        assert len(result.result_digest) == 64
    finally:
        service.close()
        drain(service)


def test_native_slice_and_whole_volume_stream_past_legacy_position_gate():
    imaging, segmentation, _, _ = owners()
    service = StatisticsService(OwnerInputs(imaging, segmentation), limits=Limits(max_positions=3, chunk_positions=2))
    service.DEBOUNCE_SECONDS = 0
    try:
        for request in (scoped_request("native_slice", "z", (0,)),
                        BindingRequest(VolumeSpec("r", 1, "s"), "seg", "image")):
            run = service.submit((request,), USER)
            drain(service)
            assert service.status(run).state == "succeeded", service.status(run)
            assert service.result(run).metrics[0].value > 0
    finally:
        service.close()
        drain(service)


def test_native_slice_compacts_worker_lease_before_input_budget():
    imaging, segmentation, _, _ = owners()
    # Full owner buffers total 36 bytes; one axial plane totals 18 bytes.
    service = StatisticsService(OwnerInputs(imaging, segmentation),
                                limits=Limits(max_input_bytes=20, chunk_positions=2))
    service.DEBOUNCE_SECONDS = 0
    try:
        run = service.submit((scoped_request("native_slice", "z", (0,)),), USER)
        drain(service)
        assert service.status(run).state == "succeeded", service.status(run)
        result = service.result(run)
        assert result.spec.sources[0].grid.shape_zyx == (2, 2, 3)
        assert next(item.value for item in result.metrics if item.metric_id == "mean") == pytest.approx(2.5)
    finally:
        service.close()
        drain(service)


def test_whole_volume_default_owner_lease_budget_covers_large_loaded_cases():
    assert Limits().max_input_bytes == 8 * 1024**3


@pytest.mark.parametrize("axis,area", [("z", 6.), ("y", math.sqrt(68.)), ("x", 12.)])
def test_full_affine_area_including_shear_and_reflection(axis, area):
    imaging, segmentation, _, _ = owners()
    affine = np.array([[0, -3, 1, 50], [2, 0, 0, -20], [0, 0, -4, 13], [0, 0, 0, 1.]], float)
    mask = replace(segmentation.get("seg"), affine=affine)
    segmentation.commit((mask,), replace_workspace=True)
    request = scoped_request("native_slice", axis, (0,), source=False)
    binding = OwnerInputs(imaging, segmentation).capture((request,))[0]
    result, _ = calculate_binding(binding, lambda: False, None, limits=Limits())
    assert result.metric("area_mm2").value == pytest.approx(result.metric("region_count").value*area)
    assert result.metric("mean").reason == "no_source"


def test_stack_aggregate_is_not_mean_of_slice_means():
    imaging, segmentation, _, _ = owners()
    mask = segmentation.get("seg")
    labels = np.zeros(mask.values.shape, np.uint8)
    labels[0, 0, 0] = 1
    labels[1, 0, :] = 1
    segmentation.commit((replace(mask, values=labels),), replace_workspace=True)
    request = scoped_request("native_stack", "z", (0, 1))
    binding = OwnerInputs(imaging, segmentation).capture((request,))[0]
    result, _ = calculate_binding(binding, None, None, limits=Limits())
    # Original values are [0,6,7,8], not the two per-slice means [0,7].
    assert result.metric("mean").value == 5.25
    assert result.metric("median").value == 6.5
    assert result.metric("volume_mm3").value == 4.
    assert result.metric("area_mm2").reason == "not_applicable_to_scope"
    assert result.metric("region_count").unit_code == "voxel"


@pytest.mark.parametrize("indices", [(), (1, 0), (1, 1), (0, 2), (-1,), (True,)])
def test_invalid_scope_indices_fail_closed(indices):
    with pytest.raises(ValueError):
        Scope("s", "native_stack", "z", indices)


def test_grid_mismatch_is_checked_before_cropping():
    imaging, segmentation, _, _ = owners()
    mask = segmentation.get("seg")
    affine = np.eye(4)
    affine[0, 0] += 1e-3
    segmentation.commit((replace(mask, affine=affine),), replace_workspace=True)
    service = StatisticsService(OwnerInputs(imaging, segmentation))
    service.DEBOUNCE_SECONDS = 0
    try:
        run = service.submit((scoped_request("native_slice", "x", (0,)),), USER)
        drain(service)
        assert service.status(run).reason == "grid_mismatch"
    finally:
        service.close()


@pytest.mark.parametrize("kind", ["circle", "ellipse", "polygon", "freehand"])
@pytest.mark.parametrize("mode", ["Off", "MIP", "MinIP", "Average"])
def test_saved_roi_matches_legacy_statistics_and_retains_sampling_provenance(roi_controller, kind, mode):
    c = roi_controller
    c.set_slab(0, SlabSettings(mode, 9.))
    item = roi(c, kind, end=(12, 20) if kind == "circle" else (16, 20))
    old = c.measurement_tools.statistics.get(item)
    before = c.navigation.workspace_snapshot()
    c.statistics.DEBOUNCE_SECONDS = 0
    try:
        run = c.statistics.submit(c.statistics_measurement_binding(item.annotation_id), USER)
        drain(c.statistics)
        assert c.statistics.status(run).state == "succeeded", c.statistics.status(run)
        result = c.statistics.result(run)
        rows = {m.metric_id: m for m in result.metrics}
        assert rows["area_mm2"].value == pytest.approx(old.area_mm2, rel=1e-12)
        assert rows["region_count"].value == old.count
        assert rows["finite_count"].value == old.finite_count
        assert rows["mean"].value == pytest.approx(old.mean)
        assert rows["sd_population"].value == pytest.approx(old.standard_deviation)
        assert rows["minimum"].value == old.minimum
        assert rows["maximum"].value == old.maximum
        assert rows["volume_mm3"].value is None
        assert result.spec.scopes[0].measurement_view == item.view
        assert result.spec.scopes[0].slab_mode == mode
        assert result.spec.regions[0].measurement_id == item.annotation_id
        assert result.spec.regions[0].label_value is None
        assert c.navigation.workspace_snapshot() == before
        assert c.measurements.get(item.annotation_id) == item
        second = c.statistics.submit(c.statistics_measurement_binding(item.annotation_id), USER)
        drain(c.statistics)
        assert c.statistics.status(second).cache_hit
        assert c.statistics.result(second).metrics == result.metrics
    finally:
        c.statistics.close()


def test_roi_nonfinite_samples_are_not_geometric_missing_coverage():
    imaging, segmentation, _, _ = owners()
    dataset = imaging.loaded_dataset("image")
    # Construct a new immutable owner state with covered NaN/Inf values.
    from piriview.imaging.workspace import ImagingWorkspace
    from piriview.imaging.service import ImagingService
    values = np.arange(12, dtype=float).reshape(2, 2, 3)
    values[0, 0, 0], values[0, 0, 1] = np.nan, np.inf
    image = replace(dataset, volume=values)
    imaging = ImagingService.from_workspace(ImagingWorkspace(imaging.series(), (image,), ()))
    plane = geometry_for_view(image, MeasurementView("axial", 0))
    points = tuple(plane.geometry.patient_point(y, x) for y, x in ((0, 0), (0, 2), (1, 2), (1, 0)))
    item = RoiAnnotation("roi", "image", "Test ROI", plane, points,
                         view=MeasurementView("axial", 0, display=MeasurementDisplay()))
    measurements = MeasurementService(USER)
    measurements.put(item)
    binding = OwnerInputs(imaging, segmentation, measurements).capture(measurement_binding(imaging, measurements, "roi"))[0]
    result, _ = calculate_binding(binding, None, None, limits=Limits())
    assert result.metric("region_count").value == 6
    assert result.metric("excluded_count").value == 2
    assert result.metric("out_of_coverage_count").value == 0
    assert result.metric("mean").value == 3.5


@pytest.mark.parametrize("mode", ["Off", "MIP", "MinIP", "Average"])
def test_saved_oblique_roi_keeps_existing_sampling_and_explicit_coverage(oblique_ruler, mode):
    c, ruler = oblique_ruler
    c.set_slab(0, SlabSettings(mode, 3.))
    target = c.measurement_tools.target(0)
    centre = tuple((n-1)/2 for n in target.plane.shape)
    item = roi(c, "circle", start=centre, end=(centre[0]+2, centre[1]))
    old = c.measurement_tools.statistics.get(item)
    bindings = c.statistics_measurement_binding(item.annotation_id)
    c.statistics.DEBOUNCE_SECONDS = 0
    try:
        run = c.statistics.submit(bindings, USER)
        drain(c.statistics)
        assert c.statistics.status(run).state == "succeeded", c.statistics.status(run)
        result = c.statistics.result(run)
        rows = {m.metric_id: m for m in result.metrics}
        assert rows["out_of_coverage_count"].value == 0
        assert rows["mean"].value == old.mean
        assert rows["area_mm2"].value == pytest.approx(old.area_mm2, rel=1e-12)
        assert result.spec.scopes[0].sampling_method == "saved_oblique_linear_v1"
        assert result.spec.sampling_policy == "per_scope"
    finally:
        c.statistics.close()


def test_oblique_outside_pixels_are_counted_without_guessing_from_nan(oblique_ruler):
    c, _ = oblique_ruler
    target = c.measurement_tools.target(0)
    plane = target.plane
    points = tuple(plane.geometry.patient_point(y, x) for y, x in
                   ((0, 0), (0, plane.shape[1]-1), (plane.shape[0]-1, plane.shape[1]-1), (plane.shape[0]-1, 0)))
    item = RoiAnnotation("outside", target.source_id, "Wide ROI", plane, points, view=target.view)
    c.measurements.put(item)
    binding = c.statistics.inputs.capture(c.statistics_measurement_binding(item.annotation_id))[0]
    result, _ = calculate_binding(binding, None, None, limits=Limits())
    assert result.metric("out_of_coverage_count").value > 0
    assert result.metric("excluded_count").value == 0  # all covered original values are zero
    assert result.metric("mean").reason == "incomplete_coverage"
    assert result.metric("area_mm2").value > 0
    assert result.metric("sample_count").value + result.metric("out_of_coverage_count").value == result.metric("region_count").value


def test_roi_edit_during_computation_discards_late_result(roi_controller):
    c = roi_controller
    item = roi(c)
    entered, finish = Event(), Event()
    original = c.statistics.compute
    def compute(*args, **kwargs):
        entered.set()
        assert finish.wait(4)
        return original(*args, **kwargs)
    c.statistics.compute = compute
    c.statistics.DEBOUNCE_SECONDS = 0
    try:
        request = c.statistics_measurement_binding(item.annotation_id)
        capture = c.statistics.inputs.capture(request)[0]
        run = c.statistics.submit(request, USER)
        c.statistics.poll()
        assert entered.wait(3)
        c.measurements.put(replace(item, name="Changed"))
        c.statistics.poll()
        assert c.statistics.status(run).state == "cancelling"
        assert capture.region.item == item
        finish.set()
        drain(c.statistics)
        assert c.statistics.status(run).state == "cancelled"
        assert c.statistics.visible_run_id is None
    finally:
        finish.set()
        c.statistics.close()
        drain(c.statistics)


def test_roi_resource_limit_fails_before_sampling(roi_controller):
    c = roi_controller
    item = roi(c)
    binding = c.statistics.inputs.capture(c.statistics_measurement_binding(item.annotation_id))[0]
    with pytest.raises(CalculationError, match="resource_limit"):
        calculate_binding(binding, None, None, limits=Limits(max_work_bytes=1000))


def test_scope_changes_digest_and_rejects_duplicate_scope_identity():
    imaging, segmentation, _, _ = owners()
    a = scoped_request("native_slice", "z", (0,))
    b = replace(a, volume=replace(a.volume, region_key="other"), scope=Scope("test-scope", "native_slice", "z", (1,)))
    assert digest(a) != digest(b)
    with pytest.raises(CalculationError, match="ambiguous_scope_id"):
        OwnerInputs(imaging, segmentation).capture((a, b))


@pytest.mark.parametrize("orientation", ["coronal", "sagittal"])
def test_saved_reformatted_roi_matches_original_native_pixels(roi_controller, orientation):
    c = roi_controller
    c.set_orientation(0, orientation)
    item = roi(c, "circle", start=(8, 12), end=(8, 14))
    legacy = c.measurement_tools.statistics.get(item)
    capture = c.statistics.inputs.capture(c.statistics_measurement_binding(item.annotation_id))[0]
    result, _ = calculate_binding(capture, None, None, limits=Limits())
    assert result.metric("mean").value == pytest.approx(legacy.mean)
    assert result.metric("area_mm2").value == legacy.area_mm2
    assert result.metric("out_of_coverage_count").value == 0


def test_oblique_ramp_has_independent_analytic_original_coordinate_values(roi_controller):
    from piriview.app.oblique import ObliqueWorkspace
    from piriview.measurements.roi import rasterize
    c = roi_controller
    plan = ObliqueWorkspace(c, 0)
    plan.set_angles((15., -10., 12.))
    plan.commit(0, 0)
    target = c.measurement_tools.target(0)
    middle = tuple((n-1)/2 for n in target.plane.shape)
    item = roi(c, "circle", start=middle, end=(middle[0], middle[1]+1.5))
    dataset = c.imaging.loaded_dataset(item.source_id)
    region, mask = rasterize(item)
    samples = []
    for y, x in zip(*np.nonzero(mask)):
        point = item.plane.geometry.patient_point(y+region[0].start, x+region[1].start)
        z_index, y_index, x_index = dataset.mpr_geometry.voxel_coordinates(point)
        samples.append(x_index + 10*y_index + 100*z_index)
    capture = c.statistics.inputs.capture(c.statistics_measurement_binding(item.annotation_id))[0]
    result, _ = calculate_binding(capture, None, None, limits=Limits())
    assert result.metric("out_of_coverage_count").value == 0
    assert result.metric("mean").value == pytest.approx(sum(samples)/len(samples), rel=1e-6)
    assert result.metric("median").value == pytest.approx(float(np.median(samples)), rel=1e-6)


def test_roi_cancellation_and_deleted_record_fail_closed(roi_controller):
    from piriview.quantification.models import CalculationCancelled
    c = roi_controller
    item = roi(c)
    requests = c.statistics_measurement_binding(item.annotation_id)
    capture = c.statistics.inputs.capture(requests)[0]
    with pytest.raises(CalculationCancelled):
        calculate_binding(capture, lambda: True, None, limits=Limits())
    c.measurements.delete(item.annotation_id)
    with pytest.raises(CalculationError):
        c.statistics.inputs.capture(requests)
    # The old immutable geometry remains valid as a historical computation input.
    assert capture.region.item == item
