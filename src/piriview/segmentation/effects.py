"""Pure, cancellable original-grid effects. Workers never mutate live owners."""
from dataclasses import dataclass
import heapq
from itertools import product
import math
import numpy as np
from piriview.core.snapshots import immutable_array

from piriview.segmentation.models import LabelMap


BATCH_SIZE = 65536
MAX_GROW_PLANE_PIXELS = 4 * 1024 * 1024
MAX_GROW_FRONTIER = 250000


class EffectCancelled(ValueError):
    pass


@dataclass(frozen=True)
class LockField:
    values: np.ndarray
    mask_to_field: np.ndarray  # original mask xyz -> locked map xyz
    labels: tuple | None  # None protects non-finite/out-of-coverage scalar samples.


@dataclass(frozen=True)
class EffectRequest:
    original: LabelMap
    label_value: int
    image: np.ndarray  # slice, row, column; read-only source snapshot
    mask_to_image: np.ndarray  # original mask xyz -> original image xyz
    locks: tuple[LockField, ...]
    threshold: tuple[float, float]
    erase: bool
    cancel_event: object
    history_bytes: int
    kind: str = "threshold"
    plane: tuple[int, int] | None = None  # mask array axis and index
    image_range: tuple[int, int, int] | None = None  # image array axis, inclusive first/last
    seed: tuple[int, ...] | None = None  # plane axes (2D), or mask z,y,x (3D)
    connectivity: int = 4
    min_contacts: int = 1
    max_area_cm2: float = 100.
    max_volume_ml: float = 100.
    intensity_fields: tuple = ()
    smart_seed: object | None = None
    preview_indices: frozenset = frozenset()


@dataclass(frozen=True)
class EffectResult:
    values: np.ndarray
    indices: np.ndarray
    selected_count: int
    capped: bool = False
    physical_size: float | None = None
    physical_unit: str = ""
    prepared_changes: object | None = None
    estimated_threshold: tuple | None = None
    effective_threshold: tuple | None = None
    estimated_diameter_mm: float | None = None
    warnings: tuple[str, ...] = ()
    seed_estimates: tuple = ()

    def __post_init__(self):
        # Freeze on the worker so Apply can adopt the exact buffer without a GUI copy.
        object.__setattr__(self, "values", immutable_array(self.values))


def check_cancel(event):
    if event.is_set():
        raise EffectCancelled("Effect cancelled; committed segmentation is unchanged")


def voxel_xyz(indices, shape):
    return np.stack(np.unravel_index(indices, shape), axis=1)[:, ::-1]


def nearest_voxels(xyz, matrix, shape):
    mapped = xyz @ matrix[:3, :3].T + matrix[:3, 3]
    inside = np.isfinite(mapped).all(axis=1) & np.all(
        (mapped >= -.5) & (mapped < np.asarray(shape[::-1]) - .5), axis=1)
    nearest = np.zeros(mapped.shape, dtype=np.int64)
    nearest[inside] = np.floor(mapped[inside] + .5 + 1e-8).astype(np.int64)
    # Numerical tolerance may round the upper boundary out of coverage.
    inside &= np.all((nearest >= 0) & (nearest < np.asarray(shape[::-1])), axis=1)
    return inside, nearest


def locked_at(xyz, fields):
    protected = np.zeros(len(xyz), bool)
    for field in fields:
        inside, nearest = nearest_voxels(xyz, field.mask_to_field, field.values.shape)
        values = field.values[tuple(nearest[inside, ::-1].T)]
        if field.labels is None:
            protected |= ~inside
            protected[inside] |= ~np.isfinite(values)
        else:
            protected[inside] |= np.isin(values, field.labels)
    return protected


