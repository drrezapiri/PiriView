"""Virtual base/overlay series recipes, not flattened RGB or quantitative volumes."""

from dataclasses import dataclass
import math
from piriview.core.display import PetDisplay
from piriview.core.fusion import FusionDisplay


@dataclass(frozen=True)
class FusionSeriesDescriptor:
    dataset_id: str
    base_dataset_id: str
    overlay_dataset_id: str
    description: str
    image_count: int
    window_center: float
    window_width: float
    pet_display: PetDisplay
    display: FusionDisplay = FusionDisplay()
    modality: str = "FUSION"
    series_number: None = None

    def __post_init__(self):
        if (not self.dataset_id.startswith("fusion:") or not self.base_dataset_id or not self.overlay_dataset_id
                or self.base_dataset_id == self.overlay_dataset_id):
            raise ValueError("Fusion needs distinct identified source layers")
        if type(self.image_count) is not int or self.image_count < 1:
            raise ValueError("Fusion reference must contain images")
        if not math.isfinite(self.window_center) or not math.isfinite(self.window_width) or self.window_width <= 0:
            raise ValueError("Fusion CT display needs a finite level and positive width")
        if not isinstance(self.pet_display, PetDisplay) or not isinstance(self.display, FusionDisplay):
            raise TypeError("Fusion needs typed display settings")

    @property
    def series_uid(self):
        # A virtual entry has no invented DICOM UID.
        return ""
