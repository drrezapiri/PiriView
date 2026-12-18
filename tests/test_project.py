"""Real source round trips and transaction failure tests for full workspaces."""
from copy import deepcopy
from dataclasses import replace
import io
import json
import shutil
from types import SimpleNamespace
import zipfile
import numpy as np
import pytest
from pydicom.uid import generate_uid
from piriview.app.importing import ImportChoice, ImportRole
from piriview.core.display import PetColormap
from piriview.core.fusion import FusionDisplay
from piriview.core.slab import SlabMode, SlabSettings
from piriview.core.workspace import WorkspacePresentation
from piriview.fusion.workspace import FusionWorkspace
from piriview.project import ProjectDocument, ProjectSerializer
from piriview.project.sources import SourceResolver
from piriview.segmentation.models import LabelMap, SegmentAssociation, SegmentLabel
from sync_fixtures import write_sync_pair
from test_file_import import controller, open_images, write_nifti
from test_pet_ct_sync_integration import controller_for_pair


def test_serializer_manifest_limit_is_128_mib():
    from piriview.project import serializer
    assert serializer.MAX_MANIFEST == 128 * 1024**2


@pytest.mark.parametrize(('limit_name', 'limit', 'masks', 'message'), (
    ('MAX_MANIFEST', 1, (), r'manifest size 2 bytes exceeds allowed 1 bytes'),
    ('MAX_COUNT', 0, (np.zeros(1, dtype=np.uint8),), r'mask count 1 exceeds allowed 0'),
    ('MAX_MASK', 0, (np.zeros(1, dtype=np.uint8),), r'mask 0 size 1 bytes exceeds allowed 0 bytes'),
    ('MAX_MASKS', 1, (np.zeros(1, dtype=np.uint8), np.zeros(1, dtype=np.uint8)),
     r'total mask size 2 bytes exceeds allowed 1 bytes'),
))
def test_serializer_save_reports_the_specific_exceeded_limit(tmp_path, monkeypatch,
                                                              limit_name, limit, masks, message):
    from piriview.project import serializer
    monkeypatch.setattr(serializer, limit_name, limit)
    monkeypatch.setattr(serializer, 'to_manifest', lambda project, **kwargs: {})
    from piriview.quantification.history import AnalysisArchive
    project = SimpleNamespace(sources=(), analyses=AnalysisArchive(), masks=tuple(SimpleNamespace(
        values=value, labels=(), segmentation_id="mask", prediction_provenance=None) for value in masks))
    with pytest.raises(ValueError, match=message):
        serializer.ProjectSerializer.save(project, tmp_path / 'case.piriview')


def save(c, path, presentation=None):
    c.save_project(c.capture_project(presentation or WorkspacePresentation()), path)
    return c.read_project(path)


def reload_into(c, path, document=None, resolver=None):
    if document is None:
        document, resolver = c.read_project(path)
    prepared = c.prepare_project(document, resolver)
    c.commit_project(prepared, path, c.project_stamp())
    return prepared