def eligible_at(request, indices):
    shape = request.original.values.shape
    low, high = request.threshold
    xyz = None
    if request.intensity_fields:
        from .intensity import eligible_fields
        xyz = voxel_xyz(indices, shape)
        allowed = eligible_fields(request.intensity_fields, xyz)
        if request.image_range is not None:
            inside,nearest=nearest_voxels(xyz,request.mask_to_image,request.image.shape)
            axis,first,last=request.image_range
            allowed &= inside & (nearest[:,2-axis]>=first) & (nearest[:,2-axis]<=last)
    elif request.image.shape == shape and np.array_equal(request.mask_to_image, np.eye(4)):
        # The common original-image mask needs no coordinate transform. flat[]
        # indexes strided sources too, without copying a whole volume per batch.
        values = request.image.flat[indices]
        allowed = np.isfinite(values) & (values >= low) & (values <= high)
        if request.image_range is not None:
            axis, first, last = request.image_range
            coordinate = indices // math.prod(shape[axis+1:]) % shape[axis]
            allowed &= (coordinate >= first) & (coordinate <= last)
    else:
        xyz = voxel_xyz(indices, shape)
        inside, nearest = nearest_voxels(xyz, request.mask_to_image, request.image.shape)
        if request.image_range is not None:
            axis, first, last = request.image_range
            inside &= (nearest[:, 2-axis] >= first) & (nearest[:, 2-axis] <= last)
        allowed = np.zeros(len(indices), bool)
        values = request.image[tuple(nearest[inside, ::-1].T)]
        allowed[inside] = np.isfinite(values) & (values >= low) & (values <= high)
    for field in request.locks:
        if field.values.shape == shape and np.array_equal(field.mask_to_field, np.eye(4)):
            values = field.values.flat[indices]
            allowed &= np.isfinite(values) if field.labels is None else ~np.isin(values, field.labels)
        else:
            if xyz is None:
                xyz = voxel_xyz(indices, shape)
            allowed &= ~locked_at(xyz, (field,))
    if request.erase:
        allowed &= request.original.values.reshape(-1)[indices] == request.label_value
    return allowed


def plane_index_batches(shape, axis, index, batch_size=BATCH_SIZE):
    axes = tuple(a for a in range(3) if a != axis)
    plane_shape = tuple(shape[a] for a in axes)
    count = math.prod(plane_shape)
    for start in range(0, count, batch_size):
        a, b = np.unravel_index(np.arange(start, min(start+batch_size, count)), plane_shape)
        coordinates = [None, None, None]
        coordinates[axis] = np.full(len(a), index)
        coordinates[axes[0]], coordinates[axes[1]] = a, b
        yield np.ravel_multi_index(tuple(coordinates), shape)


def growth_measure(request):
    """Native voxel measure in user-facing cm² or mL, including affine shear."""
    affine = request.original.affine
    if request.kind == "seeded3d":
        return abs(float(np.linalg.det(affine[:3, :3]))) / 1000, "mL"
    axes = [a for a in range(3) if a != request.plane[0]]
    return float(np.linalg.norm(np.cross(affine[:3, 2-axes[0]], affine[:3, 2-axes[1]]))) / 100, "cm²"


def growth_box(request):
    """Conservative mask-grid bounds of the original source coverage/range."""
    shape = request.original.values.shape
    if request.intensity_fields and request.image_range is None:
        return (0,0,0),shape
    low = np.full(3, -.5)
    high = np.asarray(request.image.shape[::-1], float) - .5
    if request.image_range is not None:
        axis, first, last = request.image_range
        low[2-axis], high[2-axis] = first-.5, last+.5
    corners = np.asarray(list(product(*zip(low, high))))
    matrix = np.linalg.inv(request.mask_to_image)
    mapped = corners @ matrix[:3, :3].T + matrix[:3, 3]
    starts = np.maximum(0, np.ceil(mapped.min(axis=0)-1e-7).astype(int)[::-1])
    stops = np.minimum(shape, (np.floor(mapped.max(axis=0)+1e-7).astype(int)+1)[::-1])
    if np.any(stops <= starts):
        raise ValueError("The growth range does not intersect the mask")
    return tuple(int(x) for x in starts), tuple(int(x) for x in stops-starts)


