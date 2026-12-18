"""Typed 3D scene settings and immutable render-package records."""
from dataclasses import dataclass, replace
from math import isfinite


ORIENTATIONS = ("axial", "coronal", "sagittal")
CUT_MODES = ("segmentation", "image")
VOLUME_PRESETS = ("lung", "soft_tissue", "bone")
VOLUME_QUALITIES = ("interactive", "balanced", "high")
VOLUME_MODES = ("composite", "mip", "minip")
SURFACE_SMOOTHING = ("off", "light", "medium", "strong")
HEATMAP_COLORMAPS = ("Hot", "Grayscale", "Inverse Gray", "Rainbow")
FULL_CROP = (0., 1., 0., 1., 0., 1.)


@dataclass(frozen=True)
class SceneState:
    segmentation_id: str | None = None
    visible_labels: tuple[int, ...] = ()
    cut_mode: str = "segmentation"
    cut_dataset_id: str | None = None
    cut_orientation: str = "axial"
    cut_index: int = 0
    cut_visible: bool = True
    clip_enabled: bool = True
    keep_positive: bool = True
    cap_mode: str = "segments"
    window_center: float | None = None
    window_width: float | None = None
    surface_opacity: float = 1.0
    label_opacities: tuple[tuple[int, float], ...] = ()
    volume_visible: bool = False
    volume_preset: str = "soft_tissue"
    volume_opacity: float = 0.35
    volume_quality: str = "balanced"
    volume_mode: str = "composite"
    projection_center: float = 50.
    projection_width: float = 400.
    crop_enabled: bool = False
    crop_box_visible: bool = True
    crop_bounds: tuple[float, ...] = FULL_CROP
    cut_oblique: bool = False
    cut_tilt: tuple[float, float] = (0., 0.)
    cut_offset: float = 0.
    fusion_id: str | None = None
    pet_visible: bool = False
    pet_minimum: float = 0.
    pet_maximum: float = 8.
    pet_colormap: str = 'Hot'
    pet_opacity: float = .5
    pet_mode: str = 'composite'
    pet_plane: bool = True
    cut_handles: bool = False
    surface_smoothing: str = "off"
    surface_decimation: float = 0.
    heatmap_source_id: str | None = None
    heatmap_minimum: float = 0.
    heatmap_maximum: float = 1.
    heatmap_colormap: str = "Rainbow"
    heatmap_legend: bool = True
    heatmap_mode: str = "surface"
    heatmap_opacity: float = .35
    heatmap_curve: str = "linear"
    heatmap_opacity_points: tuple[tuple[float, float], ...] = ((0., 0.), (1., 1.))

    heatmap_resolution: str = "automatic"

    def __post_init__(self):
        if self.heatmap_resolution not in ("automatic", "original", "balanced", "low"):
            raise ValueError("Invalid heatmap resolution")
        if self.segmentation_id is not None and (not isinstance(self.segmentation_id, str) or not self.segmentation_id):
            raise ValueError("Invalid 3D segmentation identity")
        values = tuple(self.visible_labels)
        if len(values) != len(set(values)) or any(type(v) is not int or v == 0 for v in values):
            raise ValueError("3D labels must be distinct nonzero integers")
        if self.cut_mode not in CUT_MODES or self.cut_orientation not in ORIENTATIONS:
            raise ValueError("Invalid 3D cut-plane setting")
        if self.cut_dataset_id is not None and (not isinstance(self.cut_dataset_id, str) or not self.cut_dataset_id):
            raise ValueError("Invalid 3D cut-plane source")
        if (self.cut_mode == "image") != (self.cut_dataset_id is not None):
            raise ValueError("A 3D image plane needs exactly one image source")
        if type(self.cut_index) is not int or self.cut_index < 0 or type(self.cut_visible) is not bool:
            raise ValueError("Invalid 3D cut-plane position or visibility")
        object.__setattr__(self, "visible_labels", tuple(sorted(values)))
        if type(self.clip_enabled) is not bool or type(self.keep_positive) is not bool:
            raise ValueError("Invalid 3D clipping flag")
        if self.cap_mode not in ("segments", "full"):
            raise ValueError("Invalid 3D cut-face extent")
        if (self.window_center is None) != (self.window_width is None):
            raise ValueError("A 3D window needs both center and width")
        if self.window_center is not None and (
                not _finite_number(self.window_center) or not _finite_number(self.window_width)
                or self.window_width < 1):
            raise ValueError("Invalid 3D display window")
        if not _opacity(self.surface_opacity):
            raise ValueError("Invalid 3D surface opacity")
        pairs = tuple(tuple(pair) for pair in self.label_opacities)
        if (any(len(pair) != 2 or type(pair[0]) is not int or pair[0] == 0
                or not _opacity(pair[1]) for pair in pairs)
                or len({pair[0] for pair in pairs}) != len(pairs)):
            raise ValueError("Invalid 3D label opacity")
        object.__setattr__(self, "label_opacities", tuple(sorted(pairs)))
        if type(self.volume_visible) is not bool:
            raise ValueError("Invalid 3D volume visibility")
        if self.volume_preset not in VOLUME_PRESETS:
            raise ValueError("Invalid 3D volume preset")
        if not _opacity(self.volume_opacity):
            raise ValueError("Invalid 3D volume opacity")
        if self.volume_quality not in VOLUME_QUALITIES:
            raise ValueError("Invalid 3D volume quality")
        if self.volume_mode not in VOLUME_MODES:
            raise ValueError("Invalid 3D volume mode")
        if (not _finite_number(self.projection_center) or not _finite_number(self.projection_width)
                or self.projection_width < 1):
            raise ValueError("Invalid 3D projection window")
        if type(self.crop_enabled) is not bool or type(self.crop_box_visible) is not bool:
            raise ValueError("Invalid CT crop flag")
        bounds = tuple(self.crop_bounds)
        if (len(bounds) != 6 or not all(_finite_number(v) for v in bounds)
                or any(not 0 <= bounds[i] < bounds[i + 1] <= 1 for i in (0, 2, 4))):
            raise ValueError("CT crop bounds must be ordered fractions inside the source")
        object.__setattr__(self, "crop_bounds", bounds)
        if not isinstance(self.cut_tilt, (tuple, list)):
            raise ValueError("Invalid oblique cut-plane tilt")
        tilt = tuple(self.cut_tilt)
        if (type(self.cut_oblique) is not bool or len(tilt) != 2
                or not all(_finite_number(v) and -limit <= v <= limit for v, limit in zip(tilt, (180, 90)))
                or not _finite_number(self.cut_offset) or abs(self.cut_offset) > 1e6):
            raise ValueError("Invalid oblique cut-plane tilt or millimetre offset")
        object.__setattr__(self, "cut_tilt", tilt)
        from piriview.core.display import PetDisplay
        if self.fusion_id is not None and (not isinstance(self.fusion_id, str) or not self.fusion_id.startswith('fusion:')):
            raise ValueError('Invalid 3D fusion identity')
        if not _finite_number(self.pet_minimum) or not _finite_number(self.pet_maximum):
            raise ValueError('Invalid 3D fused-image range')
        PetDisplay(self.pet_minimum, self.pet_maximum, self.pet_colormap)
        if (any(type(v) is not bool for v in (self.pet_visible, self.pet_plane, self.cut_handles))
                or not _opacity(self.pet_opacity) or self.pet_mode not in ('composite', 'mip')):
            raise ValueError('Invalid 3D fused-image display or plane handles')
        if self.pet_visible and self.fusion_id is None:
            raise ValueError('Select a reviewed fused image first')
        if self.pet_visible and self.volume_visible and (self.pet_mode != 'composite' or self.volume_mode != 'composite'):
            raise ValueError('Simultaneous CT/fused volume rendering requires Composite for both layers')
        if self.surface_smoothing not in SURFACE_SMOOTHING:
            raise ValueError("Invalid 3D surface smoothing")
        if not _finite_number(self.surface_decimation) or not 0 <= self.surface_decimation <= .9:
            raise ValueError("Invalid 3D surface decimation")
        if self.heatmap_source_id is not None and (
                not isinstance(self.heatmap_source_id, str)
                or not self.heatmap_source_id.startswith(("image:", "pet:"))):
            raise ValueError("Invalid 3D heatmap source")
        if self.heatmap_source_id is not None and self.segmentation_id is None:
            raise ValueError("A 3D heatmap needs a segmentation")
        if (not _finite_number(self.heatmap_minimum) or not _finite_number(self.heatmap_maximum)
                or self.heatmap_maximum <= self.heatmap_minimum
                or self.heatmap_colormap not in HEATMAP_COLORMAPS
                or type(self.heatmap_legend) is not bool):
            raise ValueError("Invalid 3D heatmap display")
        points = tuple(tuple(point) for point in self.heatmap_opacity_points)
        if (len(points) < 2 or len(points) > 12
                or any(len(point) != 2 or not _finite_number(point[0]) or not _opacity(point[1])
                       for point in points)
                or points[0][0] != 0. or points[-1][0] != 1.
                or any(not 0 <= point[0] <= 1 for point in points)
                or any(a[0] >= b[0] for a, b in zip(points, points[1:]))):
            raise ValueError('Invalid heatmap opacity control points')
        object.__setattr__(self, 'heatmap_opacity_points', points)
        if (self.heatmap_mode not in ('surface', 'volume', 'both')
                or not _opacity(self.heatmap_opacity)
                or self.heatmap_curve not in ('linear', 'uniform', 'custom')):
            raise ValueError('Invalid volumetric heatmap display')
        if self.heatmap_volume_enabled and (
                self.volume_visible and self.volume_mode != 'composite'
                or self.pet_visible and self.pet_mode != 'composite'):
            raise ValueError('Volumetric heatmap blending requires Composite for visible CT/fused volumes')

    @property
    def heatmap_volume_enabled(self):
        return self.heatmap_source_id is not None and self.heatmap_mode in ('volume', 'both')

    def to_dict(self):
        return dict(segmentation_id=self.segmentation_id, visible_labels=list(self.visible_labels),
            cut_mode=self.cut_mode, cut_dataset_id=self.cut_dataset_id,
            cut_orientation=self.cut_orientation, cut_index=self.cut_index,
            cut_visible=self.cut_visible, clip_enabled=self.clip_enabled,
            keep_positive=self.keep_positive, cap_mode=self.cap_mode,
            window_center=self.window_center, window_width=self.window_width,
            surface_opacity=self.surface_opacity, label_opacities=[list(p) for p in self.label_opacities],
            volume_visible=self.volume_visible, volume_preset=self.volume_preset,
            volume_opacity=self.volume_opacity, volume_quality=self.volume_quality,
            volume_mode=self.volume_mode, projection_center=self.projection_center,
            projection_width=self.projection_width, crop_enabled=self.crop_enabled,
            crop_box_visible=self.crop_box_visible, crop_bounds=list(self.crop_bounds),
            cut_oblique=self.cut_oblique, cut_tilt=list(self.cut_tilt), cut_offset=self.cut_offset,
            fusion_id=self.fusion_id, pet_visible=self.pet_visible, pet_minimum=self.pet_minimum,
            pet_maximum=self.pet_maximum, pet_colormap=self.pet_colormap, pet_opacity=self.pet_opacity,
            pet_mode=self.pet_mode, pet_plane=self.pet_plane, cut_handles=self.cut_handles,
            surface_smoothing=self.surface_smoothing, surface_decimation=self.surface_decimation,
            heatmap_source_id=self.heatmap_source_id, heatmap_minimum=self.heatmap_minimum,
            heatmap_maximum=self.heatmap_maximum, heatmap_colormap=self.heatmap_colormap,
            heatmap_legend=self.heatmap_legend, heatmap_mode=self.heatmap_mode, heatmap_resolution=self.heatmap_resolution,
            heatmap_opacity=self.heatmap_opacity, heatmap_curve=self.heatmap_curve,
            heatmap_opacity_points=[list(point) for point in self.heatmap_opacity_points])

    @classmethod
    def from_dict(cls, payload):
        if isinstance(payload, dict):
            payload = {"heatmap_resolution": "automatic", **payload}
        if not isinstance(payload, dict) or set(payload) != {
            "segmentation_id", "visible_labels", "cut_mode", "cut_dataset_id",
            "cut_orientation", "cut_index", "cut_visible",
            "clip_enabled", "keep_positive", "cap_mode", "window_center", "window_width",
            "surface_opacity", "label_opacities", "volume_visible", "volume_preset",
            "volume_opacity", "volume_quality",
            "volume_mode", "projection_center", "projection_width", "crop_enabled",
            "crop_box_visible", "crop_bounds",
            "cut_oblique", "cut_tilt", "cut_offset",
            'fusion_id', 'pet_visible', 'pet_minimum', 'pet_maximum', 'pet_colormap',
            'pet_opacity', 'pet_mode', 'pet_plane', 'cut_handles',
            'surface_smoothing', 'surface_decimation', 'heatmap_source_id',
            'heatmap_minimum', 'heatmap_maximum', 'heatmap_colormap', 'heatmap_legend',
            'heatmap_resolution', 'heatmap_mode', 'heatmap_opacity', 'heatmap_curve', 'heatmap_opacity_points',
        }:
            raise ValueError("Invalid saved 3D scene")
        return cls(**payload)


