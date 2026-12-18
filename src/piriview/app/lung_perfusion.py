"""Coordinate Lung intentions through existing imaging/segmentation owners."""
from piriview.core.events import ViewerEvent
from piriview.segmentation import perfusion


def capture(controller, identity):
    if not controller.annotations_editable():
        raise ValueError('This case is open for inspection; segmentation generation is disabled.')
    controller.require_presentation_transition()
    return perfusion.capture(controller.imaging,controller.segmentation,identity)


def source_key(source):
    return (source.fusion_id,source.stamp[:2],id(source.mask.values),source.label_values,
            tuple(source.mask.affine.flat),source.creator.user_id)


def publish(controller, source, result):
    controller.require_presentation_transition()
    current=capture(controller,source.fusion_id)
    if current.stamp!=source.stamp or source_key(current)!=source_key(source):
        raise ValueError('Sources or segmentation changed; generate again.')
    controller.segmentation.add_snapshots((result,),expected_revision=source.stamp[2])
    controller.segmentation.select((result.segmentation_id,1))
    controller._emit(ViewerEvent(topic='segments_changed'))


def preview_target(controller, source):
    from piriview.imaging.mpr import extract_plane
    from piriview.imaging.oblique import plane_geometry
    cell=controller.active_cell_id()
    if cell is None or cell in controller.derived_views:
        raise ValueError('Select a Lung image view for preview.')
    nav=controller.navigation
    identity=(nav.context(cell) or {}).get('dataset_id')
    if identity not in (source.fusion_id,source.background.dataset_id,source.overlay.dataset_id):
        raise ValueError('Select Fusion, Background or Overlay for preview.')
    reference=controller.imaging.reference_id(identity)
    transform=controller.imaging.coordinate_transform(reference,source.background.dataset_id)
    if transform is None:raise ValueError('Preview has no approved physical mapping.')
    state=nav.state(cell)
    if state.oblique is not None:
        plane=plane_geometry(state.oblique,state.slice_index)
        shape=state.oblique.shape
    else:
        image=extract_plane(controller.imaging.loaded_dataset(reference),state.orientation,state.slice_index)
        plane,shape=image.geometry,image.pixels.shape
    if plane is None:raise ValueError('Preview requires valid image geometry.')
    return cell,plane,shape,transform
