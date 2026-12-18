"""Read-only thumbnail requests. Workers never touch live navigation or caches."""
from dataclasses import dataclass, replace
import math
import numpy as np

from piriview.core.display import PetDisplay
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.fusion.sampling import sample_plane
from piriview.imaging.dicom_loader import load_dicom_preview
from piriview.imaging.file_models import GridReference, ImageKind
from piriview.imaging.models import DicomSeriesDescriptor, LoadedImageDataset
from piriview.imaging.mpr import extract_plane
from piriview.imaging.transforms import RigidTransform
from piriview.rendering.grayscale import render_grayscale_slice
from piriview.rendering.pet import default_pet_range, render_pet_slice
from piriview.rendering.fusion import render_fusion
from piriview.rendering.segmentation import render_label_overlays
from piriview.segmentation.models import LabelMap, LabelPlane


@dataclass(frozen=True)
class ThumbnailRequest:
    descriptor: object
    revision: tuple[int, int, int]
    dataset: LoadedImageDataset | GridReference | None
    overlay: LoadedImageDataset | None = None
    mapping: RigidTransform | None = None
    native_mask: LabelMap | None = None


@dataclass(frozen=True)
class Thumbnail:
    rgb: np.ndarray
    pixel_spacing: tuple[float, float]


def render_thumbnail(request: ThumbnailRequest) -> Thumbnail:
    dataset = request.dataset
    if dataset is None:
        if not isinstance(request.descriptor, DicomSeriesDescriptor):
            raise ValueError("Preview source is unavailable")
        dataset = load_dicom_preview(request.descriptor)
    index = dataset.slice_count // 2
    defaults = (getattr(dataset,'masked_metadata',None) or {}).get('display_defaults',{})
    if defaults.get('initial_indices'):
        index = defaults['initial_indices'][0]
    plane = extract_plane(dataset, "axial", index)
    stride = max(1, math.ceil(max(plane.pixels.shape) / 256))
    pixels = plane.pixels[::stride, ::stride]
    spacing = tuple(v * stride for v in plane.pixel_spacing)
    if isinstance(dataset, GridReference):
        if dataset.kind == ImageKind.COLOR:
            rgb = dataset.color_frames[index, ::stride, ::stride, :3]
        elif request.native_mask is not None:
            mask = request.native_mask
            rgb = render_label_overlays(np.zeros(pixels.shape, dtype=np.uint8),
                (LabelPlane(mask.values[index, ::stride, ::stride], mask.labels, 1.),))
        else:
            raise ValueError("Segmentation preview is unavailable")
    elif isinstance(request.descriptor, FusionSeriesDescriptor):
        recipe, overlay = request.descriptor, request.overlay
        if overlay is None or overlay.mpr_geometry is None or plane.geometry is None or request.mapping is None:
            raise ValueError("Fusion preview requires both source grids and their alignment")
        geometry = replace(plane.geometry,
            row_step=tuple(v * stride for v in plane.geometry.row_step),
            column_step=tuple(v * stride for v in plane.geometry.column_step))
        sampled = sample_plane(overlay.volume, overlay.mpr_geometry, geometry, pixels.shape, request.mapping)
        rgb = render_fusion(pixels, sampled, center=recipe.window_center, width=recipe.window_width,
            pet=recipe.pet_display, display=replace(recipe.display, curtain_enabled=False, overlay_visible=True),
            invert_base=dataset.invert_grayscale, invert_overlay=overlay.invert_grayscale)
    elif dataset.modality.strip().upper() in {"PT", "PET"}:
        rgb = render_pet_slice(pixels, PetDisplay(*default_pet_range(pixels)), invert=dataset.invert_grayscale)
    else:
        gray = render_grayscale_slice(pixels, window_center=defaults.get('window_center',dataset.window_center),
            window_width=defaults.get('window_width',dataset.window_width), invert=dataset.invert_grayscale)
        rgb = np.repeat(gray[..., None], 3, axis=2)
    if getattr(dataset,'masked_metadata',None):
        rgb = rgb.copy()
        rgb[~np.isfinite(pixels)] = 0
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    rgb.flags.writeable = False
    return Thumbnail(rgb, spacing)
