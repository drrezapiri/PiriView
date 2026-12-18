"""Reusable spatial slice matching; no modality, navigation, pixels, or Qt.

Callers supply validated regular volume geometry and a separate dataset-pair
policy. The source plane centre is the anchor; this does not move a crosshair.
"""

from dataclasses import dataclass
from enum import Enum

import numpy as np

from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.relationships import CoordinateBasis, CoordinateLink, coordinate_basis
from piriview.imaging.transforms import RigidTransform

# Preserve the scrolling API name while all spatial tools share one definition.
SliceMatchBasis = CoordinateBasis


class SliceMatchReason(str, Enum):
    MATCHED = "Patient position matched"
    UNSUPPORTED_PAIR = "Cross-series sync supports PET/CT pairs or the approved source pair of a committed Fusion"
    DIFFERENT_ORIENTATION = "Select the same orientation in both views"
    MISSING_GEOMETRY = "Sync needs valid regular volume geometry in both views"
    MISSING_FRAME = "Frame of reference is missing"
    DIFFERENT_FRAME = "Frames of reference differ; link known aligned series or register them"
    NONPARALLEL = "Displayed planes are not parallel"
    OUTSIDE_COVERAGE = "Source plane centre is outside target coverage"
    OUTSIDE_PLANE_COVERAGE = "Displayed plane is outside target coverage or has no overlapping field"


@dataclass(frozen=True)
class SliceMatch:
    reason: SliceMatchReason
    slice_index: int | None = None
    distance_mm: float | None = None
    basis: SliceMatchBasis | None = None


def _plane_polygon(geometry, shape, axis, index, coverage=None):
    """Finite cell-edge plane footprint, optionally clipped to the actual volume.

    Oblique display stacks can extend outside their original volume. Clip their
    rectangle in plane coordinates against all six native-volume halfspaces.
    """
    axes = [a for a in range(3) if a != axis]
    polygon = np.array([[-.5,-.5],[shape[axes[0]]-.5,-.5],
                        [shape[axes[0]]-.5,shape[axes[1]]-.5],[-.5,shape[axes[1]]-.5]])
    position = [0.,0.,0.];position[axis] = index
    origin = np.asarray(geometry.patient_point(*position))
    steps = np.asarray((geometry.slice_step,geometry.row_step,geometry.column_step))[axes].T
    if coverage is not None:
        volume, bounds = coverage
        inverse = np.linalg.inv(np.column_stack((volume.slice_step,volume.row_step,volume.column_step)))
        offset = inverse @ (origin-volume.origin)
        matrix = inverse @ steps
        for a in range(3):
            for sign, limit in ((1.,-.5),(-1.,-(bounds[a]-.5))):
                if len(polygon)<3:return np.empty((0,3))
                distances = sign*(polygon@matrix[a]+offset[a])-limit
                clipped=[]
                previous, dp = polygon[-1], distances[-1]
                for point, distance in zip(polygon,distances):
                    if (distance>=-1e-9)!=(dp>=-1e-9):
                        clipped.append(previous+(point-previous)*(dp/(dp-distance)))
                    if distance>=-1e-9:clipped.append(point)
                    previous,dp=point,distance
                polygon=np.asarray(clipped).reshape(-1,2)
    return polygon@steps.T+origin


def _footprints_overlap(first, second, normal, row):
    """Positive-area overlap of two convex parallel footprints (SAT, in mm)."""
    if len(first)<3 or len(second)<3:return False
    u=row/np.linalg.norm(row);v=np.cross(normal,u)
    basis=np.column_stack((u,v));origin=second[0]
    a,b=(p-origin for p in (first,second))
    a,b=a@basis,b@basis
    for polygon in (a,b):
        for edge in np.roll(polygon,-1,axis=0)-polygon:
            length=np.linalg.norm(edge)
            if length<1e-12:continue
            direction=np.array([-edge[1],edge[0]])/length
            pa,pb=a@direction,b@direction
            if min(pa.max(),pb.max())-max(pa.min(),pb.min())<=1e-7:return False
    return True


