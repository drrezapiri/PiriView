"""Bounded CPR requests and deterministic source-bound reconstruction, no Qt."""
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from time import perf_counter
from piriview.core.cancellation import check_cancelled, ComputationCancelled
from math import ceil
from functools import lru_cache
import numpy as np
from .cpr import arc_length_mm, parameterize_path, straightened_reslice, orthogonal_reslice
from .models import PathSource, VesselPath
from .surfaces import stretched_reslice, projected_reslice
from .views import VesselView
from .slab import effective_slab, composite_slab
from piriview.rendering.window_level import default_window_level


@lru_cache(maxsize=16)
def stretched_coverage(path,angle):
    """Largest symmetric field reaching acquired coverage along actual rulings.

    Intersect lines through the represented path with the affine source box in
    voxel coordinates. The farther supported side sets the symmetric half-width;
    the opposite side may remain honestly undefined. Cache geometry only.
    """
    from .cpr import path_curve,initial_frame
    source=path.source
    curve,arcs=path_curve(path)
    _,normal,binormal=initial_frame(curve)
    a=np.deg2rad(float(angle)%360.)
    u=np.cos(a)*normal+np.sin(a)*binormal
    stations=np.linspace(0.,arcs[-1],768)
    centers=np.column_stack([np.interp(stations,arcs,curve[:,i]) for i in range(3)])
    return ruling_coverage(source,np.vstack((curve,centers)),u)


def ruling_coverage(source,centers,u):
    inverse=np.linalg.inv(np.asarray((source.slice_step,source.row_step,source.column_step)).T)
    centers=(np.asarray(centers)-source.origin)@inverse.T
    rates=inverse@u
    low=np.full(len(centers),-np.inf);high=np.full(len(centers),np.inf)
    for axis,rate in enumerate(rates):
        if abs(rate)<1e-12:
            valid=(centers[:,axis]>=0)&(centers[:,axis]<=source.shape[axis]-1)
            low[~valid]=np.inf;high[~valid]=-np.inf
        else:
            a=-centers[:,axis]/rate;b=(source.shape[axis]-1-centers[:,axis])/rate
            low=np.maximum(low,np.minimum(a,b));high=np.minimum(high,np.maximum(a,b))
    valid=(low<=high)&np.isfinite(low)&np.isfinite(high)
    if not np.any(valid):raise ValueError('Stretched rulings have no source coverage')
    return float(2*max(np.max(np.abs(low[valid])),np.max(np.abs(high[valid]))))


def fov_limits(source,view=None,path=None,surface=None):
    spacing=np.linalg.norm([source.slice_step,source.row_step,source.column_step],axis=1)
    shortest=float(np.min(np.asarray(source.shape)*spacing))
    upper=max(float(spacing.min()),min(160.,shortest))
    lower=min(upper,max(1.,4*float(spacing.min())))
    automatic=float(np.clip(.15*shortest,lower,upper))
    if path is not None and getattr(view,'kind',None)=='stretched':
        if surface is not None:
            centers=np.asarray(surface.anchors)+(np.asarray(surface.lower)+surface.upper)[:,None]/2*np.asarray(surface.rulings)
            upper=max(lower,ruling_coverage(source,centers,np.asarray(surface.rulings[0])))
        else:upper=max(lower,stretched_coverage(path,view.rotation_deg))
        automatic=min(automatic,upper)
    return lower,upper,automatic


def effective_fov(view,source,path=None,surface=None):
    if view.fov_mm is None:return fov_limits(source)[2]
    lower,upper,automatic=fov_limits(source,view,path,surface)
    return automatic if view.fov_mm is None else float(np.clip(view.fov_mm,lower,upper))


def plane_fov_mm(plane):
    """Physical sampling extent, distinct from the infinite plane's support."""
    return float(np.max((np.asarray(plane.shape)-1)*np.linalg.norm([plane.row_step,plane.column_step],axis=1)))


