"""Multi-seed computation over one immutable source and one cumulative mL budget."""
from dataclasses import dataclass, replace
import math
import numpy as np
from .effects import BATCH_SIZE, check_cancel, growth_measure, _grow_sparse_3d, eligible_at
from .processing_memory import require_memory
from .result_preparation import changes_from_indices, result_from_changes


@dataclass(frozen=True)
class PreviewSeed:
    voxel: tuple[int, int, int]  # native mask z,y,x
    correction: tuple[float, float] | None = None


def sample_seed(request, diameter):
    """Exact physical spherical sampling on SOURCE voxels, independent of growth."""
    if not np.isfinite(diameter) or not .1 <= diameter <= 500:
        raise ValueError('Brush sampling diameter must be 0.1–500 mm')
    seed = np.asarray(request.seed, dtype=float)[::-1]
    mapping = request.mask_to_image
    origin = seed @ mapping[:3,:3].T + mapping[:3,3]
    basis = request.original.affine[:3,:3] @ np.linalg.inv(mapping[:3,:3])
    reach = np.ceil(np.linalg.norm(np.linalg.inv(basis),axis=1)*diameter/2).astype(int)
    first = np.maximum(0,np.floor(origin-reach).astype(int))
    last = np.minimum(request.image.shape[::-1],np.ceil(origin+reach).astype(int)+1)
    extent = tuple((last-first)[::-1])
    count = math.prod(extent)
    if min(extent) <= 0 or count > 2_000_000:
        raise ValueError('Sampling neighbourhood exceeds its local budget or source bounds; reduce brush size')
    require_memory(count*24, 'Adaptive HU sampling')
    samples = []
    for offset in range(0,count,BATCH_SIZE):
        check_cancel(request.cancel_event)
        xyz = np.stack(np.unravel_index(np.arange(offset,min(count,offset+BATCH_SIZE)),extent),axis=1)[:,::-1]+first
        inside = np.linalg.norm((xyz-origin)@basis.T,axis=1) <= diameter/2+1e-8
        values = request.image[tuple(xyz[inside,::-1].T)]
        samples.append(values[np.isfinite(values)])
    values = np.concatenate(samples)
    if not len(values):
        raise ValueError('No finite source voxel inside the sampling brush; increase brush size')
    centre = float(np.median(values))
    scale = max(float(1.4826*np.median(np.abs(values-centre))),
                float(np.percentile(values,90)-np.percentile(values,10))/2.563,1.)
    warnings = []
    if len(values)<5: warnings.append('Sparse sampling neighbourhood; increase brush size and review thresholds')
    if np.any(origin-reach<0) or np.any(origin+reach>=np.array(request.image.shape[::-1])):
        warnings.append('Sampling brush intersects the image border')
    if scale>max(10.,abs(centre)*.5):
        warnings.append('Heterogeneous sampling neighbourhood; review the per-seed HU ranges')
    return (centre-3*scale,centre+3*scale),tuple(warnings)


def shared_prior(analyses):
    """One physical quadratic prior fitted to boundary observations of ALL seeds."""
    usable = [a for a in analyses if len(a[0]) >= 12]
    if not usable: return None
    if len(analyses)==1: return usable[0][1],usable[0][2]
    points = np.concatenate([a[0] for a in usable])
    centre = np.mean([a[1] for a in analyses],axis=0)
    delta = points-centre
    # Winsorize distant transitions, preserving seed-driven elongation/asymmetry.
    lengths = np.linalg.norm(delta,axis=1)
    weights = np.minimum(1.,np.percentile(lengths,85)/np.maximum(lengths,1e-6))
    covariance = (delta*weights[:,None]).T@(delta*weights[:,None])/len(points)
    eigen,axes = np.linalg.eigh(covariance)
    radii2 = np.maximum(3*eigen,1.)
    metric = (axes/radii2)@axes.T
    seed_delta = np.array([a[1] for a in analyses])-centre
    extent = np.einsum('ni,ij,nj->n',seed_delta,metric,seed_delta).max()
    metric /= max(1.,extent/.5)
    return centre,metric


