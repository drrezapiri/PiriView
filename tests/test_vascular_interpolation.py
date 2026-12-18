"""Exact anchors, conservative interpolation and explicitly retained legacy curves."""
from dataclasses import replace
import numpy as np
import pytest
from piriview.vascular.interpolation import INTERPOLATING_METHOD, interpolating_points
from piriview.vascular.models import VascularAnnotations, smooth_points
from piriview.vascular.service import VascularService
from test_vascular_paths import source as source, path


@pytest.mark.parametrize('points', [((0.,0.,0.), (2.,3.,0.), (7.,4.,1.), (9.,9.,4.)),
    ((0.,0.,0.), (.01,0.,0.), (30.,1.,0.), (31.,20.,0.)),
    ((0.,0.,0.), (1.,0.,0.), (.001,.001,0.), (0.,4.,0.)),
    ((0.,0.,0.), (1e-14,0.,0.), (1.,0.,0.)),
    ((0.,0.,0.), (0.,0.,0.), (1.,1.,1.))])
def test_interpolation_contains_exact_anchors_and_is_locally_bounded(points):
    curve = interpolating_points(points)
    assert curve[::16] == points and curve[0] == points[0] and curve[-1] == points[-1]
    assert np.isfinite(curve).all() and interpolating_points(points) is curve
    for index, (a, b) in enumerate(zip(np.asarray(points), np.asarray(points)[1:])):
        segment = np.asarray(curve[index*16:(index+1)*16+1])
        length = np.linalg.norm(b-a)
        if length <= 1e-9:
            assert np.max(np.linalg.norm(segment-a, axis=1)) <= 1e-9
        else:
            direction=(b-a)/length
            along=(segment-a)@direction
            assert np.all(np.diff(along) >= -1e-10)
            assert np.max(np.linalg.norm(segment-a-along[:,None]*direction,axis=1)) <= .15*length+1e-10


def test_regular_curve_is_interpolating_and_not_always_piecewise_straight():
    points=((0.,0.,0.), (5.,3.,0.), (10.,0.,0.), (15.,3.,0.))
    curve=interpolating_points(points)
    assert curve[::16]==points
    assert np.linalg.norm(np.asarray(curve[8])-(np.asarray(points[0])+points[1])/2) > .01


def test_short_degenerate_and_invalid_interpolation():
    assert interpolating_points(()) == ()
    for points in (((0.,0.,0.),), ((0.,0.,0.), (1.,2.,3.))):
        assert interpolating_points(points)==points
    with pytest.raises(ValueError): interpolating_points(((0.,0.,0.),(float('nan'),1.,0.),(2.,2.,2.)))


def test_legacy_method_remains_exact_until_explicit_conversion_and_undo(source):
    old=replace(path(source),smooth=True)
    collection=VascularAnnotations('case-a',(old,))
    decoded=VascularAnnotations.from_dict(collection.to_dict() | {'paths': [__import__('dataclasses').asdict(old)]})
    assert decoded.paths[0].smoothing_method=='chaikin-v1'
    assert decoded.paths[0].curve==smooth_points(old.points,old.smoothing_iterations)
    s=VascularService();s.restore(decoded);s.select(old.path_id)
    assert not s.dirty
    s.smooth();new=s.get()
    assert new.smoothing_method==INTERPOLATING_METHOD and new.points==old.points
    assert new.curve[::16]==old.points and s.dirty
    s.undo();assert s.annotations==decoded and not s.dirty
    s.redo();s.select(old.path_id)
    s.update(smooth=False);assert s.get().curve==old.points
    s.smooth();assert s.get().curve==new.curve
    moved=tuple(np.asarray(old.points[1])+(.1,0,0))
    s.move(1,moved)
    assert s.get().curve[16]==moved and s.get().points[0]==old.points[0]
