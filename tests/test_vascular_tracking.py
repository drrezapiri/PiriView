"""Independent physical phantoms, safeguards and ordinary-path acceptance."""

from dataclasses import replace
from threading import Event
import numpy as np
import pytest
from piriview.vascular.models import PathSource, VascularAnnotations
from piriview.vascular.service import VascularService
from piriview.vascular.interpolation import INTERPOLATING_METHOD
from piriview.vascular.tracking import (
    track,
    TrackingRequest,
    TrackingSettings,
    TrackingCancelled,
    search_region,
    simplify,
    TOLERANCE_MM,
)
from piriview.vascular.tracking_session import TrackingSession


def phantom(spacing=(1.0, 1.0, 1.0), oblique=False, curve=True, varying=False):
    shape = (40, 40, 40)
    b = np.diag(spacing)
    if oblique:
        theta = 0.63
        b = (
            np.array(
                (
                    (np.cos(theta), -np.sin(theta), 0),
                    (np.sin(theta), np.cos(theta), 0),
                    (0, 0, 1),
                )
            )
            @ b
        )
    source = PathSource("ct", shape, (13.0, -7.0, 21.0), *map(tuple, b.T))
    z, y, x = np.indices(shape)
    cy = 20 + 7 * np.sin((z - 5) * np.pi / 30) if curve else np.full(shape, 20.0)
    inside = ((y - cy) * spacing[1]) ** 2 + ((x - 20) * spacing[2]) ** 2 <= 3.2**2
    data = np.where(inside, 160 + z * 4 if varying else 250, 20).astype(np.float32)
    voxels = [
        (i, 20 + 7 * np.sin((i - 5) * np.pi / 30) if curve else 20.0, 20.0)
        for i in (5, 20, 35)
    ]
    world = tuple(tuple(b @ v + source.origin) for v in voxels)
    return source, data, world


@pytest.mark.parametrize(
    "spacing,oblique,curve,varying",
    [
        ((1.0, 1.0, 1.0), False, False, False),
        ((1.0, 1.0, 1.0), False, True, False),
        ((1.8, 0.7, 0.8), False, True, True),
        ((1.8, 0.7, 0.8), True, True, True),
    ],
)
def test_physical_tubes_exact_constraints_determinism_and_runtime(
    spacing, oblique, curve, varying
):
    source, data, anchors = phantom(spacing, oblique, curve, varying)
    original = data.copy()
    request = TrackingRequest(source, (anchors[0], anchors[-1]))
    result = track(data, request)
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    voxels = (np.asarray(result.reference) - source.origin) @ np.linalg.inv(b).T
    center = 20 + 7 * np.sin((voxels[:, 0] - 5) * np.pi / 30) if curve else 20.0
    error = np.sqrt(
        ((voxels[:, 1] - center) * spacing[1]) ** 2
        + ((voxels[:, 2] - 20) * spacing[2]) ** 2
    )
    assert max(error) < 2.8
    assert result.points[0] == anchors[0] and result.points[-1] == anchors[-1]
    assert result.deviation_mm <= TOLERANCE_MM and len(result.points) < len(
        result.reference
    )
    assert result.seconds < 30 and result.visited < 250_256
    assert track(data, request).points == result.points
    np.testing.assert_array_equal(data, original)


def test_tortuous_route_and_guidance_corrects_ambiguous_branch():
    source, data, anchors = phantom()
    # Competing straight channel and its connectors make the shortcut attractive.
    data[:, 18:23, 18:23] = 250
    request = TrackingRequest(source, (anchors[0], anchors[-1]))
    shortcut = track(data, request)
    guided = track(data, replace(request, anchors=anchors))
    assert anchors[1] in guided.points
    assert (
        max(p[1] for p in guided.reference) > max(p[1] for p in shortcut.reference) + 3
    )
    # The corrected route remains in enhanced image support.
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    v = np.rint(
        (np.asarray(guided.reference) - source.origin) @ np.linalg.inv(b).T
    ).astype(int)
    assert all(data[tuple(x)] > 100 for x in v)


def test_adjacent_enhanced_tubes_do_not_cross_background():
    source, data, anchors = phantom(curve=False)
    z, y, x = np.indices(data.shape)
    data[(y - 20) ** 2 + (x - 28) ** 2 <= 3.2**2] = 250
    result = track(data, TrackingRequest(source, (anchors[0], anchors[-1])))
    assert max(abs(p[2] - anchors[0][2]) for p in result.reference) < 1.5


