"""Blend display buffers; never use blended RGB as modality data."""

import numpy as np
from piriview.core.display import PetDisplay
from piriview.core.fusion import FusionDisplay
from piriview.rendering.grayscale import render_grayscale_slice
from piriview.rendering.pet import render_pet_slice


def overlay_range(values, mode):
    from piriview.rendering.pet import default_pet_range
    if mode == "pet":
        return default_pet_range(values)
    # Sample before masking so the temporary buffer stays bounded.
    sample = values.flat[::max(1, (values.size + 65535) // 65536)]
    finite = sample[np.isfinite(sample)]
    if not finite.size:
        return 0., 1.
    low, high = np.percentile(finite, (1, 99))
    if high <= low:
        low, high = float(finite.min()), float(finite.max())
    if high <= low:
        high = low + max(1., abs(low) * 1e-6)
    return float(low), float(high)


def _material_colors(values, low, high, diverging):
    values = np.clip(values.astype(np.float64), low, high)
    if diverging:
        # Blue -> neutral -> orange. Zero is neutral on any signed range.
        neutral = np.array([235., 235., 235.])
        positive = np.clip(values / high, 0, 1) if high > 0 else np.zeros_like(values)
        negative = np.clip(values / low, 0, 1) if low < 0 else np.zeros_like(values)
        return (neutral + positive[:, None] * (np.array([195, 75, 0]) - neutral)
                + negative[:, None] * (np.array([35, 85, 185]) - neutral))
    level = ((values - low) / (high - low))[:, None]
    return np.array([35., 15., 0.]) + level * [220., 205., 55.]


def render_fusion(base, overlay, *, center, width, pet: PetDisplay,
                  display: FusionDisplay, invert_base=False, invert_overlay=False):
    gray = render_grayscale_slice(base, window_center=center, window_width=width, invert=invert_base)
    gray[~np.isfinite(base)] = 0  # Missing oblique CT coverage stays black after inversion.
    rgb = np.repeat(gray[..., None], 3, axis=-1)
    if overlay is None or not display.overlay_visible or display.opacity == 0:
        return rgb
    if overlay.shape != base.shape:
        raise ValueError("Fusion layers must use the same display grid")
    visible = np.isfinite(overlay)
    if display.curtain_enabled:
        visible &= np.arange(base.shape[1])[None, :] < round(display.curtain_position * base.shape[1])
    if display.overlay_mode != "pet":
        color = _material_colors(overlay[visible], pet.minimum, pet.maximum,
                                 display.overlay_mode == "diverging")
        rgb[visible] = rgb[visible] * (1 - display.opacity) + color * display.opacity
        return rgb
    color = render_pet_slice(overlay, pet, invert=invert_overlay)
    # Donor PET/CT policy: low activity fades out instead of darkening anatomy.
    normalized = np.clip((overlay[visible].astype(float) - pet.minimum) / (pet.maximum - pet.minimum), 0, 1)
    alpha = (display.opacity * normalized)[:, None]
    rgb[visible] = (rgb[visible].astype(float) * (1 - alpha)
                    + color[visible].astype(float) * alpha).astype(np.uint8)
    return rgb
