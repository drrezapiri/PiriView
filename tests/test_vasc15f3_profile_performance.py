"""Exact-area equivalence and realistic long-path performance regressions."""

from threading import Event
from time import perf_counter

import numpy as np
import pytest
from profile_phantoms import clinical_phantom
from test_vasc15f3_geometry import phantom

from piriview.segmentation.section_area import (
    SectionAreaSampler,
    SectionFieldIncomplete,
)
from piriview.vascular.cpr import parameterize_path
from piriview.vascular.segmentation_geometry import calculate_profile, profile_section


@pytest.fixture
def untimed_exact_reference(monkeypatch):
    # The preserved interactive contour producer has a 10 s deadline. This
    # numerical oracle must finish even on a contended test host; its geometry
    # remains unchanged. Separate tests exercise real profile time budgets.
    import piriview.vascular.segmentation_geometry as module

    monkeypatch.setattr(module, "monotonic", lambda: 0.0)
    return profile_section


def frame(normal):
    normal = np.asarray(normal, float)
    normal /= np.linalg.norm(normal)
    axis = np.eye(3)[np.argmin(abs(normal))]
    row = np.cross(normal, axis)
    row /= np.linalg.norm(row)
    return row, np.cross(normal, row)


def measure(binding, center, row, column, radius=16):
    return SectionAreaSampler(
        binding.mask.values, binding.label_value, binding.affine
    ).area(center, row, column, radius)


@pytest.mark.parametrize(
    "normal",
    [(0, 0, 1), (1, 0, 0), (1, 1, 0), (1, 2, 3), (1, -0.3, 1.7), (0.00001, 1, 1)],
)
@pytest.mark.parametrize("kind", ["tube", "hole", "neighbor", "branch"])
def test_cell_component_area_matches_exact_polygon_reference(normal, kind):
    z, y, x = np.indices((30, 25, 25))
    mask = (x - 12) ** 2 + (y - 12) ** 2 <= 16
    # Finite support stays away from the original mask coverage on every plane.
    mask &= (z >= 5) & (z <= 24)
    if kind == "hole":
        mask &= ~((x == 14) & (y == 12))
    if kind == "neighbor":
        mask |= ((x - 21) ** 2 + (y - 12) ** 2 <= 1) & (z >= 5) & (z <= 24)
    if kind == "branch":
        mask |= (abs(y - 12) <= 1) & (x >= 12) & (x <= 20) & (z >= 12) & (z <= 18)
    b, _path, w = phantom(mask.astype(np.uint8))
    center = w((12, 12, 15))
    row, column = frame(normal)
    reference = profile_section(b, center, row, column, Event(), lambda: None)
    actual = measure(b, center, row, column)
    assert actual.area == pytest.approx(reference.area, abs=2e-6, rel=1e-9)


@pytest.mark.parametrize("kind", ["edge", "point", "ambiguous-point"])
def test_true_planar_component_connectivity_at_native_edge_and_vertex(
    kind, untimed_exact_reference
):
    values = np.zeros((7, 7, 7), np.uint8)
    values[3, 3, 3] = 1
    values[3 if kind == "edge" else 4, 4, 4] = 1
    b, _, _ = phantom(values)
    center = (3.5, 3.5, 3.5) if kind == "ambiguous-point" else (3.0, 3.0, 3.0)
    row, column = frame((1, -1, 0))
    if kind == "ambiguous-point":
        with pytest.raises(ValueError, match="multiple"):
            measure(b, center, row, column)
        with pytest.raises(ValueError, match="outside"):
            profile_section(b, center, row, column, Event(), lambda: None)
    else:
        actual = measure(b, center, row, column)
        expected = untimed_exact_reference(
            b, center, row, column, Event(), lambda: None
        ).area
        assert actual.area == pytest.approx(expected, abs=1e-7)
        assert actual.area == pytest.approx(
            (2 if kind == "edge" else 1) * np.sqrt(2), abs=1e-7
        )


def test_cell_on_volume_boundary_can_have_a_complete_interior_oblique_cut():
    values = np.zeros((7, 7, 7), np.uint8)
    values[3, 3, 0] = 1
    b, _, _ = phantom(values)
    center = (0.3, 3.3, 3.3)
    row, column = frame((1, 1, 1))
    assert measure(b, center, row, column).area == pytest.approx(
        profile_section(b, center, row, column, Event(), lambda: None).area, abs=1e-7
    )


def test_native_face_tie_uses_one_canonical_half_open_layer():
    values = np.zeros((9, 9, 9), np.uint8)
    values[3, 2:7, 2:7] = 1
    values[4, 3:6, 3:6] = 1
    b, _, _ = phantom(values)
    assert measure(b, (4, 4, 3.5), (0, 1, 0), (1, 0, 0)).area == 9


def test_exact_physical_area_after_oblique_anisotropic_and_approved_alignment():
    from piriview.imaging.transforms import RigidTransform

    a = np.diag((0.4, 0.65, 1.2, 1.0))
    transform = RigidTransform.from_controls((15, 30, -9), (13, 31, 19))
    b, p, _w = phantom(affine=a, transform=transform)
    geometry = parameterize_path(p)
    center, _, row, column = geometry.at(5.0)
    assert measure(b, center, row, column).area == pytest.approx(
        49 * 0.4 * 0.65, abs=1e-8
    )
    assert b.mask.values is SectionAreaSampler(b.mask.values, 1, b.affine).values