def _grow_sparse_3d(request):
    """Seed-driven 3D growth without arrays proportional to the source extent."""
    shape = request.original.values.shape
    origin, grow_shape = growth_box(request)
    if request.connectivity not in (6, 26) or not 1 <= request.min_contacts <= request.connectivity:
        raise ValueError("Choose connectivity (6, 26) and a valid minimum contact count")
    if (request.seed is None or len(request.seed) != 3 or
            any(type(p) is not int or not start <= p < start+n
                for p, start, n in zip(request.seed, origin, grow_shape))):
        raise ValueError("Click a seed inside the original mask and growth range")
    measure, _ = growth_measure(request)
    cap = request.max_volume_ml
    if not np.isfinite(cap) or cap <= 0 or not np.isfinite(measure) or measure <= 0:
        raise ValueError("Maximum growth volume must be finite and positive")
    count = math.prod(grow_shape)
    maximum = int(min(count, cap / measure + 1e-10))
    if maximum < 1:
        raise ValueError("Maximum volume is smaller than one original mask voxel")
    history_count = request.history_bytes // (8 + 2*request.original.values.dtype.itemsize)
    selected_chunks = []
    selected = np.empty(min(BATCH_SIZE, maximum, history_count+1), np.int64)
    chunk_size = 0
    neighbors = tuple(d for d in product((-1, 0, 1), repeat=3)
                      if any(d) and (request.connectivity == 26 or sum(abs(x) for x in d) == 1))
    native_strides = (shape[1]*shape[2], shape[2], 1)
    starts = origin
    stops = tuple(start+n for start, n in zip(origin, grow_shape))

    from .growth_tiles import CROSS_TILE, GrowthTiles, PITCH, tile_offset

    seed_id = sum(v * stride for v, stride in zip(request.seed, native_strides))
    if not eligible_at(request, np.asarray((seed_id,), dtype=np.int64))[0]:
        raise ValueError("Seed must satisfy the source range and be outside locked regions; Remove also requires the selected label")
    tiles = GrowthTiles(request, starts, stops)
    tiles.at(*request.seed)[tile_offset(*request.seed)] = 0
    offsets = tuple((dz, dy, dx, dz*native_strides[0] + dy*native_strides[1] + dx,
                     (dz*PITCH + dy)*PITCH + dx) for dz,dy,dx in neighbors)

    affine_basis = request.original.affine[:3, [2, 1, 0]]
    metric = affine_basis.T @ affine_basis
    g00, g11, g22 = (float(metric[i, i]) for i in range(3))
    g01, g02, g12 = (2*float(metric[i, j]) for i, j in ((0, 1), (0, 2), (1, 2)))
    old = request.original.values.reshape(-1)
    result_value = 0 if request.erase else request.label_value
    frontier = [(0., seed_id)]
    size, traversed = 0, 0
    sz, sy, sx = request.seed
    while frontier and size < maximum:
        if traversed % 1024 == 0:
            check_cancel(request.cancel_event)
        _, current_id = heapq.heappop(frontier)
        traversed += 1
        if old[current_id] != result_value and current_id not in request.preview_indices:
            if size >= history_count:
                raise ValueError("This edit exceeds the 256 MiB undo budget; use a smaller growth limit")
            if chunk_size == len(selected):
                selected_chunks.append(selected)
                selected = np.empty(min(BATCH_SIZE, maximum-size, history_count+1-size), np.int64)
                chunk_size = 0
            selected[chunk_size] = current_id
            chunk_size += 1
            size += 1
        z, remainder = divmod(current_id, native_strides[0])
        y, x = divmod(remainder, native_strides[1])
        tile = tiles.at(z, y, x)
        offset = tile_offset(z, y, x)
        for step_z, step_y, step_x, native_step, tile_step in offsets:
            target = tile
            index = offset + tile_step
            state = tile[index]
            if not state:
                continue
            nz, ny, nx = z + step_z, y + step_y, x + step_x
            if state == CROSS_TILE:
                if not (starts[0] <= nz < stops[0] and starts[1] <= ny < stops[1]
                        and starts[2] <= nx < stops[2]):
                    continue
                target = tiles.at(nz, ny, nx)
                index = tile_offset(nz, ny, nx)
                if not target[index]:
                    continue
            target[index] = 0
            dz, dy, dx = nz-sz, ny-sy, nx-sx
            distance = (dz*dz*g00 + dy*dy*g11 + dx*dx*g22 +
                        dz*dy*g01 + dz*dx*g02 + dy*dx*g12)
            heapq.heappush(frontier, (distance, current_id + native_step))
        if len(frontier) > MAX_GROW_FRONTIER:
            raise ValueError("Growth working-memory limit reached; reduce maximum area or volume")
    selected_chunks.append(selected[:chunk_size])
    changed = (selected_chunks[0] if len(selected_chunks) == 1 else
               np.concatenate(selected_chunks))
    return changed, size == maximum and bool(frontier)


