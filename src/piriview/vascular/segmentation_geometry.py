"""Immutable quantitative mask binding and exact finite-cell plane intersections.

The original categorical grid is authoritative. Polygons are intersections of its
half-open voxel cells, not contours of a CPR bitmap. GEOS unions preserve holes.
"""

from dataclasses import dataclass, field
from functools import cached_property
from itertools import combinations, pairwise, product
from threading import Event
from time import monotonic

import numpy as np
from shapely import union_all
from shapely.geometry import Point, Polygon, box

from piriview.core.cancellation import check_cancelled
from piriview.segmentation.plane_editing import PlaneFootprint


@dataclass(frozen=True)
class MaskBinding:
    key: tuple
    mask: object = field(compare=False, repr=False)
    label_value: int
    label_id: str
    to_source: object

    @cached_property
    def affine(self):
        a = np.array(self.mask.affine)
        # RigidTransform exposes a physical points API; avoid another convention.
        p = self.to_source.points(np.vstack((a[:3, 3], (a[:3, 3] + a[:3, :3].T))))
        a[:3, 3] = p[0]
        a[:3, :3] = (p[1:] - p[0]).T
        return a

    @cached_property
    def inverse(self):
        return np.linalg.inv(self.affine)

    def native(self, points):
        inverse = self.inverse
        return np.asarray(points) @ inverse[:3, :3].T + inverse[:3, 3]

    def inside(self, points):
        xyz = self.native(points)
        valid = np.isfinite(xyz).all(axis=-1) & np.all(
            (xyz >= -0.5) & (xyz < np.array(self.mask.values.shape[::-1]) - 0.5),
            axis=-1,
        )
        flat = xyz.reshape(-1, 3)
        ok = valid.reshape(-1)
        result = np.zeros(len(flat), bool)
        indices = np.floor(flat[ok] + 0.5).astype(int)
        result[ok] = self.mask.values[tuple(indices[:, ::-1].T)] == self.label_value
        return result.reshape(xyz.shape[:-1])

    def segment_inside(self, a, b, check=lambda: None):
        """Exact open-cell traversal: test each positive-length voxel interval.

        At simultaneous face crossings require a face-connected local bridge;
        diagonal/corner-only contacts cannot become a corridor.
        """
        a, b = self.native((a, b))
        d = b - a
        cuts = [0.0, 1.0]
        for x, delta, end in zip(a, d, b):
            if abs(delta) < 1e-12:
                continue
            edges = np.arange(np.floor(min(x, end) + 0.5) + 0.5, max(x, end), 1.0)
            cuts.extend(((edges - x) / delta).tolist())
        cuts = np.unique(np.clip(cuts, 0, 1))
        xyz = a + ((cuts[:-1] + cuts[1:]) * 0.5)[:, None] * d
        indices = np.floor(xyz + 0.5).astype(int)
        shape = np.array(self.mask.values.shape[::-1])
        if np.any(indices < 0) or np.any(indices >= shape):
            return False
        if not np.all(self.mask.values[tuple(indices[:, ::-1].T)] == self.label_value):
            return False
        for k in range(1, len(indices)):
            if k % 128 == 0:
                check()
            previous, current = indices[k - 1], indices[k]
            axes = np.flatnonzero(previous != current)
            if len(axes) <= 1:
                continue
            # A simultaneous crossing needs a face-connected bridge among the
            # incident cells. Never walk a corner through empty background.
            pending = [tuple(previous)]
            reached = {tuple(previous)}
            candidates = {
                tuple(p)
                for p in product(
                    *[
                        (int(previous[i]), int(current[i]))
                        if i in axes
                        else (int(previous[i]),)
                        for i in range(3)
                    ]
                )
            }
            while pending:
                v = pending.pop()
                for axis in axes:
                    w = list(v)
                    w[axis] = int(
                        current[axis] if v[axis] == previous[axis] else previous[axis]
                    )
                    w = tuple(w)
                    if (
                        w in candidates
                        and w not in reached
                        and self.mask.values[w[2], w[1], w[0]] == self.label_value
                    ):
                        reached.add(w)
                        pending.append(w)
            if tuple(current) not in reached:
                return False
        return True

    def curve_inside(self, curve, check=lambda: None):
        p = np.asarray(curve)
        if not np.all(self.inside(p)):
            return False
        for a, b in pairwise(p):
            check()
            if not self.segment_inside(a, b, check):
                return False
        return True


