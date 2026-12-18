"""Read scalar values on the addressed Nav2 plane, before display mapping."""
from dataclasses import dataclass
import numpy as np
from piriview.core.slab import SlabSettings
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.pet import scalar_value_units


@dataclass(frozen=True)
class CursorSample:
    cell_id: int
    row: int
    column: int
    patient_point: tuple | None
    layers: tuple
    projection: str = ""


def cursor_sample(navigation, imaging, cell_id, row, column):
    if not navigation.is_cell_visible(cell_id) or not np.isfinite((row, column)).all():
        return None
    state = navigation.state(cell_id)
    context = navigation.context(cell_id) or {}
    if not state.assigned:
        return None
    identity = context.get("dataset_id", "")
    source = imaging.reference_id(identity)
    dataset = imaging.loaded_dataset(source)
    if dataset is None:
        return None
    slab = SlabSettings(context.get("slab_mode", "Off"), context.get("slab_thickness_mm", 10.))
    plane = imaging.slab_plane(source, state.orientation, state.slice_index, slab, state.oblique).plane
    shape = plane.pixels.shape[:2]
    if not all(-.5 <= v < n-.5 for v, n in zip((row, column), shape)):
        return None
    r, c = (int(np.floor(v+.5)) for v in (row, column))
    point = plane.geometry.patient_point(r, c) if plane.geometry else None
    caption = f"{slab.mode.value} {slab.thickness_mm:g} mm · 2D" if slab.mode.value != "Off" else ""
    if not isinstance(dataset, LoadedImageDataset) or plane.pixels.ndim != 2:
        return CursorSample(cell_id, r, c, point, (("Image", None, "No scalar values"),), caption)
    def value(pixels):
        number = float(pixels[r, c]) if pixels is not None else float("nan")
        return number if np.isfinite(number) else None
    units = scalar_value_units(dataset)
    recipe = imaging.fusion_descriptor(identity)
    layers = (("CT" if recipe else dataset.modality or "Image", value(plane.pixels), units),)
    if recipe:
        overlay = imaging.loaded_dataset(recipe.overlay_dataset_id)
        if overlay is None:
            return CursorSample(cell_id, r, c, point, (*layers, ("Overlay", None, "Unavailable")), caption)
        pixels = imaging.fusion_overlay(identity, state.orientation, state.slice_index, slab, state.oblique)
        layers += (("Overlay", value(pixels), scalar_value_units(overlay)),)
    return CursorSample(cell_id, r, c, point, layers, caption)
