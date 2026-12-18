"""Pure reviewed-import assessment for segmentation/reference geometry.

The loader remains the coordinate-convention owner. This module only compares
its internal LPS voxel grids and can re-index an immutable FileVolume before it
enters the existing LabelMap pipeline. It never writes or interpolates a source.
"""
from dataclasses import dataclass, field, replace
from itertools import combinations, permutations

import numpy as np


AXES = ("X", "Y", "Z")
STRONG_REFERENCE_EVIDENCE = frozenset({
    "declared source reference",
    "unique filename identifier",
})


def _matrix_tuple(value):
    if value is None:
        return None
    matrix = np.asarray(value, dtype=float)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("Invalid spatial evidence affine")
    return tuple(tuple(float(item) for item in row) for row in matrix)


def _shape_tuple(value):
    result = tuple(value)
    if len(result) != 3 or any(type(size) is not int or size < 1 for size in result):
        raise ValueError("Invalid geometry shape")
    return result


@dataclass(frozen=True)
class SourceGeometryEvidence:
    """Structured format evidence retained after loader normalization."""
    qform_code: int | None = None
    sform_code: int | None = None
    qform_affine: tuple[tuple[float, ...], ...] | None = None
    sform_affine: tuple[tuple[float, ...], ...] | None = None
    selected_form: str = ""
    forms_agree: bool | None = None
    loader_flips: tuple[str, ...] = ()

    def __post_init__(self):
        if (self.qform_code is not None and type(self.qform_code) is not int
                or self.sform_code is not None and type(self.sform_code) is not int
                or self.selected_form not in {"", "qform", "sform", "fallback"}
                or self.forms_agree is not None and type(self.forms_agree) is not bool):
            raise ValueError("Invalid source geometry evidence")
        object.__setattr__(self, "qform_affine", _matrix_tuple(self.qform_affine))
        object.__setattr__(self, "sform_affine", _matrix_tuple(self.sform_affine))
        if any(axis not in AXES for axis in self.loader_flips):
            raise ValueError("Invalid loader normalization axis")


@dataclass(frozen=True)
class GeometryCandidateEvidence:
    """Serializable explanation of one bounded re-indexing candidate."""
    candidate_id: str
    description: str
    permutation: tuple[str, str, str] = AXES
    flips: tuple[str, ...] = ()
    reference_geometry_adopted: bool = False
    exact_grid_reconciliation: bool = False
    rank: int = 0
    evidence: tuple[str, ...] = ()

    def __post_init__(self):
        if (not isinstance(self.candidate_id, str) or not self.candidate_id
                or not isinstance(self.description, str) or not self.description
                or tuple(sorted(self.permutation)) != AXES
                or len(set(self.flips)) != len(self.flips)
                or any(axis not in AXES for axis in self.flips)
                or type(self.reference_geometry_adopted) is not bool
                or type(self.exact_grid_reconciliation) is not bool
                or type(self.rank) is not int or not 0 <= self.rank <= 100
                or any(not isinstance(item, str) or not item for item in self.evidence)):
            raise ValueError("Invalid geometry repair candidate")

    def to_dict(self):
        return {
            "candidate_id": self.candidate_id,
            "description": self.description,
            "permutation": list(self.permutation),
            "flips": list(self.flips),
            "reference_geometry_adopted": self.reference_geometry_adopted,
            "exact_grid_reconciliation": self.exact_grid_reconciliation,
            "rank": self.rank,
            "evidence": list(self.evidence),
        }

    @classmethod
    def from_dict(cls, payload):
        expected = {"candidate_id", "description", "permutation", "flips",
                    "reference_geometry_adopted", "exact_grid_reconciliation", "rank", "evidence"}
        if not isinstance(payload, dict) or set(payload) != expected:
            raise ValueError("Invalid geometry repair candidate")
        return cls(**{**payload, "permutation": tuple(payload["permutation"]),
                      "flips": tuple(payload["flips"]), "evidence": tuple(payload["evidence"])})


