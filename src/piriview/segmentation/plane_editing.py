"""Finite voxel-cell footprints for zero-thickness physical plane edits.

No mask, tool, history or navigation owner lives here. Native cells contribute
their exact convex plane intersection. Raster selections occupy half-pixel cells;
brush capsules intersect those polygons in millimetres. Measure-zero contacts are
excluded; a coincident shared voxel face uses a canonical positive-normal tie.
"""
from dataclasses import dataclass
from itertools import product, combinations
import math
import numpy as np
from piriview.imaging.geometry import PlaneGeometry

MAX_CANDIDATES = 2_000_000
MAX_INTERSECTIONS = 8_000_000
_CORNERS = np.array(tuple(product((-.5,.5),repeat=3)))
_EDGES = tuple((a,b) for a,b in combinations(range(8),2) if np.count_nonzero(_CORNERS[a]!=_CORNERS[b])==1)


def _clip(poly, axis, value, lower):
    if not len(poly):return poly
    result=[];previous=poly[-1];was=(previous[axis]>=value if lower else previous[axis]<=value)
    for current in poly:
        inside=(current[axis]>=value if lower else current[axis]<=value)
        if inside!=was:
            t=(value-previous[axis])/(current[axis]-previous[axis])
            result.append(previous+t*(current-previous))
        if inside:result.append(current)
        previous,was=current,inside
    return np.asarray(result).reshape(-1,2)


def clip_rectangle(poly, low, high):
    for axis in range(2):
        poly=_clip(poly,axis,low[axis],True);poly=_clip(poly,axis,high[axis],False)
    return poly


def _area(poly):
    return abs(float(np.sum(poly[:,0]*np.roll(poly[:,1],-1)-poly[:,1]*np.roll(poly[:,0],-1))))/2 if len(poly)>=3 else 0.


def _cross(a,b):return float(a[0]*b[1]-a[1]*b[0])


def _distance(point,a,b):
    d=b-a;length=float(d@d)
    t=float(np.clip((point-a)@d/length,0,1)) if length else 0.
    return float(np.linalg.norm(point-a-t*d))


def capsule_intersects(poly,a,b,radius):
    # Polygon vertices are in convex cyclic order.
    if any(all(_cross(q-p,point-p)>=-1e-10 for p,q in zip(poly,np.roll(poly,-1,axis=0))) for point in (a,b)):
        return True
    for p,q in zip(poly,np.roll(poly,-1,axis=0)):
        d=b-a;e=q-p;den=_cross(d,e)
        if abs(den)>1e-12:
            t=_cross(p-a,e)/den;u=_cross(p-a,d)/den
            if 0<=t<=1 and 0<=u<=1:return True
        if min(_distance(p,a,b),_distance(q,a,b),_distance(a,p,q),_distance(b,p,q))<radius-1e-10:return True
    return False


