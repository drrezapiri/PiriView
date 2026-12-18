"""LUNG-01: real Qt selection/commit plus shared navigation and case boundaries."""
from dataclasses import replace
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from piriview.core.workspace import CollageLayout
from piriview.fusion.workspace import FusionWorkspace
from piriview.ui.fusion_window import FusionWindow
from test_import_ui import app, viewer, prepare_masks
from test_viewer_workspaces import choose
from sync_fixtures import write_sync_pair


def pair(viewer, tmp_path):
    ids = write_sync_pair(tmp_path, pet_options={'modality': 'CT'})
    viewer.controller.open_dicom_folder(tmp_path)
    for cell, identity in enumerate(ids):
        viewer.controller.assign_series_to_cell(identity, cell_id=cell)
    return ids


def lung(viewer):
    choose(viewer, 'lung')
    return viewer.workspace_manager.context_area.currentWidget()


def controls(viewer):
    # User-facing controls, found by their accessible labels.
    from PySide6.QtWidgets import QComboBox, QPushButton, QRadioButton
    panel = viewer.workspace_manager.context_area.currentWidget()
    combos = {c.accessibleName(): c for c in panel.findChildren(QComboBox)
              if c.accessibleName() in ("Background", "Overlay", "Existing Fusion series")}
    load = next(b for b in panel.findChildren(QPushButton) if b.text() == 'Load Volumes')
    modes = {b.text(): b for b in panel.findChildren(QRadioButton)}
    return combos, load, modes


def recipe(viewer, ids):
    workspace = FusionWorkspace(viewer.imaging)
    workspace.select_sources(*ids)
    result = workspace.commit(description='Identical title', confirmed=True)
    viewer.controller.fusion_changed()
    return result


def identities(viewer):
    return tuple((viewer.navigation.context(i) or {}).get('dataset_id') for i in range(4))


def test_empty_selection_and_roundtrip_preserve_viewer(viewer, tmp_path, app):
    ids = pair(viewer, tmp_path)
    viewer.controller.change_view(0, 'zoom', steps=2)
    viewer.controller.set_slice(0, 2)
    viewer._toggle_cell_maximized(0)
    original = viewer.navigation.workspace_snapshot()
    layout = viewer.workspace.presentation()
    owners = viewer.controller, viewer.navigation, viewer.imaging, viewer.controller.segmentation
    data = viewer.imaging.loaded_dataset(ids[0])
    lung(viewer)
    assert identities(viewer) == (None,) * 4
    combos, load, modes = controls(viewer)
    combos['Background'].setCurrentIndex(combos['Background'].findData(ids[0]))
    combos['Overlay'].setCurrentIndex(combos['Overlay'].findData(ids[1]))
    modes['Existing Fusion series'].click()
    modes['Separate volumes'].click()
    viewer._activate_series_item(viewer.series_list.item(0))
    app.processEvents()
    assert identities(viewer) == (None,) * 4
    assert viewer.controller.series_catalog() and viewer.imaging.loaded_dataset(ids[0]) is data
    choose(viewer, 'standard')
    assert viewer.navigation.workspace_snapshot() == original
    assert viewer.workspace.presentation() == layout
    assert owners == (viewer.controller, viewer.navigation, viewer.imaging, viewer.controller.segmentation)
    choose(viewer, 'vascular')
    assert viewer.navigation.workspace_snapshot() == original
    lung(viewer)
    assert identities(viewer) == (None,) * 4
    assert combos['Background'].currentData() == ids[0]


@pytest.mark.parametrize('outcome', ['cancel', 'fail', 'commit'])
def test_separate_pair_uses_actual_fusion_dialog(viewer, tmp_path, app, monkeypatch, outcome):
    ids = pair(viewer, tmp_path)
    lung(viewer)
    combos, load, _ = controls(viewer)
    combos['Background'].setCurrentIndex(combos['Background'].findData(ids[1]))
    combos['Overlay'].setCurrentIndex(combos['Overlay'].findData(ids[0]))
    original = viewer.navigation.workspace_snapshot(), viewer.workspace.presentation()
    seen = []
    def execute(dialog):
        dialog.show(); app.processEvents()
        assert dialog.ct_combo.currentData() == ids[1]
        assert dialog.pet_combo.currentData() == ids[0]
        assert dialog.workspace.base_id == ids[1] and dialog.workspace.overlay_id == ids[0]
        assert dialog._ready and not dialog.commit_button.isEnabled()
        seen.append(True)
        if outcome == 'cancel':
            dialog.reject()
        else:
            def veto():
                raise ValueError('Injected Fusion commit failure')
            if outcome == 'fail':
                viewer.imaging.add_catalog_barrier(veto)
            dialog.confirm.setChecked(True)
            dialog.commit_button.click()
            if outcome == 'fail':
                viewer.imaging.remove_catalog_barrier(veto)
                assert dialog.result_descriptor is None
                assert 'Injected Fusion commit failure' in dialog.status.text()
                dialog.reject()
        return dialog.result()
    monkeypatch.setattr(FusionWindow, 'exec', execute)
    load.click()
    assert seen == [True]
    if outcome == 'commit':
        fusion = viewer.imaging.fusion_descriptor(identities(viewer)[0])
        assert identities(viewer) == (fusion.dataset_id, ids[1], ids[0], None)
        assert viewer.workspace.mode == CollageLayout.ONE_PLUS_TWO
        assert len(viewer.controller.series_catalog()) == 3
    else:
        assert (viewer.navigation.workspace_snapshot(), viewer.workspace.presentation()) == original
        assert len(viewer.controller.series_catalog()) == 2


