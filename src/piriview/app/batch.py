"""Manual cohort coordination; existing viewer services remain the live owners."""
from dataclasses import dataclass, replace
import json
from pathlib import Path
import re
import tempfile

import numpy as np

from piriview.batch.storage import BatchStore, check_cancel, source_bindings
from piriview.core.provenance import ProjectProvenance, UserIdentity
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.file_models import FileSeriesDescriptor, ImageKind
from piriview.segmentation.service import SegmentationService
from piriview.project.service import PreparedWorkspace
from piriview.core.workspace import WorkspacePresentation


@dataclass(frozen=True)
class DirectCaseSpec:
    candidate_id: str
    name: str
    patient_id: str = ''


@dataclass(frozen=True)
class PreparedCase:
    case_id: str
    catalogue_digest: str
    workspace: PreparedWorkspace


def _medical_stem(path):
    """Return a useful case/group label without format or nnU-Net channel suffix."""
    name = Path(path).name
    lower = name.casefold()
    for suffix in ('.nii.gz', '.hdr.gz', '.img.gz', '.nrrd', '.nhdr', '.mha', '.mhd',
                   '.nii', '.hdr', '.img', '.mgh', '.mgz'):
        if lower.endswith(suffix):
            name = name[:-len(suffix)]
            break
    name = re.sub(r'_\d{4}$', '', name).strip(' ._-')
    return name or 'Case'


def suggested_descriptor_identity(descriptor):
    """Suggest editable case and group labels while preserving opaque internal IDs."""
    if isinstance(descriptor, FileSeriesDescriptor):
        base = _medical_stem(descriptor.source_path)
        if descriptor.component:
            component = '-'.join(str(value + 1) for value in descriptor.component)
            return f'{base} — component {component}', base
        return base, base
    patient_id = ''
    if descriptor.instances:
        try:
            import pydicom
            header = pydicom.dcmread(descriptor.instances[0].path, stop_before_pixels=True,
                                     specific_tags=('PatientID',))
            patient_id = str(getattr(header, 'PatientID', '') or '').strip()
        except Exception:
            patient_id = ''
    series = descriptor.description.strip() or descriptor.modality.strip()
    if descriptor.series_number is not None:
        series = (series + f' {descriptor.series_number}').strip()
    name = ' — '.join(value for value in (patient_id, series) if value)
    # A source-based fallback is editable grouping evidence, not proof of identity.
    if not patient_id:
        patient_id = str(descriptor.series_uid).strip()
    return name or descriptor.description or descriptor.series_uid or 'DICOM case', patient_id


def suggested_case_identity(candidate):
    return suggested_descriptor_identity(candidate.descriptor)


def associated_case_groups(scan, choices):
    """Partition reviewed roles without guessing references or changing geometry."""
    from piriview.app.importing import ImportRole
    from piriview.imaging.imports import ImportScan
    choices = tuple(choices)
    candidates = {candidate.key: candidate for candidate in scan.candidates}
    if (len(choices) != len(candidates)
            or {choice.candidate_id for choice in choices} != set(candidates)):
        raise ValueError('Review every candidate exactly once')
    if any(not isinstance(choice.role, ImportRole) for choice in choices):
        raise ValueError('Invalid import role')
    images = tuple(choice for choice in choices if choice.role == ImportRole.IMAGE)
    masks = tuple(choice for choice in choices if choice.role == ImportRole.SEGMENTATION)
    ids = {choice.candidate_id for choice in images}
    if not ids:
        raise ValueError('Choose at least one item as Image')
    if any(choice.target_id not in ids or choice.associations for choice in masks):
        raise ValueError('Every segmentation must reference one included case image, without additional images')
    if any(not choice.reviewed for choice in masks):
        raise ValueError('Review every segmentation association before adding cases')
    groups = {}
    for image in images:
        group = (image, *(mask for mask in masks if mask.target_id == image.candidate_id))
        groups[image.candidate_id] = (ImportScan(tuple(candidates[c.candidate_id] for c in group), (), len(group)), group)
    return groups


