"""Physical landmark, format and import transaction tests with synthetic files."""
from dataclasses import replace
from itertools import product
import json

import nibabel as nib
import numpy as np
import pytest
import SimpleITK as sitk
from PIL import Image
from pydicom.uid import generate_uid

from piriview.app.controller import ViewerController
from piriview.app.importing import ImportChoice, ImportRole
from piriview.app.import_preview import ImportPreviewSession
from piriview.core.slab import SlabMode, SlabSettings
from piriview.fusion.workspace import FusionWorkspace
from piriview.imaging.file_loader import load_file, image_dataset
from piriview.imaging.file_models import GridReference, ImageKind
from piriview.imaging.imports import scan_paths
from piriview.imaging.mpr import extract_plane
from piriview.navigation.service import NavigationService
from piriview.segmentation.service import import_labels, sample_labels
from sync_fixtures import write_sync_pair
from test_pet_ct_sync_integration import controller_for_pair


def write_nifti(path, data=None, affine=None, *, units="mm"):
    if data is None:
        data = np.arange(60, dtype=np.int16).reshape(3, 4, 5)
    image = nib.Nifti1Image(data, np.eye(4) if affine is None else affine)
    image.header.set_xyzt_units(units)
    nib.save(image, path)
    return path


def controller():
    nav = NavigationService()
    nav.select_cell(0)
    return ViewerController(nav)


def open_images(c, paths, *, replace_workspace=False):
    scan = c.scan_import(paths)
    choices = tuple(ImportChoice(item.key, ImportRole.IMAGE, reviewed=True) for item in scan.candidates)
    prepared = c.prepare_import(scan, choices, replace_workspace=replace_workspace)
    c.commit_import(prepared)
    return prepared


@pytest.mark.parametrize("unit,scale", [("mm", 1), ("meter", 1000), ("micron", .001)])
@pytest.mark.parametrize("steps", [(2, 3, 4), (2, 3, -4), (-2, 3, 4)])
def test_nifti_landmarks_preserve_ras_to_lps_units_and_slice_flip(tmp_path, unit, scale, steps):
    data = np.arange(60, dtype=np.int16).reshape(3, 4, 5)
    affine = np.diag([*steps, 1.])
    affine[:3, 3] = (11, -17, 23)
    path = write_nifti(tmp_path / "landmarks.nii.gz", data, affine, units=unit)
    loaded = image_dataset(load_file(path)[0])
    assert loaded.mpr_geometry is not None
    for x, y, z in product(range(3), range(4), range(5)):
        index, row, column = np.argwhere(loaded.volume == data[x, y, z])[0]
        expected = np.array([-1, -1, 1]) * (affine @ [x, y, z, 1])[:3] * scale
        np.testing.assert_allclose(loaded.mpr_geometry.patient_point(index, row, column), expected, atol=.001)
    assert loaded.modality == "IMAGE"
    assert not loaded.volume.flags.writeable


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_oblique_nifti_reformats_have_correct_landmarks(tmp_path, orientation):
    angle = .37
    affine = np.array([[1, 0, 0, 8], [0, np.cos(angle)*2, -np.sin(angle)*3, -3],
                       [0, np.sin(angle)*2, np.cos(angle)*3, 12], [0, 0, 0, 1]])
    path = write_nifti(tmp_path / "oblique.nii", affine=affine)
    dataset = image_dataset(load_file(path)[0])
    plane = extract_plane(dataset, orientation, 1)
    raw = nib.load(path).get_fdata()
    for row, col in np.ndindex(plane.pixels.shape):
        xyz = np.argwhere(raw == plane.pixels[row, col])[0]
        expected = np.diag([-1, -1, 1, 1]) @ affine @ [*xyz, 1]
        np.testing.assert_allclose(plane.geometry.patient_point(row, col), expected[:3], atol=1e-5)


def test_nifti_scaling_and_components_are_not_spatial_slices(tmp_path):
    path = tmp_path / "time.nii.gz"
    raw = np.arange(120, dtype=np.int16).reshape(3, 4, 5, 2)
    image = nib.Nifti1Image(raw, np.eye(4))
    image.header.set_xyzt_units("mm")
    image.header.set_slope_inter(2.5, -100)
    nib.save(image, path)
    components = load_file(path)
    assert len(components) == 2
    for index, volume in enumerate(components):
        assert volume.descriptor.component == (index,)
        assert volume.shape == (5, 4, 3)
        np.testing.assert_array_equal(volume.pixels, (raw[..., index] * 2.5 - 100).transpose(2, 1, 0))


