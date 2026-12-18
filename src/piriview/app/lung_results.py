"""Read models for the current MASK-01 workflow; no masks or transforms owned here."""
from dataclasses import dataclass
import json
import re
import numpy as np
from piriview.imaging.transforms import RigidTransform
from piriview.segmentation.models import LabelDisplay, LabelMap

_PREFIX = 'PiriView Lung result: '
_LEGACY = re.compile(r'LUNG-03: Overlay <= [-+0-9.eE]+; MASK-01 anatomy ([^;]+); Fusion ([^;]+)')


def provenance(source, description):
    # Use the existing persisted association/provenance field: no project schema
    # or migration. Older LUNG-03 records retain their exact identity evidence.
    return _PREFIX + json.dumps(dict(kind='perfusion', fusion_id=source.fusion_id,
        background_id=source.background.dataset_id, overlay_id=source.overlay.dataset_id,
        anatomy_id=source.mask.segmentation_id, description=description), sort_keys=True)


def structured_origin(item):
    """Read persisted Lung provenance; legacy text has no structured record."""
    if item.association.startswith(_PREFIX):
        record = json.loads(item.association[len(_PREFIX):])
        if not isinstance(record, dict):
            raise ValueError("Invalid Lung provenance")
        return record
    return None


def origin(item, fusion, copy_id, imaging):
    if item.association.startswith(_PREFIX):
        try:
            record = json.loads(item.association[len(_PREFIX):])
            if (isinstance(record, dict) and record.get('kind') in ('perfusion', 'postprocess')
                    and record.get('background_id') == fusion.base_dataset_id
                    and record.get('overlay_id') == fusion.overlay_dataset_id
                    and record.get('anatomy_id') == copy_id):
                return record['kind']
        except (ValueError, TypeError):pass
    legacy = _LEGACY.fullmatch(item.association)
    if legacy and legacy.group(1) == copy_id:
        recorded = imaging.fusion_descriptor(legacy.group(2))
        if recorded is not None and (recorded.base_dataset_id, recorded.overlay_dataset_id) == (
                fusion.base_dataset_id, fusion.overlay_dataset_id):return 'perfusion'
    return None


@dataclass(frozen=True)
class LungResult:
    segmentation_id: str
    category: str


def workflow(controller, fusion_id):
    fusion = controller.imaging.fusion_descriptor(fusion_id)
    if fusion is None:return None
    sources = tuple(controller.imaging.loaded_dataset(i) for i in
                    (fusion.base_dataset_id, fusion.overlay_dataset_id))
    records = tuple(getattr(s, 'masked_metadata', None) for s in sources)
    if not all(isinstance(r, dict) and r.get('format') == 'PiriView masked volume' for r in records):return None
    copy_id = records[0].get('copied_segmentation', {}).get('segmentation_id')
    original_id = records[0].get('segmentation_id')
    if (not copy_id or not original_id or records[1].get('segmentation_id') != original_id
            or records[1].get('copied_segmentation', {}).get('segmentation_id') != copy_id
            or records[0].get('fusion_id') != records[1].get('fusion_id')
            or not controller.imaging.approved_fusion_pair(fusion.base_dataset_id, fusion.overlay_dataset_id)):
        return None
    return fusion, records, copy_id, original_id


def results(controller, fusion_id):
    context = workflow(controller, fusion_id)
    if context is None:return ()
    fusion, records, copy_id, original_id = context
    entries = []
    for item in controller.segmentation.maps():
        if item.segmentation_id == original_id:category = 'Anatomical source'
        elif item.segmentation_id == copy_id:category = 'MASK-01 copy'
        elif (item.target_dataset_id == fusion.base_dataset_id
              and {fusion.base_dataset_id, fusion.overlay_dataset_id} <=
                  {a.target_dataset_id for a in item.image_associations}):
            category = {'perfusion':'Perfusion', 'postprocess':'POST PROCESS'}.get(origin(item, fusion, copy_id, controller.imaging))
        else:category = None
        if category:entries.append(LungResult(item.segmentation_id, category))
    return tuple(entries)


