"""Capture and validate the selected Lung result through existing data owners."""
from dataclasses import dataclass
import numpy as np
from piriview.core.snapshots import QuantitativeSnapshot
from piriview.quantification.models import Grid
from piriview.imaging.masked_volume import affine as image_affine
from piriview.segmentation.perfusion_fraction import resolve_roles
from . import lung_results


@dataclass(frozen=True)
class QuickInput:
    snapshot: QuantitativeSnapshot
    classes: tuple[int, int]
    key: tuple
    name: str


def capture(controller, fusion_id, selected_id):
    if not fusion_id:
        raise ValueError('Load a masked Lung Fusion.')
    context = lung_results.workflow(controller, fusion_id)
    if context is None:
        raise ValueError('Load a verified masked Lung Fusion.')
    if not selected_id:
        raise ValueError('Select a perfusion segmentation.')
    selection = controller.segmentation.selected
    if selection is None or selection[0] != selected_id:
        raise ValueError('Select a perfusion segmentation.')
    fusion, records, copy_id, _ = context
    item = controller.segmentation.get(selected_id)
    kind = lung_results.origin(item, fusion, copy_id, controller.imaging)
    if kind not in ('perfusion', 'postprocess'):
        raise ValueError('Select an original or POST PROCESS perfusion segmentation.')
    record = lung_results.structured_origin(item)
    if record is not None:
        recorded = controller.imaging.fusion_descriptor(record.get('fusion_id'))
        if (recorded is None or (recorded.base_dataset_id, recorded.overlay_dataset_id) !=
                (fusion.base_dataset_id, fusion.overlay_dataset_id)):
            raise ValueError('Perfusion source provenance is invalid.')
        if kind == 'postprocess' and (not record.get('source_segmentation_id') or not isinstance(record.get('package'), dict)):
            raise ValueError('POST PROCESS provenance is invalid.')
    roles = resolve_roles(item, record or {})
    classes = tuple(v for v, _ in roles)
    targets = (fusion.base_dataset_id, fusion.overlay_dataset_id)
    if (item.target_dataset_id != targets[0] or any(not set(classes) <=
            {l.value for l in item.labels_for(target)} for target in targets)):
        raise ValueError('Perfusion segmentation is not associated with the loaded masked Fusion.')
    grid = Grid(tuple(item.values.shape), tuple(float(v) for v in item.affine.flat))
    background = controller.imaging.loaded_dataset(targets[0])
    if (background is None or item.values.shape != background.shape
            or not np.allclose(grid.matrix, image_affine(background), rtol=0, atol=1e-6)
            or any(not np.allclose(grid.matrix, r['copied_segmentation'].get('affine_lps'), rtol=0, atol=1e-6)
                   for r in records)):
        raise ValueError('Perfusion segmentation geometry does not match its masked source.')
    snapshot = controller.segmentation.acquire_quantitative_snapshot(
        selected_id, controller.segmentation.revision, classes[0])
    key = (controller.navigation.presentation_generation, fusion_id, targets, copy_id,
           controller.imaging.catalog_revision, controller.imaging.alignment_revision,
           selected_id, controller.segmentation.quantitative_token(selected_id),
           snapshot.storage_key, grid, roles, item.association, item.image_associations)
    return QuickInput(snapshot, classes, key, item.name)
