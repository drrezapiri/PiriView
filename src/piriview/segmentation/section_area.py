"""Exact area of one planar component in an affine categorical voxel grid.

Native cells partition the plane without overlapping interiors. Their exact
intersection areas therefore add; no polygon union or contour approximation is
needed. Positive-length shared faces/edges define planar component connectivity.
This is read-only shared geometry, not a mask, navigation or measurement owner.
"""

from dataclasses import dataclass
from itertools import combinations, product

import numpy as np
from scipy.ndimage import label as label_components
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

MAX_CANDIDATES = 2_000_000
MAX_ACTIVE_CELLS = 200_000
_CORNERS = np.array(tuple(product((-0.5, 0.5), repeat=3)))
_EDGES = np.array(
    [
        (i, j)
        for i, j in combinations(range(8), 2)
        if np.count_nonzero(_CORNERS[i] != _CORNERS[j]) == 1
    ]
)
# One direction per pair, including edge contacts if the plane contains the edge.
_NEIGHBORS = tuple(
    np.array(p)
    for p in product((-1, 0, 1), repeat=3)
    if 1 <= np.count_nonzero(p) <= 2 and next(v for v in p if v) != -1
)


class SectionFieldIncomplete(ValueError):
    def __init__(self, extent):
        super().__init__("Cross-section reaches the bounded local sampling field")
        self.extent = extent


@dataclass(frozen=True)
class SectionArea:
    area: float
    extent_mm: float
    cells: int


