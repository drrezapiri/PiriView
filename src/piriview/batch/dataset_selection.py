"""Lossless object selection for Dataset publication using project-owned records."""
from dataclasses import replace

from piriview.core.workspace import WorkspacePresentation
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.navigation.service import NavigationService
from piriview.quantification.history import AnalysisArchive
from piriview.three_d.models import SceneState


def select_document(document, bindings, selection):
    images = {b.dataset_id for b in bindings}
    masks = {m.segmentation_id: m for m in document.masks}
    whole = selection.image_ids is None and selection.segmentation_ids is None
    explicit_images = images if whole else set(selection.image_ids or ())
    selected_masks = set(masks) if whole else set(selection.segmentation_ids or ())
    if not explicit_images <= images or not selected_masks <= masks.keys():
        raise ValueError('Dataset selection contains an unknown image or segmentation')
    if not explicit_images and not selected_masks:
        raise ValueError('Select an image, fusion, segmentation or whole case; fields alone are not scientific content')
    required = set(explicit_images)
    for identity in selected_masks:
        mask = masks[identity]
        required |= ({mask.target_dataset_id} | {a.target_dataset_id for a in mask.image_associations}) & images
    # Retain a reviewed fusion as a relation between its two quantitative sources.
    for series in document.series:
        d = series.descriptor
        if isinstance(d, FusionSeriesDescriptor) and required & {d.base_dataset_id, d.overlay_dataset_id}:
            required |= {d.base_dataset_id, d.overlay_dataset_id}
    projected = not whole and (required != images or selected_masks != set(masks))
    record = dict(whole_case=whole, images=sorted(explicit_images), segmentations=sorted(selected_masks),
                  required_images=sorted(required - explicit_images), fields=list(selection.field_ids),
                  projected=projected, label_subset=False)
    if not projected:
        return document, bindings, record
    # Region/results evidence is not guessed when a partial project is selected.
    if document.measurements or document.analyses.records or document.analyses.presets:
        raise ValueError('This case has saved ROI/Statistics evidence; select the whole case to preserve it')
    kept_masks = tuple(m for m in document.masks if m.segmentation_id in selected_masks)
    native = {m.native_view_id for m in kept_masks} | {m.target_dataset_id for m in kept_masks}
    kept = []
    for series in document.series:
        d = series.descriptor
        if d.dataset_id in required | native or (isinstance(d, FusionSeriesDescriptor)
                and {d.base_dataset_id, d.overlay_dataset_id} <= required):
            kept.append(series)
    keys = {key for series in kept for key in series.file_keys}
    ids = {s.descriptor.dataset_id for s in kept}
    links = tuple(link for link in document.links if link.first_dataset_id in ids and link.second_dataset_id in ids)
    navigation = NavigationService(); navigation.select_cell(0)
    return replace(document, sources=tuple(s for s in document.sources if s.key in keys),
        series=tuple(kept), masks=kept_masks, links=links, navigation=navigation.workspace_snapshot(),
        ui_state=WorkspacePresentation(), workspace_state=None, segment_selection=None, three_d_scene=SceneState(),
        analyses=AnalysisArchive()), tuple(b for b in bindings if b.dataset_id in required), record
