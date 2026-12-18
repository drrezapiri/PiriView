"""Patient-free tests of selective export through the current-project entry point."""
from dataclasses import replace
import json
from pathlib import Path
from threading import Event

import nibabel as nib
import numpy as np
import pytest

from piriview.project.exporting import available_image_ids, export_project_files
from piriview.project.sources import hash_file
from test_batch_inference import batch
from test_file_import import controller
from test_project import rich_workspace, reload_into, save


@pytest.fixture
def two_masks(rich_workspace):
    c, ids, recipe, view = rich_workspace
    shared, = c.segmentation.maps()
    # The second map has its own native grid, name and primary reference.
    affine = shared.affine.copy()
    affine[:3, 3] += affine[:3, 0]
    second = replace(shared, segmentation_id='seg:second', name=shared.name,
                     values=shared.values[:, :, 1:], affine=affine, target_dataset_id=ids[1], associations=None)
    c.segmentation.commit((second,), replace_workspace=False)
    return c, ids, recipe, view


def read_case(capture, destination, **options):
    root = export_project_files(capture, destination, **options) / 'case_001'
    manifest = json.loads((root/'case_manifest.json').read_text(encoding='utf-8'))
    paths = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    assert paths == {'case_manifest.json', *manifest['sha256']}
    for path, digest in manifest['sha256'].items():
        assert hash_file(root/path) == digest
    return root, manifest


@pytest.mark.parametrize('image_indices,mask_indices,binary', [
    (None,None,False), ((1,),(),False), ((),(0,),True), ((0,),(0,),False),
    ((1,),(0,),True), ((),(0,1),False), ((0,1),(1,),False)])
def test_native_subset_values_grid_and_manifest(two_masks, tmp_path, image_indices, mask_indices, binary):
    c, ids, _, view = two_masks
    capture = c.capture_project(view)
    masks = capture.masks
    image_ids = set(ids) if image_indices is None else {ids[i] for i in image_indices}
    mask_ids = {m.segmentation_id for m in masks} if mask_indices is None else {masks[i].segmentation_id for i in mask_indices}
    options = {} if image_indices is None else dict(image_ids=image_ids, segmentation_ids=mask_ids)
    root, records = read_case(capture, tmp_path/'export', binary_masks=binary, **options)
    assert (root/'images').is_dir() == bool(image_ids)
    assert (root/'segmentations').is_dir() == bool(mask_ids)
    assert records['schema_version'] == 1
    images = {v['dataset_id']: v['file'] for v in records['images']}
    assert set(images) == image_ids
    for identity, path in images.items():
        source = c.imaging.loaded_dataset(identity)
        np.testing.assert_array_equal(np.asarray(nib.load(root/path).dataobj).T, source.volume)
    assert len(records['segmentations']) == len(mask_ids)
    assert {v['segmentation_id'] for v in records['segmentations']} == mask_ids
    for row in records['segmentations']:
        mask = c.segmentation.get(row['segmentation_id'])
        nii = nib.load(root/row['file'])
        np.testing.assert_array_equal(np.asarray(nii.dataobj).T, mask.values)
        np.testing.assert_allclose(nii.affine, np.diag([-1.,-1.,1.,1.]) @ mask.affine, atol=1e-6)
        assert row['reference_dataset_id'] == mask.target_dataset_id
        assert row['reference_image'] == images.get(mask.target_dataset_id)
        assert row['reference_image_exported'] == (mask.target_dataset_id in images)
        assert row['associations'] == [dict(dataset_id=a.target_dataset_id, image=images.get(a.target_dataset_id),
            image_exported=a.target_dataset_id in images, label_values=list(a.label_values) if a.label_values else None)
            for a in mask.image_associations]
        assert len(row['binary_masks']) == (len(mask.labels) if binary else 0)
        for entry in row['binary_masks']:
            np.testing.assert_array_equal(np.asarray(nib.load(root/entry['file']).dataobj).T,
                                          mask.values == entry['source_label_value'])


