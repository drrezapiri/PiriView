"""Overlay-only path indicators using accepted CPR inverse/visibility maps."""
import numpy as np


def path_indicator(result):
    surface=result.reslice
    if surface.plane is not None:
        rows,columns=surface.values.shape
        return ((((rows-1)/2,(columns-1)/2),),)
    if surface.mapping is None:
        column=(len(surface.column_mm)-1)/2
        return (tuple((float(row),column) for row in range(len(surface.row_mm))),)
    mapping=surface.mapping;g=mapping.geometry
    # Include every curve corner; add subpixel arc intervals for visibility cuts.
    step=max(1e-6,min(result.spacing)/2)
    count=min(2049,max(2,int(np.ceil(g.length_mm/step))+1))
    arcs=np.unique(np.r_[g.curve_arc_mm,np.linspace(0,g.length_mm,count)])
    lines=[];line=[]
    for arc in arcs:
        pixel=mapping.pixel(arc)
        if pixel is None:
            if len(line)>1:lines.append(tuple(line))
            line=[]
        else:
            # Do not join across a projected visibility discontinuity. Large
            # jumps remain disconnected when the bounded arc sampling is coarse.
            if mapping.mode=='projected' and line and np.linalg.norm(np.array(pixel)-line[-1])>2:
                if len(line)>1:lines.append(tuple(line))
                line=[]
            line.append(pixel)
    if len(line)>1:lines.append(tuple(line))
    return tuple(lines)
