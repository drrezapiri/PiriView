from __future__ import annotations

from typing import Optional

import numpy as np


def render_grayscale_slice(
    pixels: np.ndarray,
    *,
    window_center: Optional[float] = None,
    window_width: Optional[float] = None,
    invert: bool = False,
) -> np.ndarray:
    """Convert one modality-value image to display-ready uint8 grayscale.

    Pixel values are never modified in the imaging subsystem. This function
    performs display mapping only. DICOM WindowCenter/WindowWidth are used when
    available; otherwise a robust finite-value range is chosen for this initial
    rendering checkpoint.
    """

    values = np.asarray(pixels, dtype=np.float32)
    if values.ndim != 2:
        raise ValueError("render_grayscale_slice expects a 2D array")

    finite = values[np.isfinite(values)]
    if finite.size == 0:
        rendered = np.zeros(values.shape, dtype=np.uint8)
        return rendered

    use_window = (
        window_center is not None
        and window_width is not None
        and np.isfinite(float(window_center))
        and np.isfinite(float(window_width))
        and float(window_width) > 0
    )

    if use_window:
        center = float(window_center)
        width = float(window_width)
        low = center - width / 2.0
        high = center + width / 2.0
    else:
        low, high = np.percentile(finite, (1.0, 99.0))
        low = float(low)
        high = float(high)
        if not np.isfinite(low) or not np.isfinite(high) or high <= low:
            low = float(np.min(finite))
            high = float(np.max(finite))

    if high <= low:
        rendered = np.zeros(values.shape, dtype=np.uint8)
    else:
        safe = np.nan_to_num(values, nan=low, posinf=high, neginf=low)
        scaled = (safe - low) * (255.0 / (high - low))
        rendered = np.clip(scaled, 0.0, 255.0).astype(np.uint8)

    if invert:
        rendered = 255 - rendered
    rendered[~np.isfinite(values)] = 0
    return np.ascontiguousarray(rendered)
