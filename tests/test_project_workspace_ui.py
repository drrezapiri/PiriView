"""Essential workspace persistence through the actual Save/Open and workspace UI."""
from dataclasses import replace
import os

import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox

from piriview.core.fusion import FusionDisplay
from piriview.core.slab import SlabMode, SlabSettings
from piriview.core.workspace import CollageLayout
from piriview.project.workspaces import view_presentation
from piriview.ui.main_window import MainWindow
from test_import_ui import app, viewer
from test_lung_workspace import pair, recipe, identities, controls as volume_controls
from test_lung_packages_ui import ready
from test_lung_results_ui import controls
from test_lung_quick_ui import quick, expected
from test_lung_perfusion_ui import wait_for
from test_project_ui import populate
from test_viewer_workspaces import choose


def save_menu(window, path, monkeypatch):
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(path), ''))
    assert window.project_actions.save()


def open_menu(window, path, app, monkeypatch):
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(path), ''))
    monkeypatch.setattr(window.project_actions, '_review', lambda *a: QMessageBox.StandardButton.Discard)
    window.project_actions.open()
    app.processEvents()
    assert window.controller.projects.path == str(path)


def configure_both(window, tmp_path, app):
    ids = pair(window, tmp_path)
    fusion = recipe(window, ids)
    c = window.controller
    c.assign_series_to_cell(ids[0], cell_id=3)
    c.set_orientation(3, 'sagittal'); c.set_slice(3, 2)
    c.set_slab(0, SlabSettings(SlabMode.MIP, 3))
    c.change_view(0, 'zoom', steps=2); c.change_view(0, 'pan', x=.1, y=-.2)
    c.change_view(0, 'rotate', x=27)
    c.apply_ct_window_preset(0, 'Lung')
    window.crosshair_tool_button.setChecked(True)
    window.locator_checkbox.setChecked(True)
    c.select_crosshair(0, 2, 2)
    window._toggle_cell_maximized(0)
    app.processEvents()
    shared = c.navigation.workspace_snapshot(), view_presentation(window.project_presentation())
    choose(window, 'lung')
    window.workspace_presentations.load_fusion(fusion.dataset_id)
    c.set_orientation(0, 'coronal'); c.set_slice(0, 3)
    c.set_fusion_display(0, FusionDisplay(.3, True, .4, False))
    c.change_view(1, 'zoom', steps=1); c.change_view(1, 'pan', x=-.1, y=.2)
    c.set_scroll_sync_member(0, True); c.set_scroll_sync_member(1, True)
    c.select_cell(1)
    window.view_controls.pan_button.setChecked(True)
    app.processEvents()
    lung = c.navigation.workspace_snapshot(), view_presentation(window.project_presentation())
    return shared, lung


@pytest.mark.parametrize('active', ['standard', 'vascular', 'lung'])
def test_menu_roundtrip_restores_active_workspace_and_both_navigation_domains(
        viewer, app, tmp_path, monkeypatch, active):
    shared, lung = configure_both(viewer, tmp_path / 'images', app)
    choose(viewer, active)
    path = tmp_path / 'workspace.piriview'
    save_menu(viewer, path, monkeypatch)
    document, _ = viewer.controller.read_project(path)
    assert document.project_format_version == 46
    assert document.workspace_state.active_workspace == active
    assert set(document.workspace_state.inactive) == ({'viewer'} if active == 'lung' else {'lung'})
    fresh = MainWindow(); fresh.show(); app.processEvents()
    try:
        owners = fresh.controller.imaging, fresh.controller.segmentation, fresh.navigation
        open_menu(fresh, path, app, monkeypatch)
        assert fresh.workspace_manager.active_id == fresh.viewer_toolbar.workspace_selector.currentData() == active
        assert owners == (fresh.controller.imaging, fresh.controller.segmentation, fresh.navigation)
        for target, (nav, display) in [('lung', lung), ('standard', shared), ('vascular', shared), ('lung', lung)]:
            choose(fresh, target); app.processEvents()
            assert fresh.navigation.workspace_snapshot() == nav
            actual = view_presentation(fresh.project_presentation())
            assert replace(actual, dividers={}) == replace(display, dividers={})
            # Qt can round a resized splitter by one logical pixel.
            assert actual.dividers.keys() == display.dividers.keys()
            for key, splitters in display.dividers.items():
                for a, b in zip(actual.dividers[key], splitters):
                    np.testing.assert_allclose(np.array(a)/sum(a), np.array(b)/sum(b), atol=.02)
        assert fresh.viewports[0].image_label.pixmap() is not None
        assert fresh.viewer_toolbar.workspace_selector.isVisible()
        fresh.grab().save(str(tmp_path / f'workspace-{active}-{os.environ.get("QT_SCALE_FACTOR", "1")}.png'))
    finally:
        fresh.close(); fresh.deleteLater(); app.processEvents()