@dataclass(frozen=True)
class CrossSection:
    regions: tuple
    complete: tuple
    origin: tuple
    row: tuple
    column: tuple

    def choose(self, location=None):
        if not self.regions:
            raise ValueError("No selected segmentation region on this physical plane")
        if location is None:
            if len(self.regions) != 1:
                raise ValueError(
                    "Multiple regions: click the intended segmentation region"
                )
            index = 0
        else:
            p = Point(*location)
            found = [i for i, g in enumerate(self.regions) if g.covers(p)]
            if len(found) != 1:
                raise ValueError(
                    "The position is outside the selected cross-sectional region"
                )
            index = found[0]
        if not self.complete[index]:
            raise ValueError(
                "Cross-section is incomplete; enlarge the orthogonal FOV or check segmentation coverage"
            )
        return self.regions[index]

    def world(self, coordinates):
        p = np.asarray(coordinates)
        return np.asarray(self.origin) + p[:, :1] * self.row + p[:, 1:] * self.column


def _coverage(affine, shape, origin, row, column):
    corners = np.array(tuple(product(*[(-0.5, n - 0.5) for n in shape[::-1]])))
    world = corners @ affine[:3, :3].T + affine[:3, 3]
    normal = np.cross(row, column)
    signed = (world - origin) @ normal
    vertices = []
    for i, j in combinations(range(8), 2):
        if np.count_nonzero(corners[i] != corners[j]) != 1:
            continue
        a, b = signed[i], signed[j]
        if abs(a) < 1e-9:
            vertices.append(world[i])
        if abs(b) < 1e-9:
            vertices.append(world[j])
        if a * b < 0:
            vertices.append(world[i] + a / (a - b) * (world[j] - world[i]))
    if len(vertices) < 3:
        return Polygon()
    xy = (np.asarray(vertices) - origin) @ np.column_stack((row, column))
    return Polygon(
        xy[np.argsort(np.arctan2(*(xy - xy.mean(axis=0))[:, ::-1].T))]
    ).convex_hull


def _native_rectangles(binding, origin, row, column, low, high, check):
    """Exact native-face fast path: union row runs, not individual pixel boxes."""
    a = binding.affine
    coeff = np.cross(row, column) @ a[:3, :3]
    nonzero = np.flatnonzero(abs(coeff) > 1e-8)
    if len(nonzero) != 1:
        return None
    axis = int(nonzero[0])
    other = [i for i in range(3) if i != axis]
    xyz = binding.native(origin[None])[0]
    index = int(np.floor(xyz[axis] + 0.5 + 1e-9))
    sizes = np.array(binding.mask.values.shape[::-1])
    if not 0 <= index < sizes[axis]:
        return []
    corners = origin + np.asarray(tuple(product(*zip(low, high)))) @ np.array(
        (row, column)
    )
    v = binding.native(corners)
    lo = np.maximum(0, np.floor(v.min(axis=0) - 0.5).astype(int))
    hi = np.minimum(sizes - 1, np.ceil(v.max(axis=0) + 0.5).astype(int))
    if np.any(lo[other] > hi[other]):
        return []
    if int(np.prod(hi[other] - lo[other] + 1)) > 500_000:
        raise ValueError("Cross-section exceeds the 500000-cell plane limit")
    region = [slice(int(lo[i]), int(hi[i]) + 1) for i in range(3)]
    region[axis] = index
    # Array slice/row/column reverses physical column/row/slice axes.
    binary = binding.mask.values[tuple(region[::-1])] == binding.label_value
    binary = binary.T  # rows=other[0], columns=other[1]
    polygons = []
    field = box(low[0], low[1], high[0], high[1])
    for j, line in enumerate(binary):
        if j % 128 == 0:
            check()
        cuts = np.flatnonzero(np.diff(np.r_[False, line, False]))
        for start, stop in zip(cuts[::2], cuts[1::2]):
            rect = np.empty((4, 3))
            rect[:, axis] = xyz[axis]
            rect[:, other[0]] = (
                j + lo[other[0]] - 0.5,
                j + lo[other[0]] + 0.5,
                j + lo[other[0]] + 0.5,
                j + lo[other[0]] - 0.5,
            )
            rect[:, other[1]] = (
                start + lo[other[1]] - 0.5,
                start + lo[other[1]] - 0.5,
                stop + lo[other[1]] - 0.5,
                stop + lo[other[1]] - 0.5,
            )
            points = rect @ a[:3, :3].T + a[:3, 3]
            polygon = Polygon(
                (points - origin) @ np.column_stack((row, column))
            ).intersection(field)
            if not polygon.is_empty and polygon.area > 1e-10:
                polygons.append(polygon)
                if len(polygons) > 50_000:
                    raise ValueError(
                        "Cross-section exceeds the 50000-polygon memory limit"
                    )
    return polygons