@pytest.mark.parametrize("suffix", [".nii", ".nii.gz", ".hdr", ".hdr.gz"])
def test_nifti_formats_and_companion_deduplication(tmp_path, suffix):
    path = write_nifti(tmp_path / ("volume" + suffix))
    scan = scan_paths([tmp_path, path])
    assert not scan.issues
    assert len(scan.candidates) == 1
    assert image_dataset(scan.candidates[0].file_volume).shape == (5, 4, 3)


def test_analyze_and_mgh_are_read_without_inventing_modality(tmp_path):
    data = np.arange(60, dtype=np.int16).reshape(3, 4, 5)
    for image, name in [(nib.AnalyzeImage(data, np.eye(4)), "analyze.hdr"),
                        (nib.MGHImage(data, np.eye(4)), "brain.mgz")]:
        path = tmp_path / name
        nib.save(image, path)
        volume = load_file(path)[0]
        assert volume.descriptor.modality == "IMAGE"
        np.testing.assert_array_equal(np.sort(volume.pixels.ravel()), data.ravel())
        if name.endswith("hdr"):
            assert volume.assumptions


@pytest.mark.parametrize("suffix", [".nrrd", ".nhdr", ".mha", ".mhd"])
def test_itk_formats_preserve_values_and_lps_geometry(tmp_path, suffix):
    data = np.arange(60, dtype=np.int16).reshape(5, 4, 3)
    source = sitk.GetImageFromArray(data)
    source.SetOrigin((11, -17, 23))
    source.SetSpacing((2, 3, 4))
    path = tmp_path / ("itk" + suffix)
    sitk.WriteImage(source, str(path))
    dataset = image_dataset(load_file(path)[0])
    np.testing.assert_array_equal(dataset.volume, data)
    assert dataset.mpr_geometry.patient_point(2, 1, 1) == (13, -14, 31)


def test_itk_vector_components_stay_separate(tmp_path):
    array = np.zeros((5, 4, 3, 2), dtype=np.float32)
    array[..., 1] = 71
    path = tmp_path / "components.nrrd"
    sitk.WriteImage(sitk.GetImageFromArray(array, isVector=True), str(path))
    volumes = load_file(path)
    assert len(volumes) == 2
    assert volumes[0].shape == volumes[1].shape == (5, 4, 3)
    assert np.all(volumes[1].pixels == 71)


@pytest.mark.parametrize("suffix", [".png", ".jpg", ".bmp", ".tif", ".gif", ".webp"])
def test_color_rasters_do_not_create_scalar_patient_volumes(tmp_path, suffix):
    path = tmp_path / ("color" + suffix)
    Image.new("RGB", (7, 5), (240, 20, 10)).save(path)
    dataset = image_dataset(load_file(path)[0])
    assert isinstance(dataset, GridReference)
    assert not hasattr(dataset, "volume")
    assert dataset.color_frames.shape == (1, 5, 7, 3)
    assert dataset.mpr_geometry is None and not dataset.frame_geometries
    assert dataset.color_frames[0, 0, 0, 0] > 200


def test_tiff_frames_and_grayscale_bit_depth_are_preserved(tmp_path):
    path = tmp_path / "frames.tiff"
    frames = [Image.fromarray(np.full((5, 7), value, dtype=np.uint16)) for value in (1000, 9000)]
    frames[0].save(path, save_all=True, append_images=frames[1:])
    volumes = load_file(path)
    assert len(volumes) == 2
    assert all(volume.shape == (1, 5, 7) and volume.affine is None for volume in volumes)
    assert np.all(volumes[1].pixels == 9000)


def test_missing_units_and_sheared_grids_require_explicit_handling(tmp_path):
    path = write_nifti(tmp_path / "unknown.nii", units="unknown")
    c = controller()
    scan = c.scan_import([path])
    with pytest.raises(ValueError, match="coordinate assumptions"):
        c.prepare_import(scan, (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE),), replace_workspace=True)
    assert not c.series_catalog()
    affine = np.eye(4)
    affine[0, 2] = .4
    path = write_nifti(tmp_path / "shear.nii", affine=affine)
    volume = load_file(path)[0]
    dataset = image_dataset(volume)
    assert dataset.mpr_geometry is None
    assert any("Sheared" in note for note in volume.descriptor.notes)
    np.testing.assert_allclose(volume.affine, np.diag([-1, -1, 1, 1]) @ affine)


