"""Cohort geometry QC over immutable case checkpoints.

This module coordinates the existing single-case GEOM engine.  It does not own
another transform/ranking implementation and never mutates a live workspace.
"""
from dataclasses import dataclass, field, replace
from enum import Enum
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

import numpy as np

from piriview.batch.storage import check_cancel
from piriview.core.provenance import Attribution, UserIdentity
from piriview.imaging.file_loader import FileVolume
from piriview.imaging.file_models import FileSeriesDescriptor, ImageKind
from piriview.imaging.models import LoadedImageDataset
from piriview.imaging.segmentation_geometry import (GeometryAssessment,
    GeometryRepairProvenance, apply_geometry_assessment,
    assess_segmentation_geometry)
from piriview.project.service import prepare_workspace


REPORT_FORMAT = 'PiriView geometry audit'
REPORT_SCHEMA_VERSION = 1
MAX_AUDIT_ASSOCIATIONS = 100000
MAX_REPORT_BYTES = 64 * 1024**2


class GeometryStatus(str, Enum):
    EXACT = 'Exact'
    VALID_DIFFERENT_GRID = 'Valid different grid'
    AUTO_REPAIRED = 'Auto-repaired'
    MANUALLY_REPAIRED = 'Manually repaired'
    AUTOMATIC_AVAILABLE = 'Automatic repair available'
    NEEDS_REVIEW = 'Needs review'
    INCOMPATIBLE = 'Incompatible'
    MISSING_REFERENCE = 'Missing reference'
    UNSUPPORTED = 'Unsupported'


class GeometryReadiness(str, Enum):
    READY = 'Geometry ready'
    REVIEW_REQUIRED = 'Geometry review required'


READY_STATUSES = frozenset({GeometryStatus.EXACT,
    GeometryStatus.VALID_DIFFERENT_GRID, GeometryStatus.AUTO_REPAIRED,
    GeometryStatus.MANUALLY_REPAIRED})
PROBLEM_STATUSES = frozenset(set(GeometryStatus) - READY_STATUSES)


def _geometry_digest(shape, affine):
    matrix = np.asarray(affine, dtype=float)
    payload = {'shape_zyx': list(shape), 'affine_xyz_lps_mm': matrix.tolist()}
    return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'),
                             allow_nan=False).encode()).hexdigest()


def _provenance_status(provenance):
    return {
        'exact_match': GeometryStatus.EXACT,
        'valid_different_grid': GeometryStatus.VALID_DIFFERENT_GRID,
        'automatically_corrected': GeometryStatus.AUTO_REPAIRED,
        'manually_corrected': GeometryStatus.MANUALLY_REPAIRED,
        'retained_original': GeometryStatus.NEEDS_REVIEW,
        'ambiguous': GeometryStatus.NEEDS_REVIEW,
        'unmatched': GeometryStatus.NEEDS_REVIEW,
        'incompatible': GeometryStatus.INCOMPATIBLE,
        'independent': GeometryStatus.UNSUPPORTED,
    }[provenance.assessment_status]


def validate_repair_provenance(provenance):
    """Reject internally inconsistent repaired-geometry claims."""
    if not isinstance(provenance, GeometryRepairProvenance):
        raise ValueError('Missing geometry repair provenance')
    repaired = provenance.assessment_status in {
        'automatically_corrected', 'manually_corrected'}
    if not repaired:
        return provenance
    automatic = provenance.assessment_status == 'automatically_corrected'
    if (provenance.decision != ('automatic' if automatic else 'manual')
            or provenance.automatic is not automatic
            or provenance.confidence != ('high' if automatic else 'review')
            or not provenance.selected_transform
            or not provenance.reference_dataset_id
            or provenance.resampling_occurred):
        raise ValueError('Repaired geometry provenance is internally inconsistent')
    if provenance.selected_transform == 'geom-a-legacy':
        return provenance
    selected = next((candidate for candidate in provenance.candidates_considered
                     if candidate.candidate_id == provenance.selected_transform), None)
    if selected is None:
        raise ValueError('Repaired geometry provenance is missing its selected candidate')
    if (selected.permutation != provenance.applied_permutation
            or selected.flips != provenance.applied_flips
            or selected.reference_geometry_adopted != provenance.reference_geometry_adopted):
        raise ValueError('Selected geometry candidate conflicts with the applied transform')
    return provenance


