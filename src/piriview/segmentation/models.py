"""Imported labels and reviewed image associations, independent of navigation."""
from dataclasses import dataclass, field
from uuid import uuid4

import numpy as np
from piriview.core.snapshots import immutable_array
from piriview.core.provenance import Attribution, LEGACY_ATTRIBUTION
from piriview.core.prediction_provenance import PredictionProvenance
from piriview.imaging.segmentation_geometry import GeometryRepairProvenance


@dataclass(frozen=True)
class SegmentLabel:
    value: int
    name: str
    color: tuple[int, int, int]
    visible: bool = True
    locked: bool = False
    key_contours: tuple = ()  # immutable native-mask key contours; segmentation owns them
    created_by: Attribution = LEGACY_ATTRIBUTION
    origin: str = 'unknown'
    last_edited_by: Attribution | None = None
    label_id: str = field(default_factory=lambda: uuid4().hex, compare=False)

    def __post_init__(self):
        if not isinstance(self.label_id, str) or not 1 <= len(self.label_id) <= 128:
            raise ValueError('Invalid segment label identity')
        if not isinstance(self.created_by, Attribution):
            raise ValueError("Invalid segment creator")
        if not isinstance(self.origin, str) or self.origin not in {'unknown', 'manual', 'imported', 'derived', 'ai_prediction'}:
            raise ValueError('Invalid segment origin')
        if self.last_edited_by is not None and not isinstance(self.last_edited_by, Attribution):
            raise ValueError('Invalid segment editor')


@dataclass(frozen=True)
class SegmentAssociation:
    target_dataset_id: str
    label_values: tuple[int, ...] | None = None  # None = all labels; explicit subset otherwise

    def __post_init__(self):
        if not self.target_dataset_id:
            raise ValueError("An image association needs a target identity")
        if self.label_values is not None:
            values = self.label_values
            if not values or len(set(values)) != len(values) or any(type(v) is not int or v == 0 for v in values):
                raise ValueError("Select nonzero, distinct integer labels")
            object.__setattr__(self, "label_values", tuple(sorted(values)))


@dataclass(frozen=True)
class LabelMap:
    segmentation_id: str
    source_path: str
    name: str
    values: np.ndarray  # original integer labels, slice/row/column
    affine: np.ndarray  # column/row/slice -> LPS mm; original grid retained
    target_dataset_id: str  # fixed reference/coordinate anchor, not the display membership
    labels: tuple[SegmentLabel, ...]
    association: str
    opacity: float = .45
    associations: tuple[SegmentAssociation, ...] | None = None
    created_by: Attribution = LEGACY_ATTRIBUTION
    prediction_provenance: PredictionProvenance | None = None
    geometry_provenance: GeometryRepairProvenance | None = None

    def __post_init__(self):
        object.__setattr__(self, "values", immutable_array(self.values))
        object.__setattr__(self, "affine", immutable_array(self.affine))
        if not isinstance(self.created_by, Attribution):
            raise ValueError("Invalid segmentation creator")
        if self.prediction_provenance is None and any(label.origin == 'ai_prediction' for label in self.labels):
            raise ValueError('AI segment origin requires saved prediction evidence')
        if self.prediction_provenance is not None:
            if not isinstance(self.prediction_provenance, PredictionProvenance):
                raise ValueError('Invalid prediction provenance')
            self.prediction_provenance.validate_grid(self.values.shape, self.affine, self.target_dataset_id)
        if self.geometry_provenance is not None:
            if not isinstance(self.geometry_provenance, GeometryRepairProvenance):
                raise ValueError("Invalid segmentation geometry provenance")
            if (self.geometry_provenance.effective_shape != self.values.shape
                    or not np.allclose(self.geometry_provenance.effective_affine, self.affine,
                                       rtol=0, atol=1e-6)):
                raise ValueError("Segmentation geometry provenance does not match the effective grid")

    @property
    def native_view_id(self):
        return "mask-view:" + self.segmentation_id.removeprefix("seg:")

    @property
    def image_associations(self):
        return ((SegmentAssociation(self.target_dataset_id),) if self.associations is None else self.associations)

    def labels_for(self, target_id):
        association = next((item for item in self.image_associations if item.target_dataset_id == target_id), None)
        return tuple(label for label in self.labels if association is not None and
                     (association.label_values is None or label.value in association.label_values))


@dataclass(frozen=True)
class LabelMapPreview(LabelMap):
    """Transient display view of a mutable draft; never a committed owner record.

    Preserve the LabelMap presentation API without freezing/copying a whole draft
    on each redraw. Quantitative capture always reads SegmentationService.get().
    """
    def __post_init__(self):
        view = self.values.view()
        view.flags.writeable = False
        object.__setattr__(self, "values", view)


@dataclass(frozen=True)
class LabelPlane:
    values: np.ndarray
    labels: tuple[SegmentLabel, ...]
    opacity: float


@dataclass(frozen=True)
class LabelDisplay:
    """Transient rendering request; never changes mask styles or associations.

    A target_to_mask mapping must come from authoritative derived-image provenance.
    Ordinary associated images use the existing mapping resolver.
    """
    segmentation_id: str
    label_values: tuple[int, ...]
    target_to_mask: object | None = None
    force_visible: bool = True
