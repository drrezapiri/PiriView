"""Bounded seed statistics and image-fitted soft compactness on the native mask grid."""
from dataclasses import dataclass, replace
import math
import numpy as np
from scipy import ndimage

from .effects import (BATCH_SIZE, LockField, check_cancel, nearest_voxels,
                      _grow_sparse_3d, growth_measure)

MAX_LOCAL_VOXELS = 1_000_000


@dataclass(frozen=True)
class SmartSeedOptions:
    auto_threshold: bool = False
    compact: bool = False
    strength: float = 1.
    diameter_mm: float = 0.  # legacy API only; no size override in the UI
    sampling_diameter_mm: float | None = None
    seeds: tuple = ()


def calculate_smart_seed(request, *, analysis_only=False, indices_only=False, shared_shape=None):
    from .result_preparation import changes_from_indices, result_from_changes
    from .processing_memory import require_memory
    options = request.smart_seed
    if options.seeds:
        from .seed_preview import calculate_seed_preview
        return calculate_seed_preview(request)
    if request.kind != "seeded3d" or request.intensity_fields:
        raise ValueError("Smart seed requires an original scalar image; select the original CT instead of Fusion")
    if (request.seed is None or len(request.seed) != 3 or
            any(type(v) is not int or not 0 <= v < n for v, n in zip(request.seed, request.original.values.shape))):
        raise ValueError("Click a seed inside the original image")
    if not np.isfinite([options.strength, options.diameter_mm]).all() or not 0 <= options.strength <= 2 or not 0 <= options.diameter_mm <= 200:
        raise ValueError("Choose shape strength 0–2 and diameter 0–200 mm")
    check_cancel(request.cancel_event)
    basis = request.original.affine[:3, [2, 1, 0]]
    inverse = np.linalg.inv(basis)
    spacing = np.linalg.norm(basis, axis=0)
    seed = np.asarray(request.seed)
    radius = max(20., float(spacing.max()) * 3) if options.diameter_mm == 0 else max(6., options.diameter_mm * .8)
    warnings = []
    shape = np.asarray(request.original.values.shape)
    while True:
        reach = np.ceil(np.linalg.norm(inverse, axis=1) * radius).astype(int)
        start, stop = np.maximum(0, seed-reach), np.minimum(shape, seed+reach+1)
        local_shape = tuple(stop-start)
        count = math.prod(local_shape)
        if count <= MAX_LOCAL_VOXELS:
            break
        radius *= .85
        if radius < spacing.max():
            raise ValueError("Image geometry exceeds the local Smart seed memory bound")
    require_memory(count * 100, "Local Smart seed analysis")
    image = np.empty(count, np.float32)
    distance = np.empty(count, np.float32)
    for offset in range(0, count, BATCH_SIZE):
        check_cancel(request.cancel_event)
        local = np.stack(np.unravel_index(np.arange(offset, min(offset+BATCH_SIZE, count)), local_shape), axis=1)
        native = local + start
        valid, xyz = nearest_voxels(native[:, ::-1], request.mask_to_image, request.image.shape)
        block = np.full(len(local), np.nan, np.float32)
        block[valid] = request.image[tuple(xyz[valid, ::-1].T)]
        image[offset:offset+len(local)] = block
        distance[offset:offset+len(local)] = np.linalg.norm((native-seed) @ basis.T, axis=1)
    seed_local = tuple(seed-start)
    image = image.reshape(local_shape)
    if not np.isfinite(image[seed_local]):
        raise ValueError("The seed has no finite original source value")
    if options.sampling_diameter_mm is not None:
        from .seed_preview import sample_seed
        estimated, sample_warnings = sample_seed(request, options.sampling_diameter_mm)
        warnings.extend(sample_warnings)
        center = sum(estimated)/2
        sigma = (estimated[1]-estimated[0])/6
    else:
        sample = image.reshape(-1)[(distance <= max(2., spacing.min()*1.5)) & np.isfinite(image.reshape(-1))]
        if len(sample) < 5:
            raise ValueError("Too few finite samples near this seed; use Manual thresholds or choose a better supported seed")
        center = float(np.median(sample))
        sigma = max(float(1.4826*np.median(np.abs(sample-center))), float(np.percentile(sample, 90)-np.percentile(sample, 10))/2.563, 1.)
        estimated = (center-3*sigma, center+3*sigma)
    effective = estimated if options.auto_threshold else request.threshold
    if not effective[0] <= float(image[seed_local]) <= effective[1]:
        raise ValueError("Seed is outside the proposed source range; adjust the thresholds or choose another seed")
    finite = np.isfinite(image)
    smooth = ndimage.gaussian_filter(np.where(finite, image, center), .8/spacing, mode="nearest")
    check_cancel(request.cancel_event)
    # Deterministic directions sample real transitions. Missing edges (for example
    # an attached vessel) do not become artificial boundary measurements.
    k = np.arange(96)
    z = 1-2*(k+.5)/len(k)
    angle = k * (math.pi*(3-math.sqrt(5)))
    directions = np.column_stack((np.sqrt(1-z*z)*np.cos(angle), np.sqrt(1-z*z)*np.sin(angle), z))
    steps = np.arange(.5, radius, .5)
    coordinates = (np.asarray(seed_local)[None, None, :] +
                   (directions @ inverse.T)[:, None, :] * steps[None, :, None])
    profiles = ndimage.map_coordinates(smooth, coordinates.reshape(-1, 3).T, order=1,
                                      mode="constant", cval=np.nan).reshape(len(k), -1)
    outside = np.abs(profiles-center) > 2.5*sigma
    crossed = outside[:, :-1] & outside[:, 1:] & (steps[:-1] >= max(1.5, spacing.min()))
    found = crossed.any(axis=1)
    lengths = steps[np.argmax(crossed, axis=1)]
    reliable = found & (lengths > max(1., spacing.min()))
    if reliable.sum() < 48:
        warnings.append("Weak or incomplete boundaries; review the preview carefully")
    if reliable.sum() < 12 and options.compact and not options.diameter_mm and shared_shape is None:
        warnings.append("Compact size unresolved. Bounded intensity-only preview shown; add a supported seed or adjust the HU range")
        options = replace(options, compact=False)
    if reliable.sum() < 12:
        reliable[:] = False
    if reliable.any():
        # Robust ellipsoid fit in physical coordinates. Huber residual weights
        # limit far boundary observations from connected neighbouring tissues.
        u = directions[reliable]
        design = np.column_stack((u*u, 2*u[:, 0]*u[:, 1], 2*u[:, 0]*u[:, 2], 2*u[:, 1]*u[:, 2]))
        rhs = 1/lengths[reliable]**2
        weights = np.ones(len(rhs))
        for _ in range(4):
            fit = np.linalg.lstsq(design*weights[:, None], rhs*weights, rcond=None)[0]
            residual = np.abs(design@fit-rhs)
            weights = np.minimum(1., max(float(np.median(residual))*2, 1e-8)/np.maximum(residual, 1e-8))
        metric = np.diag(fit[:3])
        metric[0, 1] = metric[1, 0] = fit[3]
        metric[0, 2] = metric[2, 0] = fit[4]
        metric[1, 2] = metric[2, 1] = fit[5]
        eigenvalues, axes = np.linalg.eigh(metric)
        median_radius = float(np.median(lengths[reliable]))
        radii = 1/np.sqrt(np.clip(eigenvalues, 1/min(radius, median_radius*3)**2, 1/max(1., median_radius/3)**2))
    else:
        axes, radii = np.eye(3), np.full(3, options.diameter_mm/2 or radius)
        warnings.append("Size unresolved from local boundaries")
    estimated_diameter = float(2*np.prod(radii)**(1/3)) if reliable.any() else None
    if options.diameter_mm:
        radii *= options.diameter_mm / float(2*np.prod(radii)**(1/3))
    boundary = (seed @ basis.T + directions[reliable]*lengths[reliable, None])
    if analysis_only:
        return boundary, seed @ basis.T, (axes/radii**2) @ axes.T, estimated_diameter, tuple(warnings)
    shape_center = seed @ basis.T
    if shared_shape is not None:
        shape_center, shape_metric = shared_shape
        options = replace(options, compact=True)
    else:
        shape_metric = (axes/radii**2) @ axes.T
    allowed = finite.copy()
    if options.compact:
        # Image similarity and local edge cost remain active inside the softly
        # fitted shape. This is an eligibility cost, not a rasterized ellipsoid.
        derivatives = [np.gradient(smooth, axis=axis) if local_shape[axis] > 1 else None
                       for axis in range(3)]
        gradient2 = np.zeros(local_shape, np.float32)
        gradient_metric = inverse @ inverse.T
        for i, derivative in enumerate(derivatives):
            if derivative is None:
                continue
            gradient2 += derivative**2 * gradient_metric[i, i]
            for j in range(i):
                if derivatives[j] is not None:
                    gradient2 += 2*derivative*derivatives[j]*gradient_metric[i, j]
        np.maximum(gradient2, 0., out=gradient2)
        del derivatives, derivative
        contrast = max(float(np.nanpercentile(np.abs(profiles-center), 75)), 3*sigma)
        metric = shape_metric
        allowed_flat = allowed.reshape(-1)
        for offset in range(0, count, BATCH_SIZE):
            check_cancel(request.cancel_event)
            end = min(offset+BATCH_SIZE, count)
            native = np.stack(np.unravel_index(np.arange(offset, end), local_shape), axis=1)+start
            delta = native@basis.T - shape_center
            q = np.einsum("ni,ij,nj->n", delta, metric, delta)
            cost = (.15*((image.reshape(-1)[offset:end]-center)/(3*sigma))**2 +
                    1.5*((smooth.reshape(-1)[offset:end]-center)/contrast)**2 +
                    .6*np.sqrt(gradient2.reshape(-1)[offset:end])/contrast +
                    .3*options.strength*q*q)
            allowed_flat[offset:end] &= cost <= 1.
    # A bounded finite-support field reuses native connectivity, contacts, locks,
    # ranges, Add/Remove and additive maximum-volume semantics unchanged.
    gate = np.where(allowed, 1., np.nan).astype(np.float32)
    mapping = np.eye(4)
    mapping[:3, 3] = -start[::-1]
    local_request = replace(request, threshold=effective,
                            locks=(*request.locks, LockField(gate, mapping, None)))
    ids, capped = _grow_sparse_3d(local_request)
    ids.sort()
    if len(ids):
        native = np.stack(np.unravel_index(ids, tuple(shape)), axis=1)
        if np.any((native <= start) | (native >= stop-1)):
            warnings.append("Result touches the local search or image boundary; review containment")
    if capped:
        warnings.append("Maximum grown volume reached")
    if indices_only:
        return ids, capped, estimated, tuple(warnings)
    check_cancel(request.cancel_event)
    after = np.full(len(ids), 0 if request.erase else request.label_value, request.original.values.dtype)
    # Release local scratch before allocating the authoritative full preview.
    del image, smooth, allowed, gate, distance, profiles, local_request
    changes = changes_from_indices(request.original.values, ids, after, request.cancel_event, request.history_bytes)
    measure, unit = growth_measure(request)
    result = result_from_changes(changes, request.cancel_event, capped=capped,
                                 physical_size=len(ids)*measure, physical_unit=unit)
    return replace(result, estimated_threshold=estimated, effective_threshold=effective,
                   estimated_diameter_mm=estimated_diameter, warnings=tuple(warnings))