@dataclass(frozen=True)
class GeometryRepairProvenance:
    assessment_status: str
    original_shape: tuple[int, int, int]
    original_affine: tuple[tuple[float, ...], ...]
    effective_affine: tuple[tuple[float, ...], ...]
    applied_flips: tuple[str, ...] = ()
    reference_geometry_adopted: bool = False
    resampling_occurred: bool = False
    reference_dataset_id: str | None = None
    confidence: str = "none"
    evidence: tuple[str, ...] = ()
    automatic: bool = False
    original_source_unchanged: bool = True
    source_geometry: SourceGeometryEvidence | None = None
    effective_shape: tuple[int, int, int] | None = None
    applied_permutation: tuple[str, str, str] = AXES
    candidates_considered: tuple[GeometryCandidateEvidence, ...] = ()
    selected_transform: str | None = None
    decision: str = "none"
    review_context: str | None = None

    def __post_init__(self):
        allowed = {"exact_match", "valid_different_grid", "automatically_corrected",
                   "manually_corrected", "retained_original", "independent",
                   "ambiguous", "unmatched", "incompatible"}
        if self.assessment_status not in allowed:
            raise ValueError("Invalid geometry repair provenance")
        object.__setattr__(self, "original_shape", _shape_tuple(self.original_shape))
        effective_shape = self.original_shape if self.effective_shape is None else _shape_tuple(self.effective_shape)
        object.__setattr__(self, "effective_shape", effective_shape)
        object.__setattr__(self, "original_affine", _matrix_tuple(self.original_affine))
        object.__setattr__(self, "effective_affine", _matrix_tuple(self.effective_affine))
        if (len(set(self.applied_flips)) != len(self.applied_flips)
                or any(axis not in AXES for axis in self.applied_flips)
                or tuple(sorted(self.applied_permutation)) != AXES):
            raise ValueError("Invalid geometry repair transform")
        if self.resampling_occurred:
            raise ValueError("Bounded geometry repair cannot claim resampling")
        if self.confidence not in {"none", "review", "high"}:
            raise ValueError("Invalid geometry repair confidence")
        if self.decision not in {"none", "automatic", "manual"}:
            raise ValueError("Invalid geometry repair decision")
        if (self.reference_dataset_id is not None and (not isinstance(self.reference_dataset_id, str)
                                                       or not self.reference_dataset_id)
                or self.selected_transform is not None and (not isinstance(self.selected_transform, str)
                                                             or not self.selected_transform)
                or self.review_context is not None and not isinstance(self.review_context, str)
                or type(self.reference_geometry_adopted) is not bool
                or type(self.resampling_occurred) is not bool
                or type(self.automatic) is not bool
                or type(self.original_source_unchanged) is not bool
                or any(not isinstance(item, str) or not item for item in self.evidence)
                or any(not isinstance(item, GeometryCandidateEvidence) for item in self.candidates_considered)):
            raise ValueError("Invalid geometry repair evidence")
        if self.automatic != (self.decision == "automatic"):
            raise ValueError("Geometry decision and automatic flag disagree")
        if not self.original_source_unchanged:
            raise ValueError("Imported geometry repair must leave the source unchanged")
        if self.source_geometry is not None and not isinstance(self.source_geometry, SourceGeometryEvidence):
            raise ValueError("Invalid source geometry evidence")

    def to_dict(self):
        return {
            "assessment_status": self.assessment_status,
            "original_shape": list(self.original_shape),
            "original_affine": [list(row) for row in self.original_affine],
            "effective_affine": [list(row) for row in self.effective_affine],
            "applied_flips": list(self.applied_flips),
            "reference_geometry_adopted": self.reference_geometry_adopted,
            "resampling_occurred": self.resampling_occurred,
            "reference_dataset_id": self.reference_dataset_id,
            "confidence": self.confidence,
            "evidence": list(self.evidence),
            "automatic": self.automatic,
            "original_source_unchanged": self.original_source_unchanged,
            "source_geometry": None if self.source_geometry is None else {
                "qform_code": self.source_geometry.qform_code,
                "sform_code": self.source_geometry.sform_code,
                "qform_affine": self.source_geometry.qform_affine,
                "sform_affine": self.source_geometry.sform_affine,
                "selected_form": self.source_geometry.selected_form,
                "forms_agree": self.source_geometry.forms_agree,
                "loader_flips": list(self.source_geometry.loader_flips),
            },
            "effective_shape": list(self.effective_shape),
            "applied_permutation": list(self.applied_permutation),
            "candidates_considered": [item.to_dict() for item in self.candidates_considered],
            "selected_transform": self.selected_transform,
            "decision": self.decision,
            "review_context": self.review_context,
        }

    @classmethod
    def from_dict(cls, payload):
        expected = {"assessment_status", "original_shape", "original_affine", "effective_affine",
                    "applied_flips", "reference_geometry_adopted", "resampling_occurred",
                    "reference_dataset_id", "confidence", "evidence", "automatic",
                    "original_source_unchanged", "source_geometry", "effective_shape",
                    "applied_permutation", "candidates_considered", "selected_transform",
                    "decision", "review_context"}
        if not isinstance(payload, dict) or set(payload) != expected:
            raise ValueError("Invalid geometry repair provenance")
        source = payload["source_geometry"]
        if source is not None:
            source_expected = {"qform_code", "sform_code", "qform_affine", "sform_affine",
                               "selected_form", "forms_agree", "loader_flips"}
            if not isinstance(source, dict) or set(source) != source_expected:
                raise ValueError("Invalid source geometry evidence")
            source = SourceGeometryEvidence(**{**source, "loader_flips": tuple(source["loader_flips"])})
        candidates = payload["candidates_considered"]
        if not isinstance(candidates, list):
            raise ValueError("Invalid geometry repair candidates")
        return cls(**{**payload, "original_shape": tuple(payload["original_shape"]),
                      "effective_shape": tuple(payload["effective_shape"]),
                      "applied_flips": tuple(payload["applied_flips"]),
                      "applied_permutation": tuple(payload["applied_permutation"]),
                      "candidates_considered": tuple(GeometryCandidateEvidence.from_dict(item)
                                                     for item in candidates),
                      "evidence": tuple(payload["evidence"]), "source_geometry": source})


