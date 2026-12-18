"""Versioned, source-aligned slice interchange; no image payload or Qt dependency."""

import json

import numpy as np

from piriview.ai.execution.geometry import geometry_digest
from piriview.imaging.mpr import ORIENTATIONS


SCHEMA = "piriview.slice_metadata.v1"


def serialize_slice_metadata(image, *, case_id, case_name, image_id, content_sha256,
                             axis, index):
    """Identify one orthogonal source voxel plane using original LPS geometry.

    Axes are source-array axes (z, y, x), not promises of anatomical alignment.
    The world point is the plane's centre voxel, which unambiguously locates it
    even when its normal is not aligned with a patient coordinate axis.
    """
    geometry = image.mpr_geometry
    if geometry is None or axis not in ORIENTATIONS:
        raise ValueError("A regular orthogonal source image is required")
    count = int(image.shape[ORIENTATIONS.index(axis)])
    if type(index) is not int or not 0 <= index < count:
        raise ValueError("Slice index is outside the source volume")
    if not all(isinstance(v, str) and v for v in (case_id, case_name, image_id, content_sha256)):
        raise ValueError("Source case and image identity are required")
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    affine[:3, 3] = geometry.origin
    coordinates = [(size - 1) / 2 for size in image.shape]
    coordinates[ORIENTATIONS.index(axis)] = index
    point = geometry.patient_point(*coordinates)
    value = {
        "schema": SCHEMA,
        "source": {
            "case_id": case_id,
            "case_name": case_name,
            "image_id": image_id,
            "content_sha256": content_sha256,
            "geometry_sha256": geometry_digest(image.shape, affine),
        },
        "slice": {
            "axis": axis,
            "index": index,
            "index_base": 0,
            "count": count,
            "normalized_position": 0.0 if count == 1 else index / (count - 1),
            "world_center_lps_mm": [float(v) for v in point],
        },
    }
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
