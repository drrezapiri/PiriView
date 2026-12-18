"""Explicit dataset relationships, separate from source geometry and navigation."""

from dataclasses import dataclass
from enum import Enum
from piriview.imaging.transforms import RigidTransform


class CoordinateBasis(str, Enum):
    SAME_DATASET = "Same dataset"
    SHARED_FRAME = "Shared frame of reference"
    USER_COORDINATES = "User-linked coordinates (alignment assumed)"
    MANUAL_ALIGNMENT = "User-defined rigid alignment"


@dataclass(frozen=True)
class CoordinateLink:
    """Pair-specific identity assertion or user-defined rigid mapping.

    Forward mapping is first -> second. No automatic registration is estimated;
    UIDs remain untouched and links are nontransitive. Versioned workspace
    projects explicitly persist both endpoints, original frames and transforms.
    """

    first_dataset_id: str
    second_dataset_id: str
    first_frame_uid: str
    second_frame_uid: str
    transform: RigidTransform = RigidTransform()

    def __post_init__(self):
        if not isinstance(self.transform, RigidTransform):
            raise TypeError("Coordinate mapping must be rigid")
        if (not self.first_dataset_id or not self.second_dataset_id
                or self.first_dataset_id == self.second_dataset_id
                or not self.first_frame_uid.strip() or not self.second_frame_uid.strip()
                or (self.first_frame_uid == self.second_frame_uid and self.transform.is_identity)):
            raise ValueError("A coordinate link needs two distinct series and nonempty different frame IDs")

    def mapping(self, source_id: str) -> RigidTransform:
        if source_id == self.first_dataset_id:
            return self.transform
        if source_id == self.second_dataset_id:
            return self.transform.inverse()
        raise ValueError("Dataset is not an alignment endpoint")

    def applies_to(self, source_id: str, target_id: str, source_uid: str, target_uid: str) -> bool:
        supplied = (source_id, target_id, source_uid, target_uid)
        return supplied in (
            (self.first_dataset_id, self.second_dataset_id, self.first_frame_uid, self.second_frame_uid),
            (self.second_dataset_id, self.first_dataset_id, self.second_frame_uid, self.first_frame_uid),
        )


@dataclass(frozen=True)
class CoordinateLinkStatus:
    linked: bool
    available: bool
    description: str


def coordinate_basis(source_uid: str, target_uid: str, *, source_dataset_id: str = "",
                     target_dataset_id: str = "", coordinate_link: CoordinateLink | None = None,
                     ) -> CoordinateBasis | None:
    """Resolve coordinate identity only; callers validate modality and geometry."""
    source_uid, target_uid = source_uid.strip(), target_uid.strip()
    if not source_uid or not target_uid:
        return None
    if coordinate_link is not None and coordinate_link.applies_to(
        source_dataset_id, target_dataset_id, source_uid, target_uid,
    ):
        return CoordinateBasis.USER_COORDINATES if coordinate_link.transform.is_identity else CoordinateBasis.MANUAL_ALIGNMENT
    if source_uid == target_uid:
        return CoordinateBasis.SHARED_FRAME
    return None