def test_existing_fusion_no_dialog_or_duplicate_and_layout_controls(viewer, tmp_path, app, monkeypatch):
    ids = pair(viewer, tmp_path)
    first = recipe(viewer, ids)
    second = recipe(viewer, ids[::-1])  # same title, different stable sources
    catalog = viewer.controller.series_catalog()
    lung(viewer)
    combos, load, modes = controls(viewer)
    modes['Existing Fusion series'].click()
    combos['Existing Fusion series'].setCurrentIndex(combos['Existing Fusion series'].findData(second.dataset_id))
    assert identities(viewer) == (None,) * 4
    monkeypatch.setattr(FusionWindow, 'exec', lambda _: pytest.fail('Existing Fusion must load directly'))
    load.click(); app.processEvents()
    assert identities(viewer) == (second.dataset_id, ids[1], ids[0], None)
    assert viewer.workspace.mode == CollageLayout.ONE_PLUS_TWO
    assert viewer.navigation.visible_cell_ids() == (0, 1, 2)
    assert viewer.controller.series_catalog() == catalog
    assert all(viewer.viewports[i].image_label.pixmap() is not None for i in (0, 1, 2))
    for mode in (CollageLayout.PAIR, CollageLayout.GRID, CollageLayout.ONE_PLUS_TWO):
        viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(mode))
        assert viewer.workspace.mode == mode
        assert viewer.navigation.visible_cell_ids() == mode.cell_ids
    viewer.controller.set_slice(1, 2)
    viewer._toggle_cell_maximized(1)
    choose(viewer, 'standard'); lung(viewer)
    assert viewer.workspace.maximized_cell_id == 1
    viewer._toggle_cell_maximized(1)
    assert viewer.navigation.context(1)['slice'] == 2
    assert viewer.controller.series_catalog() == catalog


@pytest.mark.parametrize('invalid', ['missing_recipe', 'missing_source', 'no_alignment', 'prepare_failure'])
def test_invalid_existing_fails_without_partial_cells(viewer, tmp_path, monkeypatch, invalid):
    ids = pair(viewer, tmp_path)
    fusion = recipe(viewer, ids)
    lung(viewer)
    viewer.workspace_presentations.load_fusion(fusion.dataset_id)
    before = viewer.navigation.workspace_snapshot(), viewer.workspace.presentation()
    if invalid == 'missing_recipe':
        identity = 'fusion:missing'
    else:
        identity = fusion.dataset_id
    if invalid == 'missing_source':
        monkeypatch.setattr(viewer.imaging, 'fusion_descriptor', lambda _: replace(fusion, overlay_dataset_id='missing'))
    if invalid == 'no_alignment':
        monkeypatch.setattr(viewer.imaging, 'coordinate_transform', lambda *a: None)
    if invalid == 'prepare_failure':
        original = viewer.controller.assignment_context
        def context(identity):
            if identity == ids[1]:
                raise ValueError('Cannot decode overlay')
            return original(identity)
        monkeypatch.setattr(viewer.controller, 'assignment_context', context)
    with pytest.raises((ValueError, KeyError)):
        viewer.workspace_presentations.load_fusion(identity)
    assert (viewer.navigation.workspace_snapshot(), viewer.workspace.presentation()) == before


def test_replacement_cannot_restore_old_case(viewer, tmp_path):
    ids = pair(viewer, tmp_path)
    fusion = recipe(viewer, ids)
    lung(viewer)
    viewer.workspace_presentations.load_fusion(fusion.dataset_id)
    viewer.controller.clear_workspace(reviewed=True)
    assert identities(viewer) == (None,) * 4
    choose(viewer, 'standard')
    assert identities(viewer) == (None,) * 4
    assert not viewer.controller.series_catalog()


def test_unsaved_masks_and_history_survive_switch(viewer, tmp_path, app):
    from test_segment_editing import stroke
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    viewer.controller.assign_series_to_cell(scan.candidates[0].key, cell_id=0)
    viewer.controller.segment_tools.new(0, 'Unsaved label')
    stroke(viewer.controller, [(1., 1.)])
    masks = viewer.controller.segmentation.maps()
    stamp = viewer.controller.segmentation.revision
    lung(viewer); choose(viewer, 'standard')
    assert viewer.controller.segmentation.revision == stamp
    for before, after in zip(masks, viewer.controller.segmentation.maps()):
        assert before.values is after.values