@pytest.mark.parametrize(
    "length,straight", [(239.0, True), (239.0, False), (480.0, False)]
)
def test_clinical_sized_detailed_profiles_finish_with_one_mm_stations(length, straight):
    b, path = clinical_phantom(length, straight=straight)
    original = b.mask.values
    started = perf_counter()
    result = calculate_profile(b, (path, ("clinical", length, straight)), Event())
    seconds = perf_counter() - started
    assert not result.partial, result.stop_reason
    assert result.completed_stations == len(result.distance_mm)
    assert np.isfinite(result.area_mm2).all(), set(result.reasons)
    assert np.max(np.diff(result.distance_mm)) <= 1.001
    assert result.distance_mm[-1] == pytest.approx(length, abs=1e-8)
    assert (
        min(result.diameter_mm) < max(result.diameter_mm) * 0.5
    )  # Preserve focal stenosis.
    assert b.mask.values is original
    assert seconds < 45, (
        "A 240–480 mm native profile must not regress to minute-long polygon traversal"
    )


def test_large_detailed_oblique_area_matches_old_exact_reference_at_native_stations(
    untimed_exact_reference,
):
    b, path = clinical_phantom()
    geometry = parameterize_path(path)
    sampler = SectionAreaSampler(b.mask.values, 1, b.affine)
    for station in (0.0, 67.0, 112.0, 150.0, min(239.0, geometry.length_mm)):
        center, _, row, column = geometry.at(station)
        actual = sampler.area(center, row, column, 16.0)
        expected = untimed_exact_reference(
            b, center, row, column, Event(), lambda: None
        )
        assert actual.area == pytest.approx(expected.area, abs=2e-6, rel=1e-9)


def test_budget_retains_completed_values_and_marks_only_uncalculated_stations(
    monkeypatch,
):
    import piriview.vascular.segmentation_geometry as module

    class Clock:
        value = 0.0

        def __call__(self):
            return self.value

    clock = Clock()
    monkeypatch.setattr(module, "monotonic", clock)
    monkeypatch.setattr(module, "PROFILE_BUDGET_SECONDS", 0.05)
    original = SectionAreaSampler.area

    def advance(self, *args, **kwargs):
        out = original(self, *args, **kwargs)
        clock.value += 0.03
        return out

    monkeypatch.setattr(SectionAreaSampler, "area", advance)
    b, path, _ = phantom()
    progress = []
    result = calculate_profile(b, (path, ("partial",)), Event(), progress.append)
    assert result.partial and result.completed_stations == 2
    np.testing.assert_allclose(result.area_mm2[:2], 49.0)
    assert (
        np.isnan(result.area_mm2[2:]).all() and np.isnan(result.diameter_mm[2:]).all()
    )
    assert all(reason.startswith("Not calculated:") for reason in result.reasons[2:])
    assert result.stop_reason and progress[-1].startswith("Calculated 2/")


def test_cancellation_during_area_traversal_remains_cancellation_not_partial_result():
    b, path, _ = phantom()
    cancel = Event()

    def progress(text):
        if text.startswith("Calculating sections: 1/"):
            cancel.set()

    with pytest.raises(ValueError, match="cancelled"):
        calculate_profile(b, (path, ("cancel",)), cancel, progress)


def test_per_station_adaptive_field_limits_and_invalid_coverage():
    b, _, w = phantom()
    with pytest.raises(SectionFieldIncomplete):
        measure(b, w((12, 12, 10)), (0, 1, 0), (1, 0, 0), 2.0)
    values = np.ones((30, 25, 25), np.uint8)
    b, _, w = phantom(values)
    with pytest.raises(ValueError, match="incomplete"):
        measure(b, w((12, 12, 10)), (0, 1, 0), (1, 0, 0), 16.0)


def test_sheared_original_mask_grid_uses_its_exact_physical_cell_geometry(
    untimed_exact_reference,
):
    affine = np.array(
        ((0.6, 0.15, 0, 10), (0.1, 0.9, 0.12, -20), (0, 0, 1.3, 5), (0, 0, 0, 1.0))
    )
    b, _, w = phantom(affine=affine)
    center = w((12, 12, 15))
    row, column = frame((0.3, 0.4, 1.0))
    actual = measure(b, center, row, column)
    reference = untimed_exact_reference(b, center, row, column, Event(), lambda: None)
    assert actual.area == pytest.approx(reference.area, abs=2e-6, rel=1e-9)


def test_cancellation_is_checked_between_bounded_native_candidate_chunks():
    from piriview.core.cancellation import ComputationCancelled

    values = np.zeros((129, 129, 129), np.uint8)
    values[62:67, 62:67, 62:67] = 1
    b, _, _ = phantom(values)
    sampler = SectionAreaSampler(b.mask.values, 1, b.affine)
    row, column = frame((1, 1, 1))
    checks = []

    def cancel_during_candidates():
        checks.append(1)
        if len(checks) == 3:
            raise ComputationCancelled()

    with pytest.raises(ComputationCancelled):
        sampler.area((64, 64, 64), row, column, 50, cancel_during_candidates)
    assert len(checks) == 3