@pytest.fixture
def rich_workspace(tmp_path):
    original = tmp_path / 'images'
    original.mkdir()
    ids = write_sync_pair(original, enhanced_pet=True, pet_options={'frame_uid': generate_uid()})
    c = controller_for_pair(original, ids, cells=4)
    w = FusionWorkspace(c.imaging)
    w.select_sources(*ids)
    w.adjust_alignment((.2, -.1, .3), (0, 0, 2))
    recipe = w.commit(description='Saved fusion', confirmed=True)
    c.assign_series_to_cell(recipe.dataset_id, cell_id=2)
    c.assign_series_to_cell(ids[0], cell_id=3)
    c.set_scroll_sync_member(2, True)
    c.set_scroll_sync_member(3, True)
    c.set_orientation(3, 'coronal')
    c.set_slice(3, 3)
    c.set_orientation(3, 'sagittal')
    c.set_slice(3, 4)
    c.apply_ct_window_preset(0, 'Lung')
    c.set_pet_colormap(1, PetColormap.GRAYSCALE)
    c.set_pet_display_range(2, .2, 7)
    c.set_fusion_display(2, FusionDisplay(.7, True, .27, False))
    c.set_slab(2, SlabSettings(SlabMode.MIP, 17.5))
    c.change_view(2, 'zoom', steps=3)
    c.change_view(2, 'pan', x=.2, y=-.1)
    c.select_crosshair(0, 4, 4)
    data = c.imaging.loaded_dataset(ids[0])
    values = np.zeros(data.shape, dtype=np.int16)
    values[:, 2:4, 2:4] = 7
    values[:, 5:6, 5:6] = 12
    g = data.mpr_geometry
    affine = np.eye(4)
    affine[:3, :3] = np.array([g.column_step, g.row_step, g.slice_step]).T
    affine[:3, 3] = g.origin
    mask = LabelMap('seg:synthetic', str(tmp_path/'no-longer-present-mask.nii'), 'Shared labels', values, affine,
        ids[0], (SegmentLabel(7, 'First', (12, 140, 220), False), SegmentLabel(12, 'Second', (250, 80, 15))),
        'Reviewed source grid', .63, (SegmentAssociation(ids[0], (7,)), SegmentAssociation(ids[1], (7, 12))))
    c.segmentation.commit((mask,), replace_workspace=True)
    c.select_cell(2)
    c.set_visible_cells((2,))
    presentation = WorkspacePresentation(layout='1×1', maximized_cell_id=2, restore_layout='1+2',
        palette='fusion', tool='crosshair', locator_planes=True, selected_series_id=recipe.dataset_id,
        dividers={'1+2': ((200, 400), (430, 320))}, palette_scrolls={'fusion': (0, 80)})
    return c, ids, recipe, presentation


def test_full_workspace_roundtrip_preserves_sources_masks_relationships_and_hidden_cells(rich_workspace, tmp_path):
    c, ids, recipe, ui = rich_workspace
    expected_nav = c.navigation.workspace_snapshot()
    expected_pixels = c.viewport_frame(2).overlay_pixels.copy()
    path = tmp_path/'session.piriview'
    document, resolver = save(c, path, ui)
    assert len(document.sources) > 1 and len(document.masks) == 1
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {'manifest.json', 'masks/0.npy'}
    restored = controller()
    owners = (restored.imaging, restored.navigation, restored.segmentation)
    prefs = restored.user_preferences()
    events = []
    restored.subscribe(events.append)
    prepared = reload_into(restored, path, document, resolver)
    assert owners == (restored.imaging, restored.navigation, restored.segmentation)
    assert restored.user_preferences() == prefs
    assert [e.topic for e in events] == ['project_loaded']
    assert restored.navigation.workspace_snapshot() == expected_nav
    assert prepared.presentation.to_dict() == document.ui_state.to_dict()
    assert restored.imaging.coordinate_link(*ids) == c.imaging.coordinate_link(*ids)
    np.testing.assert_allclose(restored.viewport_frame(2).overlay_pixels, expected_pixels, equal_nan=True)
    old, new = c.segmentation.maps()[0], restored.segmentation.maps()[0]
    assert new.labels == old.labels and new.image_associations == old.image_associations and new.opacity == old.opacity
    np.testing.assert_array_equal(new.values, old.values)
    np.testing.assert_array_equal(new.affine, old.affine)
    assert not new.values.flags.writeable
    # Saved hidden cells and intended membership become functional on restoration.
    restored.set_visible_cells((0, 1, 2, 3))
    restored.set_slice(0, 6)
    assert restored.navigation.state(1).slice_index != expected_nav['cells'][1]['context']['slice']
    assert restored.navigation.slab_settings(2) == SlabSettings(SlabMode.MIP, 17.5)
    assert restored.navigation.fusion_display(2).curtain_position == .27


