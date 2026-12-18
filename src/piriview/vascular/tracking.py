"""Bounded broad discovery and native-corridor CPU A* with physical LPS costs.

No diameter estimate: multiscale intensity agreement and interior image support
supply structural cues without assuming tubular anatomy. No display inputs.
"""

from dataclasses import dataclass, replace
from heapq import heappush, heappop
from itertools import product
from math import sqrt
from threading import Event
from time import monotonic
import numpy as np
import SimpleITK as sitk
from .models import PathSource, point, MAX_POINTS

MAX_VOXELS = 2_000_000
MAX_VISITS = 250_000
MAX_HEAP = 750_000
MAX_SECONDS = 30.0
MAX_REGIONS = 256
TOLERANCE_MM = 0.6


class TrackingCancelled(ValueError):
    pass


@dataclass(frozen=True)
class TrackingSettings:
    expansion: float = 1.0
    sensitivity: float = 1.0
    structure: float = 1.0

    def __post_init__(self):
        for key, low, high in (
            ("expansion", 1.0, 3.0),
            ("sensitivity", 0.6, 1.6),
            ("structure", 0.0, 2.0),
        ):
            if (
                not np.isfinite(getattr(self, key))
                or not low <= getattr(self, key) <= high
            ):
                raise ValueError("Invalid tracking setting: " + key)


@dataclass(frozen=True)
class TrackingRequest:
    source: PathSource
    anchors: tuple
    settings: TrackingSettings = TrackingSettings()

    def __post_init__(self):
        values = tuple(point(p) for p in self.anchors)
        if not 2 <= len(values) <= 64 or any(
            not self.source.contains(p) for p in values
        ):
            raise ValueError(
                "Place Start, End and at most 62 guidance points inside the source"
            )
        if any(
            np.linalg.norm(np.subtract(a, b)) < 0.01 for a, b in zip(values, values[1:])
        ):
            raise ValueError("Tracking constraints must be at least 0.01 mm apart")
        object.__setattr__(self, "anchors", values)


@dataclass(frozen=True)
class TrackingResult:
    request: TrackingRequest
    points: tuple
    reference: tuple
    warning_edges: tuple
    warnings: tuple
    visited: int
    seconds: float
    region_shape: tuple
    deviation_mm: float
    curve: tuple = ()
    support: object = None
    regions: tuple = ()
    coarse_spacing_mm: tuple = ()
    corridor_retries: int = 0
    background: float | None = None


def basis(source):
    return np.column_stack((source.slice_step, source.row_step, source.column_step))


def search_region(request):
    inverse = np.linalg.inv(basis(request.source))
    voxels = (np.asarray(request.anchors) - request.source.origin) @ inverse.T
    span = np.linalg.norm(np.ptp(np.asarray(request.anchors), axis=0))
    margin = min(35.0, max(12.0, 0.18 * span)) * request.settings.expansion
    padding = margin * np.linalg.norm(inverse, axis=1)
    lo = np.maximum(0, np.floor(voxels.min(axis=0) - padding)).astype(int)
    hi = np.minimum(
        request.source.shape, np.ceil(voxels.max(axis=0) + padding).astype(int) + 1
    )
    return lo, hi


def simplify(points, fixed, tolerance=TOLERANCE_MM, check=None):
    """Physical RDP with fixed anchors and ordered projections, verified per chord.

    Each removed chord stays within tolerance by convexity; monotone projections
    also bound reverse deviation and prevent hiding a returning loop.
    """
    p = np.asarray(points, dtype=float)
    keep, maximum = set(fixed), 0.0
    stack = list(zip(fixed, fixed[1:]))
    while stack:
        if check is not None:
            check()
        a, b = stack.pop()
        if b <= a + 1:
            continue
        d = p[b] - p[a]
        t = (p[a + 1 : b] - p[a]) @ d / max(float(d @ d), 1e-20)
        errors = np.linalg.norm(
            p[a + 1 : b] - (p[a] + np.clip(t, 0, 1)[:, None] * d), axis=1
        )
        reversals = np.flatnonzero(np.diff(np.r_[0.0, t, 1.0]) < -1e-10)
        if max(errors) > tolerance or len(reversals):
            index = a + 1 + int(np.argmax(errors))
            if len(reversals):
                index = min(b - 1, max(a + 1, a + 1 + int(reversals[0])))
            keep.add(index)
            stack.extend(((a, index), (index, b)))
        else:
            maximum = max(maximum, float(max(errors)))
    if len(keep) > MAX_POINTS:
        raise ValueError(
            "Tracked course exceeds 4096 controls at 0.6 mm tolerance; use a shorter segment"
        )
    result = tuple(tuple(float(x) for x in p[i]) for i in sorted(keep))
    if any(
        np.linalg.norm(np.subtract(a, b)) < 0.01 for a, b in zip(result, result[1:])
    ):
        raise ValueError(
            "Tracking produced coincident constraints; move the affected point"
        )
    return result, maximum


