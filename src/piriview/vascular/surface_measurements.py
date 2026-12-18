"""VASC construction/recall of the shared calibrated ruled-surface context."""
from dataclasses import replace
from math import ceil
import numpy as np
from piriview.measurements.models import MeasurementPlane
from piriview.measurements.surface import MeasurementSurface
from .slab import effective_slab
from .cpr import Reslice,_readonly


def chart_plane(rows,columns):
    return MeasurementPlane((float(rows[0]),float(columns[0]),0.),
        (float(rows[1]-rows[0]),0.,0.),(0.,float(columns[1]-columns[0]),0.),(len(rows),len(columns)))


def snapshot(result,view,source):
    if getattr(result,'preview',False):
        raise ValueError('Wait for full-quality reconstruction before capturing a measurement surface')
    r=result.reslice
    if r.surface_context is not None:return r.surface_context
    if view.kind not in ('straightened','stretched'):raise ValueError('This CPR has no supported measurement surface')
    if view.kind=='straightened':
        rows=r.row_mm
        b=(r.points_lps[:,-1]-r.points_lps[:,0])/(r.column_mm[-1]-r.column_mm[0])
        a=r.points_lps[:,0]-r.column_mm[0]*b
        centre=np.zeros(len(rows));positions=rows
    else:
        mapping=r.mapping;g=mapping.geometry;rows=mapping.unfolded_q
        b=np.broadcast_to(mapping.axes[0],g.curve.shape)
        centre=(g.curve-g.curve[0])@mapping.axes[0]
        a=g.curve-centre[:,None]*b;positions=g.curve_arc_mm
    mode,thickness=effective_slab(view,source)
    return MeasurementSurface(view.kind,tuple(rows),tuple(map(tuple,a)),tuple(map(tuple,b)),
        tuple(centre-result.fov_mm/2),tuple(centre+result.fov_mm/2),tuple(positions),
        chart_plane(r.row_mm,r.column_mm),view.rotation_deg,result.fov_mm,mode,thickness)


def at_fov(surface,fov,native):
    if abs(surface.fov_mm-fov)<1e-8:return surface
    centre=(np.asarray(surface.lower)+surface.upper)/2
    lower,upper=centre-fov/2,centre+fov/2
    count=max(2,min(383,ceil((upper.max()-lower.min())/native)))+1
    q=np.linspace(surface.chart.origin[0],surface.stations[-1],surface.chart.shape[0])
    x=np.linspace(lower.min(),upper.max(),count)
    return replace(surface,lower=tuple(lower),upper=tuple(upper),chart=chart_plane(q,x),fov_mm=fov)


class SavedSurfaceMapping:
    def __init__(self,surface):self.surface=surface;self.mode=surface.representation
    def pixel(self,position):
        s=self.surface;q=float(np.interp(position,s.path_positions,s.stations))
        x=float(np.interp(q,s.stations,(np.asarray(s.lower)+s.upper)/2))
        return s.chart.geometry.pixel_coordinates((q,x,0.))[:2]
    def arc_at(self,pixel,clamp=False):
        if pixel is None:return None
        q=self.surface.chart.geometry.patient_point(*pixel)[0]
        return float(np.interp(q,self.surface.stations,self.surface.path_positions))
    def marker_span(self,position,width):
        row,col=self.pixel(position);half=width/(2*self.surface.chart.column_step[1])
        return (row,max(0.,col-half)),(row,min(self.surface.chart.shape[1]-1,col+half))

    def marker_curve(self,position,width,geometry=None):
        # Keep recalled annotations on their captured sheet. A compatible current
        # path supplies the actual saved orthogonal plane, never a replacement sheet.
        from .surfaces import parallel_plane_trace
        if self.mode!='stretched' or geometry is None:return ()
        if not np.isfinite(position) or not 0<=position<=geometry.length_mm:return ()
        s=self.surface;u=np.asarray(s.rulings[0])
        if not np.allclose(s.rulings,u[None,:],atol=1e-10,rtol=0):return ()
        center,tangent,_,_=geometry.at(position)
        q=float(np.interp(position,s.path_positions,s.stations))
        x=float(np.interp(q,s.stations,(np.asarray(s.lower)+s.upper)/2))
        if np.linalg.norm(s.world((q,x))-center)>1e-6:return ()
        rows=s.chart.origin[0]+np.arange(s.chart.shape[0])*s.chart.row_step[0]
        cols=s.chart.origin[1]+np.arange(s.chart.shape[1])*s.chart.column_step[1]
        return parallel_plane_trace(s.stations,s.anchors,u,s.lower,s.upper,rows,cols,
                                   center,tangent,(q,x))


def reconstruct(surface,view,path,dataset,fov):
    from piriview.imaging.resampling import sample_points
    surface=at_fov(surface,fov,min(dataset.mpr_geometry.spacing))
    plane=surface.chart;y,x=np.indices(plane.shape)
    q=plane.origin[0]+y*plane.row_step[0];u=plane.origin[1]+x*plane.column_step[1]
    coords=np.stack((q,u),axis=-1);points=surface.world(coords,False)
    valid=surface.footprint(coords)
    values=sample_points(dataset.volume,dataset.mpr_geometry,points)
    values=np.where(valid,values,np.nan);points=np.where(valid[...,None],points,np.nan)
    rows=q[:,0];columns=u[0]
    return Reslice(path,_readonly(values),_readonly(points),_readonly(rows),_readonly(columns),
        mapping=SavedSurfaceMapping(surface),surface_context=surface)