@pytest.mark.parametrize("failure", ["uniform", "broken", "low", "nan"])
def test_failures_never_return_straight_line(failure):
    source, data, anchors = phantom(curve=False)
    if failure == "uniform":
        data[:] = 250
    elif failure == "broken":
        data[18:23] = 20
    elif failure == "low":
        data[data > 20] = 25
    else:
        data[10, 20, 20] = np.nan
    with pytest.raises(ValueError):
        track(data, TrackingRequest(source, (anchors[0], anchors[-1])))


def test_region_physical_margin_limits_and_cancellation(monkeypatch):
    source, data, anchors = phantom(spacing=(3.0, 0.5, 0.5), oblique=True)
    req = TrackingRequest(source, (anchors[0], anchors[-1]))
    lo, hi = search_region(req)
    assert np.all(lo >= 0) and np.all(hi <= source.shape)
    assert np.all(
        search_region(replace(req, settings=TrackingSettings(expansion=2)))[0] <= lo
    )
    big = replace(source, shape=(1000, 1000, 1000))
    # Region construction no longer rejects a useful long native domain. The
    # working-array cap is enforced separately on discovery/refinement tiles.
    blo, bhi = search_region(
        TrackingRequest(
            big,
            (
                tuple(big.origin),
                tuple(
                    np.column_stack((big.slice_step, big.row_step, big.column_step))
                    @ np.array((500, 500, 500))
                    + big.origin
                ),
            ),
        )
    )
    assert np.prod(bhi - blo) > 2_000_000
    cancel = Event()
    cancel.set()
    with pytest.raises(TrackingCancelled):
        track(data, req, cancel)
    cancel.clear()

    def progress(message):
        if message.startswith("Tracking segment"):
            cancel.set()

    with pytest.raises(TrackingCancelled):
        track(data, req, cancel, progress)
    monkeypatch.setattr("piriview.vascular.tracking.MAX_VISITS", 1)
    with pytest.raises(ValueError, match="budget"):
        track(data, req)


def test_simplification_fixed_points_bends_and_reverse_course():
    points = tuple(
        (float(t), float(5 * np.sin(t / 8)), 0.0) for t in np.linspace(0, 40, 401)
    )
    result, deviation = simplify(points, [0, 157, 400])
    assert points[157] in result and deviation <= 0.6 and len(result) < 40
    # A loop back along the same line must not disappear behind a chord.
    loop = ((0.0, 0.0, 0.0), (5.0, 0.0, 0.0), (2.0, 0.0, 0.0), (9.0, 0.0, 0.0))
    assert simplify(loop, [0, 3])[0] == loop


def test_session_revisions_atomic_accept_cancel_and_ordinary_persistence():
    source, data, anchors = phantom(curve=False)
    service = VascularService()
    session = TrackingSession(service.annotations.case_id, source)
    session.set_point("start", anchors[0])
    session.set_point("end", anchors[-1])
    result = track(data, session.request())
    assert session.receive(session.revision, result)
    assert not service.dirty
    before = service.annotations
    session.set_point("guide", anchors[1])
    assert not session.valid
    with pytest.raises(ValueError, match="Retry"):
        session.accept(service)
    assert not session.receive(session.revision - 1, result)
    session.set_point("guide", tuple(np.add(anchors[1], (0.2, 0, 0))), 0)
    session.delete_guidance(0)
    result = track(data, session.request())
    session.receive(session.revision, result)
    item = session.accept(service)
    assert not session.valid
    with pytest.raises(ValueError, match="Retry"):
        session.accept(service)
    assert item.source == source and item.method == "semi-automatic-ct-v1"
    assert len(service._undo) == 1
    after = service.annotations
    service.undo()
    assert service.annotations == before and not service.dirty
    service.redo()
    assert service.annotations == after
    assert VascularAnnotations.from_dict(after.to_dict()) == after
    service.select(item.path_id)
    service.move(0, tuple(np.add(item.points[0], (0.2, 0, 0))))
    assert service.get().points != item.points