def calculate_seed_preview(request):
    from .smart_seed import calculate_smart_seed
    options = request.smart_seed
    seeds = options.seeds
    if not 1 <= len(seeds) <= 32:
        raise ValueError('Use between 1 and 32 preview seeds')
    measure,_ = growth_measure(request)
    if not np.isfinite(request.max_volume_ml) or request.max_volume_ml<=0:
        raise ValueError('Maximum growth volume must be finite and positive')
    maximum = int(request.max_volume_ml/measure+1e-10)
    if maximum<1: raise ValueError('Maximum volume is smaller than one source voxel')
    requests,estimates,warnings,analyses = [],[],[],[]
    for number,seed in enumerate(seeds,1):
        check_cancel(request.cancel_event)
        if len(seed.voxel)!=3 or any(type(v) is not int or not 0<=v<n for v,n in zip(seed.voxel,request.original.values.shape)):
            raise ValueError(f'Seed {number} is outside the source image')
        local = replace(request,seed=seed.voxel,smart_seed=replace(options,seeds=(),diameter_mm=0.))
        estimated,notes = sample_seed(local,options.sampling_diameter_mm or 4.) if options.auto_threshold else (request.threshold,())
        threshold = seed.correction if options.auto_threshold and seed.correction is not None else estimated
        if not np.isfinite(threshold).all() or threshold[0]>threshold[1]:
            raise ValueError(f'Seed {number}: choose an ordered finite HU range')
        local = replace(local,threshold=threshold,smart_seed=replace(local.smart_seed,auto_threshold=False))
        identity=np.ravel_multi_index(seed.voxel,request.original.values.shape)
        if not eligible_at(local,np.array([identity],dtype=np.int64))[0]:
            raise ValueError(f"Seed {number} must satisfy its HU range, source extent and locks")
        estimates.append((seed.voxel,estimated,threshold))
        warnings.extend(f'Seed {number}: {w}' for w in notes)
        requests.append(local)
        if options.compact:
            analyses.append(calculate_smart_seed(local,analysis_only=True))
    prior = shared_prior(analyses) if options.compact else None
    if options.compact and prior is None:
        warnings.append('Shared shape unresolved; bounded intensity-only preview. Review boundaries carefully')
    # Only earlier seeds need a membership index. Each grower returns distinct
    # native IDs and already excludes their union from its edit budget.
    prior_ids = frozenset()
    chunks = []
    changed_count = 0
    capped = False
    for number,local in enumerate(requests,1):
        check_cancel(request.cancel_event)
        remaining = maximum - changed_count
        if remaining<=0:
            capped=True;break
        local = replace(local,max_volume_ml=remaining*measure,preview_indices=prior_ids,
                        history_bytes=request.history_bytes-changed_count*(8+2*request.original.values.dtype.itemsize))
        if options.compact:
            ids,hit,_,notes = calculate_smart_seed(local,indices_only=True,shared_shape=prior)
            warnings.extend(f'Seed {number}: {w}' for w in notes)
        else:
            ids,hit = _grow_sparse_3d(local)
        chunks.append(ids)
        changed_count += len(ids)
        capped |= hit
        if number < len(requests) and changed_count < maximum:
            prior_ids = prior_ids.union(map(int, ids))
    del prior_ids, local
    check_cancel(request.cancel_event)
    indices = chunks[0] if len(chunks) == 1 else np.concatenate(chunks)
    del chunks
    indices.sort()
    after=np.full(len(indices),0 if request.erase else request.label_value,request.original.values.dtype)
    changes=changes_from_indices(request.original.values,indices,after,request.cancel_event,request.history_bytes)
    result=result_from_changes(changes,request.cancel_event,capped=capped,physical_size=len(indices)*measure,physical_unit='mL')
    if capped:warnings.append('Growth limit reached')
    return replace(result,seed_estimates=tuple(estimates),warnings=tuple(dict.fromkeys(warnings)),
                   estimated_threshold=estimates[-1][1],effective_threshold=estimates[-1][2])
