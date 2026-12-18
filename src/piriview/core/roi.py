"""Validated defaults shared by preferences and resolved ROI analysis records."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class RoiAssistance:
    magnetic_guidance: str = "source"
    edge_attraction: float = 10.
    smoothing_mm: float = .6
    search_margin_mm: float = 12.
    seed_radius_mm: float = 1.
    sensitivity_sd: float = 2.
    minimum_tolerance: float = 1.
    maximum_area_mm2: float = 2500.

    def __post_init__(self):
        if self.magnetic_guidance not in ("source", "window"):
            raise ValueError("Magnetic guidance must use source values or a frozen display window")
        for key, low, high in (("edge_attraction", 0, 100), ("smoothing_mm", 0, 10),
                               ("search_margin_mm", 1, 100), ("seed_radius_mm", 0, 20),
                               ("sensitivity_sd", 0, 10), ("minimum_tolerance", 0, 1e9),
                               ("maximum_area_mm2", .0001, 1e8)):
            value = getattr(self, key)
            if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
                raise ValueError(f"Invalid ROI {key.replace('_', ' ')}")
