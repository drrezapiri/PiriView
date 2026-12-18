"""Native face-connected A* with tiled physical distance-to-boundary costs."""

from collections import OrderedDict
from heapq import heappop, heappush
from itertools import pairwise
from time import monotonic

import numpy as np
from scipy.ndimage import distance_transform_edt

from .smooth_support import SmoothSupport
from .tracking import MAX_HEAP, TrackingCancelled, TrackingResult


def track_segmentation(binding, request, cancel, progress=lambda _: None):
    started = monotonic()
    visited = 0

    def check():
        if cancel.is_set():
            raise TrackingCancelled(
                "Tracking cancelled; constraints retained for Retry"
            )
        if monotonic() - started > 45:
            raise ValueError(
                "Segmentation tracking reached its 45 s budget; add ordered guidance points"
            )

    check()
    if not np.all(binding.inside(request.anchors)):
        raise ValueError(
            "Start, End and every guidance point must be inside the selected segmentation; points were not moved"
        )
    affine = binding.affine
    basis = affine[:3, :3]
    spacing = np.linalg.norm(basis, axis=0)
    if not np.allclose((basis / spacing).T @ (basis / spacing), np.eye(3), atol=1e-6):
        raise ValueError("Segmentation tracking does not support sheared grids")
    values = binding.mask.values
    shape = np.array(values.shape[::-1])
    anchors = binding.native(request.anchors)
    indices = np.floor(anchors + 0.5).astype(int)
    tiles = OrderedDict()
    tile_size = 48
    halo = 12

    def distance(index):
        tile = tuple(index // tile_size)
        if tile not in tiles:
            check()
            lo = np.maximum(0, np.array(tile) * tile_size - halo)
            hi = np.minimum(shape, (np.array(tile) + 1) * tile_size + halo)
            region = tuple(slice(int(a), int(b)) for a, b in zip(lo[::-1], hi[::-1]))
            foreground = np.pad(values[region] == binding.label_value, 1)
            field = distance_transform_edt(foreground, sampling=spacing[::-1])[
                1:-1, 1:-1, 1:-1
            ]
            check()
            tiles[tile] = lo, field
            while len(tiles) > 8:
                tiles.popitem(last=False)
        tiles.move_to_end(tile)
        lo, field = tiles[tile]
        x, y, z = index - lo
        return float(field[z, y, x])

    neighbors = tuple((axis, direction) for axis in range(3) for direction in (-1, 1))
    dense = []
    fixed = []
    for k, (start, goal) in enumerate(pairwise(indices)):
        check()
        progress(f"Segmentation route {k + 1}/{len(indices) - 1}")
        a, b = tuple(start), tuple(goal)
        queue = [(float(np.linalg.norm((start - goal) * spacing)), 0.0, a)]
        costs = {a: 0.0}
        previous = {}
        closed = set()
        while queue:
            _, cost, node = heappop(queue)
            if node in closed:
                continue
            closed.add(node)
            visited += 1
            if visited % 128 == 0:
                check()
            if visited > 750_000 or len(queue) > MAX_HEAP:
                raise ValueError(
                    "Segmentation tracking reached the 750000-node/heap budget; add guidance points"
                )
            if node == b:
                break
            v = np.array(node)
            for axis, direction in neighbors:
                w = v.copy()
                w[axis] += direction
                if (
                    np.any(w < 0)
                    or np.any(w >= shape)
                    or values[w[2], w[1], w[0]] != binding.label_value
                ):
                    continue
                other = tuple(w)
                if other in closed:
                    continue
                step = spacing[axis] * (
                    1.0 + 4.0 * spacing.min() / (distance(w) + 0.25 * spacing.min())
                )
                updated = cost + step
                if updated < costs.get(other, float("inf")):
                    costs[other] = updated
                    previous[other] = node
                    heuristic = float(np.linalg.norm((w - goal) * spacing))
                    heappush(queue, (updated + heuristic, updated, other))
        else:
            raise ValueError(
                "No face-connected route: endpoint/guidance is in another component or a segmentation gap blocks it"
            )
        nodes = [b]
        while nodes[-1] != a:
            nodes.append(previous[nodes[-1]])
        world = np.asarray(nodes[::-1]) @ basis.T + affine[:3, 3]
        # Exact physical constraints survive. A point-to-centre segment within a
        # convex voxel cell is contained; no snapping of the placed point occurs.
        leg = [np.array(request.anchors[k]), *world, np.array(request.anchors[k + 1])]
        compact = [leg[0]]
        for p in leg[1:]:
            if np.linalg.norm(p - compact[-1]) > 1e-7:
                compact.append(p)
        if not dense:
            dense.append(compact[0])
            fixed.append(0)
        dense.extend(compact[1:])
        fixed.append(len(dense) - 1)
    p = np.array(dense)
    # Arc-local Laplacian proposals are accepted only after exact cell traversal
    # checks on both adjacent represented chords. Fixed user constraints never move.
    fixed_set = set(fixed)
    for _ in range(5):
        for i in range(1, len(p) - 1):
            if i in fixed_set:
                continue
            check()
            candidate = 0.5 * p[i] + 0.25 * (p[i - 1] + p[i + 1])
            if (
                binding.inside(candidate[None])[0]
                and binding.segment_inside(p[i - 1], candidate, check)
                and binding.segment_inside(candidate, p[i + 1], check)
            ):
                p[i] = candidate
    # Remove tiny chords conservatively, without shortcutting outside the mask.
    kept = [0]
    for i in range(1, len(p) - 1):
        if (
            i in fixed_set
            or np.linalg.norm(p[i] - p[kept[-1]]) >= 0.01
            or not binding.segment_inside(p[kept[-1]], p[i + 1], check)
        ):
            kept.append(i)
    kept.append(len(p) - 1)
    fixed = [kept.index(i) for i in fixed]
    p = p[kept]
    if not binding.curve_inside(p, check):
        raise ValueError(
            "Generated represented curve is not strictly inside the selected segmentation"
        )
    if any(not request.source.contains(v) for v in p):
        raise ValueError("Selected segmentation route leaves the source image coverage")
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    handles = set(fixed)
    last = 0
    for i in range(1, len(p) - 1):
        if arc[i] - arc[last] >= 4.0:
            handles.add(i)
            last = i
    handle_indices = sorted(handles)
    points = tuple(tuple(map(float, p[i])) for i in handle_indices)
    if len(points) > 4096 or any(
        np.linalg.norm(np.subtract(a, b)) < 0.01 for a, b in pairwise(points)
    ):
        raise ValueError(
            "Route has too many or coincident controls; adjust guidance points"
        )
    curve = tuple(tuple(map(float, v)) for v in p)
    support = SmoothSupport(
        points, tuple(map(float, arc[handle_indices])), curve, tuple(map(float, arc))
    )
    check()
    return TrackingResult(
        request,
        points,
        curve,
        (),
        (),
        visited,
        monotonic() - started,
        tuple(values.shape),
        0.0,
        curve,
        support,
    )
