"""Local catalogue transactions and immutable existing-format case checkpoints.

The manifest is the commit point. An interrupted write can leave an unreferenced
checkpoint, never a partial current case. Old checkpoints are retained, not GC'd.
Advisory local locks and optimistic revisions reject competing local writers;
network storage is unsupported. Roles are application policy for trusted local
profiles, not protection against someone who can edit project files directly.
"""
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace
from hashlib import sha256
import json
import os
import shutil
from pathlib import Path
import tempfile
from uuid import uuid4
import zipfile

import numpy as np

from piriview.batch.models import (Assignment, Binding, Case, CaseComment, CaseFieldValue, Catalogue, Checkpoint, ReviewRecord,
    IdentityMigration, PendingInvitation, normalized_invitation_email, with_allocations, with_accepted_invitation,
    MAX_JSON, SCHEMA_VERSION, decode, encode, identity, definition_digest)
from piriview.core.provenance import Attribution, UserIdentity
from piriview.fusion.models import FusionSeriesDescriptor
from piriview.imaging.file_models import FileSeriesDescriptor, ImageKind
from piriview.project.serializer import ProjectSerializer
from piriview.project.service import save_workspace
from piriview.project.sources import hash_file


def same_mask(first, second, *, ignore=()):
    """Compare owner records without ndarray truth-value coercion."""
    return all(field.name in ignore or (
        np.array_equal(getattr(first, field.name), getattr(second, field.name))
        if isinstance(getattr(first, field.name), np.ndarray) else
        getattr(first, field.name) == getattr(second, field.name)) for field in fields(first))


def same_segmentation_source(first, second):
    """Use source identity/bytes, never coincident mask geometry as case identity.

    Embedded legacy masks may outlive their import files. Missing source evidence
    cannot prove that an unrelated mask with the same shape/values is a duplicate.
    """
    if first.segmentation_id == second.segmentation_id:
        return True
    if not first.source_path or not second.source_path:
        return False
    first_path, second_path = Path(first.source_path), Path(second.source_path)
    return (first_path.is_file() and second_path.is_file()
            and hash_file(first_path) == hash_file(second_path))


def require_splittable_evidence(document):
    """A split must not detach a saved ROI from its fusion recipe or drop history."""
    for record in document.measurements:
        analysis = getattr(record, 'analysis', None)
        views = (record.view, *((analysis.view, *(a.view for a in analysis.additions)) if analysis else ()))
        if any(view and view.fusion for view in views):
            raise ValueError('This ROI retains fusion sampling evidence. Break fusion is blocked until the measurement owner supports detached historical fusion evidence; the original item is unchanged.')
    if document.analyses.records:
        raise ValueError('This item has saved Statistics evidence; resolve its source ownership before breaking fusion')


def validate_structure_content(previous, outputs, operation, pair):
    if operation == 'break_fusion':
        require_splittable_evidence(previous)
        if any(output.analyses != previous.analyses for output in outputs):
            raise ValueError('Fusion split must retain the existing Statistics configuration')
    old = {m.segmentation_id: m for m in previous.masks}
    masks = [m for output in outputs for m in output.masks]
    new = {m.segmentation_id: m for m in masks}
    if len(new) != len(masks):
        raise ValueError('Structural action duplicated a segmentation')
    if operation == 'add_segmentations':
        if not set(old) < set(new) or any(not same_mask(m, new[key]) for key, m in old.items()):
            raise ValueError('Add segmentations must retain every existing object unchanged')
    elif operation == 'replace_segmentation':
        if set(old) != set(new) or sum(not same_mask(m, new[key]) for key, m in old.items()) != 1:
            raise ValueError('Replace segmentation must change exactly one stable identity')
    else:
        ignore = ('associations',) if operation in {'add_fusion', 'break_fusion'} else (
            'target_dataset_id', 'association', 'associations')
        if set(old) != set(new) or any(not same_mask(m, new[key], ignore=ignore) for key, m in old.items()):
            raise ValueError('Source changes must preserve native segmentation content and provenance')
    if operation == 'break_fusion':
        for index, output in enumerate(outputs):
            if any(m.target_dataset_id != pair[index] for m in output.masks):
                raise ValueError('Segmentation must follow its primary reference exactly once')
            expected = tuple(r for r in previous.measurements if r.source_id == pair[index])
            if output.measurements != expected:
                raise ValueError('ROI must follow its primary reference without changing evidence')
        if sum(len(o.measurements) for o in outputs) != len(previous.measurements):
            raise ValueError('Resolve ambiguous ROI ownership before breaking fusion')
    elif outputs[0].measurements != previous.measurements:
        raise ValueError('This structural action cannot change existing ROI evidence')


def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise ValueError('Batch operation cancelled; the previous checkpoint is unchanged')


@contextmanager
def mutation_lock(path):
    if path.is_symlink():
        raise ValueError('Batch lock cannot be a symbolic link')
    with path.open('a+b') as handle:
        try:
            if os.name == 'nt':
                import msvcrt
                if handle.seek(0, 2) == 0:
                    handle.write(b'0')
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise ValueError('Another local process is saving this batch. Try again after it finishes.') from error
        try:
            yield
        finally:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_write(path, raw):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix='.batch-', suffix='.tmp', dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def original_records(document):
    return tuple(r for r in document.series if not isinstance(r.descriptor, FusionSeriesDescriptor)
                 and not (isinstance(r.descriptor, FileSeriesDescriptor) and r.descriptor.kind == ImageKind.SEGMENTATION))


def source_bindings(document, channels):
    records = original_records(document)
    if set(channels) != {r.descriptor.dataset_id for r in records}:
        raise ValueError('Every original image needs an explicit channel binding')
    sources = {s.key: s for s in document.sources}
    result = []
    for record in records:
        d = record.descriptor
        if not record.file_keys or record.fingerprint is None:
            raise ValueError('Load each original image before adding this case')
        if isinstance(d, FileSeriesDescriptor) and d.kind != ImageKind.SCALAR:
            raise ValueError('Manual batch cases require scalar images')
        # Content identity is independent of file paths, display and case labels.
        payload = (sorted((sources[k].size, sources[k].sha256) for k in record.file_keys), getattr(d, 'component', ()))
        content = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        result.append(Binding(channels[d.dataset_id], d.dataset_id, content,
                              getattr(d, 'study_uid', ''), getattr(d, 'series_uid', '')))
    return tuple(result)


def item_structure(document, bindings):
    """Pin separate segmentation objects and an explicit two-layer fusion."""
    segmentation_ids = tuple(mask.segmentation_id for mask in document.masks)
    pairs = tuple((r.descriptor.base_dataset_id, r.descriptor.overlay_dataset_id)
                  for r in document.series if isinstance(r.descriptor, FusionSeriesDescriptor))
    if len(bindings) > 2 or len(bindings) == 2 and (len(pairs) != 1 or
            set(pairs[0]) != {b.dataset_id for b in bindings}):
        raise ValueError('Two images require one explicitly configured fusion; use separate Batch items otherwise')
    if not bindings and not segmentation_ids:
        raise ValueError('An item needs an image or a segmentation object')
    return segmentation_ids, (pairs[0] if len(bindings) == 2 else None)


def fusion_structure(document):
    return tuple(sorted((r.descriptor.dataset_id, r.descriptor.base_dataset_id,
                         r.descriptor.overlay_dataset_id) for r in document.series
                        if isinstance(r.descriptor, FusionSeriesDescriptor)))


