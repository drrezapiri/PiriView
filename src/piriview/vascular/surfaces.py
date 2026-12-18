"""Thin developable and depth-projected CPR surfaces in physical LPS coordinates.

Stretched: parallel rulings U, developed x=C.U+u, q=integral |T cross U| ds.
Projected: transported ruled ribbon, orthographic (U,V), camera at +infinity D.
Rasterization uses frontmost FINITE trilinear sample, never intensity projection.
"""
from dataclasses import dataclass
from math import ceil
import numpy as np
from piriview.core.cancellation import check_cancelled
from .cpr import Reslice, _readonly, _sample, _positive

MAX_ROWS = 768
MAX_COLUMNS = 384
MAX_CANDIDATES = 8_000_000
MAX_MARKER_PATCHES = 8192


def parallel_plane_trace(stations, anchors, ruling, lower, upper, rows, columns,
                         center, tangent, crossing):
    """Center-connected intersection of a plane with the EXISTING ruled sheet.

    X(q,x)=a(q)+x*U is affine on each represented curve chord. Intersect
    its finite trapezoids analytically, then clip in calibrated chart mm.
    No intensity samples, new surface, screen angles or mesh approximation.
    Return an empty trace for singular, ambiguous or over-budget geometry.
    """
    q,a,u,lo,hi=map(np.asarray,(stations,anchors,ruling,lower,upper))
    # VesselPath's represented support is bounded to 100000 vertices. Limit
    # actual intersected patches separately, so long paths are not rejected
    # merely because most of their surface lies far from this plane.
    if not 2<=len(q)<=100000:return ()
    if (not np.isfinite(crossing).all() or not np.isfinite(tangent).all()
            or np.any(np.diff(q)<=1e-9)):return ()
    eps=1e-8  # Physical mm; far below the reconstruction pixel intervals.
    # Residual is affine in both chart coordinates on each patch.
    base=(a-center)@tangent;along=float(u@tangent)
    left=base+lo*along;right=base+hi*along
    residual=np.column_stack((left[:-1],left[1:],right[1:],right[:-1]))
    candidates=np.flatnonzero((residual.min(axis=1)<=eps)&(residual.max(axis=1)>=-eps))
    if len(candidates)>MAX_MARKER_PATCHES:return ()
    pieces=[]
    for i in candidates:
        polygon=np.array(((q[i],lo[i]),(q[i+1],lo[i+1]),
                          (q[i+1],hi[i+1]),(q[i],hi[i])))
        d=residual[i]
        if np.max(np.abs(d))<=eps:
            # The plane contains a whole patch: no unique line at this station.
            if q[i]-eps<=crossing[0]<=q[i+1]+eps:return ()
            continue
        hits=[]
        for j in range(4):
            k=(j+1)%4
            if abs(d[j])<=eps:hits.append(polygon[j])
            if d[j]*d[k]<0:
                hits.append(polygon[j]+d[j]/(d[j]-d[k])*(polygon[k]-polygon[j]))
        if len(hits)<2:continue
        # Duplicate vertices/edges are common when a plane crosses a knot.
        h=np.asarray(hits);dist=np.sum((h[:,None]-h[None,:])**2,axis=-1)
        j,k=np.unravel_index(np.argmax(dist),dist.shape)
        p0,p1=h[j],h[k]
        delta=p1-p0;start,stop=0.,1.
        for axis,bounds in enumerate(((rows[0],rows[-1]),(columns[0],columns[-1]))):
            if abs(delta[axis])<1e-12:
                if not bounds[0]-eps<=p0[axis]<=bounds[1]+eps:stop=-1.;break
            else:
                limits=sorted((bound-p0[axis])/delta[axis] for bound in bounds)
                start=max(start,limits[0]);stop=min(stop,limits[1])
        if stop-start<=1e-10:continue
        endpoints=[p0+start*delta,p0+stop*delta]
        endpoints.sort(key=lambda p:(p[0],p[1]))
        if np.linalg.norm(endpoints[1]-endpoints[0])>eps:pieces.append(endpoints)
    if not pieces:return ()
    # Stitch only adjacent chart endpoints. Other roots on a looping vessel
    # remain separate; never draw a connector across a missing/undefined patch.
    components=[]
    for p0,p1 in pieces:
        if components and np.linalg.norm(components[-1][-1]-p0)<eps:
            components[-1].append(p1)
        elif components and np.linalg.norm(components[-1][0]-p0)<eps and np.linalg.norm(components[-1][-1]-p1)<eps:
            continue  # Same ruling shared by two neighboring patches.
        else:components.append([p0,p1])
    selected=[]
    crossing=np.asarray(crossing)
    for line in components:
        for j,(p0,p1) in enumerate(zip(line,line[1:])):
            delta=p1-p0;t=float(np.clip((crossing-p0)@delta/(delta@delta),0,1))
            if np.linalg.norm(p0+t*delta-crossing)<eps:
                if np.linalg.norm(crossing-p0)>eps and np.linalg.norm(crossing-p1)>eps:
                    line.insert(j+1,crossing)
                selected.append(line);break
    if len(selected)!=1:return ()
    line=np.asarray(selected[0])
    pixels=np.column_stack((np.interp(line[:,0],rows,np.arange(len(rows))),
                            np.interp(line[:,1],columns,np.arange(len(columns)))))
    return tuple(map(tuple,pixels))


