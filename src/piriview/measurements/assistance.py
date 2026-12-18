"""Assisted measurement regions; live-wire guidance is shared with segmentation."""
from heapq import heappop, heappush
import numpy as np
import SimpleITK as sitk
from piriview.core.guidance import (GuidanceImage, prepare, pixel, compress, magnetic_path, MAX_GUIDE_PIXELS, MAX_SEARCH_PIXELS)


def outer_contour(mask):
    """Trace directed pixel edges of a four-connected, hole-filled component."""
    padded = np.pad(mask, 1)
    edge_count = np.count_nonzero(padded[1:] != padded[:-1]) + np.count_nonzero(padded[:, 1:] != padded[:, :-1])
    if edge_count > 131072:
        raise ValueError("Smart boundary is too complex; reduce tolerance or use a smaller region")
    edges = {}
    # Clockwise cell edges keep the region on the right. Doubled integer corner
    # coordinates avoid rounding and convert exactly to half-pixel boundaries.
    for dr, dc, first, last in ((-1, 0, (-1, -1), (-1, 1)), (0, 1, (-1, 1), (1, 1)),
                               (1, 0, (1, 1), (1, -1)), (0, -1, (1, -1), (-1, -1))):
        neighbor = padded[1+dr:1+dr+mask.shape[0], 1+dc:1+dc+mask.shape[1]]
        for r, c in np.argwhere(mask & ~neighbor):
            a = int(2*r+first[0]), int(2*c+first[1])
            b = int(2*r+last[0]), int(2*c+last[1])
            edges.setdefault(a, []).append(b)
    if not edges:
        raise ValueError("Smart ROI did not find a region")
    start = min(edges)
    path, current = [], start
    while True:
        path.append(current)
        choices = edges.get(current, [])
        if len(choices) != 1:
            raise ValueError("Smart boundary touches itself; reduce tolerance or use a manual ROI")
        current = choices.pop()
        del edges[path[-1]]
        if current == start:
            break
    if edges:
        raise ValueError("Smart ROI has unsupported disconnected boundaries")
    return tuple((r/2, c/2) for r, c in compress(path, closed=True))


def smart_region(guide, seed, options):
    mask, lower, upper = smart_mask(guide, seed, options)
    return outer_contour(mask), lower, upper


def smart_mask(guide, seed, options):
    mask, lower, upper, _ = smart_selection(guide, seed, options)
    return mask, lower, upper


def _fill_holes(mask):
    return sitk.GetArrayFromImage(sitk.BinaryFillhole(sitk.GetImageFromArray(mask.astype(np.uint8)))).astype(bool)


def _limited_growth(eligible, seed, spacing, previous, maximum_pixels):
    """Connected frontier growth; existing pixels never consume the budget twice.

    Adapt the donor's bounded priority queue to our four-connected physical grid.
    Prefer the closest available frontier to the seed, with stable row/column ties.
    Filling a newly enclosed hole is atomic: retain the largest growth prefix whose
    filled union fits, so a contour never conceals an area-limit overrun.
    """
    remaining = maximum_pixels - int(previous.sum())
    if remaining <= 0:
        return previous.copy()
    visited = np.zeros(eligible.shape, bool)
    visited[seed] = True
    queue, added = [(0., *seed)], []
    rows, columns = eligible.shape
    while queue and len(added) < remaining:
        _, r, c = heappop(queue)
        if not previous[r, c]:
            added.append(r * columns + c)
        for nr, nc in ((r-1, c), (r, c-1), (r, c+1), (r+1, c)):
            if 0 <= nr < rows and 0 <= nc < columns and not visited[nr, nc] and eligible[nr, nc]:
                visited[nr, nc] = True
                distance = ((nr-seed[0])*spacing[0])**2 + ((nc-seed[1])*spacing[1])**2
                heappush(queue, (distance, nr, nc))
    added = np.asarray(added, dtype=np.intp)

    def prefix(count):
        mask = previous.copy()
        mask.flat[added[:count]] = True
        return _fill_holes(mask)

    mask = prefix(len(added))
    if int(mask.sum()) <= maximum_pixels:
        return mask
    low, high, best = 0, len(added), previous.copy()
    while low + 1 < high:
        mid = (low + high) // 2
        candidate = prefix(mid)
        if int(candidate.sum()) <= maximum_pixels:
            low, best = mid, candidate
        else:
            high = mid
    return best


def smart_selection(guide, seed, options, previous=None):
    """Fresh local range and bounded union, plus a non-error review notice."""
    seed = pixel(seed, guide.pixels.shape)
    values, spacing = guide.pixels, guide.spacing
    if not np.isfinite(values[seed]):
        raise ValueError("Choose a seed with a finite source value")
    radii = [int(np.ceil(options.seed_radius_mm/s)) for s in spacing]
    low = [max(0, p-r) for p, r in zip(seed, radii)]
    high = [min(n, p+r+1) for p, r, n in zip(seed, radii, values.shape)]
    rr, cc = np.mgrid[low[0]:high[0], low[1]:high[1]]
    sample = ((rr-seed[0])*spacing[0])**2 + ((cc-seed[1])*spacing[1])**2 <= options.seed_radius_mm**2 + 1e-12
    samples = values[low[0]:high[0], low[1]:high[1]][sample]
    samples = samples[np.isfinite(samples)]
    centre = float(samples.mean())
    tolerance = max(options.minimum_tolerance, options.sensitivity_sd * float(samples.std()))
    lower, upper = centre-tolerance, centre+tolerance
    eligible = np.isfinite(values) & (values >= lower) & (values <= upper)
    if not eligible[seed]:
        raise ValueError("Seed is outside the sampled range; reduce seed radius or increase tolerance")
    previous = np.zeros(values.shape, bool) if previous is None else np.asarray(previous, dtype=bool)
    pixel_area = spacing[0]*spacing[1]
    maximum_pixels = int(np.floor(np.nextafter(options.maximum_area_mm2/pixel_area, np.inf)))
    previous_count = int(previous.sum())
    if previous_count and previous_count >= maximum_pixels:
        return previous.copy(), lower, upper, "Maximum area reached; increase Max. area to add. Existing contour kept."
    if maximum_pixels < 1:
        return previous.copy(), lower, upper, f"Max. area is smaller than one image pixel ({pixel_area/100:.6g} cm²); increase it to draw."
    # Keep the full native component path when it fits. Only oversized growth
    # needs the bounded frontier; GUI workers return a complete reviewable mask.
    labels = sitk.GetArrayFromImage(sitk.ConnectedComponent(sitk.GetImageFromArray(eligible.astype(np.uint8))))
    component = labels == labels[seed]
    mask = _fill_holes(component | previous)
    notice = ""
    if int(mask.sum()) > maximum_pixels:
        mask = _limited_growth(component, seed, spacing, previous, maximum_pixels)
        notice = f"Area limited to {int(mask.sum())*pixel_area/100:.6g} cm² (max. {options.maximum_area_mm2/100:.6g} cm²). Review contour before Apply."
    if (mask & ~np.isfinite(values)).any():
        raise ValueError("Smart region encloses missing samples; use a manual ROI to review that boundary")
    return mask, lower, upper, notice


def region_contours(mask):
    """Independent outer contours retain disconnected added regions without bridges."""
    labels = sitk.GetArrayFromImage(sitk.ConnectedComponent(sitk.GetImageFromArray(mask.astype(np.uint8))))
    count = int(labels.max())
    if count > 256:
        raise ValueError("Smart ROI has too many separate regions")
    return tuple(outer_contour(labels == index) for index in range(1, count + 1))

