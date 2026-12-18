"""Long native CT phantoms and independent CPR/geometry regression oracles.

The 512x192x192 fixture spans 409.6x124.8x124.8 mm; even its constraint
bounding box exceeds the former 2-million-native-voxel rejection threshold.
"""

from dataclasses import replace
from threading import Event
import json
import sys

try:
    import resource
except ImportError:
    resource = None
import time
import numpy as np
import pytest
from piriview.imaging.geometry import FrameGeometry
from piriview.imaging.models import LoadedImageDataset
from piriview.vascular.models import PathSource, VascularAnnotations
from piriview.vascular.service import VascularService
from piriview.vascular.tracking import (
    TrackingRequest,
    TrackingCancelled,
    track,
    search_region,
    MAX_VOXELS,
    _Budget,
    _process,
)
from piriview.vascular.tracking_session import TrackingSession
from piriview.vascular.cpr import parameterize_path, straightened_reslice
from piriview.vascular.surfaces import stretched_reslice
from piriview.vascular.refinement import curve_arcs, refine
from piriview.vascular.deformation import Deformation


def long_phantom(
    curved=True, spacing=(0.8, 0.65, 0.65), oblique=False, excursion=40.0, radius=9.0
):
    shape = (512, 192, 192)
    theta = 0.61 if oblique else 0.0
    rotation = np.array(
        (
            (np.cos(theta), -np.sin(theta), 0),
            (np.sin(theta), np.cos(theta), 0),
            (0, 0, 1),
        )
    )
    b = rotation @ np.array(
        ((0, 0, spacing[2]), (0, spacing[1], 0), (spacing[0], 0, 0))
    )
    source = PathSource("long-ct", shape, (13.0, -7.0, 21.0), *map(tuple, b.T))
    z = np.arange(shape[0])[:, None, None]
    y = np.arange(shape[1])[None, :, None]
    x = np.arange(shape[2])[None, None, :]

    def center(z):
        return (
            (
                96 + excursion * np.sin((z - 20) * np.pi / 470),
                96 + 15 * np.sin((z - 20) * 2 * np.pi / 470),
            )
            if curved
            else (np.zeros_like(z) + 96, np.zeros_like(z) + 96)
        )

    cy, cx = center(z)
    volume = np.where(
        ((y - cy) * spacing[1]) ** 2 + ((x - cx) * spacing[2]) ** 2 <= radius**2,
        250,
        20,
    ).astype(np.float32)
    source = PathSource.from_dataset(dataset_for(source, volume))
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    anchors = tuple(tuple(b @ (i, *center(i)) + source.origin) for i in (20, 255, 490))
    return source, volume, anchors, center


def dataset_for(source, volume):
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    spacing = np.linalg.norm(b, axis=0)
    frames = tuple(
        FrameGeometry(
            tuple(np.asarray(source.origin) + i * b[:, 0]),
            tuple(np.r_[b[:, 2] / spacing[2], b[:, 1] / spacing[1]]),
            tuple(spacing[1:]),
            "",
        )
        for i in range(source.shape[0])
    )
    return LoadedImageDataset(
        source.image_id, "CT", "long phantom", volume, frame_geometries=frames
    )