def _finite_number(value):
    return type(value) in (int, float) and isfinite(value)


def _opacity(value):
    return _finite_number(value) and 0 <= value <= 1


@dataclass(frozen=True)
class SceneLabel:
    value: int
    name: str
    color: tuple[int, int, int]

    def __post_init__(self):
        if (type(self.value) is not int or self.value == 0 or not isinstance(self.name, str)
                or not self.name or len(self.color) != 3
                or any(type(component) is not int or not 0 <= component <= 255 for component in self.color)):
            raise ValueError("Invalid 3D segment metadata")


@dataclass(frozen=True)
class SceneImage:
    dataset_id: str
    name: str
    values: object
    affine: object
    window_center: float = 50.
    window_width: float = 400.
    units: str = "intensity"


@dataclass(frozen=True)
class SceneScalar:
    source_id: str
    name: str
    values: object
    affine: object
    units: str
    minimum: float
    maximum: float
    colormap: str = "Rainbow"


@dataclass(frozen=True)
class SceneFusion:
    fusion_id: str
    name: str
    base_id: str
    pet: SceneImage
    units: str
    minimum: float
    maximum: float
    colormap: str

    @property
    def overlay(self):
        return self.pet


@dataclass(frozen=True)
class SceneData:
    state: SceneState
    name: str
    mask_values: object
    mask_affine: object
    labels: tuple[SceneLabel, ...]
    image_values: object | None = None
    image_affine: object | None = None
    image_dataset_id: str | None = None
    image_name: str = ""
    window_center: float = 50.0
    window_width: float = 400.0
    available_images: tuple[SceneImage, ...] = ()
    available_fusions: tuple[SceneFusion, ...] = ()

    @property
    def heatmap_sources(self):
        images = tuple(SceneScalar("image:" + image.dataset_id, image.name, image.values,
            image.affine, image.units, image.window_center - image.window_width / 2,
            image.window_center + image.window_width / 2, "Rainbow") for image in self.images)
        pets = tuple(SceneScalar("pet:" + fusion.fusion_id, fusion.pet.name, fusion.pet.values,
            fusion.pet.affine, fusion.units, fusion.minimum, fusion.maximum, fusion.colormap)
            for fusion in self.available_fusions)
        return images + pets

    def heatmap_for_state(self, state):
        if state.heatmap_source_id is None:
            return None
        source = next((item for item in self.heatmap_sources
                       if item.source_id == state.heatmap_source_id), None)
        if source is None or state.segmentation_id is None:
            raise ValueError("The selected quantitative heatmap source is unavailable")
        return source

    def fusion_for_state(self, state):
        if state.fusion_id is None:
            return None
        fusion = next((f for f in self.available_fusions if f.fusion_id == state.fusion_id), None)
        image = self.image_for_state(state)
        if fusion is None or image is None or fusion.base_id != image.dataset_id:
            raise ValueError('The selected fused image is unavailable for this CT')
        return fusion

    @property
    def images(self):
        if self.available_images:
            return self.available_images
        if self.image_values is None:
            return ()
        return (SceneImage(self.image_dataset_id, self.image_name, self.image_values,
                           self.image_affine, self.window_center, self.window_width),)

    def image_for_state(self, state):
        identity = state.cut_dataset_id if state.cut_mode == 'image' else (self.images[0].dataset_id if self.images else None)
        selected = next((image for image in self.images if image.dataset_id == identity), None)
        if identity is not None and selected is None:
            raise ValueError('The selected 3D image is not in this snapshot')
        return selected

    def with_state(self, state):
        image = self.image_for_state(state)
        if image is None:
            return replace(self, state=state)
        return replace(self, state=state, image_dataset_id=image.dataset_id, image_name=image.name,
                       image_values=image.values, image_affine=image.affine,
                       window_center=image.window_center, window_width=image.window_width,
                       available_images=self.images)
