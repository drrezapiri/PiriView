"""Private-workspace preparation of item-scoped Batch revisions.

The draft coordinates the existing import, segmentation, fusion and project
owners. Only BatchStore publishes, after checking the pinned starting revision.
"""
from dataclasses import replace

import numpy as np

from piriview.app.importing import ImportRole, prepare_import, association_description
from piriview.core.workspace import WorkspacePresentation
from piriview.imaging.file_loader import FileVolume, file_geometry
from piriview.imaging.file_models import FileSeriesDescriptor, GridReference, ImageKind
from piriview.imaging.segmentation_geometry import assess_segmentation_geometry
from piriview.imaging.workspace import ImagingWorkspace
from piriview.navigation.service import NavigationService
from piriview.segmentation.models import SegmentAssociation
from piriview.three_d.models import SceneState
from piriview.batch.storage import require_splittable_evidence


LEGACY_MESSAGE = 'Legacy source structure is preserved; normalization is deferred.'


class BatchStructureDraft:
    @staticmethod
    def prepare(batch, case_id):
        """IO/decode-only phase, suitable for a worker; no live adoption."""
        from piriview.project.service import prepare_workspace
        batch.require_inactive()
        batch.store.verify_current()
        batch.store.require('admin', user=batch.viewer.current_user)
        case = batch.store.catalogue.case(case_id)
        document, resolver = batch.store.read_case(case_id)
        if resolver.resolve():
            raise ValueError('Original case images are missing or changed')
        return case, prepare_workspace(document, resolver)

    def __init__(self, batch, case_id, *, prepared=None):
        from piriview.app.controller import ViewerController
        batch.require_inactive()
        self.store = batch.store
        self.user = batch.viewer.current_user
        self.store.verify_current()
        self.store.require('admin', user=self.user)
        self.case = self.store.catalogue.case(case_id)
        self.expected = (self.case.current.file_id, self.case.current.sha256)
        original, workspace = prepared if prepared is not None else self.prepare(batch, case_id)
        if original != self.case:
            raise ValueError('Case changed while preparing; reopen the item action')
        self.controller = ViewerController(NavigationService(), user=self.user)
        self.presentation = workspace.presentation
        self.controller.commit_project(workspace, self.store.case_path(case_id),
                                       self.controller.project_stamp())
        self.operation = None
        self.channels = {b.dataset_id: b.channel_id for b in self.case.bindings}
        self.split_captures = None

    def _begin(self, operation, *, sources=False):
        if self.operation is not None:
            raise ValueError('Start a new draft for each structural action')
        if sources and self.case.structure_compatibility:
            raise ValueError(LEGACY_MESSAGE)
        return operation

    def add_segmentations(self, scan, choices, *, replace_id=None, prepare_task=None):
        operation = self._begin('replace_segmentation' if replace_id else 'add_segmentations')
        choices = tuple(choices)
        active = [c for c in choices if c.role != ImportRole.IGNORE]
        if not active or any(c.role != ImportRole.SEGMENTATION or not c.reviewed for c in active):
            raise ValueError('Review each segmentation and its intended primary reference')
        if replace_id and len(active) != 1:
            raise ValueError('Choose exactly one replacement segmentation')
        eligible = {b.dataset_id for b in self.case.bindings}
        for choice in active:
            if (eligible and choice.target_id not in eligible
                    or not eligible and choice.target_id != ''):
                raise ValueError('Choose an original image (Base or Overlay), or native grid for a segmentation-only item')
        c = self.controller
        old_maps = c.segmentation.maps()
        previous = next((m for m in old_maps if m.segmentation_id == replace_id), None)
        if replace_id and previous is None:
            raise ValueError('Replacement target is unavailable')
        prepare = lambda: prepare_import(c.imaging, scan, choices, replace_workspace=False)
        prepared = prepare_task(prepare) if prepare_task else prepare()
        for mask in prepared.segmentations:
            if not replace_id and any(m.segmentation_id == mask.segmentation_id or (
                    m.source_path == mask.source_path and np.array_equal(m.values, mask.values)
                    and np.array_equal(m.affine, mask.affine)) for m in old_maps):
                raise ValueError('Segmentation already exists; use Replace segmentation explicitly')
        if previous:
            new = prepared.segmentations[0]
            old_native, new_native = previous.native_view_id, new.native_view_id
            # A native canvas is part of the stable logical segmentation identity.
            new = replace(new, segmentation_id=replace_id,
                target_dataset_id=old_native if new.target_dataset_id == new_native else new.target_dataset_id,
                associations=tuple(replace(a, target_dataset_id=old_native)
                    if a.target_dataset_id == new_native else a for a in new.image_associations),
                geometry_provenance=replace(new.geometry_provenance, reference_dataset_id=old_native)
                    if new.geometry_provenance and new.geometry_provenance.reference_dataset_id == new_native
                    else new.geometry_provenance)
            snapshot = c.imaging.workspace_snapshot()
            native_descriptor = next((d for d in (*prepared.descriptors, *snapshot.descriptors)
                if d.dataset_id in {new_native, old_native}), None)
            descriptors = tuple(d for d in prepared.descriptors if d.dataset_id != new_native)
            datasets = tuple(d for d in prepared.datasets if d.dataset_id != new_native)
            if native_descriptor is not None:
                native_descriptor = replace(native_descriptor, dataset_id=old_native,
                    description=new.name, source_path=new.source_path, image_count=new.values.shape[0])
                original = replace(native_descriptor, dataset_id=replace_id.removeprefix('seg:'), kind=ImageKind.SCALAR)
                frames, grid = file_geometry(FileVolume(original, new.values, new.affine))
                if grid is None:
                    raise ValueError('Replacement cannot preserve the existing native canvas geometry')
                descriptors += (native_descriptor,)
                datasets += (GridReference(old_native, new.name, new.values.shape, frames, grid),)
            descriptor_ids = {d.dataset_id for d in descriptors}
            dataset_ids = {d.dataset_id for d in datasets}
            workspace = ImagingWorkspace(tuple(d for d in snapshot.descriptors if d.dataset_id not in descriptor_ids) + descriptors,
                tuple(d for d in snapshot.datasets if d.dataset_id not in dataset_ids) + datasets, snapshot.links)
            from piriview.imaging.service import ImagingService
            c.imaging.adopt_workspace(ImagingService.from_workspace(workspace))
            c.segmentation.commit(tuple(new if m.segmentation_id == replace_id else m for m in old_maps),
                                  replace_workspace=True)
        else:
            c.commit_import(prepared)
        self.operation = operation

    def add_image(self, scan, choices, *, prepare_task=None):
        operation = self._begin('add_image', sources=True)
        if self.case.bindings:
            raise ValueError('Add image is only available for segmentation-only items')
        choices = tuple(choices)
        active = [c for c in choices if c.role != ImportRole.IGNORE]
        if len(active) != 1 or active[0].role != ImportRole.IMAGE or not active[0].reviewed:
            raise ValueError('Review exactly one new image and all segmentation references')
        c = self.controller
        prepare = lambda: prepare_import(c.imaging, scan, choices, replace_workspace=False)
        prepared = prepare_task(prepare) if prepare_task else prepare()
        target = prepared.datasets[0]
        maps = []
        for mask in c.segmentation.maps():
            descriptor = FileSeriesDescriptor(mask.segmentation_id, mask.source_path,
                'native mask', mask.name, mask.values.shape[0], ImageKind.SCALAR)
            volume = FileVolume(descriptor, mask.values, mask.affine)
            assessment = assess_segmentation_geometry(volume, target, target.dataset_id,
                evidence=('explicit reviewed Add image reference',))
            if assessment.provenance.assessment_status not in {'exact_match', 'valid_different_grid', 'retained_original'}:
                raise ValueError('Every segmentation must pass geometry review without changing its native grid; review geometry or import separately')
            association = association_description(volume, target)
            maps.append(replace(mask, target_dataset_id=target.dataset_id, association=association,
                associations=(*mask.image_associations, SegmentAssociation(target.dataset_id))))
        if not maps:
            raise ValueError('Segmentation-only item has no segmentations')
        c.commit_import(prepared)
        c.segmentation.commit(tuple(maps), replace_workspace=True)
        self.channels = {target.dataset_id: self._channel()}
        self.operation = operation

    def _channel(self):
        required = self.store.catalogue.definition.required_channels
        if len(required) > 1:
            raise ValueError('This action needs a single-image project channel definition')
        return required[0] if required else 'image'

    def prepare_fusion_image(self, scan, choices, *, prepare_task=None):
        self._begin('add_fusion', sources=True)
        if len(self.case.bindings) != 1:
            raise ValueError('Add fusion image needs one existing image as Base')
        active = [c for c in choices if c.role != ImportRole.IGNORE]
        if len(active) != 1 or active[0].role != ImportRole.IMAGE or not active[0].reviewed:
            raise ValueError('Review exactly one new Overlay image')
        prepare = lambda: prepare_import(self.controller.imaging, scan, choices, replace_workspace=False)
        prepared = prepare_task(prepare) if prepare_task else prepare()
        if len(prepared.descriptors) != 1:
            raise ValueError('Choose a different image for Overlay')
        self.controller.commit_import(prepared)
        base, overlay = self.case.bindings[0].dataset_id, prepared.descriptors[0].dataset_id
        self.controller.imaging.validate_fusion_pair(base, overlay)
        return base, overlay

    def confirm_fusion(self, descriptor):
        self._begin('add_fusion', sources=True)
        actual = self.controller.imaging.fusion_descriptor(descriptor.dataset_id)
        if actual != descriptor or descriptor.base_dataset_id != self.case.bindings[0].dataset_id:
            raise ValueError('Explicitly configure fusion with the current image as Base')
        self.channels[descriptor.overlay_dataset_id] = 'overlay' if 'overlay' not in self.channels.values() else 'overlay2'
        self.operation = 'add_fusion'

    def break_fusion(self):
        operation = self._begin('break_fusion', sources=True)
        if not self.case.fusion_pair:
            raise ValueError('Select a fused item')
        capture = self.controller.capture_project(self.presentation)
        pair = self.case.fusion_pair
        if any(m.target_dataset_id not in pair for m in capture.masks):
            raise ValueError('Resolve segmentation primary ownership before breaking fusion')
        if any(m.source_id not in pair for m in capture.measurements):
            raise ValueError('Resolve ROI primary ownership before breaking fusion')
        require_splittable_evidence(capture)
        outputs = []
        for identity in pair:
            masks = tuple(replace(m, associations=tuple(a for a in m.image_associations
                if a.target_dataset_id in {identity, m.native_view_id})) for m in capture.masks
                if m.target_dataset_id == identity)
            ids = {identity, *(m.native_view_id for m in masks)}
            imaging = ImagingWorkspace(tuple(d for d in capture.imaging.descriptors if d.dataset_id in ids),
                tuple(d for d in capture.imaging.datasets if d.dataset_id in ids), ())
            from piriview.app.controller import ViewerController
            from piriview.imaging.service import ImagingService
            staged = ViewerController(NavigationService(), user=self.user)
            staged.imaging.adopt_workspace(ImagingService.from_workspace(imaging))
            staged.navigation.select_cell(0)
            staged.assign_series_to_cell(identity, cell_id=0)
            outputs.append(replace(capture, imaging=imaging, masks=masks,
                measurements=tuple(r for r in capture.measurements if r.source_id == identity),
                navigation=staged.navigation.workspace_snapshot(), presentation=WorkspacePresentation(), workspace_state=None,
                segment_selection=None, three_d_scene=SceneState()))
        self.split_captures = tuple(outputs)
        self.operation = operation

    def capture_revision(self):
        if self.operation is None:
            raise ValueError('Review a structural action before committing')
        captures = self.split_captures or (self.controller.capture_project(self.presentation),)
        channels = (tuple({identity: self._channel()} for identity in self.case.fusion_pair)
                    if self.split_captures else (self.channels,))
        return captures, channels

    def commit(self, *, cancel=None, revision=None):
        captures, channels = revision if revision is not None else self.capture_revision()
        return self.store.write_structure(self.case.case_id, captures, channels, user=self.user,
            expected_checkpoint=self.expected, operation=self.operation, cancel=cancel)

    def close(self):
        self.controller.clear_workspace()
