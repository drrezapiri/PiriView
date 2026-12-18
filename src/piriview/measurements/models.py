"""Immutable shared annotations: LPS planes or an explicit calibrated surface chart.

With a surface, points/plane are its stable chart coordinates. physical_points
maps controls to source LPS; planar extraction must never interpret the chart as
patient geometry. Both contexts share identity, gesture, rendering and history.
"""
from dataclasses import dataclass
from math import dist
import numpy as np
from piriview.imaging.geometry import PlaneGeometry
from piriview.core.oblique import ObliqueStack
from piriview.core.slab import SlabSettings
from piriview.core.display import PetDisplay, PetColormap
from piriview.core.roi import RoiAssistance
from piriview.core.fusion import FusionDisplay
from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION


def point3(value):
    if (not isinstance(value, (tuple, list)) or len(value) != 3
            or any(type(v) not in (int, float) or not np.isfinite(v) or abs(v) > 1e9 for v in value)):
        raise ValueError("Measurement coordinates must be three finite numbers")
    return tuple(float(v) for v in value)


@dataclass(frozen=True)
class MeasurementPlane:
    origin: tuple[float, float, float]
    row_step: tuple[float, float, float]
    column_step: tuple[float, float, float]
    shape: tuple[int, int]

    def __post_init__(self):
        for field in ("origin", "row_step", "column_step"):
            object.__setattr__(self, field, point3(getattr(self, field)))
        if (not isinstance(self.shape, (tuple, list)) or len(self.shape) != 2
                or any(type(v) is not int or not 1 <= v <= 100000 for v in self.shape)):
            raise ValueError("Invalid measurement plane shape")
        object.__setattr__(self, "shape", tuple(self.shape))
        row, column = np.asarray(self.row_step), np.asarray(self.column_step)
        lengths = np.linalg.norm(row), np.linalg.norm(column)
        if min(lengths) < 1e-8 or np.linalg.norm(np.cross(row / lengths[0], column / lengths[1])) < 1e-6:
            raise ValueError("Measurement requires nondegenerate physical geometry")

    @property
    def geometry(self):
        return PlaneGeometry(self.origin, self.row_step, self.column_step)

    @property
    def normal(self):
        cross = np.cross(self.row_step, self.column_step)
        return cross / np.linalg.norm(cross)

    def coplanar(self, other):
        return (abs(float(np.dot(self.normal, other.normal))) > 1 - 1e-8
                and abs(float(np.dot(np.asarray(other.origin) - self.origin, self.normal))) <= 1e-4)

    @classmethod
    def from_geometry(cls, geometry, shape):
        return cls(*(tuple(float(v) for v in vector) for vector in
                     (geometry.origin, geometry.row_step, geometry.column_step)), tuple(int(v) for v in shape))


@dataclass(frozen=True)
class MeasurementAssociation:
    """Optional domain ownership; geometry/results remain on the shared annotation."""
    namespace: str
    case_id: str
    owner_id: str
    geometry_fingerprint: str
    position_mm: float

    def __post_init__(self):
        for name in ('namespace', 'case_id', 'owner_id', 'geometry_fingerprint'):
            value = getattr(self, name)
            if not isinstance(value, str) or not value or len(value) > 256:
                raise ValueError('Invalid measurement association')
        if type(self.position_mm) not in (int, float) or not np.isfinite(self.position_mm) or self.position_mm < 0:
            raise ValueError('Invalid associated physical position')


@dataclass(frozen=True)
class MeasurementDisplay:
    """Display conditions at geometry commit; separate from live Nav2 state."""
    window_center: float | None = None
    window_width: float | None = None
    slab_mode: str = "Off"
    slab_thickness_mm: float = 10.
    pet_min: float | None = None
    pet_max: float | None = None
    pet_colormap: str = "Hot"

    def __post_init__(self):
        for key in ("window_center", "window_width", "pet_min", "pet_max"):
            value = getattr(self, key)
            if value is not None and (type(value) not in (int, float) or not np.isfinite(value)):
                raise ValueError("Invalid measurement display value")
        if (self.window_center is None) != (self.window_width is None) or self.window_width is not None and self.window_width <= 0:
            raise ValueError("Invalid measurement window/level")
        SlabSettings(self.slab_mode, self.slab_thickness_mm)
        PetColormap(self.pet_colormap)
        if (self.pet_min is None) != (self.pet_max is None):
            raise ValueError("Incomplete measurement overlay range")
        if self.pet_min is not None:
            PetDisplay(self.pet_min, self.pet_max, self.pet_colormap)

    @classmethod
    def from_context(cls, context):
        return cls(**{key: context[key] for key in cls.__dataclass_fields__ if key in context})