def _execute(filter_, image, cancel):
    filter_.SetNumberOfWorkUnits(2)
    filter_.AddCommand(
        sitk.sitkProgressEvent, lambda: filter_.Abort() if cancel.is_set() else None
    )
    try:
        out = sitk.GetArrayFromImage(filter_.Execute(image))
    except RuntimeError:
        if cancel.is_set():
            raise TrackingCancelled("Tracking cancelled")
        raise
    if cancel.is_set():
        raise TrackingCancelled("Tracking cancelled")
    return out


def _native(
    volume,
    request,
    cancel,
    progress,
    budget,
    bounds=None,
    corridor=None,
    background=None,
):
    started = budget.started
    check = budget.check
    check()
    if (
        tuple(volume.shape) != request.source.shape
        or volume.ndim != 3
        or not np.issubdtype(volume.dtype, np.number)
    ):
        raise ValueError("Tracking requires the unchanged original scalar volume")
    b = basis(request.source)
    spacing = np.linalg.norm(b, axis=0)
    if not np.allclose((b / spacing).T @ (b / spacing), np.eye(3), atol=1e-5):
        raise ValueError(
            "Tracking supports oblique orthogonal volumes; sheared grids are unsupported"
        )
    lo, hi = search_region(request) if bounds is None else bounds
    if np.prod(hi - lo, dtype=np.int64) > MAX_VOXELS:
        raise ValueError(
            "Native refinement tile exceeds the 2-million-voxel working limit"
        )
    if len(budget.regions) >= MAX_REGIONS:
        raise ValueError(
            "Tracking reached the 256-region refinement/retry limit; use more specific guidance"
        )
    budget.regions.append(tuple(int(v) for v in hi - lo))
    image = np.array(
        volume[tuple(slice(int(a), int(z)) for a, z in zip(lo, hi))], dtype=np.float32
    )
    if not np.isfinite(image).all():
        raise ValueError("Search region contains non-finite source values")
    shape = image.shape
    inverse = np.linalg.inv(b)
    voxels = (np.asarray(request.anchors) - request.source.origin) @ inverse.T - lo
    indices = np.clip(np.rint(voxels).astype(int), 0, np.asarray(shape) - 1)
    progress("Preparing bounded image support")
    itk = sitk.GetImageFromArray(image)
    itk.SetSpacing(tuple(float(x) for x in spacing[::-1]))
    filtered = []
    for sigma in (0.7, 1.7):
        f = sitk.DiscreteGaussianImageFilter()
        f.SetVariance(sigma * sigma)
        f.SetMaximumKernelWidth(31)
        filtered.append(_execute(f, itk, cancel))
        check()
    soft, coarse = filtered
    means = []
    for v in indices:
        radius = np.maximum(1, np.ceil(0.8 / spacing).astype(int))
        a, z = np.maximum(0, v - radius), np.minimum(shape, v + radius + 1)
        patch = image[tuple(slice(int(x), int(y)) for x, y in zip(a, z))]
        means.append(float(0.7 * image[tuple(v)] + 0.3 * np.median(patch)))
    background = float(np.percentile(image, 15)) if background is None else background
    if min(means) - background < 15.0:
        raise ValueError(
            "Insufficient enhanced-vessel support near a constraint. Check placement; "
            "low/non-contrast CT is experimental."
        )
    tolerance = (
        max(30.0, min(110.0, 0.30 * (float(np.median(means)) - background)))
        * request.settings.sensitivity
    )
    strides = np.array((shape[1] * shape[2], shape[2], 1))
    neighbors = []
    for delta in product((-1, 0, 1), repeat=3):
        if delta == (0, 0, 0):
            continue
        # Every proper intermediate subset must be supported. Body diagonals
        # need both face and edge neighbors, not just their three face neighbors.
        faces = [
            int(np.dot(strides, part))
            for part in product(*[(0, d) if d else (0,) for d in delta])
            if any(part) and part != delta
        ]
        neighbors.append(
            (
                delta,
                int(np.dot(strides, delta)),
                float(np.linalg.norm(b @ delta)),
                faces,
            )
        )
    grid = np.indices(shape, dtype=np.float32)
    total_visits, reference, warning_edges = 0, [], []
    for segment, (start, end) in enumerate(zip(indices, indices[1:])):
        check()
        progress(f"Tracking segment {segment + 1}/{len(indices) - 1}")
        direction = b @ (voxels[segment + 1] - voxels[segment])
        coefficients = b.T @ direction / max(float(direction @ direction), 1e-12)
        fraction = np.clip(
            sum((grid[i] - voxels[segment, i]) * coefficients[i] for i in range(3)),
            0,
            1,
        )
        mu = means[segment] + fraction * (means[segment + 1] - means[segment])
        affinity = np.exp(-0.5 * ((soft - mu) / tolerance) ** 2).astype(np.float32)
        broader = np.exp(-0.5 * ((coarse - mu) / tolerance) ** 2).astype(np.float32)
        eligible = (affinity >= 0.09) & (image <= mu + max(150.0, 2 * tolerance))
        if corridor is not None:
            eligible &= corridor
        if not eligible[tuple(start)] or not eligible[tuple(end)]:
            raise ValueError(
                "A fixed point has insufficient source-image support; revise its location"
            )
        support = sitk.GetImageFromArray((affinity >= 0.5).astype(np.uint8))
        support.SetSpacing(tuple(float(x) for x in spacing[::-1]))
        support = sitk.ConstantPad(support, [1] * 3, [1] * 3, 0)
        f = sitk.SignedMaurerDistanceMapImageFilter()
        f.SetInsideIsPositive(True)
        f.SetSquaredDistance(False)
        f.SetUseImageSpacing(True)
        clearance = _execute(f, support, cancel)[1:-1, 1:-1, 1:-1]
        check()
        cost = (
            1.0
            + 4.0 * (1.0 - affinity)
            + request.settings.structure
            * (1.5 * (1.0 - broader) + 2.0 / (1.0 + np.maximum(clearance, 0)))
        ).astype(np.float32)
        flat_cost, valid = cost.ravel(), eligible.ravel()
        a, target = int(start @ strides), int(end @ strides)
        distances = np.full(image.size, np.inf, dtype=np.float64)
        parents = np.full(image.size, -1, dtype=np.int32)
        closed = np.zeros(image.size, dtype=bool)
        lower_cost = float(np.min(cost[eligible]))
        step2 = tuple(float(x * x) for x in spacing)
        ez, er, ec = (int(v) for v in end)
        sz, sr = int(strides[0]), int(strides[1])
        nz, nr, nc = shape
        distances[a] = 0.0
        heap = [(lower_cost * float(np.linalg.norm(b @ (end - start))), 0.0, a)]
        visits = 0
        while heap:
            _, distance, current = heappop(heap)
            if closed[current]:
                continue
            closed[current] = True
            visits += 1
            if visits % 256 == 0:
                check()
                if (visits + total_visits) % 4096 == 0:
                    progress(
                        f"Tracking segment {segment + 1}/{len(indices) - 1} · {total_visits + visits} nodes"
                    )
                if visits + budget.visited > MAX_VISITS or len(heap) > MAX_HEAP:
                    raise ValueError(
                        "Tracking reached its search budget. Use a shorter segment or more guidance."
                    )
            if current == target:
                break
            z = current // sz
            r = (current - z * sz) // sr
            c = current % sr
            for delta, offset, length, faces in neighbors:
                zz, rr, cc = z + delta[0], r + delta[1], c + delta[2]
                if not (0 <= zz < nz and 0 <= rr < nr and 0 <= cc < nc):
                    continue
                nxt = current + offset
                if closed[nxt] or not valid[nxt]:
                    continue
                if len(faces) > 1 and any(not valid[current + face] for face in faces):
                    continue
                proposed = distance + length * 0.5 * (
                    float(flat_cost[current]) + float(flat_cost[nxt])
                )
                if proposed >= distances[nxt]:
                    continue
                distances[nxt] = proposed
                parents[nxt] = current
                heuristic = lower_cost * sqrt(
                    (ez - zz) ** 2 * step2[0]
                    + (er - rr) ** 2 * step2[1]
                    + (ec - cc) ** 2 * step2[2]
                )
                heappush(heap, (proposed + heuristic, proposed, nxt))
        total_visits += visits
        budget.visited += visits
        check()
        if budget.visited > MAX_VISITS:
            raise ValueError(
                "Tracking reached its total search budget; add guidance to disambiguate the route"
            )
        if not closed[target]:
            raise ValueError(
                "No supported path connects these points. Add guidance or enlarge the search region."
            )
        check()
        chain = [target]
        while chain[-1] != a:
            if len(chain) % 1024 == 0:
                check()
            chain.append(int(parents[chain[-1]]))
        chain.reverse()
        xyz = np.array(np.unravel_index(chain, shape)).T + lo
        world = xyz @ b.T + request.source.origin
        if len(world) == 1:
            world = np.array(request.anchors[segment : segment + 2])
        else:
            world[0], world[-1] = request.anchors[segment : segment + 2]
        base = len(reference) - 1 if reference else 0
        if not reference:
            reference.extend(map(tuple, world))
        else:
            reference.extend(map(tuple, world[1:]))
        weak = set(int(i) for i in np.flatnonzero(affinity.ravel()[chain] < 0.4))
        for i in range(len(world) - 1):
            if i in weak or i + 1 in weak:
                warning_edges.append(base + i)
        if np.linalg.norm(np.diff(world, axis=0), axis=1).sum() > 2.8 * max(
            np.linalg.norm(world[-1] - world[0]), 1.0
        ):
            warning_edges.extend(range(base, base + len(world) - 1))
    check()
    points, deviation = tuple(reference), 0.0
    p = np.asarray(reference)
    if len(p) > 2:
        d = np.diff(p, axis=0)
        n = np.linalg.norm(d, axis=1)
        cosines = np.sum(d[:-1] * d[1:], axis=1) / np.maximum(n[:-1] * n[1:], 1e-10)
        warning_edges.extend(int(i) for i in np.flatnonzero(cosines < 0.3))
    warnings = (
        ("Review orange portions: weak support, sharp turns or a large detour.",)
        if warning_edges
        else ()
    )
    check()
    return TrackingResult(
        request,
        points,
        tuple(reference),
        tuple(sorted(set(warning_edges))),
        warnings,
        total_visits,
        monotonic() - started,
        shape,
        deviation,
        background=background,
    )