class BatchController:
    def __init__(self, viewer):
        self.viewer = viewer
        self._online_user = viewer.current_user
        self._legacy_user = None
        self.store: BatchStore | None = None
        self.active_case_id: str | None = None
        self.dataset_package = None
        self.geometry_audit = None
        self._saved_stamp = None
        self._saved_presentation = None
        self.pending_case_fields = {}

    def missing_patient_group_suggestions(self, case_ids, cancel=None):
        """Suggest groups from saved primary images without changing checkpoints."""
        self.require_inactive()
        self.store.require('admin')
        self.store.verify_current()
        suggestions = []
        for case_id in case_ids:
            check_cancel(cancel)
            case = self.store.catalogue.case(case_id)
            if case.patient_id.strip() or not case.bindings:
                continue
            document, _ = self.store.read_case(case_id)
            primary = case.fusion_pair[0] if case.fusion_pair else case.bindings[0].dataset_id
            descriptor = next(series.descriptor for series in document.series
                              if series.descriptor.dataset_id == primary)
            suggestion = suggested_descriptor_identity(descriptor)[1]
            if suggestion:
                suggestions.append((case.case_id, case.name, suggestion))
        return tuple(suggestions)

    @property
    def active(self):
        return self.active_case_id is not None

    def require_inactive(self):
        if self.active:
            raise ValueError('Save and End Batch before replacing or importing workspace sources')

    def begin_legacy_project(self, identity):
        """Explicit credential-verified access to an existing local-owned project."""
        self.require_inactive()
        if self.store is not None or self._legacy_user is not None:
            raise ValueError('Close the current Batch session first')
        if (self.viewer.series_catalog() or self.viewer.segmentation.maps()
                or self.viewer.measurements.records()):
            raise ValueError('Save and close the current workspace before unlocking a legacy project')
        if not isinstance(identity, UserIdentity) or not identity.user_id.startswith('local:'):
            raise ValueError('A verified local profile is required')
        self._legacy_user = identity
        self.viewer.current_user = identity
        self.viewer.segmentation.set_current_user(identity)
        self.viewer.measurements.set_current_user(identity)

    def end_legacy_project(self):
        if self._legacy_user is None:
            return
        self.viewer.current_user = self._online_user
        self.viewer.segmentation.set_current_user(self._online_user)
        self.viewer.measurements.set_current_user(self._online_user)
        self._legacy_user = None

    def check_standalone_destination(self, path):
        self.require_inactive()
        if self.store is not None:
            destination = Path(path).expanduser().resolve()
            if destination == self.store.path.resolve() or destination.is_relative_to(self.store.data_root.parent.resolve()):
                raise ValueError('Batch checkpoints are immutable. Save a standalone copy outside the batch data folder.')

    def attach(self, store):
        self.require_inactive()
        self.pending_case_fields.clear()
        # Bind storage operations to this authenticated session, never the user
        # who happened to open the object in a previous window/session.
        store = BatchStore(store.path, store.catalogue, store.digest, self.viewer.current_user, store.legacy_schema)
        store.require('read')
        self.store = store
        self.dataset_package = None
        self.geometry_audit = None

    def detach(self):
        self.require_inactive()
        self.pending_case_fields.clear()
        self.store = None
        self.dataset_package = None
        self.geometry_audit = None
        self.end_legacy_project()

    def create(self, path, definition):
        self.require_inactive()
        if self._legacy_user is not None:
            raise ValueError('Close legacy project access before creating a new Batch project')
        return BatchStore.create(path, definition, user=self.viewer.current_user)

    def open(self, path):
        self.require_inactive()
        return BatchStore.open(path, user=self.viewer.current_user)

    def reload_catalogue(self, *, permission='read'):
        """Reload persisted metadata without discarding an active case's conflict pin."""
        if self.store is None:
            raise ValueError('Open a Batch project before refreshing its recipients')
        latest = BatchStore.open(self.store.path, user=self.viewer.current_user)
        latest.require(permission)
        if latest.catalogue.definition.project_id != self.store.catalogue.definition.project_id:
            raise ValueError('The project file was replaced; close this project and open it again')
        if latest.digest != self.store.digest or latest.user != self.store.user:
            if self.active:
                raise ValueError('The project changed. Save and end the active Batch review before refreshing recipients')
            self.attach(latest)
        return self.store

    def add_case(self, capture, **metadata):
        self.require_inactive()
        return self.store.write_case(capture, user=self.viewer.current_user, **metadata)

    def add_direct_cases(self, scan, specs, cancel=None):
        """Build one isolated case at a time without replacing the live viewer."""
        self.require_inactive()
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        if len(self.store.catalogue.definition.required_channels) != 1:
            raise ValueError('Direct bulk addition requires a one-channel project; register reviewed multi-image cases individually')
        specs = tuple(specs)
        candidates = {candidate.key: candidate for candidate in scan.candidates}
        if not specs or len({spec.candidate_id for spec in specs}) != len(specs):
            raise ValueError('Select at least one distinct image case')
        if any(spec.candidate_id not in candidates for spec in specs):
            raise ValueError('A selected image is no longer in the reviewed list')
        existing_names = {case.name.strip().casefold() for case in self.store.catalogue.cases}
        proposed_names = [spec.name.strip().casefold() for spec in specs]
        if len(set(proposed_names)) != len(proposed_names) or existing_names.intersection(proposed_names):
            raise ValueError('Every case needs a unique name in this Batch Workspace')
        for spec in specs:
            descriptor = candidates[spec.candidate_id].descriptor
            if (isinstance(descriptor, FileSeriesDescriptor) and descriptor.kind != ImageKind.SCALAR
                    or getattr(descriptor, 'modality', '') in ('SEG', 'RTSTRUCT', 'RGB', 'FUSION')):
                raise ValueError('Direct case addition accepts scalar images only; register reviewed masks from the current workspace')
        from piriview.app.importing import ImportChoice, ImportRole
        from piriview.imaging.imports import ImportScan
        added = []
        for spec in specs:
            check_cancel(cancel)
            candidate = candidates[spec.candidate_id]
            one = ImportScan((candidate,), (), 1)
            choice = ImportChoice(candidate.key, ImportRole.IMAGE, reviewed=True)
            added.append(self.add_associated_case(one, (choice,), name=spec.name,
                                                 patient_id=spec.patient_id, cancel=cancel))
        return tuple(added)

    def add_associated_cases(self, scan, choices, specs, cancel=None):
        """Reuse the single-case transaction, releasing staged owners between cases."""
        self.require_inactive()
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        groups = associated_case_groups(scan, choices)
        specs = tuple(specs)
        names = [spec.name.strip().casefold() for spec in specs]
        existing = {case.name.strip().casefold() for case in self.store.catalogue.cases}
        if (not specs or len({spec.candidate_id for spec in specs}) != len(specs)
                or any(spec.candidate_id not in groups for spec in specs)):
            raise ValueError('Select distinct reviewed image cases')
        if not all(names) or len(set(names)) != len(names) or existing.intersection(names):
            raise ValueError('Every case needs a unique name in this Batch Workspace')
        return tuple(self.add_associated_case(*groups[spec.candidate_id], name=spec.name,
                     patient_id=spec.patient_id, cancel=cancel) for spec in specs)

    def add_associated_case(self, scan, choices, *, name, patient_id='', cancel=None):
        """Register one reviewed image with any number of associated labelmaps."""
        self.require_inactive()
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        if len(self.store.catalogue.definition.required_channels) != 1:
            raise ValueError('Associated file import currently requires a one-channel project; '
                             'register reviewed multi-image cases from the current workspace')
        from piriview.app.controller import ViewerController
        from piriview.app.importing import ImportRole
        from piriview.navigation.service import NavigationService
        choices = tuple(choices)
        images = tuple(choice for choice in choices if choice.role == ImportRole.IMAGE)
        masks = tuple(choice for choice in choices if choice.role == ImportRole.SEGMENTATION)
        if len(images) != 1:
            raise ValueError('Choose exactly one image for this associated case')
        image_id = images[0].candidate_id
        if any(choice.target_id != image_id for choice in masks):
            raise ValueError('Every included segmentation must use the case image as its reviewed reference')
        check_cancel(cancel)
        isolated = ViewerController(NavigationService(), user=self.viewer.current_user)
        try:
            isolated.navigation.select_cell(0)
            prepared = isolated.prepare_import(scan, choices, replace_workspace=True)
            isolated.commit_import(prepared)
            descriptor = next(item for item in prepared.descriptors if item.dataset_id == image_id)
            isolated.assign_series_to_cell(descriptor.dataset_id, cell_id=0)
            isolated.batch.attach(self.store)
            capture, target = isolated.batch.registration_capture(WorkspacePresentation(), descriptor.dataset_id)
            channel = self.store.catalogue.definition.required_channels[0]
            return self.store.write_case(capture, user=self.viewer.current_user, name=name,
                patient_id=patient_id, channels={descriptor.dataset_id: channel},
                target_map_id=target, cancel=cancel)
        finally:
            # Controller/service callbacks form cycles. Release large arrays now,
            # not at an unpredictable later garbage-collection pass.
            isolated.clear_workspace(reason='Isolated case intake finished')

    def create_dataset_snapshot(self, selections, path, dataset_id, name='', cancel=None):
        if self.active:
            raise ValueError('Save and End Batch before freezing a dataset snapshot')
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        from piriview.batch.dataset import create_dataset_snapshot
        return create_dataset_snapshot(self.store, selections, self.viewer.current_user,
                                       path, dataset_id, name, cancel)

    def create_portable_dataset(self, selections, destination, dataset_id, name='', cancel=None):
        """Freeze and package one selection without requiring a retained interim snapshot."""
        if self.active:
            raise ValueError('Finalize and end the active case before creating a portable dataset')
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        destination = Path(destination).expanduser().resolve()
        if not destination.parent.is_dir():
            raise FileNotFoundError('Choose an existing parent folder for the portable dataset')
        from piriview.batch.dataset import create_dataset_snapshot
        from piriview.batch.package import export_dataset_package
        with tempfile.TemporaryDirectory(prefix='.piriview-snapshot-',
                                         dir=destination.parent) as temporary:
            snapshot_path = Path(temporary) / 'dataset.piridataset.json'
            create_dataset_snapshot(self.store, selections, self.viewer.current_user,
                                    snapshot_path, dataset_id, name, cancel)
            return export_dataset_package(snapshot_path, self.store, destination,
                                          self.viewer.current_user, cancel)

    def create_dataset(self, selections, destination, dataset_id, name=''):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.dataset_versions import DatasetVersions
        return DatasetVersions.create(destination, self.store, selections, dataset_id, name)

    def edit_dataset(self, dataset, operation, *args, **kwargs):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        if operation not in ('new_draft', 'add_cases', 'remove_cases', 'publish', 'discard', 'remove_version'):
            raise ValueError('Unknown Dataset action')
        return getattr(dataset, operation)(self.store, *args, **kwargs)

    def export_dataset_package(self, snapshot_path, destination, cancel=None):
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        from piriview.batch.package import export_dataset_package
        return export_dataset_package(snapshot_path, self.store, destination,
                                      self.viewer.current_user, cancel)

    def export_portable_project(self, destination, cancel=None):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.portable_project import export_project
        return export_project(self.store, destination, self.viewer.current_user, cancel)

    def import_portable_project(self, source, destination, cancel=None, *, user_mapping=None,
                                 local_profiles=(), expected_catalogue_sha256=None):
        if self._legacy_user is not None:
            raise ValueError('Close legacy project access before importing a new Batch project')
        self.require_inactive()
        from piriview.batch.portable_project import import_project
        return import_project(source, destination, self.viewer.current_user, cancel,
            user_mapping=user_mapping, local_profiles=local_profiles,
            expected_catalogue_sha256=expected_catalogue_sha256)

    def export_case_files(self, case_ids, destination, **options):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.exporting import export_cases
        return export_cases(self.store, case_ids, destination, **options)

    def open_dataset_package(self, path, cancel=None):
        from piriview.batch.package import open_dataset_package
        result = open_dataset_package(path, cancel)
        self.dataset_package = result
        return result

    def experiment_dataset(self, path, cancel=None):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.experiment import open_experiment_dataset
        return open_experiment_dataset(path, self.store, cancel)

    def experiment_project(self, path):
        """Open an authorized project for preparation without switching the viewer."""
        self.require_inactive()
        other = BatchController(self.viewer)
        other.attach(other.open(path))
        return other

    def experiment_project_cases(self, selections, dataset_id, name='', cancel=None):
        """Retain an immutable snapshot so later experiment verification can reopen it."""
        from uuid import uuid4
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace project first')
        selections = tuple(selections)
        if not selections:
            raise ValueError('Select at least one case')
        self.store.verify_current()
        for selection in selections:
            self.store.require('export', case_id=selection.case_id)
        root = self.store.data_root / 'datasets'
        if any(p.is_symlink() for p in (self.store.data_root.parent, self.store.data_root, root)):
            raise ValueError('Dataset storage cannot be a symbolic link')
        if not root.resolve().is_relative_to(self.store.path.parent.resolve()):
            raise ValueError('Dataset storage escapes the selected project folder')
        root.mkdir(parents=True, exist_ok=True)
        path = root / (uuid4().hex + '.piridataset.json')
        self.create_dataset_snapshot(selections, path, dataset_id, name, cancel)
        return self.experiment_dataset(path, cancel)

    def review_experiment(self, path, options, environment, cancel=None):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.experiment import review_experiment
        return review_experiment(path, self.store, options, environment, cancel)

    def freeze_experiment(self, path, review, environment, *, confirmed=False, cancel=None):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.experiment import freeze_experiment
        return freeze_experiment(path, self.store, review, environment, confirmed=confirmed, cancel=cancel)

    def verify_experiment(self, path, environment, cancel=None):
        self.require_inactive()
        if self.store is None:
            raise ValueError('Open a Batch Workspace first')
        from piriview.batch.experiment import verify_experiment
        return verify_experiment(path, self.store, environment, cancel)

    def statistics_jobs(self):
        from piriview.batch.statistics import list_jobs
        if self.store is None:return ()
        return list_jobs(self.store)

    def inference_jobs(self):
        from piriview.batch.inference import list_jobs
        return list_jobs(self.store) if self.store else ()

    def create_inference_job(self, case_ids, plan, review, engine, **consent):
        from piriview.batch.inference import create_job
        self.require_inactive()
        if self.store is None: raise ValueError('Open a Batch Workspace first')
        return create_job(self.store, case_ids, plan, review, engine, **consent)

    def run_inference_job(self, job_id, runtime, models, workflows, **options):
        from piriview.app.batch_inference import execute_job
        self.require_inactive()
        if self.store is None: raise ValueError('Open a Batch Workspace first')
        return execute_job(self.store, job_id, runtime, models, workflows, **options)

    def accept_inference_case(self, job_id, case_id, **review):
        from piriview.app.batch_inference import accept_candidate
        self.require_inactive()
        if self.store is None: raise ValueError('Open a Batch Workspace first')
        result = accept_candidate(self.store, job_id, case_id, **review)
        self.geometry_audit = None
        return result

    def create_statistics_job(self,case_ids,plan):
        from piriview.batch.statistics import create_job
        if self.store is None:raise ValueError('Open a Batch Workspace first')
        if self.content_dirty():raise ValueError('Save the active case before starting batch statistics')
        return create_job(self.store,case_ids,plan)

    def run_statistics_job(self,job_id,cancel=None,progress=None):
        from piriview.app.batch_statistics import execute_job
        if self.store is None:raise ValueError('Open a Batch Workspace first')
        return execute_job(self.store,job_id,cancel,progress)

    def export_statistics_job(self,job_id,path,format_,*,overwrite=False,cancel=None,profile=None,snapshot_digest=None):
        from piriview.app.batch_statistics import export_job
        if self.store is None:raise ValueError('Open a Batch Workspace first')
        return export_job(self.store,job_id,path,format_,overwrite=overwrite,cancel=cancel,profile=profile,snapshot_digest=snapshot_digest)

    def audit_geometry(self, case_ids=None, cancel=None):
        if self.active:
            raise ValueError('Save and End Batch before auditing immutable case checkpoints')
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        from piriview.batch.geometry import audit_cases
        result = audit_cases(self.store, case_ids, cancel, self.viewer.current_user)
        self.geometry_audit = result
        return result

    def apply_geometry_repairs(self, audit=None, cancel=None):
        if self.active:
            raise ValueError('Save and End Batch before creating repaired case checkpoints')
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        from piriview.batch.geometry import apply_automatic_repairs
        result = apply_automatic_repairs(self.store, audit or self.geometry_audit,
                                         self.viewer.current_user, cancel)
        self.geometry_audit = None
        return result

    def export_geometry_audit(self, path, audit=None):
        from piriview.batch.geometry import export_geometry_audit
        return export_geometry_audit(audit or self.geometry_audit, path)

    def import_training_pair(self, manifest_path, *, name='', patient_id='', cancel=None):
        """Stage a dev47 pair through the normal reviewed image/mask import owner."""
        self.require_inactive()
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        from piriview.app.importing import ImportChoice, ImportRole
        from piriview.batch.package import read_paired_training_manifest
        pair = read_paired_training_manifest(manifest_path)
        check_cancel(cancel)
        scan = self.viewer.scan_import((pair.image_path, pair.segmentation_path))
        by_path = {}
        for candidate in scan.candidates:
            path = getattr(candidate.descriptor, 'source_path', '')
            if path:
                by_path.setdefault(str(Path(path).resolve()), []).append(candidate)
        images = by_path.get(str(pair.image_path), ())
        segmentations = by_path.get(str(pair.segmentation_path), ())
        if len(images) != 1 or len(segmentations) != 1 or len(scan.candidates) != 2:
            raise ValueError('Paired training import requires one scalar image and one segmentation component')
        choices = (ImportChoice(images[0].key, ImportRole.IMAGE, reviewed=True),
                   ImportChoice(segmentations[0].key, ImportRole.SEGMENTATION,
                                images[0].key, True))
        return self.add_associated_case(scan, choices, name=name or pair.case_id,
                                        patient_id=patient_id, cancel=cancel)

    def save(self, capture, *, notes, coverage, cancel=None):
        if not self.active:
            raise ValueError('No active batch case')
        check_cancel(cancel)
        return self.store.write_case(capture, user=self.viewer.current_user,
                                    case_id=self.active_case_id, notes=notes, coverage=coverage, cancel=cancel,
                                    field_values=self.pending_case_fields or None)

    def mark_saved(self, presentation):
        self.pending_case_fields.clear()
        self.viewer.vascular.mark_saved()
        self._saved_stamp = self.viewer.project_stamp()
        self._saved_presentation = self._presentation_key(presentation)

    @staticmethod
    def _presentation_key(presentation):
        payload = presentation.to_dict()
        # Splitter extents and scroll offsets settle after Qt layout events and
        # are presentation convenience, not unsaved annotation work.
        for key in ('dividers', 'palette_scrolls', 'series_scroll', 'window_size'):
            payload.pop(key, None)
        return json.dumps(payload, sort_keys=True, separators=(',', ':'))

    def dirty(self, presentation):
        return self.active and (self.viewer.project_stamp() != self._saved_stamp
            or self._presentation_key(presentation) != self._saved_presentation)

    def content_dirty(self):
        """Inspection navigation is not a new annotation checkpoint."""
        stamp = self.viewer.project_stamp()
        return self.active and (bool(self.pending_case_fields) or self.viewer.vascular.dirty or
            stamp[:5] != self._saved_stamp[:5] or stamp[-1] != self._saved_stamp[-1])

    def read_case(self, case_id, cancel=None):
        check_cancel(cancel)
        self.store.verify_current()
        result = self.store.read_case(case_id)
        check_cancel(cancel)
        return result

    def prepare(self, case_id, document, resolver, cancel=None):
        check_cancel(cancel)
        case = self.store.catalogue.case(case_id)
        if source_bindings(document, {b.dataset_id: b.channel_id for b in case.bindings}) != case.bindings:
            raise ValueError('Prepared workspace does not belong to the selected case')
        digest = self.store.digest
        result = self.viewer.prepare_project(document, resolver)
        check_cancel(cancel)
        return PreparedCase(case_id, digest, result)

    def originals(self):
        return tuple(d for d in self.viewer.series_catalog() if not isinstance(d, FusionSeriesDescriptor)
                     and not (isinstance(d, FileSeriesDescriptor) and d.kind == ImageKind.SEGMENTATION))

    def registration_capture(self, presentation, primary_dataset_id):
        """Initialize the fixed template on a staged map, never edit live labels."""
        self.require_inactive()
        if self.store is None:
            raise ValueError('Create or open a Batch Workspace first')
        if primary_dataset_id not in {d.dataset_id for d in self.originals()}:
            raise ValueError('Choose an original image as the template reference')
        capture = replace(self.viewer.capture_project(presentation),
                          project_provenance=ProjectProvenance.first_save(self.viewer.current_user))
        labels = self.store.catalogue.definition.labels
        if not labels:
            return capture, ''
        data = next((d for d in capture.imaging.datasets if d.dataset_id == primary_dataset_id), None)
        if data is None or data.mpr_geometry is None:
            raise ValueError('Load the original reference image before creating template targets')
        g = data.mpr_geometry
        affine = np.eye(4)
        affine[:3, :3] = np.array([g.column_step, g.row_step, g.slice_step]).T
        affine[:3, 3] = g.origin
        staged = SegmentationService(self.viewer.current_user)
        staged.commit(capture.masks, replace_workspace=True)
        map_id = None
        for name in labels:
            map_id, _ = staged.create_segment(primary_dataset_id, data.shape, affine, name, map_id=map_id)
        return replace(capture, masks=staged.maps(), segment_selection=(map_id, 1)), map_id

    def save_capture(self, presentation):
        if not self.active or self.store is None:
            raise ValueError('No active batch case')
        return self.viewer.capture_project(presentation)

    def activate(self, case_id, prepared, stamp, expected_digest, *, cancel=None):
        """GUI-thread commit, after complete source/geometry validation off-thread."""
        check_cancel(cancel)
        if not isinstance(prepared, PreparedCase) or prepared.case_id != case_id:
            raise ValueError('Prepared workspace does not belong to the selected case')
        if self.store is None or self.store.digest != expected_digest or prepared.catalogue_digest != expected_digest:
            raise ValueError('Batch changed while preparing the case; retry')
        if self.viewer.project_stamp() != stamp:
            raise ValueError('Workspace changed while preparing the case; retry')
        path = self.store.case_path(case_id)
        with self.store.activating(case_id):
            self.viewer.commit_project(prepared.workspace, path, stamp, _batch=True, _notify=False)
        self.active_case_id = case_id
        # Establish the clean baseline before project-loaded callbacks inspect
        # save state. Those callbacks run synchronously.
        self.mark_saved(prepared.workspace.presentation)
        # Presentation is outside the persistence transaction. A UI callback
        # failure cannot roll back a successfully adopted case's durable cursor.
        self.viewer.notify_project_loaded(prepared.workspace.presentation, preserve_window=True,
                                         workspace_state=prepared.workspace.workspace_state)

    def end(self):
        """Caller must successfully checkpoint the active case before ending."""
        if not self.active:
            return
        self.active_case_id = None
        self.pending_case_fields.clear()
        self._saved_stamp = self._saved_presentation = None
        # Never let ordinary Ctrl+S overwrite an immutable managed checkpoint.
        self.viewer.projects.path = None

    def neighbour(self, delta):
        if not self.active or self.store is None:
            return None
        cases = tuple(c for c in self.store.catalogue.cases
                      if self.store.permits('read', case_id=c.case_id))
        index = next(i for i, case in enumerate(cases) if case.case_id == self.active_case_id) + delta
        return cases[index].case_id if 0 <= index < len(cases) else None
