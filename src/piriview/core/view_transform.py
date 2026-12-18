"""Validated, screen-only view transform. Pan is a fraction of canvas width/height."""
from dataclasses import dataclass, replace
import math


@dataclass(frozen=True)
class ViewTransform:
    zoom: float = 1.0
    pan: tuple[float, float] = (0.0, 0.0)

    rotation_deg: float = 0.0

    def __post_init__(self):
        if isinstance(self.rotation_deg, bool) or not isinstance(self.rotation_deg, (int, float)) or not math.isfinite(self.rotation_deg):
            raise ValueError("Display rotation must be finite")
        angle = float(self.rotation_deg) % 360.
        object.__setattr__(self, "rotation_deg", 0. if abs(angle) < 1e-10 or abs(angle-360.) < 1e-10 else angle)
        if not math.isfinite(self.zoom) or not 0.1 <= self.zoom <= 10:
            raise ValueError("Zoom must be between 0.1 and 10 times fit")
        if len(self.pan) != 2 or not all(math.isfinite(v) for v in self.pan):
            raise ValueError("Pan requires two finite canvas fractions")
        object.__setattr__(self, "pan", tuple(float(v) for v in self.pan))

    def zoomed(self, steps: float, anchor=(0.0, 0.0)):
        """Keep the cursor's screen position fixed while scaling about it."""
        if not math.isfinite(steps) or len(anchor) != 2 or not all(math.isfinite(v) for v in anchor):
            raise ValueError("Zoom needs finite steps and a canvas anchor")
        zoom = max(0.1, min(10.0, self.zoom * 1.2 ** max(-40, min(40, steps))))
        ratio = zoom / self.zoom
        return replace(self, zoom=zoom, pan=tuple(a - (a - p) * ratio for a, p in zip(anchor, self.pan)))

    def panned(self, dx: float, dy: float):
        return replace(self, pan=(self.pan[0] + dx, self.pan[1] + dy))

    def rotated(self, angle):
        return replace(self, rotation_deg=self.rotation_deg + angle)
