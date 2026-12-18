"""Cancellable, physical binary morphology on the original selected-label grid.

Donor v360 semantics: centre distances, Gaussian sigma in mm / threshold 0.5,
face-connected holes and fixed sequential orthogonal hole filling.
"""
from dataclasses import dataclass
import math
import numpy as np
import SimpleITK as sitk
from .components import connected_components, execute_filter
from .effects import EffectResult, LockField, BATCH_SIZE, check_cancel, locked_at, voxel_xyz
from .models import LabelMap

OPERATIONS = {"erode": "Erode", "dilate": "Dilate", "fill_holes": "Fill holes",
              "smooth": "Gaussian smooth", "open": "Opening", "close": "Closing",
              "keep_largest": "Keep largest island", "remove_small": "Remove small islands"}


@dataclass(frozen=True)
class PostprocessRequest:
    original: LabelMap
    label_value: int
    operation: str
    scope: str
    plane: tuple[int, int]  # native mask array axis/index; index used only for slice
    radius_mm: float
    size_limit: float  # mm² in 2D, mm³ in 3D; fill 0 means unlimited
    locks: tuple[LockField, ...]
    cancel_event: object
    history_bytes: int


def validate_request(r):
    if r.operation not in OPERATIONS or r.scope not in ("slice", "slices", "volume", "all_planes"):
        raise ValueError("Choose a supported post-processing tool and extent")
    if r.scope == "all_planes" and r.operation != "fill_holes":
        raise ValueError("All three planes is available only for Fill holes")
    if (len(r.plane) != 2 or any(type(n) is not int for n in r.plane) or
            r.plane[0] not in (0, 1, 2) or not 0 <= r.plane[1] < r.original.values.shape[r.plane[0]]):
        raise ValueError("Choose a native mask slice")
    if not np.isfinite((r.radius_mm, r.size_limit)).all() or not 0 < r.radius_mm <= 100 or r.size_limit < 0:
        raise ValueError("Use a radius / sigma above 0 and at most 100 mm, and a nonnegative size limit")
    if r.operation == "remove_small" and r.size_limit <= 0:
        raise ValueError("Enter a positive minimum island size")
    steps = r.original.affine[:3, :3][:, ::-1]
    spacing = np.linalg.norm(steps, axis=0)
    if not np.isfinite(spacing).all() or np.any(spacing <= 0):
        raise ValueError("Post-processing requires valid physical mask geometry")
    axes = list(range(3)) if r.scope in ("volume", "all_planes") else [a for a in range(3) if a != r.plane[0]]
    unit = steps[:, axes] / spacing[axes]
    if not np.allclose(unit.T @ unit, np.eye(len(axes)), atol=1e-6, rtol=0):
        raise ValueError("This extent requires an orthogonal native mask grid; sheared sampling is unsupported")
    return spacing


def _distance(mask, spacing, event):
    image = sitk.GetImageFromArray(mask.astype(np.uint8))
    image.SetSpacing(tuple(float(x) for x in spacing[::-1]))
    process = sitk.SignedMaurerDistanceMapImageFilter()
    process.SetUseImageSpacing(True)
    process.SetSquaredDistance(False)
    process.SetInsideIsPositive(False)
    return sitk.GetArrayFromImage(execute_filter(process, image, event))


def _gaussian(mask, spacing, sigma, event):
    """Separable sampled Gaussian, matching donor constant-zero / truncate=3."""
    values = mask.astype(np.float32)
    for axis, step in enumerate(spacing):
        sd = sigma / step
        reach = int(3 * sd + .5)
        if reach > 1000:
            raise ValueError("Smoothing kernel is too large; reduce sigma")
        offsets = np.arange(-reach, reach + 1)
        kernel = np.exp(-.5 * (offsets / sd)**2)
        kernel /= kernel.sum()
        output = np.zeros_like(values)
        for offset, weight in zip(offsets, kernel):
            check_cancel(event)
            if abs(offset) >= values.shape[axis]:
                continue
            src, dst = [slice(None)]*values.ndim, [slice(None)]*values.ndim
            if offset > 0:
                src[axis], dst[axis] = slice(None, -offset), slice(offset, None)
            elif offset < 0:
                src[axis], dst[axis] = slice(-offset, None), slice(None, offset)
            output[tuple(dst)] += values[tuple(src)] * float(weight)
        values = output
    return values >= .5


def _components(mask, spacing, operation, limit, event):
    foreground = ~mask if operation == "fill_holes" else mask
    image = connected_components(foreground, event)
    labels = sitk.GetArrayFromImage(image)
    counts = np.bincount(labels.ravel())
    selected = np.zeros(len(counts), bool)
    if operation == "fill_holes":
        selected[:] = (counts * math.prod(spacing) <= limit + 1e-8) if limit else True
        for axis in range(mask.ndim):
            for edge in (0, -1):
                selected[np.unique(np.take(labels, edge, axis=axis))] = False
        selected[0] = False
        return mask | selected[labels]
    if len(counts) > 1:
        if operation == "keep_largest":
            selected[1 + np.argmax(counts[1:])] = True
        elif operation == "keep_largest_n":
            selected[1 + np.argsort(-counts[1:], kind="stable")[:int(limit)]] = True
        else:
            selected[1:] = counts[1:] * math.prod(spacing) + 1e-8 >= limit
    return selected[labels]


