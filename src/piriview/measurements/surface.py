"""Immutable ruled sampling surfaces and calibrated chart metrics, without Qt.

Chart coordinates are millimetres in the reconstruction domain, NOT patient LPS.
The compact rulings map that domain to LPS. No source pixels are stored here.
"""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import numpy as np

MAX_KNOTS = 8192
MAX_WORK = 500_000
_GAUSS, _WEIGHTS = np.polynomial.legendre.leggauss(12)


@dataclass(frozen=True)
class MeasurementSurface:
    representation: str
    stations: tuple
    anchors: tuple
    rulings: tuple
    lower: tuple
    upper: tuple
    path_positions: tuple
    chart: object
    rotation_deg: float = 0.
    fov_mm: float = 40.
    slab_mode: str = 'thin'
    thickness_mm: float = 0.
    version: int = 1

    def __post_init__(self):
        from .models import MeasurementPlane
        if isinstance(self.chart,dict):object.__setattr__(self,'chart',MeasurementPlane(**self.chart))
        if not isinstance(self.chart,MeasurementPlane) or self.representation not in ('straightened','stretched') or type(self.version) is not int or self.version!=1:
            raise ValueError('Unsupported measurement sampling surface')
        chart=self.chart
        if (chart.shape[0]>768 or chart.shape[1]>384 or min(chart.shape)<2
                or chart.origin[2]!=0 or chart.row_step[0]<=0 or chart.column_step[1]<=0
                or chart.row_step[1:]!=(0.,0.) or (chart.column_step[0],chart.column_step[2])!=(0.,0.)):
            raise ValueError('Invalid bounded CPR chart grid')
        n=len(self.stations)
        if not 2<=n<=MAX_KNOTS:raise ValueError('Invalid surface knot count')
        for name,shape in (('stations',(n,)),('anchors',(n,3)),('rulings',(n,3)),('lower',(n,)),('upper',(n,)),('path_positions',(n,))):
            value=np.asarray(getattr(self,name),dtype=float)
            if value.shape!=shape or not np.isfinite(value).all() or np.max(np.abs(value))>1e9:
                raise ValueError('Invalid physical surface mapping')
            object.__setattr__(self,name,tuple(tuple(float(v) for v in row) for row in value) if value.ndim==2 else tuple(float(v) for v in value))
        if np.any(np.diff(self.stations)<=1e-9) or np.any(np.asarray(self.upper)<=self.lower) or np.any(np.diff(self.path_positions)<=0):raise ValueError('Degenerate surface domain')
        if (abs(chart.origin[0]-self.stations[0])>1e-6 or
            abs(chart.geometry.patient_point(chart.shape[0]-1,0)[0]-self.stations[-1])>1e-6 or self.path_positions[0]<0):
            raise ValueError('CPR chart and physical stations disagree')
        if any(type(v) not in (int,float) or not np.isfinite(v) for v in (self.rotation_deg,self.fov_mm,self.thickness_mm)):
            raise ValueError('Invalid surface presentation')
        if not 0<=self.rotation_deg<360 or not 0<self.fov_mm<=1e6 or self.slab_mode not in ('thin','mip','minip','average') or not 0<=self.thickness_mm<=40:
            raise ValueError('Invalid surface slab or field')
        if self.slab_mode!='thin' and self.thickness_mm<.5:raise ValueError('Invalid surface slab thickness')
        # O(1) hashing for gesture stamps; geometry identity excludes FOV/grid.
        token=(self.representation,np.round(self.stations,7).tolist(),np.round(self.anchors,7).tolist(),np.round(self.rulings,7).tolist(),self.rotation_deg)
        object.__setattr__(self,'_geometry_id',sha256(json.dumps(token,separators=(',',':')).encode()).hexdigest())
        object.__setattr__(self,'_hash',hash((self._geometry_id,self.chart,self.lower,self.upper,self.slab_mode,self.thickness_mm)))

    def __hash__(self):return self._hash

    def compatible(self,other):
        return isinstance(other,MeasurementSurface) and self._geometry_id==other._geometry_id and (self.slab_mode,self.thickness_mm)==(other.slab_mode,other.thickness_mm)

    def _parts(self,points,bounded=True):
        p=np.asarray(points,dtype=float);q=p[...,0];x=p[...,1]
        s,a,b,low,high=_arrays(self)
        if not np.isfinite(p).all() or np.any(q<s[0]-1e-7) or np.any(q>s[-1]+1e-7):raise ValueError('Outside saved CPR surface')
        i=np.clip(np.searchsorted(s,q,side='right')-1,0,len(s)-2)
        t=np.clip((q-s[i])/(s[i+1]-s[i]),0,1)
        lo=low[i]+t*(low[i+1]-low[i]);hi=high[i]+t*(high[i+1]-high[i])
        if bounded and (np.any(x<lo-1e-6) or np.any(x>hi+1e-6)):raise ValueError('Outside finite CPR surface footprint')
        aa=a[i]+t[...,None]*(a[i+1]-a[i]);bb=b[i]+t[...,None]*(b[i+1]-b[i])
        da=(a[i+1]-a[i])/(s[i+1]-s[i])[...,None];db=(b[i+1]-b[i])/(s[i+1]-s[i])[...,None]
        return aa,bb,da,db

    def world(self,points,bounded=True):
        p=np.asarray(points,dtype=float);a,b,_,_=self._parts(p,bounded)
        return a+p[...,1,None]*b

    def derivatives(self, points, bounded=True):
        """Physical chart tangent vectors (dX/dq, dX/dx) on the sampling sheet."""
        p=np.asarray(points,dtype=float);_,b,da,db=self._parts(p,bounded)
        return da+p[...,1,None]*db,b

    def footprint(self,points):
        p=np.asarray(points);q=p[...,0];x=p[...,1]
        return (q>=self.stations[0]-1e-7)&(q<=self.stations[-1]+1e-7)&(x>=np.interp(q,self.stations,self.lower)-1e-7)&(x<=np.interp(q,self.stations,self.upper)+1e-7)

    def normals(self,points):
        p=np.asarray(points);_,b,da,db=self._parts(p,False)
        cross=np.cross(da+p[...,1,None]*db,b);size=np.linalg.norm(cross,axis=-1)
        valid=self.footprint(p)&(size>1e-8)
        return np.divide(cross,size[...,None],out=np.full_like(cross,np.nan),where=valid[...,None]),valid

    def jacobian(self,points):
        p=np.asarray(points,dtype=float);_,b,da,db=self._parts(p)
        cross=np.cross(da+p[...,1,None]*db,b);size=np.linalg.norm(cross,axis=-1)
        if np.any(size<1e-8) or not np.isfinite(size).all():raise ValueError('Degenerate CPR surface: calibrated result unavailable')
        return size

    def trace(self,points,closed=False):
        return _metrics(self,tuple(tuple(float(v) for v in p) for p in points),closed)[1]

    def area(self,points):
        return _metrics(self,tuple(tuple(float(v) for v in p) for p in points),True)[0]

    def sampled_domain(self,points,closed):
        return _integrate(self,np.asarray(points,dtype=float),closed,collect=True)[2]

    def regular_patch(self,vertices):
        """Exact minimum of the affine Jacobian vector on one knot-strip triangle.

        Quadrature alone can miss a fold between its nodes. On a ruled bilinear
        patch the cross product is affine, so its minimum occurs on an edge or
        at the unconstrained least-squares minimum inside the triangle.
        """
        p=np.asarray(vertices,dtype=float)
        # Evaluate the one-sided derivative inside this strip at its midpoint.
        mid=p.mean(axis=0);_,b,da,db=self._parts(mid)
        cross=np.cross(da+p[:,1,None]*db,b+(p[:,0]-mid[0])[:,None]*db)
        # Convex-hull lower bound avoids tiny least-squares solves on the usual
        # regular patch. Difficult/folding patches still receive the exact test.
        if np.linalg.norm(cross[0])-np.max(np.linalg.norm(cross-cross[0],axis=1))>1e-8:return
        smallest=float(np.min(np.linalg.norm(cross,axis=1)))
        for a,c in zip(cross,np.roll(cross,-1,axis=0)):
            d=c-a;den=float(d@d);t=np.clip(-float(a@d)/den,0,1) if den else 0.
            smallest=min(smallest,float(np.linalg.norm(a+t*d)))
        if len(p)==3:
            matrix=(cross[1:]-cross[0]).T
            uv=np.linalg.lstsq(matrix,-cross[0],rcond=None)[0]
            if np.all(uv>=0) and uv.sum()<=1:smallest=min(smallest,float(np.linalg.norm(cross[0]+matrix@uv)))
        if smallest<1e-8:raise ValueError('Degenerate CPR surface: calibrated result unavailable')


