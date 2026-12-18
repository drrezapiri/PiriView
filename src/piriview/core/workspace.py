"""Serializable UI presentation, separate from Nav2 and image state."""
from dataclasses import asdict, dataclass, field
from enum import Enum


class CollageLayout(Enum):
    SINGLE = "1×1"
    PAIR = "1×2"
    ONE_PLUS_TWO = "1+2"
    GRID = "2×2"
    ONE_PLUS_THREE = "1+3"

    @property
    def cell_ids(self):
        return tuple(range({self.SINGLE:1,self.PAIR:2,self.ONE_PLUS_TWO:3,self.GRID:4,self.ONE_PLUS_THREE:4}[self]))


PALETTES = ("view", "segment", "fusion", "measure", "stats", "3d", "ai")


@dataclass(frozen=True)
class WorkspacePresentation:
    layout: str = "2×2"
    maximized_cell_id: int | None = None
    restore_layout: str | None = None
    dividers: dict = field(default_factory=dict)
    palette: str = "view"
    palette_scrolls: dict = field(default_factory=dict)
    tool: str = "none"
    locator_planes: bool = False
    window_size: tuple[int, int] = (1280, 800)
    selected_series_id: str | None = None
    series_scroll: int = 0
    palette_width: int = 300

    def __post_init__(self):
        if type(self.palette_width) is not int or not 240 <= self.palette_width <= 20000:
            raise ValueError("Invalid palette width")
        mode = CollageLayout(self.layout)
        if self.maximized_cell_id is None:
            if self.restore_layout is not None:
                raise ValueError("Only a maximized cell can have a restore layout")
        else:
            previous = CollageLayout(self.restore_layout)
            if (type(self.maximized_cell_id) is not int or previous == CollageLayout.SINGLE
                    or self.maximized_cell_id not in previous.cell_ids or mode != CollageLayout.SINGLE):
                raise ValueError("Invalid maximized collage state")
        if self.palette not in PALETTES or self.tool not in ("none", "pan", "window_level", "crosshair", "distance", "measure_select", "circle", "ellipse", "polygon", "freehand", "magnetic", "smart", "text", "arrow"):
            raise ValueError("Unsupported palette or mouse tool")
        if type(self.locator_planes) is not bool:
            raise ValueError("Invalid locator visibility")
        if (len(self.window_size) != 2 or any(type(v) is not int or not 200 <= v <= 20000 for v in self.window_size)
                or type(self.series_scroll) is not int or self.series_scroll < 0
                or self.selected_series_id is not None and not isinstance(self.selected_series_id, str)):
            raise ValueError("Invalid workspace presentation")
        expected = {"1×1": 0, "1×2": 1, "1+2": 2, "2×2": 3, "1+3": 2}
        for key, groups in self.dividers.items():
            if key not in expected or len(groups) != expected[key]:
                raise ValueError("Invalid saved collage dividers")
            for index,sizes in enumerate(groups):
                if len(sizes) != (3 if key=="1+3" and index==0 else 2) or any(type(v) is not int or not 0 <= v <= 100000 for v in sizes):
                    raise ValueError("Invalid divider sizes")
        for key, offsets in self.palette_scrolls.items():
            if key not in PALETTES or len(offsets) != 2 or any(type(v) is not int or not 0 <= v <= 1000000 for v in offsets):
                raise ValueError("Invalid palette scroll position")

    @property
    def visible_cell_ids(self):
        return (self.maximized_cell_id,) if self.maximized_cell_id is not None else CollageLayout(self.layout).cell_ids

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError("Workspace presentation must be an object")
        try:
            return cls(**value)
        except (TypeError, KeyError) as error:
            raise ValueError("Invalid workspace presentation") from error