def match_parallel_slice(
    source: VolumeGeometry | None,
    source_shape: tuple[int, int, int],
    source_axis: int,
    source_index: int,
    target: VolumeGeometry | None,
    target_shape: tuple[int, int, int],
    target_axis: int,
    *,
    coordinate_link: CoordinateLink | None = None,
    source_dataset_id: str = "",
    target_dataset_id: str = "",
    plane_overlap: bool = False,
    source_coverage=None,
    target_coverage=None,
) -> SliceMatch:
    """Find the nearest bounded plane without an index or registration fallback.

    Parallel/anti-parallel normals must agree within 1e-4 in cross-product norm.
    Coverage includes half a voxel beyond outer voxel centres, plus 0.01 mm for
    decimal rounding. A source centre outside *any* target axis is skipped; this
    conservative rule is retained for existing PET/CT navigation. Fusion callers
    opt into finite plane-footprint overlap, with strict physical parallelism
    and optional clipping to actual source/target coverage.
    Exact midpoint ties select the lower target index, as in the donor matcher.
    Different frame IDs need an explicit relationship bound to both datasets and
    their original frame IDs. Geometry similarity never establishes that link.
    """
    if source is None or target is None:
        return SliceMatch(SliceMatchReason.MISSING_GEOMETRY)
    for shape, axis in ((source_shape, source_axis), (target_shape, target_axis)):
        if (len(shape) != 3 or any(type(v) is not int or v < 1 for v in shape)
                or type(axis) is not int or axis not in (0, 1, 2)):
            raise ValueError("Slice matching needs a positive 3D shape and spatial axis")
    if type(source_index) is not int or not 0 <= source_index < source_shape[source_axis]:
        raise ValueError("Source slice must be a bounded integer index")
    source_uid = source.frame_of_reference_uid.strip()
    target_uid = target.frame_of_reference_uid.strip()
    if not source_uid or not target_uid:
        return SliceMatch(SliceMatchReason.MISSING_FRAME)
    basis = coordinate_basis(source_uid, target_uid, coordinate_link=coordinate_link,
                             source_dataset_id=source_dataset_id, target_dataset_id=target_dataset_id)
    if basis is None:
        return SliceMatch(SliceMatchReason.DIFFERENT_FRAME)

    source_steps = np.asarray((source.slice_step, source.row_step, source.column_step))
    mapping = (coordinate_link.mapping(source_dataset_id)
               if coordinate_link is not None and coordinate_link.applies_to(
                   source_dataset_id, target_dataset_id, source_uid, target_uid) else RigidTransform())
    source_steps = source_steps @ np.asarray(mapping.rotation).reshape(3, 3).T
    target_steps = np.asarray((target.slice_step, target.row_step, target.column_step))
    source_normal = source_steps[source_axis] / np.linalg.norm(source_steps[source_axis])
    target_normal = target_steps[target_axis] / np.linalg.norm(target_steps[target_axis])
    if plane_overlap:
        source_axes=[a for a in range(3) if a!=source_axis]
        target_axes=[a for a in range(3) if a!=target_axis]
        source_normal=np.cross(*source_steps[source_axes]);source_normal/=np.linalg.norm(source_normal)
        target_normal=np.cross(*target_steps[target_axes]);target_normal/=np.linalg.norm(target_normal)
    if np.linalg.norm(np.cross(source_normal, target_normal)) > 1e-4 and (plane_overlap or mapping.is_identity):
        return SliceMatch(SliceMatchReason.NONPARALLEL, basis=basis)

    centre = [(size - 1) / 2 for size in source_shape]
    centre[source_axis] = source_index
    point = mapping.point(source.patient_point(*centre))
    coordinates = np.asarray(target.voxel_coordinates(point))
    tolerance = 0.01 / np.asarray(target.spacing)
    axis_spacing=target.spacing[target_axis]
    if plane_overlap:
        axis_spacing=abs(float(target_normal@target_steps[target_axis]))
        tolerance[target_axis]=.01/axis_spacing
    coverage_coordinates=coordinates[[target_axis]] if plane_overlap else coordinates
    coverage_shape=np.asarray(target_shape)[[target_axis]] if plane_overlap else np.asarray(target_shape)
    coverage_tolerance=tolerance[[target_axis]] if plane_overlap else tolerance
    if (not np.isfinite(coordinates).all()
            or np.any(coverage_coordinates < -0.5 - coverage_tolerance)
            or np.any(coverage_coordinates > coverage_shape - 0.5 + coverage_tolerance)):
        return SliceMatch(SliceMatchReason.OUTSIDE_PLANE_COVERAGE if plane_overlap else SliceMatchReason.OUTSIDE_COVERAGE, basis=basis)
    coordinate = float(coordinates[target_axis])
    # Compare the two neighbours, with a tiny tolerance for floating-point ties.
    lower = int(np.floor(coordinate))
    nearest = lower if coordinate - lower <= 0.5 + 1e-9 else lower + 1
    index = max(0, min(nearest, target_shape[target_axis] - 1))
    if plane_overlap:
        source_polygon=mapping.points(_plane_polygon(source,source_shape,source_axis,source_index,source_coverage))
        target_polygon=_plane_polygon(target,target_shape,target_axis,index,target_coverage)
        if not _footprints_overlap(source_polygon,target_polygon,target_normal,target_steps[target_axes[0]]):
            return SliceMatch(SliceMatchReason.OUTSIDE_PLANE_COVERAGE,basis=basis)
    return SliceMatch(SliceMatchReason.MATCHED, index,
                      abs(coordinate - index) * axis_spacing, basis)