def test_exact_selected_dicom_files_extensionless_and_add_subset_identity(tmp_path):
    write_sync_pair(tmp_path, enhanced_pet=True)
    paths = sorted((tmp_path / "ct").glob("*"))
    no_extension = paths[0].with_suffix("")
    paths[0].rename(no_extension)
    c = controller()
    first = open_images(c, [no_extension, paths[1]])
    identity = first.descriptors[0].dataset_id
    assert c.imaging.load_series(identity).slice_count == 2
    c.assign_series_to_cell(identity, cell_id=0)
    before = c.navigation.snapshot()
    open_images(c, [tmp_path / "ct"])
    assert len(c.series_catalog()) == 2
    assert c.imaging.load_series(identity).slice_count == 2
    assert c.navigation.snapshot() == before
    open_images(c, [paths[1], no_extension])
    assert len(c.series_catalog()) == 2


def test_multiclass_masks_only_create_labels_and_reviewed_image_overlays(tmp_path):
    image_path = write_nifti(tmp_path / "reference.nii")
    labels = np.zeros((3, 4, 5), dtype=np.int16)
    labels[1, 2, 2] = 7
    labels[2, 2, 2] = 42
    mask_path = write_nifti(tmp_path / "mask.nii.gz", labels)
    (tmp_path / "mask_labels.json").write_text(json.dumps({"labels": {"7": "Region A", "42": "Region B"}}))
    c = controller()
    scan = c.scan_import([image_path, mask_path])
    image, mask = scan.candidates
    # Sorting is deterministic, independent of selected-file dialog order.
    image = next(item for item in scan.candidates if item.name.startswith("reference"))
    mask = next(item for item in scan.candidates if item.name.startswith("mask"))
    choices = (ImportChoice(image.key, ImportRole.IMAGE), ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True))
    prepared = c.prepare_import(scan, choices, replace_workspace=True)
    assert not c.series_catalog()  # staging is read-only
    c.commit_import(prepared)
    assert len(c.series_catalog()) == 1 and len(c.segmentation.maps()) == 1
    labelmap = c.segmentation.maps()[0]
    assert [(label.value, label.name) for label in labelmap.labels] == [(7, "Region A"), (42, "Region B")]
    c.assign_series_to_cell(image.key, cell_id=0)
    frame = c.viewport_frame(0)
    np.testing.assert_array_equal(frame.label_planes[0].values, labels[:, :, 2].T)
    assert not labelmap.values.flags.writeable
    c.set_segment_visible(0, labelmap.segmentation_id, 42, False)
    assert not c.viewport_frame(0).label_planes[0].labels[1].visible


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_nearest_label_sampling_at_known_physical_points(tmp_path, orientation):
    labels = np.arange(60, dtype=np.int16).reshape(3, 4, 5)
    volume = load_file(write_nifti(tmp_path / "mask.nii", labels, np.diag([2, 3, 4, 1])))[0]
    labelmap, _ = import_labels(volume, "target", "reviewed")
    target = image_dataset(load_file(write_nifti(tmp_path / "image.nii", np.zeros((7, 13, 21), dtype=np.int16)))[0])
    plane = extract_plane(target, orientation, 2)
    sampled = sample_labels(labelmap, plane.geometry, plane.pixels.shape)
    for row, col in np.ndindex(sampled.shape):
        lps = plane.geometry.patient_point(row, col)
        xyz = np.array([-lps[0] / 2, -lps[1] / 3, lps[2] / 4])
        nearest = np.floor(xyz + .5).astype(int)
        expected = labels[tuple(nearest)] if np.all((xyz >= -.5) & (xyz < np.array(labels.shape) - .5)) else 0
        assert sampled[row, col] == expected


def test_independent_masks_have_no_intensity_volume_and_support_navigation(tmp_path):
    labels = np.zeros((3, 4, 5), dtype=np.uint8)
    labels[1:, 1:, 1:] = 11
    c = controller()
    scan = c.scan_import([write_nifti(tmp_path / "mask.nii", labels)])
    prepared = c.prepare_import(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION),), replace_workspace=True)
    c.commit_import(prepared)
    identity = c.series_catalog()[0].dataset_id
    dataset = c.imaging.loaded_dataset(identity)
    assert isinstance(dataset, GridReference) and not hasattr(dataset, "volume")
    assert c.series_catalog()[0].kind == ImageKind.SEGMENTATION
    for cell_id in (0, 1):
        c.assign_series_to_cell(identity, cell_id=cell_id)
        c.set_scroll_sync_member(cell_id, True)
    c.set_scroll_sync_enabled(True)
    c.set_slice(0, 1)
    assert c.navigation.state(1).slice_index == 1
    c.set_orientation(1, "coronal")
    assert c.select_crosshair(0, 2, 1)
    assert c.viewport_frame(1).label_planes
    assert not c.window_level_available(0) and not c.slab_available(0)
    assert "Segmentation only" in c.series_details_report(identity)


