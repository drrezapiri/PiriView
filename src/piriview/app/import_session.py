"""Batch review state and suggestions, separate from the live workspace/Nav2."""
from dataclasses import dataclass, replace

from piriview.app.importing import ImportChoice, ImportRole, association_description
from piriview.imaging.file_models import FileSeriesDescriptor, ImageKind
from piriview.imaging.import_batch import ImportBatch
from piriview.imaging.import_matching import ImportMatcher, reference_evidence
from piriview.segmentation.models import SegmentAssociation
from piriview.segmentation.service import import_labels
from piriview.imaging.segmentation_geometry import (apply_geometry_assessment,
    assess_segmentation_geometry)


@dataclass(frozen=True)
class MatchSuggestion:
    target_id: str | None
    message: str
    candidates: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()


def can_reference(descriptor):
    if isinstance(descriptor, FileSeriesDescriptor):
        return descriptor.kind == ImageKind.SCALAR
    return descriptor.modality not in ("SEG", "RTSTRUCT", "FUSION", "RGB")


class ImportSession:
    def __init__(self, imaging, scan=None):
        self.imaging = imaging
        self.batch = ImportBatch(scan)
        self.replace_workspace = not bool(imaging.series())
        self.matcher = ImportMatcher()
        self._choices = {}
        self._manual_targets = set()
        self._messages = {}
        self._suggestions = {}
        self.refresh()

    @property
    def scan(self):
        return self.batch.snapshot()

    def choices(self, reviewed=False):
        return tuple(replace(self._choices[item.key], reviewed=reviewed) for item in self.scan.candidates)

    def choice(self, identity):
        return self._choices[identity]

    def message(self, identity):
        return self._messages.get(identity, "")

    def suggestion(self, identity):
        return self._suggestions.get(identity)

    def image_candidates(self):
        return tuple(item for item in self.scan.candidates
                     if self._choices[item.key].role == ImportRole.IMAGE and can_reference(item.descriptor))

    def existing_references(self):
        return () if self.replace_workspace else tuple(item for item in self.imaging.series() if can_reference(item))

    def extend(self, scan):
        remaps = self.batch.extend(scan)
        for old, new in remaps.items():
            if old in self._choices:
                self._choices[new] = replace(self._choices.pop(old), candidate_id=new)
            if old in self._manual_targets:
                self._manual_targets.remove(old)
                self._manual_targets.add(new)
        for identity, choice in tuple(self._choices.items()):
            self._choices[identity] = replace(choice, target_id=remaps.get(choice.target_id, choice.target_id),
                associations=tuple(replace(a, target_dataset_id=remaps.get(a.target_dataset_id, a.target_dataset_id)) for a in choice.associations))
        self.refresh()

    def remove(self, identities):
        self.batch.remove(identities)
        self.refresh()

    def clear(self):
        self.batch.clear()
        self.refresh()

    def set_mode(self, replace_workspace):
        self.replace_workspace = bool(replace_workspace)
        self.refresh()

    def set_role(self, identity, role):
        self.set_roles((identity,), role)

    def set_ct_modality(self, identity, enabled):
        candidate = next(item for item in self.scan.candidates if item.key == identity)
        if type(enabled) is not bool or not candidate.can_review_ct:
            raise ValueError("CT modality review requires an ordinary scalar NIfTI")
        self._choices[identity] = replace(self._choices[identity], confirm_ct=enabled, reviewed=False)
        self.refresh()

    def set_roles(self, identities, role):
        identities = tuple(identities)
        role = ImportRole(role)
        candidates = {item.key: item for item in self.scan.candidates}
        for identity in identities:
            candidate = candidates[identity]
            if role == ImportRole.SEGMENTATION and (candidate.file_volume is None or not candidate.file_volume.can_segment):
                raise ValueError(f"{candidate.name}: this source cannot be opened as a scalar labelmap")
        for identity in identities:
            previous = self._choices[identity]
            if previous.role == role:
                continue
            if role == ImportRole.IGNORE or previous.role == ImportRole.IGNORE and role == ImportRole.SEGMENTATION:
                self._choices[identity] = replace(previous, role=role, reviewed=False,
                                                   geometry_decision=None)
                continue
            self._manual_targets.discard(identity)
            self._choices[identity] = ImportChoice(identity, role, None if role == ImportRole.SEGMENTATION else "",
                                                   confirm_ct=previous.confirm_ct)
        self.refresh()

    def set_target(self, identity, target_id):
        if self._choices[identity].role != ImportRole.SEGMENTATION:
            raise ValueError("Only segmentations have an image reference")
        eligible = {item.key for item in self.image_candidates()} | {item.dataset_id for item in self.existing_references()}
        if target_id not in (None, "") and target_id not in eligible:
            raise ValueError("Reference is no longer available")
        self._manual_targets.add(identity)
        previous = self._choices[identity]
        self._choices[identity] = replace(previous, target_id=target_id,
            associations=tuple(a for a in previous.associations if a.target_dataset_id != target_id),
            reference_evidence=(), geometry_decision=None)
        self.refresh()

    def geometry_assessment(self, identity):
        """Return the current pure assessment used by advanced import review."""
        candidate = next(item for item in self.scan.candidates if item.key == identity)
        choice = self._choices[identity]
        if choice.role != ImportRole.SEGMENTATION or not choice.target_id:
            return None
        target = next((item for item in self.image_candidates() if item.key == choice.target_id), None)
        if target is not None:
            grid = self.matcher.grid(target)
        else:
            grid = self.imaging.loaded_dataset(choice.target_id)
        if grid is None or getattr(grid, "mpr_geometry", None) is None:
            return None
        return assess_segmentation_geometry(candidate.file_volume, grid, choice.target_id,
            evidence=(*choice.reference_evidence, "reviewed manual reference selection"))

    def set_geometry_decision(self, identity, decision):
        assessment = self.geometry_assessment(identity)
        if assessment is None:
            raise ValueError("Choose a segmentation reference before reviewing geometry")
        allowed = {item.candidate_id for item in assessment.candidates} | {"retain-original"}
        if decision not in allowed:
            raise ValueError("The selected bounded geometry option is unavailable")
        self._choices[identity] = replace(self._choices[identity], geometry_decision=decision,
                                          reviewed=False)
        self.refresh()

    def association_labels(self, identity):
        candidate = next(item for item in self.scan.candidates if item.key == identity)
        # Validation/metadata stay with segmentation; the UI receives labels only.
        labelmap, _ = import_labels(candidate.file_volume, "draft-reference", "Draft")
        return labelmap.labels

    def set_associations(self, identity, reference_labels, associations):
        choice = self._choices[identity]
        if choice.role != ImportRole.SEGMENTATION or choice.target_id is None:
            raise ValueError("Choose the segmentation reference first")
        eligible = {item.key for item in self.image_candidates()} | {item.dataset_id for item in self.existing_references()}
        if any(a.target_dataset_id not in eligible or a.target_dataset_id == choice.target_id for a in associations):
            raise ValueError("An associated image is unavailable or repeats the reference")
        self._choices[identity] = replace(choice, reference_labels=reference_labels,
                                          associations=tuple(associations), reviewed=False)
        self.refresh()

    def _suggest(self, mask, images):
        if not images:
            return MatchSuggestion("", "Independent view; use an already-open image explicitly if needed")
        references = self.matcher.references(mask)
        matches = []
        for target in images:
            evidence = reference_evidence(mask, target, references)
            if not evidence:
                continue
            try:
                token = ("declared source reference" if evidence == "source reference"
                         else "unique filename identifier")
                grid = self.matcher.grid(target)
                assessment = assess_segmentation_geometry(mask.file_volume, grid, target.key,
                                                          evidence=(token,))
                if assessment.provenance.assessment_status in {"unmatched", "incompatible", "ambiguous"}:
                    continue
                description = association_description(
                    apply_geometry_assessment(mask.file_volume, assessment), grid)
            except ValueError:
                continue
            resampling = "nearest-neighbour" in description
            matches.append((target.key, evidence, resampling, token))
        ids = tuple(match[0] for match in matches)
        if len(matches) == 1:
            identity, evidence, resampling, token = matches[0]
            detail = "resampling required" if resampling else "matching grid"
            return MatchSuggestion(identity, f"Suggested: {evidence}, {detail} — review required", ids, (token,))
        if matches:
            return MatchSuggestion(None, f"Needs selection: {len(matches)} plausible references; choose one or an independent view", ids)
        if references.declared:
            return MatchSuggestion(None, "Needs selection: declared source is unavailable or incompatible" +
                                   (f" ({references.error})" if references.error else ""))
        return MatchSuggestion(None, "Needs selection: no unique identifier and geometry match; choose a reference or an independent view")

    def refresh(self):
        candidates = self.scan.candidates
        identities = {item.key for item in candidates}
        self._choices = {key: value for key, value in self._choices.items() if key in identities}
        self._manual_targets.intersection_update(identities)
        self.matcher.retain(identities)
        self._messages, self._suggestions = {}, {}
        for item in candidates:
            if item.native_labelmap:
                self._choices.setdefault(item.key, ImportChoice(item.key, ImportRole.SEGMENTATION, None))
                continue
            previous = self.imaging.series_by_id(item.key)
            self._choices.setdefault(item.key, ImportChoice(item.key, ImportRole.IMAGE,
                confirm_ct=item.can_review_ct and getattr(previous, "ct_modality_reviewed", False)))
        images = self.image_candidates()
        eligible = {item.key for item in images} | {item.dataset_id for item in self.existing_references()}
        for mask in candidates:
            choice = self._choices[mask.key]
            if choice.role != ImportRole.SEGMENTATION:
                if choice.confirm_ct and choice.role == ImportRole.IMAGE:
                    self._messages[mask.key] = "Reviewed CT modality · quantitative units unchanged"
                continue
            if choice.target_id and choice.target_id not in eligible:
                self._choices[mask.key] = choice = replace(choice, target_id=None)
                self._manual_targets.add(mask.key)
            if mask.key in self._manual_targets:
                if choice.target_id and choice.target_id not in eligible:
                    choice = replace(choice, target_id=None)
                    self._choices[mask.key] = choice
                self._messages[mask.key] = ("Needs selection: choose a reference or an independent view" if choice.target_id is None
                    else "Independent view selected" if choice.target_id == "" else "Manual reference — review required")
            else:
                suggestion = self._suggest(mask, images)
                self._suggestions[mask.key] = suggestion
                self._choices[mask.key] = replace(choice, target_id=suggestion.target_id,
                                                  reference_evidence=suggestion.evidence)
                self._messages[mask.key] = suggestion.message
            choice = self._choices[mask.key]
            assessment = self.geometry_assessment(mask.key)
            if assessment is not None and assessment.candidates and assessment.provenance.assessment_status in {
                    "unmatched", "ambiguous", "incompatible"}:
                if choice.geometry_decision:
                    selected = next((item.description for item in assessment.candidates
                                     if item.candidate_id == choice.geometry_decision), "retain original geometry")
                    self._messages[mask.key] += " · Correction manually selected: " + selected
                else:
                    reordered = any(item.permutation != ("X", "Y", "Z") for item in assessment.candidates)
                    self._messages[mask.key] += (" · Segmentation orientation requires review" +
                        ("; axes appear reordered" if reordered else ""))
            if choice.associations:
                missing = any(a.target_dataset_id not in eligible for a in choice.associations)
                self._messages[mask.key] += (" · Needs review: an associated image was removed; edit associations" if missing
                                            else f" · {len(choice.associations)} additional image association(s); alignment checked in preview")