@pytest.mark.parametrize("first", [False, True])
@pytest.mark.parametrize("smoothing", [None, INTERPOLATING_METHOD, "chaikin-v1"])
def test_extension_preserves_identity_order_and_established_curve(first, smoothing):
    from piriview.vascular.models import VesselPath

    source, data, anchors = phantom(curve=False)
    service = VascularService()
    points = (anchors[0], tuple(np.add(anchors[0], (5.0, 0.5, 0.0))), anchors[1])
    old = VesselPath("old", "Old", service.annotations.case_id, source, points)
    if smoothing:
        old = replace(old, smooth=True, smoothing_method=smoothing)
    service.put(old)
    service.mark_saved()
    with pytest.raises(ValueError, match="original case"):
        TrackingSession("different-case", source, old, first)
    with pytest.raises(ValueError, match="source image"):
        TrackingSession(
            service.annotations.case_id,
            replace(source, image_id="other-source"),
            old,
            first,
        )

    session = TrackingSession(service.annotations.case_id, source, old, first)
    session.set_point(
        "end", tuple(np.add(anchors[0], (-3.0, 0, 0))) if first else anchors[-1]
    )
    result = track(data, session.request())
    session.receive(session.revision, result)
    count = len(service._undo)
    new = session.accept(service)
    assert (
        new.path_id == old.path_id and new.name == old.name and new.source == old.source
    )
    assert (
        new.points[-len(old.points) :] if first else new.points[: len(old.points)]
    ) == old.points
    if smoothing:
        # Every old represented vertex survives in order, without spline refitting.
        assert all(p in new.curve for p in old.curve)
    assert len(service._undo) == count + 1
    service.undo()
    assert service.get(old.path_id) == old and not service.dirty
    service.redo()
    assert service.get(old.path_id) == new


def test_sheared_grid_refused_and_time_budget_enforced(monkeypatch):
    source, data, anchors = phantom(curve=False)
    sheared = replace(source, row_step=(0.2, 1.0, 0.0))
    with pytest.raises(ValueError, match="sheared"):
        track(data, TrackingRequest(sheared, (anchors[0], anchors[-1])))
    # A tiny calculation may finish within one platform clock tick. Control
    # elapsed time instead of assuming a zero budget observes a positive delta.
    clock = {"now": 100.0}
    monkeypatch.setattr("piriview.vascular.tracking.monotonic", lambda: clock["now"])

    def advance_clock(message):
        clock["now"] = 131.0

    with pytest.raises(ValueError, match="30-second"):
        track(
            data,
            TrackingRequest(source, (anchors[0], anchors[-1])),
            progress=advance_clock,
        )


def test_anisotropic_diagonals_use_physical_lengths():
    source, data, anchors = phantom(spacing=(2.0, 0.6, 0.6), curve=False)
    end = tuple(np.add(anchors[-1], (0.0, 1.2, 1.2)))
    result = track(data, TrackingRequest(source, (anchors[0], end)))
    arc = np.linalg.norm(np.diff(result.reference, axis=0), axis=1).sum()
    # No unit-cost-diagonal detours: near-minimum native physical route.
    assert (
        np.linalg.norm(np.subtract(end, anchors[0]))
        <= arc
        < 1.03 * np.linalg.norm(np.subtract(end, anchors[0]))
    )


def test_three_dimensional_tortuosity_and_bright_obstacle_avoidance():
    shape = (72, 48, 48)
    z, y, x = np.indices(shape)
    cy = 24 + 9 * np.sin(z * np.pi / 25)
    cx = 24 + 5 * np.sin(z * np.pi / 18)
    volume = np.where((y - cy) ** 2 + (x - cx) ** 2 <= 3.2**2, 240.0, 20.0).astype(
        np.float32
    )
    source = PathSource(
        "tortuous",
        shape,
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    anchors = tuple(
        (
            float(i),
            float(24 + 9 * np.sin(i * np.pi / 25)),
            float(24 + 5 * np.sin(i * np.pi / 18)),
        )
        for i in (5, 35, 66)
    )
    # A very bright small obstacle must be avoided rather than rewarded as vessel.
    center = tuple(np.rint(anchors[1]).astype(int))
    volume[center] = 1400.0
    result = track(volume, TrackingRequest(source, (anchors[0], anchors[-1])))
    voxels = np.rint(np.asarray(result.reference)).astype(int)
    assert all(100 < volume[tuple(v)] < 400 for v in voxels)
    deviation = np.sqrt(
        (voxels[:, 1] - 24 - 9 * np.sin(voxels[:, 0] * np.pi / 25)) ** 2
        + (voxels[:, 2] - 24 - 5 * np.sin(voxels[:, 0] * np.pi / 18)) ** 2
    )
    assert max(deviation) < 3.3
    assert len(result.points) > 6 and result.deviation_mm <= 0.6
