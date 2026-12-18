from dataclasses import replace
import json

import numpy as np
import pytest

from piriview.app.batch_structure import BatchStructureDraft
from piriview.app.importing import ImportChoice, ImportRole
from piriview.batch.models import SCHEMA_VERSION, decode, encode
from piriview.batch.storage import BatchStore
from piriview.core.workspace import WorkspacePresentation
from test_batch import setup_batch, register
from test_file_import import controller, write_nifti
from test_fusion import fusion_pair
from piriview.fusion.workspace import FusionWorkspace
from piriview.imaging.workspace import ImagingWorkspace
from piriview.navigation.service import NavigationService
from piriview.segmentation.models import SegmentAssociation
from piriview.batch.models import Definition, Member, definition_digest
from piriview.core.provenance import Attribution, UserIdentity
from uuid import uuid4
from piriview.quantification.history import AnalysisArchive, RetainedAnalysis
from test_statistics_service import service as statistics_service, request as statistics_request, drain, USER


def mask_scan(c, tmp_path, name='mask', value=1, affine=None):
    return c.scan_import([write_nifti(tmp_path / (name + '.nii'),
        np.full((3, 4, 5), value, dtype=np.uint8), affine=affine)])


def independent(c, tmp_path):
    scan = mask_scan(c, tmp_path)
    isolated = controller()
    isolated.commit_import(isolated.prepare_import(scan,
        (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),),
        replace_workspace=True))
    return c.batch.store.write_case(isolated.capture_project(WorkspacePresentation()),
        user=c.current_user, name='Standalone', channels={})


def test_add_image_preserves_native_geometry_and_historical_binding_snapshot(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case = independent(c, tmp_path)
    before, _ = c.batch.store.read_case(case.case_id)
    draft = BatchStructureDraft(c.batch, case.case_id)
    scan = c.scan_import([write_nifti(tmp_path / 'image.nii')])
    draft.add_image(scan, (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE, reviewed=True),))
    updated, = draft.commit()
    assert updated.status == 'Saved' and len(updated.checkpoints) == 2
    assert updated.checkpoints[0].bindings == ()
    assert updated.current.bindings == updated.bindings
    old, resolver = c.batch.store.read_checkpoint(case.case_id, case.current.file_id)
    c.prepare_project(old, resolver)
    assert len(old.series) == 1 and not case.bindings
    after, resolver = c.batch.store.read_case(case.case_id)
    c.prepare_project(after, resolver)
    for first, second in zip(before.masks, after.masks):
        np.testing.assert_array_equal(first.values, second.values)
        np.testing.assert_array_equal(first.affine, second.affine)
        assert first.geometry_provenance == second.geometry_provenance
        assert second.target_dataset_id == updated.bindings[0].dataset_id
    reviewer = UserIdentity('local:structure-reviewer', 'Reviewer')
    c.batch.store.update_members((Member(reviewer, ('reviewer',)),))
    c.batch.store.assign_cases((case.case_id,), reviewer_id=reviewer.user_id)
    unchanged = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='permission denied: admin'):
        c.batch.store.restore_checkpoint(case.case_id, case.current.file_id, user=reviewer)
    assert c.batch.store.path.read_bytes() == unchanged
    restored = c.batch.store.restore_checkpoint(case.case_id, case.current.file_id, user=c.current_user)
    assert restored.bindings == () and len(restored.checkpoints) == 3
    assert decode(encode(c.batch.store.catalogue)) == c.batch.store.catalogue