class _Budget:
    def __init__(self, cancel):
        self.cancel = cancel
        self.started = monotonic()
        self.visited = 0
        self.regions = []
        self.retries = 0

    def check(self):
        if self.cancel.is_set():
            raise TrackingCancelled("Tracking cancelled")
        if monotonic() - self.started > MAX_SECONDS:
            raise ValueError(
                "Tracking reached the 30-second limit across discovery/refinement. "
                "Add guidance to disambiguate the route or reduce expansion."
            )


def _coarse(volume, request, bounds, budget, progress):
    """Bounded discovery only. Never accepted without native corridor refinement.

    Orthogonal affine columns are scaled independently, preserving oblique LPS.
    Nearest source samples at a regular physical grid avoid a full-source copy.
    A 4-mm discovery ceiling refuses extremely large domains explicitly.
    """
    lo, hi = bounds
    spacing = np.linalg.norm(basis(request.source), axis=0)
    target = 2.0
    while True:
        count = np.maximum(
            2,
            np.ceil((hi - lo - 1) * spacing / np.maximum(target, spacing)).astype(int)
            + 1,
        )
        count = np.minimum(count, hi - lo)
        if np.prod(count, dtype=np.int64) <= MAX_VOXELS:
            break
        target += 0.25
        if target > 4.0:
            raise ValueError(
                "Discovery region cannot fit 2 million samples at up to 4 mm. "
                "Reduce expansion or the requested extent; no coarse route was accepted."
            )
    scale = np.divide(hi - lo - 1, count - 1, out=np.ones(3), where=count > 1)
    axes = [
        np.rint(np.linspace(a, z - 1, n)).astype(int) for a, z, n in zip(lo, hi, count)
    ]
    image = np.asarray(volume[np.ix_(*axes)], dtype=np.float32)
    b = basis(request.source)
    source = replace(
        request.source,
        shape=tuple(int(v) for v in count),
        origin=tuple(b @ lo + request.source.origin),
        **dict(
            zip(("slice_step", "row_step", "column_step"), map(tuple, (b * scale).T))
        ),
    )
    progress("Discovering broad route (native refinement follows)")
    result = _native(
        image,
        replace(request, source=source),
        budget.cancel,
        progress,
        budget,
        (np.zeros(3, dtype=int), count),
    )
    return result, tuple(float(v) for v in spacing * scale)


