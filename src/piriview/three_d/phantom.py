"""Small synthetic fixture only. No patient data or imaging-owner access."""
from dataclasses import dataclass
import numpy as np

from piriview.imaging.geometry import VolumeGeometry
from piriview.imaging.transforms import RigidTransform
from piriview.three_d.geometry import scene_affine


@dataclass(frozen=True)
class Phantom:
    ct: np.ndarray
    pet: np.ndarray
    mask: np.ndarray
    ct_affine: np.ndarray
    pet_affine: np.ndarray


def make_phantom():
    shape = (32, 40, 48)
    z, y, x = np.indices(shape)
    body = ((x-23)/19)**2 + ((y-18)/14)**2 + ((z-14)/11)**2 < 1
    bone = (x-17)**2 + (y-16)**2 + (z-14)**2 < 6**2
    lesion = (x-31)**2 + (y-20)**2 + (z-16)**2 < 5**2
    ct = np.where(body, 80., -1000.).astype(np.float32)
    ct[bone] = 900
    pet = np.where(lesion, 8., 0.).astype(np.float32)
    mask = lesion.astype(np.uint8)
    geometry = VolumeGeometry((17., -42., 11.), (0., 0., 2.1), (-.2, 1.3, 0.), (.8, .12, 0.))
    ct_affine = scene_affine(geometry, RigidTransform())
    # A distinct PET coordinate frame whose reviewed rigid transform returns it
    # to the CT frame. Same synthetic sample spacing is deliberate for this case.
    mapping = RigidTransform.from_controls((13., -7., 4.), (0., 0., 18.))
    inverse = mapping.inverse()
    rotation = np.asarray(inverse.rotation).reshape(3, 3)
    moving_geometry = VolumeGeometry(inverse.point(geometry.origin),
        tuple(rotation @ geometry.slice_step), tuple(rotation @ geometry.row_step),
        tuple(rotation @ geometry.column_step))
    pet_affine = scene_affine(moving_geometry, mapping)
    for a in (ct, pet, mask):
        a.flags.writeable = False
    return Phantom(ct, pet, mask, ct_affine, pet_affine)
