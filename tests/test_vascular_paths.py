"""Physical vessel geometry, independent annotations and deterministic derived curves."""
from dataclasses import replace
import json
import numpy as np
import pytest
from piriview.imaging.geometry import PlaneGeometry
from piriview.vascular.models import PathSource, VesselPath, VascularAnnotations, smooth_points
from piriview.vascular.service import VascularService
from piriview.vascular.projection import PathPlane, clipped_segments, projected_geometry


@pytest.fixture
def source():
    angle = np.deg2rad(31)
    return PathSource('image-A', (40, 50, 60), (13., -22., 6.), (1.5, 0., 2.598076211),
                      (0., 1.7, 0.), (-.692820323, 0., .4), 'frame-A')


def physical(source, z, row, column):
    return tuple(np.asarray(source.origin) + np.column_stack((source.slice_step, source.row_step,
                 source.column_step)) @ [z, row, column])


def path(source):
    return VesselPath('path-a', 'Vessel A', 'case-a', source,
                      tuple(physical(source, *p) for p in ((3, 4, 5), (8, 6, 10), (12, 18, 20))))


def test_order_precise_move_insert_delete_and_other_points_unchanged(source):
    service = VascularService(); service.restore(VascularAnnotations('case-a'))
    item = path(source); service.put(item); service.select(item.path_id)
    moved = physical(source, 8, 9, 12)
    service.move(1, moved)
    assert service.get().points == (item.points[0], moved, item.points[2])
    middle = tuple((np.asarray(item.points[0])+moved)/2)
    service.insert(0, middle)
    assert service.get().points == (item.points[0], middle, moved, item.points[2])
    service.delete_point()
    assert service.get().points == (item.points[0], moved, item.points[2])
    service.undo(); assert len(service.annotations.paths[0].points) == 4
    service.redo(); assert len(service.annotations.paths[0].points) == 3


def test_drawing_duplicates_minimum_and_cancel_return_to_clean(source):
    service = VascularService(); saved = service.annotations
    service.new(source); assert service.dirty
    p = physical(source, 3, 4, 5)
    assert service.add(p)
    assert not service.add(tuple(np.asarray(p)+.0001))
    with pytest.raises(ValueError, match='2–4096'):
        service.finish()
    service.cancel(); assert not service.dirty and service.annotations == saved
    service.new(source); service.add(p); service.add(physical(source, 10, 8, 3)); service.finish()
    item = service.get(); assert item.points[0] == p and not item.smooth and item.visible
    with pytest.raises(ValueError, match='at least two'):
        service.selected_point = 0; service.delete_point()


def test_smoothing_is_reversible_bounded_endpoint_preserving_and_deterministic(source):
    original = path(source)
    smoothed = replace(original, smooth=True)
    assert original.points == smoothed.points
    assert smoothed.curve == smooth_points(original.points, 2)
    assert smoothed.curve[0] == original.points[0] and smoothed.curve[-1] == original.points[-1]
    vertices = np.asarray(original.points); curve = np.asarray(smoothed.curve)
    assert np.all(curve >= vertices.min(0)-1e-10) and np.all(curve <= vertices.max(0)+1e-10)
    assert replace(smoothed, smooth=False).curve == original.points
    edited = replace(smoothed, points=(original.points[0], physical(source, 8, 10, 11), original.points[2]))
    assert edited.curve != smoothed.curve and edited.points[0] == original.points[0]
    assert smooth_points(original.points[:2]) == original.points[:2]
    assert smooth_points(()) == ()


def test_round_trip_multiple_sources_case_isolation_and_dirty(source):
    a = path(source)
    b = replace(a, path_id='path-b', name='Other image', source=replace(source, image_id='image-B'), visible=False, smooth=True)
    collection = VascularAnnotations('case-a', (a, b))
    payload = json.loads(json.dumps(collection.to_dict()))
    assert VascularAnnotations.from_dict(payload) == collection
    service = VascularService(); service.restore(collection)
    assert not service.dirty
    service.select(a.path_id); service.update(name='Renamed'); assert service.dirty
    service.undo(); assert not service.dirty
    service.redo(); service.mark_saved(); assert not service.dirty
    with pytest.raises(ValueError, match='different case'):
        replace(collection, case_id='another-case')
    service.restore(); assert not service.annotations.paths and not service.dirty


@pytest.mark.parametrize('field,value', [('schema_version', 22), ('paths', {}), ('case_id', '')])
def test_malformed_collection_is_rejected(source, field, value):
    payload = json.loads(json.dumps(VascularAnnotations('case-a', (path(source),)).to_dict()))
    payload[field] = value
    with pytest.raises(ValueError):
        VascularAnnotations.from_dict(payload)


