"""Reviewed recipe snapshots and display-only scalar-overlay mapping for 3D."""
import numpy as np
from piriview.core.display import PetDisplay
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.three_d.geometry import scene_affine
from piriview.three_d.models import SceneFusion, SceneImage
from piriview.imaging.pet import scalar_value_units


def fusion_choices(imaging, base_ids):
    result = []
    for recipe in imaging.series():
        if not isinstance(recipe, FusionSeriesDescriptor) or recipe.base_dataset_id not in base_ids:
            continue
        try:
            imaging.validate_fusion_pair(recipe.base_dataset_id, recipe.overlay_dataset_id)
            mapping = imaging.image_coordinate_mapping(recipe.overlay_dataset_id, recipe.base_dataset_id)
            if mapping.transform is not None:
                result.append(recipe)
        except (KeyError, ValueError):
            continue
    return tuple(result)


def fusion_snapshots(imaging, images):
    bases = {image.dataset_id: image for image in images}
    result = []
    for recipe in fusion_choices(imaging, bases):
        pet = imaging.load_series(recipe.overlay_dataset_id)
        ct = imaging.load_series(recipe.base_dataset_id)
        mapping = imaging.image_coordinate_mapping(pet.dataset_id, ct.dataset_id).transform
        # Recipe PET -> CT, followed by the already reviewed CT -> scene mapping.
        # This explicit recipe bridge does not create a transitive imaging link.
        from piriview.imaging.transforms import RigidTransform
        ct_source_affine = scene_affine(ct.mpr_geometry, RigidTransform())
        affine = bases[ct.dataset_id].affine @ np.linalg.inv(ct_source_affine) @ scene_affine(pet.mpr_geometry, mapping)
        result.append(SceneFusion(recipe.dataset_id, recipe.description, ct.dataset_id,
            SceneImage(pet.dataset_id, pet.description, pet.volume, affine), scalar_value_units(pet),
            recipe.pet_display.minimum, recipe.pet_display.maximum, recipe.pet_display.colormap.value))
    return tuple(result)


def blend_pet_plane(pixels, pet_values, state):
    from piriview.rendering.pet import render_pet_slice
    display = PetDisplay(state.pet_minimum, state.pet_maximum, state.pet_colormap)
    rgb = render_pet_slice(pet_values, display)
    alpha = np.clip((np.nan_to_num(pet_values, nan=display.minimum) - display.minimum)
                    / (display.maximum-display.minimum), 0, 1) * state.pet_opacity
    alpha = np.where(np.isfinite(pet_values), alpha, 0)[..., None]
    base = np.repeat(pixels[..., None], 3, axis=2) if pixels.ndim == 2 else pixels
    return np.asarray(base*(1-alpha)+rgb*alpha, dtype=np.uint8)