def _tile_bounds(source, route, padding):
    inverse = np.linalg.inv(basis(source))
    voxels = (np.asarray(route) - source.origin) @ inverse.T
    pad = padding * np.linalg.norm(inverse, axis=1)
    lo = np.maximum(0, np.floor(voxels.min(axis=0) - pad)).astype(int)
    hi = np.minimum(source.shape, np.ceil(voxels.max(axis=0) + pad).astype(int) + 1)
    return lo, hi


def _corridor(source, route, bounds, radius, budget):
    """Physical distance to rasterized discovery course; only one bounded tile."""
    from .refinement import curve_arcs

    lo, hi = bounds
    b = basis(source)
    spacing = np.linalg.norm(b, axis=0)
    arcs = curve_arcs(route)
    positions = np.linspace(
        0, arcs[-1], max(2, int(np.ceil(arcs[-1] / (0.5 * min(spacing)))) + 1)
    )
    world = np.column_stack(
        [np.interp(positions, arcs, np.asarray(route)[:, i]) for i in range(3)]
    )
    voxels = np.rint((world - source.origin) @ np.linalg.inv(b).T - lo).astype(int)
    seed = np.ones(tuple(hi - lo), dtype=np.uint8)
    seed[tuple(np.clip(voxels, 0, hi - lo - 1).T)] = 0
    itk = sitk.GetImageFromArray(seed)
    itk.SetSpacing(tuple(float(v) for v in spacing[::-1]))
    f = sitk.SignedMaurerDistanceMapImageFilter()
    f.SetInsideIsPositive(True)
    f.SetSquaredDistance(False)
    f.SetUseImageSpacing(True)
    distance = _execute(f, itk, budget.cancel)
    budget.check()
    # Raster quantization is <= half a voxel diagonal; expand, never erode.
    return distance <= radius + 0.5 * np.linalg.norm(spacing)