def _grow(request):
    shape = request.original.values.shape
    if request.kind == "seeded3d":
        return _grow_sparse_3d(request)
    axis, index = request.plane
    axes = tuple(a for a in range(3) if a != axis)
    grow_shape = tuple(shape[a] for a in axes)
    origin = (0, 0)
    connectivity = (4, 8)
    unit, cap = "area", request.max_area_cm2
    count = math.prod(grow_shape)
    if count > MAX_GROW_PLANE_PIXELS:
        raise ValueError("This growth extent exceeds the working-memory limit; use a smaller source slice range or 2D growth")
    if request.connectivity not in connectivity or not 1 <= request.min_contacts <= request.connectivity:
        raise ValueError(f"Choose connectivity {connectivity} and a valid minimum contact count")
    if (request.seed is None or len(request.seed) != len(axes) or
            any(type(p) is not int or not start <= p < start+n
                for p, start, n in zip(request.seed, origin, grow_shape))):
        raise ValueError("Click a seed inside the original mask and growth range")
    seed = tuple(p-start for p, start in zip(request.seed, origin))
    measure, _ = growth_measure(request)
    if not np.isfinite(cap) or cap <= 0 or not np.isfinite(measure) or measure <= 0:
        raise ValueError(f"Maximum growth {unit} must be finite and positive")
    maximum = int(min(count, cap / measure + 1e-10))
    if maximum < 1:
        raise ValueError(f"Maximum {unit} is smaller than one original mask voxel")
    # Bound allocation by history as well as the physical cap; fail atomically if
    # the actual edit exceeds history, rather than allocating the requested cap.
    history_count = request.history_bytes // (8 + 2*request.original.values.dtype.itemsize)
    allocation = min(maximum, history_count+1)
    def original_ids(local):
        coords = list(np.unravel_index(local, grow_shape))
        coords.insert(axis, np.full(len(local), index))
        return np.ravel_multi_index(tuple(coords), shape)
    eligible = np.zeros(grow_shape, bool)
    for start in range(0, count, BATCH_SIZE):
        check_cancel(request.cancel_event)
        local = np.arange(start, min(start+BATCH_SIZE, count))
        eligible.reshape(-1)[local] = eligible_at(request, original_ids(local))
    if not eligible[seed]:
        raise ValueError("Seed must satisfy the source range and be outside locked regions; Remove also requires the selected label")
    neighbors = tuple(d for d in product((-1, 0, 1), repeat=len(axes))
                      if any(d) and (request.connectivity == connectivity[1] or sum(abs(x) for x in d) == 1))
    if request.min_contacts > 1:
        support = np.zeros(grow_shape, np.uint8)
        for delta in neighbors:
            check_cancel(request.cancel_event)
            target = tuple(slice(max(0, -d), min(n, n-d)) for d, n in zip(delta, grow_shape))
            source = tuple(slice(max(0, d), min(n, n+d)) for d, n in zip(delta, grow_shape))
            support[target] += eligible[source]
        eligible &= support >= request.min_contacts
        eligible[seed] = True  # valid-seed support exception; never bypass range/locks
        del support
    # A zero border lets neighbor offsets test one flat byte, avoiding millions
    # of coordinate tuples and Python bounds-check generators. Mark on enqueue;
    # the fixed support field above is never derived from this mutable frontier.
    pending = np.pad(eligible[None], ((0, 0), (1, 1), (1, 1)))
    available = memoryview(pending).cast("B")
    width = pending.shape[2]
    stride = pending.shape[1] * width
    sz, sy, sx = 0, *seed
    seed_flat = (sy+1)*width + sx+1
    available[seed_flat] = 0
    frontier = [(0., seed_flat)]
    selected = np.empty(allocation, np.int64)
    size, traversed = 0, 0
    basis = request.original.affine[:3, [2-a for a in axes]]
    basis = np.column_stack((np.zeros(3), basis))
    # The metric includes anisotropy, rotation/reflection and shear. Computing
    # its scalar quadratic form avoids a tiny NumPy allocation per queued voxel.
    metric = basis.T @ basis
    g00, g11, g22 = (float(metric[i, i]) for i in range(3))
    g01, g02, g12 = (2*float(metric[i, j]) for i, j in ((0, 1), (0, 2), (1, 2)))
    deltas = tuple((0, *delta) for delta in neighbors)
    offsets = tuple((dz*stride+dy*width+dx, dz, dy, dx) for dz, dy, dx in deltas)
    native_strides = (shape[1]*shape[2], shape[2], 1)
    base = index*native_strides[axis]
    steps = (0, *(native_strides[a] for a in axes))
    oz, oy, ox = steps
    old = request.original.values.reshape(-1)
    result_value = 0 if request.erase else request.label_value
    while frontier and size < maximum:
        if traversed % 1024 == 0:
            check_cancel(request.cancel_event)
        _, flat = heapq.heappop(frontier)
        traversed += 1
        z, remainder = divmod(flat, stride)
        y, x = divmod(remainder, width)
        z, y, x = z, y-1, x-1
        original_index = base + z*oz + y*oy + x*ox
        if old[original_index] != result_value:
            if size >= history_count:
                raise ValueError("This edit exceeds the 256 MiB undo budget; use a smaller growth limit")
            selected[size] = original_index
            size += 1
        # Existing eligible selected voxels are traversable at zero budget cost.
        z, y, x = z-sz, y-sy, x-sx
        for offset, dz, dy, dx in offsets:
            neighbor = flat + offset
            if not available[neighbor]:
                continue
            available[neighbor] = 0
            nz, ny, nx = z+dz, y+dy, x+dx
            distance = (nz*nz*g00 + ny*ny*g11 + nx*nx*g22 +
                        nz*ny*g01 + nz*nx*g02 + ny*nx*g12)
            heapq.heappush(frontier, (distance, neighbor))
        if len(frontier) > MAX_GROW_FRONTIER:
            raise ValueError("Growth working-memory limit reached; reduce maximum area or volume")
    return selected[:size], size == maximum and bool(frontier)