@dataclass(frozen=True)
class MeasurementFusion:
    dataset_id: str
    overlay_source_id: str
    display: FusionDisplay = FusionDisplay()

    def __post_init__(self):
        if any(not isinstance(v, str) or not v.strip() or len(v) > 4096
               for v in (self.dataset_id, self.overlay_source_id)) or not isinstance(self.display, FusionDisplay):
            raise ValueError("Invalid measurement fusion reference")


@dataclass(frozen=True)
class MeasurementView:
    """Historical plane recall data, never an authority for the current cell."""
    orientation: str
    slice_index: int
    oblique: ObliqueStack | None = None
    display: MeasurementDisplay | None = None
    fusion: MeasurementFusion | None = None
    plane: MeasurementPlane | None = None

    def __post_init__(self):
        if self.orientation not in ("axial", "coronal", "sagittal", "oblique", "plane"):
            raise ValueError("Invalid measurement view orientation")
        if type(self.slice_index) is not int or not 0 <= self.slice_index < 100000:
            raise ValueError("Invalid measurement slice")
        if (self.orientation == 'plane') != isinstance(self.plane, MeasurementPlane):
            raise ValueError('A derived sampling view requires its physical plane')
        if self.orientation == 'plane' and (self.oblique is not None or self.fusion is not None or self.slice_index != 0):
            raise ValueError('Invalid derived-plane sampling view')
        if self.orientation == "oblique":
            if not isinstance(self.oblique, ObliqueStack) or self.slice_index >= self.oblique.count:
                raise ValueError("Measurement recall requires a valid oblique stack")
        elif self.oblique is not None:
            raise ValueError("Native measurement recall cannot contain an oblique stack")
        if self.display is not None and not isinstance(self.display, MeasurementDisplay):
            raise ValueError("Invalid measurement display snapshot")
        if self.fusion is not None and not isinstance(self.fusion, MeasurementFusion):
            raise ValueError("Invalid measurement fusion snapshot")


@dataclass(frozen=True)
class DistanceAnnotation:
    annotation_id: str
    source_id: str
    name: str
    plane: MeasurementPlane
    points: tuple[tuple[float, float, float], tuple[float, float, float]]
    label_position: tuple[float, float, float] | None = None
    note: str = ""
    view: MeasurementView | None = None
    created_by: Attribution = LEGACY_ATTRIBUTION
    association: MeasurementAssociation | None = None
    visible: bool = True
    surface: object | None = None

    def __post_init__(self):
        validate_annotation(self)
        if len(self.points) != 2 or self.length_mm < 1e-6:
            raise ValueError("Distance endpoints must be distinct and lie on their physical plane")

    @property
    def length_mm(self):
        return self.surface.trace(self.points) if self.surface is not None else dist(*self.points)

    @property
    def physical_points(self):
        return self.surface.world(self.points) if self.surface is not None else self.points

    @property
    def kind(self):
        return "distance"


def validate_annotation(self):
    """Common physical identity/text contract for rulers, ROIs and graphics."""
    for field, limit in (("annotation_id", 128), ("source_id", 4096), ("name", 160)):
        value = getattr(self, field)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError("Invalid measurement identity or name")
    if not isinstance(self.plane, MeasurementPlane) or not isinstance(self.points, (tuple, list)) or not self.points:
        raise ValueError("Annotation requires a plane and physical points")
    object.__setattr__(self, "points", tuple(point3(p) for p in self.points))
    if any(self.plane.geometry.pixel_coordinates(p)[2] > 1e-4 for p in self.points):
        raise ValueError("Annotation points must lie on their physical plane")
    if self.label_position is not None:
        object.__setattr__(self, "label_position", point3(self.label_position))
        if self.plane.geometry.pixel_coordinates(self.label_position)[2] > 1e-4:
            raise ValueError("Measurement label must lie on its physical plane")
    if not isinstance(self.note, str) or len(self.note) > 500:
        raise ValueError("Measurement note is limited to 500 characters")
    if self.view is not None and not isinstance(self.view, MeasurementView):
        raise ValueError("Invalid measurement recall data")
    if type(self.visible) is not bool or self.association is not None and not isinstance(self.association, MeasurementAssociation):
        raise ValueError('Invalid annotation visibility or association')
    if not isinstance(self.created_by, Attribution):
        raise ValueError("Invalid measurement creator")
    surface=getattr(self,'surface',None)
    if surface is not None:
        from .surface import MeasurementSurface
        if not isinstance(surface,MeasurementSurface) or self.plane!=surface.chart:
            raise ValueError('CPR measurements require their explicit surface chart')
        if self.kind not in ('distance','polygon','freehand'):raise ValueError('Unsupported surface measurement tool')
        surface.world(self.points)

