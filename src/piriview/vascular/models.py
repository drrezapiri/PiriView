"""Independent case-associated paths in source-image LPS millimetres (no Qt)."""
from dataclasses import asdict, dataclass, field
from math import dist
from .views import VesselView, OrthogonalView
from .interpolation import INTERPOLATING_METHOD, interpolating_points
from .smooth_support import SmoothSupport
from numbers import Real
from uuid import uuid4
from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION, attribution_from_dict
import numpy as np

MAX_POINTS = 4096
MAX_PATHS = 256


def text(value, name, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\x00' in value:
        raise ValueError(f'Invalid vascular {name}')
    return value


def point(value):
    if not isinstance(value, (list, tuple)) or len(value) != 3 or any(
            not isinstance(v, Real) or isinstance(v, (bool, np.bool_)) or not np.isfinite(v) or abs(v) > 1e9 for v in value):
        raise ValueError('Vessel points require three finite physical coordinates')
    return tuple(float(v) for v in value)


@dataclass(frozen=True)
class PathSource:
    image_id: str
    shape: tuple
    origin: tuple
    slice_step: tuple
    row_step: tuple
    column_step: tuple
    frame_uid: str = ''

    def __post_init__(self):
        text(self.image_id, 'image identity', 4096)
        if not isinstance(self.shape, (tuple, list)) or len(self.shape) != 3 or any(
                type(v) is not int or not 1 <= v <= 100000 for v in self.shape):
            raise ValueError('Invalid vascular source shape')
        object.__setattr__(self, 'shape', tuple(self.shape))
        for key in ('origin', 'slice_step', 'row_step', 'column_step'):
            object.__setattr__(self, key, point(getattr(self, key)))
        if not isinstance(self.frame_uid, str) or len(self.frame_uid) > 4096:
            raise ValueError('Invalid vascular source frame')
        basis = np.array([self.slice_step, self.row_step, self.column_step]).T
        if np.linalg.cond(basis) > 1e8:
            raise ValueError('Degenerate vascular image geometry')

    @classmethod
    def from_dataset(cls, dataset):
        g = dataset.mpr_geometry
        if g is None:
            raise ValueError('Vessel paths require a regular physical image volume')
        return cls(dataset.dataset_id, tuple(int(n) for n in dataset.shape), g.origin,
                   g.slice_step, g.row_step, g.column_step, g.frame_of_reference_uid)

    def contains(self, physical):
        voxel = np.linalg.solve(np.array([self.slice_step, self.row_step, self.column_step]).T,
                                np.asarray(physical) - self.origin)
        return bool(np.all(voxel >= -.500001) and np.all(voxel <= np.asarray(self.shape) - .499999))


@dataclass(frozen=True)
class SegmentationOrigin:
    segmentation_id: str
    label_value: int
    label_id: str

    def __post_init__(self):
        text(self.segmentation_id, 'segmentation identity', 4096)
        text(self.label_id, 'label identity', 128)
        if type(self.label_value) is not int or self.label_value == 0:
            raise ValueError('Invalid generating label value')


@dataclass(frozen=True)
class VesselPath:
    path_id: str
    name: str
    case_id: str
    source: PathSource
    points: tuple
    smooth: bool = False
    smoothing_method: str = 'chaikin-v1'
    smoothing_iterations: int = 2
    visible: bool = True
    method: str = 'manual'
    created_by: Attribution = LEGACY_ATTRIBUTION
    smooth_support: SmoothSupport | None = None
    segmentation_origin: SegmentationOrigin | None = None

    def __post_init__(self):
        text(self.path_id, 'path identity', 128)
        text(self.case_id, 'case identity', 128)
        text(self.name, 'path name')
        if not isinstance(self.source, PathSource) or not isinstance(self.points, (tuple, list)) or not 2 <= len(self.points) <= MAX_POINTS:
            raise ValueError('A vessel path requires 2–4096 distinct physical control points')
        points = tuple(point(p) for p in self.points)
        if any(dist(a, b) < .01 for a, b in zip(points, points[1:])):
            raise ValueError('Consecutive vessel points must be at least 0.01 mm apart')
        if any(not self.source.contains(p) for p in points):
            raise ValueError('Vessel control point is outside its source image')
        if (type(self.smooth) is not bool or type(self.visible) is not bool or
                self.smoothing_method not in ('chaikin-v1', INTERPOLATING_METHOD) or type(self.smoothing_iterations) is not int or
                not 1 <= self.smoothing_iterations <= 3 or not isinstance(self.created_by, Attribution)):
            raise ValueError('Unsupported vessel path representation')
        text(self.method, 'generation method', 128)
        if self.segmentation_origin is not None and not isinstance(self.segmentation_origin, SegmentationOrigin):
            raise ValueError('Invalid segmentation generation provenance')
        object.__setattr__(self, 'points', points)
        if self.smooth_support is not None and (not self.smooth or
                not isinstance(self.smooth_support, SmoothSupport) or len(self.smooth_support.anchors) != len(points)):
            raise ValueError('Smooth-path support requires matching smoothed control points')

    @property
    def curve(self):
        if not self.smooth:
            return self.points
        if self.smooth_support is not None:
            return self.smooth_support.curve(self.points)
        if self.smoothing_method == INTERPOLATING_METHOD:
            return interpolating_points(self.points)
        return smooth_points(self.points, self.smoothing_iterations)


def smooth_points(points, iterations=2):
    """Endpoint-preserving Chaikin corner cutting; convex combinations avoid overshoot.

    Physical, irregularly spaced anchors remain unchanged. Two passes produce a
    modest approximating curve, not a validated anatomical centreline.
    """
    p = np.asarray(points, dtype=float)
    for _ in range(iterations):
        if len(p) <= 2:
            break
        q = np.empty((len(p) * 2, 3), dtype=float)
        q[0], q[-1] = p[0], p[-1]
        q[1:-1:2] = .75 * p[:-1] + .25 * p[1:]
        q[2:-1:2] = .25 * p[:-1] + .75 * p[1:]
        p = q
    return tuple(tuple(float(v) for v in row) for row in p)


@dataclass(frozen=True)
class VascularAnnotations:
    case_id: str = field(default_factory=lambda: 'case:' + uuid4().hex)
    paths: tuple[VesselPath, ...] = ()
    schema_version: int = 10
    views: tuple[VesselView, ...] = ()
    orthogonals: tuple[OrthogonalView, ...] = ()

    def __post_init__(self):
        text(self.case_id, 'case identity', 128)
        if type(self.schema_version) is not int or self.schema_version != 10:
            raise ValueError('Unsupported vascular annotation schema')
        if not isinstance(self.paths, (list, tuple)) or len(self.paths) > MAX_PATHS:
            raise ValueError('Too many vessel paths')
        if any(not isinstance(p, VesselPath) or p.case_id != self.case_id for p in self.paths):
            raise ValueError('Vessel path belongs to a different case')
        if len({p.path_id for p in self.paths}) != len(self.paths):
            raise ValueError('Duplicate vessel path identity')
        object.__setattr__(self, 'paths', tuple(self.paths))
        if (not isinstance(self.views,(tuple,list)) or len(self.views)>4
                or any(not isinstance(v,VesselView) for v in self.views)
                or len({v.cell_id for v in self.views})!=len(self.views)):
            raise ValueError('Invalid vascular view collection')
        object.__setattr__(self,'views',tuple(sorted(self.views,key=lambda v:v.cell_id)))
        if (not isinstance(self.orthogonals,(tuple,list)) or len(self.orthogonals)>1024
                or any(not isinstance(v,OrthogonalView) for v in self.orthogonals)
                or len({v.view_id for v in self.orthogonals})!=len(self.orthogonals)):
            raise ValueError('Invalid saved orthogonal collection')
        object.__setattr__(self,'orthogonals',tuple(self.orthogonals))

    def to_dict(self):
        value=asdict(self)
        for key in ('paths','views','orthogonals'):value[key]=list(value[key])
        return value

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value,dict):
            raise ValueError('Invalid vascular annotation collection')
        if value.get('schema_version')==1 and set(value)=={'case_id','paths','schema_version'}:
            value={**value,'schema_version':2,'views':[]}
        if value.get('schema_version')==2:
            value={**value,'schema_version':3,'orthogonals':[]}
            migrated=[]
            from uuid import uuid5, NAMESPACE_URL
            for item in value.get('views',[]):
                try:
                    view=VesselView(**item)
                    if view.kind=='orthogonal':
                        identity=uuid5(NAMESPACE_URL,f'{value["case_id"]}/{view.path_id}/{view.cell_id}').hex
                        saved=OrthogonalView(identity,f'Orthogonal {len(value["orthogonals"])+1}',
                            view.path_id,view.source_id).updated_from(view)
                        value['orthogonals'].append(asdict(saved))
                        item={**item,'orthogonal_id':identity}
                    migrated.append(item)
                except (TypeError,ValueError,KeyError):
                    continue
            value['views']=migrated
        if value.get('schema_version')==3:value={**value,'schema_version':4}
        if value.get('schema_version')==4:
            # VASC-07 always opens Thin, even if unknown slab fields were present.
            value={**value,'schema_version':5,'views':[
                {k:v for k,v in item.items() if k!='slab'} if isinstance(item,dict) else item
                for item in value.get('views',[])]}
        if value.get('schema_version')==5:value={**value,'schema_version':6}
        if value.get('schema_version')==6:value={**value,'schema_version':7,'views':[
            {k:v for k,v in item.items() if k!='recalled_measurement_id'} if isinstance(item,dict) else item
            for item in value.get('views',[])]}
        if value.get('schema_version')==7:value={**value,'schema_version':8}
        if value.get('schema_version')==8:
            paths=value.get('paths')
            if not isinstance(paths,(list,tuple)) or any(not isinstance(p,dict) or p.get('smooth_support') is not None for p in paths):
                raise ValueError('Unexpected smooth-path support in legacy vascular schema')
            value={**value,'schema_version':9,'paths':[{**p,'smooth_support':None} for p in paths]}
        if value.get('schema_version')==9:
            if any(p.get('segmentation_origin') is not None for p in value['paths']):
                raise ValueError('Segmentation provenance requires vascular schema 10')
            value={**value,'schema_version':10,'paths':[{**p,'segmentation_origin':None} for p in value['paths']],
                   'views':[{**v,'show_diameter':False} for v in value['views']]}
        if value.get('schema_version')!=10:
            raise ValueError('Unsupported vascular annotation schema')
        if set(value) != {'case_id','paths','schema_version','views','orthogonals'}:
            raise ValueError('Invalid vascular annotation collection')
        if not isinstance(value['views'],(list,tuple)) or len(value['views'])>4:
            raise ValueError('Invalid vascular view collection')
        if not isinstance(value['paths'], (list,tuple)) or len(value['paths']) > MAX_PATHS:
            raise ValueError('Invalid vascular path list')
        paths = []
        try:
            for item in value['paths']:
                if not isinstance(item, dict) or set(item) != set(VesselPath.__dataclass_fields__):
                    raise ValueError('Invalid vessel path fields')
                paths.append(VesselPath(**{**item, 'source': PathSource(**item['source']),
                                          'created_by': attribution_from_dict(item['created_by']),
                                          'segmentation_origin': SegmentationOrigin(**item['segmentation_origin']) if item['segmentation_origin'] is not None else None,
                                          'smooth_support': SmoothSupport.from_dict(item['smooth_support'])
                                              if item['smooth_support'] is not None else None}))
            views=[]
            for item in value['views']:
                try:
                    # A malformed optional slab must not discard an otherwise valid cell.
                    if isinstance(item,dict) and type(item.get('show_pathline',True)) is not bool:
                        item={k:v for k,v in item.items() if k!='show_pathline'}
                    if isinstance(item,dict) and item.get('recalled_measurement_id') is not None and (item.get('kind')=='projected' or not isinstance(item['recalled_measurement_id'],str) or not 1 <= len(item['recalled_measurement_id']) <= 128):
                        item={k:v for k,v in item.items() if k!='recalled_measurement_id'}
                    if isinstance(item,dict) and 'slab' in item:
                        from .slab import SlabSettings
                        try:SlabSettings(**item['slab'])
                        except (TypeError,ValueError):item={k:v for k,v in item.items() if k!='slab'}
                    view=VesselView(**item)
                    if not any(v.cell_id==view.cell_id for v in views):views.append(view)
                except (TypeError,ValueError):
                    continue  # Optional invalid derived views cannot block ordinary viewing.
            orthogonals=[]
            if not isinstance(value['orthogonals'],(list,tuple)) or len(value['orthogonals'])>1024:
                raise ValueError('Invalid saved orthogonal collection')
            for item in value['orthogonals']:
                try:
                    saved=OrthogonalView(**item)
                    if not any(o.view_id==saved.view_id for o in orthogonals):orthogonals.append(saved)
                except (TypeError,ValueError):continue
            return cls(value['case_id'],tuple(paths),10,tuple(views),tuple(orthogonals))
        except (TypeError, KeyError) as error:
            raise ValueError(f'Invalid vessel path data: {error}') from error