def _native_join(volume, source, physical, mean, background, sensitivity, budget):
    """Resolve computational discovery joins on supported native voxels only.

    User constraints never enter this function. Coarse nearest sampling can put
    its physical grid point on a native wall/calcification; bounded 6-mm recovery
    avoids reporting that internal problem as an invalid user constraint.
    """
    b = basis(source)
    spacing = np.linalg.norm(b, axis=0)
    voxel = np.linalg.solve(b, np.asarray(physical) - source.origin)
    radius = np.ceil(6.0 / spacing).astype(int)
    lo = np.maximum(0, np.floor(voxel).astype(int) - radius)
    hi = np.minimum(source.shape, np.ceil(voxel).astype(int) + radius + 1)
    if np.prod(hi - lo, dtype=np.int64) > MAX_VOXELS:
        raise ValueError(
            "Native join recovery exceeds the 2-million-voxel working limit"
        )
    if len(budget.regions) >= MAX_REGIONS:
        raise ValueError("Tracking reached the 256-region refinement/retry limit")
    budget.regions.append(tuple(int(v) for v in hi - lo))
    image = volume[tuple(slice(int(a), int(z)) for a, z in zip(lo, hi))]
    tolerance = np.clip(0.30 * (mean - background), 30, 110) * sensitivity
    itk = sitk.GetImageFromArray(np.asarray(image, dtype=np.float32))
    itk.SetSpacing(tuple(float(v) for v in spacing[::-1]))
    gaussian = sitk.DiscreteGaussianImageFilter()
    gaussian.SetVariance(0.7**2)
    gaussian.SetMaximumKernelWidth(31)
    soft = _execute(gaussian, itk, budget.cancel)
    budget.check()
    good = (
        np.isfinite(image)
        & (np.abs(image - mean) <= 1.5 * tolerance)
        & (np.abs(soft - mean) <= 1.5 * tolerance)
    )
    coords = np.column_stack(np.nonzero(good)) + lo
    if len(coords):
        distance2 = np.sum(((coords - voxel) * spacing) ** 2, axis=1)
        index = int(np.argmin(distance2))
        if distance2[index] <= 36.0:
            return coords[index] @ b.T + source.origin
    raise ValueError(
        "Discovery has no native-supported join within 6 mm; revise guidance to define another route"
    )


