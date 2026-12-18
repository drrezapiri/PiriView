"""A read-only import draft with its own addressed Nav2 preview cell."""
from dataclasses import dataclass
import numpy as np

from piriview.imaging.file_models import GridReference, ImageKind
from piriview.imaging.mpr import ImagePlane, extract_plane
from piriview.navigation.service import NavigationService
from piriview.rendering.window_level import default_window_level
from piriview.segmentation.service import SegmentationService
from piriview.segmentation.models import LabelPlane
from piriview.imaging.coordinate_mapping import image_coordinate_mapping
from piriview.imaging.pet import is_pet_modality
from piriview.core.display import PetDisplay
from piriview.rendering.pet import default_pet_range


@dataclass(frozen=True)
class ImportPreviewFrame:
    plane: ImagePlane
    window_center: float
    window_width: float
    invert: bool
    kind: ImageKind
    color_pixels: np.ndarray | None
    label_planes: tuple[LabelPlane, ...]
    pet_display: PetDisplay | None = None


class ImportPreviewSession:
    def __init__(self, imaging, prepared):
        self.imaging = imaging
        self._replace_workspace = prepared.replace_workspace
        self.navigation = NavigationService(cell_count=1)
        self.navigation.select_cell(0)
        self._datasets = {item.dataset_id: item for item in prepared.datasets}
        self._segments = SegmentationService()
        self._segments.commit(prepared.segmentations, replace_workspace=True)
        sources = {item.dataset_id: item.description
                   for item in (*prepared.descriptors, *prepared.retained_descriptors)}
        for item in prepared.segmentations:
            for identity in (item.target_dataset_id, *(a.target_dataset_id for a in item.image_associations)):
                if identity not in sources:
                    descriptor = imaging.series_by_id(identity)
                    sources[identity] = descriptor.description if descriptor else identity
        self.sources = tuple(sources.items())

    def mapping(self, source_id, target_id):
        source = self._datasets.get(source_id) or self.imaging.loaded_dataset(source_id)
        target = self._datasets.get(target_id) or self.imaging.loaded_dataset(target_id)
        link = None if self._replace_workspace else self.imaging.coordinate_link(source_id, target_id)
        return image_coordinate_mapping(source, target, link)

    def association_status(self, cell_id):
        identity = (self.navigation.context(cell_id) or {}).get("dataset_id")
        return "\n".join(f"{name}: {description}" for _, name, description, *_ in self._segments.options(identity, self.mapping))

    def dataset(self, cell_id):
        identity = (self.navigation.context(cell_id) or {}).get("dataset_id")
        return self._datasets.get(identity) or self.imaging.loaded_dataset(identity)

    def select_source(self, cell_id, identity):
        dataset = self._datasets.get(identity) or self.imaging.loaded_dataset(identity)
        if dataset is None:
            self.navigation.clear_cell(cell_id)
            return
        window = (dataset.window_center, dataset.window_width) if isinstance(dataset, GridReference) else default_window_level(
            dataset.volume, preferred_center=dataset.window_center, preferred_width=dataset.window_width)
        context = {"dataset_id": identity, "modality": dataset.modality,
                     "window_center": window[0], "window_width": window[1],
                     "slice": dataset.slice_count // 2, "slice_count": dataset.slice_count}
        if not isinstance(dataset, GridReference) and is_pet_modality(dataset.modality):
            low, high = default_pet_range(dataset.volume)
            context.update(pet_min=low, pet_max=high, pet_colormap="Hot")
        self.navigation.assign_series(cell_id, next(i for i, source in enumerate(self.sources) if source[0] == identity), context=context)

    def set_plane(self, cell_id, orientation, index):
        dataset = self.dataset(cell_id)
        if dataset is None:
            return
        # Extraction validates the requested plane before Nav2 is changed.
        plane = extract_plane(dataset, orientation, index)
        self.navigation.set_orientation(cell_id, orientation, slice_count=plane.slice_count)
        self.navigation.set_slice(cell_id, index)

    def frame(self, cell_id):
        dataset = self.dataset(cell_id)
        if dataset is None:
            return None
        state = self.navigation.state(cell_id)
        plane = extract_plane(dataset, state.orientation, state.slice_index)
        grid = isinstance(dataset, GridReference)
        return ImportPreviewFrame(plane, state.window_center, state.window_width, dataset.invert_grayscale,
            dataset.kind if grid else ImageKind.SCALAR,
            dataset.color_frames[state.slice_index] if grid and dataset.color_frames is not None else None,
            self._segments.planes(dataset.dataset_id, plane.geometry, plane.pixels.shape, self.mapping),
            self.navigation.pet_display(cell_id) if is_pet_modality(dataset.modality) else None)
