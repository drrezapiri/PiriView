"""Versioned optional views are validated before live project owners are adopted."""
from copy import deepcopy
from dataclasses import replace
import json
import zipfile

import pytest
from piriview.core.workspace import WorkspacePresentation
from piriview.project.workspaces import WorkspaceState, WorkspaceView
from test_project import rich_workspace, save, reload_into
from test_file_import import controller


def rewrite_manifest(path, change):
    with zipfile.ZipFile(path) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    payload = json.loads(entries['manifest.json'])
    change(payload)
    entries['manifest.json'] = json.dumps(payload).encode()
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


def dual_state(c, fusion):
    c.navigation.switch_presentation('lung')
    c.load_fusion_triplet(fusion.dataset_id)
    c.set_visible_cells((0, 1, 2))
    nav = c.navigation.workspace_snapshot()
    c.navigation.switch_presentation('viewer')
    return WorkspaceState('standard', {'lung': WorkspaceView(nav, WorkspacePresentation(layout='1+2'))})


@pytest.mark.parametrize('version', [45, 46])
def test_projects_without_optional_workspace_record_open_in_standard(rich_workspace, tmp_path, version):
    c, _, _, ui = rich_workspace
    expected = c.navigation.workspace_snapshot()
    path = tmp_path / 'legacy.piriview'
    save(c, path, ui)
    def legacy(payload):
        payload['project_format_version'] = version
        payload.pop('workspace_state')
    rewrite_manifest(path, legacy)
    restored = controller()
    prepared = reload_into(restored, path)
    assert prepared.workspace_state.active_workspace == 'standard'
    assert prepared.workspace_state.inactive == {}
    assert restored.navigation.presentation_id == 'viewer'
    assert restored.navigation.workspace_snapshot() == expected


@pytest.mark.parametrize('payload', [[], {}, {'active_workspace': 'unknown', 'inactive': {}},
                                   {'active_workspace': ['lung'], 'inactive': {}},
                                   {'active_workspace': 'lung', 'inactive': []}])
def test_invalid_optional_workspace_metadata_falls_back_without_reassigning_images(
        rich_workspace, tmp_path, payload):
    c, _, _, ui = rich_workspace
    expected = c.navigation.workspace_snapshot()
    path = tmp_path / 'invalid.piriview'
    save(c, path, ui)
    rewrite_manifest(path, lambda manifest: manifest.update(workspace_state=payload))
    restored = controller()
    prepared = reload_into(restored, path)
    assert prepared.workspace_state.active_workspace == 'standard'
    assert prepared.workspace_state.warnings
    assert restored.navigation.workspace_snapshot() == expected


@pytest.mark.parametrize('invalid', ['identity', 'slice', 'layout', 'triplet', 'duplicate', 'malformed'])
def test_invalid_inactive_state_is_dropped_not_rebound(rich_workspace, tmp_path, invalid):
    c, _, fusion, ui = rich_workspace
    state = dual_state(c, fusion)
    c.project_workspace_capture = lambda: state
    expected = c.navigation.workspace_snapshot()
    path = tmp_path / 'inactive.piriview'
    save(c, path, ui)
    def corrupt(manifest):
        views = manifest['workspace_state']['inactive']
        view = views['lung']
        cells = view['navigation']['cells']
        if invalid == 'identity': cells[0]['context']['dataset_id'] = 'missing-image'
        elif invalid == 'slice': cells[0]['context']['slice'] = 100000
        elif invalid == 'layout': view['presentation']['layout'] = '1×1'
        elif invalid == 'triplet': cells[1]['context'], cells[2]['context'] = cells[2]['context'], cells[1]['context']
        elif invalid == 'duplicate': views['viewer'] = views.pop('lung')
        elif invalid == 'malformed': view['navigation'] = []
    rewrite_manifest(path, corrupt)
    restored = controller()
    prepared = reload_into(restored, path)
    assert prepared.workspace_state.warnings and not prepared.workspace_state.inactive
    assert restored.navigation.workspace_snapshot() == expected
    restored.navigation.switch_presentation('lung')
    assert all(restored.navigation.context(i) is None for i in range(4))