@pytest.mark.parametrize(
    "curved,spacing,oblique,guided",
    [
        (False, (0.8, 0.65, 0.65), False, False),
        (True, (0.8, 0.65, 0.65), False, False),
        (True, (1.5, 0.6, 0.75), True, True),
    ],
)
def test_long_native_refinement_exact_constraints_bounded_curve_and_continuous_cpr(
    curved, spacing, oblique, guided
):
    source, volume, anchors, center = long_phantom(curved, spacing, oblique)
    # Bind the tracker to this exact loaded dataset snapshot, as the app does;
    # repeat affine validation can differ by an ULP across NumPy platforms.
    dataset = dataset_for(source, volume)
    source = PathSource.from_dataset(dataset)
    request = TrackingRequest(source, anchors if guided else (anchors[0], anchors[-1]))
    lo, hi = search_region(request)
    assert np.prod(hi - lo) > MAX_VOXELS  # Reproduces original hard rejection.
    t = time.monotonic()
    result = track(volume, request)
    assert result.coarse_spacing_mm and len(result.regions) > 2
    assert all(np.prod(shape) <= MAX_VOXELS for shape in result.regions)
    assert result.visited <= 250_000 and result.seconds < 30
    assert result.deviation_mm <= 0.6
    assert all(a in result.points and a in result.curve for a in request.anchors)
    assert len(result.points) < 180 and len(result.curve) < 2500
    assert result.support.anchors == result.points

    # Independent geometric oracle: both sets of vertices stay within the
    # full opposing polyline, rather than trusting the reported tolerance.
    def distances(points, polyline):
        polyline = np.asarray(polyline)
        delta = np.diff(polyline, axis=0)
        length2 = np.maximum(np.sum(delta * delta, axis=1), 1e-20)
        maximum = 0.0
        for chunk in np.array_split(np.asarray(points), 8):
            rel = chunk[:, None] - polyline[None, :-1]
            t = np.clip(np.sum(rel * delta, axis=-1) / length2, 0, 1)
            errors = np.linalg.norm(rel - t[..., None] * delta, axis=-1)
            maximum = max(maximum, float(errors.min(axis=1).max()))
        return maximum

    assert distances(result.curve, result.reference) <= 0.600001
    assert distances(result.reference, result.curve) <= 0.600001
    # Native sample resolution was actually retained, not just a coarse route.
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    voxels = (np.asarray(result.reference) - source.origin) @ np.linalg.inv(b).T
    assert (
        np.median(np.linalg.norm(np.diff(result.reference, axis=0), axis=1))
        <= max(spacing) * 1.01
    )
    cy, cx = center(voxels[:, 0])
    distance = np.sqrt(
        ((voxels[:, 1] - cy) * spacing[1]) ** 2
        + ((voxels[:, 2] - cx) * spacing[2]) ** 2
    )
    assert max(distance) < 9.5
    service = VascularService()
    session = TrackingSession(service.annotations.case_id, source)
    session.set_point("start", anchors[0])
    session.set_point("end", anchors[-1])
    if guided:
        session.set_point("guide", anchors[1])
    assert session.receive(session.revision, result) and not service.dirty
    path = session.accept(service)
    assert path.curve == result.curve  # No acceptance refit/shape jump.
    assert (
        VascularAnnotations.from_dict(service.annotations.to_dict())
        == service.annotations
    )
    geometry = parameterize_path(path, 0.5)
    np.testing.assert_array_equal(geometry.curve, path.curve)
    matrices = np.stack(
        (geometry.tangents, geometry.normals, geometry.binormals), axis=-1
    )
    np.testing.assert_allclose(
        np.swapaxes(matrices, -1, -2) @ matrices,
        np.broadcast_to(np.eye(3), matrices.shape),
        atol=1e-12,
    )
    assert np.min(np.sum(geometry.normals[:-1] * geometry.normals[1:], axis=1)) > 0.95
    # One-sided evaluation at every represented knot must not toggle to a
    # bisector for just that single row, or change with output arc intervals.
    other = parameterize_path(path, 100.0)
    for s in geometry.curve_arc_mm[1:-1:10]:
        for k in (1, 2, 3):
            np.testing.assert_allclose(
                geometry.at(s - 1e-7)[k], geometry.at(s + 1e-7)[k], atol=2e-6
            )
            np.testing.assert_allclose(geometry.at(s)[k], other.at(s)[k], atol=1e-12)
    assert PathSource.from_dataset(dataset) == source
    straight = straightened_reslice(geometry, dataset, 12.0, 0.65)
    stretched = stretched_reslice(geometry, dataset, 12.0, 0.65, 0.0)
    assert np.isfinite(straight.values[:, straight.values.shape[1] // 2]).all()
    assert np.min(straight.values[:, straight.values.shape[1] // 2]) > 200
    assert (
        np.min(
            np.linalg.norm(
                np.diff(straight.points_lps[:, straight.values.shape[1] // 2], axis=0),
                axis=1,
            )
        )
        > 0
    )
    assert (
        np.nanmin(np.nanmax(stretched.values, axis=1)) > 200
    )  # No broken source-support rows.
    assert np.all(np.diff(stretched.mapping.row_arcs) > 0)
    # Editing can refine the exact accepted detail, undo, and restore without drift.
    refined, selected = refine(path, arc_mm=geometry.length_mm * 0.47)
    assert len(refined.points) - len(path.points) <= 9
    np.testing.assert_allclose(
        curve_arcs(refined.curve)[-1], geometry.length_mm, atol=1e-6
    )
    for flexible in (False, True):
        gesture = Deformation.begin(path, len(path.points) // 2, flexible, refine=True)
        changed = gesture.displaced((0.05, 0.02, 0.0))
        assert changed.points != path.points and changed.smooth_support is not None
        assert len(changed.points) - len(path.points) <= 9
    service.undo()
    assert not service.annotations.paths
    service.redo()
    assert service.get(path.path_id) == path
    print(
        json.dumps(
            dict(
                shape=source.shape,
                spacing=spacing,
                old_region_voxels=int(np.prod(hi - lo)),
                seconds=result.seconds,
                test_seconds=time.monotonic() - t,
                visits=result.visited,
                regions=result.regions,
                total_processed_voxels=sum(int(np.prod(s)) for s in result.regions),
                controls=len(result.points),
                curve_samples=len(result.curve),
                deviation_mm=result.deviation_mm,
                peak_process_rss_mib=(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
                    if resource is not None and sys.platform == "linux"
                    else None
                ),
            )
        )
    )


def test_inadequate_initial_domain_expands_for_bent_route():
    # Narrow straight endpoint box misses the vessel's 55-mm lateral excursion.
    source, volume, anchors, _ = long_phantom(excursion=84.0)
    result = track(volume, TrackingRequest(source, (anchors[0], anchors[-1])))
    assert result.corridor_retries >= 1
    assert max(np.asarray(result.reference)[:, 1]) > anchors[0][1] + 45


@pytest.mark.parametrize("barrier_z", [245, 256])
def test_inadequate_corridor_widens_on_real_native_barrier(monkeypatch, barrier_z):
    import piriview.vascular.tracking as tracking

    source, volume, anchors, _ = long_phantom(curved=False)
    # A 3-mm radius calcified barrier forces the native path outside the first
    # corridor; a coarse cost fixture deliberately supplies the straight course.
    z, y, x = np.ogrid[:512, :192, :192]
    obstacle = (np.abs(z - barrier_z) * 0.8 < 2) & (
        ((y - 96) * 0.65) ** 2 + ((x - 96) * 0.65) ** 2 < 4.8**2
    )
    volume[obstacle] = 1400
    original = tracking._coarse

    def discovery(*args):
        result, spacing = original(*args)
        line = tuple(
            tuple(np.array(anchors[0]) + (np.array(anchors[-1]) - anchors[0]) * f)
            for f in np.linspace(0, 1, 160)
        )
        return replace(result, reference=line), spacing

    monkeypatch.setattr(tracking, "_coarse", discovery)
    result = track(volume, TrackingRequest(source, (anchors[0], anchors[-1])))
    if barrier_z == 245:
        assert result.corridor_retries >= 1
    voxels = np.rint(
        (np.asarray(result.reference) - source.origin)
        @ np.linalg.inv(
            np.column_stack((source.slice_step, source.row_step, source.column_step))
        ).T
    ).astype(int)
    assert np.all(volume[tuple(voxels.T)] < 1000)


def test_native_refinement_cancel_and_stale_long_result():
    source, volume, anchors, _ = long_phantom()
    cancel = Event()

    def progress(message):
        if message.startswith("Native corridor"):
            cancel.set()

    request = TrackingRequest(source, (anchors[0], anchors[-1]))
    with pytest.raises(TrackingCancelled):
        track(volume, request, cancel, progress)
    result = track(volume, request)
    service = VascularService()
    session = TrackingSession(service.annotations.case_id, source)
    session.set_point("start", anchors[0])
    session.set_point("end", anchors[-1])
    revision = session.revision
    session.set_point("guide", anchors[1])
    assert not session.receive(revision, result) and not service.dirty


def test_processing_ordered_bound_exact_guidance_duplicates_and_reversal():
    from test_vascular_tracking import phantom

    source, volume, anchors = phantom(curve=False)
    # Uniform enhanced local support; reversals must not be collapsed or reordered.
    a, b, c = (anchors[0], anchors[1], tuple(np.add(anchors[0], (7.0, 0, 0))))
    request = TrackingRequest(source, (a, b, c))
    reference = (
        a,
        a,
        tuple(np.add(a, (5.0, 0.3, 0))),
        b,
        tuple(np.add(c, (1.0, 0, 0))),
        c,
    )
    points, support, deviation, _ = _process(
        reference, request, volume, _Budget(Event()), 20.0
    )
    assert points.index(a) < points.index(b) < points.index(c)
    assert deviation <= 0.6
    assert all(
        np.linalg.norm(np.subtract(a, b)) >= 0.01 for a, b in zip(points, points[1:])
    )
    from piriview.vascular.models import VesselPath

    path = VesselPath(
        "reverse",
        "Reverse",
        "case",
        source,
        points,
        smooth=True,
        smooth_support=support,
    )
    geometry = parameterize_path(path, 0.1)
    assert np.isfinite(geometry.normals).all() and np.isfinite(geometry.tangents).all()


@pytest.mark.parametrize("first", [False, True])
def test_long_captured_extension_preserves_every_established_chord_and_atomic_history(
    first,
):
    source, volume, anchors, center = long_phantom()
    service = VascularService()
    session = TrackingSession(service.annotations.case_id, source)
    session.set_point("start", anchors[0])
    session.set_point("end", anchors[-1])
    session.receive(session.revision, track(volume, session.request()))
    old = session.accept(service)
    service.mark_saved()
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    index = 6 if first else 505
    target = tuple(b @ (index, *center(index)) + source.origin)
    extension = TrackingSession(service.annotations.case_id, source, old, first)
    extension.set_point("end", target)
    result = track(volume, extension.request())
    assert extension.receive(extension.revision, result)
    new = extension.accept(service)
    assert new.path_id == old.path_id and new.source == old.source
    if first:
        assert new.curve[-len(old.curve) :] == old.curve
        assert new.curve[: len(result.curve)] == tuple(reversed(result.curve))
    else:
        assert new.curve[: len(old.curve)] == old.curve
        assert new.curve[-len(result.curve) :] == result.curve
    assert (
        VascularAnnotations.from_dict(service.annotations.to_dict())
        == service.annotations
    )
    service.undo()
    assert service.get(old.path_id) == old and not service.dirty
    service.redo()
    assert service.get(old.path_id) == new


def test_genuine_discovery_resource_limit_is_explicit_without_allocating_source():
    source = PathSource(
        "huge-domain",
        (10000, 10000, 10000),
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
    )
    # A scalar broadcast is enough: rejection must occur before source copying.
    volume = np.broadcast_to(np.float32(20.0), source.shape)
    request = TrackingRequest(source, ((1.0, 1.0, 1.0), (9998.0, 9998.0, 9998.0)))
    with pytest.raises(ValueError, match="2 million samples at up to 4 mm"):
        track(volume, request)


def test_native_refinement_unsigned_decreasing_enhancement():
    source, volume, anchors, _ = long_phantom(curved=False)
    z = np.arange(source.shape[0])[:, None, None]
    volume = np.where(volume > 100, 310 - z / 4, 20).astype(np.uint16)
    result = track(volume, TrackingRequest(source, (anchors[0], anchors[-1])))
    assert result.coarse_spacing_mm and result.deviation_mm <= 0.6
    assert result.points[0] == anchors[0] and result.points[-1] == anchors[-1]


def test_long_guided_aortic_arch_returning_in_slice_direction():
    source, _, _, _ = long_phantom(curved=False)
    z, y, x = np.ogrid[:512, :192, :192]
    transverse = ((x - 96) * 0.65) ** 2
    left = ((y - 58) * 0.65) ** 2 + transverse <= 7.5**2
    right = ((y - 132) * 0.65) ** 2 + transverse <= 7.5**2
    ring = (
        np.hypot((z - 420) * 0.8, (y - 95) * 0.65) - 24.05
    ) ** 2 + transverse <= 7.5**2
    volume = np.where(
        (((left | right) & (z <= 420)) | (ring & (z >= 420))), 250.0, 20.0
    ).astype(np.float32)
    dataset = dataset_for(source, volume)
    source = PathSource.from_dataset(dataset)
    b = np.column_stack((source.slice_step, source.row_step, source.column_step))
    anchors = tuple(
        tuple(b @ v + source.origin)
        for v in ((60, 58, 96), (420 + 24.05 / 0.8, 95, 96), (90, 132, 96))
    )
    result = track(volume, TrackingRequest(source, anchors))
    assert all(a in result.points for a in anchors)
    assert len(result.points) < 240 and result.deviation_mm <= 0.6
    voxels = (np.asarray(result.reference) - source.origin) @ np.linalg.inv(b).T
    guide_index = result.reference.index(anchors[1])
    assert np.max(voxels[:, 0]) > 449 and voxels[0, 0] == pytest.approx(60)
    assert voxels[-1, 0] == pytest.approx(90) and guide_index > len(voxels) / 3
    from piriview.vascular.models import VesselPath

    path = VesselPath(
        "arch",
        "Arch",
        "case",
        source,
        result.points,
        smooth=True,
        smooth_support=result.support,
    )
    geometry = parameterize_path(path, 0.5)
    for surface in (
        straightened_reslice(geometry, dataset, 10.0, 0.65),
        stretched_reslice(geometry, dataset, 10.0, 0.65, 0.0),
    ):
        assert np.nanmin(np.nanmax(surface.values, axis=1)) > 200
    assert geometry.length_mm > 600
    print(
        json.dumps(
            dict(
                arch_seconds=result.seconds,
                arch_length_mm=geometry.length_mm,
                arch_regions=len(result.regions),
                arch_visits=result.visited,
                arch_controls=len(result.points),
            )
        )
    )
