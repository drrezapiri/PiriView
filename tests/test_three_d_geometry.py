"""Physical adapter regressions independent of any graphics context."""
from itertools import product
import numpy as np
import pytest

from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.transforms import RigidTransform
from piriview.three_d.geometry import scene_affine, grid_bounds, transform_points
from piriview.three_d.phantom import make_phantom


@pytest.mark.parametrize('sign', [1, -1])
def test_affine_matches_existing_patient_geometry_and_rigid_transform(sign):
    geometry = VolumeGeometry((31., -8., 19.), (.3, .2, 2.5), (-.4, 1.5, .1), (sign*.7, .1, 0.))
    mapping = RigidTransform.from_controls((11., -9., 4.), (13., -22., 17.))
    affine = scene_affine(geometry, mapping)
    points = np.array([[0., 0., 0.], [4., 2., 9.], [.5, 1.5, 2.5]])
    expected = [mapping.point(geometry.patient_point(z, y, x)) for x, y, z in points]
    np.testing.assert_allclose(transform_points(points, affine), expected, atol=1e-10)
    corners = np.array([mapping.point(geometry.patient_point(z, y, x))
                        for x, y, z in product((0, 4), (0, 3), (0, 2))])
    np.testing.assert_allclose(grid_bounds((3, 4, 5), affine),
        np.stack((corners.min(0), corners.max(0)), axis=1).ravel(), atol=1e-10)
    assert not affine.flags.writeable


def test_phantom_mapping_returns_distinct_pet_frame_to_ct_without_mutating_data():
    p = make_phantom()
    np.testing.assert_allclose(p.pet_affine, p.ct_affine, atol=1e-12)
    assert p.ct.shape == (32, 40, 48)
    assert all(not a.flags.writeable for a in (p.ct, p.pet, p.mask))
    assert p.ct[14, 16, 17] == 900 and p.pet[16, 20, 31] == 8


def test_degenerate_geometry_and_invalid_shapes_rejected():
    with pytest.raises(ValueError):
        scene_affine(VolumeGeometry((0,0,0), (0,0,0), (0,1,0), (1,0,0)), RigidTransform())
    for shape in [(0, 2, 2), (2, 2), (2., 2, 2)]:
        with pytest.raises(ValueError):
            grid_bounds(shape, np.eye(4))
    assert grid_bounds((1, 1, 1), np.eye(4), voxel_faces=True) == (-.5, .5, -.5, .5, -.5, .5)


def test_vtk_grid_order_and_surface_bounds_preserve_small_boundary_labels():
    pytest.importorskip('vtk')
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import image_data, surface_actor
    volume = np.arange(60, dtype=np.float32).reshape(3, 4, 5)
    image = image_data(volume)
    assert image.GetDimensions() == (5, 4, 3)
    assert image.GetScalarComponentAsDouble(4, 2, 1, 0) == volume[1, 2, 4]
    np.testing.assert_array_equal(vtk_to_numpy(image.GetPointData().GetScalars()).reshape(volume.shape), volume)
    affine = np.diag([.7, 1.5, 2.5, 1.]); affine[:3, 3] = (8., -13., 21.)
    single = np.zeros((3, 4, 5), dtype=np.uint8); single[0, 0, 0] = 1
    before = single.copy()
    actor = surface_actor(single, affine)
    np.testing.assert_allclose(actor.GetBounds(), [7.65, 8.35, -13.75, -12.25, 19.75, 22.25], atol=1e-5)
    assert actor.GetMapper().GetInput().GetNumberOfCells() > 0
    np.testing.assert_array_equal(single, before)


def test_vtk_cut_plane_uses_half_voxel_edges_and_exact_gray_texture():
    pytest.importorskip('vtk')
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import image_plane
    from piriview.rendering.grayscale import render_grayscale_slice
    pixels = np.array([[-150., 50., 250.], [250., 0., -150.]], dtype=np.float32)
    actor = image_plane(pixels, np.eye(4), 4)
    actor.GetMapper().Update()
    np.testing.assert_allclose(actor.GetBounds(), [-.5, 2.5, -.5, 1.5, 4., 4.])
    texture = vtk_to_numpy(actor.GetTexture().GetInput().GetPointData().GetScalars())
    np.testing.assert_array_equal(texture.reshape(pixels.shape), render_grayscale_slice(pixels, window_center=50, window_width=400))
    assert actor.GetForceOpaque() and actor.GetProperty().GetOpacity() == 1.


@pytest.mark.parametrize('orientation,index,shape2d,bounds', [
    ('axial', 1, (4, 5), [-.5, 4.5, -.5, 3.5, 1., 1.]),
    ('coronal', 2, (3, 5), [-.5, 4.5, 2., 2., -.5, 2.5]),
    ('sagittal', 3, (3, 4), [3., 3., -.5, 3.5, -.5, 2.5]),
])
def test_patient_cut_planes_follow_native_axes_and_label_colors(orientation, index, shape2d, bounds):
    pytest.importorskip('vtk')
    from vtk.util.numpy_support import vtk_to_numpy
    from piriview.three_d.backend_vtk import label_plane, plane_pixels
    from piriview.three_d.models import SceneLabel
    values = np.zeros((3, 4, 5), dtype=np.int16); values[1, 2, 3] = 7
    assert plane_pixels(values, orientation, index).shape == shape2d
    actor = label_plane(values, np.eye(4), orientation, index, (SceneLabel(7, 'Target', (12, 34, 56)),))
    actor.GetMapper().Update(); np.testing.assert_allclose(actor.GetBounds(), bounds)
    rgb = vtk_to_numpy(actor.GetTexture().GetInput().GetPointData().GetScalars()).reshape(*shape2d, 3)
    expected = np.zeros((*shape2d, 3), dtype=np.uint8)
    expected[plane_pixels(values, orientation, index) == 7] = (12, 34, 56)
    np.testing.assert_array_equal(rgb, expected)