def test_missing_source_and_stale_selections(two_masks, tmp_path):
    c, ids, fusion, view = two_masks
    capture = c.capture_project(view)
    Path(c.imaging.series_by_id(ids[0]).instances[0].path).unlink()
    assert available_image_ids(capture.imaging) == {ids[1]}
    mask = capture.masks[0]
    _, manifest = read_case(capture, tmp_path/'partial', image_ids={ids[1]}, segmentation_ids={mask.segmentation_id})
    assert manifest['segmentations'][0]['reference_image'] is None
    read_case(capture, tmp_path/'mask-only', image_ids=set(), segmentation_ids={mask.segmentation_id})
    for img, seg, error in [({ids[0]},set(),OSError), ({fusion.dataset_id},set(),ValueError),
                            (set(),{'removed'},ValueError), (set(),set(),ValueError)]:
        with pytest.raises(error):
            export_project_files(capture, tmp_path/'failed', image_ids=img, segmentation_ids=seg)
        assert not (tmp_path/'failed').exists()
    with pytest.raises(FileExistsError):
        export_project_files(capture, tmp_path/'partial', image_ids=set(), segmentation_ids={mask.segmentation_id})


def test_cancel_after_first_mask_and_mask_size_limit(two_masks, tmp_path, monkeypatch):
    from piriview.project import exporting, serializer
    c, _, _, view = two_masks
    capture = c.capture_project(view)
    write = exporting.export_labelmap
    cancel = Event()

    def interrupt(*args, **kwargs):
        result = write(*args, **kwargs)
        cancel.set()
        return result

    monkeypatch.setattr(exporting, 'export_labelmap', interrupt)
    with pytest.raises(ValueError, match='cancelled'):
        export_project_files(capture, tmp_path/'cancelled', image_ids=(), cancel=cancel)
    monkeypatch.setattr(serializer, 'MAX_MASK', 1)
    with pytest.raises(ValueError, match='exceeds allowed'):
        export_project_files(capture, tmp_path/'oversize', image_ids=())
    assert not any((tmp_path/p).exists() for p in ('cancelled','oversize'))
    assert not list(tmp_path.glob('.piriview-export-*'))


def test_reopened_project_and_unavailable_reference(two_masks, tmp_path):
    c, ids, _, view = two_masks
    dest = tmp_path/'workspace.piriview'
    save(c, dest, view)
    fresh = controller()
    reload_into(fresh, dest)
    capture = fresh.capture_project(view)
    for source in fresh.imaging.series_by_id(ids[0]).instances:
        Path(source.path).unlink()
    _, manifest = read_case(capture, tmp_path/'restored', image_ids=(), segmentation_ids={'seg:synthetic'})
    assert manifest['segmentations'][0]['reference_dataset_id'] == ids[0]
    assert len(manifest['segmentations'][0]['associations']) == 2


def test_changed_selected_nifti_refused(tmp_path):
    from piriview.core.workspace import WorkspacePresentation
    from test_file_import import open_images, write_nifti
    c = controller()
    source = write_nifti(tmp_path/'first.nii')
    open_images(c, (source,))
    capture = c.capture_project(WorkspacePresentation())
    write_nifti(source, np.full((3,4,5), 99, dtype=np.int16))
    with pytest.raises(ValueError, match='values or geometry differ'):
        export_project_files(capture, tmp_path/'changed')
    assert not (tmp_path/'changed').exists()


def test_selected_prediction_keeps_provenance_without_image(batch, tmp_path):
    from test_batch_inference import run, accept
    from test_project_case_export import capture_case
    c, cases, *_ = batch
    run(batch)
    accept(batch)
    capture = capture_case(c, cases[0])
    mask = next(m for m in capture.masks if m.prediction_provenance)
    _, manifest = read_case(capture, tmp_path/'prediction', image_ids=(), segmentation_ids={mask.segmentation_id})
    row, = manifest['segmentations']
    assert not row['reference_image_exported'] and not manifest['images']
    assert row['reference_dataset_id'] == mask.target_dataset_id
    assert row['prediction_provenance'] == json.loads(json.dumps(mask.prediction_provenance.to_dict()))