def calculate_effect(request):
    """Return a read-only candidate and sparse delta; all live state stays on the GUI thread."""
    from .plane_editing import PlaneOperation,calculate_plane_operation
    if isinstance(request,PlaneOperation):return calculate_plane_operation(request)
    if request.smart_seed is not None:
        from .smart_seed import calculate_smart_seed
        return calculate_smart_seed(request)
    check_cancel(request.cancel_event)
    old = request.original.values.reshape(-1)
    result_value = 0 if request.erase else request.label_value
    chunks, changed, selected_count, capped = [], 0, 0, False
    if request.kind in ("seeded", "seeded3d"):
        grown_ids, capped = _grow(request)
        # Keep the generator's source distinct from the loop's per-batch ids.
        batches = (grown_ids[start:start+BATCH_SIZE] for start in range(0, len(grown_ids), BATCH_SIZE))
    elif request.kind == "threshold":
        batches = (plane_index_batches(request.original.values.shape, *request.plane)
                   if request.plane is not None else
                   (np.arange(start, min(start+BATCH_SIZE, old.size)) for start in range(0, old.size, BATCH_SIZE)))
    else:
        raise ValueError("Unknown segment effect")
    for ids in batches:
        check_cancel(request.cancel_event)
        if request.kind == "threshold":
            ids = ids[eligible_at(request, ids)]
        selected_count += len(ids)
        ids = ids[old[ids] != result_value]
        changed += len(ids)
        if changed * (8 + 2*old.dtype.itemsize) > request.history_bytes:
            raise ValueError("This edit exceeds the 256 MiB undo budget; use a smaller slice range or area")
        if len(ids):
            chunks.append(ids)
    check_cancel(request.cancel_event)
    indices = np.concatenate(chunks) if chunks else np.empty(0, np.int64)
    indices.sort()
    values = request.original.values.copy() if changed else request.original.values
    if changed:
        values.reshape(-1)[indices] = result_value
    check_cancel(request.cancel_event)
    indices.flags.writeable = False
    values.flags.writeable = False
    measure, unit = growth_measure(request) if request.kind in ("seeded", "seeded3d") else (None, "")
    return EffectResult(values, indices, selected_count, capped,
                        changed * measure if measure is not None else None, unit)


def native_plane_batches(item, plane, batch_size=65536):
    """Yield flat original-voxel indices on one native plane without a volume grid."""
    from piriview.segmentation.editing import native_slice
    xyz_axis, index = native_slice(item, plane)
    yield from plane_index_batches(item.values.shape, 2-xyz_axis, index, batch_size)