def test_pending_edit_blocks_transition_without_discard(viewer, tmp_path):
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    viewer.controller.assign_series_to_cell(scan.candidates[0].key, cell_id=0)
    viewer.controller.segment_tools.new(0, 'Draft label')
    viewer.controller.segment_tools.preview_threshold(0, (-10000, 10000))
    draft = viewer.controller.segmentation.stroke
    assert draft is not None
    before = viewer.navigation.workspace_snapshot()
    assert not viewer.workspace_manager.switch('lung')
    assert viewer.controller.segmentation.stroke is draft
    assert viewer.navigation.workspace_snapshot() == before
    viewer.controller.segmentation.cancel_stroke()


def test_panel_normal_and_scaled_geometry(viewer, tmp_path, app):
    ids = pair(viewer, tmp_path)
    lung(viewer)
    viewer.resize(1280, 800); app.processEvents()
    combos, load, modes = controls(viewer)
    assert load.isVisible() and load.width() >= load.minimumSizeHint().width()
    for combo in combos.values():
        assert combo.isVisible() and combo.width() >= combo.minimumSizeHint().width()
    assert not load.icon().isNull()
    assert viewer.workspace_manager.context_area.currentWidget().findChildren(QDialog) == []
    if os.environ.get('LUNG_SCREENSHOT_DIR'):
        from pathlib import Path
        target = Path(os.environ['LUNG_SCREENSHOT_DIR']); target.mkdir(exist_ok=True)
        viewer.grab().save(str(target / f'lung-{os.environ.get("QT_SCALE_FACTOR", "1")}.png'))


def test_project_roundtrip_from_lung_restores_both_presentations(viewer, tmp_path, app):
    ids = pair(viewer, tmp_path)
    fusion = recipe(viewer, ids)
    shared = viewer.navigation.workspace_snapshot()
    lung(viewer)
    viewer.workspace_presentations.load_fusion(fusion.dataset_id)
    presentation = viewer.project_presentation()
    path = tmp_path / 'lung.piriview'
    viewer.controller.save_project(viewer.controller.capture_project(presentation), path)
    document, resolver = viewer.controller.read_project(path)
    viewer.controller.commit_project(viewer.controller.prepare_project(document, resolver), path,
                                     viewer.controller.project_stamp())
    app.processEvents()
    assert viewer.workspace_manager.active_id == 'lung'
    assert identities(viewer) == (fusion.dataset_id, ids[0], ids[1], None)
    assert viewer.workspace.mode == CollageLayout.ONE_PLUS_TWO
    assert viewer.imaging.fusion_descriptor(fusion.dataset_id) == fusion
    choose(viewer, 'standard')
    assert viewer.navigation.workspace_snapshot() == shared


def test_direct_catalog_replacement_discards_suspended_sources(viewer, tmp_path):
    ids = pair(viewer, tmp_path / 'first')
    lung(viewer)
    write_sync_pair(tmp_path / 'second', pet_options={'modality': 'CT'})
    viewer.controller.open_dicom_folder(tmp_path / 'second')
    choose(viewer, 'standard')
    assert identities(viewer) == (None,) * 4
    assert not set(ids).intersection(d.dataset_id for d in viewer.controller.series_catalog())


@pytest.mark.parametrize('outcome', ['cancel', 'fail'])
def test_retry_pair_keeps_loaded_triplet(viewer, tmp_path, monkeypatch, outcome):
    ids = pair(viewer, tmp_path)
    fusion = recipe(viewer, ids)
    lung(viewer)
    viewer.workspace_presentations.load_fusion(fusion.dataset_id)
    before = viewer.navigation.workspace_snapshot(), viewer.workspace.presentation()
    combos, load, _ = controls(viewer)
    for name, identity in zip(('Background', 'Overlay'), ids):
        combos[name].setCurrentIndex(combos[name].findData(identity))
    def execute(dialog):
        if outcome == 'fail':
            dialog.confirm.setChecked(True)
            def reject_commit(**kwargs):
                raise ValueError('Synthetic failed confirmation')
            monkeypatch.setattr(dialog.workspace, 'commit', reject_commit)
            dialog.commit_button.click()
            assert dialog.result_descriptor is None
        dialog.reject()
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(FusionWindow, 'exec', execute)
    load.click()
    assert (viewer.navigation.workspace_snapshot(), viewer.workspace.presentation()) == before


@pytest.mark.parametrize('invalid', ['same', 'missing', 'not_ct'])
def test_invalid_pair_never_opens_dialog(viewer, tmp_path, monkeypatch, invalid):
    ids = pair(viewer, tmp_path)
    lung(viewer)
    before = viewer.navigation.workspace_snapshot()
    monkeypatch.setattr(FusionWindow, 'exec', lambda _: pytest.fail('Invalid pair opened a dialog'))
    selected = (ids[0], ids[0]) if invalid == 'same' else (None, ids[1])
    if invalid == 'not_ct':
        ct_id, pet_id = write_sync_pair(tmp_path / 'pet')
        viewer.controller.open_dicom_folder(tmp_path / 'pet')
        selected = (pet_id, ct_id)
        before = viewer.navigation.workspace_snapshot()
    with pytest.raises((ValueError, KeyError)):
        viewer._review_lung_pair(*selected)
    assert viewer.navigation.workspace_snapshot() == before
