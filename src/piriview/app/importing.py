"""Prepare a complete import without mutating the live workspace."""
from copy import copy
from dataclasses import dataclass, replace
from enum import Enum
from itertools import product

import numpy as np

from piriview.imaging.dicom_loader import load_dicom_series
from piriview.imaging.file_models import FileSeriesDescriptor, GridReference, ImageKind
from piriview.imaging.file_loader import image_dataset, file_geometry
from piriview.imaging.models import DicomSeriesDescriptor, LoadedImageDataset
from piriview.segmentation.models import LabelMap, SegmentAssociation
from piriview.segmentation.service import import_labels, SegmentationService
from piriview.imaging.coordinate_mapping import image_coordinate_mapping
from piriview.imaging.segmentation_geometry import (apply_geometry_assessment,
    assess_segmentation_geometry, select_geometry_decision)


class ImportRole(str, Enum):
    IMAGE = "Image"
    SEGMENTATION = "Segmentation only"
    IGNORE = "Ignore"


@dataclass(frozen=True)
class ImportChoice:
    candidate_id: str
    role: ImportRole
    target_id: str | None = ""  # empty = independent canvas; None = unresolved
    reviewed: bool = False
    associations: tuple[SegmentAssociation, ...] = ()  # additional images
    reference_labels: tuple[int, ...] | None = None  # empty tuple = no labels on reference
    reference_evidence: tuple[str, ...] = ()
    geometry_decision: str | None = None
    confirm_ct: bool = False


@dataclass(frozen=True)
class PreparedImport:
    catalog_revision: int
    replace_workspace: bool
    descriptors: tuple[DicomSeriesDescriptor | FileSeriesDescriptor, ...]
    datasets: tuple[LoadedImageDataset | GridReference, ...]
    segmentations: tuple[LabelMap, ...]
    notices: tuple[str, ...]
    segmentation_revision: int | None = None
    alignment_revision: int | None = None
    retained_descriptors: tuple[DicomSeriesDescriptor | FileSeriesDescriptor, ...] = ()


def _same_source(first, second):
    if isinstance(first, DicomSeriesDescriptor) and isinstance(second, DicomSeriesDescriptor):
        return (first.study_uid == second.study_uid and first.series_uid == second.series_uid
                and {i.sop_instance_uid for i in first.instances} == {i.sop_instance_uid for i in second.instances})
    return first.dataset_id == second.dataset_id


