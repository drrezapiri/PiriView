"""3D scene selection and read-only snapshots over existing data owners."""
from dataclasses import replace
import numpy as np

from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.transforms import RigidTransform
from piriview.three_d.geometry import scene_affine
from piriview.three_d.models import FULL_CROP, SceneData, SceneImage, SceneLabel, SceneState
from piriview.three_d.fusion import fusion_choices, fusion_snapshots


def _source_units(dataset):
    if dataset.value_semantics.quantity != 'unknown':
        from piriview.imaging.pet import scalar_value_units
        return scalar_value_units(dataset)
    modality = str(dataset.modality).strip().upper()
    if modality == "CT":
        return "HU"
    if modality in ("PT", "PET"):
        return dataset.pet_units.label
    return "intensity"


class ThreeDService:
    def __init__(self, state=SceneState()):
        self._state = state
        self._revision = 0

    @property
    def state(self):
        return self._state

    @property
    def revision(self):
        return self._revision

    def set_state(self, state, imaging, segmentation):
        if not isinstance(state, SceneState):
            raise TypeError("Expected 3D scene settings")
        state = self.validate(state, imaging, segmentation)
        if (self._state.segmentation_id is not None
                and (state.segmentation_id, state.cut_dataset_id) !=
                    (self._state.segmentation_id, self._state.cut_dataset_id)):
            # A source selection must not carry an old ROI onto a new CT grid.
            state = replace(state, crop_enabled=False, crop_bounds=FULL_CROP,
                            cut_oblique=False, cut_tilt=(0., 0.), cut_offset=0.)
        if state != self._state:
            self._state = state
            self._revision += 1
        return state

    def adopt(self, staged):
        if not isinstance(staged, ThreeDService):
            raise TypeError("Expected staged 3D service")
        self._state = staged.state
        self._revision += 1

    @staticmethod
    def image_sources(mask, imaging):
        result = []
        for binding in mask.image_associations:
            descriptor = imaging.series_by_id(binding.target_dataset_id)
            if descriptor is None:
                continue
            # The mask's reviewed scalar reference is eligible regardless of
            # modality because formats such as NIfTI intentionally load as
            # generic IMAGE. Additional sources remain CT-only until the later
            # PET/fusion stage defines their display and quantitative contract.
            if (binding.target_dataset_id != mask.target_dataset_id
                    and str(descriptor.modality).strip().upper() != "CT"):
                continue
            try:
                dataset = imaging.load_series(binding.target_dataset_id)
            except (ValueError, KeyError):
                continue
            mapping = imaging.image_coordinate_mapping(dataset.dataset_id, mask.target_dataset_id)
            if isinstance(dataset, LoadedImageDataset) and dataset.mpr_geometry is not None and mapping.transform is not None:
                result.append((dataset.dataset_id, dataset.description))
        return tuple(result)

    def options(self, imaging, segmentation):
        result = []
        for mask in segmentation.maps():
            labels = tuple(SceneLabel(x.value, x.name, x.color) for x in mask.labels)
            result.append((mask.segmentation_id, mask.name, labels, self.image_sources(mask, imaging)))
        for recipe in fusion_choices(imaging, {s.dataset_id for s in imaging.series()}):
            result.append((recipe.dataset_id, recipe.description, (),
                           ((recipe.base_dataset_id, imaging.load_series(recipe.base_dataset_id).description),)))
        return tuple(result)

    def validate(self, state, imaging, segmentation):
        if state.segmentation_id is None:
            if state.fusion_id is None:
                return SceneState()
            recipe = imaging.fusion_descriptor(state.fusion_id)
            if recipe is None or recipe not in fusion_choices(imaging, {state.cut_dataset_id}):
                raise ValueError('The saved fused image is unavailable')
            if state.visible_labels or state.label_opacities or state.cut_mode != 'image' or state.cap_mode != 'full':
                raise ValueError('A fusion-only scene needs a full image plane and no segment labels')
            if state.heatmap_source_id is not None:
                raise ValueError('A quantitative heatmap needs a segmentation')
            shape = imaging.load_series(recipe.base_dataset_id).shape
            if state.cut_index >= dict(zip(('axial', 'coronal', 'sagittal'), shape))[state.cut_orientation]:
                raise ValueError('The saved 3D cut plane is outside its source')
            return state
        try:
            mask = segmentation.get(state.segmentation_id)
        except KeyError as error:
            raise ValueError("The saved 3D segmentation is unavailable") from error
        known = {x.value for x in mask.labels}
        if not set(state.visible_labels) <= known:
            raise ValueError("The 3D scene refers to an unknown segment")
        if not {value for value, _ in state.label_opacities} <= known:
            raise ValueError("The 3D opacity refers to an unknown segment")
        images = self.image_sources(mask, imaging)
        if state.fusion_id is not None:
            ct_id = state.cut_dataset_id if state.cut_mode == 'image' else (images[0][0] if images else None)
            if state.fusion_id not in {f.dataset_id for f in fusion_choices(imaging, {ct_id})}:
                raise ValueError('The saved fused image does not match the reviewed CT')
        heatmap_ids = {"image:" + identity for identity, _ in images}
        heatmap_ids.update("pet:" + fusion.dataset_id
                           for fusion in fusion_choices(imaging, {identity for identity, _ in images}))
        if state.heatmap_source_id is not None and state.heatmap_source_id not in heatmap_ids:
            raise ValueError("The saved quantitative heatmap source is unavailable")
        if (state.volume_visible or state.crop_enabled) and not images:
            raise ValueError("CT volume rendering needs an available reviewed scalar-image association")
        if state.cut_mode == "image":
            choices = dict(images)
            if state.cut_dataset_id not in choices:
                raise ValueError("The 3D image plane needs an available reviewed scalar-image association")
            source = imaging.load_series(state.cut_dataset_id)
            shape = source.shape
        else:
            if state.cut_dataset_id is not None:
                raise ValueError("A segmentation plane cannot name an image source")
            shape = mask.values.shape
        counts = dict(zip(("axial", "coronal", "sagittal"), shape))
        if state.cut_index >= counts[state.cut_orientation]:
            raise ValueError("The saved 3D cut plane is outside its source")
        return state

    def default_state(self, imaging, segmentation, segmentation_id=None):
        maps = segmentation.maps()
        recipe = imaging.fusion_descriptor(segmentation_id) if segmentation_id else None
        if recipe is None and not maps:
            recipe = next(iter(fusion_choices(imaging, {s.dataset_id for s in imaging.series()})), None)
        if recipe is not None:
            image = imaging.load_series(recipe.base_dataset_id)
            return SceneState(cut_mode='image', cut_dataset_id=image.dataset_id, cut_index=image.shape[0]//2,
                cap_mode='full', fusion_id=recipe.dataset_id, volume_visible=True, pet_visible=True,
                pet_minimum=recipe.pet_display.minimum, pet_maximum=recipe.pet_display.maximum,
                pet_colormap=recipe.pet_display.colormap.value)
        if not maps:
            return SceneState()
        mask = next((x for x in maps if x.segmentation_id == segmentation_id), maps[0])
        visible = tuple(x.value for x in mask.labels if x.visible)
        images = self.image_sources(mask, imaging)
        mode, identity = ("image", images[0][0]) if images else ("segmentation", None)
        shape = imaging.load_series(identity).shape if identity else mask.values.shape
        return SceneState(mask.segmentation_id, visible, mode, identity, "axial", shape[0] // 2, True)

    def reconciled_state(self, imaging, segmentation):
        if self._state.segmentation_id is None and self._state.fusion_id is None:
            return self.default_state(imaging, segmentation)
        try:
            return self.validate(self._state, imaging, segmentation)
        except ValueError:
            return self.default_state(imaging, segmentation, self._state.segmentation_id)

    def plane_count(self, state, imaging, segmentation):
        state = self.validate(state, imaging, segmentation)
        if state.segmentation_id is None:
            if state.fusion_id is None:
                return 0
        shape = (imaging.load_series(state.cut_dataset_id).shape if state.cut_mode == "image"
                 else segmentation.get(state.segmentation_id).values.shape)
        return dict(zip(("axial", "coronal", "sagittal"), shape))[state.cut_orientation]

    def scene_data(self, imaging, segmentation):
        state = self.validate(self._state, imaging, segmentation)
        if state.segmentation_id is None:
            if state.fusion_id is None:
                raise ValueError('Load a segmentation or create a reviewed fused image before opening 3D')
            image = imaging.load_series(state.cut_dataset_id)
            source = SceneImage(image.dataset_id, image.description, image.volume,
                scene_affine(image.mpr_geometry, RigidTransform()), float(image.window_center or 50.),
                float(image.window_width or 400.), _source_units(image))
            # Empty render-only sentinel: no segmentation owner or mask is invented.
            empty = np.zeros((1, 1, 1), dtype=np.uint8); empty.setflags(write=False)
            return SceneData(state, imaging.fusion_descriptor(state.fusion_id).description, empty,
                source.affine, (), source.values, source.affine, source.dataset_id, source.name,
                source.window_center, source.window_width, (source,), fusion_snapshots(imaging, (source,)))
        mask = segmentation.get(state.segmentation_id)
        labels = tuple(SceneLabel(x.value, x.name, x.color) for x in mask.labels)
        kwargs = {}
        # Package an approved scalar image when available so the child can switch
        # between it and colored segmentation planes without touching live owners.
        # NIfTI has no reliable modality tag and is intentionally loaded as IMAGE.
        choices = self.image_sources(mask, imaging)
        source_id = state.cut_dataset_id if state.cut_dataset_id in dict(choices) else (choices[0][0] if choices else None)
        if source_id is not None:
            image = imaging.load_series(source_id)
            mapping = imaging.image_coordinate_mapping(source_id, mask.target_dataset_id)
            kwargs.update(image_values=image.volume, image_affine=scene_affine(image.mpr_geometry, mapping.transform),
                image_dataset_id=source_id, image_name=image.description,
                window_center=float(image.window_center if image.window_center is not None else 50.),
                window_width=float(image.window_width if image.window_width is not None else 400.))
        available = []
        for identity, name in choices:
            image = imaging.load_series(identity)
            mapping = imaging.image_coordinate_mapping(identity, mask.target_dataset_id)
            available.append(SceneImage(identity, name, image.volume,
                scene_affine(image.mpr_geometry, mapping.transform),
                float(image.window_center if image.window_center is not None else 50.),
                float(image.window_width if image.window_width is not None else 400.),
                _source_units(image)))
        return SceneData(state, mask.name, mask.values, mask.affine, labels,
                         available_images=tuple(available), available_fusions=fusion_snapshots(imaging, available), **kwargs)

    @staticmethod
    def window_defaults(state, imaging):
        if state.cut_mode == 'image':
            image = imaging.load_series(state.cut_dataset_id)
            return (float(image.window_center if image.window_center is not None else 50.),
                    float(image.window_width if image.window_width is not None else 400.))
        return (50., 400.)

    @classmethod
    def restored(cls, state, imaging, segmentation):
        service = cls()
        service._state = service.validate(state, imaging, segmentation)
        return service
