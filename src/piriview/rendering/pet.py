"""PET display mapping extracted from the donor, without changing source values."""

import numpy as np

from piriview.core.display import PetColormap, PetDisplay


def default_pet_range(values: np.ndarray) -> tuple[float, float]:
    """Donor 1st–99th percentile range; nonnegative data start at zero.

    This is a display choice in source units, never an SUV conversion. Calculate
    on assignment/reset, not on each slice, to keep brightness stable while scrolling.
    """
    array = np.asarray(values).reshape(-1)
    finite = array[np.isfinite(array)]
    if finite.size == 0:
        return 0.0, 1.0
    if finite.size > 1_000_000:
        finite = finite[::int(np.ceil(finite.size / 1_000_000))]
    low, high = (float(v) for v in np.percentile(finite, (1.0, 99.0)))
    minimum = float(np.min(finite))
    if minimum >= 0:
        low = 0.0
    if high <= low:
        high = float(np.max(finite))
    if high <= low:
        # Preserve a representable span even for constant, very large values.
        high = low + max(1.0, abs(low) * 1e-6)
    return low, high


def pet_colormap_rgb(gray: np.ndarray, colormap: PetColormap) -> np.ndarray:
    """Map uint8 intensity to RGB using the donor's Hot and Rainbow formulas."""
    data = np.ascontiguousarray(gray, dtype=np.uint8)
    if data.ndim != 2:
        raise ValueError("PET colormapping expects a 2D image")
    colormap = PetColormap(colormap)
    if colormap == PetColormap.INVERSE_GRAY:
        data = 255 - data
    if colormap in (PetColormap.GRAYSCALE, PetColormap.INVERSE_GRAY):
        return np.ascontiguousarray(np.stack((data, data, data), axis=-1))
    x = data.astype(np.float32) / 255.0
    if colormap == PetColormap.HOT:
        channels = (3 * x, 3 * x - 1, 3 * x - 2)
    else:
        channels = tuple(1.5 - np.abs(4 * x - offset) for offset in (3, 2, 1))
    return np.ascontiguousarray(np.clip(np.stack(channels, axis=-1) * 255.0, 0, 255), dtype=np.uint8)


def render_pet_slice(pixels: np.ndarray, display: PetDisplay, *, invert: bool = False) -> np.ndarray:
    """Normalize a bounded source-unit range, then colorize a separate RGB buffer."""
    values = np.asarray(pixels, dtype=np.float64)
    if values.ndim != 2:
        raise ValueError("PET rendering expects a 2D image")
    safe = np.nan_to_num(values, nan=display.minimum, posinf=display.maximum, neginf=display.minimum)
    safe = np.clip(safe, display.minimum, display.maximum)
    gray = ((safe - display.minimum) / (display.maximum - display.minimum) * 255).astype(np.uint8)
    if invert:
        gray = 255 - gray
    return pet_colormap_rgb(gray, display.colormap)