def _process_binary_reference(mask, spacing, operation, radius, limit, event, *, distance=None):
    """Crop foreground for speed, explicitly pad outside the image with background."""
    check_cancel(event)
    distance = _distance if distance is None else distance
    if operation == "keep_largest_n" and (not math.isfinite(limit) or limit < 1 or int(limit) != limit):
        raise ValueError("Number of components to retain must be a positive integer")
    if not mask.any():
        return mask.copy()
    radius_effect = operation in ("erode", "dilate", "open", "close", "smooth")
    margin = (3 * radius if operation == "smooth" else 2 * radius) if radius_effect else 0
    bounds, pads = [], []
    for axis, step in enumerate(spacing):
        occupied = np.flatnonzero(np.any(mask, axis=tuple(a for a in range(mask.ndim) if a != axis)))
        reach = math.ceil(margin / step) + 1
        bounds.append(slice(max(0, int(occupied[0])-reach), min(mask.shape[axis], int(occupied[-1])+reach+1)))
        pads.append(reach if radius_effect else 1)
    bounds = tuple(bounds)
    work = np.pad(mask[bounds], tuple((p, p) for p in pads))
    if operation in ("fill_holes", "keep_largest", "keep_largest_n", "remove_small"):
        work = _components(work, spacing, operation, limit, event)
    elif operation == "smooth":
        work = _gaussian(work, spacing, radius, event)
    else:
        sequence = {"erode": ("erode",), "dilate": ("dilate",),
                    "open": ("erode", "dilate"), "close": ("dilate", "erode")}[operation]
        for action in sequence:
            check_cancel(event)
            if not work.any():
                break
            if action == "dilate":
                work = work | (distance(work, spacing, event) <= radius + 1e-6)
            else:
                work = work & (distance(~work, spacing, event) > radius + 1e-6)
    result = np.zeros_like(mask)
    result[bounds] = work[tuple(slice(p, -p) for p in pads)]
    check_cancel(event)
    return result


def process_binary(mask, spacing, operation, radius, limit, event, *, tile_shape=None):
    """Shared exact processing with resource-aware bounded temporary storage.

    ``tile_shape`` is an internal test/benchmark hook, never a clinical control.
    Small morphology inputs use the unchanged reference kernel as one tile.
    """
    from .bounded_postprocessing import morphology, components, COMPONENT_OPERATIONS
    mask = np.asarray(mask, dtype=bool)
    check_cancel(event)
    if (mask.ndim not in (2, 3) or len(spacing) != mask.ndim or
            not all(n > 0 for n in mask.shape) or
            not np.isfinite(spacing).all() or min(spacing) <= 0):
        raise ValueError("Post-processing requires a nonempty 2D/3D mask and positive spacing")
    if operation not in OPERATIONS and operation != "keep_largest_n":
        raise ValueError("Unsupported post-processing operation")
    if operation == "keep_largest_n" and (not math.isfinite(limit) or limit < 1 or int(limit) != limit):
        raise ValueError("Number of components to retain must be a positive integer")
    if not mask.any():
        from .processing_memory import require_memory
        require_memory(mask.size, "Post-processing output")
        return mask.copy()
    if operation in COMPONENT_OPERATIONS:
        return components(mask, spacing, operation, limit, event,
                          None if tile_shape is None else tile_shape[0])
    return morphology(mask, spacing, operation, radius, limit, event,
                      _process_binary_reference, tile_shape)


def calculate_postprocess(r):
    from .plane_editing import PlaneOperation,calculate_plane_operation
    if isinstance(r,PlaneOperation):return calculate_plane_operation(r)
    spacing = validate_request(r)
    check_cancel(r.cancel_event)
    from .processing_memory import Scratch
    from .result_preparation import result_from_changes
    with Scratch() as scratch:
        changes = _calculate_native(r, spacing, scratch)
    # All RAM selections and mappings are now gone. Re-query available RAM for
    # the actual next allocation; source and sparse history are already resident.
    return result_from_changes(changes, r.cancel_event)


def _calculate_native(r, spacing, scratch):
    from .processing_memory import report
    from .result_preparation import changes_from_selection
    original = r.original.values
    selected = scratch.array(original.shape, bool)
    allowed = scratch.array(original.shape, bool)
    for start in range(0, original.size, BATCH_SIZE):
        check_cancel(r.cancel_event)
        stop = min(start+BATCH_SIZE, original.size)
        old = original.reshape(-1)[start:stop]
        selected.reshape(-1)[start:stop] = old == r.label_value
        allowed.reshape(-1)[start:stop] = (old == 0) | (old == r.label_value)
    for start in range(0, original.size, BATCH_SIZE) if r.locks else ():
        check_cancel(r.cancel_event)
        ids = np.arange(start, min(start+BATCH_SIZE, original.size), dtype=np.int64)
        allowed.reshape(-1)[ids] &= ~locked_at(voxel_xyz(ids, original.shape), r.locks)

    def apply(selector, steps):
        before = selected[selector]
        after = process_binary(before, steps, r.operation, r.radius_mm, r.size_limit, r.cancel_event)
        writable = allowed[selector]
        np.copyto(before, after, where=writable)

    if r.scope == "volume":
        apply((slice(None),)*3, spacing)
    else:
        axes = (0, 1, 2) if r.scope == "all_planes" else (r.plane[0],)
        for axis in axes:
            indices = (r.plane[1],) if r.scope == "slice" else range(original.shape[axis])
            for index in indices:
                check_cancel(r.cancel_event)
                report(int(85*index/original.shape[axis]), f"Processing plane {index+1} / {original.shape[axis]}")
                selector = [slice(None)]*3
                selector[axis] = index
                apply(tuple(selector), tuple(spacing[a] for a in range(3) if a != axis))
    scratch.release(allowed)
    del allowed
    return changes_from_selection(original, selected, r.label_value, r.cancel_event, r.history_bytes)