def _refine(volume, request, discovery, budget, progress):
    """Sequential native tiles; internal joins never require user acceptance.

    Discovery vertices choose computational joins only; trajectory processing fixes
    only the user's constraints. Each tile can widen twice then search its whole
    bounded crop. All retries share the request's visits/time budget.
    """
    from .refinement import curve_arcs

    route = np.asarray(discovery.reference)
    output, warnings = [], []
    # Bound both arc length and tile volume (including filter halo).
    anchor_indices = _ordered_indices(route, request.anchors)
    for a, z in zip(anchor_indices, anchor_indices[1:]):
        section = route[a : z + 1]
        arcs = curve_arcs(section)
        cuts = [0]
        for i in range(1, len(section)):
            if arcs[i] - arcs[cuts[-1]] > 24.0:
                cuts.append(max(cuts[-1] + 1, i - 1))
        if cuts[-1] != len(section) - 1:
            cuts.append(len(section) - 1)
        section = section.copy()
        inverse = np.linalg.inv(basis(request.source))
        endpoints = np.clip(
            np.rint((section[[0, -1]] - request.source.origin) @ inverse.T).astype(int),
            0,
            np.asarray(volume.shape) - 1,
        )
        means = np.asarray(volume[tuple(endpoints.T)], dtype=float)
        for i in cuts[1:-1]:
            budget.check()
            mean = float(means[0] + (means[1] - means[0]) * arcs[i] / arcs[-1])
            section[i] = _native_join(
                volume,
                request.source,
                section[i],
                mean,
                discovery.background,
                request.settings.sensitivity,
                budget,
            )
        pending = list(zip(cuts, cuts[1:]))
        while pending:
            budget.check()
            i, j = pending.pop(0)
            local = section[i : j + 1]
            radius = 3.0 * request.settings.expansion
            bounds = _tile_bounds(request.source, local, max(12.0, radius + 6.0))
            if np.prod(bounds[1] - bounds[0], dtype=np.int64) > MAX_VOXELS:
                if j - i <= 1:
                    raise ValueError(
                        "Native filter halo exceeds the 2-million-voxel tile limit; source spacing is too fine"
                    )
                middle = (i + j) // 2
                mean = float(means[0] + (means[1] - means[0]) * arcs[middle] / arcs[-1])
                section[middle] = _native_join(
                    volume,
                    request.source,
                    section[middle],
                    mean,
                    discovery.background,
                    request.settings.sensitivity,
                    budget,
                )
                pending[:0] = [(i, middle), (middle, j)]
                continue
            local_request = replace(
                request, anchors=(tuple(local[0]), tuple(local[-1]))
            )
            for attempt in range(4):
                budget.check()
                progress(
                    f"Native corridor refinement · {len(budget.regions)} regions · widening {attempt}/3"
                )
                mask = (
                    _corridor(
                        request.source, local, bounds, radius * (2**attempt), budget
                    )
                    if attempt < 3
                    else None
                )
                try:
                    result = _native(
                        volume,
                        local_request,
                        budget.cancel,
                        progress,
                        budget,
                        bounds,
                        mask,
                        background=discovery.background,
                    )
                    break
                except ValueError as error:
                    if (
                        isinstance(error, TrackingCancelled)
                        or "No supported path" not in str(error)
                        or attempt == 3
                    ):
                        raise
                    budget.retries += 1
            base = max(0, len(output) - 1)
            output.extend(result.reference[1:] if output else result.reference)
            warnings.extend(base + e for e in result.warning_edges)
    return tuple(output), tuple(sorted(set(warnings)))