def test_masked_fusion_results_and_quick_restore_without_reprocessing(viewer, app, tmp_path, monkeypatch):
    ui, post = ready(viewer, app, tmp_path, monkeypatch)
    post.apply.click()
    c = viewer.controller
    _, results = controls(viewer)
    selected = c.segmentation.selected
    assert c.segmentation.get(selected[0]).name == 'POST PROCESS 1'
    masked = viewer.workspace_presentations.current_fusion()
    original = ui.source.background.masked_metadata['fusion_id']
    assert masked != original
    assignments = identities(viewer)
    c.set_slice(0, 2); c.change_view(0, 'zoom', steps=2)
    nav = c.navigation.workspace_snapshot()
    masks = c.segmentation.maps()
    path = tmp_path / 'masked.piriview'
    save_menu(viewer, path, monkeypatch)
    c.clear_workspace(reviewed=True)
    assert identities(viewer) == (None,) * 4
    # Restoration must use the stored identities/arrays, not these user actions.
    def forbidden(*a, **kw):
        pytest.fail('Opening a saved project must not repeat Load Volumes or image processing')
    monkeypatch.setattr(c, 'load_fusion_triplet', forbidden)
    monkeypatch.setattr('piriview.fusion.workspace.FusionWorkspace.commit', forbidden)
    monkeypatch.setattr('piriview.segmentation.perfusion.generate', forbidden)
    open_menu(viewer, path, app, monkeypatch)
    assert viewer.workspace_manager.active_id == 'lung'
    assert viewer.workspace_presentations.current_fusion() == masked
    assert identities(viewer) == assignments
    assert c.navigation.workspace_snapshot() == nav
    assert c.segmentation.selected == selected and results.selected_id == selected[0]
    assert {results.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(results.list.count())} == {
        m.segmentation_id for m in masks}
    for previous in masks:
        restored = c.segmentation.get(previous.segmentation_id)
        assert restored.labels == previous.labels and restored.image_associations == previous.image_associations
        np.testing.assert_array_equal(restored.values, previous.values)
        np.testing.assert_array_equal(restored.affine, previous.affine)
    combos, _, _ = volume_controls(viewer)
    assert tuple(combos[name].currentData() for name in ('Existing Fusion series', 'Background', 'Overlay')) == assignments[:3]
    sections, _ = controls(viewer)
    assert [s.toggle.isChecked() for s in sections] == [True, False, False, False, False]
    sections[-1].toggle.click()
    wait_for(app, lambda: quick(viewer).value.text() == expected(viewer, results))
    choose(viewer, 'standard')
    assert c.segment_display_provider is None
    assert {m.segmentation_id for m in c.segmentation.maps()} == {m.segmentation_id for m in masks}


@pytest.mark.parametrize('legacy', [False, True])
def test_project_replacement_clears_old_inactive_assignments(viewer, app, tmp_path, monkeypatch, legacy):
    populate(viewer, tmp_path / 'new.nii')
    new_nav = viewer.navigation.workspace_snapshot()
    path = tmp_path / 'new.piriview'
    save_menu(viewer, path, monkeypatch)
    if legacy:
        from test_project_workspace_state import rewrite_manifest
        def downgrade(payload):
            payload.pop('workspace_state')
            payload['project_format_version'] = 45
        rewrite_manifest(path, downgrade)
    configure_both(viewer, tmp_path / 'other', app)
    old_ids = set(identities(viewer)) - {None}
    open_menu(viewer, path, app, monkeypatch)
    assert viewer.workspace_manager.active_id == 'standard'
    assert viewer.navigation.workspace_snapshot() == new_nav
    assert not old_ids.intersection(d.dataset_id for d in viewer.controller.series_catalog())
    choose(viewer, 'lung')
    assert identities(viewer) == (None,) * 4
    choose(viewer, 'vascular')
    assert viewer.navigation.workspace_snapshot() == new_nav


def test_missing_result_selection_does_not_invent_a_quick_perfusion_source(viewer, app, tmp_path, monkeypatch):
    ready(viewer, app, tmp_path, monkeypatch)
    c = viewer.controller
    c.segmentation.select(None); c.segment_tools.changed()
    assert c.segmentation.selected is None
    path = tmp_path / 'unselected.piriview'
    save_menu(viewer, path, monkeypatch)
    open_menu(viewer, path, app, monkeypatch)
    sections, results = controls(viewer)
    assert results.list.count() > 0 and results.selected_id is None
    assert c.segmentation.selected is None
    sections[-1].toggle.click(); app.processEvents()
    assert quick(viewer).source is None and quick(viewer).value.text() == '—'


def test_workspace_restoration_rejects_reentrant_switch(viewer):
    manager = viewer.workspace_manager
    attempted = []
    manager.changed.connect(lambda _: attempted.append(manager.switch('lung')))
    choose(viewer, 'vascular')
    assert attempted == [False]
    assert viewer.navigation.presentation_id == 'viewer'


def test_batch_session_return_restores_captured_workspace_domains(viewer, app, tmp_path, monkeypatch):
    shared, lung = configure_both(viewer, tmp_path / 'prior', app)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a: QMessageBox.StandardButton.Discard)
    assert viewer.batch_actions._capture_prior_workspace()
    viewer.controller.clear_workspace(reviewed=True)
    viewer.batch_actions._restore_prior_workspace()
    app.processEvents()
    assert viewer.workspace_manager.active_id == 'lung'
    assert viewer.navigation.workspace_snapshot() == lung[0]
    choose(viewer, 'standard')
    assert viewer.navigation.workspace_snapshot() == shared[0]
