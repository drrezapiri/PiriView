from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np


@dataclass(frozen=True)
class WindowLevelPreset:
    """Named CT display window expressed as DICOM center/width."""

    name: str
    center: float
    width: float


# Preserves the mature PiriView CT presets. Soft Tissue and Brain are friendly
# aliases for the established Abdomen and CNS windows.
CT_WINDOW_PRESETS: tuple[WindowLevelPreset, ...] = (
    WindowLevelPreset("Soft Tissue", 50.0, 400.0),
    WindowLevelPreset("Abdomen", 50.0, 400.0),
    WindowLevelPreset("Lung", -600.0, 1500.0),
    WindowLevelPreset("Bone", 300.0, 2000.0),
    WindowLevelPreset("Liver", 50.0, 350.0),
    WindowLevelPreset("Brain", 40.0, 80.0),
    WindowLevelPreset("CNS", 40.0, 80.0),
    WindowLevelPreset("Stroke", 40.0, 40.0),
)

_PRESETS_BY_NAME = {preset.name.casefold(): preset for preset in CT_WINDOW_PRESETS}


def ct_window_preset(name: str) -> WindowLevelPreset:
    """Return one named CT preset or raise KeyError for an unknown name."""

    key = str(name or "").strip().casefold()
    try:
        return _PRESETS_BY_NAME[key]
    except KeyError as error:
        raise KeyError(f"Unknown CT window preset: {name}") from error


def preset_name_for_window(
    center: Optional[float],
    width: Optional[float],
    *,
    tolerance: float = 1e-6,
) -> Optional[str]:
    """Return the first named preset matching a center/width pair."""

    if center is None or width is None:
        return None
    try:
        center_value = float(center)
        width_value = float(width)
    except (TypeError, ValueError):
        return None

    for preset in CT_WINDOW_PRESETS:
        if (
            abs(center_value - preset.center) <= tolerance
            and abs(width_value - preset.width) <= tolerance
        ):
            return preset.name
    return None


MAX_WINDOW_SAMPLES = 262144


def masked_display_defaults(values, preferred_center=None, preferred_width=None, *, ct=False, cancel=lambda: None):
    """One worker-time scan of retained samples; never scan again during scrolling.

    Decimation follows finite-sample ordinals, so a sparse spatial lattice cannot
    miss every retained voxel. Only a bounded sample and axis occupancy are kept.
    """
    sample = np.empty(0, dtype=float)
    count, step = 0, 1
    occupied = [np.zeros(n, bool) for n in values.shape]
    for z, plane in enumerate(values):
        cancel()
        valid = np.isfinite(plane)
        occupied[0][z] = valid.any()
        occupied[1] |= valid.any(axis=1)
        occupied[2] |= valid.any(axis=0)
        for first in range(0, plane.size, MAX_WINDOW_SAMPLES):
            cancel()
            block = plane.flat[first:first+MAX_WINDOW_SAMPLES]
            finite = block[np.isfinite(block)]
            total = count + len(finite)
            while total > MAX_WINDOW_SAMPLES*step:
                sample = sample[::2]
                step *= 2
            start = (-count) % step
            sample = np.concatenate((sample, finite[start::step]))
            count = total
    if not count:
        raise ValueError('Masked image contains no retained finite samples')
    low, high = (float(v) for v in np.percentile(sample, (1, 99)))
    center = (low+high)/2
    minimum = 1. if ct else max(1e-9, abs(center)*1e-6)
    width = max(minimum, high-low)
    if preferred_center is not None and preferred_width is not None:
        pc, pw = float(preferred_center), float(preferred_width)
        if np.isfinite(pc) and np.isfinite(pw) and pw > 0:
            # Preserve applicable source windows; reject windows clipping all or
            # nearly all of the anatomy selected for this new snapshot.
            visible = (sample > pc-pw/2) & (sample < pc+pw/2)
            useful_span = high-low == 0 or (high-low)/pw >= 1/255
            if visible.mean() >= .05 and useful_span:
                center, width = pc, max(minimum, pw)
    indices = [int((q := np.flatnonzero(axis))[np.argmin(abs(q-(len(axis)-1)/2))]) for axis in occupied]
    return dict(window_center=center, window_width=width, initial_indices=indices,
                value_range=[float(sample.min()), float(sample.max())])


def default_window_level(
    values: np.ndarray,
    *,
    preferred_center: Optional[float] = None,
    preferred_width: Optional[float] = None,
) -> tuple[float, float]:
    """Return a finite display center/width, preferring DICOM metadata.

    The fallback uses the same robust 1st-99th percentile range as the Phase 3
    grayscale renderer. This value becomes explicit per-cell Nav2 state when a
    dataset is assigned, rather than becoming a hidden global display default.
    Large inputs use a bounded deterministic sample for this display default only.
    """

    if preferred_center is not None and preferred_width is not None:
        try:
            center = float(preferred_center)
            width = float(preferred_width)
        except (TypeError, ValueError):
            pass
        else:
            if np.isfinite(center) and np.isfinite(width) and width > 0.0:
                return center, max(1.0, width)

    # Display defaults only: sample before conversion/filtering, including strided
    # inputs. Quantitative source values and the displayed slices stay untouched.
    source = np.asarray(values)
    stride = max(1, (source.size + MAX_WINDOW_SAMPLES - 1) // MAX_WINDOW_SAMPLES)
    array = np.asarray(source.flat[::stride], dtype=np.float32)
    finite = array[np.isfinite(array)]
    if finite.size == 0:
        return 0.0, 1.0

    low, high = np.percentile(finite, (1.0, 99.0))
    low = float(low)
    high = float(high)
    if not np.isfinite(low) or not np.isfinite(high) or high <= low:
        low = float(np.min(finite))
        high = float(np.max(finite))

    if high <= low:
        return float(low), 1.0

    width = max(1.0, high - low)
    center = low + width / 2.0
    return float(center), float(width)