@lru_cache(maxsize=32)
def _arrays(surface):
    return tuple(np.asarray(getattr(surface,k)) for k in ('stations','anchors','rulings','lower','upper'))


def _clean(points):
    p=np.asarray(points,dtype=float)[:,:2]
    p=p[np.r_[True,np.linalg.norm(np.diff(p,axis=0),axis=1)>1e-9]]
    if len(p)>2 and np.linalg.norm(p[0]-p[-1])<1e-9:p=p[:-1]
    return p


def _simple(p):
    # Reject crossings/touches rather than assigning a misleading curved area.
    if len(p)<3:raise ValueError('A CPR ROI requires a closed nonzero contour')
    a,b=p,np.roll(p,-1,axis=0)
    def cross(u,v):return u[...,0]*v[...,1]-u[...,1]*v[...,0]
    for i in range(len(p)):
        js=np.arange(i+1,len(p));js=js[(js!=i+1)&~((i==0)&(js==len(p)-1))]
        if not len(js):continue
        u=b[i]-a[i];v=b[js]-a[js];d=a[js]-a[i]
        den=cross(u,v);proper=np.abs(den)>1e-12
        t=np.divide(cross(d,v),den,out=np.full(len(js),np.inf),where=proper)
        w=np.divide(cross(d,u),den,out=np.full(len(js),np.inf),where=proper)
        if np.any((t>=-1e-9)&(t<=1+1e-9)&(w>=-1e-9)&(w<=1+1e-9)):raise ValueError('Self-intersecting CPR ROI')
        collinear=(~proper)&(np.abs(cross(d,u))<1e-10)
        if np.any(collinear):
            intervals=(d@u)/np.dot(u,u);ends=((b[js]-a[i])@u)/np.dot(u,u)
            if np.any(collinear&(np.maximum(np.minimum(intervals,ends),0)<=np.minimum(np.maximum(intervals,ends),1)+1e-9)):
                raise ValueError('Self-touching CPR ROI')


