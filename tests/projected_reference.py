"""Frozen dev173 box-raster oracle; small-case correctness comparison only."""
import numpy as np
from piriview.vascular.cpr import Reslice, _readonly, _sample, _positive
from piriview.vascular.surfaces import viewing_axes, _grid, SurfaceMapping, MAX_ROWS, MAX_COLUMNS, MAX_CANDIDATES

def reference_projected(geometry,dataset,width_mm,pixel_mm,angle):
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
        for side in range(2):
            for ids in (((index,side),(index+1,side),(index+1,side+1)),
                        ((index,side),(index+1,side+1),(index,side+1))):
                vertices3=np.array([vertices[i,j] for i,j in ids])
                p=np.array([projected[i,j] for i,j in ids]);xy=p[:,:2]
                area=np.linalg.det(np.column_stack((xy[1]-xy[0],xy[2]-xy[0])))
                if abs(area)<1e-10:continue  # Edge-on triangles leave an explicit hole.
                j0=max(0,int(np.searchsorted(columns,xy[:,0].min()-1e-9))-1)
                j1=min(len(columns),int(np.searchsorted(columns,xy[:,0].max()+1e-9))+1)
                i0=max(0,int(np.searchsorted(rows,xy[:,1].min()-1e-9))-1)
                i1=min(len(rows),int(np.searchsorted(rows,xy[:,1].max()+1e-9))+1)
                budget+=(j1-j0)*(i1-i0)
                if budget>MAX_CANDIDATES:
                    raise ValueError('Projected surface overlap exceeds the sampling budget; rotate or reduce FOV')
                xx,yy=np.meshgrid(columns[j0:j1],rows[i0:i1])
                rel=np.stack((xx-xy[0,0],yy-xy[0,1]),axis=-1)
                inverse=np.linalg.inv(np.column_stack((xy[1]-xy[0],xy[2]-xy[0])))
                weights=rel@inverse.T
                weights=np.concatenate((1-weights.sum(axis=-1,keepdims=True),weights),axis=-1)
                inside=(weights>=-1e-8).all(axis=-1)
                ri,cj=np.nonzero(inside)
                if not len(ri):continue
                weights=weights[inside];ri+=i0;cj+=j0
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