def viewing_axes(geometry, angle):
    if not np.isscalar(angle) or isinstance(angle,bool) or not np.isfinite(angle):raise ValueError('Invalid CPR angle')
    _,t,n,b=geometry.at(0.)
    radians=np.deg2rad(float(angle)%360.)
    u=np.cos(radians)*n+np.sin(radians)*b
    return np.asarray((u,t,np.cross(u,t)))


def _grid(low,high,pixel,limit):
    extent=float(high-low)
    if not np.isfinite(extent) or extent<1e-7:
        raise ValueError('Degenerate CPR viewing direction; rotate the reconstruction')
    return np.linspace(low,high,max(2,min(limit,ceil(extent/pixel)+1)))


@dataclass(frozen=True)
class SurfaceMapping:
    mode: str
    geometry: object
    axes: np.ndarray
    rows: np.ndarray
    columns: np.ndarray
    row_arcs: np.ndarray | None = None
    arc_map: np.ndarray | None = None
    depth: np.ndarray | None = None
    ambiguous: np.ndarray | None = None
    owner_low: np.ndarray | None = None
    owner_high: np.ndarray | None = None
    unfolded_q: np.ndarray | None = None

    def pixel(self,position):
        """Visible centerline marker, or None for occluded/unsupported projections."""
        position=float(np.clip(position,0,self.geometry.length_mm))
        center=self.geometry.at(position)[0]
        x=float(np.dot(center-self.geometry.curve[0],self.axes[0]))
        if self.mode=='stretched':
            y=float(np.interp(position,self.geometry.curve_arc_mm,self.unfolded_q))
        else:y=float(np.dot(center-self.geometry.curve[0],self.axes[1]))
        row=float(np.interp(y,self.rows,np.arange(len(self.rows))))
        col=float(np.interp(x,self.columns,np.arange(len(self.columns))))
        if self.mode=='projected':
            i,j=int(round(row)),int(round(col))
            if self.ambiguous[i,j] or not np.isfinite(self.arc_map[i,j]):return None
            tolerance=max(.05,self.geometry.length_mm/len(self.geometry.arc_mm))
            if not self.owner_low[i,j]-tolerance<=position<=self.owner_high[i,j]+tolerance:return None
        return row,col

    def arc_at(self,pixel,clamp=False):
        if pixel is None or not np.isfinite(pixel).all():return None
        row,col=pixel
        if self.mode=='stretched':
            if clamp or 0<=row<=len(self.rows)-1:
                q=float(np.interp(row,np.arange(len(self.rows)),self.rows))
                return float(np.interp(q,self.unfolded_q,self.geometry.curve_arc_mm))
            return None
        if not (0<=row<=len(self.rows)-1 and 0<=col<=len(self.columns)-1):return None
        i,j=int(round(row)),int(round(col))
        if self.ambiguous[i,j] or not np.isfinite(self.arc_map[i,j]):return None
        return float(self.arc_map[i,j])

    def marker_span(self,position,width):
        row,col=self.pixel(position)
        half=width/(2*(self.columns[1]-self.columns[0]))
        return (row,max(0,col-half)),(row,min(len(self.columns)-1,col+half))

    def marker_curve(self,position,width,geometry=None):
        if self.mode!='stretched':return ()
        g=self.geometry
        if not np.isfinite(position) or not 0<=position<=g.length_mm:return ()
        center,tangent,_,_=g.at(position)
        u=self.axes[0];x=(g.curve-g.curve[0])@u
        q=float(np.interp(position,g.curve_arc_mm,self.unfolded_q))
        return parallel_plane_trace(self.unfolded_q,g.curve-x[:,None]*u,u,
            x-width/2,x+width/2,self.rows,self.columns,center,tangent,
            (q,float((center-g.curve[0])@u)))


