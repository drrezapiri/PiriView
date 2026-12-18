"""Bounded full-affine geometry of occupied voxel cells; no rendering dependency.

Surface includes cavity faces. Diameter spans every component and uses cell
corners, not centres or a smoothed mesh. Exceeding the exact search budget leaves
only diameter unavailable; it never publishes an approximation as an exact value.
"""
import heapq
import math
import numpy as np
from .dimensions import _check, _selected_chunks, _hull
from .models import CalculationError


def voxel_face_areas(affine):
    """Areas normal to native X/Y/Z, including rotated or sheared bases."""
    basis = affine[:3, :3]
    return np.array([np.linalg.norm(np.cross(basis[:, a], basis[:, b]))
                     for a, b in ((1, 2), (0, 2), (0, 1))])


def _diameter(points, cancel, max_pairs=64_000_000, max_queue=100000):
    """Exact branch-and-bound over a balanced spatial tree of candidate corners."""
    nodes = []
    def build(p):
        low, high = p.min(axis=0), p.max(axis=0)
        index = len(nodes)
        nodes.append(None)
        if len(p) <= 64:
            nodes[index] = (low, high, p, None)
        else:
            axis = int(np.argmax(high-low))
            middle = len(p)//2
            p = p[np.argpartition(p[:, axis], middle)]
            left, right = build(p[:middle]), build(p[middle:])
            nodes[index] = (low, high, None, (left, right))
        return index
    build(points)
    def upper(a, b):
        lo1, hi1 = nodes[a][:2]; lo2, hi2 = nodes[b][:2]
        delta = np.maximum(abs(hi1-lo2), abs(hi2-lo1))
        return float(delta @ delta)
    best, pairs = 0., 0
    queue = [(-upper(0,0), 0, 0)]
    while queue:
        _check(cancel)
        bound, a, b = heapq.heappop(queue)
        if -bound < best:  # strict: do not prune a numerical tie
            continue
        pa, ca = nodes[a][2:]; pb, cb = nodes[b][2:]
        if ca is None and cb is None:
            pairs += len(pa)*len(pb)
            if pairs > max_pairs:
                raise CalculationError("resource_limit")
            delta = pa[:,None,:]-pb[None,:,:]
            best = max(best, float(np.max(np.einsum('ijk,ijk->ij',delta,delta))))
            continue
        if a == b:
            left,right = ca
            children = ((left,left),(left,right),(right,right))
        elif ca is not None and (cb is None or upper(a,a) >= upper(b,b)):
            children = ((c,b) for c in ca)
        else:
            children = ((a,c) for c in cb)
        for x,y in children:
            u = upper(x,y)
            if u >= best:
                heapq.heappush(queue, (-u,x,y))
        if len(queue) > max_queue:
            raise CalculationError("resource_limit")
    return math.sqrt(best)


def calculate_geometry(labels, label, affine, requested, limits, cancel=None):
    requested = set(requested)
    values, reasons = {}, {}
    plane_size = labels.shape[1]*labels.shape[2]
    reserve = plane_size*8 + min(labels.size, limits.chunk_positions)*128 + 1024**2
    if reserve > limits.max_work_bytes:
        return {}, {k:"resource_limit" for k in requested}
    basis = affine[:3,:3]
    count, mean = 0, np.zeros(3)
    for indices in _selected_chunks(labels, label, limits.chunk_positions, cancel):
        total = count + len(indices)
        mean += (indices.mean(axis=0)-mean)*(len(indices)/total)
        count = total
    if not count:
        return {}, {k:"empty_region" for k in requested}
    centroid = basis @ mean + affine[:3,3]
    values.update({f"centroid_{axis}_mm":float(v) for axis,v in zip('xyz',centroid)})
    surface_keys = {'surface_area_mm2','sphericity','surface_volume_ratio'}
    need_surface = bool(requested & surface_keys)
    need_diameter = 'maximum_3d_diameter_mm' in requested
    # Every occupied x-row is contained in its two end voxels' convex hull.
    # Thus these corners retain the exact diameter, including disconnected rows.
    if not need_surface and not need_diameter:
        return values, reasons
    corner_budget = min(200000, max(0, (limits.max_work_bytes-reserve)//512))
    corners, corner_count = [], 0
    faces = np.zeros(3, dtype=np.int64)
    previous = np.zeros(labels.shape[1:], dtype=bool)
    for z in range(labels.shape[0]):
        _check(cancel)
        mask = labels[z] == label
        if need_surface:
            faces[0] += np.count_nonzero(mask[:,0])+np.count_nonzero(mask[:,-1])+np.count_nonzero(mask[:,1:] != mask[:,:-1])
            faces[1] += np.count_nonzero(mask[0])+np.count_nonzero(mask[-1])+np.count_nonzero(mask[1:] != mask[:-1])
            faces[2] += np.count_nonzero(mask != previous)
            previous = mask
        if need_diameter:
            rows = np.flatnonzero(mask.any(axis=1))
            if len(rows):
                left = np.argmax(mask[rows], axis=1)
                right = mask.shape[1]-1-np.argmax(mask[rows,::-1],axis=1)
                # A 2D hull per occupied plane removes interior rows before
                # extrusion to its two z faces; the convex hull is unchanged.
                xy = np.concatenate([np.column_stack((edge+dx,rows+dy))
                    for edge in (left,right) for dx in (-.5,.5) for dy in (-.5,.5)])
                hull = _hull(xy)
                plane_corners = np.concatenate([np.column_stack((hull,np.full(len(hull),z+dz))) for dz in (-.5,.5)])
                corner_count += len(plane_corners)
                if corner_count > corner_budget:
                    need_diameter = False
                    corners.clear()
                    reasons['maximum_3d_diameter_mm'] = 'resource_limit'
                else:
                    corners.append(plane_corners)
    if need_surface:
        faces[2] += np.count_nonzero(previous)
        areas = voxel_face_areas(affine)
        surface = float(faces @ areas)
        volume = count*abs(float(np.linalg.det(basis)))
        values.update(surface_area_mm2=surface, surface_volume_ratio=surface/volume,
                      sphericity=math.pi**(1/3)*(6*volume)**(2/3)/surface)
    if need_diameter:
        points = np.unique(np.concatenate(corners), axis=0) @ basis.T
        try:
            values['maximum_3d_diameter_mm'] = _diameter(points,cancel, max_queue=min(100000,
                max(1,(limits.max_work_bytes-reserve-corner_count*256)//256)))
        except CalculationError as error:
            reasons['maximum_3d_diameter_mm'] = error.reason
    for key in requested:
        if key in values and not math.isfinite(values[key]):
            del values[key]
            reasons[key] = 'numeric_overflow'
    return values,reasons
