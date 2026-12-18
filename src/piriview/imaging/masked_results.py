"""Read-only identities for MASK results; no numerical or segmentation ownership."""
from dataclasses import dataclass

from piriview.fusion.models import FusionSeriesDescriptor


@dataclass(frozen=True)
class MaskedGroup:
    fusion_id: str
    base_id: str
    overlay_id: str
    segmentation_id: str


def masked_groups(imaging):
    """Recover dev198 groups from their exact Fusion endpoints and shared copy ID."""
    groups=[]
    for recipe in imaging.series():
        if not isinstance(recipe,FusionSeriesDescriptor):continue
        base=imaging.loaded_dataset(recipe.base_dataset_id)
        overlay=imaging.loaded_dataset(recipe.overlay_dataset_id)
        a=getattr(base,'masked_metadata',None) or {}
        b=getattr(overlay,'masked_metadata',None) or {}
        copied=a.get('copied_segmentation',{}).get('segmentation_id')
        if (copied and copied==b.get('copied_segmentation',{}).get('segmentation_id')
                and a.get('fusion_id') and a.get('fusion_id')==b.get('fusion_id')
                and a.get('segmentation_id')==b.get('segmentation_id')
                and a.get('labels')==b.get('labels')
                and imaging.approved_fusion_pair(recipe.base_dataset_id,recipe.overlay_dataset_id)):
            groups.append(MaskedGroup(recipe.dataset_id,recipe.base_dataset_id,recipe.overlay_dataset_id,copied))
    return tuple(groups)


def is_masked_result(imaging,dataset_id):
    recipe=imaging.fusion_descriptor(dataset_id)
    if recipe:return any(g.fusion_id==dataset_id for g in masked_groups(imaging))
    return bool(getattr(imaging.loaded_dataset(dataset_id),'masked_metadata',None))
