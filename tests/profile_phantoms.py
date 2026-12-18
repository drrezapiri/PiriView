"""Detailed, patient-free native-grid CTA phantoms for quantitative benchmarks."""

import numpy as np

from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.models import LabelMap, SegmentLabel
from piriview.vascular.models import PathSource, VesselPath
from piriview.vascular.segmentation_geometry import MaskBinding
from piriview.vascular.smooth_support import SmoothSupport


def clinical_phantom(
    length_mm=239.0,
    *,
    straight=False,
    grid_shape=None,
    spacing=(0.45, 0.55, 0.65),
    radius_mm=6.3,
):
    """One curved lumen with focal narrowing, holes, side branches and neighbors.

    Original categorical cells are the truth; the curved lumen is a detailed
    synthetic geometry, never asserted to be a smooth analytic vessel oracle.
    Allocations for phantom generation are bounded to one native slice.
    """
    shape = tuple(
        grid_shape or (max(560, int(np.ceil((length_mm + 70) / spacing[2]))), 384, 384)
    )
    sx, sy, sz = spacing
    cx0, cy0 = shape[2] * sx * 0.5, shape[1] * sy * 0.5

    def center(z):
        return (
            (cx0 + 7 * np.sin((z - 32) / 37), cy0 + 4 * np.cos((z - 32) / 43))
            if not straight
            else (cx0 + 0 * z, cy0 + 0 * z)
        )

    # Dense physical support, then trim at the requested represented arc length.
    z = np.linspace(
        25.0,
        min(shape[0] * sz - 25.0, 25.0 + length_mm + 8),
        max(3, int(length_mm * 4) + 33),
    )
    cx, cy = center(z)
    curve = np.column_stack((cx, cy, z))
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(curve, axis=0), axis=1))]
    if arc[-1] < length_mm:
        raise ValueError("Phantom volume needs more longitudinal coverage")
    last = int(np.searchsorted(arc, length_mm))
    end = curve[last - 1] + (length_mm - arc[last - 1]) / (
        arc[last] - arc[last - 1]
    ) * (curve[last] - curve[last - 1])
    curve = np.vstack((curve[:last], end))
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(curve, axis=0), axis=1))]
    y, x = np.indices(shape[1:], dtype=float)
    x *= sx
    y *= sy
    values = np.zeros(shape, np.uint8)
    for k in range(shape[0]):
        height = k * sz
        cx, cy = center(height)
        dx = x - cx
        dy = y - cy
        theta = np.arctan2(dy, dx)
        radius = (
            radius_mm - (radius_mm - 2.2) * np.exp(-(((height - 139.0) / 3.2) ** 2))
        ) * (1 + 0.08 * np.cos(5 * theta + height * 0.05))
        lumen = (dx / 1.15) ** 2 + (dy / 0.9) ** 2 <= radius**2
        # An off-axis longitudinal hole and a disconnected irregular neighbor.
        lumen &= ~(
            ((dx - 2.7) ** 2 + (dy - 0.4) ** 2 < 0.75**2)
            & (height > 75)
            & (height < 110)
        )
        neighbor = ((dx - 22) / 4.1) ** 2 + ((dy - 2) / 2.8) ** 2 <= 1
        # Intermittent same-label connected branch and a second disconnected one.
        branch = (
            ((dx - (height - 175.0) * 0.6) ** 2 + (dy - 1.0) ** 2 < 2.2**2)
            & (height > 175)
            & (height < 198)
        )
        values[k] = lumen | neighbor | branch
    angle = np.deg2rad(21.0)
    rotation = np.array(
        (
            (np.cos(angle), -np.sin(angle), 0),
            (np.sin(angle), np.cos(angle), 0),
            (0, 0, 1.0),
        )
    )
    affine = np.eye(4)
    affine[:3, :3] = rotation @ np.diag(spacing)
    affine[:3, 3] = (31.0, -57.0, 16.0)
    transform = RigidTransform.from_controls((12.0, -9.0, 5.0), (11.0, -14.0, 8.0))
    label = SegmentLabel(1, "Detailed vessel", (255, 100, 40))
    mask = LabelMap(
        "seg:benchmark",
        "",
        "Synthetic CTA",
        values,
        affine,
        "mask-anchor",
        (label,),
        "reviewed",
    )
    binding = MaskBinding(
        ("benchmark", length_mm, straight), mask, 1, label.label_id, transform
    )
    native_curve = curve / np.array(spacing)
    world = native_curve @ binding.affine[:3, :3].T + binding.affine[:3, 3]
    # Distinct CT source orientation is irrelevant to mask geometry; its larger
    # physical box safely contains the approved transformed segmentation.
    a = binding.affine
    source = PathSource(
        "ct", shape, tuple(a[:3, 3]), tuple(a[:3, 2]), tuple(a[:3, 1]), tuple(a[:3, 0])
    )
    handles = np.unique(np.r_[0, np.arange(1, len(world) - 1, 24), len(world) - 1])
    support = SmoothSupport(
        tuple(map(tuple, world[handles])),
        tuple(map(float, arc[handles])),
        tuple(map(tuple, world)),
        tuple(map(float, arc)),
    )
    path = VesselPath(
        "benchmark-path",
        "Detailed vessel",
        "benchmark",
        source,
        support.anchors,
        smooth=True,
        smooth_support=support,
    )
    return binding, path