@dataclass(frozen=True)
class _CandidateResult:
    evidence: GeometryCandidateEvidence
    pixels: np.ndarray = field(repr=False, compare=False)
    affine: np.ndarray = field(repr=False, compare=False)


@dataclass(frozen=True)
class GeometryAssessment:
    provenance: GeometryRepairProvenance
    pixels: np.ndarray
    affine: np.ndarray
    notice: str = ""
    candidate_results: tuple[_CandidateResult, ...] = field(default=(), repr=False, compare=False)

    @property
    def corrected(self):
        return self.provenance.assessment_status in {"automatically_corrected", "manually_corrected"}

    @property
    def candidates(self):
        return tuple(item.evidence for item in self.candidate_results)


def reference_affine(reference):
    geometry = reference.mpr_geometry
    if geometry is None:
        raise ValueError("The selected image needs valid physical volume geometry")
    matrix = np.eye(4)
    matrix[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    matrix[:3, 3] = geometry.origin
    return matrix


def _description(permutation, flips, adopted):
    changed = permutation != tuple(range(3))
    if changed:
        swaps = [(a, b) for a in range(3) for b in range(a + 1, 3)
                 if permutation[a] == b and permutation[b] == a and
                 all(permutation[i] == i for i in range(3) if i not in (a, b))]
        if swaps:
            text = f"swap {AXES[swaps[0][0]]}/{AXES[swaps[0][1]]}"
        else:
            text = "reorder axes " + ", ".join(f"{AXES[i]}←{AXES[old]}" for i, old in enumerate(permutation))
    else:
        text = ("+".join(flips) + "-axis reversal") if flips else "retain axis order"
    if flips and changed:
        text += " and reverse " + "+".join(flips)
    if adopted:
        text += " + reference-image geometry"
    return text[0].upper() + text[1:]


def _candidate_id(permutation, flips, adopted):
    order = "".join(AXES[index] for index in permutation)
    return f"axes:{order}|flips:{''.join(flips) or '-'}|reference:{'yes' if adopted else 'no'}"


def _reindex(volume, permutation, flips):
    """Return array/affine after a new-axis -> old-axis voxel re-indexing."""
    old_shape_xyz = np.asarray(volume.shape[::-1], dtype=int)
    transform = np.zeros((4, 4), dtype=float)
    transform[3, 3] = 1
    for new_axis, old_axis in enumerate(permutation):
        sign = -1 if AXES[new_axis] in flips else 1
        transform[old_axis, new_axis] = sign
        if sign < 0:
            transform[old_axis, 3] = old_shape_xyz[old_axis] - 1
    transpose = tuple(2 - permutation[new_axis] for new_axis in (2, 1, 0))
    pixels = np.transpose(volume.pixels, transpose)
    if flips:
        pixels = np.flip(pixels, axis=tuple(2 - AXES.index(axis) for axis in flips))
    return pixels, np.asarray(volume.affine, dtype=float) @ transform


def _spacing_directions(affine):
    steps = np.asarray(affine, dtype=float)[:3, :3]
    spacing = np.linalg.norm(steps, axis=0)
    return spacing, steps / spacing


def _bounds(shape, affine):
    corners = np.array([[x, y, z] for x in (-.5, shape[2] - .5)
                        for y in (-.5, shape[1] - .5) for z in (-.5, shape[0] - .5)])
    world = corners @ np.asarray(affine)[:3, :3].T + np.asarray(affine)[:3, 3]
    return world.min(axis=0), world.max(axis=0)


def _overlaps(first_shape, first_affine, second_shape, second_affine):
    low_a, high_a = _bounds(first_shape, first_affine)
    low_b, high_b = _bounds(second_shape, second_affine)
    return bool(np.all(high_a >= low_b - 1e-4) and np.all(high_b >= low_a - 1e-4))


def _full_extent_reversal_axis(shape, affine, target_shape, target_affine):
    """Identify one shifted full-grid reversal signature in internal LPS space.

    Some exporters reverse the stored voxels but retain the reference axis
    direction, moving the origin by exactly the voxel-centre extent instead.
    This is deliberately narrower than general origin repair: every grid
    dimension, spacing and direction must already match and exactly one
    non-singleton axis may explain the complete origin delta.
    """
    if shape != target_shape:
        return None
    spacing, directions = _spacing_directions(affine)
    target_spacing, target_directions = _spacing_directions(target_affine)
    if (not np.allclose(spacing, target_spacing, rtol=1e-5, atol=1e-4)
            or not np.allclose(directions, target_directions, rtol=0, atol=1e-4)):
        return None
    delta = np.asarray(affine, dtype=float)[:3, 3] - np.asarray(target_affine, dtype=float)[:3, 3]
    matches = []
    for axis, size in enumerate(shape[::-1]):
        if size <= 1:
            continue
        extent = np.asarray(target_affine, dtype=float)[:3, axis] * (size - 1)
        if (np.allclose(delta, extent, rtol=1e-5, atol=1e-4)
                or np.allclose(delta, -extent, rtol=1e-5, atol=1e-4)):
            matches.append(axis)
    return matches[0] if len(matches) == 1 else None


def _notice(candidate, automatic=True):
    suffix = "automatically corrected" if automatic else "correction manually approved"
    return f"Segmentation geometry {suffix} — {candidate.description}."


def assess_segmentation_geometry(volume, reference, reference_dataset_id, *, evidence=()):
    """Assess and, only with unique high-confidence support, repair a mask grid."""
    original_affine = np.asarray(volume.affine, dtype=float)
    target_affine = reference_affine(reference)
    shape = tuple(int(size) for size in volume.shape)
    target_shape = tuple(int(size) for size in reference.shape)
    evidence = tuple(dict.fromkeys(str(item) for item in evidence if str(item)))
    source = getattr(volume, "geometry_evidence", None)
    candidate_results = ()

    def provenance(status, pixels=volume.pixels, affine=original_affine, *, candidate=None,
                   confidence="none", decision="none", extra=(), review_context=None):
        considered = tuple(item.evidence for item in candidate_results)
        return GeometryRepairProvenance(
            status, shape, _matrix_tuple(original_affine), _matrix_tuple(affine),
            () if candidate is None else candidate.evidence.flips,
            False if candidate is None else candidate.evidence.reference_geometry_adopted,
            False, reference_dataset_id, confidence, tuple((*evidence, *extra)),
            decision == "automatic", True, source, tuple(int(size) for size in pixels.shape),
            AXES if candidate is None else candidate.evidence.permutation, considered,
            None if candidate is None else candidate.evidence.candidate_id, decision, review_context)

    if shape == target_shape and np.allclose(original_affine, target_affine, rtol=0, atol=1e-4):
        prov = provenance("exact_match", confidence="high", extra=(
            "shape, spacing, orientation and origin match",))
        return GeometryAssessment(prov, volume.pixels, original_affine)

    target_spacing, target_directions = _spacing_directions(target_affine)
    exact, compatible = [], []
    flip_sets = [axes for count in range(4) for axes in combinations(AXES, count)]
    for permutation in permutations(range(3)):
        for flips in flip_sets:
            if permutation == (0, 1, 2) and not flips:
                continue
            pixels, affine = _reindex(volume, permutation, flips)
            if tuple(pixels.shape) != target_shape:
                continue
            spacing, directions = _spacing_directions(affine)
            if not (np.allclose(spacing, target_spacing, rtol=1e-5, atol=1e-4)
                    and np.allclose(directions, target_directions, rtol=0, atol=1e-4)):
                continue
            is_exact = np.allclose(affine, target_affine, rtol=0, atol=1e-4)
            adopted = not is_exact
            details = ["voxel dimensions and spacing match", "axis directions reconcile"]
            if is_exact:
                details.extend(("physical extents match", "candidate exactly reconciles the reference grid"))
            else:
                details.append("origin/reference geometry remains inconsistent")
            record = GeometryCandidateEvidence(
                _candidate_id(permutation, flips, adopted),
                _description(permutation, flips, adopted),
                tuple(AXES[index] for index in permutation), tuple(flips), adopted, is_exact,
                100 if is_exact else 80, tuple(details))
            result = _CandidateResult(record, pixels, target_affine if adopted else affine)
            (exact if is_exact else compatible).append(result)

    # GEOM-A's identity-order origin adoption is not part of the transform loop.
    if shape == target_shape:
        spacing, directions = _spacing_directions(original_affine)
        if (np.allclose(spacing, target_spacing, rtol=1e-5, atol=1e-4)
                and np.allclose(directions, target_directions, rtol=0, atol=1e-4)
                and not np.allclose(original_affine, target_affine, rtol=0, atol=1e-4)):
            record = GeometryCandidateEvidence(
                _candidate_id((0, 1, 2), (), True), _description((0, 1, 2), (), True), AXES, (),
                True, False, 80, ("voxel dimensions and spacing match", "axis directions reconcile",
                                  "origin/reference geometry remains inconsistent"))
            compatible.append(_CandidateResult(record, volume.pixels, target_affine))

    # A full voxel-centre-extent origin displacement on exactly one otherwise
    # matching axis is not a useful different-grid overlap. It is a bounded
    # reversal signature: reverse that array axis and adopt the reviewed image
    # grid. Keep the ordinary origin-adoption candidate as lower-ranked evidence
    # so weak/conflicting references still require explicit review.
    extent_axis = _full_extent_reversal_axis(
        shape, original_affine, target_shape, target_affine)
    extent_candidate = None
    if extent_axis is not None:
        axis = AXES[extent_axis]
        pixels, _ = _reindex(volume, (0, 1, 2), (axis,))
        details = ("voxel dimensions and spacing match", "axis directions match before reversal",
                   f"source origin differs by exactly one full {axis} voxel-centre extent",
                   "reference-image geometry is required after reversal")
        record = GeometryCandidateEvidence(
            _candidate_id((0, 1, 2), (axis,), True),
            _description((0, 1, 2), (axis,), True), AXES, (axis,), True, False, 95,
            details)
        extent_candidate = _CandidateResult(record, pixels, target_affine)
        compatible.append(extent_candidate)

    conflict = source is not None and source.forms_agree is False
    strong = bool(STRONG_REFERENCE_EVIDENCE.intersection(evidence)) and not conflict
    plausible = exact if exact else compatible
    candidate_results = tuple(plausible)

    if (not exact and extent_candidate is None
            and _overlaps(shape, original_affine, target_shape, target_affine)):
        extra = ("qform/sform disagreement blocks automatic correction",) if conflict else ()
        prov = provenance("valid_different_grid", confidence="review", extra=extra)
        return GeometryAssessment(prov, volume.pixels, original_affine)

    singleton_ambiguous = any(
        any(item.pixels.shape[2 - AXES.index(axis)] == 1 for axis in item.evidence.flips)
        or any(new_axis != AXES.index(old_axis)
               and item.pixels.shape[2 - new_axis] == 1
               and shape[2 - AXES.index(old_axis)] == 1
               for new_axis, old_axis in enumerate(item.evidence.permutation))
        for item in plausible)
    ranked = sorted(plausible, key=lambda item: item.evidence.rank, reverse=True)
    dominant = bool(ranked) and (len(ranked) == 1 or
        ranked[0].evidence.rank >= ranked[1].evidence.rank + 10)
    if ranked and dominant and strong and not singleton_ambiguous:
        selected = ranked[0]
        prov = provenance("automatically_corrected", selected.pixels, selected.affine,
                          candidate=selected, confidence="high", decision="automatic",
                          extra=("unique clearly dominant bounded candidate",))
        return GeometryAssessment(prov, selected.pixels, selected.affine,
                                  _notice(selected.evidence), candidate_results)

    if plausible:
        reason = ("qform/sform disagreement blocks automatic correction" if conflict
                  else "reference evidence is insufficient for automatic correction" if not strong
                  else "multiple bounded candidates remain plausible")
        status = "ambiguous" if len(plausible) > 1 or singleton_ambiguous else "unmatched"
        prov = provenance(status, confidence="review", extra=(reason,))
        return GeometryAssessment(prov, volume.pixels, original_affine, "", candidate_results)

    prov = provenance("incompatible", confidence="none",
                      extra=("shape, spacing or axis directions are incompatible",))
    return GeometryAssessment(prov, volume.pixels, original_affine)


def select_geometry_decision(assessment, decision, *, review_context=None):
    """Apply one explicit review decision without mutating the source FileVolume."""
    if not isinstance(assessment, GeometryAssessment):
        raise ValueError("Invalid geometry assessment")
    unresolved = {"ambiguous", "unmatched", "incompatible"}
    if decision == "retain-original" and assessment.provenance.assessment_status not in unresolved:
        raise ValueError("Original geometry can only be retained from an unresolved review")
    if decision not in {"retain-original", "independent"} and assessment.provenance.assessment_status not in unresolved:
        raise ValueError("A geometry candidate can only be selected from an unresolved review")
    if decision in {"retain-original", "independent"}:
        status = "retained_original" if decision == "retain-original" else "independent"
        explanation = ("original geometry manually retained" if decision == "retain-original" else
                       "association rejected; independent mask view selected")
        provenance = replace(assessment.provenance, assessment_status=status,
            effective_shape=assessment.provenance.original_shape,
            effective_affine=assessment.provenance.original_affine, applied_flips=(),
            applied_permutation=AXES, reference_geometry_adopted=False, confidence="review",
            automatic=False, decision="manual", selected_transform=decision,
            review_context=review_context,
            evidence=(*assessment.provenance.evidence, explanation))
        notice = "Segmentation original geometry manually retained." if decision == "retain-original" else ""
        return GeometryAssessment(provenance, assessment.pixels,
                                  np.asarray(provenance.original_affine), notice,
                                  assessment.candidate_results)
    selected = next((item for item in assessment.candidate_results
                     if item.evidence.candidate_id == decision), None)
    if selected is None:
        raise ValueError("The selected geometry correction is no longer available")
    provenance = replace(assessment.provenance, assessment_status="manually_corrected",
        effective_shape=tuple(int(size) for size in selected.pixels.shape),
        effective_affine=_matrix_tuple(selected.affine), applied_flips=selected.evidence.flips,
        applied_permutation=selected.evidence.permutation,
        reference_geometry_adopted=selected.evidence.reference_geometry_adopted,
        confidence="review", automatic=False, decision="manual",
        selected_transform=selected.evidence.candidate_id, review_context=review_context,
        evidence=(*assessment.provenance.evidence, *selected.evidence.evidence,
                  "correction manually approved"))
    return GeometryAssessment(provenance, selected.pixels, np.asarray(selected.affine),
                              _notice(selected.evidence, automatic=False),
                              assessment.candidate_results)


def apply_geometry_assessment(volume, assessment):
    if not assessment.corrected:
        return volume
    pixels = np.ascontiguousarray(assessment.pixels)
    affine = np.array(assessment.affine, dtype=float, copy=True)
    pixels.flags.writeable = False
    affine.flags.writeable = False
    return replace(volume, pixels=pixels, affine=affine)
