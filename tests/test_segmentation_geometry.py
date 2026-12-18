"""Focused synthetic GEOM-A assessment, repair and import persistence tests."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from hashlib import sha256

import nibabel as nib
import numpy as np
import pytest

from piriview.app.import_session import ImportSession
from piriview.app.importing import ImportChoice, ImportRole
from piriview.imaging.file_loader import FileVolume, file_geometry, image_dataset, load_file
from piriview.imaging.file_models import FileSeriesDescriptor, GridReference
from piriview.imaging.imports import scan_paths
from piriview.imaging.imports import ImportCandidate, ImportScan
from piriview.imaging.segmentation_geometry import (SourceGeometryEvidence,
    GeometryRepairProvenance, apply_geometry_assessment, assess_segmentation_geometry,
    reference_affine, select_geometry_decision)
from piriview.imaging.mpr import extract_plane
from piriview.core.workspace import WorkspacePresentation
from piriview.project.migrations import migrate_project_dict
from piriview.segmentation.service import import_labels, sample_labels
from test_file_import import controller, write_nifti


SHAPE = (3, 4, 5)


def volume(values=None, affine=None, *, evidence=None, identity="mask"):
    values = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE) if values is None else values
    affine = np.eye(4) if affine is None else np.asarray(affine, dtype=float)
    descriptor = FileSeriesDescriptor(identity, f"/{identity}.nii", "nifti", identity,
                                      values.shape[0])
    return FileVolume(descriptor, values, affine, geometry_evidence=evidence)


def reference(source=None, *, identity="image"):
    source = volume(identity=identity) if source is None else source
    frames, geometry = file_geometry(source)
    return GridReference(identity, identity, source.shape, frames, geometry)


def flip_index(shape, flips):
    result = np.eye(4)
    for name in flips:
        axis = ("X", "Y", "Z").index(name)
        result[axis, axis] = -1
        result[axis, 3] = shape[::-1][axis] - 1
    return result


def array_axes(flips):
    return tuple(2 - ("X", "Y", "Z").index(name) for name in flips)


def permuted_source(permutation, flips=(), target_affine=None):
    """Encode canonical values on an old grid that needs the stated re-indexing."""
    canonical = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE)
    flipped = np.flip(canonical, axis=array_axes(flips)) if flips else canonical
    transpose = tuple(2 - permutation[new_axis] for new_axis in (2, 1, 0))
    pixels = np.transpose(flipped, np.argsort(transpose))
    old_shape_xyz = np.asarray(pixels.shape[::-1])
    transform = np.zeros((4, 4), dtype=float)
    transform[3, 3] = 1
    for new_axis, old_axis in enumerate(permutation):
        sign = -1 if ("X", "Y", "Z")[new_axis] in flips else 1
        transform[old_axis, new_axis] = sign
        if sign < 0:
            transform[old_axis, 3] = old_shape_xyz[old_axis] - 1
    target_affine = np.eye(4) if target_affine is None else np.asarray(target_affine)
    return canonical, volume(pixels, target_affine @ np.linalg.inv(transform))


def test_exact_match_is_not_modified():
    source = volume()
    assessed = assess_segmentation_geometry(source, reference(source), "image",
                                            evidence=("unique filename identifier",))
    assert assessed.provenance.assessment_status == "exact_match"
    assert not assessed.corrected and assessed.pixels is source.pixels
    np.testing.assert_array_equal(assessed.affine, source.affine)


def test_origin_mismatch_requires_strong_reference_evidence():
    affine = np.eye(4)
    affine[:3, 3] = (100, 200, 300)
    source = volume(affine=affine)
    unsafe = assess_segmentation_geometry(source, reference(), "image",
                                          evidence=("reviewed manual reference selection",))
    assert unsafe.provenance.assessment_status == "unmatched"
    assert not unsafe.corrected
    safe = assess_segmentation_geometry(source, reference(), "image",
                                        evidence=("declared source reference",))
    assert safe.corrected and safe.provenance.reference_geometry_adopted
    assert safe.provenance.applied_flips == ()
    np.testing.assert_array_equal(safe.pixels, source.pixels)
    np.testing.assert_allclose(safe.affine, np.eye(4))


@pytest.mark.parametrize("flips", [("X",), ("Y",), ("Z",), ("X", "Y"),
                                    ("X", "Z"), ("Y", "Z"), ("X", "Y", "Z")])
def test_unique_axis_reversal_candidates_reconcile_array_and_affine(flips):
    canonical = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE)
    source = volume(np.flip(canonical, axis=array_axes(flips)), flip_index(SHAPE, flips))
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("unique filename identifier",))
    assert assessed.corrected
    assert assessed.provenance.applied_flips == flips
    assert not assessed.provenance.reference_geometry_adopted
    assert not assessed.provenance.resampling_occurred
    np.testing.assert_array_equal(assessed.pixels, canonical)
    np.testing.assert_allclose(assessed.affine, np.eye(4))


def test_flip_plus_bad_origin_adopts_reference_geometry():
    canonical = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE)
    affine = flip_index(SHAPE, ("Z",))
    affine[:3, 3] += (100, 0, 0)
    source = volume(np.flip(canonical, axis=0), affine)
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("declared source reference",))
    assert assessed.corrected and assessed.provenance.applied_flips == ("Z",)
    assert assessed.provenance.reference_geometry_adopted
    assert "Z-axis reversal" in assessed.notice
    np.testing.assert_array_equal(assessed.pixels, canonical)


def test_full_volume_z_offset_nifti_is_reversed_and_reanchored(tmp_path):
    """Regression for Nat_01: qform 0/sform 2 and one full Z-extent offset."""
    shape_xyz = (5, 4, 7)
    spacing = (.488281, .488281, .6)
    image_affine = np.diag((-spacing[0], spacing[1], spacing[2], 1.))
    image_affine[:3, 3] = (111.6491394, -103.87545776, 31.05699921)
    mask_affine = image_affine.copy()
    mask_affine[:3, 3] -= image_affine[:3, 2] * (shape_xyz[2] - 1)

    image_path = tmp_path / "Nat_01_image.nii.gz"
    mask_path = tmp_path / "Nat_01_segmentation.nii.gz"
    image = nib.Nifti1Image(np.zeros(shape_xyz, dtype=np.int16), image_affine)
    image.header.set_xyzt_units("mm")
    image.set_qform(image_affine, code=1)
    image.set_sform(image_affine, code=1)
    nib.save(image, image_path)

    canonical_raw = np.zeros(shape_xyz, dtype=np.uint8)
    canonical_raw[2, 1, 1] = 9
    canonical_raw[3, 2, 5] = 4
    mask = nib.Nifti1Image(np.flip(canonical_raw, axis=2), mask_affine)
    mask.header.set_xyzt_units("mm")
    mask.set_qform(mask_affine, code=0)
    mask.set_sform(mask_affine, code=2)
    nib.save(mask, mask_path)
    original_hash = sha256(mask_path.read_bytes()).hexdigest()

    c = controller()
    session = ImportSession(c.imaging, scan_paths([image_path, mask_path]))
    candidate = next(item for item in session.scan.candidates
                     if "segmentation" in item.name.casefold())
    session.set_role(candidate.key, ImportRole.SEGMENTATION)
    assessment = session.geometry_assessment(candidate.key)

    assert assessment.provenance.assessment_status == "automatically_corrected"
    assert assessment.provenance.applied_flips == ("Z",)
    assert assessment.provenance.reference_geometry_adopted
    assert assessment.provenance.source_geometry.qform_code == 0
    assert assessment.provenance.source_geometry.sform_code == 2
    selected = next(item for item in assessment.candidates
                    if item.candidate_id == assessment.provenance.selected_transform)
    assert "source origin differs by exactly one full Z voxel-centre extent" in selected.evidence
    assert "Z-axis reversal + reference-image geometry" in assessment.notice

    prepared = c.prepare_import(session.scan, session.choices(True), replace_workspace=True)
    labelmap = prepared.segmentations[0]
    expected = np.flip(canonical_raw.transpose(2, 1, 0), axis=0)
    np.testing.assert_array_equal(labelmap.values, expected)
    np.testing.assert_allclose(labelmap.affine, reference_affine(prepared.datasets[0]))
    assert labelmap.geometry_provenance.assessment_status == "automatically_corrected"
    assert sha256(mask_path.read_bytes()).hexdigest() == original_hash


def test_full_extent_reversal_signature_without_identity_evidence_stays_in_review():
    canonical = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE)
    affine = np.eye(4)
    affine[:3, 3] -= affine[:3, 2] * (SHAPE[0] - 1)
    source = volume(np.flip(canonical, axis=0), affine)

    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("reviewed manual reference selection",))

    assert assessed.provenance.assessment_status == "ambiguous"
    assert not assessed.corrected
    assert any(item.flips == ("Z",) and item.reference_geometry_adopted
               for item in assessed.candidates)


def test_singleton_flip_is_ambiguous_and_unrelated_grid_is_incompatible():
    one = (1, 4, 5)
    values = np.ones(one, dtype=np.uint8)
    source = volume(values, flip_index(one, ("Z",)))
    target = reference(volume(np.ones(one, dtype=np.uint8)))
    ambiguous = assess_segmentation_geometry(source, target, "image",
                                             evidence=("declared source reference",))
    assert ambiguous.provenance.assessment_status == "ambiguous"
    unrelated_affine = np.diag([3., 4., 5., 1.])
    unrelated_affine[:3, 3] = (100, 100, 100)
    unrelated = volume(np.ones((2, 3, 7), dtype=np.uint8), unrelated_affine)
    incompatible = assess_segmentation_geometry(unrelated, reference(), "image",
                                                evidence=("declared source reference",))
    assert incompatible.provenance.assessment_status == "incompatible"


def test_qform_sform_disagreement_blocks_automatic_repair():
    affine = np.eye(4)
    affine[0, 3] = 100
    evidence = SourceGeometryEvidence(1, 1, np.eye(4), affine, "sform", False)
    assessed = assess_segmentation_geometry(volume(affine=affine, evidence=evidence),
                                            reference(), "image",
                                            evidence=("declared source reference",))
    assert assessed.provenance.assessment_status == "unmatched"
    assert "qform/sform disagreement" in assessed.provenance.evidence[-1]


def test_nifti_loader_retains_qform_sform_disagreement_evidence(tmp_path):
    path = tmp_path / "forms-disagree.nii"
    raw = np.ones(SHAPE[::-1], dtype=np.uint8)
    image = nib.Nifti1Image(raw, np.eye(4))
    image.header.set_xyzt_units("mm")
    image.set_qform(np.eye(4), code=1)
    sform = np.eye(4)
    sform[0, 3] = -100
    image.set_sform(sform, code=1)
    nib.save(image, path)
    loaded = load_file(path)[0]
    assert loaded.geometry_evidence.forms_agree is False
    assert loaded.geometry_evidence.selected_form == "sform"
    assert any("qform and sform differ" in note for note in loaded.assumptions)
    assessed = assess_segmentation_geometry(loaded, reference(), "image",
                                            evidence=("declared source reference",))
    assert assessed.provenance.assessment_status == "unmatched"
    assert not assessed.corrected


def test_loader_handedness_normalization_is_recorded_not_applied_twice(tmp_path):
    raw = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE[::-1])
    path = write_nifti(tmp_path / "left-handed.nii", raw, np.diag([1., 1., -1., 1.]))
    loaded = load_file(path)[0]
    assert loaded.geometry_evidence.loader_flips == ("Z",)
    assessed = assess_segmentation_geometry(loaded, reference(loaded), "image",
                                            evidence=("declared source reference",))
    assert assessed.provenance.assessment_status == "exact_match"
    assert assessed.provenance.applied_flips == ()
    np.testing.assert_array_equal(assessed.pixels, loaded.pixels)


def test_reviewed_import_repairs_without_rewriting_source_and_persists_provenance(tmp_path):
    image_path = write_nifti(tmp_path / "Case-77_CT.nii")
    labels = np.zeros((3, 4, 5), dtype=np.uint8)
    labels[1, 2, 3] = 9
    affine = np.eye(4)
    affine[0, 3] = 100
    mask_path = write_nifti(tmp_path / "Case-77_Segmentation.nii", labels, affine)
    original_hash = sha256(mask_path.read_bytes()).hexdigest()
    c = controller()
    session = ImportSession(c.imaging, scan_paths([image_path, mask_path]))
    mask = next(item for item in session.scan.candidates if "Segmentation" in item.name)
    session.set_role(mask.key, ImportRole.SEGMENTATION)
    prepared = c.prepare_import(session.scan, session.choices(True), replace_workspace=True)
    assert any("automatically corrected" in notice for notice in prepared.notices)
    c.commit_import(prepared)
    saved = c.segmentation.maps()[0]
    assert saved.geometry_provenance.assessment_status == "automatically_corrected"
    assert saved.geometry_provenance.reference_geometry_adopted
    assert saved.geometry_provenance.original_source_unchanged
    assert sha256(mask_path.read_bytes()).hexdigest() == original_hash

    project_path = tmp_path / "geometry.piriview"
    c.save_project(c.capture_project(WorkspacePresentation()), project_path)
    document, _ = c.read_project(project_path)
    restored = document.masks[0]
    assert restored.geometry_provenance == saved.geometry_provenance
    np.testing.assert_allclose(restored.affine, saved.affine)


def test_corrected_flip_samples_on_reference_grid():
    canonical = np.zeros(SHAPE, dtype=np.int16)
    canonical[1, 2, 3] = 7
    source = volume(np.flip(canonical, axis=2), flip_index(SHAPE, ("X",)))
    target = reference()
    assessed = assess_segmentation_geometry(source, target, "image",
                                            evidence=("declared source reference",))
    repaired = apply_geometry_assessment(source, assessed)
    labelmap, _ = import_labels(repaired, "image", "reviewed",
                                geometry_provenance=assessed.provenance)
    plane = extract_plane(target, "axial", 1)
    sampled = sample_labels(labelmap, plane.geometry, plane.pixels.shape)
    np.testing.assert_array_equal(sampled, canonical[1])


def test_overlapping_valid_different_grid_keeps_native_affine_and_sampling():
    affine = np.eye(4)
    affine[0, 3] = 1
    source = volume(affine=affine)
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("declared source reference",))
    assert assessed.provenance.assessment_status == "valid_different_grid"
    assert not assessed.corrected
    np.testing.assert_array_equal(assessed.affine, affine)


@pytest.mark.parametrize("permutation", [
    (1, 0, 2), (2, 1, 0), (0, 2, 1), (1, 2, 0), (2, 0, 1),
])
def test_supported_axis_permutations_reindex_array_and_affine_without_interpolation(permutation):
    canonical, source = permuted_source(permutation)
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("declared source reference",))
    assert assessed.corrected and assessed.provenance.decision == "automatic"
    assert assessed.provenance.applied_permutation == tuple(("X", "Y", "Z")[i] for i in permutation)
    assert not assessed.provenance.resampling_occurred
    assert assessed.pixels.dtype == canonical.dtype
    np.testing.assert_array_equal(assessed.pixels, canonical)
    np.testing.assert_allclose(assessed.affine, np.eye(4))


def test_permutation_plus_flip_preserves_exact_integer_labels():
    canonical, source = permuted_source((2, 1, 0), ("Z",))
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("unique filename identifier",))
    assert assessed.provenance.applied_permutation == ("Z", "Y", "X")
    assert assessed.provenance.applied_flips == ("Z",)
    assert "Swap X/Z and reverse Z" in assessed.notice
    np.testing.assert_array_equal(assessed.pixels, canonical)
    assert set(np.unique(assessed.pixels)) == set(np.unique(source.pixels))


def test_dimension_match_without_identity_evidence_requires_manual_review():
    _, source = permuted_source((2, 1, 0))
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("reviewed manual reference selection",))
    assert assessed.provenance.assessment_status == "unmatched"
    assert not assessed.corrected and len(assessed.candidates) == 1
    assert assessed.candidates[0].exact_grid_reconciliation
    assert assessed.provenance.candidates_considered == assessed.candidates


def test_manual_candidate_selection_is_explicit_and_reproducible():
    canonical, source = permuted_source((2, 1, 0), ("Z",))
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("reviewed manual reference selection",))
    selected = select_geometry_decision(assessed, assessed.candidates[0].candidate_id,
                                        review_context="test reviewer")
    assert selected.corrected
    assert selected.provenance.assessment_status == "manually_corrected"
    assert selected.provenance.decision == "manual" and not selected.provenance.automatic
    assert selected.provenance.review_context == "test reviewer"
    assert "correction manually approved" in selected.provenance.evidence
    np.testing.assert_array_equal(apply_geometry_assessment(source, selected).pixels, canonical)
    assert GeometryRepairProvenance.from_dict(selected.provenance.to_dict()) == selected.provenance


def test_manual_retain_original_does_not_apply_candidate_or_mutate_source():
    _, source = permuted_source((2, 1, 0))
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("reviewed manual reference selection",))
    retained = select_geometry_decision(assessed, "retain-original")
    assert retained.provenance.assessment_status == "retained_original"
    assert retained.provenance.selected_transform == "retain-original"
    assert retained.provenance.decision == "manual" and not retained.corrected
    assert apply_geometry_assessment(source, retained) is source


def test_manual_reference_geometry_adoption_is_recorded_as_manual():
    affine = np.eye(4)
    affine[:3, 3] = (100, 200, 300)
    source = volume(affine=affine)
    assessed = assess_segmentation_geometry(source, reference(), "image",
                                            evidence=("reviewed manual reference selection",))
    assert len(assessed.candidates) == 1 and assessed.candidates[0].reference_geometry_adopted
    selected = select_geometry_decision(assessed, assessed.candidates[0].candidate_id)
    assert selected.provenance.reference_geometry_adopted
    assert selected.provenance.decision == "manual" and not selected.provenance.automatic
    np.testing.assert_array_equal(selected.pixels, source.pixels)
    np.testing.assert_allclose(selected.affine, np.eye(4))


def test_manual_selection_is_rejected_after_automatic_correction():
    _, source = permuted_source((2, 1, 0))
    automatic = assess_segmentation_geometry(source, reference(), "image",
                                             evidence=("declared source reference",))
    with pytest.raises(ValueError, match="unresolved review"):
        select_geometry_decision(automatic, "retain-original")


def test_singleton_axes_leave_multiple_permutation_candidates_for_review():
    shape = (1, 1, 3)
    values = np.arange(3, dtype=np.uint8).reshape(shape)
    swap_yz = np.array([[1., 0., 0., 0.], [0., 0., 1., 0.],
                        [0., 1., 0., 0.], [0., 0., 0., 1.]])
    source = volume(values, swap_yz)
    target = reference(volume(np.zeros(shape, dtype=np.uint8)))
    assessed = assess_segmentation_geometry(source, target, "image",
                                            evidence=("declared source reference",))
    assert assessed.provenance.assessment_status == "ambiguous"
    assert assessed.candidates and not assessed.corrected


def test_manual_permutation_provenance_survives_project_save_reopen(tmp_path):
    c = controller()
    image_path = write_nifti(tmp_path / "manual-reference.nii",
                             np.zeros(SHAPE[::-1], dtype=np.int16))
    scan = scan_paths([image_path])
    prepared = c.prepare_import(scan, (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE),),
                                replace_workspace=True)
    c.commit_import(prepared)
    target = prepared.datasets[0]
    canonical, source = permuted_source((2, 1, 0), ("Z",), reference_affine(target))
    assessed = assess_segmentation_geometry(source, target, target.dataset_id,
                                            evidence=("reviewed manual reference selection",))
    selected = select_geometry_decision(assessed, assessed.candidates[0].candidate_id,
                                        review_context="import geometry review")
    repaired = apply_geometry_assessment(source, selected)
    labelmap, _ = import_labels(repaired, target.dataset_id, "Correction manually approved",
                                geometry_provenance=selected.provenance)
    c.segmentation.commit((labelmap,), replace_workspace=True)
    path = tmp_path / "manual-geometry.piriview"
    c.save_project(c.capture_project(WorkspacePresentation()), path)
    document, _ = c.read_project(path)
    restored = document.masks[0]
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert restored.geometry_provenance == selected.provenance
    assert restored.geometry_provenance.decision == "manual"
    np.testing.assert_array_equal(restored.values, canonical)


def test_reviewed_import_applies_explicit_manual_candidate_before_labelmap_commit():
    image = volume(np.zeros(SHAPE, dtype=np.int16), identity="image")
    canonical, mask = permuted_source((2, 1, 0), ("Z",))
    assessed = assess_segmentation_geometry(mask, reference(image), image.descriptor.dataset_id,
                                            evidence=("reviewed manual reference selection",))
    decision = assessed.candidates[0].candidate_id
    scan = ImportScan((ImportCandidate(image.descriptor, image),
                       ImportCandidate(mask.descriptor, mask)), (), 2)
    choices = (ImportChoice(image.descriptor.dataset_id, ImportRole.IMAGE),
               ImportChoice(mask.descriptor.dataset_id, ImportRole.SEGMENTATION,
                            image.descriptor.dataset_id, True, geometry_decision=decision))
    prepared = controller().prepare_import(scan, choices, replace_workspace=True)
    committed = prepared.segmentations[0]
    assert committed.geometry_provenance.decision == "manual"
    assert committed.geometry_provenance.assessment_status == "manually_corrected"
    assert any("manually approved" in notice for notice in prepared.notices)
    np.testing.assert_array_equal(committed.values, canonical)


def test_manual_rejection_uses_existing_independent_view_and_manual_provenance():
    mask = volume(np.ones(SHAPE, dtype=np.uint8))
    scan = ImportScan((ImportCandidate(mask.descriptor, mask),), (), 1)
    choice = ImportChoice(mask.descriptor.dataset_id, ImportRole.SEGMENTATION, "", True)
    prepared = controller().prepare_import(scan, (choice,), replace_workspace=True)
    provenance = prepared.segmentations[0].geometry_provenance
    assert provenance.assessment_status == "independent"
    assert provenance.decision == "manual" and provenance.selected_transform == "independent"
    assert not provenance.resampling_occurred


def test_format_24_geometry_provenance_migrates_to_advanced_schema():
    assessed = assess_segmentation_geometry(volume(), reference(), "image")
    legacy = assessed.provenance.to_dict()
    for key in ("effective_shape", "applied_permutation", "candidates_considered",
                "selected_transform", "decision", "review_context"):
        legacy.pop(key)
    migrated = migrate_project_dict({"project_format_version": 24,
                                     "project_provenance": {"project_id": "geometry-migration-test"},
                                     "measurements": [],
                                     "masks": [{"geometry_provenance": legacy}]})
    payload = migrated["masks"][0]["geometry_provenance"]
    assert migrated["project_format_version"] == CURRENT_PROJECT_FORMAT_VERSION
    assert payload["effective_shape"] == list(SHAPE)
    assert payload["applied_permutation"] == ["X", "Y", "Z"]
    assert payload["candidates_considered"] == [] and payload["decision"] == "none"
