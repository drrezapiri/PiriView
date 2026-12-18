"""Plan a workspace-only catalogue change on the owner thread."""
from dataclasses import dataclass, replace
import numpy as np

from piriview.fusion.models import FusionSeriesDescriptor
from piriview.three_d.service import ThreeDService


@dataclass(frozen=True)
class RemovalPlan:
    dataset_id: str
    stamp: tuple
    series: tuple
    deleted_masks: tuple
    shared_masks: tuple
    affected_cells: tuple
    annotations: int
    paths: int
    reset_scene: bool
    description: str


def _reanchor(imaging, mask, memberships):
    old = mask.target_dataset_id
    for binding in memberships:
        new = binding.target_dataset_id
        transform = imaging.image_coordinate_mapping(old, new).transform
        if transform is None:
            continue
        # Every other membership must retain its previous physical mapping.
        for other in memberships:
            original = imaging.image_coordinate_mapping(old, other.target_dataset_id).transform
            following = imaging.image_coordinate_mapping(new, other.target_dataset_id).transform
            if original is None and following is None:
                continue
            if original is None or following is None or not transform.then(following).then(original.inverse()).is_identity:
                break
        else:
            if mask.prediction_provenance or (not transform.is_identity and
                    (mask.geometry_provenance or imaging.series_by_id(mask.native_view_id)
                     or any(l.key_contours for l in mask.labels))):
                continue
            matrix = np.eye(4)
            matrix[:3, :3] = np.reshape(transform.rotation, (3, 3))
            matrix[:3, 3] = transform.translation
            return replace(mask, target_dataset_id=new, associations=memberships,
                           affine=matrix @ mask.affine, association=(mask.association +
                               f' · Previous coordinate reference {old}; reviewed mapping to {new}'))
    raise ValueError(f'{mask.name} needs its coordinate reference. No reviewed replacement preserves its geometry and provenance.')


def prepare(c, identity):
    c.batch.require_inactive()
    c.require_presentation_transition()
    if c.vascular.draft or c.measurements.transaction_active:
        raise ValueError('Finish or cancel the current annotation before removing a series.')
    descriptor = c.imaging.series_by_id(identity)
    if descriptor is None:
        raise ValueError('The series is no longer in the workspace.')
    fusions = [s for s in c.imaging.series() if isinstance(s, FusionSeriesDescriptor)
               and identity in (s.base_dataset_id, s.overlay_dataset_id)]
    removed = {identity, *(s.dataset_id for s in fusions)}
    deleted, shared = [], []
    for mask in c.segmentation.maps():
        members = mask.image_associations
        remaining = tuple(a for a in members if a.target_dataset_id not in removed)
        if remaining == members and mask.target_dataset_id not in removed:
            continue
        if members and not remaining:
            c.segmentation.validate_deletion(mask.segmentation_id)
            deleted.append(mask)
        else:
            if c.segmentation.is_read_only_mask(mask.segmentation_id):
                raise ValueError(f'{mask.name} is a reference-only segmentation.')
            shared.append(_reanchor(c.imaging, mask, remaining) if mask.target_dataset_id in removed
                          else replace(mask, associations=remaining))
    # Independent segmentation canvases are synthetic catalogue entries. A
    # surviving mask cannot lose its native view merely by removing a row.
    for mask in deleted:
        if c.imaging.series_by_id(mask.native_view_id):
            removed.add(mask.native_view_id)
    for mask in c.segmentation.maps():
        if mask.native_view_id == identity and mask.segmentation_id not in {m.segmentation_id for m in deleted}:
            raise ValueError('This native canvas belongs to a surviving segmentation.')
    affected = {m.segmentation_id for m in (*shared, *deleted)}
    c.segmentation.check_removal_history(affected, removed)
    cells = tuple((domain, row['cell_id']) for domain, snap in c.navigation.presentation_snapshots().items()
                  for row in snap['cells'] if (row['context'] or {}).get('dataset_id') in removed)
    records = sum(c.measurements.depends_on_series(r, removed) for r in c.measurements.records())
    paths = sum(p.source.image_id in removed for p in c.vascular.annotations.paths)
    state = c.three_d.state
    reset = (state.segmentation_id in affected or state.fusion_id in removed or state.cut_dataset_id in removed
             or any(state.heatmap_source_id in ('image:'+s, 'pet:'+s) for s in removed))
    return RemovalPlan(identity, c.project_stamp(), tuple(sorted(removed)), tuple(deleted), tuple(shared),
                       cells, records, paths, reset, descriptor.description or identity)


def commit(c, reviewed):
    if reviewed.stamp != c.project_stamp():
        raise ValueError('Workspace changed. Review series removal again.')
    plan = prepare(c, reviewed.dataset_id)
    removed = frozenset(plan.series)
    order = {s.dataset_id: i for i, s in enumerate(s for s in c.imaging.series() if s.dataset_id not in removed)}
    nav = c.navigation.stage_series_removal(removed, order)
    annotations = c.measurements.stage_series_removal(removed, c.vascular)
    # AI jobs and other registered source owners may veto the whole transaction.
    images = c.imaging.stage_series_removal(removed)
    masks = c.segmentation.stage_series_removal(plan.deleted_masks, plan.shared_masks, removed)
    c.imaging.prepare_catalog_change()
    if plan.stamp != c.project_stamp():
        raise ValueError('Workspace changed. Review series removal again.')
    c.imaging.publish_series_removal(images)
    c.segmentation.publish_series_removal(masks)
    c.navigation.publish_series_removal(nav)
    c.measurements.publish_series_removal(annotations, c.vascular)
    for cell in tuple(c.derived_views):
        if any(v.cell_id == cell for v in annotations.removed_views):
            del c.derived_views[cell]
    if plan.reset_scene:
        c.three_d.adopt(ThreeDService())
    from piriview.core.events import ViewerEvent
    c._emit(ViewerEvent(topic='datasets_changed', payload={'removed_series': plan.series}))