class SectionAreaSampler:
    def __init__(self, values, label_value, affine):
        self.values = values  # Immutable original buffer; never copy/resample it.
        self.label_value = label_value
        self.affine = np.asarray(affine, float)
        self.basis = self.affine[:3, :3]
        self.inverse = np.linalg.inv(self.basis)
        self.origin = self.affine[:3, 3]
        self.sizes = np.array(values.shape[::-1])
        self.strides = np.array(
            (1, self.sizes[0], self.sizes[0] * self.sizes[1]), np.int64
        )
        self.volume = abs(float(np.linalg.det(self.basis)))
        self.spacing = np.linalg.norm(self.basis, axis=0)

    def area(self, center, row, column, radius_mm, check=lambda: None):
        check()
        center = np.asarray(center, float)
        axes = np.column_stack((row, column)).astype(float)
        axes /= np.linalg.norm(axes, axis=0)
        if not np.isfinite(axes).all() or abs(axes[:, 0] @ axes[:, 1]) > 1e-7:
            raise ValueError("Cross-section needs calibrated perpendicular plane axes")
        n = np.cross(axes[:, 0], axes[:, 1])
        coeff = n @ self.basis
        first = np.flatnonzero(abs(coeff) > 1e-10)[0]
        if coeff[first] < 0:
            n = -n
            coeff = -coeff
        native = self.inverse @ (center - self.origin)
        nonzero = np.flatnonzero(abs(coeff) > 1e-10)
        if len(nonzero) == 1:
            return self._native(native, axes, coeff, int(nonzero[0]), radius_mm, check)
        return self._oblique(native, axes, coeff, radius_mm, check)

    def _bounds(self, native, axes, radius):
        corners = (
            native
            + np.array(tuple(product((-radius, radius), repeat=2)))
            @ (self.inverse @ axes).T
        )
        lo = np.maximum(0, np.floor(corners.min(axis=0) - 0.5).astype(int))
        hi = np.minimum(self.sizes - 1, np.ceil(corners.max(axis=0) + 0.5).astype(int))
        return lo, hi

    @staticmethod
    def _incident(native):
        choices = []
        for p in native:
            nearest = int(np.floor(p + 0.5))
            boundary = int(np.rint(p + 0.5))
            choices.append(
                (boundary - 1, boundary)
                if abs(p + 0.5 - boundary) < 1e-8
                else (nearest,)
            )
        return np.array(tuple(product(*choices)), int)

    @staticmethod
    def _choose(labels, indices):
        found = np.unique(labels[indices])
        found = found[found >= 0]
        if not len(found):
            raise ValueError(
                "Path position is outside the selected cross-sectional region"
            )
        if len(found) != 1:
            raise ValueError(
                "Path position touches multiple disconnected cross-sectional regions"
            )
        return int(found[0])

    def _native(self, native, axes, coeff, axis, radius, check):
        index = int(np.floor(native[axis] + 0.5 + 1e-9))
        if not 0 <= index < self.sizes[axis]:
            raise ValueError("No segmentation coverage at the path position")
        other = [i for i in range(3) if i != axis]
        lo, hi = self._bounds(native, axes, radius)
        count = int(np.prod(hi[other] - lo[other] + 1))
        if np.any(lo[other] > hi[other]) or count <= 0:
            raise ValueError("No selected segmentation region on this plane")
        if count * 4 > MAX_CANDIDATES:
            raise ValueError("Cross-section exceeds the 500000-cell plane limit")
        region = [slice(int(a), int(b) + 1) for a, b in zip(lo, hi)]
        region[axis] = index
        binary = (self.values[tuple(region[::-1])] == self.label_value).T
        check()
        labels, _ = label_components(binary)
        check()
        incident = self._incident(native)[:, other] - lo[other]
        inside = np.all((incident >= 0) & (incident < np.array(binary.shape)), axis=1)
        selected = labels[tuple(incident[inside].T)] - 1
        component = self._choose(selected, np.arange(len(selected))) + 1
        cells = np.argwhere(labels == component) + lo[other]
        if np.any(cells == 0) or np.any(cells == self.sizes[other] - 1):
            raise ValueError(
                "Cross-section is incomplete within original segmentation coverage"
            )
        points = np.empty((len(cells), 3))
        points[:, axis] = native[axis]
        points[:, other] = cells
        projected = (points - native) @ (self.basis.T @ axes)
        half = 0.5 * np.sum(abs(self.basis[:, other].T @ axes), axis=0)
        extent = float(np.max(abs(projected) + half))
        if extent >= radius - 1e-7:
            raise SectionFieldIncomplete(extent)
        check()
        return SectionArea(
            len(cells) * self.volume / abs(coeff[axis]), extent, len(cells)
        )

    def _oblique(self, native, axes, coeff, radius, check):
        lo, hi = self._bounds(native, axes, radius)
        if np.any(lo > hi):
            raise ValueError("No segmentation coverage at the path position")
        dominant = int(np.argmax(abs(coeff)))
        other = [i for i in range(3) if i != dominant]
        shape = hi[other] - lo[other] + 1
        count = int(np.prod(shape))
        if count * 4 > MAX_CANDIDATES:
            raise ValueError("Cross-section exceeds the 2-million-candidate limit")
        # At most four dominant-axis cells per native pair can intersect a plane.
        nodes = []
        active_count = 0
        half = 0.5 * np.sum(abs(coeff))
        constant = float(coeff @ native)
        for start in range(0, count, 8192):
            check()
            pairs = (
                np.column_stack(
                    np.unravel_index(
                        np.arange(start, min(count, start + 8192)), tuple(shape)
                    )
                )
                + lo[other]
            )
            position = (constant - pairs @ coeff[other]) / coeff[dominant]
            xyz = np.empty((len(pairs), 4, 3), int)
            xyz[:, :, other] = pairs[:, None, :]
            xyz[:, :, dominant] = np.floor(position).astype(int)[:, None] + np.arange(
                -1, 3
            )
            xyz = xyz.reshape(-1, 3)
            inside = np.all((xyz >= lo) & (xyz <= hi), axis=1)
            xyz = xyz[inside]
            signed = (xyz - native) @ coeff
            intersects = (signed + half > 1e-10) & (signed - half <= 1e-10)
            xyz = xyz[intersects]
            foreground = self.values[tuple(xyz[:, ::-1].T)] == self.label_value
            if np.any(foreground):
                active_count += int(foreground.sum())
                if active_count > MAX_ACTIVE_CELLS:
                    raise ValueError(
                        "Cross-section exceeds the 200000-active-cell memory limit"
                    )
                nodes.append(xyz[foreground])
        if not nodes:
            raise ValueError("No selected segmentation region on this physical plane")
        xyz = np.concatenate(nodes)
        if len(xyz) > MAX_ACTIVE_CELLS:
            raise ValueError(
                "Cross-section exceeds the 200000-active-cell memory limit"
            )
        ids = xyz @ self.strides
        order = np.argsort(ids)
        xyz = xyz[order]
        ids = ids[order]
        check()
        signed = (xyz - native) @ coeff
        # Vectorized edge-plane intersections; local coordinates avoid large-LPS
        # cancellation. Duplicate corner hits contribute zero shoelace edges.
        areas = []
        bounds = []
        coverage = []
        transform = self.basis.T @ axes
        for start in range(0, len(xyz), 4096):
            check()
            v = xyz[start : start + 4096]
            s = signed[start : start + 4096]
            d = s[:, None] + _CORNERS @ coeff
            a, b = d[:, _EDGES[:, 0]], d[:, _EDGES[:, 1]]
            t = np.divide(a, a - b, out=np.zeros_like(a), where=abs(a - b) > 1e-20)
            crossings = _CORNERS[_EDGES[:, 0]] + t[:, :, None] * (
                _CORNERS[_EDGES[:, 1]] - _CORNERS[_EDGES[:, 0]]
            )
            vertices = np.concatenate(
                (np.broadcast_to(_CORNERS, (len(v), 8, 3)), crossings), axis=1
            )
            valid = np.concatenate((abs(d) < 1e-9, a * b < 0), axis=1)
            xy = vertices @ transform
            centroid = (
                np.sum(np.where(valid[:, :, None], xy, 0.0), axis=1)
                / np.maximum(1, valid.sum(axis=1))[:, None]
            )
            relative = xy - centroid[:, None, :]
            angles = np.where(
                valid, np.arctan2(relative[:, :, 1], relative[:, :, 0]), np.inf
            )
            indices = np.argsort(angles, axis=1)
            poly = np.take_along_axis(xy, indices[:, :, None], axis=1)
            sorted_valid = np.take_along_axis(valid, indices, axis=1)
            poly = np.where(sorted_valid[:, :, None], poly, poly[:, :1])
            area = (
                abs(
                    np.sum(
                        poly[:, :, 0] * np.roll(poly[:, :, 1], -1, axis=1)
                        - poly[:, :, 1] * np.roll(poly[:, :, 0], -1, axis=1),
                        axis=1,
                    )
                )
                * 0.5
            )
            areas.append(area)
            projected = (v - native) @ transform
            extent = np.max(
                np.where(valid[:, :, None], abs(xy + projected[:, None, :]), 0.0),
                axis=(1, 2),
            )
            bounds.append(extent)
            physical = v[:, None, :] + vertices
            at_edge = np.any(
                (physical <= -0.5 + 1e-8) | (physical >= self.sizes - 0.5 - 1e-8),
                axis=2,
            )
            coverage.append(np.any(valid & at_edge, axis=1))
        area = np.concatenate(areas)
        extent = np.concatenate(bounds)
        clipped = np.concatenate(coverage)
        positive = area > 1e-10
        xyz, ids, signed, area, extent, clipped = (
            a[positive] for a in (xyz, ids, signed, area, extent, clipped)
        )
        if not len(xyz):
            raise ValueError("No positive-area segmentation cross-section")
        check()
        rows = []
        columns = []
        for delta in _NEIGHBORS:
            check()
            neighbors = xyz + delta
            valid = np.all((neighbors >= 0) & (neighbors < self.sizes), axis=1)
            moved = np.flatnonzero(delta)
            free = np.flatnonzero(delta == 0)
            residual = signed + 0.5 * float(coeff @ delta)
            if len(moved) == 1:
                valid &= abs(residual) < 0.5 * np.sum(abs(coeff[free])) - 1e-10
            else:
                valid &= (abs(coeff[free[0]]) < 1e-10) & (abs(residual) < 1e-9)
            source = np.flatnonzero(valid)
            neighbor_ids = neighbors[source] @ self.strides
            destination = np.searchsorted(ids, neighbor_ids)
            keep = destination < len(ids)
            source, destination, neighbor_ids = (
                source[keep],
                destination[keep],
                neighbor_ids[keep],
            )
            keep = ids[destination] == neighbor_ids
            if np.any(keep):
                rows.append(source[keep])
                columns.append(destination[keep])
        check()
        if rows:
            row = np.concatenate(rows)
            column = np.concatenate(columns)
            graph = coo_matrix(
                (np.ones(len(row), np.uint8), (row, column)), shape=(len(ids), len(ids))
            ).tocsr()
            _, components = connected_components(graph, directed=False)
        else:
            components = np.arange(len(ids))
        check()
        incident = self._incident(native)
        incident = incident[np.all((incident >= 0) & (incident < self.sizes), axis=1)]
        positions = np.searchsorted(ids, incident @ self.strides)
        positions = positions[positions < len(ids)]
        # Preserve only exact incident-cell matches, never a nearby vessel.
        candidates = set(map(int, incident @ self.strides))
        positions = np.array([p for p in positions if int(ids[p]) in candidates], int)
        component = self._choose(components, positions)
        selected = components == component
        if np.any(clipped[selected]):
            raise ValueError(
                "Cross-section is incomplete within original segmentation coverage"
            )
        reach = float(extent[selected].max())
        if reach >= radius - 1e-7:
            raise SectionFieldIncomplete(reach)
        check()
        return SectionArea(float(area[selected].sum()), reach, int(selected.sum()))
