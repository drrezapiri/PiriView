"""Bounded normal-direction image refinement adapted from donor v360.

All distances are physical. Refine a private shape prior, never its manual keys.
The final change band is enforced after smoothing; weak evidence retains the prior.
"""
from dataclasses import dataclass
import math
import numpy as np
import SimpleITK as sitk
from .edge_guidance import gaussian
from .effects import check_cancel, nearest_voxels, plane_index_batches, voxel_xyz, BATCH_SIZE


@dataclass(frozen=True)
class RefinementOptions:
    enabled: bool = False
    maximum_displacement_mm: float = 2.
    smoothing_mm: float = .6

    def __post_init__(self):
        if type(self.enabled) is not bool:
            raise ValueError("Choose whether to refine interpolation")
        for name, high in (("maximum_displacement_mm", 10.), ("smoothing_mm", 10.)):
            value = getattr(self, name)
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= high:
                raise ValueError("Refinement distances must be finite and between 0 and 10 mm")


def source_plane(request, index, shape):
    """Sample immutable original scalar voxels using the reviewed mask mapping."""
    image, matrix = request.image, request.mask_to_image
    if (not isinstance(image, np.ndarray) or image.ndim != 3 or min(image.shape) < 1
            or np.shape(matrix) != (4, 4) or not np.isfinite(matrix).all()):
        raise ValueError("Image refinement requires an original scalar image and reviewed mapping")
    result = np.full(shape, np.nan, dtype=float)
    for batch, indices in enumerate(plane_index_batches(request.original.values.shape, request.axis, index)):
        check_cancel(request.cancel_event)
        inside, nearest = nearest_voxels(voxel_xyz(indices, request.original.values.shape), matrix, image.shape)
        values = result.reshape(-1)[batch*BATCH_SIZE:batch*BATCH_SIZE+len(indices)]
        values[inside] = image[tuple(nearest[inside, ::-1].T)]
    return result


def bilinear(values, rows, cols):
    """Finite, in-coverage samples only; no extrapolation at image boundaries."""
    valid = (rows >= 0) & (rows <= values.shape[0]-1) & (cols >= 0) & (cols <= values.shape[1]-1)
    r = np.floor(np.clip(rows, 0, values.shape[0]-1)).astype(int)
    c = np.floor(np.clip(cols, 0, values.shape[1]-1)).astype(int)
    rr, cc = np.minimum(r+1, values.shape[0]-1), np.minimum(c+1, values.shape[1]-1)
    y, x = rows-r, cols-c
    result = (1-y)*((1-x)*values[r, c]+x*values[r, cc]) + y*((1-x)*values[rr, c]+x*values[rr, cc])
    return np.where(valid, result, np.nan)