def stretched_reslice(geometry,dataset,width_mm,pixel_mm,angle):
    width_mm=_positive(width_mm,'Field of view');pixel_mm=_positive(pixel_mm,'Pixel interval')
    axes=viewing_axes(geometry,angle);u=axes[0]
    delta=np.diff(geometry.curve,axis=0);length=np.diff(geometry.curve_arc_mm)
    increments=np.linalg.norm(np.cross(delta,u),axis=1)
    if np.any(increments<1e-4*length):
        raise ValueError('Stretched surface has a tangent parallel to its rulings; rotate the reconstruction')
    q=np.r_[0.,np.cumsum(increments)]
    x=(geometry.curve-geometry.curve[0])@u
    rows=_grid(0,q[-1],pixel_mm,MAX_ROWS)
    columns=_grid(x.min()-width_mm/2,x.max()+width_mm/2,pixel_mm,MAX_COLUMNS)
    arcs=np.interp(rows,q,geometry.curve_arc_mm)
    centers=np.column_stack([np.interp(arcs,geometry.curve_arc_mm,geometry.curve[:,i]) for i in range(3)])
    center_x=(centers-geometry.curve[0])@u
    offsets=columns[None,:]-center_x[:,None]
    locations=centers[:,None]+offsets[...,None]*u
    values=_sample(geometry,dataset,locations)
    outside=np.abs(offsets)>width_mm/2+1e-8
    values=np.where(outside,np.nan,values);values.flags.writeable=False
    locations[outside]=np.nan
    mapping=SurfaceMapping('stretched',geometry,_readonly(axes),_readonly(rows),_readonly(columns),
        row_arcs=_readonly(arcs),unfolded_q=_readonly(q))
    return Reslice(geometry.path,values,_readonly(locations),mapping.rows,mapping.columns,mapping=mapping)


def _covered_pixels(xy, rows, columns):
    """Scan affine barycentric half-planes; allocate only covered scanline spans.

    Padding one column then testing the original inequalities keeps boundary/tie
    semantics identical to the reference box rasterizer, including skinny ribbons.
    The temporary footprint is bounded by the output grid, never a whole volume.
    """
    inverse=np.linalg.inv(np.column_stack((xy[1]-xy[0],xy[2]-xy[0])))
    coefficients=np.vstack((-inverse.sum(axis=0),inverse))
    constants=np.array([1.,0.,0.])-coefficients@xy[0]
    i0=max(0,int(np.searchsorted(rows,xy[:,1].min()-1e-9))-1)
    i1=min(len(rows),int(np.searchsorted(rows,xy[:,1].max()+1e-9))+1)
    yy=rows[i0:i1]
    low=np.full(len(yy),columns[0]);high=np.full(len(yy),columns[-1])
    for (a,b),c in zip(coefficients,constants):
        rhs=-1e-8-b*yy-c
        if a==0:
            high[rhs>0]=-np.inf
        elif a>0:low=np.maximum(low,rhs/a)
        else:high=np.minimum(high,rhs/a)
    starts=np.maximum(0,np.searchsorted(columns,low)-1)
    stops=np.minimum(len(columns),np.searchsorted(columns,high,side='right')+1)
    counts=np.where(high>=low,np.maximum(0,stops-starts),0)
    ri=np.repeat(np.arange(i0,i1),counts)
    if not len(ri):return ri,ri,np.empty((0,3))
    cj=np.concatenate([np.arange(a,a+n) for a,n in zip(starts,counts) if n])
    rel=np.column_stack((columns[cj]-xy[0,0],rows[ri]-xy[0,1]))
    weights=rel@inverse.T
    weights=np.column_stack((1-weights.sum(axis=1),weights))
    inside=(weights>=-1e-8).all(axis=1)
    return ri[inside],cj[inside],weights[inside]


