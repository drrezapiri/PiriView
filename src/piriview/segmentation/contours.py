"""Magnetic key contours and bounded signed-distance interpolation on native masks.

The donor's physical signed-distance shape interpolation is retained. Keys are
authoritative vector metadata; applying them uses the ordinary sparse mask history.
"""
from dataclasses import dataclass
import math
import numpy as np
import SimpleITK as sitk
from piriview.core.roi import RoiAssistance
from .edge_guidance import prepare_edges, edge_path
from .refinement import RefinementOptions, refine_plane, source_plane
from piriview.core.polygon import fill_polygon
from .effects import (EffectResult, check_cancel, locked_at, voxel_xyz,
                      plane_index_batches, BATCH_SIZE)

MAX_KEYS = 512
MAX_POINTS = 16384
MAX_ANCHORS = 256
MAX_PLANE_PIXELS = 4_194_304
MAX_INTERPOLATION_VOXELS = 134_217_728


@dataclass(frozen=True)
class KeyContour:
    axis: int  # array axis: z=0, y=1, x=2
    index: int
    points: tuple  # row/column on the remaining native array axes
    anchors: tuple
    edge_attraction: float = 10.
    smoothing_mm: float = .6
    search_margin_mm: float = 12.
    plane: object | None = None  # captured physical grid in the labelmap anchor frame

    def __post_init__(self):
        from .plane_editing import PlaneFootprint
        if isinstance(self.plane,dict):object.__setattr__(self,'plane',PlaneFootprint(**self.plane))
        if self.plane is not None and not isinstance(self.plane,PlaneFootprint):raise ValueError('Invalid physical contour plane')
        if type(self.axis) is not int or self.axis not in ((-1,) if self.plane is not None else (0,1,2)) or type(self.index) is not int or self.index < 0:
            raise ValueError("Invalid key-contour plane")
        for name, maximum in (("points", MAX_POINTS), ("anchors", MAX_ANCHORS)):
            points = getattr(self, name)
            if not isinstance(points, (tuple, list)) or not 3 <= len(points) <= maximum:
                raise ValueError("A closed key contour needs at least three points within the point limit")
            array = np.asarray(points, dtype=float)
            if array.shape != (len(points), 2) or not np.isfinite(array).all():
                raise ValueError("Key contour coordinates must be finite row/column pairs")
            if len(np.unique(array, axis=0)) < 3 or np.linalg.matrix_rank(array-array[0]) < 2:
                raise ValueError("A key contour needs three distinct non-collinear points")
            object.__setattr__(self, name, tuple(tuple(float(x) for x in p) for p in array))
        RoiAssistance(edge_attraction=self.edge_attraction, smoothing_mm=self.smoothing_mm,
                      search_margin_mm=self.search_margin_mm)

    @property
    def options(self):
        return RoiAssistance(edge_attraction=self.edge_attraction, smoothing_mm=self.smoothing_mm,
                             search_margin_mm=self.search_margin_mm)


def validate_keys(keys, shape):
    if len(keys) > MAX_KEYS or len({(k.axis, k.index) for k in keys}) != len(keys):
        raise ValueError("Too many or duplicate key contours")
    for key in keys:
        if key.plane is not None:
            for points in (key.points,key.anchors):
                if np.any(np.array(points)<-.5) or np.any(np.array(points)>np.array(key.plane.shape)-.5):
                    raise ValueError('Physical contour lies outside its captured field')
            continue
        sizes = [n for a, n in enumerate(shape) if a != key.axis]
        if key.index >= shape[key.axis]:
            raise ValueError("Key contour lies outside the original mask")
        for points in (key.points, key.anchors):
            array = np.asarray(points)
            if np.any(array < -.5) or np.any(array > np.asarray(sizes)-.5):
                raise ValueError("Key contour lies outside the original mask")


def plane_shape_spacing(shape, affine, axis):
    axes = [a for a in range(3) if a != axis]
    steps = affine[:3, [2-a for a in axes]]
    spacing = np.linalg.norm(steps, axis=0)
    if abs(np.dot(*steps.T)) > 1e-6 * math.prod(spacing):
        raise ValueError("Magnetic interpolation requires an orthogonal in-plane mask grid")
    size = tuple(shape[a] for a in axes)
    if math.prod(size) > MAX_PLANE_PIXELS:
        raise ValueError("Magnetic contours are limited to 4,194,304 pixels per plane")
    return size, tuple(float(x) for x in spacing)


def key_mask(key, shape):
    coords = np.asarray(key.points)
    low = np.maximum(0, np.ceil(coords.min(axis=0)-1e-8).astype(int))
    high = np.minimum(shape, np.floor(coords.max(axis=0)+1e-8).astype(int)+1)
    result = np.zeros(shape, bool)
    fill_polygon(coords, low, high, result[tuple(slice(a, b) for a, b in zip(low, high))])
    if not result.any():
        raise ValueError("Key contour encloses no original-mask pixel centres")
    return result


def signed_distance(mask, spacing):
    # SignedMaurer uses physical spacing. Opposite binary distance maps give
    # positive inside / negative outside, including single-pixel components.
    padded = np.pad(mask, 1)
    distances = []
    for binary in (padded, ~padded):
        image = sitk.GetImageFromArray(binary.astype(np.uint8))
        image.SetSpacing(spacing[::-1])
        distances.append(np.maximum(0, sitk.GetArrayFromImage(sitk.SignedMaurerDistanceMap(
            image, insideIsPositive=False, squaredDistance=False, useImageSpacing=True))))
    return (distances[1]-distances[0])[1:-1, 1:-1]