def _supported(volume, request, curve, background):
    """Recheck trilinear original scalar support, independent of display/filtering."""
    b = basis(request.source)
    inverse = np.linalg.inv(b)
    from .refinement import curve_arcs

    arcs = curve_arcs(curve)
    count = max(
        2, int(np.ceil(arcs[-1] / min(0.5, 0.5 * np.linalg.norm(b, axis=0).min()))) + 1
    )
    if count + len(curve) > 100000:
        return False
    stations = np.unique(np.r_[arcs, np.linspace(0, arcs[-1], count)])
    curve = np.column_stack(
        [np.interp(stations, arcs, np.asarray(curve)[:, i]) for i in range(3)]
    )
    v = (np.asarray(curve) - request.source.origin) @ inverse.T
    if np.any(v < -0.500001) or np.any(v > np.asarray(volume.shape) - 0.499999):
        return False
    v = np.clip(v, 0, np.asarray(volume.shape) - 1)
    low = np.floor(v).astype(int)
    fraction = v - low
    values = np.zeros(len(v))
    for delta in product((0, 1), repeat=3):
        weight = np.prod(np.where(delta, fraction, 1 - fraction), axis=1)
        idx = np.minimum(low + delta, np.asarray(volume.shape) - 1)
        values += weight * volume[tuple(idx.T)]
    anchor_voxels = np.clip(
        np.rint(
            (np.asarray(request.anchors) - request.source.origin) @ inverse.T
        ).astype(int),
        0,
        np.asarray(volume.shape) - 1,
    )
    means = volume[tuple(anchor_voxels.T)]
    # Assign enhancement by ordered path arc between the exact user constraints.
    arcs = curve_arcs(curve)
    fixed = _ordered_indices(curve, request.anchors)
    mu = np.interp(arcs, arcs[fixed], means)
    tolerance = (
        np.clip(0.30 * (np.median(means) - background), 30, 110)
        * request.settings.sensitivity
    )
    return bool(
        np.all(np.isfinite(values)) and np.all(np.abs(values - mu) <= 2.2 * tolerance)
    )


def _ordered_indices(points, anchors):
    result, start = [], 0
    for anchor in anchors:
        index = next(i for i in range(start, len(points)) if tuple(points[i]) == anchor)
        result.append(index)
        start = index + 1
    return result


def _process(reference, request, volume, budget, background):
    """Denoise in physical arc, retaining an ordered <=0.6-mm correspondence.

    Every original vertex is in the verification partition. Between partition
    vertices both reference/candidate are linear in reference arc; convexity bounds
    the whole chords in both directions, including loops. No anatomical shortcut.
    The dense verified representation is captured in existing SmoothSupport;
    RDP chooses editable handles only, never changes the represented curve.
    """
    from .refinement import curve_arcs
    from .smooth_support import SmoothSupport, MAX_SUPPORT_POINTS

    p = np.asarray(reference, dtype=float)
    # Drop numerical duplicates only. Real constraints retain their exact order.
    p = p[np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-9]]
    fixed = _ordered_indices(p, request.anchors)
    pieces, reference_stations, maximum, offset = [], [], 0.0, 0.0
    for a, z in zip(fixed, fixed[1:]):
        budget.check()
        raw = p[a : z + 1]
        arcs = curve_arcs(raw)
        count = max(2, int(np.ceil(arcs[-1] / 0.5)) + 1)
        if count + sum(map(len, pieces)) > MAX_SUPPORT_POINTS:
            raise ValueError(
                "Tracked geometry exceeds 100000 detail samples at 0.5 mm; no degraded route was accepted"
            )
        stations = np.linspace(0, arcs[-1], count)
        uniform = np.column_stack(
            [np.interp(stations, arcs, raw[:, i]) for i in range(3)]
        )
        step = stations[1] - stations[0]
        radius = max(1, int(np.ceil(4.5 / step)))
        t = np.arange(-radius, radius + 1) * step
        kernel = np.exp(-0.5 * (t / 1.5) ** 2)
        kernel /= kernel.sum()  # sigma = 1.5 mm
        # Linear endpoint continuation avoids the flat tangent of edge padding.
        before = uniform[0] + np.arange(-radius, 0)[:, None] * (uniform[1] - uniform[0])
        after = uniform[-1] + np.arange(1, radius + 1)[:, None] * (
            uniform[-1] - uniform[-2]
        )
        padded = np.vstack((before, uniform, after))
        candidate = np.column_stack(
            [np.convolve(padded[:, i], kernel, "valid") for i in range(3)]
        )
        candidate[0], candidate[-1] = raw[0], raw[-1]
        partition = np.unique(np.r_[arcs, stations])
        raw_partition = np.column_stack(
            [np.interp(partition, arcs, raw[:, i]) for i in range(3)]
        )
        good = False
        for strength in (1.0, 0.75, 0.5, 0.25):
            proposed = uniform + strength * (candidate - uniform)
            proposed[0], proposed[-1] = raw[0], raw[-1]
            mapped = np.column_stack(
                [np.interp(partition, stations, proposed[:, i]) for i in range(3)]
            )
            deviation = float(np.max(np.linalg.norm(mapped - raw_partition, axis=1)))
            if deviation <= TOLERANCE_MM and _supported(
                volume,
                replace(request, anchors=(tuple(raw[0]), tuple(raw[-1]))),
                mapped,
                background,
            ):
                good = True
                maximum = max(maximum, deviation)
                pieces.append(proposed)
                reference_stations.append(stations + offset)
                break
        if not good:
            # Preserve supported sharp reversals/large native corners honestly.
            pieces.append(raw)
            reference_stations.append(arcs + offset)
        offset += arcs[-1]
    curve = np.vstack([pieces[0], *(v[1:] for v in pieces[1:])])
    if len(curve) > MAX_SUPPORT_POINTS:
        raise ValueError("Tracked geometry detail exceeds 100000 samples")
    fixed = _ordered_indices(curve, request.anchors)
    controls, _ = simplify(curve, fixed, tolerance=0.15, check=budget.check)
    indices = _ordered_indices(curve, controls)
    # At most 10 mm between handles: ordinary VASC-11 editing remains local.
    arcs = curve_arcs(curve)
    for a, z in zip(indices.copy(), indices[1:].copy()):
        for s in np.arange(arcs[a] + 10.0, arcs[z] - 0.01, 10.0):
            indices.append(int(np.searchsorted(arcs, s)))
    indices = sorted(set(indices))
    controls = tuple(map(tuple, curve[indices]))
    if len(controls) > MAX_POINTS:
        raise ValueError("Tracked course exceeds 4096 editable controls")
    support = SmoothSupport(
        controls, tuple(arcs[indices]), tuple(map(tuple, curve)), tuple(arcs)
    )
    correspondence = np.concatenate(
        [reference_stations[0], *(s[1:] for s in reference_stations[1:])]
    )
    return controls, support, maximum, correspondence