def test_source_changes_while_writing_subset(two_masks, tmp_path, monkeypatch):
    from piriview.project import exporting
    c, ids, _, view = two_masks
    capture = c.capture_project(view)
    original = exporting._write_scalar
    source = Path(c.imaging.series_by_id(ids[1]).instances[0].path)

    def write_then_change(*args):
        original(*args)
        with source.open('ab') as changed:
            changed.write(b'changed')
    monkeypatch.setattr(exporting, '_write_scalar', write_then_change)
    with pytest.raises(ValueError, match='changed during export'):
        export_project_files(capture, tmp_path/'stale', image_ids={ids[1]}, segmentation_ids=())
    assert not (tmp_path/'stale').exists()


def test_selected_lazy_dicom_is_decoded_on_its_own_grid(rich_workspace, tmp_path):
    c, ids, _, presentation = rich_workspace
    capture = c.capture_project(presentation)
    identity = ids[0]
    reference = c.imaging.loaded_dataset(identity)
    lazy = replace(capture, imaging=replace(capture.imaging,
        datasets=tuple(d for d in capture.imaging.datasets if d.dataset_id != identity)))
    root, manifest = read_case(lazy, tmp_path/'lazy', image_ids={identity}, segmentation_ids=())
    row, = manifest['images']
    native = nib.load(root/row['file'])
    np.testing.assert_array_equal(np.asarray(native.dataobj).T, reference.volume)
    np.testing.assert_allclose(native.affine, np.diag([-1.,-1.,1.,1.]) @ row['affine_lps_mm'], atol=1e-6)


@pytest.mark.parametrize('include_names', (True, False))
def test_named_roundtrip_through_review_and_project(two_masks, tmp_path, include_names):
    from piriview.app.import_session import ImportSession
    from piriview.app.importing import ImportRole

    c, ids, _, view = two_masks
    capture = c.capture_project(view)
    original = capture.masks[0]
    labels = (replace(original.labels[0], name='Lumière aortique', color=(0, 1, 0), locked=True),
              replace(original.labels[1], name='血栓'))
    mask = replace(original, name='Aorta – Ø', labels=labels, associations=(original.image_associations[1],))
    root, manifest = read_case(replace(capture, masks=(mask,)), tmp_path/'export', image_ids=(),
                               binary_masks=True, include_names=include_names)
    row, = manifest['segmentations']
    sidecar = json.loads((root/row['labels_file']).read_text(encoding='utf-8'))
    expected_name = mask.name if include_names else 'Segmentation 1'
    expected_labels = [label.name if include_names else f'Segment {label.value}' for label in labels]
    stem = expected_name if include_names else 'segmentation_001'
    assert row['file'] == f'segmentations/{stem}.nii.gz'
    assert row['labels_file'] == f'segmentations/{stem}_labels.json'
    assert expected_name == row['name'] == sidecar['segmentation_name']
    assert row['segmentation_id'] == sidecar['source_segmentation_id'] == mask.segmentation_id
    assert row['reference_dataset_id'] == sidecar['reference_dataset_id'] == ids[0]
    assert row['reference_image'] is None
    assert sidecar['source_associations'] == [dict(dataset_id=ids[1], label_values=[7, 12])]
    assert row['associations'] == [dict(dataset_id=ids[1], label_values=[7, 12], image=None, image_exported=False)]
    assert [record['name'] for record in row['labels']] == expected_labels
    for label, name, entry in zip(labels, expected_labels, row['binary_masks'], strict=True):
        binary = f'{stem} - {name}' if include_names else f'{stem}_label_{label.value}'
        assert entry['file'] == f'segmentations/{binary}.nii.gz'
        assert entry['labels_file'] == f'segmentations/{binary}_labels.json'
        assert sidecar['labels'][str(label.value)] == name
        info = json.loads((root/entry['labels_file']).read_text(encoding='utf-8'))
        assert info['labels'] == {'1': name} and info['segmentation_name'] == expected_name
        assert info['segments'][0]['label_id'] == entry['source_label_id'] == label.label_id
        assert info['source_label_value'] == entry['source_label_value'] == label.value
        assert info['source_segmentation_id'] == mask.segmentation_id
        assert info['source_associations'] == sidecar['source_associations']
    if not include_names:
        for path in root.rglob('*'):
            content = json.dumps(json.loads(path.read_text(encoding='utf-8')), ensure_ascii=False) if path.suffix == '.json' else ''
            assert all(name not in content + path.name for name in (mask.name, *(label.name for label in labels)))

    fresh = controller()
    scan = fresh.scan_import([root/row['file'], root/row['labels_file']])
    candidate, = scan.candidates
    session = ImportSession(fresh.imaging, scan)
    assert session.choice(candidate.key).role == ImportRole.SEGMENTATION
    session.set_target(candidate.key, '')
    fresh.commit_import(fresh.prepare_import(scan, session.choices(reviewed=True), replace_workspace=True))
    saved = tmp_path/'reopened.piriview'
    save(fresh, saved)
    restored = controller()
    reload_into(restored, saved)
    for workspace in (fresh, restored):
        imported, = workspace.segmentation.maps()
        assert imported.name == expected_name
        assert workspace.imaging.series_by_id(imported.target_dataset_id).description == expected_name
        assert imported.native_view_id == imported.target_dataset_id
        assert [item.name for item in imported.labels] == expected_labels
        assert [(v.value, v.label_id, v.color, v.visible, v.locked) for v in imported.labels] == [
            (v.value, v.label_id, v.color, v.visible, v.locked) for v in labels]
        np.testing.assert_array_equal(imported.values, mask.values)
        np.testing.assert_allclose(imported.affine, mask.affine, rtol=0, atol=1e-6)


