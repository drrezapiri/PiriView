"""Physical ROI shapes and bounded pixel-centre rasterization, independent of UI."""
from math import pi
from dataclasses import replace
import numpy as np
from .models import RoiAnnotation


def axes(item):
    column = np.asarray(item.plane.column_step, dtype=float)
    column /= np.linalg.norm(column)
    row = np.asarray(item.plane.row_step, dtype=float)
    row -= column * np.dot(row, column)
    row /= np.linalg.norm(row)
    return column, row


def radii(item):
    column, row = axes(item)
    delta = np.asarray(item.points[1]) - item.points[0]
    if item.kind == "circle":
        radius = float(np.linalg.norm(delta))
        return column * radius, row * radius
    return column * abs(np.dot(delta, column)), row * abs(np.dot(delta, row))


def analytic_area(item):
    if getattr(item,'surface',None) is not None:return item.surface.area(item.points)
    if item.kind in ("circle", "ellipse"):
        u, v = radii(item)
        return float(pi * np.linalg.norm(np.cross(u, v)))
    column, row = axes(item)
    area = 0.
    for contour in (item.points, *item.extra_contours):
        offsets = np.asarray(contour) - contour[0]
        x, y = offsets @ column, offsets @ row
        area += float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2)
    return area


def control_points(item):
    return (*item.points, *(p for contour in getattr(item, "extra_contours", ()) for p in contour))


def outline(item, count=96):
    if item.kind not in ("circle", "ellipse"):
        return item.points
    centre = np.asarray(item.points[0])
    u, v = radii(item)
    angles = np.linspace(0, 2*pi, count, endpoint=False)
    return tuple(tuple(float(x) for x in p) for p in centre + np.cos(angles)[:, None]*u + np.sin(angles)[:, None]*v)


def boundary_points(item, dataset=None, plane=None):
    """Exact extrema for each footprint coordinate; curved ROIs cannot clip silently."""
    if not isinstance(item, RoiAnnotation) or item.kind not in ("circle", "ellipse"):
        return control_points(item)
    centre = np.asarray(item.points[0])
    u, v = radii(item)
    transforms = [lambda p: (plane or item.plane).geometry.pixel_coordinates(p)[:2]]
    if dataset is not None and dataset.mpr_geometry is not None:
        transforms.append(dataset.mpr_geometry.voxel_coordinates)
    points = []
    for transform in transforms:
        origin = np.asarray(transform(centre))
        du, dv = np.asarray(transform(centre+u))-origin, np.asarray(transform(centre+v))-origin
        for a, b in zip(du, dv):
            radius = np.hypot(a, b)
            if radius > 1e-12:
                delta = (a*u+b*v)/radius
                points.extend((tuple(centre+delta), tuple(centre-delta)))
    return tuple(points)


def rasterize(item, plane=None):
    """Return a bounding slice and a boolean mask at integer voxel centres.

    Polygon/freehand filling uses the even-odd rule. Rasterization is restricted
    to the ROI bounds and row chunks, avoiding a volume-sized coordinate mesh.
    """
    if getattr(item,'surface',None) is not None:raise ValueError('A CPR surface ROI is not a planar sampling region')
    plane = plane or item.plane
    geometry = plane.geometry
    border = np.asarray([geometry.pixel_coordinates(p)[:2] for p in boundary_points(item, plane=plane)])
    low = np.maximum(0, np.ceil(border.min(axis=0)-1e-8).astype(int))
    high = np.minimum(plane.shape, np.floor(border.max(axis=0)+1e-8).astype(int)+1)
    high = np.maximum(low, high)
    if int(np.prod(high-low)) > 16_777_216:
        raise ValueError("ROI statistics are limited to 16 million plane pixels")
    region = tuple(slice(int(a), int(b)) for a, b in zip(low, high))
    result = np.zeros(tuple(high-low), dtype=bool)
    if item.extra_contours:
        for contour in (item.points, *item.extra_contours):
            subregion, mask = rasterize(replace(item, points=contour, extra_contours=()), plane)
            relative = tuple(slice(s.start-int(a), s.stop-int(a)) for s, a in zip(subregion, low))
            result[relative] |= mask
        return region, result
    column, row = axes(item)
    coords = np.asarray([geometry.pixel_coordinates(p)[:2] for p in item.points])
    if item.kind not in ("circle", "ellipse"):
        from piriview.core.polygon import fill_polygon
        fill_polygon(coords, low, high, result)
        return region, result
    for start in range(int(low[0]), int(high[0]), 128):
        stop = min(start+128, int(high[0]))
        yy, xx = np.mgrid[start:stop, low[1]:high[1]]
        if item.kind in ("circle", "ellipse"):
            u, v = radii(item)
            physical = ((yy-coords[0, 0])[..., None]*np.asarray(plane.row_step)
                        + (xx-coords[0, 1])[..., None]*np.asarray(plane.column_step))
            inside = (physical @ column / np.linalg.norm(u))**2 + (physical @ row / np.linalg.norm(v))**2 <= 1+1e-10
        result[start-low[0]:stop-low[0]] = inside
    return region, result



def perimeter_mm(item):
    """Closed physical contour length; curves use the established outline chords."""
    if getattr(item,'surface',None) is not None:return item.surface.trace(item.points,True)
    contours = (outline(item), *item.extra_contours)
    return float(sum(np.linalg.norm(np.asarray(c)-np.roll(np.asarray(c), -1, axis=0), axis=1).sum() for c in contours))