GRAPHIC_KINDS = ("text", "arrow")


@dataclass(frozen=True)
class GraphicAnnotation:
    annotation_id: str
    source_id: str
    name: str
    plane: MeasurementPlane
    points: tuple
    label_position: tuple | None = None
    note: str = ""
    view: MeasurementView | None = None
    kind: str = "text"
    created_by: Attribution = LEGACY_ATTRIBUTION
    association: MeasurementAssociation | None = None
    visible: bool = True

    def __post_init__(self):
        validate_annotation(self)
        if self.kind not in GRAPHIC_KINDS or len(self.points) != (1 if self.kind == "text" else 2):
            raise ValueError("Invalid text/arrow annotation points")
        if self.kind == "arrow" and dist(*self.points) < 1e-6:
            raise ValueError("Arrow endpoints must be distinct")


MANUAL_ROI_KINDS = ("circle", "ellipse", "polygon", "freehand")
ASSISTED_ROI_KINDS = ("magnetic", "smart")
ROI_KINDS = (*MANUAL_ROI_KINDS, *ASSISTED_ROI_KINDS)
MAX_ROI_POINTS = 4096


@dataclass(frozen=True)
class SmartAddition:
    seed: tuple
    options: RoiAssistance
    lower: float
    upper: float
    view: MeasurementView

    def __post_init__(self):
        object.__setattr__(self, "seed", point3(self.seed))
        if (not isinstance(self.options, RoiAssistance) or
                any(type(v) not in (int, float) or not np.isfinite(v) for v in (self.lower, self.upper)) or self.lower > self.upper):
            raise ValueError("Invalid additional Smart seed")
        if not isinstance(self.view, MeasurementView) or self.view.display is None:
            raise ValueError("Additional Smart seed requires its sampling view")


@dataclass(frozen=True)
class RoiAnalysis:
    """Initial guidance provenance; committed contours remain authoritative."""
    algorithm: str
    options: RoiAssistance
    view: MeasurementView
    control_points: tuple
    window: tuple | None = None
    lower: float | None = None
    upper: float | None = None
    manually_edited: bool = False
    additions: tuple[SmartAddition, ...] = ()

    def __post_init__(self):
        if self.algorithm not in ("magnetic-v1", "smart-v1") or not isinstance(self.options, RoiAssistance):
            raise ValueError("Unsupported ROI analysis")
        if not isinstance(self.view, MeasurementView) or self.view.display is None:
            raise ValueError("ROI analysis requires its original sampling view")
        if not isinstance(self.control_points, (tuple, list)) or not 1 <= len(self.control_points) <= MAX_ROI_POINTS:
            raise ValueError("Invalid ROI guidance anchors")
        object.__setattr__(self, "control_points", tuple(point3(p) for p in self.control_points))
        if type(self.manually_edited) is not bool:
            raise ValueError("Invalid ROI edit provenance")
        if (not isinstance(self.additions, (tuple, list)) or len(self.additions) > 256 or
                any(not isinstance(a, SmartAddition) for a in self.additions) or
                self.algorithm != "smart-v1" and self.additions):
            raise ValueError("Invalid Smart additions")
        object.__setattr__(self, "additions", tuple(self.additions))
        if self.window is not None:
            if (not isinstance(self.window, (tuple, list)) or len(self.window) != 2 or
                    any(type(v) not in (int, float) or not np.isfinite(v) for v in self.window) or self.window[0] >= self.window[1]):
                raise ValueError("Invalid frozen ROI guidance window")
            object.__setattr__(self, "window", tuple(self.window))
        if self.algorithm == "magnetic-v1":
            if (self.options.magnetic_guidance == "window") != (self.window is not None) or self.lower is not None or self.upper is not None:
                raise ValueError("Invalid Magnetic guidance conditions")
        elif (self.window is not None or len(self.control_points) != 1 or
              any(type(v) not in (int, float) or not np.isfinite(v) for v in (self.lower, self.upper)) or self.lower > self.upper):
            raise ValueError("Invalid Smart intensity range")