def saved_geometry_ready(provenance):
    """Read saved evidence only; never assess or infer a new spatial relation."""
    validate_repair_provenance(provenance)
    return _provenance_status(provenance) in READY_STATUSES


@dataclass(frozen=True)
class GeometryAssociationAudit:
    case_id: str
    checkpoint_file_id: str
    segmentation_id: str
    image_id: str
    status: GeometryStatus
    reason: str = ''
    selected_transform: str | None = None
    decision: str = 'none'
    confidence: str = 'none'
    evidence: tuple[str, ...] = ()
    original_geometry_sha256: str | None = None
    effective_geometry_sha256: str | None = None
    resampling_occurred: bool = False
    assessment: GeometryAssessment | None = field(default=None, repr=False, compare=False)

    @property
    def ready(self):
        return self.status in READY_STATUSES

    @property
    def problematic(self):
        return not self.ready

    def to_record(self):
        return {
            'case_id': self.case_id,
            'checkpoint_file_id': self.checkpoint_file_id,
            'segmentation_id': self.segmentation_id,
            'image_id': self.image_id,
            'status': self.status.value,
            'reason': self.reason,
            'repair_transform': self.selected_transform,
            'decision': self.decision,
            'confidence': self.confidence,
            'evidence': list(self.evidence),
            'original_geometry_sha256': self.original_geometry_sha256,
            'effective_geometry_sha256': self.effective_geometry_sha256,
            'normalization_resampling': self.resampling_occurred,
        }


@dataclass(frozen=True)
class GeometryCaseAudit:
    case_id: str
    checkpoint_file_id: str
    checkpoint_sha256: str
    associations: tuple[GeometryAssociationAudit, ...]

    @property
    def readiness(self):
        return (GeometryReadiness.READY if all(item.ready for item in self.associations)
                else GeometryReadiness.REVIEW_REQUIRED)

    @property
    def status(self):
        if not self.associations:
            return GeometryStatus.EXACT
        priority = (GeometryStatus.MISSING_REFERENCE, GeometryStatus.INCOMPATIBLE,
                    GeometryStatus.UNSUPPORTED, GeometryStatus.NEEDS_REVIEW,
                    GeometryStatus.AUTOMATIC_AVAILABLE,
                    GeometryStatus.MANUALLY_REPAIRED, GeometryStatus.AUTO_REPAIRED,
                    GeometryStatus.VALID_DIFFERENT_GRID, GeometryStatus.EXACT)
        return next(status for status in priority
                    if any(item.status is status for item in self.associations))


@dataclass(frozen=True)
class GeometryAuditSummary:
    cases_audited: int
    associations_audited: int
    exact: int
    valid_different_grid: int
    automatically_repaired: int
    manually_repaired: int
    unresolved: int
    incompatible_missing: int
    unsupported: int
    normalized_resampled: int


@dataclass(frozen=True)
class GeometryAudit:
    project_id: str
    catalogue_sha256: str
    cases: tuple[GeometryCaseAudit, ...]
    reviewed_by: Attribution | None = None

    @property
    def associations(self):
        return tuple(item for case in self.cases for item in case.associations)

    @property
    def readiness(self):
        return (GeometryReadiness.READY if all(case.readiness is GeometryReadiness.READY
                                               for case in self.cases)
                else GeometryReadiness.REVIEW_REQUIRED)

    @property
    def summary(self):
        items = self.associations
        return GeometryAuditSummary(
            len(self.cases), len(items),
            sum(item.status is GeometryStatus.EXACT for item in items),
            sum(item.status is GeometryStatus.VALID_DIFFERENT_GRID for item in items),
            sum(item.status is GeometryStatus.AUTO_REPAIRED for item in items),
            sum(item.status is GeometryStatus.MANUALLY_REPAIRED for item in items),
            sum(item.status in {GeometryStatus.AUTOMATIC_AVAILABLE,
                                GeometryStatus.NEEDS_REVIEW} for item in items),
            sum(item.status in {GeometryStatus.INCOMPATIBLE,
                                GeometryStatus.MISSING_REFERENCE} for item in items),
            sum(item.status is GeometryStatus.UNSUPPORTED for item in items),
            sum(item.resampling_occurred for item in items))

    @property
    def problem_case_ids(self):
        return tuple(case.case_id for case in self.cases
                     if case.readiness is GeometryReadiness.REVIEW_REQUIRED)