@dataclass(frozen=True)
class PlaneFootprint:
    origin: tuple
    row_step: tuple
    column_step: tuple
    shape: tuple

    def __post_init__(self):
        for name in ('origin','row_step','column_step'):
            v=np.asarray(getattr(self,name),float)
            if v.shape!=(3,) or not np.isfinite(v).all():raise ValueError('Invalid physical editing plane')
            object.__setattr__(self,name,tuple(float(x) for x in v))
        shape=tuple(self.shape)
        if len(shape)!=2 or any(type(n) is not int or n<1 for n in shape) or math.prod(shape)>4_194_304:
            raise ValueError('Physical editing plane exceeds the pixel limit')
        object.__setattr__(self,'shape',shape)
        steps=np.array((self.row_step,self.column_step));spacing=np.linalg.norm(steps,axis=1)
        if np.any(spacing<=0) or abs(float(steps[0]@steps[1]))>1e-6*math.prod(spacing):
            raise ValueError('Physical editing needs orthogonal nonzero plane axes')

    @classmethod
    def from_geometry(cls,plane,shape):return cls(plane.origin,plane.row_step,plane.column_step,tuple(shape))

    @property
    def geometry(self):return PlaneGeometry(self.origin,self.row_step,self.column_step)

    @property
    def spacing(self):return tuple(float(np.linalg.norm(v)) for v in (self.row_step,self.column_step))

    def same_plane(self,other):
        n=np.cross(self.row_step,self.column_step);n/=np.linalg.norm(n)
        m=np.cross(other.row_step,other.column_step);m/=np.linalg.norm(m)
        return abs(float(n@m))>1-1e-8 and abs(float((np.array(other.origin)-self.origin)@n))<1e-4

    def points(self):
        y,x=np.indices(self.shape)
        return np.array(self.origin)+y[...,None]*self.row_step+x[...,None]*self.column_step

    def polygons(self,mask,low,high,cancel_event=None):
        """Bounded dominant-axis traversal, never a whole-volume scan."""
        from .effects import check_cancel
        a=np.asarray(mask.affine);inverse=np.linalg.inv(a)
        steps=np.array((self.row_step,self.column_step));spacing=np.array(self.spacing)
        n=np.cross(*steps);n/=np.linalg.norm(n)
        coeff=n@a[:3,:3]
        first=np.flatnonzero(abs(coeff)>1e-10)[0]
        if coeff[first]<0:n=-n;coeff=-coeff
        dominant=int(np.argmax(abs(coeff)));others=[i for i in range(3) if i!=dominant]
        points=np.array(self.origin)+np.array(tuple(product(*zip(low,high))))@steps
        xyz=points@inverse[:3,:3].T+inverse[:3,3];sizes=np.array(mask.values.shape[::-1])
        lo=np.maximum(0,np.floor(xyz.min(axis=0)-.5).astype(int));hi=np.minimum(sizes-1,np.ceil(xyz.max(axis=0)+.5).astype(int))
        if np.any(lo>hi):return
        other_shape=tuple(int(hi[i]-lo[i]+1) for i in others)
        count=math.prod(other_shape)
        if count*4>MAX_CANDIDATES:raise ValueError('Physical edit exceeds the candidate limit; use a smaller field or brush')
        half=float(np.sum(abs(coeff))*.5);constant=float(n@(np.array(self.origin)-a[:3,3]))
        offsets=_CORNERS@a[:3,:3].T;distances=offsets@n
        basis=steps.T/spacing**2
        for start in range(0,count,8192):
            if cancel_event is not None:check_cancel(cancel_event)
            grid=np.stack(np.unravel_index(np.arange(start,min(count,start+8192)),other_shape),axis=1)+lo[others]
            centers=(constant-grid@coeff[others])/coeff[dominant]
            radius=half/abs(coeff[dominant])
            for pair_index,(pair,center) in enumerate(zip(grid,centers)):
                if cancel_event is not None and pair_index%128==0:check_cancel(cancel_event)
                for position in range(max(int(lo[dominant]),math.ceil(center-radius-1e-9)),
                                      min(int(hi[dominant]),math.floor(center+radius+1e-9))+1):
                    v=np.empty(3,int);v[others]=pair;v[dominant]=position
                    world=a[:3,:3]@v+a[:3,3];signed=float((world-self.origin)@n)+distances
                    if signed.max()<=1e-10:continue # coincident face: canonical positive side only
                    vertices=[]
                    for i,j in _EDGES:
                        d,e=signed[i],signed[j]
                        if abs(d)<1e-9:vertices.append(world+offsets[i])
                        if abs(e)<1e-9:vertices.append(world+offsets[j])
                        if d*e<0:vertices.append(world+offsets[i]+d/(d-e)*(offsets[j]-offsets[i]))
                    if len(vertices)<3:continue
                    poly=(np.array(vertices)-self.origin)@basis
                    poly=np.unique(np.round(poly,10),axis=0)
                    if len(poly)<3:continue
                    mid=poly.mean(axis=0);order=np.argsort(np.arctan2(poly[:,1]-mid[1],poly[:,0]-mid[0]));poly=poly[order]
                    poly=clip_rectangle(poly,low,high)
                    if _area(poly)>1e-10:yield int(np.ravel_multi_index(tuple(v[::-1]),mask.values.shape)),poly

    def indices(self,mask,selection,*,capsule=None,cancel_event=None):
        selection=np.asarray(selection,bool)
        if selection.shape!=self.shape:raise ValueError('Physical selection has the wrong plane dimensions')
        selected=np.argwhere(selection)
        if not len(selected):return np.empty(0,np.int64)
        low=np.maximum(-.5,selected.min(axis=0)-.5);high=np.minimum(np.array(self.shape)-.5,selected.max(axis=0)+.5)
        spacing=np.array(self.spacing)
        if capsule is not None:
            a,b,radius=capsule
            if not np.isfinite([*a,*b,radius]).all() or radius<=0:raise ValueError('Invalid physical brush footprint')
            a=np.array(self.geometry.pixel_coordinates(a)[:2]);b=np.array(self.geometry.pixel_coordinates(b)[:2])
            low=np.maximum(low,np.minimum(a,b)-radius/spacing);high=np.minimum(high,np.maximum(a,b)+radius/spacing)
            a*=spacing;b*=spacing
        if np.any(low>=high):return np.empty(0,np.int64)
        result=[];intersections=0
        for identity,poly in self.polygons(mask,low,high,cancel_event):
            lo=np.maximum(0,np.floor(poly.min(axis=0)+.5).astype(int));hi=np.minimum(np.array(self.shape)-1,np.ceil(poly.max(axis=0)-.5).astype(int))
            if np.any(lo>hi):continue
            block=selection[lo[0]:hi[0]+1,lo[1]:hi[1]+1]
            if block.all():
                if capsule is None or capsule_intersects(poly*spacing,a,b,radius):result.append(identity)
                continue
            for pixel in np.argwhere(block)+lo:
                intersections+=1
                if intersections>MAX_INTERSECTIONS:raise ValueError('Physical edit exceeds the footprint work limit')
                clipped=clip_rectangle(poly,pixel-.5,pixel+.5)
                if _area(clipped)>1e-10 and (capsule is None or capsule_intersects(clipped*spacing,a,b,radius)):
                    result.append(identity);break
        if cancel_event is not None:
            from .effects import check_cancel
            check_cancel(cancel_event)
        return np.asarray(result,np.int64)


