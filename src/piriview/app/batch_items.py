"""Conservative Add Items proposals over the existing logical import scanner.

This is disposable review state, not another import database or pixel owner.
Successful proposals are removed from subsequent commit attempts.
"""
from dataclasses import dataclass, replace
from pathlib import Path
from hashlib import sha256

import numpy as np

from piriview.app.import_session import ImportSession
from piriview.app.importing import ImportRole, prepare_import
from piriview.core.workspace import WorkspacePresentation
from piriview.imaging.imports import ImportScan, scan_paths
from piriview.imaging.service import ImagingService
from piriview.navigation.service import NavigationService
from piriview.imaging.import_matching import file_stem
from piriview.segmentation.label_metadata import read_label_metadata
from piriview.app.batch import suggested_descriptor_identity


def source_metadata(candidate):
    if candidate.file_volume is None:
        return ()
    source = Path(candidate.descriptor.source_path)
    paths = (source.with_name(file_stem(source) + '.json'),
             source.with_name(file_stem(source) + '_labels.json'))
    result = []
    for path in paths:
        if path.is_file():
            if path.stat().st_size > 1024 * 1024:
                raise ValueError('Source sidecar exceeds the bounded review limit')
            result.append((str(path), sha256(path.read_bytes()).hexdigest()))
    return tuple(result)


def revalidate_sources(scan):
    paths = []
    for candidate in scan.candidates:
        if candidate.file_volume is not None:
            paths.append(candidate.descriptor.source_path)
        else:
            paths.extend(i.path for i in candidate.descriptor.instances)
    fresh = scan_paths(paths)
    current = {c.key: c for c in fresh.candidates}
    if not set(c.key for c in scan.candidates) <= set(current):
        raise ValueError('Sources changed after review; scan and review them again')
    return replace(scan, candidates=tuple(current[c.key] for c in scan.candidates))


@dataclass(frozen=True)
class ItemProposal:
    key: str
    name: str
    sources: tuple[str, ...]
    images: tuple[str, ...]
    status: str
    detail: str
    needs_preview: bool = False


