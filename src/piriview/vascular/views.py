"""Lightweight project-owned derived cell definitions; never reconstructed pixels."""
from dataclasses import dataclass, replace, field
import re
from math import isfinite
from piriview.core.view_transform import ViewTransform
from .slab import SlabSettings


CPR_MODES = ('straightened','stretched','projected')


@dataclass(frozen=True)
class VesselView:
    cell_id: int
    kind: str
    path_id: str
    source_id: str
    position_mm: float = 0.
    fov_mm: float | None = None
    center: float = 50.
    width: float = 400.
    zoom: float = 1.
    pan: tuple = (0., 0.)
    automatic_window: bool = True
    rotation_deg: float = 0.
    orthogonal_id: str | None = None
    mode_angles: tuple = (0.,0.,0.)
    slab: SlabSettings = field(default_factory=SlabSettings)
    show_pathline: bool = True
    show_diameter: bool = False
    recalled_measurement_id: str | None = None

    def __post_init__(self):
        if self.recalled_measurement_id is not None and (self.kind == 'projected' or not isinstance(self.recalled_measurement_id,str) or not 1 <= len(self.recalled_measurement_id) <= 128):raise ValueError('Invalid saved measurement sampling reference')
        if type(self.show_diameter) is not bool:raise ValueError('Invalid diameter graph visibility')
        if type(self.show_pathline) is not bool:raise ValueError('Invalid pathline visibility')
        slab = SlabSettings(**self.slab) if isinstance(self.slab, dict) else self.slab
        if not isinstance(slab, SlabSettings):raise ValueError('Invalid CPR slab settings')
        object.__setattr__(self, 'slab', SlabSettings() if self.kind=='orthogonal' else slab)
        if type(self.cell_id) is not int or not 0 <= self.cell_id < 4 or self.kind not in (*CPR_MODES, 'orthogonal'):
            raise ValueError('Invalid vascular derived cell')
        if any(not isinstance(v, str) or not v or len(v)>4096 for v in (self.path_id,self.source_id)):
            raise ValueError('Invalid vascular view reference')
        for v in (self.position_mm,self.center,self.width,self.zoom):
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not isfinite(v):
                raise ValueError('Invalid vascular display value')
        if self.position_mm < 0 or not 0 < self.width <= 1e12 or abs(self.center)>1e12:
            raise ValueError('Invalid vascular view position/window')
        if self.fov_mm is not None and (isinstance(self.fov_mm,bool) or not isinstance(self.fov_mm,(int,float))
                                       or not isfinite(self.fov_mm) or not 0 < self.fov_mm <= 1e6):
            raise ValueError('Invalid vascular field of view')
        if type(self.automatic_window) is not bool:
            raise ValueError('Invalid automatic window setting')
        if isinstance(self.rotation_deg,bool) or not isinstance(self.rotation_deg,(int,float)) or not isfinite(self.rotation_deg):
            raise ValueError('Invalid CPR rotation')
        object.__setattr__(self,'rotation_deg',float(self.rotation_deg)%360.)
        if self.orthogonal_id is not None and (not isinstance(self.orthogonal_id,str) or not 1<=len(self.orthogonal_id)<=128):
            raise ValueError('Invalid orthogonal identity')
        if (not isinstance(self.mode_angles,(tuple,list)) or len(self.mode_angles)!=3
                or any(isinstance(a,bool) or not isinstance(a,(int,float)) or not isfinite(a) for a in self.mode_angles)):
            raise ValueError('Invalid mode-specific CPR rotations')
        angles=[float(a)%360. for a in self.mode_angles]
        if self.kind in CPR_MODES:angles[CPR_MODES.index(self.kind)]=self.rotation_deg
        object.__setattr__(self,'mode_angles',tuple(angles))
        transform=ViewTransform(self.zoom,self.pan)
        object.__setattr__(self,'pan',transform.pan)

    def with_mode(self,kind):
        if kind not in CPR_MODES or self.kind not in CPR_MODES:raise ValueError('Select a longitudinal CPR cell')
        return replace(self,kind=kind,rotation_deg=self.mode_angles[CPR_MODES.index(kind)],zoom=1.,pan=(0.,0.),
                       recalled_measurement_id=self.recalled_measurement_id if kind==self.kind else None)

    @property
    def transform(self):
        return ViewTransform(self.zoom,self.pan)


MARKER_COLORS = ('#ffd54f', '#4dd0e1', '#f48fb1', '#81c784', '#b39ddb', '#ff8a65')


@dataclass(frozen=True)
class OrthogonalView:
    """Saved definition independent of display assignment; no image buffers."""
    view_id: str
    name: str
    path_id: str
    source_id: str
    position_mm: float = 0.
    fov_mm: float | None = None
    center: float = 50.
    width: float = 400.
    zoom: float = 1.
    pan: tuple = (0., 0.)
    automatic_window: bool = True
    marker_visible: bool = True
    marker_color: str = MARKER_COLORS[0]

    def __post_init__(self):
        if not isinstance(self.view_id,str) or not 1<=len(self.view_id)<=128:
            raise ValueError('Invalid orthogonal identity')
        if not isinstance(self.name,str) or not self.name.strip() or len(self.name)>160 or '\x00' in self.name:
            raise ValueError('Invalid orthogonal name')
        if (type(self.marker_visible) is not bool or not isinstance(self.marker_color,str)
                or re.fullmatch(r'#[0-9a-fA-F]{6}',self.marker_color) is None):
            raise ValueError('Invalid orthogonal marker')
        object.__setattr__(self,'marker_color',self.marker_color.lower())
        validated=self.for_cell(0)
        object.__setattr__(self,'pan',validated.pan)

    def for_cell(self,cell):
        return VesselView(cell,'orthogonal',self.path_id,self.source_id,self.position_mm,self.fov_mm,
            self.center,self.width,self.zoom,self.pan,self.automatic_window,orthogonal_id=self.view_id)

    def updated_from(self,view):
        from dataclasses import replace
        return replace(self,**{key:getattr(view,key) for key in
            ('position_mm','fov_mm','center','width','zoom','pan','automatic_window')})