@dataclass(frozen=True)
class RoiAnnotation:
    annotation_id: str
    source_id: str
    name: str
    plane: MeasurementPlane
    points: tuple
    label_position: tuple | None = None
    note: str = ""
    view: MeasurementView | None = None
    kind: str = "polygon"
    analysis: RoiAnalysis | None = None
    extra_contours: tuple = ()
    created_by: Attribution = LEGACY_ATTRIBUTION
    association: MeasurementAssociation | None = None
    visible: bool = True
    surface: object | None = None

    def __post_init__(self):
        if self.kind not in ROI_KINDS or not isinstance(self.points, (tuple, list)):
            raise ValueError("Unsupported ROI kind")
        count = len(self.points)
        if (self.kind in ("circle", "ellipse") and count != 2
                or self.kind not in ("circle", "ellipse") and not 3 <= count <= MAX_ROI_POINTS):
            raise ValueError("Invalid ROI control point count")
        if self.kind in ASSISTED_ROI_KINDS:
            if not isinstance(self.analysis, RoiAnalysis) or self.analysis.algorithm != self.kind + "-v1":
                raise ValueError("Assisted ROI requires resolved analysis conditions")
        elif self.analysis is not None:
            raise ValueError("Manual ROI cannot contain assisted analysis")
        # Reuse identity, text and coplanarity validation without treating a ROI
        # as a distance record or assigning a second geometry owner.
        points = tuple(point3(p) for p in self.points)
        second = next((p for p in points[1:] if dist(p, points[0]) >= 1e-6), points[0])
        validated = DistanceAnnotation(self.annotation_id, self.source_id, self.name, self.plane,
                                       (points[0], second), self.label_position, self.note, self.view,
                                       self.created_by)
        object.__setattr__(self, "points", points)
        object.__setattr__(self, "label_position", validated.label_position)
        validate_annotation(self)
        if not isinstance(self.extra_contours, (tuple, list)) or self.extra_contours and self.kind != "smart":
            raise ValueError("Only Smart ROIs support additional regions")
        extra = tuple(tuple(point3(p) for p in contour) for contour in self.extra_contours)
        if any(len(c) < 3 for c in extra) or sum(map(len, extra)) + len(points) > MAX_ROI_POINTS:
            raise ValueError("Invalid additional ROI contours")
        object.__setattr__(self, "extra_contours", extra)
        if any(self.plane.geometry.pixel_coordinates(p)[2] > 1e-4 for p in (*points, *(p for c in extra for p in c))):
            raise ValueError("ROI points must lie on their physical plane")
        from .roi import analytic_area
        if self.surface is not None:
            q,x=np.asarray(points)[:,:2].T
            area=abs(float(q@np.roll(x,-1)-x@np.roll(q,-1)))/2
        else:area=analytic_area(self)
        if area < 1e-6:
            raise ValueError("ROI must enclose a nonzero area")

    @property
    def physical_points(self):
        return self.surface.world(self.points) if self.surface is not None else self.points


Annotation = DistanceAnnotation | RoiAnnotation | GraphicAnnotation


@dataclass(frozen=True)
class MeasurementTarget:
    """A read-only gesture stamp, checked against Nav2 before any commit."""
    cell_id: int
    source_id: str
    plane: MeasurementPlane
    context: tuple
    editable: bool = True
    view: MeasurementView | None = None
    association: MeasurementAssociation | None = None
    allow_create: bool = True
    surface: object | None = None
    supported_tools: tuple = ('distance',*ROI_KINDS,*GRAPHIC_KINDS,'measure_select')


@dataclass(frozen=True)
class RulerDraft:
    target: MeasurementTarget
    annotation_id: str
    name: str
    points: tuple
    endpoint: int | str
    original: Annotation | None = None
    start_point: tuple | None = None
    label_position: tuple | None = None
    label_start: tuple | None = None
    kind: str = "distance"
    preview_point: tuple | None = None
    invalid_reason: str = ""
    analysis: RoiAnalysis | None = None
    paths: tuple = ()
    preview_path: tuple = ()
    ready: bool = False
    extra_contours: tuple = ()
    addition_base: RoiAnnotation | None = None
    addition_seed: tuple | None = None
    note: str = ""
    guidance_notice: str = ""
    guidance_range: tuple | None = None


@dataclass(frozen=True)
class DistanceOverlay:
    annotation_id: str
    start: tuple[float, float]
    end: tuple[float, float]
    text: str
    selected: bool = False
    draft: bool = False
    label_position: tuple[float, float] | None = None
    outline: tuple = ()
    handles: tuple = ()
    kind: str = "distance"
    extra_outlines: tuple = ()
    editable_handles: bool = True
    dimensions: tuple = ()
