"""Pure presentation of discrete labels on scalar, RGB or fused backgrounds."""
import numpy as np


def render_label_overlays(image, layers):
    rgb = np.repeat(image[..., None], 3, axis=2) if image.ndim == 2 else image.copy()
    for layer in layers:
        for label in layer.labels:
            if label.visible:
                mask = layer.values == label.value
                rgb[mask] = np.rint(rgb[mask] * (1 - layer.opacity) + np.asarray(label.color) * layer.opacity)
    return rgb.astype(np.uint8, copy=False)