@dataclass(frozen=True)
class PlaneOperation:
    original: object
    label_value: int
    footprint: PlaneFootprint
    processing: object
    kind: str
    valid: object
    locks: tuple
    cancel_event: object
    history_bytes: int
    operation: str = 'add'

    def __post_init__(self):
        from piriview.core.snapshots import immutable_array
        valid=np.asarray(self.valid,bool)
        if valid.shape!=self.footprint.shape or self.kind not in ('effect','postprocess','contour'):
            raise ValueError('Invalid physical plane operation')
        if self.operation not in ('add','remove','replace'):raise ValueError('Invalid physical plane edit operation')
        object.__setattr__(self,'valid',immutable_array(valid))


def calculate_plane_operation(r):
    """Adapt existing 2D processors; only this adapter maps their sparse result."""
    from .result_preparation import result_from_changes
    changes,capped,size,unit=_prepare_plane_operation(r)
    # Raster selections and mapped candidate arrays die before the native result.
    return result_from_changes(changes,r.cancel_event,capped=capped,physical_size=size,physical_unit=unit)


def _prepare_plane_operation(r):
    from .effects import calculate_effect,EffectResult,check_cancel,locked_at,voxel_xyz
    check_cancel(r.cancel_event)
    capped=False;size=None;unit=''
    if r.kind=='effect':
        before=r.processing.original.values[0]
        processed=calculate_effect(r.processing);after=processed.values[0]
        changed=np.zeros(before.shape,bool);changed.flat[processed.indices]=True
        add=changed & (after==r.label_value);remove=changed & (after!=r.label_value)
        capped,size,unit=processed.capped,processed.physical_size,processed.physical_unit
    elif r.kind=='postprocess':
        before=r.processing.original.values[0]
        from .postprocessing import calculate_postprocess
        processed=calculate_postprocess(r.processing);after=processed.values[0]
        add=(before!=r.label_value)&(after==r.label_value);remove=(before==r.label_value)&(after!=r.label_value)
    elif r.kind=='contour':
        from .contours import key_mask
        mask=key_mask(r.processing,r.footprint.shape)
        add=mask if r.operation in ('add','replace') else np.zeros_like(mask)
        remove=(mask if r.operation=='remove' else ~mask) if r.operation in ('remove','replace') else np.zeros_like(mask)
    added=r.footprint.indices(r.original,add & r.valid,cancel_event=r.cancel_event)
    removed=r.footprint.indices(r.original,remove & r.valid,cancel_event=r.cancel_event)
    old=r.original.values.reshape(-1)
    if r.kind=='postprocess':added=added[(old[added]==0)|(old[added]==r.label_value)]
    removed=removed[old[removed]==r.label_value]
    removed=np.setdiff1d(removed,added,assume_unique=False) # foreground wins within a finite native cell
    ids=np.unique(np.r_[added,removed]);new=np.where(np.isin(ids,added),r.label_value,0).astype(old.dtype)
    valid=old[ids]!=new
    if r.locks:valid &= ~locked_at(voxel_xyz(ids,r.original.values.shape),r.locks)
    ids,new=ids[valid],new[valid]
    if len(ids)*(8+2*old.dtype.itemsize)>r.history_bytes:raise ValueError('Physical edit exceeds the Undo memory limit')
    check_cancel(r.cancel_event)
    from .result_preparation import changes_from_indices
    changes=changes_from_indices(r.original.values,ids,new,r.cancel_event,r.history_bytes)
    return changes,capped,size,unit
