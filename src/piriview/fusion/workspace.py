"""Uncommitted fusion workspace. Preview indices/display belong to private Nav2.

Only commit publishes its pair relationship and recipe to the imaging catalog.
Closing a workspace discards draft alignment; source loading may populate cache.
"""

from dataclasses import asdict, dataclass
import math
import numpy as np

from piriview.core.display import PetDisplay
from piriview.core.fusion import FusionDisplay
from piriview.fusion.sampling import sample_plane
from piriview.imaging.mpr import ImagePlane, ORIENTATIONS, extract_plane
from piriview.imaging.transforms import RigidTransform
from piriview.navigation.service import NavigationService
from piriview.rendering.fusion import overlay_range
from piriview.imaging.coordinate_mapping import matching_physical_grids
from piriview.imaging.pet import scalar_value_units
from piriview.rendering.window_level import default_window_level


@dataclass(frozen=True)
class FusionPreview:
    plane: ImagePlane
    overlay: np.ndarray
    center: float
    width: float
    pet: PetDisplay
    display: FusionDisplay
    invert_base: bool
    invert_overlay: bool
    units: str

    @property
    def has_coverage(self):
        return bool(np.isfinite(self.overlay).any())


class FusionWorkspace:
    def __init__(self, imaging):
        self.imaging = imaging
        self.navigation = NavigationService(cell_count=3)
        self.base_id = self.overlay_id = ""
        self.catalog_revision = imaging.catalog_revision
        self.alignment_revision = imaging.alignment_revision
        self.original_mapping = self.mapping = RigidTransform()
        self._samples = {}

    def select_sources(self, base_id: str, overlay_id: str, seed=None):
        base, overlay = self.imaging.validate_fusion_pair(base_id, overlay_id)
        self.base_id, self.overlay_id = base_id, overlay_id
        self.catalog_revision = self.imaging.catalog_revision
        self.alignment_revision = self.imaging.alignment_revision
        approved = self.imaging.coordinate_transform(overlay_id, base_id)
        self.original_mapping = approved or RigidTransform()
        warning = base.nifti_geometry_warning or overlay.nifti_geometry_warning
        if warning:
            self.alignment_hint = warning
        elif approved is not None:
            self.alignment_hint = self.imaging.image_coordinate_mapping(overlay_id, base_id).description
        elif matching_physical_grids(base, overlay):
            self.alignment_hint = "Matching LPS grids · candidate identity alignment. Confirm the sources and anatomical correspondence."
        else:
            self.alignment_hint = "Independent grids · review physical overlap and adjust manual alignment if needed."
        self.mapping = self.original_mapping
        self._samples.clear()
        center, width = default_window_level(base.volume, preferred_center=base.window_center, preferred_width=base.window_width)
        material = overlay.value_semantics.quantity == "mass_density" or overlay.value_semantics.legacy_unvalidated
        scalar_file = (getattr(self.imaging.series_by_id(overlay_id), "source_format", None) == "nifti"
                       and overlay.modality == "IMAGE")
        if seed is None:
            display = FusionDisplay(overlay_mode="scalar" if material or scalar_file else "pet")
            pet = PetDisplay(*overlay_range(overlay.volume, display.overlay_mode))
        else:
            center, width, pet, display = seed.window_center, seed.window_width, seed.pet_display, seed.display
        for cell_id, orientation in enumerate(ORIENTATIONS):
            count = self.imaging.plane_count(base_id, orientation)
            self.navigation.assign_series(cell_id, 0, context={
                "dataset_id": base_id, "series_kind": "fusion", "modality": "FUSION",
                "slice": count // 2, "slice_count": count, "orientation": orientation,
                "window_center": center, "window_width": width,
                "pet_min": pet.minimum, "pet_max": pet.maximum, "pet_colormap": pet.colormap.value,
                "fusion_display": asdict(display),
            })

    def _check(self):
        if not self.base_id:
            raise ValueError("Select a CT reference and scalar overlay")
        if self.imaging.catalog_revision != self.catalog_revision or self.imaging.alignment_revision != self.alignment_revision:
            raise ValueError("Sources or alignment changed. Reopen the Fusion window.")

    def step(self, cell_id: int, delta: int):
        self._check()
        state = self.navigation.state(cell_id)
        count = self.imaging.plane_count(self.base_id, state.orientation)
        self.navigation.set_slice(cell_id, max(0, min(count - 1, state.slice_index + delta)))

    def set_display(self, center: float, width: float, pet: PetDisplay, display: FusionDisplay):
        self._check()
        if not isinstance(pet, PetDisplay) or not isinstance(display, FusionDisplay):
            raise TypeError("Preview display parameters must be typed and validated")
        if not math.isfinite(center) or not math.isfinite(width) or width <= 0:
            raise ValueError("CT level must be finite and width positive")
        # Explicitly apply this preview's common control form to its three views.
        for cell_id in range(3):
            self.navigation.set_window_level(cell_id, center, width)
            self.navigation.set_pet_display(cell_id, pet)
            self.navigation.set_fusion_display(cell_id, display)

    def reset_pet_range(self):
        frame = self.preview(0)
        low, high = overlay_range(self.imaging.loaded_dataset(self.overlay_id).volume, frame.display.overlay_mode)
        self.set_display(frame.center, frame.width, PetDisplay(low, high, frame.pet.colormap), frame.display)

    def adjust_alignment(self, translation, angles):
        self._check()
        base = self.imaging.loaded_dataset(self.base_id)
        centre = base.mpr_geometry.patient_point(*((np.asarray(base.volume.shape) - 1) / 2))
        adjustment = RigidTransform.from_controls(translation, angles, centre)
        self.mapping = self.original_mapping.then(adjustment)
        self._samples.clear()

    def reset_alignment(self):
        self._check()
        self.original_mapping = self.mapping = RigidTransform()
        self._samples.clear()

    def preview(self, cell_id: int) -> FusionPreview:
        self._check()
        state = self.navigation.state(cell_id)
        base, overlay = self.imaging.loaded_dataset(self.base_id), self.imaging.loaded_dataset(self.overlay_id)
        plane = extract_plane(base, state.orientation, state.slice_index)
        key = (cell_id, state.slice_index, self.mapping)
        if key not in self._samples:
            # At most one sampled plane per preview cell.
            self._samples = {k: v for k, v in self._samples.items() if k[0] != cell_id}
            self._samples[key] = sample_plane(overlay.volume, overlay.mpr_geometry, plane.geometry, plane.pixels.shape, self.mapping)
        return FusionPreview(plane, self._samples[key], state.window_center, state.window_width,
            self.navigation.pet_display(cell_id), self.navigation.fusion_display(cell_id),
            base.invert_grayscale, overlay.invert_grayscale, scalar_value_units(overlay))

    def commit(self, *, description: str, confirmed: bool, existing_id: str | None = None):
        self._check()
        if confirmed is not True:
            raise ValueError("Review the previews and confirm the pair alignment")
        state = self.navigation.state(0)
        return self.imaging.commit_fusion(self.base_id, self.overlay_id, self.mapping,
            catalog_revision=self.catalog_revision, alignment_revision=self.alignment_revision,
            description=description, existing_id=existing_id,
            window_center=state.window_center, window_width=state.window_width,
            pet_display=self.navigation.pet_display(0), display=self.navigation.fusion_display(0))