@pytest.mark.parametrize('title,expected', [
    ('  日本語 – Ø. ', '日本語 – Ø'), ('C:\\dir/../CT:phase?', 'C_dir_.._CT_phase_'),
    ('Lumière\x00\r\n*?<>|"/A', 'Lumière_A'), ('con .report', '_con .report'),
    ('LpT²', '_LpT²'), ('AUX.nii.gz', '_AUX'), ('CONOUT$', '_CONOUT$'),
    ('....', 'image_001'), ('<>|', 'image_001'), ('', 'image_001'),
    ('CON' + ' '*130 + 'X', '_CON'),
])
def test_portable_export_stems(title, expected):
    from piriview.project.export_names import ExportNames
    assert ExportNames().reserve(title, 'image_001') == expected


def test_long_unicode_and_normalization_collisions():
    from piriview.project.export_names import ExportNames
    names = ExportNames()
    title = '臓🫀' * 150
    stems = [names.reserve(name, 'fallback') for name in (title, title, 'Aorté', 'AORTÉ', 'Aorté_2')]
    assert stems[0].startswith('臓🫀') and stems[1].endswith('_2')
    assert all(len(v.encode('utf-8')) <= 120 for v in stems)
    assert stems[2:] == ['Aorté', 'AORTÉ_2', 'Aorté_2_2']
    assert '血栓' in names.binary(stems[0], '血栓', 7)


def test_duplicate_series_titles_reimport_with_verified_manifest(tmp_path):
    from piriview.core.workspace import WorkspacePresentation
    from piriview.imaging.file_loader import load_file
    from test_file_import import open_images, write_nifti
    c = controller()
    for i in range(2):
        folder = tmp_path/str(i)
        folder.mkdir()
        source = write_nifti(folder/'CT Artérielle.nii', np.full((3, 4, 5), i + 1, dtype=np.int16))
        open_images(c, [source])
    capture = c.capture_project(WorkspacePresentation())
    for enabled in (True, False):
        root, manifest = read_case(capture, tmp_path/str(enabled), include_names=enabled)
        paths = [r['file'] for r in manifest['images']]
        assert paths == (['images/CT Artérielle.nii.gz', 'images/CT Artérielle_2.nii.gz'] if enabled
                         else ['images/image_001.nii.gz', 'images/image_002.nii.gz'])
        assert not (root/'segmentations').exists()
        for row in manifest['images']:
            volume, = load_file(root/row['file'])
            assert volume.export_metadata is not None
            source = c.imaging.loaded_dataset(row['dataset_id'])
            assert row['name'] == (source.description if enabled else f'Image {paths.index(row["file"])+1}')
            np.testing.assert_array_equal(volume.pixels, source.volume)
            np.testing.assert_allclose(volume.affine, row['affine_lps_mm'])
        if not enabled:
            assert 'Artérielle' not in json.dumps(manifest, ensure_ascii=False)