def refine_plane(prior, pixels, spacing, options, cancel_event):
    """Return a refined mask and a review flag (not a calibrated confidence score)."""
    check_cancel(cancel_event)
    if not options.enabled or not options.maximum_displacement_mm or not prior.any():
        return prior, False
    from .contours import signed_distance
    shift = options.maximum_displacement_mm
    spacing = np.asarray(spacing, dtype=float)
    if pixels.shape != prior.shape or min(prior.shape) < 2:
        raise ValueError("Image refinement requires matching two-dimensional grids")
    # Keep image work local to the shape and its complete physical search support.
    positions = np.nonzero(prior)
    pad = np.ceil((shift + 3*options.smoothing_mm + 3*max(spacing))/spacing).astype(int)
    low = np.maximum(0, np.min(positions, axis=1)-pad)
    high = np.minimum(prior.shape, np.max(positions, axis=1)+pad+1)
    region = tuple(slice(a, b) for a, b in zip(low, high))
    mask, image = prior[region], pixels[region]
    finite = np.isfinite(image)
    if not finite.any() or min(mask.shape) < 2:
        return prior, True
    raw_distance = signed_distance(mask, tuple(spacing))
    band = (np.abs(raw_distance) <= shift) & finite
    if not band.any():
        return prior, False
    working = gaussian(np.where(finite, image, np.median(image[finite])), spacing, options.smoothing_mm)
    working = np.where(finite, working, np.nan)
    # Move from the centre-to-centre binary distances toward the half-pixel
    # interface before estimating smooth physical normals.
    phi = raw_distance - np.sign(raw_distance)*min(spacing)*.5
    normal_field = gaussian(phi, spacing, max(min(spacing)*.7, options.smoothing_mm))
    gy, gx = np.gradient(normal_field, *spacing)
    length = np.maximum(np.hypot(gy, gx), 1e-12)
    gy, gx = gy/length, gx/length
    profile = max(min(spacing), .5)
    inner = finite & (raw_distance >= profile*.5) & (raw_distance <= 3*profile)
    outer = finite & (raw_distance <= -profile*.5) & (raw_distance >= -3*profile)
    local_values = image[finite & (np.abs(raw_distance) <= shift+3*profile)]
    scale = max(float(np.ptp(local_values)), 1e-12)
    if scale <= 1e-10:
        return prior, True
    polarity = 0.
    if inner.any() and outer.any():
        difference = np.median(working[inner])-np.median(working[outer])
        if abs(difference) > scale*.03:
            polarity = float(np.sign(difference))
    rows, cols = np.nonzero(band)
    offsets = np.zeros(mask.shape)
    weights = np.zeros(mask.shape)
    # Exact symmetric endpoints and zero are included, with a bounded sample count.
    half_steps = min(64, max(1, int(np.ceil(shift/max(.2, min(spacing)*.4)))))
    candidates = sorted(np.linspace(-shift, shift, 2*half_steps+1), key=abs)
    for first in range(0, len(rows), 16384):
        check_cancel(cancel_event)
        rr, cc = rows[first:first+16384], cols[first:first+16384]
        ny, nx = gy[rr, cc], gx[rr, cc]
        br, bc = rr-phi[rr, cc]*ny/spacing[0], cc-phi[rr, cc]*nx/spacing[1]
        best_score = np.full(len(rr), -np.inf)
        best_offset, support = np.zeros(len(rr)), np.zeros(len(rr))
        for offset in candidates:
            check_cancel(cancel_event)
            cr, cx = br-offset*ny/spacing[0], bc-offset*nx/spacing[1]
            inside = bilinear(working, cr+profile*ny/spacing[0], cx+profile*nx/spacing[1])
            outside = bilinear(working, cr-profile*ny/spacing[0], cx-profile*nx/spacing[1])
            contrast = (inside-outside)/scale
            edge = np.maximum(0, contrast*polarity) if polarity else np.abs(contrast)
            score = edge - .08*(offset/shift)**2
            better = np.isfinite(score) & (score > best_score+1e-12)
            best_score[better], best_offset[better], support[better] = score[better], offset, edge[better]
        reliable = support >= .08
        offsets[rr, cc] = np.where(reliable, best_offset, 0.)
        weights[rr, cc] = reliable
    # Smooth the displacement, not the binary anatomy. Unsupported samples do
    # not move; limits are imposed again after this operation.
    smooth_weight = gaussian(weights, spacing, max(min(spacing)*.7, options.smoothing_mm))
    smooth_offset = gaussian(offsets*weights, spacing, max(min(spacing)*.7, options.smoothing_mm))
    delta = np.clip(smooth_offset/np.maximum(smooth_weight, 1e-12), -shift, shift)
    allowed = band & (weights > 0)
    candidate = mask.copy()
    candidate[allowed] = (phi+delta)[allowed] > 0
    boundary = np.abs(raw_distance) <= max(spacing)*1.5
    support_fraction = np.count_nonzero((weights > 0) & boundary)/max(1, np.count_nonzero(boundary))
    changed_fraction = np.count_nonzero(candidate != mask)/max(1, np.count_nonzero(mask))
    # A weak or implausibly large adjustment should invite another manual key.
    if support_fraction < .35 or changed_fraction > .5 or not candidate.any():
        return prior, True
    if not np.array_equal(candidate, mask):
        # Do not create islands, join separate regions, or invent/remove holes
        # while snapping an already interpolated shape to nearby image edges.
        def topology(binary):
            counts = []
            for foreground in (np.pad(binary, 1), ~np.pad(binary, 1)):
                check_cancel(cancel_event)
                components = sitk.ConnectedComponent(sitk.GetImageFromArray(foreground.astype(np.uint8)))
                counts.append(int(sitk.GetArrayViewFromImage(components).max()))
            return tuple(counts)
        if topology(candidate) != topology(mask):
            return prior, True
    result = prior.copy()
    result[region] = candidate
    check_cancel(cancel_event)
    return result, support_fraction < .65
