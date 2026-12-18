"""Read-only overlay primitives in source-image pixel coordinates (row, column)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class LocatorOverlay:
    start: tuple[float, float]
    end: tuple[float, float]
    orientation: str
    label: str
    assumed_alignment: bool = False


@dataclass(frozen=True)
class ViewportOverlay:
    crosshair: tuple[float, float] | None = None
    locator: LocatorOverlay | None = None
    crosshair_assumed: bool = False

    @property
    def assumed_alignment(self) -> bool:
        return (self.crosshair is not None and self.crosshair_assumed
                or self.locator is not None and self.locator.assumed_alignment)
