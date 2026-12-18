"""Independent expected values and fail-closed native statistics boundaries."""
from dataclasses import FrozenInstanceError, asdict, replace
from fractions import Fraction
import json
import math
import subprocess
import sys
import numpy as np
import pytest
from piriview.core.quantities import ValueSemantics
from piriview.quantification import (
    CalculationCancelled, CalculationError, Grid, Limits, MetricRequest,
    VolumeInputs, VolumeSpec, calculate, validate,
)
from piriview.quantification.registry import BASIC_METRICS, definitions, resolve

AFFINE = (0., -3., 0., 10., 2., 0., 0., 20., 0., 0., 4., 30., 0., 0., 0., 1.)


def fixture(values=(1, 2, 3, 4, np.nan, np.inf), labels=None, affine=AFFINE):
    source = np.array(values, dtype=np.float64).reshape(1, 1, -1)
    labels = np.ones_like(source, dtype=np.int64) if labels is None else np.array(labels, dtype=np.int64).reshape(source.shape)
    grid = Grid(source.shape, affine)
    spec = VolumeSpec("region-A", 1, "source-A")
    return spec, VolumeInputs(labels, grid, source, grid, "source-A")


def numbers(result):
    return {m.metric_id: m.value for m in result.metrics}


@pytest.mark.parametrize("chunk", [1, 2, 3, 262144])
def test_hand_computed_nonfinite_fixture(chunk):
    spec, inputs = fixture()
    result = calculate(spec, inputs, limits=Limits(chunk_positions=chunk))
    assert numbers(result) == pytest.approx(dict(
        region_count=6, sample_count=6, finite_count=4, excluded_count=2, out_of_coverage_count=0,
        volume_mm3=144, mean=2.5, minimum=1, maximum=4, variance_population=1.25,
        sd_population=math.sqrt(1.25), median=2.5, p05=1.15, p25=1.75, p75=3.25, p95=3.85, iqr=1.5))
    assert all(m.status == "ok" and m.reason is None for m in result.metrics)
    assert result.metric("variance_population").unit_code == "source_value^2"
    assert type(result.metric("finite_count").value) is int
    assert [m.metric_id for m in result.metrics] == list(BASIC_METRICS)
    json.dumps(asdict(result), allow_nan=False)


@pytest.mark.parametrize("values", [(7,), (7, 7, 7), (0,), (-3, -3)])
def test_singleton_constant_zero_negative(values):
    spec, inputs = fixture(values)
    result = calculate(spec, inputs)
    for key in ("mean", "minimum", "maximum", "median", "p05", "p25", "p75", "p95"):
        assert result.metric(key).value == values[0]
    for key in ("variance_population", "sd_population", "iqr"):
        assert result.metric(key).value == 0


@pytest.mark.parametrize("values,labels,reason", [
    ((1, 2, 3), (0, 0, 0), "empty_region"),
    ((np.nan, np.inf, -np.inf), (1, 1, 1), "no_finite_samples"),
])
def test_empty_and_nonfinite_distinct(values, labels, reason):
    spec, inputs = fixture(values, labels)
    result = calculate(spec, inputs)
    expected = 0 if reason == "empty_region" else 3
    assert result.metric("region_count").value == expected
    assert result.metric("volume_mm3").value == pytest.approx(expected*24)
    assert result.metric("finite_count").value == 0
    for key in ("mean", "median", "variance_population", "p95"):
        item = result.metric(key)
        assert (item.value, item.status, item.reason) == (None, "unavailable", reason)


def test_standalone_is_geometry_not_zero_intensity():
    spec, inputs = fixture()
    result = calculate(replace(spec, source_key=None), VolumeInputs(inputs.labels, inputs.region_grid))
    assert result.metric("volume_mm3").value == pytest.approx(144)
    for key in ("mean", "sample_count", "finite_count", "excluded_count", "out_of_coverage_count"):
        assert result.metric(key).value is None
        assert result.metric(key).reason == "no_source"


@pytest.mark.parametrize("chunk", [1, 2, 3])
def test_high_offset_and_unequal_populations(chunk):
    spec, inputs = fixture((10**12+1, 10**12+2, 10**12+3))
    result = calculate(spec, inputs, limits=Limits(chunk_positions=chunk))
    assert result.metric("mean").value == 10**12+2
    assert result.metric("variance_population").value == pytest.approx(2/3, rel=1e-14)
    spec, inputs = fixture((0, 10, 10, 10))
    result = calculate(spec, inputs, limits=Limits(chunk_positions=chunk))
    assert result.metric("mean").value == 7.5
    assert result.metric("variance_population").value == pytest.approx(18.75)


