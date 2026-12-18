"""Discardable association review; the segmentation service owns committed data."""
from dataclasses import dataclass, replace

from piriview.app.import_session import can_reference
from piriview.app.importing import PreparedImport
from piriview.imaging.models import LoadedImageDataset


@dataclass(frozen=True)
class AssociationOption:
    dataset_id: str
    title: str
    status: str


class SegmentAssociationSession:
    def __init__(self, navigation, imaging, segmentation, cell_id, segmentation_id, *, context_id=None):
        self.navigation, self.imaging, self.segmentation = navigation, imaging, segmentation
        self.cell_id = cell_id
        self.context_id = context_id or (lambda cell: (navigation.context(cell) or {}).get('dataset_id'))
        self.dataset_id = self.context_id(cell_id)
        self.catalog_revision = imaging.catalog_revision
        self.alignment_revision = imaging.alignment_revision
        self.segmentation_revision = segmentation.revision
        self.labelmap = segmentation.get(segmentation_id)
        reference = imaging.series_by_id(self.labelmap.target_dataset_id)
        self.reference_name = reference.description if reference else self.labelmap.target_dataset_id
        self.options = tuple(AssociationOption(item.dataset_id, item.description or item.dataset_id,
            segmentation.mapping(self.labelmap, item.dataset_id, imaging.image_coordinate_mapping).description)
            for item in imaging.series() if can_reference(item) or item.dataset_id in (self.labelmap.target_dataset_id, self.labelmap.native_view_id))
        self.validate()

    def validate(self):
        if (self.imaging.catalog_revision != self.catalog_revision
                or self.imaging.alignment_revision != self.alignment_revision
                or self.segmentation.revision != self.segmentation_revision
                or not self.navigation.is_cell_visible(self.cell_id)
                or self.navigation.active_cell_id() != self.cell_id
                or self.context_id(self.cell_id) != self.dataset_id):
            raise ValueError("Workspace, selection, segments or alignment changed; reopen Associated series")

    def prepare(self, associations):
        self.validate()
        self.segmentation.validate_associations(self.labelmap, associations)
        eligible = {item.dataset_id for item in self.options}
        if any(item.target_dataset_id not in eligible for item in associations):
            raise ValueError("Associated image is no longer available")
        datasets = {}
        for identity in {self.labelmap.target_dataset_id, *(a.target_dataset_id for a in associations)}:
            dataset = self.imaging.load_reference(identity)
            if dataset.mpr_geometry is None or (identity not in (self.labelmap.target_dataset_id, self.labelmap.native_view_id)
                                               and not isinstance(dataset, LoadedImageDataset)):
                raise ValueError("Associated images need scalar data and valid physical volume geometry")
            datasets[identity] = dataset
        draft = replace(self.labelmap, associations=tuple(associations))
        notices = tuple(f"{datasets[a.target_dataset_id].description}: " +
            self.segmentation.mapping(draft, a.target_dataset_id, self.imaging.image_coordinate_mapping).description for a in associations)
        self.validate()
        return PreparedImport(self.catalog_revision, False, (), tuple(datasets.values()), (draft,), notices,
                              self.segmentation_revision, self.alignment_revision)

    def commit(self, associations):
        prepared = self.prepare(associations)
        self.segmentation.set_associations(self.labelmap.segmentation_id, prepared.segmentations[0].image_associations)