@dataclass(frozen=True)
class GeometryRepairBatchResult:
    repaired_case_ids: tuple[str, ...]
    failures: tuple[tuple[str, str], ...]


def _saved_audit(case_id, checkpoint_file_id, mask, image_id, provenance):
    validate_repair_provenance(provenance)
    status = _provenance_status(provenance)
    return GeometryAssociationAudit(
        case_id, checkpoint_file_id, mask.segmentation_id, image_id, status,
        provenance.evidence[-1] if provenance.evidence else '',
        provenance.selected_transform, provenance.decision, provenance.confidence,
        provenance.evidence,
        _geometry_digest(provenance.original_shape, provenance.original_affine),
        _geometry_digest(provenance.effective_shape, provenance.effective_affine),
        provenance.resampling_occurred)


def _mask_volume(mask):
    descriptor = FileSeriesDescriptor(mask.segmentation_id, mask.source_path,
        'saved-labelmap', mask.name, mask.values.shape[0], ImageKind.SEGMENTATION,
        modality='SEG')
    source = None if mask.geometry_provenance is None else mask.geometry_provenance.source_geometry
    return FileVolume(descriptor, mask.values, mask.affine,
                      geometry_evidence=source)


def audit_project_document(case_id, checkpoint_file_id, checkpoint_sha256,
                           document, prepared, *, required_image_ids=None):
    """Audit one restored checkpoint through the GEOM-A+B engine."""
    required = None if required_image_ids is None else set(required_image_ids)
    results = []
    for mask in document.masks:
        for association in mask.image_associations:
            image_id = association.target_dataset_id
            if image_id == mask.native_view_id or required is not None and image_id not in required:
                continue
            if len(results) >= MAX_AUDIT_ASSOCIATIONS:
                raise ValueError('Geometry audit exceeds the supported association count')
            descriptor = prepared.imaging.series_by_id(image_id)
            if descriptor is None:
                results.append(GeometryAssociationAudit(case_id, checkpoint_file_id,
                    mask.segmentation_id, image_id, GeometryStatus.MISSING_REFERENCE,
                    'Associated image is absent from the checkpoint'))
                continue
            try:
                reference = prepared.imaging.load_series(image_id)
            except Exception as error:
                results.append(GeometryAssociationAudit(case_id, checkpoint_file_id,
                    mask.segmentation_id, image_id, GeometryStatus.MISSING_REFERENCE,
                    str(error)))
                continue
            if not isinstance(reference, LoadedImageDataset) or reference.mpr_geometry is None:
                results.append(GeometryAssociationAudit(case_id, checkpoint_file_id,
                    mask.segmentation_id, image_id, GeometryStatus.UNSUPPORTED,
                    'Associated image does not provide a regular physical grid'))
                continue
            provenance = mask.geometry_provenance
            if (provenance is not None and provenance.reference_dataset_id == image_id
                    and provenance.assessment_status in {
                        'exact_match', 'valid_different_grid', 'automatically_corrected',
                        'manually_corrected', 'retained_original', 'independent'}):
                results.append(_saved_audit(case_id, checkpoint_file_id, mask,
                                             image_id, provenance))
                continue
            try:
                assessment = assess_segmentation_geometry(
                    _mask_volume(mask), reference, image_id,
                    evidence=('declared source reference',
                              'saved checkpoint image-segmentation association'))
                status = _provenance_status(assessment.provenance)
                if assessment.provenance.assessment_status == 'automatically_corrected':
                    status = GeometryStatus.AUTOMATIC_AVAILABLE
                results.append(GeometryAssociationAudit(
                    case_id, checkpoint_file_id, mask.segmentation_id, image_id,
                    status, assessment.provenance.evidence[-1]
                    if assessment.provenance.evidence else '',
                    assessment.provenance.selected_transform,
                    assessment.provenance.decision,
                    assessment.provenance.confidence,
                    assessment.provenance.evidence,
                    _geometry_digest(assessment.provenance.original_shape,
                                     assessment.provenance.original_affine),
                    _geometry_digest(assessment.provenance.effective_shape,
                                     assessment.provenance.effective_affine),
                    assessment.provenance.resampling_occurred, assessment))
            except (TypeError, ValueError, np.linalg.LinAlgError) as error:
                results.append(GeometryAssociationAudit(case_id, checkpoint_file_id,
                    mask.segmentation_id, image_id, GeometryStatus.UNSUPPORTED,
                    str(error)))
    return GeometryCaseAudit(case_id, checkpoint_file_id, checkpoint_sha256,
                             tuple(results))