@pytest.mark.parametrize("affine,expected", [
    (AFFINE, 144),
    ((-2., 0., 0., 100., 0., 3., 0., -50., 0., 0., 4., 7., 0., 0., 0., 1.), 144),
    ((2., 1., 0., 0., 0., 3., 2., 0., 0., 0., 4., 0., 0., 0., 0., 1.), 144),
])
def test_full_affine_rotation_reflection_translation_shear(affine, expected):
    spec, inputs = fixture(affine=affine)
    assert calculate(spec, inputs).metric("volume_mm3").value == pytest.approx(expected)


@pytest.mark.parametrize("kind", ["C", "F", "strided", "reversed"])
def test_array_order_no_input_writes(kind):
    source = np.arange(48, dtype=np.float32).reshape(2, 3, 8)
    labels = np.where(source % 3 == 0, 7, 0).astype(np.uint8)
    if kind == "F":
        source, labels = np.asfortranarray(source), np.asfortranarray(labels)
    if kind == "strided":
        source, labels = source[:, :, ::2], labels[:, :, ::2]
    if kind == "reversed":
        source, labels = source[::-1, ::-1, ::-1], labels[::-1, ::-1, ::-1]
    source.flags.writeable = labels.flags.writeable = False
    before = source.copy(), labels.copy()
    grid = Grid(source.shape, AFFINE)
    result = calculate(VolumeSpec("r", 7, "s"), VolumeInputs(labels, grid, source, grid, "s"), limits=Limits(chunk_positions=5))
    expected = source[labels == 7].astype(float)
    assert result.metric("mean").value == pytest.approx(float(expected.mean()))
    assert result.metric("median").value == pytest.approx(float(np.median(expected)))
    np.testing.assert_array_equal(source, before[0])
    np.testing.assert_array_equal(labels, before[1])
    assert not source.flags.writeable and not labels.flags.writeable


@pytest.mark.parametrize("alteration,reason", [
    ("missing_anchor", "unreviewed_coordinate_anchor"), ("wrong_anchor", "unreviewed_coordinate_anchor"),
    ("translated", "grid_mismatch"), ("step", "grid_mismatch"), ("shape", "grid_mismatch"),
    ("source_absent", "missing_bound_source"), ("source_without_binding", "unexpected_source"),
])
def test_native_matching_fails_closed(alteration, reason):
    spec, inputs = fixture()
    if alteration.endswith("anchor"):
        inputs = replace(inputs, reviewed_source_key=None if alteration == "missing_anchor" else "other")
    elif alteration in ("translated", "step"):
        affine = list(AFFINE)
        affine[3 if alteration == "translated" else 10] += .01
        inputs = replace(inputs, source_grid=Grid(inputs.source.shape, tuple(affine)))
    elif alteration == "shape":
        source = inputs.source.reshape(1, 2, 3)
        inputs = replace(inputs, source=source, source_grid=Grid(source.shape, AFFINE))
    elif alteration == "source_absent":
        inputs = replace(inputs, source=None)
    else:
        spec = replace(spec, source_key=None)
    assert validate(spec, inputs).errors == (reason,)
    with pytest.raises(CalculationError, match=reason):
        calculate(spec, inputs)


def test_corner_discrepancy_includes_extent_and_tolerates_small_roundoff():
    spec, inputs = fixture(tuple(range(100)))
    affine = list(AFFINE)
    affine[4] += 2e-6  # step difference is small, extent discrepancy is not
    assert not validate(spec, replace(inputs, source_grid=Grid(inputs.source.shape, tuple(affine)))).ok
    affine = list(AFFINE)
    affine[3] += 1e-6
    assert validate(spec, replace(inputs, source_grid=Grid(inputs.source.shape, tuple(affine)))).ok


@pytest.mark.parametrize("dtype", [np.complex128, object, bool])
def test_reject_non_scalar_numeric_source(dtype):
    spec, inputs = fixture((1, 2))
    assert validate(spec, replace(inputs, source=inputs.source.astype(dtype))).errors == ("invalid_source_array",)


def test_reject_masked_arrays_float_labels_and_negative_labels():
    spec, inputs = fixture()
    assert not validate(spec, replace(inputs, source=np.ma.array(inputs.source))).ok
    assert not validate(spec, replace(inputs, labels=inputs.labels.astype(float))).ok
    bad = inputs.labels.copy()
    bad.flat[0] = -1
    with pytest.raises(CalculationError, match="invalid_label_array"):
        calculate(spec, replace(inputs, labels=bad))


@pytest.mark.parametrize("overrides", [{"max_input_bytes": 8}, {"max_work_bytes": 1}])
def test_allocation_preflight(overrides):
    spec, inputs = fixture()
    with pytest.raises(CalculationError, match="resource_limit"):
        calculate(spec, inputs, limits=Limits(**overrides))