@dataclass(frozen=True)
class ContourDraft:
    target: object
    options: RoiAssistance
    anchors: tuple = ()
    paths: tuple = ()
    guide: object = None
    hover: tuple = ()
    editing: bool = False
    starting_revision: int | None = None


@dataclass(frozen=True)
class ContourRequest:
    draft: ContourDraft
    pixels: object
    point: tuple | None
    action: str


@dataclass(frozen=True)
class ContourResult:
    guide: object
    anchors: tuple
    paths: tuple


def compute_contour(request):
    d = request.draft
    guide = d.guide or prepare_edges(request.pixels, d.target.plane, d.options)
    if request.action == "edit":
        anchors = d.anchors
        paths = tuple(edge_path(guide, a, b, d.options.search_margin_mm)
                      for a, b in zip(anchors, (*anchors[1:], anchors[0])))
        return ContourResult(guide, anchors, paths)
    end = d.anchors[0] if request.action == "close" else request.point
    from piriview.core.guidance import pixel
    end = pixel(end, guide.pixels.shape)
    if not d.anchors:
        if not np.isfinite(guide.pixels[end]):
            raise ValueError("Place the anchor on a finite source sample")
        return ContourResult(guide, (end,), ())
    path = edge_path(guide, d.anchors[-1], end, d.options.search_margin_mm)
    if request.action == "hover":
        return ContourResult(guide, d.anchors, (path,))
    if request.action == "close" and len(d.anchors) < 3:
        raise ValueError("Place at least three anchors before closing")
    anchors = d.anchors if request.action == "close" else (*d.anchors, end)
    if len(anchors) > MAX_ANCHORS or end == d.anchors[-1]:
        raise ValueError("Choose a distinct anchor; at most 256 anchors per key")
    return ContourResult(guide, anchors, (*d.paths, path))


@dataclass(frozen=True)
class InterpolationRequest:
    original: object
    label_value: int
    keys: tuple
    axis: int
    operation: str
    locks: tuple
    cancel_event: object
    history_bytes: int
    refinement: RefinementOptions = RefinementOptions()
    image: object = None
    mask_to_image: object = None


@dataclass(frozen=True)
class InterpolationResult(EffectResult):
    review_slices: tuple = ()


def interpolate_planes(keys, shape, spacing, cancel_event):
    keys = sorted(keys, key=lambda k: k.index)
    if not keys:
        raise ValueError("Draw and close a key contour first")
    left_mask = key_mask(keys[0], shape)
    yield keys[0].index, left_mask
    left_distance = None
    for left, right in zip(keys, keys[1:]):
        check_cancel(cancel_event)
        right_mask = key_mask(right, shape)
        if right.index > left.index + 1:
            left_distance = signed_distance(left_mask, spacing) if left_distance is None else left_distance
            right_distance = signed_distance(right_mask, spacing)
            for index in range(left.index+1, right.index):
                check_cancel(cancel_event)
                weight = (index-left.index)/(right.index-left.index)
                yield index, (1-weight)*left_distance + weight*right_distance > 0
            left_distance = right_distance
        else:
            left_distance = None
        yield right.index, right_mask
        left_mask = right_mask


def calculate_interpolation(request):
    from .plane_editing import PlaneOperation,calculate_plane_operation
    if isinstance(request,PlaneOperation):return calculate_plane_operation(request)
    r = request
    check_cancel(r.cancel_event)
    if r.operation not in ("add", "remove", "replace"):
        raise ValueError("Unknown interpolation operation")
    keys = tuple(k for k in r.keys if k.axis == r.axis)
    validate_keys(keys, r.original.values.shape)
    if not keys:
        raise ValueError("Draw a key contour on this native orientation first")
    shape, spacing = plane_shape_spacing(r.original.values.shape, r.original.affine, r.axis)
    first, last = min(k.index for k in keys), max(k.index for k in keys)
    if (last-first+1)*math.prod(shape) > MAX_INTERPOLATION_VOXELS:
        raise ValueError("Interpolation range exceeds 134,217,728 voxels; use closer keys")
    original = r.original.values
    values = original.copy()
    changed, count, review = [], 0, []
    key_indices = {key.index for key in keys}
    for index, mask in interpolate_planes(keys, shape, spacing, r.cancel_event):
        if r.refinement.enabled and index not in key_indices:
            mask, needs_review = refine_plane(mask, source_plane(r, index, shape), spacing,
                                             r.refinement, r.cancel_event)
            if needs_review:
                review.append(index)
        for batch, ids in enumerate(plane_index_batches(original.shape, r.axis, index)):
            check_cancel(r.cancel_event)
            inside = mask.reshape(-1)[batch*BATCH_SIZE:batch*BATCH_SIZE+len(ids)]
            before = original.flat[ids]
            after = before.copy()
            if r.operation in ("add", "replace"):
                after[inside] = r.label_value
            if r.operation == "remove":
                after[inside & (before == r.label_value)] = 0
            elif r.operation == "replace":
                after[~inside & (before == r.label_value)] = 0
            valid = after != before
            if valid.any() and r.locks:
                valid &= ~locked_at(voxel_xyz(ids, original.shape), r.locks)
            chosen = ids[valid]
            count += len(chosen)
            if count*(8+2*values.dtype.itemsize) > r.history_bytes:
                raise ValueError("Interpolation exceeds the 256 MiB undo budget; use a smaller range")
            values.flat[chosen] = after[valid]
            changed.append(chosen)
    check_cancel(r.cancel_event)
    indices = np.concatenate(changed) if changed else np.empty(0, np.int64)
    values.flags.writeable = indices.flags.writeable = False
    return InterpolationResult(values, indices, count, review_slices=tuple(review))
