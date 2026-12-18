"""Independent histogram contracts for the first Statistics palette."""
from dataclasses import FrozenInstanceError, replace
import math
import numpy as np
import pytest

from piriview.quantification import CalculationCancelled, Grid, Limits, VolumeInputs, VolumeSpec, calculate_histogram
from piriview.quantification.runs import HistogramResult, HistogramSpec

AFFINE = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def fixture(values, labels=None):
    source = np.asarray(values).reshape(1, 1, -1)
    labels = np.ones(source.shape, dtype=np.uint8) if labels is None else np.asarray(labels, dtype=np.uint8).reshape(source.shape)
    grid = Grid(source.shape, AFFINE)
    spec = VolumeSpec("r", 1, "s")
    return spec, VolumeInputs(labels, grid, source, grid, "s")


def test_auto_equal_width_exact_edges_counts_and_normalizations():
    spec, inputs = fixture([0., 1., 2., 3., 4., np.nan, np.inf])
    result = calculate_histogram(spec, HistogramSpec(bin_count=2), inputs, limits=Limits(chunk_positions=2))
    assert result.edges == (0., 2., 4.)
    assert result.counts == (2, 3)  # final edge belongs to the last bin
    assert result.fractions == pytest.approx((.4, .6))
    assert result.densities == pytest.approx((.2, .3))
    assert result.finite_count == 5
    assert result.underflow_count == result.overflow_count == 0
    assert result.status == "ok" and result.reason is None


def test_fixed_edges_account_underflow_overflow_and_denominator():
    spec, inputs = fixture([-2., -1., 0., 1., 2., 3.])
    result = calculate_histogram(spec, HistogramSpec("fixed_edges", (-1., 0., 2.), 2, "density"), inputs)
    assert result.counts == (1, 3)
    assert (result.underflow_count, result.overflow_count, result.finite_count) == (1, 1, 6)
    assert result.fractions == pytest.approx((1/6, 3/6))
    assert result.densities == pytest.approx((1/6, 1/4))
    assert sum(d*(b-a) for d, a, b in zip(result.densities, result.edges, result.edges[1:])) == pytest.approx(4/6)


def test_constant_range_expands_deterministically():
    spec, inputs = fixture([7., 7., 7.])
    result = calculate_histogram(spec, HistogramSpec(bin_count=4), inputs)
    assert result.edges == pytest.approx((6.5, 6.75, 7., 7.25, 7.5))
    assert result.counts == (0, 0, 3, 0)


@pytest.mark.parametrize("values,source,reason", [
    ([np.nan, np.inf], True, "no_finite_samples"),
    ([1., 2.], False, "no_source"),
    ([2**54, 2**54 + 2], True, "numeric_precision_unsupported"),
])
def test_unavailable_histograms_are_explicit(values, source, reason):
    spec, inputs = fixture(values)
    if not source:
        spec = replace(spec, source_key=None)
        inputs = VolumeInputs(inputs.labels, inputs.region_grid)
    result = calculate_histogram(spec, HistogramSpec(bin_count=8), inputs)
    assert result.status == "unavailable" and result.reason == reason
    assert not result.edges and not result.counts


def test_empty_fixed_histogram_retains_edges_and_zero_counts():
    spec, inputs = fixture([1., 2.], [0, 0])
    result = calculate_histogram(spec, HistogramSpec("fixed_edges", (0., 1., 2.), 2), inputs)
    assert result.edges == (0., 1., 2.) and result.counts == (0, 0)
    assert result.fractions == (None, None) and result.densities == (None, None)
    assert result.reason == "no_finite_samples"


def test_histogram_spec_and_result_are_strict_and_immutable():
    for kwargs in (
        {"bin_count": 0}, {"bin_count": 4097}, {"mode": "other"},
        {"mode": "fixed_edges", "edges": (0., 1.), "bin_count": 2},
        {"mode": "fixed_edges", "edges": (0., 0.), "bin_count": 1},
        {"normalization": "percent"},
    ):
        with pytest.raises(ValueError):
            HistogramSpec(**kwargs)
    with pytest.raises(ValueError):
        HistogramResult("s", "r", "volume", "1", (0., 1.), (2,), (.5,), (.5,), 1, 0, 0)
    result = HistogramSpec()
    with pytest.raises(FrozenInstanceError):
        result.bin_count = 12


def test_cancellation_checked_between_bounded_native_calls():
    spec, inputs = fixture(np.arange(1000.))
    calls = [0]
    def cancelled():
        calls[0] += 1
        return calls[0] > 7
    with pytest.raises(CalculationCancelled):
        calculate_histogram(spec, HistogramSpec(bin_count=16), inputs, cancelled,
                            limits=Limits(chunk_positions=100))


def test_chunking_and_input_arrays_are_unchanged():
    source = np.arange(48., dtype=np.float32).reshape(2, 3, 8)[:, :, ::2]
    labels = np.where(source % 3 == 0, 4, 0).astype(np.uint8)
    source.flags.writeable = labels.flags.writeable = False
    before = source.copy(), labels.copy()
    grid = Grid(source.shape, AFFINE)
    result = calculate_histogram(VolumeSpec("r", 4, "s"), HistogramSpec(bin_count=5),
                                 VolumeInputs(labels, grid, source, grid, "s"),
                                 limits=Limits(chunk_positions=3))
    assert sum(result.counts) == np.count_nonzero(labels == 4)
    np.testing.assert_array_equal(source, before[0])
    np.testing.assert_array_equal(labels, before[1])