class PathSurfaceAdapter:
    """Editing access to the accepted immutable sampling sheet, never a new CPR.

    Ordered arc correspondence seeds a local inverse on this sheet. Strict mode
    rejects off-sheet anchors, singular patches and multiple physical branches.
    Non-strict projection is ONLY for temporary overlay previews, never edits.
    """
    def __init__(self, result, view, source):
        self.surface = snapshot(result,view,source)
        self.tolerance = max(1e-5,min(.05,min(result.spacing)*.1))

    def chart_at_pixel(self, pixel):
        pixel = np.asarray(pixel,dtype=float)
        if pixel.shape != (2,) or not np.isfinite(pixel).all():
            raise ValueError('Invalid CPR pointer position')
        p = self.surface.chart.geometry.patient_point(*pixel)
        chart = np.asarray(p[:2])
        s = self.surface
        # A boundary marker is addressed through integer device pixels. Accept
        # half an output pixel of rounding at the finite sheet edge, then clamp
        # to that same edge; never extend the reconstruction surface.
        if not np.isfinite(chart).all():raise ValueError('Invalid CPR pointer position')
        q = float(np.clip(chart[0],s.stations[0],s.stations[-1]))
        x = float(np.clip(chart[1],np.interp(q,s.stations,s.lower),np.interp(q,s.stations,s.upper)))
        if abs(q-chart[0]) > .51*s.chart.row_step[0] or abs(x-chart[1]) > .51*s.chart.column_step[1]:
            raise ValueError('Drag inside the finite CPR surface')
        chart = np.array((q,x))
        if not s.footprint(chart):raise ValueError('Drag inside the finite CPR surface')
        self.surface.jacobian(chart)
        return chart

    def pixel(self, chart):
        return self.surface.chart.geometry.pixel_coordinates((*chart,0.))[:2]

    def inverse(self, world, arc, strict=True):
        s = self.surface
        q = float(np.interp(arc,s.path_positions,s.stations))
        x = float(np.interp(q,s.stations,(np.asarray(s.lower)+s.upper)/2))
        chart = np.array((q,x));world = np.asarray(world)
        for _ in range(8):
            dq,dx = s.derivatives(chart,False)
            residual = world-s.world(chart,False)
            jac = np.column_stack((dq,dx))
            if np.linalg.matrix_rank(jac) < 2:
                if strict:raise ValueError('Ambiguous CPR surface; edit this point in an original CT view')
                break
            step = np.linalg.lstsq(jac,residual,rcond=None)[0]
            chart += step
            chart[0] = np.clip(chart[0],s.stations[0],s.stations[-1])
            if np.linalg.norm(step)<1e-8:break
        if strict:
            if not s.footprint(chart) or np.linalg.norm(s.world(chart,False)-world)>self.tolerance:
                raise ValueError('Point is off this CPR surface; edit it in an original CT view')
            s.jacobian(chart)
            if self.multiple_correspondences(world,chart):
                raise ValueError('Ambiguous CPR correspondence; edit this point in an original CT view')
        return chart

    def multiple_correspondences(self, world, chart):
        """Search continuous ruled patches, including crossings between knots.

        Bilinear-patch bounding boxes cull distant patches. Local constrained
        least squares then tests each remaining branch in the very same physical
        sheet, rather than just looking for nearby sampled centerline knots.
        """
        s = self.surface
        a,b = np.asarray(s.anchors),np.asarray(s.rulings)
        lo = np.minimum(s.lower[:-1],s.lower[1:]);hi = np.maximum(s.upper[:-1],s.upper[1:])
        corners = np.stack((a[:-1]+lo[:,None]*b[:-1],a[1:]+lo[:,None]*b[1:],
                            a[:-1]+hi[:,None]*b[:-1],a[1:]+hi[:,None]*b[1:]))
        candidates = np.flatnonzero(np.all(world>=corners.min(axis=0)-self.tolerance,axis=1)&
                                    np.all(world<=corners.max(axis=0)+self.tolerance,axis=1))
        for i in candidates:
            da,db = a[i+1]-a[i],b[i+1]-b[i]
            t = .5;basis = b[i]+t*db
            x = float((world-a[i]-t*da)@basis/(basis@basis))
            for _ in range(10):
                basis = b[i]+t*db
                jac = np.column_stack((da+x*db,basis))
                residual = world-(a[i]+t*da+x*basis)
                if np.linalg.matrix_rank(jac)<2:
                    if np.linalg.norm(residual)<self.tolerance:return True
                    break
                delta = np.linalg.lstsq(jac,residual,rcond=None)[0]
                t = float(np.clip(t+delta[0],0,1));x = float(np.clip(x+delta[1],lo[i],hi[i]))
                if np.linalg.norm(delta)<1e-8:break
            q = s.stations[i]+t*(s.stations[i+1]-s.stations[i])
            location = np.array((q,x))
            if (abs(q-chart[0])>max(1e-4,4*self.tolerance) and s.footprint(location) and
                    np.linalg.norm(s.world(location)-world)<self.tolerance):return True
        return False

    def displacement(self, original, start_chart, start_pixel, current_pixel):
        start = self.chart_at_pixel(start_pixel);current = self.chart_at_pixel(current_pixel)
        if np.array_equal(start_pixel,current_pixel):return np.zeros(3)
        chart = start_chart+(current-start)
        self.surface.jacobian(chart)
        return self.surface.world(chart)-np.asarray(original)