def track(volume, request, cancel=None, progress=None):
    cancel, progress = cancel or Event(), progress or (lambda message: None)
    budget = _Budget(cancel)
    budget.check()
    if (
        volume.ndim != 3
        or tuple(volume.shape) != request.source.shape
        or not np.issubdtype(volume.dtype, np.number)
    ):
        raise ValueError("Tracking requires the unchanged original scalar volume")
    b = basis(request.source)
    spacing = np.linalg.norm(b, axis=0)
    if not np.allclose((b / spacing).T @ (b / spacing), np.eye(3), atol=1e-5):
        raise ValueError(
            "Tracking supports oblique orthogonal volumes; sheared grids are unsupported"
        )
    coarse_spacing = ()
    for expansion in sorted(
        {request.settings.expansion, min(3.0, request.settings.expansion * 2), 3.0}
    ):
        search = replace(
            request, settings=replace(request.settings, expansion=expansion)
        )
        bounds = search_region(search)
        try:
            if np.prod(bounds[1] - bounds[0], dtype=np.int64) <= MAX_VOXELS:
                raw = _native(volume, search, cancel, progress, budget, bounds)
                reference, warning_edges = raw.reference, raw.warning_edges
                background = raw.background
            else:
                discovery, coarse_spacing = _coarse(
                    volume, search, bounds, budget, progress
                )
                reference, warning_edges = _refine(
                    volume, request, discovery, budget, progress
                )
                background = discovery.background
            break
        except ValueError as error:
            if (
                isinstance(error, TrackingCancelled)
                or "No supported path" not in str(error)
                or expansion == 3.0
            ):
                raise
            budget.retries += 1
            progress("No supported route in initial region; expanding discovery bounds")
    points, support, deviation, correspondence = _process(
        reference, request, volume, budget, background
    )
    from .refinement import curve_arcs

    raw_arcs = curve_arcs(reference)
    # Color intervals on the same processed curve as the reviewed/accepted line.
    raw_edges = np.clip(
        np.searchsorted(raw_arcs, correspondence, side="right") - 1,
        0,
        len(reference) - 2,
    )
    warning_set = set(warning_edges)
    warning_edges = tuple(
        i
        for i in range(len(raw_edges) - 1)
        if any(j in warning_set for j in range(raw_edges[i], raw_edges[i + 1] + 1))
    )
    warnings = (
        ("Review orange portions: weak support, sharp turns or a large detour.",)
        if warning_edges
        else ()
    )
    # If preserving a sharp route was necessary, it remains visible for CT review.
    budget.check()
    return TrackingResult(
        request,
        points,
        reference,
        warning_edges,
        warnings,
        budget.visited,
        monotonic() - budget.started,
        budget.regions[0],
        deviation,
        support.points,
        support,
        tuple(budget.regions),
        coarse_spacing,
        budget.retries,
        background,
    )
