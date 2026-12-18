"""Read-only mapping between validated image spaces; no registration inference."""
from dataclasses import dataclass

from piriview.imaging.relationships import coordinate_basis, CoordinateBasis
from piriview.imaging.transforms import RigidTransform


@dataclass(frozen=True)
class CoordinateMapping:
    transform: RigidTransform | None
    description: str


def matching_physical_grids(source, target):
    """Compare basis and physical extent, without creating a coordinate link."""
    import numpy as np
    from itertools import product
    from piriview.imaging.segmentation_geometry import reference_affine
    if source.shape != target.shape or source.mpr_geometry is None or target.mpr_geometry is None:
        return False
    delta = reference_affine(source) - reference_affine(target)
    corners = np.array([(*xyz, 1) for xyz in product(*[(0, max(1, n - 1)) for n in source.shape[::-1]])])
    return bool(np.max(np.linalg.norm(corners @ delta[:3].T, axis=1)) <= 1e-3)


def image_coordinate_mapping(source, target, link=None):
    if source is None or target is None:
        return CoordinateMapping(None, "Pending: load both images to check alignment")
    if source.mpr_geometry is None or target.mpr_geometry is None:
        return CoordinateMapping(None, "Pending: valid physical volume geometry is required")
    if source.dataset_id == target.dataset_id:
        return CoordinateMapping(RigidTransform(), "Ready: reference image")
    basis = coordinate_basis(source.mpr_geometry.frame_of_reference_uid,
        target.mpr_geometry.frame_of_reference_uid, source_dataset_id=source.dataset_id,
        target_dataset_id=target.dataset_id, coordinate_link=link)
    if basis is None:
        return CoordinateMapping(None, "Pending: no approved coordinate relationship; review alignment")
    transform = (link.mapping(source.dataset_id) if basis in (
        CoordinateBasis.USER_COORDINATES, CoordinateBasis.MANUAL_ALIGNMENT) else RigidTransform())
    return CoordinateMapping(transform, "Ready: " + basis.value)
