"""STAT-06 physical segmentation dimensions and large-volume scope behavior."""
from types import SimpleNamespace
import math
import numpy as np
import pytest

from piriview.quantification.adapters import CapturedBinding
from piriview.quantification.models import Limits, MetricRequest, VolumeSpec
from piriview.quantification.registry import DIMENSION_METRICS, VOLUME_METRICS
from piriview.quantification.runs import BindingRequest
from piriview.quantification.scopes import calculate_binding


AFFINE = np.array(((0., -3., 0., 10.), (2., 0., 0., 20.),
                   (0., 0., 4., 30.), (0., 0., 0., 1.)))


def binding(labels, affine=AFFINE):
    spec = VolumeSpec("region", 1, metrics=tuple(MetricRequest(key) for key in VOLUME_METRICS))
    request = BindingRequest(spec, "segmentation")
    region = SimpleNamespace(values=labels, affine=tuple(float(value) for value in affine.ravel()))
    return CapturedBinding(request, region, None)


def calculate(labels, affine=AFFINE, limits=Limits()):
    result, _ = calculate_binding(binding(labels, affine), None, None, limits=limits)
    return {item.metric_id: item for item in result.metrics}


def test_rectangular_region_reports_each_source_plane_and_physical_oriented_box():
    labels = np.zeros((3, 4, 5), np.uint8)
    labels[1:3, 1:4, 1:5] = 1
    rows = calculate(labels, limits=Limits(max_positions=1, chunk_positions=7))
    assert rows["axial_max_length_mm"].value == pytest.approx(math.hypot(8, 9))
    assert rows["coronal_max_length_mm"].value == pytest.approx(math.hypot(8, 8))
    assert rows["sagittal_max_length_mm"].value == pytest.approx(math.hypot(8, 9))
    assert rows["axial_slice_index"].value == 1
    assert rows["coronal_slice_index"].value == 1
    assert rows["sagittal_slice_index"].value == 1
    assert rows["obb_long_axis_mm"].value == pytest.approx(9)
    assert rows["obb_intermediate_axis_mm"].value == pytest.approx(8)
    assert rows["obb_short_axis_mm"].value == pytest.approx(8)
    assert all(rows[key].status == "ok" for key in DIMENSION_METRICS)


def test_single_voxel_uses_voxel_cell_extent_and_empty_region_is_explicit():
    labels = np.zeros((2, 2, 2), np.uint8)
    labels[0, 0, 0] = 1
    rows = calculate(labels)
    assert [rows[key].value for key in
            ("obb_long_axis_mm", "obb_intermediate_axis_mm", "obb_short_axis_mm")] == pytest.approx((4, 3, 2))
    empty = calculate(np.zeros_like(labels))
    assert all(empty[key].value is None and empty[key].reason == "empty_region" for key in DIMENSION_METRICS)


def test_dimensions_use_full_affine_and_ignore_translation_or_reflection():
    labels = np.zeros((3, 4, 5), np.uint8)
    labels[1:, 1:, 1:] = 1
    base = calculate(labels)
    changed = AFFINE.copy()
    changed[:3, 3] = (1000, -700, 42)
    changed[:3, 0] *= -1
    reflected = calculate(labels, changed)
    angle = math.radians(31)
    rotation = np.array(((math.cos(angle), -math.sin(angle), 0),
                         (math.sin(angle), math.cos(angle), 0), (0, 0, 1)))
    rotated_affine = AFFINE.copy()
    rotated_affine[:3, :3] = rotation @ rotated_affine[:3, :3]
    rotated = calculate(labels, rotated_affine)
    for key in DIMENSION_METRICS:
        assert reflected[key].value == pytest.approx(base[key].value)
        assert rotated[key].value == pytest.approx(base[key].value)


def test_dimension_work_limit_keeps_streaming_value_metrics_available():
    labels = np.ones((3, 4, 5), np.uint8)
    rows = calculate(labels, limits=Limits(max_work_bytes=1_053_000))
    assert rows["mean"].reason == "no_source"
    assert rows["region_count"].value == 60
    assert all(rows[key].status == "unavailable" and rows[key].reason == "resource_limit"
               for key in DIMENSION_METRICS)
