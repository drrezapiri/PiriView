"""Exact bounded kernels; morphology halos and global face connectivity."""
import heapq
from itertools import product
import math
import numpy as np
from scipy import ndimage
from .effects import check_cancel
from .processing_memory import Scratch, memory_budget, require_memory, report

COMPONENT_OPERATIONS = frozenset(("fill_holes", "keep_largest", "keep_largest_n", "remove_small"))


def tiles(shape, block):
    for start in product(*(range(0, n, step) for n, step in zip(shape, block))):
        yield tuple(slice(s, min(s+b, n)) for s, b, n in zip(start, block, shape))


def morphology(mask, spacing, operation, radius, limit, event, reference, tile_shape=None):
    # Two complete operations need twice the dependency radius, including the
    # exterior dilation in Closing. Gaussian has exactly its sampled support.
    halo = tuple(int(3*radius/s+.5) if operation == "smooth" else
                 (2 if operation in ("open", "close") else 1)*math.ceil((radius+1e-6)/s)+1
                 for s in spacing)
    if operation == "smooth" and max(halo) > 1000:
        raise ValueError("Smoothing kernel is too large; reduce sigma")
    budget = require_memory(mask.size, "Post-processing output")
    # Conservatively include input, pad, SITK import/export, EDT scratch and
    # Gaussian buffers. Bound individual filter calls even on very large hosts.
    capacity = min(8*1024**2, max(0, (budget-mask.size)//64))
    block = list(mask.shape if tile_shape is None else tile_shape)
    pads = tuple(math.ceil((3 if operation == "smooth" else 2)*radius/s)+1 for s in spacing)
    def work_size():
        return math.prod(min(n, b+2*h)+2*p for n,b,h,p in zip(mask.shape, block, halo, pads))
    while work_size() > capacity:
        axis = max(range(mask.ndim), key=lambda a: block[a])
        if block[axis] <= 1:
            raise ValueError("Morphology halo exceeds the safe RAM budget; close unused images or reduce radius/sigma.")
        block[axis] = max(1, block[axis]//2)
    # Preserve the accepted small-input kernel when one bounded region fits.
    # Large/tiled EDT uses float64 physical distances: SITK's float32 coordinate
    # arithmetic can otherwise produce tile-dependent threshold decisions.
    if tile_shape is None and tuple(block) == mask.shape:
        return reference(mask, spacing, operation, radius, limit, event)
    def exact_distance(foreground, steps, cancel):
        check_cancel(cancel)
        result = ndimage.distance_transform_edt(~foreground, sampling=steps)
        check_cancel(cancel)
        return result
    count = math.prod(math.ceil(n/b) for n,b in zip(mask.shape, block))
    result = np.empty(mask.shape, dtype=bool)
    for index, core in enumerate(tiles(mask.shape, block)):
        check_cancel(event)
        report(int(90*index/count), f"{operation}: region {index+1:,} / {count:,}")
        region = tuple(slice(max(0,s.start-h), min(n,s.stop+h)) for s,h,n in zip(core, halo, mask.shape))
        work = reference(mask[region], spacing, operation, radius, limit, event, distance=exact_distance)
        inner = tuple(slice(s.start-r.start,s.stop-r.start) for s,r in zip(core,region))
        result[core] = work[inner]
    check_cancel(event)
    return result


def components(mask, spacing, operation, limit, event, slab_depth=None):
    """Raster-ordered slab labels, boundary union, global sizes/exterior flags.

    Slabs cover whole planes, so all unprocessed adjacencies are on consecutive
    slab faces. Minimum root ID preserves the reference's first-raster ties.
    Metadata and label IDs can be disk-backed; Python objects never scale with
    foreground voxel count. Each native-label call is bounded and cancellable
    between slabs. No background padding or whole-volume SITK copies are needed.
    """
    plane = math.prod(mask.shape[1:])
    budget = require_memory(mask.size + plane*48, "Global components (output and one plane)")
    depth = max(1, min(mask.shape[0], 32, (budget-mask.size)//max(1, plane*64)))
    if slab_depth is not None:
        depth = min(depth, max(1, slab_depth))
    spans = list(range(0, mask.shape[0], depth))
    with Scratch(ram_bytes=budget//4) as scratch:
        label_dtype = np.uint32 if mask.size < 2**32 else np.uint64
        labels = scratch.array(mask.shape, label_dtype,
                               disk=mask.size*np.dtype(label_dtype).itemsize > budget//8)
        # At most ceil(slab_voxels/2) face components per slab, including ties.
        maximum = sum((min(depth, mask.shape[0]-s)*plane+1)//2 for s in spans)+1
        counts = scratch.array((maximum,), np.uint64, zero=True)
        exterior = scratch.array((maximum,), bool, zero=True)
        offset = 0
        for i,start in enumerate(spans):
            check_cancel(event)
            report(int(40*i/len(spans)), f"Labeling global components: slab {i+1} / {len(spans)}")
            source = mask[start:start+depth]
            local, number = ndimage.label(~source if operation == "fill_holes" else source)
            counts[offset+1:offset+number+1] = np.bincount(local.ravel(), minlength=number+1)[1:]
            if operation == "fill_holes":
                edges = [local[0]] if start == 0 else []
                if start+depth >= mask.shape[0]:
                    edges.append(local[-1])
                for axis in range(1, mask.ndim):
                    edges.extend((np.take(local, 0, axis=axis), np.take(local, -1, axis=axis)))
                for edge in edges:
                    ids = np.unique(edge); ids = ids[ids != 0]
                    exterior[offset+ids] = True
            target = labels[start:start+depth]
            np.copyto(target, local, casting="unsafe")
            target += np.uint64(offset)
            target[local == 0] = 0
            offset += number
        parents = scratch.array((offset+1,), np.uint64)
        for start in range(0, offset+1, 65536):
            parents[start:start+65536] = np.arange(start,min(start+65536,offset+1),dtype=np.uint64)
        def root(value):
            value = int(value)
            while int(parents[value]) != value:
                parents[value] = parents[int(parents[value])]
                value = int(parents[value])
            return value
        for i,start in enumerate(spans[1:]):
            check_cancel(event)
            report(40+int(15*i/max(1,len(spans)-1)), "Joining components across slab boundaries")
            a,b = labels[start-1].ravel(), labels[start].ravel()
            for first in range(0, plane, 65536):
                check_cancel(event)
                x,y = a[first:first+65536], b[first:first+65536]
                valid = (x != 0) & (y != 0)
                pairs = np.unique(np.stack((x[valid],y[valid]),axis=1),axis=0)
                for left,right in pairs:
                    l,r = root(left),root(right)
                    if l != r:
                        parents[max(l,r)] = min(l,r)
        # Resolve roots and aggregate in bounded chunks; no per-voxel Python DFS.
        for start in range(1,offset+1,65536):
            check_cancel(event)
            stop = min(start+65536,offset+1)
            ids = np.arange(start,stop,dtype=np.uint64)
            roots = parents[start:stop].copy()
            while True:
                updated = parents[roots]
                if np.array_equal(updated,roots): break
                roots = updated
            parents[start:stop] = roots
            nonroot = roots != ids
            np.add.at(counts,roots[nonroot],counts[start:stop][nonroot])
            np.logical_or.at(exterior,roots[nonroot],exterior[start:stop][nonroot])
            counts[ids[nonroot]] = 0
        retained = []
        if operation in ("keep_largest", "keep_largest_n"):
            number = 1 if operation == "keep_largest" else int(limit)
            # Bounded top-N heap: count descending, first raster ascending.
            for start in range(1,offset+1,65536):
                check_cancel(event)
                chunk = counts[start:min(start+65536,offset+1)]
                candidates = np.flatnonzero(chunk)
                if len(candidates) > number:
                    order = np.lexsort((candidates,-chunk[candidates].astype(np.int64)))[:number]
                    candidates = candidates[order]
                for index in candidates:
                    entry = (int(chunk[index]), -(start+int(index)))
                    if len(retained) < number: heapq.heappush(retained,entry)
                    elif entry > retained[0]: heapq.heapreplace(retained,entry)
            retained = np.asarray([-entry[1] for entry in retained],np.uint64)
        result = np.empty(mask.shape, dtype=bool)
        measure = math.prod(spacing)
        for i,start in enumerate(spans):
            check_cancel(event)
            report(60+int(30*i/len(spans)), f"Writing global components: slab {i+1} / {len(spans)}")
            slab = labels[start:start+depth]
            for first in range(0,slab.size,65536):
                ids = parents[slab.reshape(-1)[first:first+65536]]
                if operation == "fill_holes":
                    selected = (ids != 0) & ~exterior[ids]
                    if limit: selected &= counts[ids]*measure <= limit+1e-8
                    selected |= mask[start:start+depth].reshape(-1)[first:first+65536]
                elif operation in ("keep_largest", "keep_largest_n"):
                    selected = np.isin(ids,retained)
                else:
                    selected = (ids != 0) & (counts[ids]*measure+1e-8 >= limit)
                result[start:start+depth].reshape(-1)[first:first+65536] = selected
        check_cancel(event)
        return result
