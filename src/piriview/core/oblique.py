"""Immutable physical stack definition. Nav2 owns the selected stack index."""
from dataclasses import dataclass
import math


def _vector(value):
    if len(value) != 3 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
        raise ValueError("Oblique coordinates must be three finite numbers")
    return tuple(float(v) for v in value)


@dataclass(frozen=True)
class ObliqueStack:
    anchor: tuple[float, float, float]
    column: tuple[float, float, float]
    row: tuple[float, float, float]
    shape: tuple[int, int]
    spacing_mm: float
    step_mm: float
    first_mm: float
    count: int
    base_axis: int = 0

    def __post_init__(self):
        for name in ("anchor", "column", "row"):
            object.__setattr__(self, name, _vector(getattr(self, name)))
        for axis in (self.column, self.row):
            if abs(sum(v*v for v in axis) - 1) > 1e-6:
                raise ValueError("Oblique axes must be unit vectors")
        if abs(sum(a*b for a, b in zip(self.column, self.row))) > 1e-6:
            raise ValueError("Oblique axes must be perpendicular")
        if len(self.shape) != 2 or any(type(v) is not int or not 2 <= v <= 2048 for v in self.shape):
            raise ValueError("Oblique image dimensions must be between 2 and 2048")
        object.__setattr__(self, "shape", tuple(self.shape))
        for name in ("spacing_mm", "step_mm", "first_mm"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Oblique distances must be finite numbers")
        if not .01 <= self.spacing_mm <= 1000 or not .01 <= self.step_mm <= 1000:
            raise ValueError("Oblique spacing must be between 0.01 and 1000 mm")
        if type(self.count) is not int or not 1 <= self.count <= 100000:
            raise ValueError("Invalid oblique stack size")
        if type(self.base_axis) is not int or self.base_axis not in (0, 1, 2):
            raise ValueError("Invalid oblique reference axis")

    @property
    def normal(self):
        a, b = self.column, self.row
        return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

    def centre(self, index):
        return tuple(a + n*(self.first_mm + index*self.step_mm) for a, n in zip(self.anchor, self.normal))