def test_add_segmentations_and_replace_preserve_separate_ids_and_history(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case = register(c, tmp_path, 0)
    scan = c.scan_import([write_nifti(tmp_path / f'mask{i}.nii', np.full((3, 4, 5), i, np.uint8))
                          for i in (1, 2)])
    draft = BatchStructureDraft(c.batch, case.case_id)
    draft.add_segmentations(scan, tuple(ImportChoice(s.key, ImportRole.SEGMENTATION,
        case.bindings[0].dataset_id, True) for s in scan.candidates))
    added, = draft.commit()
    assert len(added.segmentation_ids) == 2
    c.batch.store.review_case(case.case_id, 'finalized', c.current_user)
    replacement = mask_scan(c, tmp_path, 'replacement', 3)
    draft = BatchStructureDraft(c.batch, case.case_id)
    draft.add_segmentations(replacement, (ImportChoice(replacement.candidates[0].key,
        ImportRole.SEGMENTATION, case.bindings[0].dataset_id, True),), replace_id=added.segmentation_ids[0])
    changed, = draft.commit()
    assert changed.status == 'Saved' and changed.segmentation_ids == added.segmentation_ids
    current, _ = c.batch.store.read_case(case.case_id)
    historical, _ = c.batch.store.read_checkpoint(case.case_id, added.current.file_id)
    assert np.all(current.masks[0].values == 3)
    assert np.all(historical.masks[0].values == 1)
    np.testing.assert_array_equal(current.masks[1].values, historical.masks[1].values)


def test_add_image_failure_and_stale_draft_leave_case_unchanged(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case = independent(c, tmp_path)
    raw = c.batch.store.path.read_bytes()
    draft = BatchStructureDraft(c.batch, case.case_id)
    affine = np.eye(4); affine[0, 3] = 9999
    scan = c.scan_import([write_nifti(tmp_path / 'far.nii', affine=affine)])
    with pytest.raises(ValueError, match='geometry|overlap'):
        draft.add_image(scan, (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE, reviewed=True),))
    assert c.batch.store.path.read_bytes() == raw
    draft = BatchStructureDraft(c.batch, case.case_id)
    scan = mask_scan(c, tmp_path, 'extra', 2)
    draft.add_segmentations(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),))
    other = BatchStructureDraft(c.batch, case.case_id)
    other.add_segmentations(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),))
    other.commit()
    raw = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Case changed'):
        draft.commit()
    assert c.batch.store.path.read_bytes() == raw


def test_schema_four_binding_migration_is_read_only_until_explicit_write(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case = register(c, tmp_path, 0)
    raw = json.loads(encode(c.batch.store.catalogue))
    raw['schema_version'] = 4
    for checkpoint in raw['cases'][0]['checkpoints']:
        checkpoint.pop('bindings')
    path = c.batch.store.path
    path.write_text(json.dumps(raw))
    original = path.read_bytes()
    store = BatchStore.open(path, user=c.current_user)
    assert path.read_bytes() == original
    assert store.catalogue.cases[0].current.bindings == case.bindings
    document, resolver = store.read_checkpoint(case.case_id, case.current.file_id)
    c.prepare_project(document, resolver)
    store.update_case(case.case_id, name='Renamed', patient_id='')
    assert json.loads(path.read_bytes())['schema_version'] == SCHEMA_VERSION
    assert any(p.read_bytes() == original for p in path.parent.glob('*.bak*'))


def test_add_image_checks_every_mask_and_failed_replacement_retains_revision(tmp_path, monkeypatch):
    c = setup_batch(tmp_path, labels=())
    case = independent(c, tmp_path)
    affine = np.eye(4); affine[0, 3] = 9999
    scan = mask_scan(c, tmp_path, 'far-mask', 2, affine)
    draft = BatchStructureDraft(c.batch, case.case_id)
    draft.add_segmentations(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),))
    case, = draft.commit()
    before = c.batch.store.path.read_bytes()
    draft = BatchStructureDraft(c.batch, case.case_id)
    scan = c.scan_import([write_nifti(tmp_path / 'image.nii')])
    with pytest.raises(ValueError, match='geometry|overlap'):
        draft.add_image(scan, (ImportChoice(scan.candidates[0].key, ImportRole.IMAGE, reviewed=True),))
    assert c.batch.store.path.read_bytes() == before
    draft = BatchStructureDraft(c.batch, case.case_id)
    scan = mask_scan(c, tmp_path, 'replacement', 3)
    draft.add_segmentations(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),),
                            replace_id=case.segmentation_ids[0])
    def fail(*_): raise OSError('disk full')
    monkeypatch.setattr('piriview.batch.storage.atomic_write', fail)
    with pytest.raises(OSError, match='disk full'):
        draft.commit()
    assert c.batch.store.path.read_bytes() == before
    assert c.batch.store.catalogue.case(case.case_id).current == case.current


