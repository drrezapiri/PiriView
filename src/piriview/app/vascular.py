"""Physical image-plane access for vascular intentions; existing owners stay authoritative."""
from piriview.core.slab import SlabMode
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.mpr import extract_plane
from piriview.imaging.oblique import plane_geometry
from piriview.vascular.models import PathSource
from piriview.vascular.projection import PathPlane


def path_plane(controller, cell_id):
    if cell_id in controller.derived_views:
        return None
    nav, imaging = controller.navigation, controller.imaging
    if cell_id is None or not nav.is_cell_visible(cell_id):
        return None
    state = nav.state(cell_id)
    identity = (nav.context(cell_id) or {}).get('dataset_id')
    if not state.assigned or imaging.fusion_descriptor(identity) is not None:
        return None
    data = imaging.loaded_dataset(identity)
    if (not isinstance(data, LoadedImageDataset) or
            data.mpr_geometry is None or nav.slab_settings(cell_id).mode != SlabMode.OFF):
        return None
    source = PathSource.from_dataset(data)
    if state.orientation == 'oblique':
        geometry, shape = plane_geometry(state.oblique, state.slice_index), state.oblique.shape
        spacing = state.oblique.step_mm
    else:
        image = extract_plane(data, state.orientation, state.slice_index)
        geometry, shape = image.geometry, image.pixels.shape[:2]
        spacing = data.mpr_geometry.spacing[{'axial': 0, 'coronal': 1, 'sagittal': 2}[state.orientation]]
    if geometry is None:
        return None
    return PathPlane(source, geometry, shape, spacing / 2.,
                     (identity, state.orientation, state.slice_index, state.oblique, imaging.catalog_revision,
                      nav.view_transform(cell_id)))