def test_file_components_and_native_mask_survive_moving_sources_and_deleting_mask_file(tmp_path):
    c = controller()
    image = write_nifti(tmp_path/'image.nii', np.arange(120, dtype=np.int16).reshape(3,4,5,2))
    opened = open_images(c, [image])
    labels = np.ones((3,4,5), dtype=np.int16)*4
    mask_path = write_nifti(tmp_path/'labels.nii', labels)
    scan = c.scan_import([mask_path])
    prepared = c.prepare_import(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, reviewed=True),), replace_workspace=False)
    c.commit_import(prepared)
    for i, d in enumerate(c.series_catalog()):
        c.assign_series_to_cell(d.dataset_id, cell_id=i)
    path = tmp_path/'session.piriview'
    document, resolver = save(c, path)
    mask_path.unlink()
    relocated = tmp_path/'renamed.nii'
    image.rename(relocated)
    assert resolver.resolve()
    resolver.locate(document.sources[0].key, relocated)
    restored = controller()
    reload_into(restored, path, document, resolver)
    assert [d.dataset_id for d in restored.series_catalog()] == [d.dataset_id for d in c.series_catalog()]
    assert restored.series_catalog()[0].source_path == str(relocated)
    assert len(restored.segmentation.maps()) == 1
    for cell in range(3):
        np.testing.assert_array_equal(restored.viewport_frame(cell).pixels, c.viewport_frame(cell).pixels)
    assert restored.viewport_frame(2).image_kind.value == 'Segmentation only'


def test_relative_move_folder_recovery_and_wrong_file_rejection(rich_workspace, tmp_path):
    c, _, _, ui = rich_workspace
    path = tmp_path/'session.piriview'
    save(c, path, ui)
    moved = tmp_path/'moved'
    moved.mkdir()
    path.rename(moved/path.name)
    shutil.move(str(tmp_path/'images'), str(moved/'images'))
    document, resolver = c.read_project(moved/path.name)
    assert not resolver.unresolved()  # relative path retains layout
    shuffled = tmp_path/'elsewhere'
    shutil.move(str(moved/'images'), str(shuffled))
    assert resolver.resolve()
    fake = tmp_path/'wrong.dcm'
    fake.write_bytes(b'x' * document.sources[0].size)
    with pytest.raises(ValueError, match='identity'):
        resolver.locate(document.sources[0].key, fake)
    assert not resolver.search_folder(shuffled)
    restored = controller()
    reload_into(restored, moved/path.name, document, resolver)
    assert restored.navigation.workspace_snapshot() == c.navigation.workspace_snapshot()


def test_atomic_save_failure_keeps_previous_archive(tmp_path, monkeypatch):
    from piriview.project import serializer
    c = controller()
    path = tmp_path/'session.piriview'
    save(c, path)
    before = path.read_bytes()
    def fail(*args):
        raise OSError('disk error')
    monkeypatch.setattr(serializer.os, 'replace', fail)
    with pytest.raises(OSError, match='disk error'):
        save(c, path)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob('.piriview-*.tmp'))


@pytest.mark.parametrize('damage', ['unknown_series', 'slice_memory', 'modality', 'visibility', 'link_frame', 'mask_target', 'future_field'])
def test_invalid_workspace_preparation_leaves_live_state_untouched(rich_workspace, tmp_path, damage):
    c, _, _, ui = rich_workspace
    path = tmp_path/'session.piriview'
    document, resolver = save(c, path, ui)
    nav = deepcopy(document.navigation)
    links, masks = document.links, document.masks
    context = nav['cells'][0]['context']
    if damage == 'unknown_series': context['dataset_id'] = 'absent'
    elif damage == 'slice_memory': context['orientation_indices']['coronal'] = 9999
    elif damage == 'modality': context['modality'] = 'PT'
    elif damage == 'visibility': nav['visible'] = [0]
    elif damage == 'link_frame': links = (replace(links[0], first_frame_uid='different'),)
    elif damage == 'mask_target': masks = (replace(masks[0], target_dataset_id='absent'),)
    else: context['future_measurements'] = [1]
    damaged = replace(document, navigation=nav, links=links, masks=masks)
    before = c.project_stamp()
    with pytest.raises(ValueError):
        c.prepare_project(damaged, resolver)
    assert c.project_stamp() == before


def test_stale_prepared_load_and_changed_source_are_rejected(tmp_path):
    c = controller()
    image = write_nifti(tmp_path/'image.nii')
    d = open_images(c, [image]).descriptors[0]
    c.assign_series_to_cell(d.dataset_id, cell_id=0)
    path = tmp_path/'session.piriview'
    document, resolver = save(c, path)
    stamp = c.project_stamp()
    prepared = c.prepare_project(document, resolver)
    c.set_slice(0, 0)
    before = c.project_stamp()
    with pytest.raises(ValueError, match='changed'):
        c.commit_project(prepared, path, stamp)
    assert c.project_stamp() == before
    write_nifti(image, np.ones((3,4,5), dtype=np.int16))
    with pytest.raises(ValueError, match='Locate'):
        c.prepare_project(document, resolver)
    assert c.project_stamp() == before