@pytest.mark.parametrize("replace_workspace", [False, True])
def test_reselected_image_previews_without_segmentation_or_duplicate(tmp_path, replace_workspace):
    c = controller()
    path = write_nifti(tmp_path / "image.nii.gz")
    existing = open_images(c, [path])
    identity = existing.descriptors[0].dataset_id
    source = c.imaging.loaded_dataset(identity)
    c.assign_series_to_cell(identity, cell_id=0)
    c.set_window_level(0, 12, 22)
    before = c.navigation.snapshot()
    catalog = c.series_catalog()
    revision = c.imaging.catalog_revision
    scan = c.scan_import([path])
    choices = (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE, reviewed=True),)
    prepared = c.prepare_import(scan, choices, replace_workspace=replace_workspace)
    assert bool(prepared.descriptors) is replace_workspace
    preview = ImportPreviewSession(c.imaging, prepared)
    assert tuple(key for key, _ in preview.sources) == (identity,)
    preview.select_source(0, identity)
    for orientation in ("axial", "coronal", "sagittal"):
        preview.set_plane(0, orientation, 1)
        frame = preview.frame(0)
        np.testing.assert_array_equal(frame.plane.pixels, extract_plane(source, orientation, 1).pixels)
        assert not frame.label_planes
    assert c.navigation.snapshot() == before
    assert c.series_catalog() == catalog and c.imaging.catalog_revision == revision
    assert c.imaging.loaded_dataset(identity) is source
    c.commit_import(prepared)
    assert len(c.series_catalog()) == 1
    if not replace_workspace:
        assert c.navigation.snapshot() == before
        assert c.imaging.loaded_dataset(identity) is source


def test_mixed_preview_includes_only_selected_images_once(tmp_path):
    c = controller()
    selected, ignored = (write_nifti(tmp_path / name) for name in ("selected.nii", "ignored.nii"))
    open_images(c, [selected, ignored])
    fresh = write_nifti(tmp_path / "new.nii")
    scan = c.scan_import([selected, ignored, fresh])
    choices = tuple(ImportChoice(item.key,
        ImportRole.IGNORE if item.name == "ignored.nii" else ImportRole.IMAGE, reviewed=True)
        for item in scan.candidates)
    prepared = c.prepare_import(scan, choices, replace_workspace=False)
    preview = ImportPreviewSession(c.imaging, prepared)
    expected = {item.key for item in scan.candidates if item.name != "ignored.nii"}
    assert len(preview.sources) == len(expected) == 2
    assert {key for key, _ in preview.sources} == expected
    for identity, _ in preview.sources:
        preview.select_source(0, identity)
        assert preview.frame(0) is not None
    c.commit_import(prepared)
    assert len(c.series_catalog()) == 3


def test_retained_dicom_preview_decodes_into_draft_only(tmp_path):
    write_sync_pair(tmp_path)
    c = controller()
    c.imaging.discover_dicom_folder(tmp_path / "ct")
    identity = c.series_catalog()[0].dataset_id
    assert c.imaging.loaded_dataset(identity) is None
    before = c.imaging.catalog_revision
    scan = c.scan_import([tmp_path / "ct"])
    prepared = c.prepare_import(scan,
        (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE),), replace_workspace=False)
    preview = ImportPreviewSession(c.imaging, prepared)
    assert tuple(key for key, _ in preview.sources) == (identity,)
    preview.select_source(0, identity)
    assert preview.frame(0) is not None
    assert c.imaging.loaded_dataset(identity) is None
    assert c.imaging.catalog_revision == before
    c.commit_import(prepared)
    assert len(c.series_catalog()) == 1 and c.imaging.loaded_dataset(identity) is not None