def plane_at_fov(plane,fov,native):
    """Regrid a recalled plane about its captured centre; never edit the record.

    Preserve its axes/aspect, with the same native-spacing/256-interval bound as
    ordinary orthogonals. An unchanged field keeps the exact recorded grid.
    """
    original=plane_fov_mm(plane)
    if abs(original-fov)<1e-8:return plane
    spans=(np.asarray(plane.shape)-1)*np.linalg.norm([plane.row_step,plane.column_step],axis=1)
    if np.any(spans<=0):raise ValueError('Saved measurement sampling field is degenerate')
    spans=spans*(fov/original)
    counts=np.array([max(2,min(256,2*ceil(span/(2*native)))) for span in spans])
    axes=np.array([plane.row_step,plane.column_step]);axes/=np.linalg.norm(axes,axis=1)[:,None]
    steps=axes*(spans/counts)[:,None]
    centre=plane.geometry.patient_point(*((np.asarray(plane.shape)-1)/2))
    origin=np.asarray(centre)-np.sum(steps*(counts/2)[:,None],axis=0)
    from piriview.measurements.models import MeasurementPlane
    return MeasurementPlane(*(tuple(float(v) for v in vector) for vector in (origin,*steps)),
                            tuple(int(n+1) for n in counts))


@dataclass(frozen=True)
class ReconstructionRequest:
    case_id: str
    view: VesselView
    path: VesselPath
    dataset: object = field(compare=False,repr=False)
    plane: object | None = None
    surface: object | None = None
    display_stride: int = 1

    def __post_init__(self):
        if type(self.display_stride) is not int or not 1 <= self.display_stride <= 4:
            raise ValueError("Display stride must be between one and four")

    @property
    def geometry_key(self):
        p=self.path
        if self.plane is not None or self.surface is not None:return p.path_id,p.source,"saved-sampling"
        return p.path_id,p.source,p.points,p.smooth,p.smoothing_method,p.smoothing_iterations,p.smooth_support

    @property
    def key(self):
        v=self.view
        return (self.case_id,v.cell_id,self.dataset.dataset_id,id(self.dataset.volume),self.geometry_key,
                v.kind,effective_fov(v,self.path.source,self.path,self.surface),v.position_mm if v.kind=='orthogonal' else v.rotation_deg,
                *effective_slab(v,self.path.source),self.plane,self.surface)


@dataclass(frozen=True)
class Reconstruction:
    reslice: object
    spacing: tuple
    length_mm: float
    position_mm: float
    fov_mm: float
    default_window: tuple
    invert: bool = False
    geometry: object | None = None
    preview: bool = False
    computation_ms: float = 0.
    density_limited: bool = False
    sampling_token: object = field(default_factory=object, compare=False, repr=False)