def _audit_case(store, case, cancel=None, *, required_image_ids=None):
    check_cancel(cancel)
    document, resolver = store.read_case(case.case_id)
    unresolved = resolver.resolve()
    if unresolved:
        items = []
        required = None if required_image_ids is None else set(required_image_ids)
        for mask in document.masks:
            for association in mask.image_associations:
                image_id = association.target_dataset_id
                if image_id == mask.native_view_id or required is not None and image_id not in required:
                    continue
                items.append(GeometryAssociationAudit(case.case_id, case.current.file_id,
                    mask.segmentation_id, image_id, GeometryStatus.MISSING_REFERENCE,
                    'Original image source is missing or changed'))
        return GeometryCaseAudit(case.case_id, case.current.file_id,
                                 case.current.sha256, tuple(items))
    prepared = prepare_workspace(document, resolver)
    return audit_project_document(case.case_id, case.current.file_id,
        case.current.sha256, document, prepared,
        required_image_ids=required_image_ids)


def audit_cases(store, case_ids=None, cancel=None, reviewer=None):
    """Audit selected/current cases sequentially without retaining patient arrays."""
    store.verify_current()
    initial = store.digest
    selected = tuple(case_ids) if case_ids is not None else tuple(
        case.case_id for case in store.catalogue.cases)
    if len(set(selected)) != len(selected):
        raise ValueError('Select each case only once for geometry audit')
    by_id = {case.case_id: case for case in store.catalogue.cases}
    if any(case_id not in by_id for case_id in selected):
        raise ValueError('Geometry audit selection contains an unknown case')
    results = []
    for case_id in selected:
        results.append(_audit_case(store, by_id[case_id], cancel))
        if sum(len(item.associations) for item in results) > MAX_AUDIT_ASSOCIATIONS:
            raise ValueError('Geometry audit exceeds the supported association count')
    check_cancel(cancel)
    store.verify_current()
    if store.digest != initial:
        raise ValueError('Batch Workspace changed during geometry audit; retry')
    attribution = Attribution.capture(reviewer) if isinstance(reviewer, UserIdentity) else None
    return GeometryAudit(store.catalogue.definition.project_id, initial,
                         tuple(results), attribution)


def require_geometry_ready(audit, operation='the requested operation'):
    if audit.readiness is not GeometryReadiness.READY:
        problems = (audit.problem_case_ids if isinstance(audit, GeometryAudit)
                    else (audit.case_id,))
        names = ', '.join(problems[:5])
        suffix = '…' if len(problems) > 5 else ''
        raise ValueError(f'Geometry review required before {operation}: {names}{suffix}')
    return audit