def test_masks_attach_to_existing_images_in_add_and_keep_slab_centre_labels(tmp_path):
    c = controller()
    prepared = open_images(c, [write_nifti(tmp_path / "image.nii")])
    identity = prepared.descriptors[0].dataset_id
    c.assign_series_to_cell(identity, cell_id=0)
    c.set_slab(0, SlabSettings(SlabMode.MIP, 4))
    before = c.navigation.snapshot()
    labels = np.zeros((3, 4, 5), dtype=np.int16)
    labels[:, :, 2] = 9
    scan = c.scan_import([write_nifti(tmp_path / "labels.nii", labels)])
    choice = ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, identity, True)
    prepared = c.prepare_import(scan, (choice,), replace_workspace=False)
    preview = ImportPreviewSession(c.imaging, prepared)
    preview.select_source(0, identity)
    preview.set_plane(0, "coronal", 2)
    assert preview.frame(0).label_planes
    assert c.navigation.snapshot() == before
    c.commit_import(prepared)
    assert c.navigation.snapshot() == before
    assert np.all(c.viewport_frame(0).label_planes[0].values == 9)
    c.set_slice(0, 1)
    assert np.all(c.viewport_frame(0).label_planes[0].values == 0)


@pytest.mark.parametrize("problem", ["probability", "nan", "empty", "no overlap", "not reviewed", "ignored target"])
def test_failed_replacement_preserves_the_entire_live_workspace(tmp_path, problem):
    c = controller()
    existing = open_images(c, [write_nifti(tmp_path / "existing.nii")])
    identity = existing.descriptors[0].dataset_id
    c.assign_series_to_cell(identity, cell_id=3)
    c.set_visible_cells((0, 1))
    before = c.navigation.snapshot()
    catalog = c.series_catalog()
    labels = np.ones((3, 4, 5), dtype=np.float32)
    if problem == "probability": labels[1] = .75
    if problem == "nan": labels[1] = np.nan
    if problem == "empty": labels[:] = 0
    affine = np.eye(4)
    if problem == "no overlap": affine[0, 3] = 500
    scan = c.scan_import([write_nifti(tmp_path / "new.nii"), write_nifti(tmp_path / "seg.nii", labels, affine)])
    image, mask = scan.candidates
    choices = (ImportChoice(image.key, ImportRole.IGNORE if problem == "ignored target" else ImportRole.IMAGE),
               ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, problem != "not reviewed"))
    with pytest.raises(ValueError):
        c.prepare_import(scan, choices, replace_workspace=True)
    assert c.navigation.snapshot() == before
    assert c.series_catalog() == catalog
    assert not c.segmentation.maps()


def test_replace_clears_fusions_links_hidden_state_and_rejects_stale_drafts(tmp_path):
    ids = write_sync_pair(tmp_path / "dicom", enhanced_pet=True, pet_options={"frame_uid": generate_uid()})
    c = controller_for_pair(tmp_path / "dicom", ids)
    fusion = FusionWorkspace(c.imaging)
    fusion.select_sources(*ids)
    recipe = fusion.commit(description="Old fusion", confirmed=True)
    c.assign_series_to_cell(recipe.dataset_id, cell_id=3)
    c.set_slab(3, SlabSettings(SlabMode.MIP, 8))
    c.set_visible_cells((0,))
    c.set_scroll_sync_enabled(True)
    c.select_crosshair(0, 2, 2)
    scan = c.scan_import([write_nifti(tmp_path / "fresh.nii")])
    choices = (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE),)
    draft = c.prepare_import(scan, choices, replace_workspace=True)
    c.commit_import(draft)
    assert c.imaging.coordinate_link(*ids) is None
    assert c.imaging.fusion_descriptor(recipe.dataset_id) is None
    assert c.imaging.loaded_dataset(ids[0]) is None
    fresh = NavigationService(cell_count=c.navigation.cell_count)
    fresh.select_cell(0, reason="workspace replaced")
    assert c.navigation.snapshot() == fresh.snapshot()
    assert len(c.series_catalog()) == 1
    with pytest.raises(ValueError, match="Workspace changed"):
        c.commit_import(draft)


def test_bad_files_are_reported_and_explicitly_ignored_without_empty_reset(tmp_path):
    (tmp_path / "broken.nii").write_bytes(b"broken")
    (tmp_path / "notes.txt").write_text("not an image")
    scan = scan_paths([tmp_path])
    assert len(scan.issues) == 2 and not scan.candidates
    c = controller()
    with pytest.raises(ValueError, match="at least one"):
        c.prepare_import(scan, (), replace_workspace=True)


