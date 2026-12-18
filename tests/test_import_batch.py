"""Editable batch and conservative matching tests with synthetic sources."""
import json
from pathlib import Path

import numpy as np
import pytest

from piriview.app.import_session import ImportSession
from piriview.app.importing import ImportRole
from piriview.imaging.import_batch import ImportBatch
from piriview.imaging.import_matching import case_identifier
from piriview.imaging.imports import scan_paths
from test_file_import import controller, write_nifti, open_images
from sync_fixtures import write_sync_pair


def make_pair(folder, *, case="Case-021", affine=None):
    folder.mkdir(parents=True, exist_ok=True)
    image = write_nifti(folder / f"{case}_CT.nii.gz")
    mask = write_nifti(folder / f"{case}_Segmentation_Multiclass.nii.gz", np.ones((3, 4, 5), dtype=np.uint8), affine)
    return image, mask


def mask_role(session):
    mask = next(item for item in session.scan.candidates if "Segmentation" in item.name)
    session.set_role(mask.key, ImportRole.SEGMENTATION)
    return mask


def test_case_identifier_preserves_exact_case_numbers_and_rejects_generic_names():
    assert case_identifier("StageII-Colorectal-CT-021_CT.nii.gz") == case_identifier("StageII-Colorectal-CT-021_Segmentation_Multiclass.nii.gz")
    assert case_identifier("Case-021_CT.nii") != case_identifier("Case-022_mask.nii")
    assert case_identifier("CT.nii.gz") == case_identifier("Segmentation_Multiclass.nii") == ()


def test_unique_filename_and_geometry_match_is_only_a_reviewed_suggestion(tmp_path):
    c = controller()
    session = ImportSession(c.imaging, scan_paths(make_pair(tmp_path)))
    mask = mask_role(session)
    image = session.image_candidates()[0]
    assert session.choice(mask.key).target_id == image.key
    assert "Suggested:" in session.message(mask.key) and "matching grid" in session.message(mask.key)
    with pytest.raises(ValueError, match="Review and confirm"):
        c.prepare_import(session.scan, session.choices(), replace_workspace=True)
    prepared = c.prepare_import(session.scan, session.choices(True), replace_workspace=True)
    assert prepared.segmentations[0].target_dataset_id == image.key
    assert not c.series_catalog() and not c.segmentation.maps()


@pytest.mark.parametrize("translation,expected", [(1, "resampling required"), (1000, "matching grid")])
def test_different_grids_need_overlap_and_are_labelled_for_resampling(tmp_path, translation, expected):
    affine = np.eye(4)
    affine[0, 3] = translation
    session = ImportSession(controller().imaging, scan_paths(make_pair(tmp_path, affine=affine)))
    mask = mask_role(session)
    assert expected in session.message(mask.key)
    assert session.choice(mask.key).target_id is not None


def test_identical_geometry_does_not_link_unrelated_filenames(tmp_path):
    image = write_nifti(tmp_path / "Case-999_CT.nii")
    mask = write_nifti(tmp_path / "Case-021_Segmentation.nii", np.ones((3, 4, 5), dtype=np.uint8))
    session = ImportSession(controller().imaging, scan_paths([image, mask]))
    mask = mask_role(session)
    assert session.choice(mask.key).target_id is None
    assert "Needs selection" in session.message(mask.key)


def test_ambiguous_names_and_grids_are_not_resolved_by_sort_order(tmp_path):
    image, mask = make_pair(tmp_path / "first")
    other_image, _ = make_pair(tmp_path / "second")
    c = controller()
    session = ImportSession(c.imaging, scan_paths([image, other_image, mask]))
    mask = mask_role(session)
    assert len(session.suggestion(mask.key).candidates) == 2
    assert session.choice(mask.key).target_id is None
    with pytest.raises(ValueError, match="Choose a reference"):
        c.prepare_import(session.scan, session.choices(True), replace_workspace=True)


@pytest.mark.parametrize("field", ["SourceImage", "Sources"])
def test_explicit_source_path_beats_filename_and_requires_geometry(tmp_path, field):
    image = write_nifti(tmp_path / "Different_name.nii")
    mask = write_nifti(tmp_path / "Case-021_Segmentation.nii", np.ones((3, 4, 5), dtype=np.uint8))
    (tmp_path / "Case-021_Segmentation.json").write_text(json.dumps({field: image.name if field == "SourceImage" else [image.name]}))
    session = ImportSession(controller().imaging, scan_paths([image, mask]))
    mask = mask_role(session)
    assert session.choice(mask.key).target_id == session.image_candidates()[0].key
    assert "source reference" in session.message(mask.key)


@pytest.mark.parametrize("reference", ["absent.nii", "https://example.invalid/image.nii", [], 7])
def test_unavailable_or_invalid_explicit_reference_does_not_fall_back_to_names(tmp_path, reference):
    image, mask = make_pair(tmp_path)
    (tmp_path / "Case-021_Segmentation_Multiclass.json").write_text(json.dumps({"Sources": reference}))
    session = ImportSession(controller().imaging, scan_paths([image, mask]))
    mask = mask_role(session)
    assert session.choice(mask.key).target_id is None
    assert "declared source" in session.message(mask.key)