def test_binary_and_multiclass_names_share_one_collision_namespace(two_masks, tmp_path):
    c, ids, _, view = two_masks
    capture = c.capture_project(view)
    first, second = capture.masks
    labels = tuple(replace(label, name='血栓') for label in first.labels)
    masks = (replace(first, name='Aorta', labels=labels), replace(second, name='Aorta - 血栓'),
             replace(second, name='aorta', segmentation_id='seg:third'),
             replace(second, name='', segmentation_id='seg:untitled'))
    root, manifest = read_case(replace(capture, masks=masks), tmp_path/'mixed', include_names=True,
                               image_ids={ids[1]}, binary_masks=True)
    first_row, other, duplicate, blank = manifest['segmentations']
    assert [Path(row['file']).name for row in (first_row, other, duplicate, blank)] == [
        'Aorta.nii.gz', 'Aorta - 血栓.nii.gz', 'aorta_2.nii.gz', 'segmentation_004.nii.gz']
    assert [Path(row['file']).name for row in first_row['binary_masks']] == [
        'Aorta - 血栓_2.nii.gz', 'Aorta - 血栓_3.nii.gz']
    image, = manifest['images']
    assert first_row['reference_image'] is None
    assert other['reference_image'] == first_row['associations'][1]['image'] == image['file']
    for item, row in zip(masks, manifest['segmentations'], strict=True):
        assert row['segmentation_id'] == item.segmentation_id
        for record in [row, *row['binary_masks']]:
            assert record['labels_file'] == record['file'][:-7] + '_labels.json'
            metadata = json.loads((root/record['labels_file']).read_text(encoding='utf-8'))
            assert metadata['segmentation_name'] == item.name
            values = np.asarray(nib.load(root/record['file']).dataobj).T
            np.testing.assert_array_equal(values, item.values if record is row else item.values == record['source_label_value'])
    from piriview.segmentation.label_metadata import read_label_metadata
    blank_metadata = read_label_metadata(root/blank['file'])
    assert blank_metadata.native and not blank_metadata.warnings
    assert set(blank_metadata.identities.values()) == {label.label_id for label in second.labels}


def test_unsafe_and_long_titles_only_change_the_artifact_stem(two_masks, tmp_path):
    from piriview.imaging.file_loader import load_file
    from piriview.segmentation.service import import_labels

    c, _, _, view = two_masks
    capture = c.capture_project(view)
    first, second = capture.masks
    title = '../Aorte:血管/' + '🫀' * 80 + ' .'
    masks = (replace(first, name='LPT¹'), replace(second, name=title))
    root, manifest = read_case(replace(capture, masks=masks), tmp_path/'safe', image_ids=(),
                               include_names=True, binary_masks=True)
    assert manifest['segmentations'][0]['file'] == 'segmentations/_LPT¹.nii.gz'
    for mask, row in zip(masks, manifest['segmentations'], strict=True):
        path = root/row['file']
        assert path.parent == root/'segmentations'
        assert len(path.name[:-7].encode('utf-8')) <= 120
        volume, = load_file(path)
        restored, warnings = import_labels(volume, mask.target_dataset_id, mask.association)
        assert not warnings
        assert restored.name == row['name'] == mask.name
        assert [v.name for v in restored.labels] == [v.name for v in mask.labels]
        np.testing.assert_array_equal(restored.values, mask.values)
        np.testing.assert_allclose(restored.affine, mask.affine)
