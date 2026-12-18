"""Shared bounded native-grid prediction overlay for single-case and batch review."""
import json
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap


def draw_prediction_preview(preview, legend, pending, k, *, guided=False):
    source_k = pending.source.slice_index if pending.source.slice_index is not None else k
    plane = pending.source.snapshot.values[source_k]
    native_shape = plane.shape
    step = max(1, (max(native_shape) + 1023) // 1024)
    plane = plane[::step, ::step]
    label_plane = pending.labels.values[k, ::step, ::step]
    grey = np.clip((plane.astype(float) + 1000) * (255 / 2000), 0, 255).astype(np.uint8)
    rgb = np.repeat(grey[..., None], 3, axis=2)
    colours = ((255, 90, 60), (60, 210, 255), (255, 210, 60), (180, 100, 255), (70, 240, 130))
    labels = json.loads(pending.evidence_json)['model']['component']['outputs'][0]['labels']
    names = []
    for i, label in enumerate(v for v in labels if v['value'] != 0):
        colour = colours[i % len(colours)]
        mask = label_plane == label['value']
        rgb[mask] = (rgb[mask] * .45 + np.asarray(colour) * .55).astype(np.uint8)
        names.append(label['name'].replace('_', ' ') if guided else f'{label["value"]}: {label["name"]} (RGB {colour})')
    image = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888).copy()
    spacing = pending.labels.spacing_zyx
    width, height = native_shape[1] * spacing[2], native_shape[0] * spacing[1]
    scale = min(max(1, preview.width()) / width, max(1, preview.height()) / height)
    preview.setPixmap(QPixmap.fromImage(image).scaled(max(1, int(width * scale)), max(1, int(height * scale)),
                      Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation))
    coverage = ('full volume' if pending.source.slice_index is None else 'this slice only') if guided else pending.labels.coverage
    legend.setText(f'Original axial slice {source_k+1}; {coverage}; display window −1000 to 1000 HU.\n' + '; '.join(names))
