"""Per-viewport projection settings; no pixels, geometry or UI state."""

from dataclasses import dataclass
from enum import Enum
import math


class SlabMode(str, Enum):
    OFF = "Off"
    MIP = "MIP"
    MINIP = "MinIP"
    AVERAGE = "Average"


@dataclass(frozen=True)
class SlabSettings:
    mode: SlabMode = SlabMode.OFF
    thickness_mm: float = 10.0

    def __post_init__(self) -> None:
        thickness = float(self.thickness_mm)
        if (isinstance(self.thickness_mm, bool) or not math.isfinite(thickness)
                or not 0.1 <= thickness <= 1000.0):
            raise ValueError("Slab thickness must be between 0.1 and 1000 mm")
        object.__setattr__(self, "mode", SlabMode(self.mode))
        object.__setattr__(self, "thickness_mm", thickness)