def test_active_lung_triplet_mismatch_clears_view_without_fusion_substitution(rich_workspace, tmp_path):
    c, _, fusion, ui = rich_workspace
    state = dual_state(c, fusion)
    c.navigation.switch_presentation('lung')
    c.project_workspace_capture = lambda: WorkspaceState('lung', {
        'viewer': WorkspaceView(c.navigation.presentation_snapshots()['viewer'], ui)})
    path = tmp_path / 'lung.piriview'
    save(c, path, state.inactive['lung'].presentation)
    def corrupt(payload):
        cells = payload['navigation']['cells']
        cells[1]['context'], cells[2]['context'] = cells[2]['context'], cells[1]['context']
    rewrite_manifest(path, corrupt)
    restored = controller()
    prepared = reload_into(restored, path)
    assert prepared.workspace_state.active_workspace == 'lung' and prepared.workspace_state.warnings
    assert restored.navigation.presentation_id == 'lung'
    assert all(restored.navigation.context(i) is None for i in range(4))
    assert restored.imaging.fusion_descriptor(fusion.dataset_id) is not None
    restored.navigation.switch_presentation('viewer')
    assert restored.navigation.context(2)['dataset_id'] == fusion.dataset_id


def test_inactive_views_validate_before_atomic_save_and_commit(rich_workspace, tmp_path):
    c, _, fusion, ui = rich_workspace
    state = dual_state(c, fusion)
    c.project_workspace_capture = lambda: state
    path = tmp_path / 'safe.piriview'
    document, resolver = save(c, path, ui)
    original = path.read_bytes()
    capture = c.capture_project(ui)
    bad = deepcopy(state.inactive['lung'].navigation)
    bad['cells'][0]['context']['dataset_id'] = 'missing'
    capture = replace(capture, workspace_state=WorkspaceState('standard', {
        'lung': WorkspaceView(bad, state.inactive['lung'].presentation)}))
    with pytest.raises(ValueError): c.save_project(capture, path)
    assert path.read_bytes() == original
    prepared = c.prepare_project(document, resolver)
    stamp = c.project_stamp()
    prepared.navigation.switch_presentation('lung')
    prepared.navigation.set_slice(0, 1)
    prepared.navigation.switch_presentation('viewer')
    with pytest.raises(ValueError, match='presentations changed'):
        c.commit_project(prepared, path, stamp)
    assert c.project_stamp() == stamp


def test_missing_source_cannot_be_bypassed_by_workspace_metadata(rich_workspace, tmp_path):
    c, _, fusion, ui = rich_workspace
    state = dual_state(c, fusion)
    c.project_workspace_capture = lambda: state
    path = tmp_path / 'source.piriview'
    document, resolver = save(c, path, ui)
    from pathlib import Path
    source = Path(document.sources[0].path)
    source.rename(source.with_suffix('.moved'))
    stamp = c.project_stamp()
    assert resolver.resolve()
    with pytest.raises(ValueError): c.prepare_project(document, resolver)
    assert c.project_stamp() == stamp


def test_partial_dataset_and_handout_discard_views_with_their_source_selection(rich_workspace, tmp_path):
    from types import SimpleNamespace
    from piriview.batch.dataset_selection import select_document
    from piriview.batch.assignment_handout import _clean_document
    c, ids, fusion, ui = rich_workspace
    state = dual_state(c, fusion)
    c.project_workspace_capture = lambda: state
    document, _ = save(c, tmp_path / 'views.piriview', ui)
    bindings = tuple(SimpleNamespace(dataset_id=identity) for identity in ids)
    whole, _, _ = select_document(document, bindings,
        SimpleNamespace(image_ids=None, segmentation_ids=None, field_ids=()))
    assert whole is document and whole.workspace_state == state
    partial, _, _ = select_document(document, bindings,
        SimpleNamespace(image_ids=(ids[0],), segmentation_ids=(), field_ids=()))
    assert partial.workspace_state is None and not partial.masks
    handout = _clean_document(document, (document.masks[0].segmentation_id,))
    assert handout.workspace_state is None and handout.masks == document.masks
    assert all(cell['context'] is None for cell in handout.navigation['cells'])