def scientific_checkpoint_equal(left, right):
    """Compare committed content, excluding inspection and saver timestamps."""
    def contents(path):
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            for key in ('navigation', 'ui_state', 'workspace_state', 'segment_selection',
                        'project_provenance', 'application_version', 'three_d_scene'):
                manifest.pop(key, None)
            masks = []
            for name in sorted(name for name in archive.namelist() if name.startswith('masks/')):
                digest = sha256()
                with archive.open(name) as member:
                    for block in iter(lambda: member.read(1024 * 1024), b''):
                        digest.update(block)
                masks.append((name, digest.hexdigest()))
        return manifest, masks
    return contents(left) == contents(right)


@dataclass(frozen=True)
class BatchLabelOutline:
    value: int
    name: str
    color: tuple
    locked: bool


@dataclass(frozen=True)
class BatchSegmentationOutline:
    segmentation_id: str
    name: str
    labels: tuple
    accepted_prediction: bool = False
    manual_reference: bool = False


@dataclass(frozen=True)
class BatchRoiOutline:
    annotation_id: str
    name: str
    kind: str


@dataclass(frozen=True)
class BatchCaseOutline:
    segmentations: tuple
    rois: tuple


class BatchStore:
    """Owns durable cohort metadata, not the active viewer or its state."""

    def __init__(self, path, catalogue, digest, user=None, legacy_schema=None):
        self.path = Path(path).absolute()
        self.catalogue = catalogue
        self.digest = digest
        self.user = user
        self.legacy_schema = legacy_schema

    def permits(self, action, *, user=None, case_id=None):
        user = user if user is not None else self.user
        if not isinstance(user, UserIdentity):
            return False
        owner = self.catalogue.definition.owner
        if user.device_local:
            # Local sessions can own local projects. Never accept a team or legacy ID.
            return (owner.origin == "local" and owner.user_id == user.user_id
                    and not self.catalogue.members and not self.catalogue.invitations
                    and not self.catalogue.identity_migrations)
        if owner.origin == 'local' and user.user_id == owner.user_id:
            return True
        role = next((m.roles[0] for m in self.catalogue.members if m.user.user_id == user.user_id), None)
        if role is None:
            return False
        if role == 'administrator':
            return True
        if case_id is None:
            return action == 'read'  # project listing; case contents are checked separately
        case = self.catalogue.case(case_id)
        if not any(a.recipient_kind == 'account' and a.recipient_id == user.user_id
                   for a in self.catalogue.assignments_for_case(case_id)):
            return False
        if action in ('read', 'export'):
            return True
        return action in ('edit', 'ready') and case.workflow_state != 'finalized'

    def require(self, action, *, user=None, case_id=None):
        if not self.permits(action, user=user, case_id=case_id):
            raise ValueError('Project permission denied: ' + action + '. Ask the project administrator to check roles and case assignments.')

    def visible_cases(self, *, user=None):
        return tuple(case for case in self.catalogue.cases
                     if self.permits('read', user=user, case_id=case.case_id))

    def require_current_requirements(self, case):
        requirements = (self.catalogue.definition.coverage_requirement, self.catalogue.definition.completion_requirement)
        expected = sha256(json.dumps(requirements).encode()).hexdigest()
        finalized = next((r for r in reversed(case.reviews) if r.action in ('ready', 'finalized', 'legacy_approved')
                          and r.checkpoint_file_id == case.current.file_id), None)
        # Historic schema-1/2 review evidence is retained, not retroactively rewritten.
        if finalized is not None and finalized.requirements_sha256 not in (None, expected):
            raise ValueError('Project requirements changed. Save a new checkpoint and finalize against the current requirements.')

    @classmethod
    def create(cls, path, definition, *, user=None):
        if not isinstance(user, UserIdentity) or definition.owner.user_id != user.user_id or definition.owner.origin != 'local':
            raise ValueError('Project creation requires its authenticated owner')
        path = Path(path).expanduser().absolute()
        path.parent.mkdir(parents=True, exist_ok=True)
        store = cls(path, Catalogue(definition), None, user)
        with mutation_lock(store.lock_path):
            if path.exists() or path.is_symlink():
                raise ValueError('Choose a new batch file; existing projects are never overwritten')
            store._publish(store.catalogue)
        return store

    @classmethod
    def open(cls, path, *, user=None):
        path = Path(path).expanduser().absolute()
        raw = cls._read(path)
        version = json.loads(raw)['schema_version']
        store = cls(path, decode(raw), sha256(raw).hexdigest(), user,
                    version if version < SCHEMA_VERSION else None)
        if user is not None:
            store.require('read')
        return store

    @staticmethod
    def _read(path):
        if path.is_symlink() or path.stat().st_size > MAX_JSON:
            raise ValueError('Invalid or oversized batch catalogue')
        return path.read_bytes()

    @property
    def lock_path(self):
        return self.path.with_name(self.path.name + '.lock')

    @property
    def data_root(self):
        return self.path.parent / (self.path.name + '.cases') / self.catalogue.definition.project_id

    def checkpoint_path(self, case_id, file_id):
        identity(case_id)
        identity(file_id)
        path = self.data_root / case_id / (file_id + '.piriview')
        # Reject symlink/junction escapes at every managed component. The chosen
        # parent itself may be a normal user-selected mounted directory.
        base = self.path.parent.resolve()
        for part in (self.data_root.parent, self.data_root, path.parent, path):
            if part.is_symlink() or not part.resolve().is_relative_to(base):
                raise ValueError('Batch checkpoint path escapes the selected project folder')
        return path

    def verify_current(self):
        raw = self._read(self.path)
        if sha256(raw).hexdigest() != self.digest:
            raise ValueError('Batch changed in another process. Reopen it before saving; no work was overwritten.')

    def catalogue_bytes(self):
        """Exact verified catalogue evidence for offline project transfer."""
        raw = self._read(self.path)
        if sha256(raw).hexdigest() != self.digest:
            raise ValueError('Batch changed before export; reopen it before retrying')
        return raw

    def _publish(self, catalogue):
        raw = encode(catalogue)
        if self.legacy_schema is not None:
            # Preserve the exact old catalogue before its first explicit write.
            backup = self.path.with_name(self.path.name + f'.schema{self.legacy_schema}.bak')
            original = self._read(self.path)
            if backup.exists() or backup.is_symlink():
                if backup.is_symlink() or backup.read_bytes() != original:
                    raise ValueError('Legacy backup conflicts with the original catalogue')
            else:
                try:
                    with backup.open('xb') as handle:
                        handle.write(original); handle.flush(); os.fsync(handle.fileno())
                except Exception:
                    backup.unlink(missing_ok=True)
                    raise
        atomic_write(self.path, raw)
        self.catalogue = catalogue
        self.digest = sha256(raw).hexdigest()
        self.legacy_schema = None

    def case_path(self, case_id):
        case = self.catalogue.case(case_id)
        return self.checkpoint_path(case_id, case.current.file_id)

    def resolve_checkpoint_sources(self, document, checkpoint_path, *, cancel=None):
        from piriview.batch.sources import resolve_checkpoint_sources
        return resolve_checkpoint_sources(self, document, checkpoint_path, cancel=cancel)

    def read_case(self, case_id):
        return self.read_checkpoint(case_id, self.catalogue.case(case_id).current.file_id)

    def case_outline(self, case_id):
        """Read bounded manager metadata without loading image or mask arrays."""
        self.verify_current()
        self.require('read', case_id=case_id)
        case = self.catalogue.case(case_id)
        path = self.case_path(case_id)
        if hash_file(path) != case.current.sha256:
            raise ValueError('Case checkpoint is missing or changed. Its previous revisions are retained.')
        try:
            with zipfile.ZipFile(path) as archive:
                info = archive.getinfo('manifest.json')
                if info.file_size > MAX_JSON:
                    raise ValueError('Invalid or oversized case manifest')
                payload = json.loads(archive.read(info))
        except (KeyError, json.JSONDecodeError, zipfile.BadZipFile) as error:
            raise ValueError('Invalid case checkpoint manifest') from error
        if not isinstance(payload, dict):
            raise ValueError('Invalid case checkpoint outline')
        masks, measurements = payload.get('masks'), payload.get('measurements')
        if not isinstance(masks, list) or len(masks) > 10000 or not isinstance(measurements, list) or len(measurements) > 10000:
            raise ValueError('Invalid case checkpoint outline')
        segmentations = []
        for mask in masks:
            if not isinstance(mask, dict) or not isinstance(mask.get('segmentation_id'), str) or not isinstance(mask.get('labels'), list):
                raise ValueError('Invalid segmentation outline')
            labels = []
            for label in mask['labels']:
                color = label.get('color') if isinstance(label, dict) else None
                if (not isinstance(label, dict) or type(label.get('value')) is not int
                        or not isinstance(label.get('name'), str) or type(label.get('locked')) is not bool
                        or not isinstance(color, (list, tuple)) or len(color) != 3
                        or any(type(channel) is not int or not 0 <= channel <= 255 for channel in color)):
                    raise ValueError('Invalid label outline')
                labels.append(BatchLabelOutline(label['value'], label['name'], tuple(color), label['locked']))
            accepted=mask.get('prediction_provenance') is not None
            if accepted:
                from piriview.core.prediction_provenance import PredictionProvenance
                PredictionProvenance.from_dict(mask['prediction_provenance'])
            manual=bool(mask['labels']) and all(label.get('origin')=='manual' for label in mask['labels'])
            segmentations.append(BatchSegmentationOutline(mask['segmentation_id'],
                mask.get('name') if isinstance(mask.get('name'), str) and mask.get('name') else 'Segmentation', tuple(labels),accepted,manual))
        roi_kinds = {'circle', 'ellipse', 'polygon', 'freehand', 'magnetic', 'smart'}
        rois = []
        for measurement in measurements:
            if not isinstance(measurement, dict):
                raise ValueError('Invalid measurement outline')
            kind = measurement.get('kind')
            if kind not in roi_kinds:
                continue
            annotation_id, name = measurement.get('annotation_id'), measurement.get('name')
            if not isinstance(annotation_id, str) or not isinstance(name, str):
                raise ValueError('Invalid ROI outline')
            rois.append(BatchRoiOutline(annotation_id, name or kind.title(), kind))
        return BatchCaseOutline(tuple(segmentations), tuple(rois))

    def read_checkpoint(self, case_id, file_id):
        """Read one explicitly pinned historical checkpoint, with original bindings."""
        self.verify_current()
        self.require('read', case_id=case_id)
        case = self.catalogue.case(case_id)
        checkpoint = next((cp for cp in case.checkpoints if cp.file_id == file_id), None)
        if checkpoint is None:
            raise ValueError('Pinned checkpoint is not part of this case')
        path = self.checkpoint_path(case_id, file_id)
        if hash_file(path) != checkpoint.sha256:
            raise ValueError('Case checkpoint is missing or changed. Its previous revisions are retained.')
        document = ProjectSerializer.load(path)
        if source_bindings(document, {b.dataset_id: b.channel_id for b in checkpoint.bindings}) != checkpoint.bindings:
            raise ValueError('Checkpoint belongs to different case sources')
        resolver = self.resolve_checkpoint_sources(document, path)
        resolver.resolve()
        return document, resolver

    def restore_checkpoint(self, case_id, file_id, *, user):
        """Restore historical scientific content as a new, attributable revision."""
        with mutation_lock(self.lock_path):
            self.verify_current(); self.require('edit', user=user, case_id=case_id)
            case = self.catalogue.case(case_id)
            if file_id == case.current.file_id:
                return case
            historical, resolver = self.read_checkpoint(case_id, file_id)
            if resolver.resolve():
                raise ValueError('Historical original images are missing or changed')
            current, _ = self.read_case(case_id)
            bindings = next(cp.bindings for cp in case.checkpoints if cp.file_id == file_id)
            if bindings != case.bindings:
                self.require('admin', user=user, case_id=case_id)
            if case.structure_compatibility and bindings != case.bindings:
                raise ValueError('Legacy source structure is preserved; normalization is deferred')
            if case.structure_compatibility and fusion_structure(historical) != fusion_structure(current):
                raise ValueError('Legacy multi-image item needs structure review before changing fusion')
            segmentation_ids, fusion_pair = ((tuple(mask.segmentation_id for mask in historical.masks),
                                               case.fusion_pair) if case.structure_compatibility else
                                              item_structure(historical, bindings))
            new_id = uuid4().hex
            path = self.checkpoint_path(case_id, new_id)
            ProjectSerializer.save(replace(historical,
                project_provenance=historical.project_provenance.saved_by(user)), path)
            historic_cp = next(cp for cp in case.checkpoints if cp.file_id == file_id)
            cp = Checkpoint(new_id, hash_file(path), Attribution.capture(user),
                            'Restored historical revision ' + file_id, case.current.coverage, bindings,
                            historic_cp.fields)
            updated = replace(case, checkpoints=case.checkpoints + (cp,),
                              segmentation_ids=segmentation_ids, fusion_pair=fusion_pair,
                              workflow_state='saved', bindings=bindings,
                              target_map_id=case.target_map_id if case.target_map_id in segmentation_ids else '')
            self.verify_current()
            self._publish(replace(self.catalogue, cases=tuple(updated if c.case_id == case_id else c
                for c in self.catalogue.cases), revision=self.catalogue.revision + 1))
            return updated

    def append_predictions(self, case_id, expected_file_id, expected_sha256, file_id, maps, *, cancel=None):
        """Commit reviewed new predictions once, under the existing case owner lock.

        file_id is durably reserved by the inference journal before this call.
        A crash after catalogue publication is reconciled by that exact identity.
        An uncommitted private file may be rewritten; no catalogued bytes may be.
        """
        from piriview.project.service import prepare_workspace
        from piriview.batch.geometry import audit_project_document, require_geometry_ready
        identity(file_id)
        with mutation_lock(self.lock_path):
            self.verify_current(); self.require('edit', case_id=case_id); check_cancel(cancel)
            case = self.catalogue.case(case_id)
            if any(cp.file_id == file_id for item in self.catalogue.cases for cp in item.checkpoints):
                raise ValueError('Prediction checkpoint already committed; reconcile the run before retrying')
            if (case.current.file_id, case.current.sha256) != (expected_file_id, expected_sha256):
                raise ValueError('Case changed since inference; existing annotations were not overwritten')
            document, resolver = self.read_case(case_id)
            if resolver.resolve(): raise ValueError('Original case images changed')
            prepared = prepare_workspace(document, resolver)
            prepared.segmentation.accept_prediction_maps(tuple(maps), expected_revision=prepared.segmentation.revision)
            if any(m.prediction_provenance.accepted_by.user_id != self.user.user_id for m in maps):
                raise ValueError('Prediction acceptance belongs to another user')
            output = replace(document, masks=prepared.segmentation.maps(),
                             project_provenance=document.project_provenance.saved_by(self.user))
            path = self.checkpoint_path(case_id, file_id)
            ProjectSerializer.save(output, path)
            check_cancel(cancel)
            restored = ProjectSerializer.load(path)
            if source_bindings(restored, {b.dataset_id: b.channel_id for b in case.bindings}) != case.bindings:
                raise ValueError('Prediction checkpoint changed original source bindings')
            checked = prepare_workspace(restored, self.resolve_checkpoint_sources(restored, path))
            digest = hash_file(path)
            require_geometry_ready(audit_project_document(case_id, file_id, digest, restored, checked,
                required_image_ids={b.dataset_id for b in case.bindings}), 'accepting batch predictions')
            checkpoint = Checkpoint(file_id, digest, Attribution.capture(self.user),
                                    'Reviewed AI predictions; existing annotations retained', case.current.coverage,
                                    fields=case.current.fields)
            updated = replace(case, checkpoints=case.checkpoints + (checkpoint,),
                              segmentation_ids=tuple(m.segmentation_id for m in output.masks), workflow_state='saved')
            check_cancel(cancel)
            self.verify_current()
            self._publish(replace(self.catalogue,
                cases=tuple(updated if c.case_id == case_id else c for c in self.catalogue.cases),
                revision=self.catalogue.revision + 1))
            return updated

    def write_case(self, capture, *, user, name=None, patient_id='', channels=None, case_id=None,
                   target_map_id='', notes='', coverage='', cancel=None, field_values=None):
        """Run off the GUI thread with an owner-issued immutable capture."""
        with mutation_lock(self.lock_path):
            self.verify_current()
            check_cancel(cancel)
            old = self.catalogue.case(case_id) if case_id is not None else None
            self.require('edit' if old else 'admin', user=user, case_id=case_id)
            fields = (self._validated_fields(field_values, old.current.fields, user)
                      if old and field_values is not None else old.current.fields if old else ())
            if old and field_values and not set(field_values) <= set(old.case_field_ids) and not self.permits('admin', user=user):
                raise ValueError('Only an Administrator can add a field to a case')
            applicable = (tuple(dict.fromkeys((*old.case_field_ids, *(field_values or ()))))
                          if old else ())
            if capture.project_provenance.last_saved_by.user_id != user.user_id:
                raise ValueError('The case capture belongs to a different authenticated user')
            case_id = old.case_id if old else uuid4().hex
            file_id = uuid4().hex
            path = self.checkpoint_path(case_id, file_id)
            if path.exists():
                raise ValueError('Checkpoint identity collision')
            save_workspace(capture, path)
            check_cancel(cancel)
            document = ProjectSerializer.load(path)
            selected = {b.dataset_id: b.channel_id for b in old.bindings} if old else channels
            bindings = source_bindings(document, selected or {})
            if old and bindings != old.bindings:
                raise ValueError('Original case sources changed; this save cannot replace the existing case')
            if old and old.structure_compatibility:
                historical, _ = self.read_case(case_id)
                if fusion_structure(document) != fusion_structure(historical):
                    raise ValueError('Legacy multi-image item needs structure review; fusion changes require a future explicit normalization workflow')
                segmentation_ids, fusion_pair = (tuple(m.segmentation_id for m in document.masks), None)
            else:
                segmentation_ids, fusion_pair = item_structure(document, bindings)
            if not old and not bindings:
                for existing in self.catalogue.cases:
                    if existing.bindings:
                        continue
                    original, _ = self.read_case(existing.case_id)
                    if any(same_segmentation_source(new, saved)
                           for new in document.masks for saved in original.masks):
                        raise ValueError('Exact segmentation source already exists; use Add segmentation(s) or Replace segmentation on that item')
            if old and scientific_checkpoint_equal(self.case_path(case_id), path) and (
                    notes, coverage, fields) == (old.current.notes, old.current.coverage, old.current.fields):
                path.unlink()
                if applicable != old.case_field_ids or self.legacy_schema is not None:
                    updated = replace(old, case_field_ids=applicable, segmentation_ids=segmentation_ids)
                    check_cancel(cancel)
                    self._publish(replace(self.catalogue, cases=tuple(updated if c.case_id == case_id else c
                        for c in self.catalogue.cases), revision=self.catalogue.revision + 1))
                    return updated
                return old
            cp = Checkpoint(file_id, hash_file(path), Attribution.capture(user), notes, coverage,
                            fields=fields)
            case = (replace(old, checkpoints=old.checkpoints + (cp,), workflow_state='saved',
                            segmentation_ids=segmentation_ids, fusion_pair=fusion_pair,
                            case_field_ids=applicable) if old else
                    Case(case_id, name, patient_id, bindings, (cp,), definition_digest(self.catalogue.definition),
                         target_map_id, segmentation_ids=segmentation_ids, fusion_pair=fusion_pair))
            cases = tuple(case if c.case_id == case_id else c for c in self.catalogue.cases) if old else self.catalogue.cases + (case,)
            updated = replace(self.catalogue, cases=cases, revision=self.catalogue.revision + 1,
                              resume_case_id=case_id if old else self.catalogue.resume_case_id)
            check_cancel(cancel)
            self._publish(updated)
            return case


    def write_structure(self, case_id, captures, channels, *, user, expected_checkpoint,
                        operation, cancel=None):
        """Publish one item edit (or a two-item split) at one manifest commit point."""
        if operation not in ('add_segmentations', 'replace_segmentation', 'add_image',
                              'add_fusion', 'break_fusion'):
            raise ValueError('Unknown structural action')
        captures, channels = tuple(captures), tuple(channels)
        count = 2 if operation == 'break_fusion' else 1
        if len(captures) != count or len(channels) != count:
            raise ValueError('Unexpected structural revision count')
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin', user=user, case_id=case_id)
            old = self.catalogue.case(case_id)
            if (old.current.file_id, old.current.sha256) != expected_checkpoint:
                raise ValueError('Case changed while reviewing; reopen the item action')
            source_edit = operation in ('add_image', 'add_fusion', 'break_fusion')
            if source_edit and old.structure_compatibility:
                raise ValueError('Legacy source structure is preserved; normalization is deferred')
            if operation == 'add_image' and old.bindings:
                raise ValueError('Add image requires a segmentation-only item')
            if operation == 'add_fusion' and len(old.bindings) != 1:
                raise ValueError('Add fusion image requires one original image')
            if operation == 'break_fusion' and old.fusion_pair is None:
                raise ValueError('Break fusion requires an explicitly configured pair')
            previous, _ = self.read_case(old.case_id)
            validate_structure_content(previous, captures, operation, old.fusion_pair)
            updates = []
            for index, (capture, mapping) in enumerate(zip(captures, channels)):
                check_cancel(cancel)
                if capture.project_provenance.last_saved_by.user_id != user.user_id:
                    raise ValueError('The structural capture belongs to another user')
                identity_ = old.case_id if index == 0 else uuid4().hex
                file_id = uuid4().hex
                path = self.checkpoint_path(identity_, file_id)
                if path.exists():
                    raise ValueError('Checkpoint identity collision')
                save_workspace(capture, path)
                document = ProjectSerializer.load(path)
                bindings = source_bindings(document, mapping)
                if not source_edit and bindings != old.bindings:
                    raise ValueError('Annotation actions cannot change original source bindings')
                if old.structure_compatibility:
                    previous, _ = self.read_case(old.case_id)
                    if fusion_structure(previous) != fusion_structure(document):
                        raise ValueError('Legacy source structure is preserved; normalization is deferred')
                    segmentation_ids, pair = tuple(m.segmentation_id for m in document.masks), old.fusion_pair
                else:
                    segmentation_ids, pair = item_structure(document, bindings)
                if operation == 'add_image':
                    if len(bindings) != 1:
                        raise ValueError('Add image must attach exactly one image')
                    target = bindings[0].dataset_id
                    if any(m.target_dataset_id != target or not any(a.target_dataset_id == target
                            for a in m.image_associations) for m in document.masks):
                        raise ValueError('Every segmentation must attach to the reviewed new image')
                if operation == 'add_fusion' and (pair is None or pair[0] != old.bindings[0].dataset_id
                        or not set(old.bindings) <= set(bindings)):
                    raise ValueError('Fusion must retain the original image as Base')
                if operation == 'break_fusion':
                    if len(bindings) != 1 or bindings[0].dataset_id != old.fusion_pair[index]:
                        raise ValueError('Fusion split must preserve Base and Overlay identities')
                    original = next(b for b in old.bindings if b.dataset_id == bindings[0].dataset_id)
                    if bindings[0].content_id != original.content_id:
                        raise ValueError('Fusion split changed original source content')
                cp = Checkpoint(file_id, hash_file(path), Attribution.capture(user),
                                old.current.notes, old.current.coverage, bindings,
                                old.current.fields if index == 0 else ())
                target = old.target_map_id if old.target_map_id in segmentation_ids else ''
                if index == 0:
                    updated = replace(old, bindings=bindings, checkpoints=old.checkpoints + (cp,),
                                      segmentation_ids=segmentation_ids, fusion_pair=pair,
                                      workflow_state='saved', target_map_id=target)
                else:
                    updated = Case(identity_, old.name + ' — Overlay', old.patient_id, bindings,
                                   (cp,), old.definition_digest, target,
                                   segmentation_ids=segmentation_ids, fusion_pair=pair)
                updates.append(updated)
            cases = tuple(updates[0] if c.case_id == case_id else c
                          for c in self.catalogue.cases) + tuple(updates[1:])
            assignments = tuple(replace(a, case_ids=(*a.case_ids, *(u.case_id for u in updates[1:])),
                                         revision=a.revision + 1)
                if case_id in a.case_ids and len(updates) > 1 else a
                for a in self.catalogue.assignments)
            catalogue = with_allocations(self.catalogue, assignments, cases=cases)
            check_cancel(cancel)
            self.verify_current()
            self._publish(catalogue)
            return tuple(updates)

    def write_repaired_case(self, document, masks, *, user, case_id,
                            expected_file_id, expected_sha256, cancel=None):
        """Append a GEOM-repaired checkpoint; never replace historical bytes."""
        with mutation_lock(self.lock_path):
            self.verify_current()
            check_cancel(cancel)
            old = self.catalogue.case(case_id)
            self.require('edit', user=user, case_id=case_id)
            if ((old.current.file_id, old.current.sha256) !=
                    (expected_file_id, expected_sha256)):
                raise ValueError('Case checkpoint changed before geometry repair; audit again')
            if not isinstance(user, UserIdentity):
                raise ValueError('Geometry repair requires an authenticated user')
            repaired = replace(document, masks=tuple(masks),
                project_provenance=document.project_provenance.saved_by(user))
            file_id = uuid4().hex
            path = self.checkpoint_path(case_id, file_id)
            if path.exists():
                raise ValueError('Checkpoint identity collision')
            ProjectSerializer.save(repaired, path)
            check_cancel(cancel)
            restored = ProjectSerializer.load(path)
            if source_bindings(restored, {b.dataset_id: b.channel_id for b in old.bindings}) != old.bindings:
                raise ValueError('Geometry repair changed original case source bindings')
            resolver = self.resolve_checkpoint_sources(restored, path)
            if resolver.resolve():
                raise ValueError('An original image changed during geometry repair')
            for mask in restored.masks:
                provenance = mask.geometry_provenance
                if provenance is not None and provenance.assessment_status == 'automatically_corrected':
                    from piriview.batch.geometry import validate_repair_provenance
                    validate_repair_provenance(provenance)
            checkpoint_sha = hash_file(path)
            from piriview.batch.geometry import (audit_project_document,
                require_geometry_ready)
            from piriview.project.service import prepare_workspace
            prepared = prepare_workspace(restored, resolver)
            audited = audit_project_document(case_id, file_id, checkpoint_sha,
                restored, prepared,
                required_image_ids={binding.dataset_id for binding in old.bindings})
            require_geometry_ready(audited, 'publishing the repaired checkpoint')
            cp = Checkpoint(file_id, checkpoint_sha, Attribution.capture(user),
                'Automatic geometry repair', old.current.coverage, fields=old.current.fields)
            updated_case = replace(old, checkpoints=old.checkpoints + (cp,),
                                   workflow_state='saved',
                                   segmentation_ids=tuple(mask.segmentation_id for mask in restored.masks))
            cases = tuple(updated_case if item.case_id == case_id else item
                          for item in self.catalogue.cases)
            check_cancel(cancel)
            self._publish(replace(self.catalogue, cases=cases,
                revision=self.catalogue.revision + 1, resume_case_id=case_id))
            return updated_case

    def set_resume(self, case_id):
        # A selection is session navigation, not consent to migrate the file.
        if self.legacy_schema is not None:
            self.require('read', case_id=case_id)
            return
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('read')
            if self.catalogue.resume_case_id != case_id:
                self._publish(replace(self.catalogue, resume_case_id=case_id, revision=self.catalogue.revision + 1))

    @contextmanager
    def activating(self, case_id):
        """Reserve the durable cursor before live adoption, roll back on veto."""
        if self.legacy_schema is not None:
            self.verify_current(); self.require('read', case_id=case_id)
            yield
            return
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('read', case_id=case_id)
            previous = self.catalogue
            self._publish(replace(previous, resume_case_id=case_id, revision=previous.revision + 1))
            try:
                yield
            except Exception as error:
                try:
                    self._publish(previous)
                except Exception as rollback:
                    raise ValueError('Case adoption failed and its resume cursor could not be restored. '
                                     'The live case and saved checkpoints are retained; reopen the catalogue and '
                                     'explicitly select the intended case. ' + str(rollback)) from error
                raise

    def reorder(self, case_id, delta):
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            cases = list(self.catalogue.cases)
            index = next(i for i, c in enumerate(cases) if c.case_id == case_id)
            target = index + delta
            if delta not in (-1, 1) or not 0 <= target < len(cases):
                return
            cases[index], cases[target] = cases[target], cases[index]
            self._publish(replace(self.catalogue, cases=tuple(cases), revision=self.catalogue.revision + 1))

    def set_order(self, case_ids):
        """Atomically publish one explicit complete review order."""
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            case_ids = tuple(case_ids)
            current = {case.case_id: case for case in self.catalogue.cases}
            if len(case_ids) != len(current) or set(case_ids) != set(current):
                raise ValueError('Saved review order must contain every case exactly once')
            ordered = tuple(current[case_id] for case_id in case_ids)
            if ordered == self.catalogue.cases:
                return
            self._publish(replace(self.catalogue, cases=ordered,
                                  revision=self.catalogue.revision + 1))

    def update_definition(self, definition, *, new_field_case_ids=None):
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            previous = self.catalogue.definition
            if definition.project_id != previous.project_id or definition.owner != previous.owner:
                raise ValueError('Project identity and owner are immutable')
            if self.catalogue.cases and definition_digest(definition) != definition_digest(self.catalogue.definition):
                raise ValueError('Labels and required channels are fixed after the first case is registered')
            previous_fields = {f.field_id: f for f in previous.case_fields}
            proposed_fields = {f.field_id: f for f in definition.case_fields}
            for field_id, old_field in previous_fields.items():
                used = {v.value for case in self.catalogue.cases for cp in case.checkpoints
                        for v in cp.fields if v.field_id == field_id}
                if not used:
                    continue
                new_field = proposed_fields.get(field_id)
                if new_field is None or old_field.kind != new_field.kind or old_field.unit != new_field.unit:
                    raise ValueError('Used case field type, unit and identity cannot change')
                if old_field.kind == 'category' and not used <= set(new_field.categories):
                    raise ValueError('Used category values cannot be renamed or deleted')
            added = tuple(field.field_id for field in definition.case_fields
                          if field.field_id not in previous_fields)
            chosen = ({case.case_id for case in self.catalogue.cases} if new_field_case_ids is None else
                      set(new_field_case_ids))
            if new_field_case_ids is not None and (not isinstance(new_field_case_ids, (tuple, list, set))
                    or len(chosen) != len(new_field_case_ids)
                    or not chosen <= {case.case_id for case in self.catalogue.cases}):
                raise ValueError('Select existing distinct cases for the new field')
            cases = tuple(replace(case, case_field_ids=tuple(field_id for field_id in
                (*case.case_field_ids, *(field_id for field_id in added if case.case_id in chosen))
                if field_id in proposed_fields)) for case in self.catalogue.cases)
            self._publish(replace(self.catalogue, definition=replace(definition, revision=previous.revision + 1),
                                  cases=cases, revision=self.catalogue.revision + 1))

    def update_members(self, members, *, invitations=None, upgrade_legacy=False):
        if self.user is not None and self.user.device_local:
            raise ValueError("Team changes require a signed-in account.")
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            if self.legacy_schema is not None and not upgrade_legacy:
                raise ValueError('Upgrade legacy project and apply team permissions explicitly; an original-catalogue backup is required')
            members = tuple(members)
            invitations = (self.catalogue.invitations if invitations is None else tuple(invitations))
            accepted = tuple(item for item in self.catalogue.invitations if item.accepted_by is not None)
            if tuple(item for item in invitations if item.accepted_by is not None) != accepted:
                raise ValueError('Accepted invitation history cannot be changed')
            eligible = {self.catalogue.definition.owner.user_id}
            eligible.update(m.user.user_id for m in members)
            pending_ids = {item.invitation_id for item in invitations if item.accepted_by is None}
            assignments = tuple(replace(item, case_ids=(), revision=item.revision + 1)
                if item.case_ids and item.recipient_id not in (
                    eligible if item.recipient_kind == 'account' else pending_ids) else item
                for item in self.catalogue.assignments)
            self._publish(with_allocations(self.catalogue, assignments,
                                           members=members, invitations=invitations))

    def claim_invitation(self, user, verify):
        """Turn one confirmed email invitation into a UUID member atomically."""
        from uuid import UUID
        from piriview.core.provenance import require_same_service
        if not isinstance(user, UserIdentity) or not callable(verify):
            raise ValueError('Sign in online before accepting a project invitation')
        try:
            if str(UUID(user.user_id)) != user.user_id:
                raise ValueError('Invalid global identity')
        except (TypeError, ValueError) as error:
            raise ValueError('Invalid global identity') from error
        with mutation_lock(self.lock_path):
            self.verify_current()
            require_same_service(user, self.catalogue.definition.owner.user_id)
            proven = verify()
            if (not isinstance(proven, tuple) or len(proven) != 2 or proven[0] != user
                    or not isinstance(proven[1], str)):
                raise ValueError('The signed-in account could not be verified for this invitation')
            email = normalized_invitation_email(proven[1].strip())
            pending = [item for item in self.catalogue.invitations
                       if item.email == email and item.accepted_by is None]
            if len(pending) != 1:
                raise ValueError('No pending invitation matches this verified email')
            if (self.catalogue.definition.owner.user_id == user.user_id or
                    any(member.user.user_id == user.user_id for member in self.catalogue.members)):
                raise ValueError('This account already has a project role; ask the Administrator to resolve it')
            invitation = pending[0]
            catalogue = with_accepted_invitation(self.catalogue, invitation.invitation_id, user)
            accepted = next(i for i in catalogue.invitations if i.invitation_id == invitation.invitation_id)
            self._publish(catalogue)
            self.user = user
            return accepted

    def migrate_legacy_identity(self, source_id, target, verify):
        """Bind a proven local ID and replace all mutable references in one write.

        `verify` belongs to authentication and returns the exact local identity
        after checking its password. It runs under the catalogue mutation lock.
        """
        from uuid import UUID
        if not isinstance(source_id, str) or not source_id.startswith('local:') or not callable(verify):
            raise ValueError('Select a legacy project identity to verify')
        if not isinstance(target, UserIdentity):
            raise ValueError('Sign in to a PiriView account before migration')
        try:
            if str(UUID(target.user_id)) != target.user_id:
                raise ValueError('Invalid online identity')
        except (TypeError, ValueError) as error:
            raise ValueError('Invalid online identity') from error
        with mutation_lock(self.lock_path):
            self.verify_current()
            catalogue = self.catalogue
            owner = catalogue.definition.owner
            former = next((member for member in catalogue.members
                           if member.user.user_id == source_id), None)
            if owner.user_id != source_id and former is None:
                raise ValueError('This legacy identity is no longer a current project member')
            if (target.user_id == owner.user_id or
                    any(member.user.user_id == target.user_id for member in catalogue.members)):
                raise ValueError('The online account already has a project role; resolve the conflict first')
            proven = verify(source_id)
            if not isinstance(proven, UserIdentity) or proven.user_id != source_id:
                raise ValueError('The old local profile password could not be verified')
            assignments = tuple(case.case_id for case in catalogue.cases
                if any(a.recipient_kind == 'account' and a.recipient_id == source_id
                       and case.case_id in a.case_ids for a in catalogue.assignments))
            evidence = IdentityMigration(proven, target, Attribution.capture(target),
                owner if owner.user_id == source_id else None,
                former.roles[0] if former is not None else None, assignments)
            migrated = with_allocations(catalogue,
                tuple(replace(item, recipient_id=target.user_id, revision=item.revision + 1)
                      if item.recipient_kind == 'account' and item.recipient_id == source_id else item
                      for item in catalogue.assignments),
                definition=(replace(catalogue.definition, owner=Attribution.capture(target))
                            if owner.user_id == source_id else catalogue.definition),
                members=tuple(replace(member, user=target) if member.user.user_id == source_id
                              else member for member in catalogue.members),
                identity_migrations=(*catalogue.identity_migrations, evidence))
            self._publish(migrated)
            self.user = target
            return evidence

    def assign_cases(self, case_ids, *, reviewer_id=None, pending_invitation_id=None,
                     upgrade_legacy=False):
        """Compatibility entry point: replace assignees on selected cases."""
        if reviewer_id is not None and pending_invitation_id is not None:
            raise ValueError('A case cannot have both an account and a pending assignee')
        recipients = ((('pending', pending_invitation_id) if pending_invitation_id is not None
                       else ('account', reviewer_id)),) if (reviewer_id or pending_invitation_id) else ()
        return self.allocate_cases(case_ids, recipients, mode='replace', upgrade_legacy=upgrade_legacy)

    def allocate_cases(self, case_ids, recipients, *, mode='add', upgrade_legacy=False):
        """One manifest commit for an entire case/recipient update."""
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            if self.legacy_schema is not None and not upgrade_legacy:
                raise ValueError('Upgrade legacy project and apply assignment explicitly; an original-catalogue backup is required')
            selected = set(case_ids)
            if not selected or not selected <= {c.case_id for c in self.catalogue.cases}:
                raise ValueError('Select existing cases for assignment')
            recipients = tuple(recipients)
            if mode not in ('add', 'remove', 'replace') or len(set(recipients)) != len(recipients):
                raise ValueError('Invalid or duplicate assignment recipients')
            eligible = {('account', self.catalogue.definition.owner.user_id)}
            eligible.update(('account', m.user.user_id) for m in self.catalogue.members
                if (not m.user.user_id.startswith('local:')
                    or self.catalogue.definition.owner.user_id.startswith('local:')))
            eligible.update(('pending', i.invitation_id) for i in self.catalogue.invitations
                            if i.accepted_by is None and i.role == 'reviewer')
            if mode == 'remove':
                eligible.update((a.recipient_kind, a.recipient_id)
                                for a in self.catalogue.assignments)
            if any(not isinstance(item, tuple) or len(item) != 2 or item not in eligible
                   for item in recipients):
                if any(item[0] == 'pending' and item[1] not in
                       {i.invitation_id for i in self.catalogue.invitations if i.accepted_by is None}
                       for item in recipients if isinstance(item, tuple) and len(item) == 2):
                    raise ValueError('Pending assignment requires an active invitation')
                raise ValueError('Recipient must be a project member or pending Reviewer')
            by_key = {(item.recipient_kind, item.recipient_id): item
                      for item in self.catalogue.assignments}
            for key, item in tuple(by_key.items()):
                if mode == 'replace' or (mode == 'remove' and key in recipients):
                    new_ids = tuple(cid for cid in item.case_ids if cid not in selected)
                    if new_ids != item.case_ids:
                        by_key[key] = replace(item, case_ids=new_ids, revision=item.revision + 1)
            if mode in ('add', 'replace'):
                for key in recipients:
                    item = by_key.get(key)
                    if item is None:
                        by_key[key] = Assignment(uuid4().hex, key[0], key[1],
                            tuple(c.case_id for c in self.catalogue.cases if c.case_id in selected),
                            Attribution.capture(self.user))
                    else:
                        new_ids = (*item.case_ids, *(c.case_id for c in self.catalogue.cases
                            if c.case_id in selected and c.case_id not in item.case_ids))
                        if new_ids != item.case_ids:
                            by_key[key] = replace(item, case_ids=new_ids, revision=item.revision + 1)
            assignments = tuple(by_key.values())
            if assignments != self.catalogue.assignments:
                self._publish(with_allocations(self.catalogue, assignments))

    def add_pending_recipient(self, name, email, *, upgrade_legacy=False):
        """Create a Reviewer-only local placeholder; no account lookup or email."""
        name = name.strip() if isinstance(name, str) else name
        if not name:
            raise ValueError('Enter a pending recipient name')
        from piriview.batch.models import text
        text(name, 'pending recipient name', 128)
        email = normalized_invitation_email(email.strip() if isinstance(email, str) else email)
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            if self.legacy_schema is not None and not upgrade_legacy:
                raise ValueError('Upgrade legacy project before adding a recipient; an original-catalogue backup is required')
            if any(i.email == email and i.accepted_by is None for i in self.catalogue.invitations):
                raise ValueError('This email already has a pending recipient')
            invitation = PendingInvitation(uuid4().hex, email, 'reviewer',
                Attribution.capture(self.user), name=name)
            self._publish(replace(self.catalogue,
                invitations=(*self.catalogue.invitations, invitation),
                revision=self.catalogue.revision + 1))
            return invitation

    def fill_missing_patient_groups(self, values):
        """Atomically apply reviewed suggestions; existing IDs remain untouched."""
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            values = dict(values)
            if not values or not set(values) <= {case.case_id for case in self.catalogue.cases}:
                raise ValueError('Choose known cases with missing patient/group IDs')
            updated = []
            for case in self.catalogue.cases:
                if case.case_id in values:
                    if case.patient_id.strip():
                        raise ValueError('Patient/group ID changed during review; review the suggestions again')
                    patient_id = values[case.case_id]
                    if not isinstance(patient_id, str) or not patient_id.strip():
                        raise ValueError('Enter a patient/group ID for each selected case')
                    case = replace(case, patient_id=patient_id.strip())
                updated.append(case)
            self._publish(replace(self.catalogue, cases=tuple(updated), revision=self.catalogue.revision + 1))

    def update_case(self, case_id, *, name, patient_id):
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            old = self.catalogue.case(case_id)
            updated = replace(old, name=name, patient_id=patient_id)
            cases = tuple(updated if case.case_id == case_id else case for case in self.catalogue.cases)
            self._publish(replace(self.catalogue, cases=cases, revision=self.catalogue.revision + 1))
            return updated

    def _validated_fields(self, changes, current, user):
        """Apply typed updates; None explicitly removes a value (Unset)."""
        schema = {field.field_id: field for field in self.catalogue.definition.case_fields}
        if not isinstance(changes, dict) or not changes:
            raise ValueError('Select at least one case field to update')
        values = {item.field_id: item for item in current}
        for field_id, value in changes.items():
            field = schema.get(field_id)
            if field is None:
                raise ValueError('Unknown case field')
            if value is None:
                values.pop(field_id, None)
                continue
            if (field.kind == 'category' and (not isinstance(value, str) or value not in field.categories)
                    or field.kind == 'scalar' and (type(value) not in (int, float) or
                        abs(value) > 1e308 or not np.isfinite(value))
                    or field.kind == 'text' and not isinstance(value, str)):
                raise ValueError('Case field value does not match project schema')
            if field_id not in values or values[field_id].value != value:
                values[field_id] = CaseFieldValue(field_id, value, Attribution.capture(user))
        return tuple(sorted(values.values(), key=lambda item: item.field_id))

    def set_case_fields(self, case_id, changes, *, user, expected_checkpoint):
        """Inactive manager edits append a checkpoint with the same verified image bytes."""
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin', user=user, case_id=case_id)
            old = self.catalogue.case(case_id)
            if old.current.file_id != expected_checkpoint:
                raise ValueError('Case changed while editing its fields; reopen it')
            fields = self._validated_fields(changes, old.current.fields, user)
            applicable = tuple(dict.fromkeys((*old.case_field_ids, *changes)))
            if fields == old.current.fields:
                if applicable == old.case_field_ids:
                    return old
                updated = replace(old, case_field_ids=applicable)
                self._publish(replace(self.catalogue, cases=tuple(updated if c.case_id == case_id else c
                    for c in self.catalogue.cases), revision=self.catalogue.revision + 1))
                return updated
            source = self.case_path(case_id)
            if hash_file(source) != old.current.sha256:
                raise ValueError('Case checkpoint is missing or changed')
            new_id = uuid4().hex
            target = self.checkpoint_path(case_id, new_id)
            shutil.copyfile(source, target)
            if hash_file(target) != old.current.sha256:
                target.unlink(missing_ok=True)
                raise ValueError('Case checkpoint changed while copying')
            cp = Checkpoint(new_id, old.current.sha256, Attribution.capture(user),
                            old.current.notes, old.current.coverage, old.bindings, fields)
            updated = replace(old, checkpoints=old.checkpoints + (cp,), workflow_state='saved',
                              case_field_ids=applicable)
            self.verify_current()
            self._publish(replace(self.catalogue, cases=tuple(updated if c.case_id == case_id else c
                for c in self.catalogue.cases), revision=self.catalogue.revision + 1))
            return updated

    def add_comment(self, case_id, body, *, user):
        with mutation_lock(self.lock_path):
            self.verify_current()
            case = self.catalogue.case(case_id)
            if not (self.permits('admin', user=user) or
                    case.workflow_state != 'finalized' and self.permits('edit', user=user, case_id=case_id)):
                raise ValueError('Project permission denied: comment')
            comment = CaseComment(uuid4().hex, body, Attribution.capture(user))
            updated = replace(case, comments=case.comments + (comment,))
            self._publish(replace(self.catalogue, cases=tuple(updated if c.case_id == case_id else c
                for c in self.catalogue.cases), revision=self.catalogue.revision + 1))
            return comment

    def edit_label(self, case_id, segmentation_id, operation, *, user, expected_checkpoint,
                   value=None, name='', color=None, reference_dataset_id=None):
        """Edit a saved label through its existing mask owner and append an immutable revision.

        Duplicate names on Add are explicit per-case skips; callers can continue
        with other cases without rolling back successful independent edits.
        """
        if operation not in ('add', 'rename', 'delete', 'color', 'lock'):
            raise ValueError('Unknown label operation')
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin', user=user, case_id=case_id)
            case = self.catalogue.case(case_id)
            if case.current.file_id != expected_checkpoint:
                raise ValueError('Case changed while editing labels; reopen it')
            document, resolver = self.read_case(case_id)
            mask = next((m for m in document.masks if m.segmentation_id == segmentation_id), None)
            if mask is None and not (operation == 'add' and segmentation_id is None):
                raise ValueError('Segmentation object no longer exists')
            from piriview.segmentation.service import SegmentationService
            service = SegmentationService(user)
            service.commit(document.masks, replace_workspace=True)
            if operation == 'add':
                if not case.bindings:
                    raise ValueError('Add an image to this case before adding a label')
                name = name.strip()
                if not name:
                    raise ValueError('Enter a label name')
                if mask is not None and any(label.name.casefold() == name.casefold() for label in mask.labels):
                    return None  # Duplicate name: skip this case without writing.
                if mask is None:
                    if reference_dataset_id is None and len(case.bindings) == 1:
                        reference_dataset_id = case.bindings[0].dataset_id
                    if reference_dataset_id not in {binding.dataset_id for binding in case.bindings}:
                        raise ValueError('Choose exactly one saved case image as the new segmentation reference')
                    from piriview.project.service import prepare_workspace
                    prepared = prepare_workspace(document, resolver)
                    image = (prepared.imaging.loaded_dataset(reference_dataset_id)
                             or prepared.imaging.load_series(reference_dataset_id))
                    geometry = image.mpr_geometry
                    if geometry is None:
                        raise ValueError('This image needs a regular physical grid for a new segmentation')
                    affine = np.eye(4)
                    affine[:3, :3] = np.array([geometry.column_step,
                        geometry.row_step, geometry.slice_step]).T
                    affine[:3, 3] = geometry.origin
                    segmentation_id, new_value = service.create_segment(
                        reference_dataset_id, image.shape, affine, name)
                else:
                    _, new_value = service.create_segment(mask.target_dataset_id, mask.values.shape,
                                                           mask.affine, name, map_id=segmentation_id)
                if color is not None:
                    service.update_label((segmentation_id, new_value), color=color)
            else:
                selected = (segmentation_id, value)
                _, label = service.label(selected)
                if operation == 'rename':
                    if any(other.value != value and other.name.casefold() == name.strip().casefold()
                           for other in mask.labels):
                        raise ValueError('Another label already has this name')
                    service.update_label(selected, name=name)
                elif operation == 'delete':
                    service.delete_segment(selected)
                elif operation == 'color':
                    service.update_label(selected, color=color)
                elif operation == 'lock':
                    service.update_label(selected, locked=not label.locked)
            revised = service.maps()
            if len(document.masks) == len(revised) and all(
                    same_mask(a, b) for a, b in zip(document.masks, revised)):
                return case
            updated_doc = replace(document, masks=revised,
                project_provenance=document.project_provenance.saved_by(user))
            file_id = uuid4().hex
            path = self.checkpoint_path(case_id, file_id)
            ProjectSerializer.save(updated_doc, path)
            restored = ProjectSerializer.load(path)
            if source_bindings(restored, {b.dataset_id: b.channel_id for b in case.bindings}) != case.bindings:
                raise ValueError('Label edit changed original image bindings')
            cp = Checkpoint(file_id, hash_file(path), Attribution.capture(user),
                case.current.notes, case.current.coverage, case.bindings, case.current.fields)
            updated = replace(case, checkpoints=case.checkpoints + (cp,), workflow_state='saved',
                              segmentation_ids=tuple(m.segmentation_id for m in restored.masks))
            self.verify_current()
            self._publish(replace(self.catalogue, cases=tuple(updated if c.case_id == case_id else c
                for c in self.catalogue.cases), revision=self.catalogue.revision + 1))
            return updated

    def remove_case(self, case_id):
        return self.remove_cases((case_id,))[0]

    def remove_cases(self, case_ids):
        """Remove catalogue membership; immutable checkpoints remain recoverable on disk."""
        case_ids = tuple(dict.fromkeys(case_ids))
        if not case_ids:
            raise ValueError('Select at least one case')
        with mutation_lock(self.lock_path):
            self.verify_current()
            self.require('admin')
            existing = {case.case_id: case for case in self.catalogue.cases}
            if any(case_id not in existing for case_id in case_ids):
                raise ValueError('Unknown case')
            removed = tuple(existing[case_id] for case_id in case_ids)
            selected = set(case_ids)
            cases = tuple(case for case in self.catalogue.cases if case.case_id not in selected)
            resume = None if self.catalogue.resume_case_id in selected else self.catalogue.resume_case_id
            assignments = tuple(replace(item,
                case_ids=tuple(cid for cid in item.case_ids if cid not in selected),
                revision=item.revision + 1) if set(item.case_ids) & selected else item
                for item in self.catalogue.assignments)
            self._publish(with_allocations(self.catalogue, assignments, cases=cases,
                                           resume_case_id=resume))
            return removed

    def review_case(self, case_id, action, user, note='', *, requirements_confirmed=False):
        return self.review_cases((case_id,), action, user, note, requirements_confirmed=requirements_confirmed)[0]

    def review_cases(self, case_ids, action, user, note='', *, requirements_confirmed=False):
        """Apply one local review action to all selected cases atomically."""
        case_ids = tuple(dict.fromkeys(case_ids))
        if not case_ids:
            raise ValueError('Select at least one case')
        with mutation_lock(self.lock_path):
            self.verify_current()
            allowed = {'ready': ('saved', 'ready'),
                       'finalized': ('saved', 'ready', 'finalized'),
                       'return_saved': ('ready', 'finalized')}
            if action not in allowed:
                raise ValueError('Unknown review action')
            definition = self.catalogue.definition
            requirements = (definition.coverage_requirement, definition.completion_requirement)
            if type(requirements_confirmed) is not bool:
                raise ValueError('Invalid requirements confirmation')
            if not isinstance(note, str) or len(note) > 10000:
                raise ValueError('Invalid review note')
            existing = {case.case_id: case for case in self.catalogue.cases}
            if any(case_id not in existing for case_id in case_ids):
                raise ValueError('Unknown case')
            invalid = []
            for case_id in case_ids:
                old = existing[case_id]
                self.require(action, user=user, case_id=case_id)
                if old.workflow_state not in allowed[action]:
                    invalid.append(f'{old.name} ({old.status})')
            if invalid:
                raise ValueError(f'Cannot mark as {action.replace("_", " ")}: ' + ', '.join(invalid))
            target_state = 'saved' if action == 'return_saved' else action
            changes = tuple(case_id for case_id in case_ids
                            if existing[case_id].workflow_state != target_state)
            if not changes:
                raise ValueError(f'Cannot mark as {action.replace("_", " ")}: '
                                 f'every selected case is already {action.replace("_", " ")}')
            if action == 'finalized':
                for case_id in changes:
                    if existing[case_id].workflow_state == 'ready':
                        self.require_current_requirements(existing[case_id])
            needs_confirmation = (action == 'ready' or
                action == 'finalized' and any(
                    existing[case_id].workflow_state == 'saved' for case_id in changes))
            if needs_confirmation and any(requirements) and not requirements_confirmed:
                raise ValueError('Confirm the project coverage and completion requirements before review')
            updates = {}
            for case_id in changes:
                old = existing[case_id]
                record = ReviewRecord(uuid4().hex, action, Attribution.capture(user), old.current.file_id, note,
                                      requirements_confirmed, sha256(json.dumps(requirements).encode()).hexdigest())
                updates[case_id] = replace(old, workflow_state=target_state, reviews=old.reviews + (record,))
            cases = tuple(updates.get(case.case_id, case) for case in self.catalogue.cases)
            self._publish(replace(self.catalogue, cases=cases, revision=self.catalogue.revision + 1))
            return tuple(updates.get(case_id, existing[case_id]) for case_id in case_ids)