class Reconstructor:
    """One worker-owned bounded geometry cache. No source arrays are copied/cached."""
    def __init__(self):
        self.geometries=OrderedDict()
        self.windows=OrderedDict()
        self.case_id=None

    def __call__(self, requests):
        outputs=[]
        for request in requests:
            check_cancelled()
            try:
                outputs.append((request,self.calculate(request),''))
            except ComputationCancelled:
                raise
            except Exception as error:
                outputs.append((request,None,str(error)))
        return outputs

    def calculate(self,request):
        started=perf_counter()
        check_cancelled()
        path,view,data=request.path,request.view,request.dataset
        if data.mpr_geometry is None or PathSource.from_dataset(data)!=path.source or view.source_id!=path.source.image_id:
            raise ValueError('CPR source image or physical geometry is incompatible')
        if request.case_id!=self.case_id:
            self.geometries.clear();self.windows.clear();self.case_id=request.case_id
        key=request.geometry_key
        if key not in self.geometries:
            length=arc_length_mm(path)
            native=min(data.mpr_geometry.spacing)
            intervals=max(1,min(767,ceil(length/native)))
            self.geometries[key]=parameterize_path(path,length/intervals)
            while len(self.geometries)>4:self.geometries.popitem(last=False)
        geometry=self.geometries[key]
        self.geometries.move_to_end(key)
        fov=effective_fov(view,path.source,path,request.surface)
        native=min(data.mpr_geometry.spacing)
        intervals=max(2,min(256,2*ceil(fov/(2*native))))
        stride=request.display_stride if (view.kind in ('straightened','stretched') and
            effective_slab(view,path.source)[0]=='thin' and request.plane is None and request.surface is None) else 1
        pixel=fov/max(2,2*ceil(intervals/(2*stride)))
        full_geometry=geometry
        if stride>1 and view.kind=='straightened':
            # Uniform physical stations on the exact unchanged transported
            # surface. Cache only small frame arrays in the existing LRU.
            display_key=(key,stride)
            if display_key not in self.geometries:
                arcs=np.linspace(0,geometry.length_mm,max(2,ceil((len(geometry.arc_mm)-1)/stride)+1))
                frames=np.asarray([geometry.at(s) for s in arcs])
                arcs.flags.writeable=False;frames.flags.writeable=False
                self.geometries[display_key]=replace(geometry,arc_mm=arcs,
                    centers=frames[:,0],tangents=frames[:,1],normals=frames[:,2],binormals=frames[:,3])
                while len(self.geometries)>4:self.geometries.popitem(last=False)
            geometry=self.geometries[display_key]
            self.geometries.move_to_end(display_key)
        position=float(np.clip(view.position_mm,0,geometry.length_mm))
        if request.surface is not None:
            from .surface_measurements import reconstruct
            result=reconstruct(request.surface,view,path,data,fov)
            spacing=(float(result.row_mm[1]-result.row_mm[0]),float(result.column_mm[1]-result.column_mm[0]))
        elif request.plane is not None:
            from piriview.measurements.recall import sample_saved_plane
            from .cpr import Reslice, _readonly
            plane = plane_at_fov(request.plane,fov,native)
            values = sample_saved_plane(data, plane)
            y, x = np.indices(plane.shape)
            points = (np.asarray(plane.origin) + y[...,None]*plane.row_step + x[...,None]*plane.column_step)
            dy, dx = (float(np.linalg.norm(step)) for step in (plane.row_step, plane.column_step))
            rows = (np.arange(plane.shape[0])-(plane.shape[0]-1)/2)*dy
            columns = (np.arange(plane.shape[1])-(plane.shape[1]-1)/2)*dx
            result = Reslice(path, values, _readonly(points), _readonly(rows), _readonly(columns), plane.geometry, position)
            spacing = dy, dx
            fov = max((plane.shape[0]-1)*dy, (plane.shape[1]-1)*dx)
        elif view.kind=='straightened':
            result=straightened_reslice(geometry,data,fov,pixel,view.rotation_deg)
            spacing=(geometry.length_mm/(len(geometry.arc_mm)-1),float(result.column_mm[1]-result.column_mm[0]))
        elif view.kind in ('stretched','projected'):
            method=stretched_reslice if view.kind=='stretched' else projected_reslice
            if view.kind=='stretched' and fov>160.:
                # Keep native requested longitudinal density; both actual axes
                # remain independently bounded by the established sheet limits.
                result=method(geometry,data,fov,native*stride,view.rotation_deg)
            else:result=method(geometry,data,fov,pixel,view.rotation_deg)
            spacing=(float(result.row_mm[1]-result.row_mm[0]),float(result.column_mm[1]-result.column_mm[0]))
        else:
            result=orthogonal_reslice(geometry,data,position,(fov,fov),(pixel,pixel))
            spacing=(float(result.row_mm[1]-result.row_mm[0]),float(result.column_mm[1]-result.column_mm[0]))
        slab_mode, thickness = effective_slab(view,path.source)
        if slab_mode != 'thin':result=composite_slab(result,geometry,data,slab_mode,thickness)
        window_key=(data.dataset_id,id(data.volume))
        if window_key not in self.windows:
            self.windows[window_key]=default_window_level(data.volume,preferred_center=data.window_center,preferred_width=data.window_width)
            while len(self.windows)>4:self.windows.popitem(last=False)
        check_cancelled()
        return Reconstruction(result,spacing,geometry.length_mm,position,fov,self.windows[window_key],data.photometric_interpretation=='MONOCHROME1',full_geometry,stride>1,1000*(perf_counter()-started),view.kind=="stretched" and max(spacing)>native*1.001)