def _automatic_updates(document, case_audit):
    by_mask = {}
    association_count = {}
    for mask in document.masks:
        association_count[mask.segmentation_id] = sum(
            item.target_dataset_id != mask.native_view_id for item in mask.image_associations)
    for item in case_audit.associations:
        if item.status is GeometryStatus.AUTOMATIC_AVAILABLE:
            by_mask.setdefault(item.segmentation_id, []).append(item)
    updates = {}
    for segmentation_id, items in by_mask.items():
        if len(items) != 1 or association_count.get(segmentation_id) != 1:
            raise ValueError('Automatic batch repair requires one unambiguous image association per segmentation')
        item = items[0]
        if item.assessment is None or not item.assessment.corrected:
            raise ValueError('Automatic repair candidate is unavailable; re-run the geometry audit')
        mask = next(mask for mask in document.masks
                    if mask.segmentation_id == segmentation_id)
        before_labels = set(np.unique(mask.values))
        repaired = apply_geometry_assessment(_mask_volume(mask), item.assessment)
        if set(np.unique(repaired.pixels)) != before_labels:
            raise ValueError('Geometry repair changed integer label identities')
        updates[segmentation_id] = replace(mask, values=repaired.pixels,
            affine=repaired.affine,
            geometry_provenance=item.assessment.provenance)
    if not updates:
        raise ValueError('No approved automatic geometry repair is available for this case')
    return tuple(updates.get(mask.segmentation_id, mask) for mask in document.masks)


def apply_automatic_repairs(store, audit, user, cancel=None):
    """Create one new immutable checkpoint per successfully repaired case."""
    if not isinstance(audit, GeometryAudit) or audit.project_id != store.catalogue.definition.project_id:
        raise ValueError('Geometry audit belongs to another Batch Workspace')
    if store.digest != audit.catalogue_sha256:
        raise ValueError('Batch Workspace changed after the geometry audit; audit again')
    repaired, failures = [], []
    for audited in audit.cases:
        if not any(item.status is GeometryStatus.AUTOMATIC_AVAILABLE
                   for item in audited.associations):
            continue
        try:
            check_cancel(cancel)
            case = store.catalogue.case(audited.case_id)
            if ((case.current.file_id, case.current.sha256) !=
                    (audited.checkpoint_file_id, audited.checkpoint_sha256)):
                raise ValueError('Case checkpoint changed after the geometry audit')
            fresh = _audit_case(store, case, cancel)
            document, _resolver = store.read_case(case.case_id)
            masks = _automatic_updates(document, fresh)
            store.write_repaired_case(document, masks, user=user,
                case_id=case.case_id, expected_file_id=case.current.file_id,
                expected_sha256=case.current.sha256, cancel=cancel)
            repaired.append(case.case_id)
        except Exception as error:
            if cancel is not None and cancel.is_set():
                raise
            failures.append((audited.case_id, str(error)))
    return GeometryRepairBatchResult(tuple(repaired), tuple(failures))


def export_geometry_audit(audit, path):
    """Write an immutable, patient-minimal JSON geometry QC record."""
    if not isinstance(audit, GeometryAudit):
        raise ValueError('Invalid geometry audit')
    payload = {
        'format': REPORT_FORMAT,
        'schema_version': REPORT_SCHEMA_VERSION,
        'project_id': audit.project_id,
        'catalogue_sha256': audit.catalogue_sha256,
        'readiness': audit.readiness.value,
        'reviewed_by': None if audit.reviewed_by is None else {
            'user_id': audit.reviewed_by.user_id,
            'username': audit.reviewed_by.username,
            'origin': audit.reviewed_by.origin,
            'recorded_at': audit.reviewed_by.recorded_at,
        },
        'summary': audit.summary.__dict__,
        'associations': [item.to_record() for item in audit.associations],
        'privacy_notice': ('Case, image and segmentation identifiers are preserved; '
                           'patient/group labels are not added. This report does not claim anonymization.'),
    }
    raw = (json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      allow_nan=False, indent=2) + '\n').encode()
    if len(raw) > MAX_REPORT_BYTES:
        raise ValueError('Geometry audit report exceeds the supported size')
    destination = Path(path).expanduser().resolve()
    if not destination.parent.is_dir():
        raise FileNotFoundError('Choose an existing folder for the geometry audit report')
    if destination.exists() or destination.is_symlink():
        raise FileExistsError('Choose a new geometry audit report; reports are immutable')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix='.geometry-audit-', suffix='.tmp',
                                         dir=destination.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(raw); handle.flush(); os.fsync(handle.fileno())
        try:
            # Same-directory hard-link publication is atomic and cannot replace
            # a destination that appeared after the initial check.
            os.link(temporary, destination)
        except FileExistsError as error:
            raise FileExistsError('Choose a new geometry audit report; reports are immutable') from error
        temporary.unlink()
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