def test_invalid_geometry_nonfinite_source_and_duplicate_ids(source):
    with pytest.raises(ValueError):
        replace(source, slice_step=(0., 0., 0.))
    with pytest.raises(ValueError):
        replace(path(source), points=((np.nan, 1., 2.), (0., 0., 0.)))
    with pytest.raises(ValueError, match='Duplicate'):
        VascularAnnotations('case-a', (path(source), path(source)))
    with pytest.raises(ValueError, match='outside'):
        replace(path(source), points=((1e7, 0., 0.), path(source).points[1]))


def test_slice_clipping_never_flattens_remote_geometry_and_handles_crossings():
    src = PathSource('x', (30, 30, 30), (0., 0., 0.), (0., 0., 3.), (0., 2., 0.), (.5, 0., 0.))
    geom = PlaneGeometry((0., 0., 9.), src.row_step, src.column_step)
    plane = PathPlane(src, geom, (30, 30), 1.5, ())
    remote = ((1., 2., 1.), (4., 8., 2.))
    assert clipped_segments(remote, plane) == ()
    crossing = ((1., 2., 0.), (4., 8., 18.))
    segments = clipped_segments(crossing, plane)
    assert len(segments) == 1
    assert abs(plane.signed_distance(segments[0][1])) == pytest.approx(1.5)
    assert abs(plane.signed_distance(segments[0][2])) == pytest.approx(1.5)
    lines, handles = projected_geometry(crossing, crossing, plane)
    assert len(lines) == 1 and not handles
    point = plane.point(4., 8.)
    assert point == (4., 8., 9.) and plane.pixel(point) == pytest.approx((4., 8.))


def test_oblique_plane_movement_preserves_normal_coordinate(source):
    geom = PlaneGeometry(physical(source, 6, 7, 8), source.row_step, source.column_step)
    plane = PathPlane(source, geom, (20, 20), 2., ())
    original = np.asarray(geom.patient_point(3, 4)) + plane.normal * .7
    shifted = original + np.asarray(geom.patient_point(8, 10)) - geom.patient_point(3, 4)
    assert plane.signed_distance(tuple(shifted)) == pytest.approx(.7)


def test_drag_is_one_undoable_operation_and_cancel_restores_original(source):
    s = VascularService(); item = path(source); s.restore(VascularAnnotations('case-a', (item,))); s.select(item.path_id)
    s.begin_edit()
    for row in (9, 10, 11):
        s.move(1, physical(source, 8, row, 10))
    assert s.dirty
    s.end_edit(); s.undo(); assert s.annotations.paths[0] == item and not s.dirty
    s.select(item.path_id); s.begin_edit(); s.move(1, physical(source, 8, 12, 10)); s.end_edit(cancel=True)
    assert not s.dirty and s.get().points == item.points


@pytest.mark.parametrize('after', [0, 1, 2])
@pytest.mark.parametrize('smooth', [False, True])
def test_insert_after_any_control_point_preserves_source_settings_and_history(source, after, smooth):
    service = VascularService()
    original = replace(path(source), smooth=smooth, smoothing_iterations=3)
    collection = VascularAnnotations('case-a', (original,))
    service.restore(collection); service.select(original.path_id); service.select_point(after)
    inserted = physical(source, 27, 33, 41)
    service.insert(service.selected_point, inserted)
    edited = service.get()
    assert edited.points == (*original.points[:after + 1], inserted, *original.points[after + 1:])
    assert replace(edited, points=original.points) == original
    assert edited.curve == (smooth_points(edited.points, 3) if smooth else edited.points)
    assert service.selected_point == after + 1 and service.dirty
    service.undo(); assert service.annotations == collection and not service.dirty
    service.redo(); assert service.annotations.paths == (edited,) and service.dirty


def test_insert_requires_selected_valid_point_and_rejects_invalid_physical_locations(source):
    service = VascularService(); original = path(source)
    service.restore(VascularAnnotations('case-a', (original,))); service.select(original.path_id)
    for index in (None, -1, 3, True):
        with pytest.raises(ValueError, match='control point'):
            service.insert(index, physical(source, 27, 33, 41))
        with pytest.raises(ValueError, match='control point'):
            service.select_point(index)
    with pytest.raises(ValueError, match='outside'):
        service.insert(1, (1e7, 0., 0.))
    assert service.get() == original and not service.dirty and not service.can_undo