def test_segmentation_only_replacement_keeps_stable_native_canvas(tmp_path):
    c = setup_batch(tmp_path, labels=())
    case = independent(c, tmp_path)
    draft = BatchStructureDraft(c.batch, case.case_id)
    scan = mask_scan(c, tmp_path, 'replacement', 2)
    draft.add_segmentations(scan, (ImportChoice(scan.candidates[0].key, ImportRole.SEGMENTATION, '', True),),
                            replace_id=case.segmentation_ids[0])
    updated, = draft.commit()
    document, resolver = c.batch.store.read_case(case.case_id)
    c.prepare_project(document, resolver)
    assert updated.segmentation_ids == case.segmentation_ids
    assert document.masks[0].target_dataset_id == document.masks[0].native_view_id
    assert np.all(document.masks[0].values == 2)


def test_duplicate_display_names_allowed_but_exact_sources_not(tmp_path):
    c = setup_batch(tmp_path, labels=())
    first, second = (register(c, tmp_path, i) for i in (0, 1))
    c.batch.store.update_case(second.case_id, name=first.name, patient_id='')
    assert c.batch.store.catalogue.cases[0].name == c.batch.store.catalogue.cases[1].name


def fused_case(c, ids, tmp_path):
    definition = Definition(uuid4().hex, 'Structure test', Attribution.capture(c.current_user), required_channels=('image',))
    c.batch.attach(c.batch.create(tmp_path / 'fusion.piribatch', definition))
    snapshot = c.imaging.workspace_snapshot()
    dataset = c.imaging.loaded_dataset(ids[0])
    geometry = dataset.mpr_geometry
    affine = np.eye(4)
    affine[:3, :3] = np.column_stack((geometry.column_step, geometry.row_step, geometry.slice_step))
    affine[:3, 3] = geometry.origin
    c.segmentation.create_segment(ids[0], dataset.shape, affine, 'Base region')
    capture = c.capture_project(WorkspacePresentation())
    navigation = NavigationService(); navigation.select_cell(0)
    capture = replace(capture, imaging=ImagingWorkspace(tuple(d for d in snapshot.descriptors if d.dataset_id == ids[0]),
        tuple(d for d in snapshot.datasets if d.dataset_id == ids[0]), ()),
        navigation=navigation.workspace_snapshot(), presentation=WorkspacePresentation())
    case = c.batch.store.write_case(capture, user=c.current_user, name='Pair', channels={ids[0]: 'image'})
    descriptor = next(d for d in snapshot.descriptors if d.dataset_id == ids[1])
    scan = c.scan_import([i.path for i in descriptor.instances])
    draft = BatchStructureDraft(c.batch, case.case_id)
    pair = draft.prepare_fusion_image(scan, tuple(ImportChoice(s.key, ImportRole.IMAGE, reviewed=True) for s in scan.candidates))
    workspace = FusionWorkspace(draft.controller.imaging)
    workspace.select_sources(*pair)
    fusion = workspace.commit(description='Reviewed pair', confirmed=True)
    draft.confirm_fusion(fusion)
    updated, = draft.commit()
    return case, updated


def test_add_fusion_and_break_preserve_history_and_primary_masks_once(fusion_pair, tmp_path):
    c, ids, _ = fusion_pair
    original, fused = fused_case(c, ids, tmp_path)
    document, resolver = c.batch.store.read_case(fused.case_id)
    assert document.masks[0].target_dataset_id == original.bindings[0].dataset_id
    c.prepare_project(document, resolver)
    historical, resolver = c.batch.store.read_checkpoint(fused.case_id, original.current.file_id)
    assert len(historical.series) == 1
    c.prepare_project(historical, resolver)
    draft = BatchStructureDraft(c.batch, fused.case_id)
    mask = draft.controller.segmentation.maps()[0]
    draft.controller.segmentation.commit((replace(mask,
        associations=tuple(SegmentAssociation(identity) for identity in fused.fusion_pair)),), replace_workspace=True)
    c.batch.store.write_case(draft.controller.capture_project(draft.presentation), user=c.current_user,
                            case_id=fused.case_id)
    draft = BatchStructureDraft(c.batch, fused.case_id)
    draft.break_fusion()
    base, overlay = draft.commit()
    assert base.status == overlay.status == 'Saved'
    assert base.segmentation_ids == fused.segmentation_ids and overlay.segmentation_ids == ()
    assert base.bindings[0].dataset_id == fused.fusion_pair[0]
    assert overlay.bindings[0].dataset_id == fused.fusion_pair[1]
    for case in (base, overlay):
        document, resolver = c.batch.store.read_case(case.case_id)
        c.prepare_project(document, resolver)
    historical, resolver = c.batch.store.read_checkpoint(base.case_id, fused.current.file_id)
    assert len(historical.series) == 3
    c.prepare_project(historical, resolver)


