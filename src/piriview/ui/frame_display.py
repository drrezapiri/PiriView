"""Present a controller frame using the same display pipeline in every window."""
import numpy as np
from piriview.imaging.file_models import ImageKind
from piriview.rendering.fusion import render_fusion
from piriview.rendering.grayscale import render_grayscale_slice
from piriview.rendering.pet import render_pet_slice
from piriview.rendering.segmentation import render_label_overlays


def frame_pixels(frame):
    if frame.image_kind == ImageKind.COLOR:
        result = frame.color_pixels
    elif frame.image_kind == ImageKind.SEGMENTATION:
        result = frame.pixels
    elif frame.fusion_display is not None:
        result = render_fusion(frame.pixels, frame.overlay_pixels, center=frame.window_center,
            width=frame.window_width, pet=frame.pet_display, display=frame.fusion_display,
            invert_base=frame.invert_grayscale, invert_overlay=frame.overlay_invert)
    elif frame.pet_display is not None:
        result = render_pet_slice(frame.pixels, frame.pet_display, invert=frame.invert_grayscale)
    else:
        result = render_grayscale_slice(frame.pixels, window_center=frame.window_center,
                                       window_width=frame.window_width, invert=frame.invert_grayscale)
    if frame.orientation == "oblique" and frame.fusion_display is None:
        result = result.copy()
        result[~np.isfinite(frame.pixels)] = 0
    result = render_label_overlays(result, frame.label_planes) if frame.label_planes else result
    if getattr(frame,'excluded_background',False):
        result = result.copy()
        result[~np.isfinite(frame.pixels)] = 0
    return result