def association_description(volume, target) -> str:
    geometry = target.mpr_geometry
    if geometry is None:
        raise ValueError("The selected image needs valid physical volume geometry; choose an independent view instead")
    matrix = np.eye(4)
    matrix[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    matrix[:3, 3] = geometry.origin
    mask_corners = np.array(list(product(*[(-.5, n - .5) for n in volume.shape[::-1]])))
    mask_world = mask_corners @ volume.affine[:3, :3].T + volume.affine[:3, 3]
    inverse = np.linalg.inv(matrix)
    mapped = mask_world @ inverse[:3, :3].T + inverse[:3, 3]
    if np.any(mapped.max(axis=0) < -.5) or np.any(mapped.min(axis=0) > np.array(target.shape[::-1]) - .5):
        raise ValueError("Mask and image do not overlap in their physical coordinates; no registration is performed")
    if volume.shape == target.shape and np.allclose(volume.affine, matrix, rtol=0, atol=1e-4):
        return "Reviewed association · matching grid · original labels retained"
    return "Reviewed association · nearest-neighbour sampling in LPS mm · original mask grid retained; no registration"


def prepare_import(imaging, scan, choices, *, replace_workspace: bool, segmentation=None, cancel=None) -> PreparedImport:
    from piriview.core.cancellation import check_cancel
    check_cancel(cancel)
    candidates = {candidate.key: candidate for candidate in scan.candidates}
    if len({choice.candidate_id for choice in choices}) != len(choices):
        raise ValueError("Each import candidate needs one role")
    if set(candidates) != {choice.candidate_id for choice in choices}:
        raise ValueError("Review every candidate; choose Ignore for any unwanted item")
    if any(not isinstance(choice.role, ImportRole) for choice in choices):
        raise ValueError("Invalid import role")
    for choice in choices:
        if type(choice.confirm_ct) is not bool or choice.confirm_ct and not candidates[choice.candidate_id].can_review_ct:
            raise ValueError("CT modality review requires an ordinary scalar NIfTI")
    active = [choice for choice in choices if choice.role != ImportRole.IGNORE]
    if not active:
        raise ValueError("Select at least one image or segmentation to open")
    if any(choice.role == ImportRole.SEGMENTATION and choice.target_id is None for choice in active):
        raise ValueError("Choose a reference image or an independent view for each segmentation")
    revision = imaging.catalog_revision
    alignment_revision = imaging.alignment_revision
    segmentation_revision = segmentation.revision if segmentation is not None else None
    existing_masks = {item.segmentation_id: item for item in segmentation.maps()} if segmentation is not None and not replace_workspace else {}
    existing = () if replace_workspace else imaging.series()
    descriptors, loaded, maps, notices, resolved = [], {}, [], list(scan.issues), {}
    retained = {}

    def resolve_image(identity):
        target_id = resolved.get(identity, identity)
        target = loaded.get(target_id)
        if target is None:
            descriptor = next((item for item in existing if item.dataset_id == target_id), None)
            if descriptor is None:
                raise ValueError("Associated image is unavailable; review images removed from the batch or excluded by Replace")
            target = imaging.loaded_dataset(target_id)
            if target is None and isinstance(descriptor, DicomSeriesDescriptor):
                target = load_dicom_series(descriptor, cancel=cancel)
            if target is not None:
                loaded[target_id] = target
        if not isinstance(target, LoadedImageDataset) or target.mpr_geometry is None:
            raise ValueError("An associated image needs scalar data and valid physical volume geometry")
        return target_id, target
    for choice in active:
        check_cancel(cancel)
        candidate = candidates[choice.candidate_id]
        volume = candidate.file_volume
        if volume is not None and volume.assumptions and not choice.reviewed:
            raise ValueError(f"{candidate.name}: review the coordinate assumptions before opening")
        if choice.role != ImportRole.IMAGE:
            continue
        if candidate.descriptor.modality in ("SEG", "RTSTRUCT"):
            raise ValueError("DICOM SEG/RTSTRUCT import is not supported yet; export a scalar NIfTI or NRRD labelmap first")
        descriptor = candidate.descriptor
        current = imaging.series_by_id(descriptor.dataset_id)
        if candidate.can_review_ct and (choice.confirm_ct or getattr(current, 'ct_modality_reviewed', False)):
            descriptor = replace(descriptor, modality="CT", ct_modality_reviewed=True)
            volume = replace(volume, descriptor=descriptor)
        duplicate = next((item for item in existing if _same_source(item, descriptor)), None)
        if duplicate is not None:
            if getattr(duplicate, 'export_metadata_digest', '') != getattr(descriptor, 'export_metadata_digest', ''):
                raise ValueError("The PiriView export metadata for this open source changed. Review the originals before replacing the workspace.")
            resolved[candidate.key] = duplicate.dataset_id
            retained[duplicate.dataset_id] = duplicate
            dataset = imaging.loaded_dataset(duplicate.dataset_id)
            if dataset is None:
                # Decode into the draft, never the live cache during review.
                dataset = image_dataset(volume) if volume is not None else load_dicom_series(duplicate, cancel=cancel)
            if getattr(descriptor, "ct_modality_reviewed", False) and duplicate.modality != "CT":
                from piriview.imaging.calibration import calibration_matches_modality
                if not calibration_matches_modality("CT", dataset.quantitative_calibration):
                    raise ValueError("Existing quantitative calibration conflicts with CT modality")
                dataset = copy(dataset)
                dataset.modality = "CT"
                descriptors.append(descriptor)
                retained.pop(duplicate.dataset_id)
            loaded[duplicate.dataset_id] = dataset
            notices.append(f"{descriptor.description}: already open; retained the existing series")
            continue
        dataset = image_dataset(volume) if volume is not None else load_dicom_series(descriptor, cancel=cancel)
        descriptors.append(descriptor)
        loaded[dataset.dataset_id] = dataset
        resolved[candidate.key] = dataset.dataset_id
    for choice in active:
        check_cancel(cancel)
        if choice.role != ImportRole.SEGMENTATION:
            continue
        candidate = candidates[choice.candidate_id]
        volume = candidate.file_volume
        if volume is None or not volume.can_segment:
            raise ValueError(f"{candidate.name}: this source cannot be opened as a scalar labelmap")
        previous = existing_masks.get("seg:" + candidate.key)
        geometry_provenance = None
        if choice.target_id:
            if not choice.reviewed:
                raise ValueError("Review and confirm the mask/image association before importing")
            target_id = resolved.get(choice.target_id, choice.target_id)
            target = loaded.get(target_id)
            if target is None:
                descriptor = next((item for item in existing if item.dataset_id == target_id), None)
                if descriptor is None:
                    raise ValueError("Segmentation target must be an imported image or an existing image in Add mode")
                target = imaging.loaded_dataset(target_id)
                if target is None and isinstance(descriptor, DicomSeriesDescriptor):
                    target = load_dicom_series(descriptor, cancel=cancel)
                    loaded[target_id] = target
            if not isinstance(target, LoadedImageDataset):
                raise ValueError("Choose an intensity image as the segmentation reference")
            assessment = assess_segmentation_geometry(volume, target, target_id,
                evidence=(*choice.reference_evidence, "reviewed manual reference selection"))
            if choice.geometry_decision is not None:
                assessment = select_geometry_decision(assessment, choice.geometry_decision,
                    review_context="reviewed image-segmentation import")
            if assessment.provenance.assessment_status in {"unmatched", "incompatible", "ambiguous"}:
                detail = (" Open advanced geometry review to compare the bounded candidates."
                          if assessment.candidates else "")
                raise ValueError("Segmentation geometry could not be reliably matched to the selected image. "
                                 "No automatic correction was applied." + detail)
            volume = apply_geometry_assessment(volume, assessment)
            geometry_provenance = assessment.provenance
            if assessment.notice:
                notices.append(candidate.name + ": " + assessment.notice)
            association = (previous.association if previous is not None and previous.target_dataset_id != previous.native_view_id
                           else association_description(volume, target))
        else:
            target_id = "mask-view:" + candidate.key
            frames, geometry = file_geometry(volume)
            if geometry is None:
                raise ValueError("Independent mask MPR requires an orthogonal physical grid; attach this mask to a valid image instead")
            descriptor = replace(volume.descriptor, dataset_id=target_id, kind=ImageKind.SEGMENTATION, modality="SEG")
            loaded[target_id] = GridReference(target_id, descriptor.description, volume.shape, frames, geometry)
            association = "Independent segmentation view · neutral background · original physical grid"
            assessment = assess_segmentation_geometry(
                volume, loaded[target_id], target_id, evidence=("independent mask view",))
            geometry_provenance = select_geometry_decision(assessment, "independent",
                review_context="reviewed image-segmentation import").provenance
        labelmap, warnings = import_labels(volume, target_id, association,
                                            geometry_provenance=geometry_provenance)
        if choice.associations and not choice.reviewed:
            raise ValueError("Review every additional mask/image association before importing")
        associations = ([] if choice.reference_labels == () else
                        [SegmentAssociation(target_id, choice.reference_labels)])
        for request in choice.associations:
            identity, dataset = resolve_image(request.target_dataset_id)
            associations.append(replace(request, target_dataset_id=identity))
        SegmentationService.validate_associations(labelmap, associations)
        previous = existing_masks.get(labelmap.segmentation_id)
        if previous is not None:
            # Reimport adds memberships while preserving the one original mask,
            # its reviewed coordinate anchor, and label visibility.
            combined = {a.target_dataset_id: a for a in previous.image_associations}
            for new in associations:
                old = combined.get(new.target_dataset_id)
                if old is not None:
                    values = None if old.label_values is None or new.label_values is None else tuple(sorted(set(old.label_values) | set(new.label_values)))
                    new = replace(new, label_values=values)
                combined[new.target_dataset_id] = new
            # A previously independent mask can acquire its first reviewed image
            # anchor. Its original canvas continues to use the native mask grid.
            if previous.target_dataset_id == previous.native_view_id and choice.target_id:
                previous = replace(previous, target_dataset_id=target_id, association=association)
            labelmap = replace(previous, associations=tuple(combined.values()))
            notices.append(candidate.name + ": retained the original reference and shared mask; added reviewed memberships")
        else:
            labelmap = replace(labelmap, associations=tuple(associations), opacity=.9 if not choice.target_id else .45)
        if not choice.target_id:
            descriptors.append(replace(descriptor, description=labelmap.name))
            loaded[target_id].description = labelmap.name
        for binding in labelmap.image_associations:
            if binding.target_dataset_id in (labelmap.target_dataset_id, labelmap.native_view_id):
                continue
            _, destination = resolve_image(binding.target_dataset_id)
            anchor = loaded.get(labelmap.target_dataset_id) or imaging.loaded_dataset(labelmap.target_dataset_id)
            link = None if replace_workspace else imaging.coordinate_link(labelmap.target_dataset_id, binding.target_dataset_id)
            mapping = image_coordinate_mapping(anchor, destination, link)
            notices.append(f"{candidate.name} → {destination.description}: {mapping.description}")
        maps.append(labelmap)
        notices.extend(warnings)
        notices.append(candidate.name + ": " + association)
    if (imaging.catalog_revision != revision or imaging.alignment_revision != alignment_revision
            or segmentation is not None and segmentation.revision != segmentation_revision):
        raise ValueError("Workspace changed during import; review the selection again")
    check_cancel(cancel)
    return PreparedImport(revision, replace_workspace, tuple(descriptors), tuple(loaded.values()), tuple(maps), tuple(notices),
                          segmentation_revision, alignment_revision, retained_descriptors=tuple(retained.values()))
