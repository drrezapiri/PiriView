"""Immutable saved ROI geometry lease, issued only by MeasurementService."""
from dataclasses import dataclass
from .models import RoiAnnotation


@dataclass(frozen=True)
class MeasurementSnapshot:
    item: RoiAnnotation
    revision: int

    @property
    def owner_id(self):
        return self.item.annotation_id

    @property
    def owner_key(self):
        return (self.owner_id, self.revision, self.item)

    @property
    def name(self):
        return self.item.name

    @property
    def creator(self):
        return self.item.created_by

    @property
    def anchor_id(self):
        return self.item.source_id