def test_break_fusion_second_write_failure_is_atomic(fusion_pair, tmp_path, monkeypatch):
    c, ids, _ = fusion_pair
    _, case = fused_case(c, ids, tmp_path)
    draft = BatchStructureDraft(c.batch, case.case_id)
    draft.break_fusion()
    before = c.batch.store.path.read_bytes()
    from piriview.batch import storage
    save = storage.save_workspace
    calls = []
    def fail_second(capture, path):
        calls.append(path)
        if len(calls) == 2: raise OSError('disk full')
        return save(capture, path)
    monkeypatch.setattr(storage, 'save_workspace', fail_second)
    with pytest.raises(OSError, match='disk full'):
        draft.commit()
    assert c.batch.store.path.read_bytes() == before
    assert c.batch.store.catalogue.cases == (case,)


def test_fusion_segmentations_require_explicit_primary_and_remain_separate(fusion_pair, tmp_path):
    c, ids, _ = fusion_pair
    _, case = fused_case(c, ids, tmp_path)
    draft = BatchStructureDraft(c.batch, case.case_id)
    paths = []
    for index, identity in enumerate(case.fusion_pair):
        data = draft.controller.imaging.loaded_dataset(identity)
        g = data.mpr_geometry
        lps = np.eye(4)
        lps[:3, :3] = np.column_stack((g.column_step, g.row_step, g.slice_step))
        lps[:3, 3] = g.origin
        ras = np.diag((-1., -1., 1., 1.)) @ lps
        paths.append(write_nifti(tmp_path / f'mask{index}.nii',
            np.full(data.shape[::-1], index + 1, np.uint8), affine=ras))
    scan = c.scan_import(paths)
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Base or Overlay'):
        draft.add_segmentations(scan, tuple(ImportChoice(s.key, ImportRole.SEGMENTATION, None, True)
                                            for s in scan.candidates))
    assert c.batch.store.path.read_bytes() == before
    draft.add_segmentations(scan, tuple(ImportChoice(s.key, ImportRole.SEGMENTATION, identity, True)
                                        for s, identity in zip(scan.candidates, case.fusion_pair)))
    updated, = draft.commit()
    document, resolver = c.batch.store.read_case(case.case_id)
    c.prepare_project(document, resolver)
    assert len(updated.segmentation_ids) == 3
    assert tuple(m.target_dataset_id for m in document.masks[1:]) == case.fusion_pair


def test_break_fusion_blocks_detaching_saved_measurement_sampling_evidence(fusion_pair, tmp_path):
    c, ids, _ = fusion_pair
    _, case = fused_case(c, ids, tmp_path)
    draft = BatchStructureDraft(c.batch, case.case_id)
    fusion = next(d for d in draft.controller.series_catalog() if d.modality == 'FUSION')
    draft.controller.assign_series_to_cell(fusion.dataset_id, cell_id=0)
    from test_measurements import draw
    record = draw(draft.controller, 0, (1, 1), (2, 2))
    assert record.view.fusion is not None
    c.batch.store.write_case(draft.controller.capture_project(draft.presentation), user=c.current_user, case_id=case.case_id)
    before = c.batch.store.path.read_bytes()
    draft = BatchStructureDraft(c.batch, case.case_id)
    with pytest.raises(ValueError, match='sampling evidence'):
        draft.break_fusion()
    assert c.batch.store.path.read_bytes() == before