@lru_cache(maxsize=128)
def _metrics(surface,points,closed):
    return _integrate(surface,np.asarray(points),closed)[:2]


def _integrate(surface,points,closed,collect=False):
    p=_clean(points) if closed else np.asarray(points,dtype=float)[:,:2]
    if len(p)<2:raise ValueError('CPR trace requires distinct points')
    if closed:_simple(p)
    samples=[];work=0;perimeter=0.;area=0.
    def check(coords):
        nonlocal work
        work+=len(coords)
        if work>MAX_WORK:raise ValueError('CPR measurement exceeds bounded integration work; simplify the contour')
        surface.jacobian(coords)
        if collect:samples.append(surface.world(coords))
    segments=zip(p,np.roll(p,-1,axis=0)) if closed else zip(p[:-1],p[1:])
    stations=np.asarray(surface.stations)
    for a,b in segments:
        delta=b-a
        ts=np.r_[0.,1.]
        if abs(delta[0])>1e-12:
            cuts=(stations-a[0])/delta[0];ts=np.unique(np.r_[ts,cuts[(cuts>0)&(cuts<1)]])
        for lo,hi in zip(ts[:-1],ts[1:]):
            surface.regular_patch(np.array((a+lo*delta,a+hi*delta)))
            if collect:
                ends=np.array((a+lo*delta,a+hi*delta));mid=ends.mean(axis=0)
                _,basis,da,db=surface._parts(mid)
                d=ends[1]-ends[0];quadratic=db*d[0]*d[1]
                linear=(da+ends[0,1]*db)*d[0]+(basis+(ends[0,0]-mid[0])*db)*d[1]
                tcrit=np.divide(-linear,2*quadratic,out=np.full(3,np.nan),where=np.abs(quadratic)>1e-14)
                check(np.vstack((ends,ends[0]+tcrit[(tcrit>0)&(tcrit<1),None]*d)))
            t=(lo+hi)/2+_GAUSS*(hi-lo)/2;coords=a+t[:,None]*delta
            check(coords);_,basis,da,db=surface._parts(coords)
            tangent=(da+coords[:,1,None]*db)*delta[0]+basis*delta[1]
            perimeter+=float(np.dot(_WEIGHTS,np.linalg.norm(tangent,axis=1))*(hi-lo)/2)
    if closed:
        qcuts=np.unique(np.r_[p[:,0],stations[(stations>p[:,0].min())&(stations<p[:,0].max())]])
        ends=np.roll(p,-1,axis=0)
        for lo,hi in zip(qcuts[:-1],qcuts[1:]):
            mid=(lo+hi)/2;ids=np.flatnonzero((p[:,0]>mid)!=(ends[:,0]>mid))
            slopes=(ends[ids,1]-p[ids,1])/(ends[ids,0]-p[ids,0]);offset=p[ids,1]-slopes*p[ids,0]
            order=np.argsort(offset+slopes*mid);slopes,offset=slopes[order],offset[order]
            if len(order)%2:raise ValueError('Invalid CPR contour domain')
            qs=mid+_GAUSS*(hi-lo)/2
            for j in range(0,len(order),2):
                corners=np.array(((lo,offset[j]+slopes[j]*lo),(hi,offset[j]+slopes[j]*hi),
                                  (hi,offset[j+1]+slopes[j+1]*hi),(lo,offset[j+1]+slopes[j+1]*lo)))
                surface.regular_patch(corners[[0,1,2]]);surface.regular_patch(corners[[0,2,3]])
                left=offset[j]+slopes[j]*qs;right=offset[j+1]+slopes[j+1]*qs
                xs=(left+right)[:,None]/2+(right-left)[:,None]*_GAUSS/2
                coords=np.column_stack((np.repeat(qs,len(_GAUSS)),xs.ravel()))
                check(coords);dens=surface.jacobian(coords).reshape(xs.shape)
                area+=float(np.dot(_WEIGHTS,(dens@_WEIGHTS)*(right-left)/2)*(hi-lo)/2)
    return area,perimeter,np.concatenate(samples) if samples else np.empty((0,3))
