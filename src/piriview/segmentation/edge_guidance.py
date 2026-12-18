"""Directional, locally scaled live-wire guidance for segmentation only."""
from dataclasses import dataclass
from heapq import heappop, heappush
from math import hypot
import numpy as np
import SimpleITK as sitk
from piriview.core.guidance import prepare, pixel, compress, magnetic_path, MAX_SEARCH_PIXELS

MAX_PATH_STATES = 250_000


def gaussian(values, spacing, sigma):
    if not sigma:
        return values
    image = sitk.GetImageFromArray(np.asarray(values, dtype=np.float32))
    image.SetSpacing(tuple(spacing[::-1]))
    return sitk.GetArrayFromImage(sitk.DiscreteGaussian(image, float(sigma)**2))


@dataclass(frozen=True)
class EdgeGuide:
    base: object
    gradients: tuple
    attraction: float

    @property
    def pixels(self):
        return self.base.pixels


def prepare_edges(pixels, plane, options):
    base = prepare(pixels, plane, options, magnetic=True)
    if options.edge_attraction == 0:
        return EdgeGuide(base, (), 0.)
    finite = np.isfinite(base.pixels)
    values = np.where(finite, base.pixels, np.median(base.pixels[finite]))
    gradients = []
    # A second physical scale supports blurred edges without changing source data.
    for sigma in dict.fromkeys((options.smoothing_mm, options.smoothing_mm*2)):
        g = np.asarray(np.gradient(gaussian(values, base.spacing, sigma), *base.spacing))
        g.setflags(write=False)
        gradients.append(g)
    return EdgeGuide(base, tuple(gradients), options.edge_attraction)


def edge_path(guide, start, end, margin_mm):
    base = guide.base
    if not guide.attraction:
        return magnetic_path(base, start, end, margin_mm)
    start, end = pixel(start, base.pixels.shape), pixel(end, base.pixels.shape)
    if start == end:
        return (start,)
    if not np.isfinite([base.pixels[start], base.pixels[end]]).all():
        raise ValueError("Magnetic anchors require finite source samples")
    spacing = base.spacing
    margins = np.ceil(margin_mm/np.asarray(spacing)).astype(int)
    low = tuple(max(0, min(a, b)-m) for a, b, m in zip(start, end, margins))
    high = tuple(min(n, max(a, b)+m+1) for a, b, m, n in zip(start, end, margins, base.pixels.shape))
    shape = tuple(b-a for a, b in zip(low, high))
    if np.prod(shape) > MAX_SEARCH_PIXELS:
        raise ValueError("Place Magnetic anchors closer together or reduce the search margin")
    region = tuple(slice(a, b) for a, b in zip(low, high))
    valid = np.isfinite(base.pixels[region])
    responses, directions = [], []
    for gradients in guide.gradients:
        g = gradients[(slice(None), *region)]
        magnitude = np.hypot(*g)
        # Scale only the anchor search region, so distant bright edges cannot
        # suppress the boundary being drawn.
        scale = max(float(np.percentile(magnitude[valid], 99)), float(magnitude.max())*.05, 1e-12)
        response = np.clip(magnitude/scale, 0, 1)
        responses.append(response)
        directions.append(g/np.maximum(magnitude, 1e-12))
    choice = np.argmax(responses, axis=0)
    strength = np.max(responses, axis=0)
    normal = np.zeros((2, *shape))
    for i, direction in enumerate(directions):
        normal[:, choice == i] = direction[:, choice == i]
    cost = 1 + guide.attraction*(1-strength)**2
    minimum_cost = float(cost[valid].min())
    steps = [(r, c, hypot(r*spacing[0], c*spacing[1]))
             for r in (-1, 0, 1) for c in (-1, 0, 1) if r or c]
    units = [(r*spacing[0]/length, c*spacing[1]/length) for r, c, length in steps]
    start, end = tuple(np.asarray(start)-low), tuple(np.asarray(end)-low)
    start_state = (*start, -1)
    heuristic = lambda r, c: minimum_cost*hypot((end[0]-r)*spacing[0], (end[1]-c)*spacing[1])
    best, previous, queue = {start_state: 0.}, {}, [(heuristic(*start), 0., start_state)]
    while queue:
        _, distance, state = heappop(queue)
        if distance != best[state]:
            continue
        row, col, incoming = state
        if (row, col) == end:
            path = [(row+low[0], col+low[1])]
            while state != start_state:
                state = previous[state]
                path.append((state[0]+low[0], state[1]+low[1]))
            return compress(reversed(path))
        for outgoing, (dr, dc, length) in enumerate(steps):
            r, c = row+dr, col+dc
            if not (0 <= r < shape[0] and 0 <= c < shape[1]) or not valid[r, c]:
                continue
            ur, uc = units[outgoing]
            across = .5*(abs(ur*normal[0, row, col]+uc*normal[1, row, col])*strength[row, col]
                         + abs(ur*normal[0, r, c]+uc*normal[1, r, c])*strength[r, c])
            turn = 0. if incoming < 0 else 1-(ur*units[incoming][0]+uc*units[incoming][1])
            # Direction follows the edge tangent. A modest turn cost discourages
            # zigzags without rounding fixed anchors or erasing real corners.
            candidate = distance + length*(.5*(cost[row, col]+cost[r, c])
                                           + .35*guide.attraction*across + .2*turn)
            nxt = (r, c, outgoing)
            if candidate < best.get(nxt, float('inf')):
                if ((nxt not in best and len(best) >= MAX_PATH_STATES)
                        or len(queue) >= MAX_PATH_STATES):
                    raise ValueError("Magnetic search is too complex; use closer anchors or a smaller search margin")
                best[nxt], previous[nxt] = candidate, state
                heappush(queue, (candidate+heuristic(r, c), candidate, nxt))
    raise ValueError("No finite Magnetic path connects these anchors")