def intersect(binding, origin, row, column, bounds, cancel=None):
    """Exact union of native cell intersections in physical millimetres.

    Bounded to one finite plane field and 2M candidate cells by PlaneFootprint.
    No new LabelMap or copied voxel buffer is constructed.
    """
    cancel = cancel or Event()
    deadline = monotonic() + 10.0

    def check():
        check_cancelled()
        if cancel.is_set():
            raise ValueError("Calculation cancelled")
        if monotonic() > deadline:
            raise ValueError("Cross-section exceeded its 10 s processing budget")

    class BoundedCancellation:
        def is_set(self):
            check()
            return False

    row, column = np.asarray(row, float), np.asarray(column, float)
    row = row / np.linalg.norm(row)
    column = column / np.linalg.norm(column)
    if abs(row @ column) > 1e-7:
        raise ValueError("Cross-section needs perpendicular calibrated axes")
    origin = np.asarray(origin, float)
    # A grid descriptor with the same immutable original storage, transformed
    # into source LPS. This is a geometry adapter, never another mask owner.
    from types import SimpleNamespace

    grid = SimpleNamespace(affine=binding.affine, values=binding.mask.values)
    plane = PlaneFootprint(tuple(origin), tuple(row), tuple(column), (1, 1))
    low, high = np.asarray(bounds[0]), np.asarray(bounds[1])
    polygons = _native_rectangles(binding, origin, row, column, low, high, check)
    if polygons is None:
        polygons = []
        for index, poly in plane.polygons(grid, low, high, BoundedCancellation()):
            if grid.values.flat[index] == binding.label_value:
                polygons.append(Polygon(poly))
                if len(polygons) > 50_000:
                    raise ValueError(
                        "Cross-section exceeds the 50000-polygon memory limit"
                    )
    check()
    merged = union_all(polygons, grid_size=1e-8)
    check()
    regions = (
        (merged,)
        if merged.geom_type == "Polygon" and not merged.is_empty
        else tuple(
            g
            for g in getattr(merged, "geoms", ())
            if g.geom_type == "Polygon" and g.area > 1e-10
        )
    )
    boundary = box(low[0], low[1], high[0], high[1]).boundary
    coverage = _coverage(grid.affine, grid.values.shape, origin, row, column)
    complete = tuple(
        g.distance(boundary) > 1e-7
        and not coverage.is_empty
        and g.distance(coverage.boundary) > 1e-7
        for g in regions
    )
    return CrossSection(regions, complete, tuple(origin), tuple(row), tuple(column))


def profile_section(binding, center, row, column, cancel, check):
    radius = max(4.0, float(np.linalg.norm(binding.affine[:3, :3], axis=0).max()) * 2)
    while radius <= 512.0:
        check()
        section = intersect(
            binding, center, row, column, ((-radius, -radius), (radius, radius)), cancel
        )
        try:
            return section.choose((0.0, 0.0))
        except ValueError as error:
            if "incomplete" not in str(error):
                raise
            # Coverage clipping is not repairable by expanding the local field.
            region = next((g for g in section.regions if g.covers(Point(0, 0))), None)
            if (
                region is None
                or region.distance(box(-radius, -radius, radius, radius).boundary)
                > 1e-7
            ):
                raise
        radius *= 2
    raise ValueError(
        "Complete cross-section exceeds the bounded 512 mm sampling radius"
    )


@dataclass(frozen=True)
class DiameterProfile:
    key: tuple
    distance_mm: tuple
    area_mm2: tuple
    diameter_mm: tuple
    reasons: tuple
    seconds: float
    processed_count: int | None = None
    stop_reason: str = ""

    @property
    def completed_stations(self):
        return (
            len(self.distance_mm)
            if self.processed_count is None
            else self.processed_count
        )

    @property
    def partial(self):
        return self.completed_stations < len(self.distance_mm)


PROFILE_BUDGET_SECONDS = 60.0


class ProfileBudgetExceeded(ValueError):
    pass


