"""Per-cell overlay presentation; independent of source values and alignment."""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class FusionDisplay:
    opacity: float = 0.5
    curtain_enabled: bool = False
    curtain_position: float = 0.5
    overlay_visible: bool = True
    overlay_mode: str = "pet"

    def __post_init__(self):
        if self.overlay_mode not in ("pet", "scalar", "diverging"):
            raise ValueError("Unknown fusion overlay display mode")
        for name in ("opacity", "curtain_position"):
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if type(self.curtain_enabled) is not bool or type(self.overlay_visible) is not bool:
            raise ValueError("Fusion toggles must be boolean")