class BatchItemsSession:
    def __init__(self, batch, scan):
        batch.require_inactive()
        batch.store.require('admin')
        self.batch = batch
        self.imports = ImportSession(ImagingService(), scan)
        self.unresolved_roles = set()
        self.manual = set()
        self.previewed = set()
        self.separated = set()
        self.paired_images = {}
        self.fusions = {}
        self.names = {}
        self.errors = {}
        self.committed = {}
        self.metadata = {item.key: source_metadata(item) for item in scan.candidates}
        for item in scan.candidates:
            self._detect_role(item)

    def _detect_role(self, item):
        if item.key in self.committed:
            return
        volume = item.file_volume
        if volume is not None and (volume.label_info or read_label_metadata(item.descriptor.source_path).labels):
            self.imports.set_role(item.key, ImportRole.SEGMENTATION)
        elif volume is not None and volume.can_segment:
            # Integer, low-cardinality data can be either labels or images.
            if volume.pixels.dtype.kind in 'biu' and np.unique(volume.pixels).size <= 32:
                self.unresolved_roles.add(item.key)

    def add_sources(self, scan):
        """Extend the disposable review draft without publishing a Batch case."""
        self.batch.require_inactive()
        self.batch.store.require('admin')
        old = {item.key: item for item in self.imports.scan.candidates}
        new = tuple(item for item in scan.candidates if item.key not in old)
        if not new:
            raise ValueError('No new logical sources were found')
        # Merging a partial DICOM series changes its source identity and could
        # silently reinterpret choices already reviewed in this draft.
        old_series = {(item.descriptor.study_uid, item.descriptor.series_uid)
            for item in old.values() if item.file_volume is None}
        if any((item.descriptor.study_uid, item.descriptor.series_uid) in old_series
               for item in new if item.file_volume is None):
            raise ValueError('DICOM series already in this draft; rescan the complete series together')
        metadata = {item.key: source_metadata(item) for item in new}
        self.imports.extend(scan)
        self.metadata.update(metadata)
        for item in new:
            self._detect_role(item)
        self._invalidate()
        return len(new)

    def pair_images(self, base, overlay):
        if base == overlay:
            raise ValueError('Select two distinct image sources')
        candidates = {item.key: item for item in self.imports.image_candidates()
            if item.key not in self.committed and item.key not in self.unresolved_roles}
        if base not in candidates or overlay not in candidates:
            raise ValueError('Resolve both source roles as images before pairing')
        if candidates[base].descriptor.modality != 'CT':
            raise ValueError('The current fusion editor requires a CT Base')
        if any(identity in (base, overlay) for pair in self.paired_images.items() for identity in pair):
            raise ValueError('An image already belongs to an explicitly paired fusion proposal')
        self.separated.update((base, overlay))
        self.paired_images[base] = overlay
        self._invalidate()

    def _invalidate(self):
        self.previewed.clear()
        self.errors.clear()
        # A mask choice needs a fresh proposal preview, but cannot change an
        # already reviewed alignment between the same two image sources. Drop
        # fusion reviews whenever the image pair itself is changed or split.
        pairs = {item.key: item.images for item in self.proposals() if len(item.images) == 2}
        self.fusions = {key: value for key, value in self.fusions.items()
            if pairs.get(key) == (value[0].base_dataset_id, value[0].overlay_dataset_id)}

    def set_role(self, identity, role):
        if identity in self.committed:
            raise ValueError('This source is already committed')
        self.imports.set_role(identity, role)
        self.unresolved_roles.discard(identity)
        self.manual.add(identity)
        self._invalidate()

    def set_reference(self, identity, target):
        self.imports.set_target(identity, target)
        self.manual.add(identity)
        self._invalidate()

    def set_geometry(self, identity, decision):
        self.imports.set_geometry_decision(identity, decision)
        self.manual.add(identity)
        self._invalidate()

    def separate(self, proposal):
        self.separated.update(proposal.images)
        for base, overlay in tuple(self.paired_images.items()):
            if base in proposal.images or overlay in proposal.images:
                del self.paired_images[base]
        self._invalidate()

    def proposals(self):
        candidates = {c.key: c for c in self.imports.scan.candidates if c.key not in self.committed}
        images = [c for c in self.imports.image_candidates() if c.key in candidates]
        groups = {c.key: [c.key] for c in images}
        group_images = {c.key: (c.key,) for c in images}
        # A shared DICOM study is a fusion suggestion, never a confirmation.
        for base in images:
            if base.key not in groups or base.key in self.separated or base.descriptor.modality != 'CT':
                continue
            study = base.descriptor.study_uid
            peers = [p for p in images if p.key != base.key and p.key not in self.separated
                and study and p.descriptor.study_uid == study and p.key in groups]
            if peers:
                # More than one plausible partner stays unresolved; order must
                # never silently decide which study image becomes the Overlay.
                groups[base.key].extend(p.key for p in peers)
                group_images[base.key] = (base.key, *(p.key for p in peers))
                for peer in peers:
                    groups.pop(peer.key)
        for base, overlay in self.paired_images.items():
            if base in groups and overlay in groups:
                groups[base].append(overlay)
                group_images[base] = (base, overlay)
                groups.pop(overlay)
        errors = {}
        for candidate in candidates.values():
            choice = self.imports.choice(candidate.key)
            if choice.role != ImportRole.SEGMENTATION:
                continue
            target = choice.target_id
            parent = next((key for key, ids in group_images.items() if key in groups and target in ids), None)
            if parent:
                groups[parent].append(candidate.key)
            else:
                groups[candidate.key] = [candidate.key]
                group_images[candidate.key] = ()
                if target is None or target:
                    errors[candidate.key] = 'Choose a reference, create standalone, or remove this source'
        proposals = []
        for key, ids in groups.items():
            issues = [errors[key]] if key in errors else []
            human = bool(self.manual.intersection(ids))
            if self.unresolved_roles.intersection(ids):
                issues.append('Resolve ambiguous source role (Image or Segmentation)')
            for identity in ids:
                candidate = candidates[identity]
                choice = self.imports.choice(identity)
                if candidate.file_volume is not None and candidate.file_volume.assumptions:
                    human = True
                if choice.role == ImportRole.SEGMENTATION and choice.target_id:
                    assessment = self.imports.geometry_assessment(identity)
                    if assessment and choice.geometry_decision:
                        from piriview.imaging.segmentation_geometry import select_geometry_decision
                        assessment = select_geometry_decision(assessment, choice.geometry_decision,
                            review_context='Batch Add Items geometry review')
                    if assessment is None or assessment.provenance.assessment_status in {'unmatched', 'incompatible', 'ambiguous'}:
                        issues.append(f'{candidate.name}: Review geometry or import separately')
                    suggestion = self.imports.suggestion(identity)
                    if not suggestion or not suggestion.evidence or assessment and assessment.corrected:
                        human = True
            image_ids = group_images[key]
            if len(image_ids) > 2:
                issues.append('Multiple fusion candidates: Separate, then explicitly add a fusion image to the intended item')
            elif len(image_ids) == 2 and key not in self.fusions:
                issues.append('Configure fusion or Separate; fusion is never automatically Ready')
            if human and key not in self.previewed:
                issues.append('Preview and confirm this proposal to review the source assumptions and mask references')
            if key in self.errors:
                issues.insert(0, 'Last Add ready attempt failed: ' + self.errors[key])
            detail = '; then '.join(dict.fromkeys(issues))
            name = self.names.get(key, Path(candidates[key].name).name)
            proposals.append(ItemProposal(key, name, tuple(ids), image_ids,
                'Error' if detail else 'Ready', detail or 'Validated identity/reference proposal', human))
        return tuple(proposals)

    def prepare(self, proposal, *, controller=None):
        from piriview.app.controller import ViewerController
        candidates = tuple(c for c in self.imports.scan.candidates if c.key in proposal.sources)
        if any(source_metadata(c) != self.metadata[c.key] for c in candidates):
            raise ValueError('Source label/reference metadata changed after review; scan and review again')
        scan = revalidate_sources(ImportScan(candidates, (), len(candidates)))
        choices = tuple(replace(self.imports.choice(c.key), reviewed=True) for c in candidates)
        if self.unresolved_roles.intersection(proposal.sources):
            raise ValueError('Resolve the source roles before preview')
        if controller is None:
            controller = ViewerController(NavigationService(), user=self.batch.viewer.current_user)
        prepared = prepare_import(controller.imaging, scan, choices, replace_workspace=True)
        return controller, prepared

    def confirm_preview(self, proposal):
        self.previewed.add(proposal.key)
        self.errors.pop(proposal.key, None)

    def confirm_fusion(self, proposal, controller, descriptor):
        if (descriptor.base_dataset_id, descriptor.overlay_dataset_id) != proposal.images:
            raise ValueError('Fusion must use this proposal’s Base and Overlay')
        self.fusions[proposal.key] = (descriptor, controller.imaging.coordinate_transform(
            descriptor.overlay_dataset_id, descriptor.base_dataset_id))
        # Fusion alignment review does not review a manually assigned mask or
        # source coordinate assumptions. Keep their separate preview gate.
        self.errors.pop(proposal.key, None)

    def add_ready(self, *, cancel=None, progress=None, only=None):
        added, failed = [], []
        # Fixed worklist: a failed item never causes earlier successful items to
        # be submitted twice. Cancellation leaves unstarted proposals pending.
        for proposal in self.proposals():
            if cancel is not None and cancel.is_set():
                break
            if proposal.status != 'Ready':
                continue
            if only is not None and proposal.key not in only:
                continue
            controller = None
            try:
                self.batch.require_inactive()
                self.batch.store.verify_current()
                controller, prepared = self.prepare(proposal)
                controller.commit_import(prepared)
                if len(proposal.images) == 2:
                    from piriview.fusion.workspace import FusionWorkspace
                    descriptor, mapping = self.fusions[proposal.key]
                    controller.imaging.set_pair_alignment(*proposal.images, mapping,
                        catalog_revision=controller.imaging.catalog_revision,
                        alignment_revision=controller.imaging.alignment_revision)
                    fusion = FusionWorkspace(controller.imaging)
                    fusion.select_sources(*proposal.images)
                    recipe = fusion.commit(description=descriptor.description, confirmed=True)
                    controller.assign_series_to_cell(recipe.dataset_id, cell_id=0)
                else:
                    identity = proposal.images[0] if proposal.images else controller.segmentation.maps()[0].native_view_id
                    controller.assign_series_to_cell(identity, cell_id=0)
                if proposal.images:
                    controller.batch.attach(self.batch.store)
                    capture, target_map_id = controller.batch.registration_capture(
                        WorkspacePresentation(), proposal.images[0])
                else:
                    capture = controller.capture_project(WorkspacePresentation())
                    target_map_id = ''
                required = self.batch.store.catalogue.definition.required_channels
                if len(required) > len(proposal.images) and proposal.images:
                    raise ValueError('Proposal does not satisfy the project channel definition')
                channels = {identity: (required[index] if index < len(required) else
                    'image' if index == 0 else 'overlay') for index, identity in enumerate(proposal.images)}
                patient_id = (suggested_descriptor_identity(
                    next(c.descriptor for c in self.imports.scan.candidates if c.key == proposal.images[0]))[1]
                    if proposal.images else '')
                case = self.batch.store.write_case(capture, user=self.batch.viewer.current_user,
                    name=proposal.name, patient_id=patient_id, channels=channels,
                    target_map_id=target_map_id, cancel=cancel)
                for identity in proposal.sources:
                    self.committed[identity] = case.case_id
                self.errors.pop(proposal.key, None)
                added.append(case)
            except Exception as error:
                detail = str(error)
                if 'Duplicate' in detail or 'duplicate' in detail or 'already exists' in detail:
                    detail += ' Use Add segmentation(s)… on the existing item instead of duplicating its source.'
                self.errors[proposal.key] = detail
                failed.append((proposal.key, detail))
            finally:
                if controller is not None:
                    controller.clear_workspace()
            if progress:
                progress(len(added), len(failed))
        return tuple(added), tuple(failed)

    def retry_failed(self):
        failed = tuple(self.errors)
        self.errors.clear()
        return failed
