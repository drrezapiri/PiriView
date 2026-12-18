"""Immutable Fusion range intent and shared original-value sampling constraints."""
from dataclasses import dataclass
import numpy as np
from piriview.core.snapshots import immutable_array
from piriview.imaging.resampling import sample_points


@dataclass(frozen=True)
class FusionRanges:
    fusion_id: str
    background: tuple[float, float] | None = (-1000.,1000.)
    overlay: tuple[float, float] | None = None


@dataclass(frozen=True)
class IntensityField:
    source_id: str
    image: np.ndarray
    geometry: object
    mask_to_patient: np.ndarray  # original mask voxel xyz -> this source LPS
    bounds: tuple[float,float]

    def __post_init__(self):
        object.__setattr__(self,"image",immutable_array(self.image))
        object.__setattr__(self,"mask_to_patient",immutable_array(self.mask_to_patient))


def eligible_fields(fields, xyz):
    """AND only enabled fields; authoritative trilinear coverage/NaN semantics."""
    allowed=np.ones(len(xyz),bool)
    for field in fields:
        matrix=field.mask_to_patient
        points=xyz@matrix[:3,:3].T+matrix[:3,3]
        values=sample_points(field.image,field.geometry,points)
        low,high=field.bounds
        allowed &= np.isfinite(values)&(values>=low)&(values<=high)
    return allowed