def calculate_profile(binding, request, cancel, progress=lambda _: None):
    """~1 mm stations, exact native-cell component areas and useful partial data."""
    from math import pi, sqrt

    from piriview.segmentation.section_area import (
        SectionAreaSampler,
        SectionFieldIncomplete,
    )

    from .cpr import parameterize_path

    path, key = request
    started = monotonic()

    def check():
        check_cancelled()
        if cancel.is_set():
            raise ValueError("Calculation cancelled")
        if monotonic() - started > PROFILE_BUDGET_SECONDS:
            raise ProfileBudgetExceeded(
                f"{PROFILE_BUDGET_SECONDS:g} s processing budget reached"
            )

    # The existing worker's cancellation scope also covers physical frame setup.
    progress("Preparing physical cross-section frames…")
    geometry = parameterize_path(
        path,
        max(1.0, float(np.linalg.norm(binding.affine[:3, :3], axis=0).min()) * 0.5),
    )
    count = min(
        2049,
        max(
            2,
            int(np.ceil(geometry.length_mm / max(1.0, geometry.length_mm / 2048))) + 1,
        ),
    )
    stations = np.linspace(0, geometry.length_mm, count)
    areas = np.full(count, np.nan)
    diameters = np.full(count, np.nan)
    reasons = ["Not calculated"] * count
    sampler = SectionAreaSampler(
        binding.mask.values, binding.label_value, binding.affine
    )
    initial_radius = max(4.0, float(sampler.spacing.max()) * 2)
    radius = initial_radius
    processed = 0
    stopped = ""
    progress(f"Calculating sections: 0/{count}")
    for i, station in enumerate(stations):
        try:
            check()
            center, _, row, column = geometry.at(float(station))
            while True:
                try:
                    section = sampler.area(center, row, column, radius, check)
                    break
                except SectionFieldIncomplete as incomplete:
                    radius = max(
                        radius * 2, incomplete.extent + float(sampler.spacing.max())
                    )
                    if radius > 512.0:
                        raise ValueError(
                            "Complete cross-section exceeds the bounded 512 mm sampling radius"
                        )
            areas[i] = section.area
            diameters[i] = 2 * sqrt(section.area / pi)
            reasons[i] = ""
            # Reuse the proven local reach for nearby stations, while preserving
            # adaptive completeness checks at every section (including branches).
            radius = max(
                initial_radius,
                min(512.0, section.extent_mm * 1.15 + float(sampler.spacing.max())),
            )
        except ProfileBudgetExceeded as error:
            stopped = str(error)
            reasons[i:] = [f"Not calculated: {stopped}"] * (count - i)
            break
        except ValueError as error:
            # Cancellation remains an obsolete-job failure, never a cached
            # partial result. Technical missing/incomplete sections remain gaps.
            if cancel.is_set():
                raise
            try:
                check()
            except ProfileBudgetExceeded as budget:
                stopped = str(budget)
                reasons[i:] = [f"Not calculated: {stopped}"] * (count - i)
                break
            reasons[i] = str(error)
            radius = initial_radius
        processed = i + 1
        if i % 10 == 0 or processed == count:
            progress(
                f"Calculating sections: {processed}/{count} · {monotonic() - started:.1f} s"
            )
    check_cancelled()
    if cancel.is_set():
        raise ValueError("Calculation cancelled")
    progress(
        f"Calculated {processed}/{count} sections"
        + (f" · {stopped}" if stopped else "")
    )
    return DiameterProfile(
        key,
        tuple(map(float, stations)),
        tuple(map(float, areas)),
        tuple(map(float, diameters)),
        tuple(reasons),
        monotonic() - started,
        processed,
        stopped,
    )


def contour_roi(section, location, target, source, creator):
    """One ordinary shared ROI, preserving the exact finite-cell exterior."""
    from uuid import uuid4

    from piriview.measurements.models import RoiAnnotation

    region = section.choose(location)
    if len(region.interiors):
        raise ValueError(
            "This region contains interior holes; the shared editable ROI cannot preserve subtractive holes"
        )
    coordinates = np.asarray(region.simplify(0).exterior.coords)[:-1]
    if len(coordinates) > 4096:
        raise ValueError("Exact contour exceeds the shared 4096-point ROI limit")
    physical = section.world(coordinates)
    basis = np.column_stack((source.slice_step, source.row_step, source.column_step))
    voxels = np.linalg.solve(basis, (physical - source.origin).T).T
    # Displayed CT samples require their original centre-domain coverage, which
    # can be smaller than an associated segmentation's native grid.
    if np.any(voxels < -1e-7) or np.any(voxels > np.array(source.shape) - 1 + 1e-7):
        raise ValueError(
            "Cross-section is incomplete in the displayed source CT coverage"
        )
    return RoiAnnotation(
        uuid4().hex,
        target.source_id,
        "Segmentation contour",
        target.plane,
        tuple(tuple(map(float, p)) for p in physical),
        note="Segmentation-derived quantitative estimate",
        view=target.view,
        created_by=creator,
        association=target.association,
    )