@pytest.mark.parametrize("finite_limit,eligible", [(4, True), (3, False)])
def test_exact_quantile_limit_uses_finite_count_not_region_count(finite_limit, eligible):
    spec, inputs = fixture()
    result = calculate(spec, inputs, limits=Limits(max_quantile_samples=finite_limit))
    assert result.metric("mean").value == 2.5
    assert result.metric("median").status == ("ok" if eligible else "unavailable")
    assert result.metric("median").reason == (None if eligible else "resource_limit")


def test_quantile_memory_limit_does_not_discard_streaming_metrics():
    spec, inputs = fixture()
    result = calculate(spec, inputs, limits=Limits(max_work_bytes=1024**2+6*64))
    assert result.metric("mean").value == 2.5
    assert result.metric("median").reason == "resource_limit"


def test_allocation_failure_is_explicit(monkeypatch):
    spec, inputs = fixture()
    def fail(*args, **kwargs):
        raise MemoryError()
    monkeypatch.setattr(np, "empty", fail)
    result = calculate(spec, inputs)
    assert result.metric("median").reason == "resource_limit"
    assert result.metric("mean").value == 2.5


@pytest.mark.parametrize("after", [0, 3, 10, 20, 30])
def test_cooperative_cancel_never_returns_a_partial_result(after):
    spec, inputs = fixture()
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        return calls > after
    with pytest.raises(CalculationCancelled):
        calculate(spec, inputs, cancel, limits=Limits(chunk_positions=1))


def test_progress_is_monotonic_and_result_is_immutable():
    spec, inputs = fixture()
    progress = []
    result = calculate(spec, inputs, progress=progress.append, limits=Limits(chunk_positions=2))
    assert progress == sorted(progress) and (progress[0], progress[-1]) == (0, 1)
    with pytest.raises(FrozenInstanceError):
        result.spec = spec
    with pytest.raises(FrozenInstanceError):
        result.metrics[0].value = 99
    assert all(not isinstance(value, np.ndarray) for value in asdict(result).values())


def test_explicit_units_order_and_versioned_registry():
    spec, inputs = fixture()
    semantics = ValueSemantics("iodine_concentration", "mg_per_mL", "mg/mL", ("synthetic verified mapping",), "map", "1", True)
    spec = replace(spec, semantics=semantics, metrics=(MetricRequest("p95"), MetricRequest("mean")))
    result = calculate(spec, inputs)
    assert [m.metric_id for m in result.metrics] == ["p95", "mean"]
    assert all(m.unit_code == "mg_per_mL" for m in result.metrics)
    comparison = tuple(d for d in definitions() if d.family == "segmentation_comparison")
    assert tuple(d.metric_id for d in comparison) == (
        "dice", "iou", "precision", "recall", "tp_count", "fp_count", "fn_count",
        "hd100_mm", "hd95_mm", "surface_dice",
    )
    # Quantitative metric packs retain their original registry footprint; the
    # comparison-only scope adds a separate explicit family.
    assert len(definitions()) - len(comparison) == len(set(BASIC_METRICS)) + 47
    assert resolve("area_mm2").scopes == ("native_slice", "measurement_plane", "measurement_slab")
    assert resolve("mean").method_version == "1"
    with pytest.raises(ValueError):
        resolve("mad_raw")  # Future metric pack was not silently implemented.


@pytest.mark.parametrize("factory", [
    lambda: MetricRequest("mean", "2"), lambda: MetricRequest("missing"),
    lambda: VolumeSpec("r", True), lambda: VolumeSpec("r", -1),
    lambda: VolumeSpec("r", 1, metrics=[MetricRequest("mean")]),
    lambda: VolumeSpec("r", 1, metrics=(MetricRequest("mean"),)*2),
    lambda: VolumeSpec("r", 1, schema_version="2.0"),
    lambda: VolumeSpec("r", 1, coverage_policy="covered_only"),
    lambda: Limits(chunk_positions=262145), lambda: Limits(max_quantile_samples=0),
    lambda: ValueSemantics("ct", "HU", "HU"),
    lambda: ValueSemantics(mapping_applied=True),
    lambda: ValueSemantics(evidence=["mutable"]),
    lambda: Grid((1, 1, 1), (0.,)*16),
    lambda: Grid((1, 1, 1), AFFINE[:3]+(np.inf,)+AFFINE[4:]),
    lambda: Grid((1, 1, 0), AFFINE),
])
def test_strict_contract_rejection(factory):
    with pytest.raises(ValueError):
        factory()


def test_large_integer_samples_never_silently_round():
    spec, inputs = fixture((1, 2))
    source = np.array([2**53, 2**53+1], dtype=np.uint64).reshape(inputs.source.shape)
    result = calculate(spec, replace(inputs, source=source))
    assert result.metric("finite_count").value == 2
    for key in ("minimum", "maximum", "mean", "median", "variance_population"):
        assert result.metric(key).reason == "numeric_precision_unsupported"