def rewrite_archive(path, edit, extra=None):
    with zipfile.ZipFile(path) as archive:
        contents = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(contents['manifest.json'])
    edit(manifest)
    contents['manifest.json'] = json.dumps(manifest).encode()
    if extra: contents.update(extra)
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in contents.items(): archive.writestr(name, data)


@pytest.mark.parametrize('damage', ['future', 'mask_hash', 'mask_shape', 'extra_member', 'pickle'])
def test_archive_corruption_and_unsupported_data_are_rejected(rich_workspace, tmp_path, damage):
    c, _, _, ui = rich_workspace
    path = tmp_path/'session.piriview'
    save(c, path, ui)
    def edit(m):
        if damage == 'future': m['project_format_version'] = 999
        elif damage == 'mask_hash': m['masks'][0]['sha256'] = '0'*64
        elif damage == 'mask_shape': m['masks'][0]['shape'] = [999999,999999,999999]
    extra = None
    if damage == 'extra_member': extra = {'../outside.txt': b'no'}
    if damage == 'pickle':
        buffer = io.BytesIO()
        np.save(buffer, np.array([[[{}]]], dtype=object))
        extra = {'masks/0.npy': buffer.getvalue()}
    rewrite_archive(path, edit, extra)
    with pytest.raises(ValueError): ProjectSerializer.load(path)


def test_legacy_internal_json_is_explicitly_rejected(tmp_path):
    path = tmp_path/'old.json'
    path.write_text('{"project_format_version": 1, "datasets": []}')
    with pytest.raises(ValueError, match='skeleton'):
        ProjectSerializer.load(path)


def test_changed_original_blocks_save_without_overwriting_previous_project(tmp_path):
    c = controller()
    image = write_nifti(tmp_path/'image.nii')
    open_images(c, [image])
    path = tmp_path/'saved.piriview'
    save(c, path)
    before = path.read_bytes()
    write_nifti(image, np.zeros((3,4,5), dtype=np.int16))
    with pytest.raises(ValueError, match='values or geometry'):
        save(c, path)
    assert path.read_bytes() == before


def test_unassigned_dicom_catalog_remains_lazy_after_project_load(tmp_path):
    from piriview.imaging.service import ImagingService
    ids = write_sync_pair(tmp_path)
    imaging = ImagingService()
    imaging.discover_dicom_folder(tmp_path)
    c = controller()
    c.imaging = imaging
    path = tmp_path/'saved.piriview'
    save(c, path)
    restored = controller()
    reload_into(restored, path)
    assert {d.dataset_id for d in restored.series_catalog()} == set(ids)
    assert all(restored.imaging.loaded_dataset(d) is None for d in ids)
    restored.assign_series_to_cell(ids[0], cell_id=0)
    assert restored.viewport_frame(0) is not None


def test_rgb_roundtrip_and_detached_volume_companion_validation(tmp_path):
    from PIL import Image
    import SimpleITK as sitk
    rgb = tmp_path/'color.png'
    values = np.arange(60, dtype=np.uint8).reshape(4,5,3)
    Image.fromarray(values).save(rgb)
    header = tmp_path/'volume.mhd'
    sitk.WriteImage(sitk.GetImageFromArray(np.arange(60, dtype=np.int16).reshape(3,4,5)), str(header))
    c = controller()
    records = open_images(c, [rgb, header]).descriptors
    for i, record in enumerate(records):
        c.assign_series_to_cell(record.dataset_id, cell_id=i)
    path = tmp_path/'saved.piriview'
    document, resolver = save(c, path)
    restored = controller()
    reload_into(restored, path, document, resolver)
    np.testing.assert_array_equal(restored.viewport_frame(0).color_pixels, values)
    raw = tmp_path/'volume.raw'
    raw.write_bytes(b'\x00' * raw.stat().st_size)
    assert not resolver.resolve()  # header identity is unchanged
    before = restored.project_stamp()
    with pytest.raises(ValueError, match='values or geometry'):
        restored.prepare_project(document, resolver)
    assert restored.project_stamp() == before
