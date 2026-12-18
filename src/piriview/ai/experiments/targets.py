"""Native selected-label composition; independent of training framework and UI."""

from dataclasses import replace
from types import SimpleNamespace


def selected_target_mask(document, selection, labels, *, allow_subset=False):
    import numpy as np

    masks = {m.segmentation_id: m for m in document.masks}
    if not selection.label_sources:
        return masks.get(selection.segmentation_id)
    sources = dict(selection.label_sources)
    if set(sources) != set(labels):
        raise ValueError("Selected target bindings do not match the task labels")
    first = masks.get(sources[labels[0]])
    if first is None:
        raise ValueError("Selected target segmentation is missing")
    values = np.zeros(first.values.shape, dtype=np.uint16)
    metadata = []
    ai = False
    for index, name in enumerate(labels, 1):
        mask = masks.get(sources[name])
        if (
            mask is None
            or mask.values.shape != values.shape
            or not np.allclose(mask.affine, first.affine, atol=1e-5, rtol=0)
        ):
            raise ValueError(
                "Selected segmentation targets must share the native image grid"
            )
        matches = [label for label in mask.labels if label.name == name]
        if len(matches) != 1:
            raise ValueError("Selected target label is missing or ambiguous")
        label = matches[0]
        selected = mask.values == label.value
        if np.any(selected & (values != 0)):
            raise ValueError(
                "Selected targets overlap; Local nnU-Net currently requires mutually exclusive labels"
            )
        values[selected] = index
        metadata.append(replace(label, value=index))
        ai = (
            ai
            or mask.prediction_provenance is not None
            or any(l.origin == "ai_prediction" for l in mask.labels)
        )
        if not allow_subset and set(np.unique(mask.values)) - {
            0,
            *[l.value for l in mask.labels if l.name in labels],
        }:
            raise ValueError("Unmapped labels cannot silently become background")
    return SimpleNamespace(
        values=values,
        affine=first.affine,
        labels=tuple(metadata),
        prediction_provenance=True if ai else None,
    )
