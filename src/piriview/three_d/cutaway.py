"""Display-only native cut planes in the mask's physical scene frame.

The scalar image keeps its original sampling lattice. Labels are sampled nearest
at its pixel centers, with half-voxel coverage, through the complete two affines.
No label volume or scalar source is resampled or modified in place.
"""
import numpy as np

from piriview.three_d.geometry import transform_points


def plane_equation(affine, orientation, index, keep_positive=True):
    axis = {'axial': 2, 'coronal': 1, 'sagittal': 0}[orientation]
    voxel = np.zeros(3); voxel[axis] = index
    origin = transform_points(voxel, affine)
    # A sheared slice step is not a plane normal. The inverse-transpose is.
    normal = np.linalg.inv(affine[:3, :3])[axis].copy()
    normal /= np.linalg.norm(normal)
    if not keep_positive:
        normal *= -1
    return origin, normal


def sampled_plane_labels(mask, mask_affine, source_shape, source_affine, orientation, index):
    """Read nearest labels in source-plane display order, with bounded tiles."""
    nz, ny, nx = source_shape
    height, width = {'axial': (ny, nx), 'coronal': (nz, nx), 'sagittal': (nz, ny)}[orientation]
    result = np.zeros((height, width), dtype=mask.dtype)
    mapping = np.linalg.solve(mask_affine, source_affine)
    limits = np.asarray(mask.shape[::-1])
    for start in range(0, height, 128):
        rows, columns = np.mgrid[start:min(start + 128, height), :width]
        fixed = np.full(rows.shape, index)
        if orientation == 'axial':
            xyz = np.stack((columns, rows, fixed), axis=-1)
        elif orientation == 'coronal':
            xyz = np.stack((columns, fixed, nz - 1 - rows), axis=-1)
        else:
            xyz = np.stack((fixed, columns, nz - 1 - rows), axis=-1)
        coordinates = transform_points(xyz, mapping)
        inside = np.all((coordinates >= -.5) & (coordinates < limits - .5), axis=-1)
        # Round only bounded coordinates, avoiding overflow for far-away grids.
        indices = np.floor(coordinates[inside] + .5).astype(np.intp)
        tile = result[start:start + rows.shape[0]]
        tile[inside] = mask[indices[:, 2], indices[:, 1], indices[:, 0]]
    return result