def test_dicom_source_uid_can_suggest_a_reference_without_decoding_pixels(tmp_path):
    write_sync_pair(tmp_path / "dicom")
    scan = scan_paths([tmp_path / "dicom" / "ct"])
    dicom = scan.candidates[0]
    affine = np.diag([-1., -1., 1., 1.])  # NIfTI RAS -> DICOM LPS positive axes
    mask = write_nifti(tmp_path / "Segmentation.nii", np.ones((9, 9, 9), dtype=np.uint8), affine)
    (tmp_path / "Segmentation.json").write_text(json.dumps({"SourceSeriesInstanceUID": dicom.descriptor.series_uid}))
    c = controller()
    session = ImportSession(c.imaging, scan)
    session.extend(scan_paths([mask]))
    mask = mask_role(session)
    assert session.choice(mask.key).target_id == dicom.key
    assert "source reference" in session.message(mask.key)
    assert c.imaging.loaded_dataset(dicom.key) is None


def test_batch_add_remove_clear_deduplicate_and_preserve_live_state(tmp_path):
    c = controller()
    old = open_images(c, [write_nifti(tmp_path / "existing.nii")])
    c.assign_series_to_cell(old.descriptors[0].dataset_id, cell_id=0)
    before = c.navigation.snapshot()
    session = ImportSession(c.imaging)
    first = make_pair(tmp_path / "batch")
    session.extend(session.batch.discover_additions([first[0]]))
    session.extend(session.batch.discover_additions([tmp_path / "batch"]))
    assert len(session.scan.candidates) == 2
    assert not session.batch.discover_additions(first).candidates
    mask = mask_role(session)
    session.set_target(mask.key, "")
    second = make_pair(tmp_path / "second", case="Case-022")
    session.extend(session.batch.discover_additions(second))
    assert session.choice(mask.key).target_id == ""  # explicit independence survives additions
    session.remove((mask.key,))
    assert mask.key not in {item.key for item in session.scan.candidates}
    session.clear()
    assert not session.scan.candidates and not session.scan.issues
    assert c.navigation.snapshot() == before and len(c.series_catalog()) == 1


@pytest.mark.parametrize("manual", [True, False])
@pytest.mark.parametrize("action", ["remove", "ignore"])
def test_removed_or_ignored_reference_becomes_unresolved(tmp_path, manual, action):
    session = ImportSession(controller().imaging, scan_paths(make_pair(tmp_path)))
    mask = mask_role(session)
    image = session.image_candidates()[0]
    if manual:
        session.set_target(mask.key, image.key)
    if action == "remove":
        session.remove((image.key,))
    else:
        session.set_role(image.key, ImportRole.IGNORE)
    assert session.choice(mask.key).target_id is None
    assert "Needs selection" in session.message(mask.key)


def test_old_images_are_never_automatically_considered_and_replace_invalidates_explicit_choice(tmp_path):
    c = controller()
    image, mask = make_pair(tmp_path)
    old = open_images(c, [image]).descriptors[0].dataset_id
    session = ImportSession(c.imaging, scan_paths([mask]))
    mask = mask_role(session)
    assert session.choice(mask.key).target_id == ""  # independent by default for mask-only batches
    session.set_target(mask.key, old)
    session.set_mode(True)
    assert not session.existing_references() and session.choice(mask.key).target_id is None


def test_pending_dicom_parts_merge_and_keep_review_roles_without_resizing_live_series(tmp_path):
    write_sync_pair(tmp_path)
    paths = sorted((tmp_path / "ct").glob("*.dcm"))
    c = controller()
    existing = open_images(c, paths[:2]).descriptors[0].dataset_id
    session = ImportSession(c.imaging, scan_paths(paths[:2]))
    first = session.scan.candidates[0]
    session.set_role(first.key, ImportRole.IGNORE)
    session.extend(session.batch.discover_additions([tmp_path / "ct"]))
    assert len(session.scan.candidates) == 1
    merged = session.scan.candidates[0]
    assert merged.descriptor.image_count == 9
    assert session.choice(merged.key).role == ImportRole.IGNORE
    assert c.imaging.loaded_dataset(existing).slice_count == 2


def test_component_ambiguity_and_readding_a_removed_component(tmp_path):
    image, mask = make_pair(tmp_path)
    write_nifti(image, np.zeros((3, 4, 5, 2), dtype=np.int16))
    session = ImportSession(controller().imaging, scan_paths([image, mask]))
    mask = mask_role(session)
    assert len(session.suggestion(mask.key).candidates) == 2
    assert session.choice(mask.key).target_id is None
    removed = session.image_candidates()[0]
    retained = session.image_candidates()[1]
    session.remove((removed.key,))
    assert session.choice(mask.key).target_id == retained.key
    session.extend(session.batch.discover_additions([image]))
    assert len(session.image_candidates()) == 2
    assert session.choice(mask.key).target_id is None
    assert next(item for item in session.image_candidates() if item.key == retained.key) is retained


def test_ignore_keeps_manual_reference_for_a_mask_when_reincluded(tmp_path):
    session = ImportSession(controller().imaging, scan_paths(make_pair(tmp_path)))
    mask = mask_role(session)
    session.set_target(mask.key, "")
    session.set_role(mask.key, ImportRole.IGNORE)
    session.set_role(mask.key, ImportRole.SEGMENTATION)
    assert session.choice(mask.key).target_id == ""  # do not reapply the automatic filename suggestion
    assert session.message(mask.key) == "Independent view selected"