@pytest.mark.parametrize('evidence', ('sampling', 'statistics', 'preset'))
def test_store_blocks_direct_fusion_split_with_unowned_evidence(fusion_pair, tmp_path, monkeypatch,
                                                                 statistics_service, evidence):
    c, ids, _ = fusion_pair
    _, case = fused_case(c, ids, tmp_path)
    original, resolver = c.batch.store.read_case(case.case_id)
    if evidence == 'sampling':
        draft = BatchStructureDraft(c.batch, case.case_id)
        fusion = next(d for d in draft.controller.series_catalog() if d.modality == 'FUSION')
        draft.controller.assign_series_to_cell(fusion.dataset_id, cell_id=0)
        from test_measurements import draw
        record = draw(draft.controller, 0, (1, 1), (2, 2))
        assert record.view.fusion is not None
        original = replace(original, measurements=(record,))
    elif evidence == 'statistics':
        run = statistics_service.submit(statistics_request(), USER)
        drain(statistics_service)
        result = statistics_service.result(run)
        attribution = Attribution.capture(USER)
        original = replace(original, analyses=AnalysisArchive((
            RetainedAnalysis('Saved result', result, attribution, attribution),)))
    else:
        preset = statistics_service.save_preset('Saved preset', 'volume', 'z', 0, 0, False, USER)
        original = replace(original, analyses=AnalysisArchive(presets=(preset,)))
    # Exercise the authoritative writer directly, without using the draft's
    # earlier review check. A caller cannot discard recorded evidence here.
    outputs = (replace(original, masks=tuple(m for m in original.masks if m.target_dataset_id == ids[0]),
                       measurements=tuple(m for m in original.measurements if m.source_id == ids[0])),
               replace(original, masks=tuple(m for m in original.masks if m.target_dataset_id == ids[1]),
                       measurements=tuple(m for m in original.measurements if m.source_id == ids[1])))
    if evidence == 'preset':
        outputs = tuple(replace(output, analyses=AnalysisArchive()) for output in outputs)
    monkeypatch.setattr(c.batch.store, 'read_case', lambda case_id: (original, resolver))
    before = c.batch.store.path.read_bytes()
    files = set(c.batch.store.data_root.rglob('*.piriview'))
    with pytest.raises(ValueError, match={
        'sampling': 'sampling evidence', 'statistics': 'Statistics evidence',
        'preset': 'Statistics configuration'}[evidence]):
        c.batch.store.write_structure(case.case_id, outputs, ({}, {}), user=c.current_user,
            expected_checkpoint=(case.current.file_id, case.current.sha256), operation='break_fusion')
    assert c.batch.store.path.read_bytes() == before
    assert set(c.batch.store.data_root.rglob('*.piriview')) == files


@pytest.mark.parametrize('operation', ['add_image', 'add_fusion', 'break_fusion'])
def test_legacy_structure_blocked_before_any_write(tmp_path, operation):
    c = setup_batch(tmp_path, labels=())
    case = register(c, tmp_path, 0)
    binding = case.bindings[0]
    from hashlib import sha256
    bindings = tuple(replace(binding, dataset_id='source' + str(i), channel_id='channel' + str(i),
        content_id=sha256(str(i).encode()).hexdigest()) for i in range(3))
    legacy = replace(case, bindings=bindings,
        checkpoints=(replace(case.current, bindings=bindings),), structure_compatibility='legacy_needs_structure_review')
    c.batch.store.catalogue = replace(c.batch.store.catalogue,
        definition=replace(c.batch.store.catalogue.definition, required_channels=()), cases=())
    legacy = replace(legacy, definition_digest=definition_digest(c.batch.store.catalogue.definition))
    c.batch.store._publish(replace(c.batch.store.catalogue, cases=(legacy,)))
    before = c.batch.store.path.read_bytes()
    with pytest.raises(ValueError, match='Legacy source structure'):
        c.batch.store.write_structure(case.case_id, (None,) * (2 if operation == 'break_fusion' else 1),
            ({},) * (2 if operation == 'break_fusion' else 1), user=c.current_user,
            expected_checkpoint=(case.current.file_id, case.current.sha256), operation=operation)
    assert c.batch.store.path.read_bytes() == before
    assert legacy.workflow_state == 'saved'