def projected_reslice(geometry,dataset,width_mm,pixel_mm,angle):
    width_mm=_positive(width_mm,'Field of view');pixel_mm=_positive(pixel_mm,'Pixel interval')
    axes=viewing_axes(geometry,angle)
    # Include curve corners, so no triangle shortcuts across a sharp original bend.
    arcs=np.unique(np.r_[geometry.arc_mm,geometry.curve_arc_mm])
    if len(arcs)>4096:
        raise ValueError('Projected surface exceeds the bounded mesh complexity; use a simpler path')
    frames=[geometry.at(s) for s in arcs]
    centers=np.array([f[0] for f in frames]);radians=np.deg2rad(float(angle)%360.)
    directions=np.array([np.cos(radians)*f[2]+np.sin(radians)*f[3] for f in frames])
    vertices=centers[:,None]+np.array([-width_mm/2,0,width_mm/2])[None,:,None]*directions[:,None]
    projected=(vertices-geometry.curve[0])@axes.T
    rows=_grid(projected[...,1].min(),projected[...,1].max(),pixel_mm,MAX_ROWS)
    columns=_grid(projected[...,0].min(),projected[...,0].max(),pixel_mm,MAX_COLUMNS)
    shape=(len(rows),len(columns))
    values=np.full(shape,np.nan,dtype=np.float32);depth=np.full(shape,-np.inf)
    locations=np.full((*shape,3),np.nan);arc_map=np.full(shape,np.nan)
    owner_low=np.full(shape,np.nan);owner_high=np.full(shape,np.nan);ambiguous=np.zeros(shape,bool)
    budget=0
    for index in range(len(arcs)-1):
        check_cancelled()
        for side in range(2):
            for ids in (((index,side),(index+1,side),(index+1,side+1)),
                        ((index,side),(index+1,side+1),(index,side+1))):
                vertices3=np.array([vertices[i,j] for i,j in ids])
                p=np.array([projected[i,j] for i,j in ids]);xy=p[:,:2]
                area=np.linalg.det(np.column_stack((xy[1]-xy[0],xy[2]-xy[0])))
                if abs(area)<1e-10:continue  # Edge-on triangles leave an explicit hole.
                ri,cj,weights=_covered_pixels(xy,rows,columns)
                budget+=len(ri)
                if budget>MAX_CANDIDATES:
                    raise ValueError('Projected surface overlap exceeds the covered-sample budget; rotate or reduce FOV')
                if not len(ri):continue
                points=weights@vertices3
                intensities=_sample(geometry,dataset,points)
                z=weights@p[:,2];s=weights@np.array([arcs[i] for i,j in ids])
                valid=np.isfinite(intensities)
                tie=valid & (np.abs(z-depth[ri,cj])<=1e-7)
                distinct=np.abs(s-arc_map[ri,cj])>max(.05,geometry.length_mm/len(geometry.arc_mm))
                ambiguous[ri[tie & distinct],cj[tie & distinct]]=True
                win=valid & (z>depth[ri,cj]+1e-7)
                a,b=ri[win],cj[win]
                values[a,b]=intensities[win];depth[a,b]=z[win];locations[a,b]=points[win];arc_map[a,b]=s[win]
                owner_low[a,b]=arcs[index];owner_high[a,b]=arcs[index+1];ambiguous[a,b]=False
    if not np.isfinite(values).any():
        raise ValueError('Projected surface is edge-on or outside the source; rotate the reconstruction')
    # All maps are immutable and retained with exactly the winning finite sample.
    for array in (values,depth,arc_map,owner_low,owner_high,ambiguous):array.flags.writeable=False
    mapping=SurfaceMapping('projected',geometry,_readonly(axes),_readonly(rows),_readonly(columns),
        arc_map=arc_map,depth=depth,ambiguous=ambiguous,owner_low=owner_low,owner_high=owner_high)
    return Reslice(geometry.path,values,_readonly(locations),mapping.rows,mapping.columns,mapping=mapping)
