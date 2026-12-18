"""Resolve palette selection through existing association/alignment authorities."""

from piriview.vascular.models import PathSource
from piriview.vascular.segmentation_geometry import MaskBinding


def segmentation_binding(controller, source, identity=None, label_id=None):
    segmentation = controller.segmentation
    try:
        mask, label = segmentation.label(identity)
    except (KeyError, ValueError) as error:
        raise ValueError(
            "Select an existing segmentation label in the Segmentation Palette"
        ) from error
    if label_id is not None and label.label_id != label_id:
        raise ValueError("Originating segmentation label is missing")
    if not any(l.value == label.value for l in mask.labels_for(source.image_id)):
        raise ValueError("Selected label is not associated with this source image")
    data = controller.imaging.loaded_dataset(source.image_id)
    if (
        data is None
        or data.mpr_geometry is None
        or PathSource.from_dataset(data) != source
    ):
        raise ValueError("Path source image is missing or has changed geometry")
    mapping = segmentation.mapping(
        mask, source.image_id, controller.imaging.image_coordinate_mapping
    )
    if mapping.transform is None:
        raise ValueError("Segmentation needs an approved physical coordinate mapping")
    if mask.values.ndim != 3:
        raise ValueError("A valid original 3D segmentation is required")
    token = segmentation.quantitative_token(mask.segmentation_id)
    key = (
        controller.vascular.annotations.case_id,
        source,
        controller.imaging.catalog_revision,
        mask.segmentation_id,
        label.value,
        label.label_id,
        token,
        tuple(map(float, mask.affine.flat)),
        mask.target_dataset_id,
        mapping.transform,
        controller.imaging.alignment_revision,
    )
    return MaskBinding(key, mask, label.value, label.label_id, mapping.transform)