def display(controller, fusion_id, selected_id, target_id, *, force_visible=True):
    """Resolve every frame against live identities. Never infer mapping from shape."""
    context = workflow(controller, fusion_id)
    if context is None or selected_id not in {r.segmentation_id for r in results(controller, fusion_id)}:return ()
    fusion, records, copy_id, original_id = context
    targets = (fusion.base_dataset_id, fusion.overlay_dataset_id)
    if target_id not in targets:return ()
    item = controller.segmentation.get(selected_id)
    if selected_id == original_id:
        record = records[targets.index(target_id)]
        # Explicit MASK provenance binds both original grid and stable label IDs.
        # It is a derived-image relationship, not a new registration assumption.
        if (list(item.values.shape) != record.get('original_mask_shape')
                or not np.array_equal(item.affine, record.get('original_mask_affine_lps'))):return ()
        applied = {(l['value'], l['label_id']) for l in record.get('labels', ())}
        labels = tuple(l.value for l in item.labels_for(item.target_dataset_id) if (l.value,l.label_id) in applied)
        try:
            base_to_mask = RigidTransform(**records[0]['source_to_mask'])
            target_to_base = controller.imaging.coordinate_transform(target_id, targets[0])
            if target_to_base is None:return ()
            transform = target_to_base.then(base_to_mask)
        except (KeyError, ValueError, TypeError):return ()
        return (LabelDisplay(selected_id, labels, transform, force_visible),) if labels else ()
    labels = tuple(l.value for l in item.labels_for(target_id))
    return (LabelDisplay(selected_id, labels, force_visible=force_visible),) if labels else ()


@dataclass(frozen=True)
class ResultDeletion:
    fusion_id: str
    item: LabelMap
    revision: int
    generation: int


def review_deletion(controller,fusion_id,segmentation_id):
    """Bind confirmation to the current case, workflow and independent result."""
    if not controller.annotations_editable():raise ValueError('This case does not permit segmentation deletion')
    controller.require_presentation_transition()
    if segmentation_id not in {r.segmentation_id for r in results(controller,fusion_id) if r.category=='POST PROCESS'}:
        raise ValueError('Select a POST PROCESS result from the current masked Fusion')
    item=controller.segmentation.validate_deletion(segmentation_id)
    if controller.three_d.state.segmentation_id==segmentation_id:
        raise ValueError('Select another segmentation in the 3D scene before deleting this result')
    if any(p.segmentation_origin is not None and p.segmentation_origin.segmentation_id==segmentation_id
           for p in controller.vascular.annotations.paths):
        raise ValueError('A vessel path references this result; remove that dependency before deletion')
    for descriptor in controller.imaging.series():
        if descriptor.dataset_id==item.native_view_id:
            raise ValueError('A native image canvas references this result; deletion is unavailable')
        source=controller.imaging.loaded_dataset(descriptor.dataset_id)
        record=getattr(source,'masked_metadata',None)
        if isinstance(record,dict) and (record.get('segmentation_id')==segmentation_id
                or record.get('copied_segmentation',{}).get('segmentation_id')==segmentation_id):
            raise ValueError('A masked volume references this result; preserve its source segmentation')
    for other in controller.segmentation.maps():
        if other.segmentation_id==segmentation_id or not other.association.startswith(_PREFIX):continue
        try:record=json.loads(other.association[len(_PREFIX):])
        except (TypeError,ValueError):continue
        if isinstance(record,dict) and segmentation_id in (record.get('source_segmentation_id'),record.get('anatomy_id')):
            raise ValueError('Another Lung result references this segmentation')
    return ResultDeletion(fusion_id,item,controller.segmentation.revision,controller.navigation.presentation_generation)


def delete_result(controller,review):
    current=review_deletion(controller,review.fusion_id,review.item.segmentation_id)
    if (current.item is not review.item or current.revision!=review.revision or current.generation!=review.generation):
        raise ValueError('Case or result changed; review deletion again')
    controller.segmentation.delete_segmentation(review.item.segmentation_id,expected_revision=review.revision)
    controller.segment_tools.changed()