def test_uint64_label_identity_is_exact():
    spec, inputs = fixture((1, 9))
    labels = np.array([2**64-1, 0], dtype=np.uint64).reshape(inputs.labels.shape)
    result = calculate(replace(spec, label_value=2**64-1), replace(inputs, labels=labels))
    assert result.metric("mean").value == 1
    assert result.metric("region_count").value == 1


def test_extreme_finite_values_overflow_only_affected_metrics():
    spec, inputs = fixture((-1e308, 1e308))
    result = calculate(spec, inputs)
    assert result.metric("mean").value == 0
    assert result.metric("median").value == 0
    assert result.metric("minimum").value == -1e308
    assert result.metric("variance_population").reason == "numeric_overflow"
    json.dumps(asdict(result), allow_nan=False)
    spec, inputs = fixture((1e308, 1e308))
    assert calculate(spec, inputs).metric("mean").value == 1e308


@pytest.mark.parametrize("seed", range(5))
def test_independent_rational_oracle_and_label_selection(seed):
    rng = np.random.default_rng(seed)
    raw = rng.integers(-300, 700, size=113)
    labels = rng.integers(0, 3, size=113)
    spec, inputs = fixture(raw, labels)
    selected = sorted(Fraction(int(v)) for v in raw[labels == 1])
    mean = sum(selected)/len(selected)
    variance = sum((v-mean)**2 for v in selected)/len(selected)
    result = calculate(spec, inputs, limits=Limits(chunk_positions=7))
    assert result.metric("mean").value == pytest.approx(float(mean), rel=1e-14)
    assert result.metric("variance_population").value == pytest.approx(float(variance), rel=1e-14)
    for key, p in (("p05", Fraction(1,20)), ("p25", Fraction(1,4)), ("median", Fraction(1,2)), ("p75", Fraction(3,4)), ("p95", Fraction(19,20))):
        h = (len(selected)-1)*p
        j = h.numerator//h.denominator
        expected = selected[j]+(h-j)*(selected[min(j+1, len(selected)-1)]-selected[j])
        assert result.metric(key).value == pytest.approx(float(expected), rel=1e-14)


def test_core_import_does_not_load_ui_owners_or_exporters():
    code = "import sys; import piriview.quantification; assert not any(k.startswith(('PySide6', 'piriview.ui', 'piriview.imaging', 'piriview.segmentation', 'piriview.project')) for k in sys.modules)"
    completed = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr


def test_legacy_roi_scalar_agreement_without_switching_owner():
    from piriview.measurements.statistics import scalar_statistics
    spec, inputs = fixture()
    result = calculate(spec, inputs)
    old = scalar_statistics(36, 6, inputs.source.ravel(), "source values")
    assert old.mean == result.metric("mean").value
    assert old.standard_deviation == pytest.approx(result.metric("sd_population").value)
    assert old.minimum == result.metric("minimum").value
    assert old.maximum == result.metric("maximum").value


def test_result_records_refuse_mutable_or_mismatched_payloads():
    spec, inputs = fixture()
    result = calculate(spec, inputs)
    with pytest.raises(ValueError):
        replace(result, metrics=list(result.metrics))
    with pytest.raises(ValueError):
        replace(result, source_grid=None)
    with pytest.raises(ValueError):
        replace(result, warnings=["mutable"])
    with pytest.raises(ValueError):
        replace(result, metrics=tuple(reversed(result.metrics)))
    with pytest.raises(ValueError):
        replace(result.metrics[0], value=float("nan"))
    with pytest.raises(ValueError):
        replace(result.metrics[0], value=None, status="unavailable", reason=["mutable"])


def test_real_eight_mi_quantile_boundary():
    n = 8*1024**2
    source = np.full((1, 1, n+1), 7, dtype=np.float32)
    labels = np.ones(source.shape, dtype=np.uint8)
    spec = VolumeSpec("r", 1, "s", metrics=(MetricRequest("median"), MetricRequest("finite_count")))
    for count, expected in ((n, "ok"), (n+1, "unavailable")):
        values, mask = source[..., :count], labels[..., :count]
        grid = Grid(values.shape, AFFINE)
        result = calculate(spec, VolumeInputs(mask, grid, values, grid, "s"))
        assert result.metric("median").status == expected
        assert result.metric("finite_count").value == count


def test_native_volume_streams_past_legacy_position_limit():
    spec, inputs = fixture()
    result = calculate(spec, inputs, limits=Limits(max_positions=5, chunk_positions=2))
    assert result.metric("region_count").value == 6
    assert result.metric("mean").value == 2.5
