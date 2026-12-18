"""Validated display parameters shared by navigation, rendering, and UI."""

from dataclasses import dataclass
from enum import Enum
import math


class PetColormap(str, Enum):
    HOT = "Hot"
    GRAYSCALE = "Grayscale"
    INVERSE_GRAY = "Inverse Gray"
    RAINBOW = "Rainbow"


@dataclass(frozen=True)
class PetDisplay:
    minimum: float
    maximum: float
    colormap: PetColormap = PetColormap.HOT

    def __post_init__(self) -> None:
        low, high = float(self.minimum), float(self.maximum)
        if not all(math.isfinite(value) for value in (low, high, high - low)) or high <= low:
            raise ValueError("PET range needs finite values with Max greater than Min")
        object.__setattr__(self, "minimum", low)
        object.__setattr__(self, "maximum", high)
        object.__setattr__(self, "colormap", PetColormap(self.colormap))