def test_nrrd_space_units_are_converted_even_when_reader_drops_metadata(tmp_path):
    path = tmp_path / "centimetres.nrrd"
    path.write_bytes(b'NRRD0004\ntype: short\ndimension: 3\nspace: left-posterior-superior\n'
        b'sizes: 2 2 2\nspace directions: (2,0,0) (0,3,0) (0,0,4)\n'
        b'space units: "cm" "cm" "cm"\nspace origin: (1,2,3)\nencoding: raw\nendian: little\n\n'
        + np.ones((2, 2, 2), dtype="<i2").tobytes())
    volume = load_file(path)[0]
    assert not volume.assumptions
    assert image_dataset(volume).mpr_geometry.patient_point(1, 1, 1) == (30, 50, 70)


def test_nrrd_segment_names_and_colors_are_retained(tmp_path):
    path = tmp_path / "named.seg.nrrd"
    source = sitk.GetImageFromArray(np.ones((3, 4, 5), dtype=np.uint8) * 9)
    source.SetMetaData("Segment0_LabelValue", "9")
    source.SetMetaData("Segment0_Name", "Named structure")
    source.SetMetaData("Segment0_Color", "0.2 0.4 1")
    sitk.WriteImage(source, str(path))
    labelmap, _ = import_labels(load_file(path)[0], "target", "reviewed")
    assert labelmap.labels[0].name == "Named structure"
    assert labelmap.labels[0].color == (51, 102, 255)


def test_detached_companion_change_produces_a_new_source_identity(tmp_path):
    path = tmp_path / "paired.mhd"
    source = sitk.GetImageFromArray(np.ones((3, 4, 5), dtype=np.uint8))
    sitk.WriteImage(source, str(path))
    first = load_file(path)[0]
    raw = tmp_path / "paired.raw"
    assert raw.exists()
    raw.write_bytes(np.full((3, 4, 5), 7, dtype=np.uint8).tobytes())
    second = load_file(path)[0]
    assert first.descriptor.dataset_id != second.descriptor.dataset_id
    assert np.all(second.pixels == 7)


def test_sheared_mask_can_be_sampled_on_reviewed_orthogonal_image(tmp_path):
    c = controller()
    affine = np.eye(4)
    affine[0, 2] = .25
    scan = c.scan_import([write_nifti(tmp_path / "image.nii"),
                         write_nifti(tmp_path / "mask.nii", np.ones((3, 4, 5), dtype=np.uint8), affine)])
    image, mask = scan.candidates
    prepared = c.prepare_import(scan, (ImportChoice(image.key, ImportRole.IMAGE),
        ImportChoice(mask.key, ImportRole.SEGMENTATION, image.key, True)), replace_workspace=True)
    c.commit_import(prepared)
    c.assign_series_to_cell(image.key, cell_id=0)
    assert "nearest-neighbour" in c.segmentation.maps()[0].association
    assert np.count_nonzero(c.viewport_frame(0).label_planes[0].values) > 0


def test_readding_same_mask_preserves_visibility_and_nonzero_label_ids(tmp_path):
    c = controller()
    values = np.ones((3, 4, 5), dtype=np.int16) * -3
    scan = c.scan_import([write_nifti(tmp_path / "labels.nii", values)])
    choices = (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION),)
    for attempt in range(2):
        c.commit_import(c.prepare_import(scan, choices, replace_workspace=False))
        identity = c.series_catalog()[0].dataset_id
        c.assign_series_to_cell(identity, cell_id=0)
        labelmap = c.segmentation.maps()[0]
        if attempt == 0:
            c.set_segment_visible(0, labelmap.segmentation_id, -3, False)
        else:
            assert not labelmap.labels[0].visible
    assert len(c.segmentation.maps()) == len(c.series_catalog()) == 1
    assert c.segmentation.maps()[0].labels[0].value == -3
    assert not c.segmentation.maps()[0].labels[0].visible


def test_2d_itk_image_does_not_invent_a_3d_patient_plane(tmp_path):
    path = tmp_path / "plane.mha"
    source = sitk.GetImageFromArray(np.arange(20, dtype=np.int16).reshape(4, 5))
    source.SetSpacing((2, 3))
    sitk.WriteImage(source, str(path))
    volume = load_file(path)[0]
    dataset = image_dataset(volume)
    assert dataset.shape == (1, 4, 5)
    assert dataset.mpr_geometry is None and not dataset.frame_geometries
    assert not volume.can_segment
