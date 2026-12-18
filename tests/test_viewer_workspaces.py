"""VASC-01: switch UI composition without acquiring another medical-state owner."""
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtWidgets import QComboBox, QLabel, QMessageBox, QAbstractButton

from piriview.core.workspace import CollageLayout
from piriview.ui.workspaces import builtin_workspaces
from piriview.ui.workspaces.base import WorkspaceContext, WorkspaceDefinition, WorkspaceRegistry
from piriview.ui.workspaces.manager import WorkspaceManager
from piriview.ui.workspaces.standard import StandardWorkspace
from test_import_ui import app as app, viewer as viewer, prepare_masks
from test_project_ui import populate


def choose(viewer, identity):
    combo = viewer.viewer_toolbar.workspace_selector
    combo.setCurrentIndex(combo.findData(identity))
    assert viewer.workspace_manager.active_id == combo.currentData() == identity


def test_registry_is_ordered_validated_and_does_not_initialize_optional_tools():
    calls = []
    registry = WorkspaceRegistry()
    definition = WorkspaceDefinition("standard", "Standard Viewer", lambda: calls.append(True))
    registry.register(definition)
    assert registry.definitions() == (definition,)
    assert registry.get("standard") is definition
    assert not calls
    with pytest.raises(ValueError, match="already registered"):
        registry.register(definition)
    for invalid in (replace(definition, workspace_id=""), replace(definition, display_name=""),
                    replace(definition, factory=None)):
        with pytest.raises(ValueError):
            registry.register(invalid)
    with pytest.raises(KeyError):
        registry.get("missing")
    assert [(d.workspace_id, d.display_name) for d in builtin_workspaces().definitions()] == [
        ("standard", "Standard Viewer"), ("vascular", "Vascular"), ("lung", "Lung Perfusion")]


def test_default_toolbar_position_options_and_empty_switching(viewer):
    toolbar = viewer.viewer_toolbar
    combo = toolbar.workspace_selector
    assert combo.currentText() == "Standard Viewer"
    assert [combo.itemText(i) for i in range(combo.count())] == ["Standard Viewer", "Vascular", "Lung Perfusion"]
    assert toolbar.flow.items[0].widget() is combo
    assert toolbar.flow.items[1].widget() is viewer.view_controls
    assert combo.accessibleName() == "Active workspace" and combo.toolTip()
    assert viewer.workspace_manager.context_area.isHidden()
    choose(viewer, "vascular")
    assert not viewer.workspace_manager.context_area.isHidden()
    assert viewer.workspace_manager.context_area.currentWidget().title() == "Vascular"
    choose(viewer, "standard")
    assert viewer.workspace_manager.context_area.isHidden()
    assert not viewer.controller.series_catalog()


def test_lifecycle_ui_retention_selector_sync_and_failed_activation(app):
    registry = WorkspaceRegistry()
    calls = []

    class Workspace(StandardWorkspace):
        def create_tools(self, context, parent):
            calls.append("create")
            return QLabel("Context", parent)
        def activate(self):
            calls.append("activate")
        def deactivate(self):
            calls.append("deactivate")

    registry.register(WorkspaceDefinition("standard", "Standard Viewer", StandardWorkspace))
    registry.register(WorkspaceDefinition("example", "Example", Workspace))
    combo = QComboBox()
    manager = WorkspaceManager(registry, combo, WorkspaceContext(lambda _: None, lambda: None))
    failures = []
    manager.failed.connect(failures.append)
    assert manager.switch("example")
    widget = manager.context_area.currentWidget()
    widget.setText("Retained local UI")
    assert manager.switch("standard")
    assert manager.switch("example")
    assert manager.context_area.currentWidget() is widget
    assert widget.text() == "Retained local UI"
    assert calls == ["create", "activate", "deactivate", "activate"]
    assert combo.currentData() == "example"
    assert manager.switch("example")  # idempotent; no new lifecycle work
    assert not manager.switch("unknown")
    assert failures and manager.active_id == combo.currentData() == "example"
    assert manager.context_area.currentWidget() is widget
    manager.context_area.deleteLater()
    combo.deleteLater()


@pytest.mark.parametrize("stage", ["factory", "tools", "activate"])
def test_optional_workspace_failure_preserves_standard_and_allows_retry(viewer, tmp_path, monkeypatch, stage):
    populate(viewer, tmp_path / "image.nii")
    manager = viewer.workspace_manager
    original = manager.registry.get("vascular")
    nav = viewer.navigation.workspace_snapshot()
    ui = viewer.project_presentation()
    events = []
    viewer.controller.subscribe(events.append)

    class Broken(StandardWorkspace):
        def create_tools(self, context, parent):
            widget = QLabel("Partial tools", parent)
            if stage == "tools":
                raise RuntimeError("tools failed")
            return widget
        def activate(self):
            raise RuntimeError("activate failed")

    def factory():
        if stage == "factory":
            raise RuntimeError("factory failed")
        return Broken()

    # Replace just the registration via a fresh registry, not manager internals.
    registry = WorkspaceRegistry()
    registry.register(manager.registry.get("standard"))
    registry.register(replace(original, factory=factory))
    manager.registry = registry
    combo = viewer.viewer_toolbar.workspace_selector
    combo.setCurrentIndex(combo.findData("vascular"))
    assert manager.active_id == combo.currentData() == "standard"
    assert manager.context_area.isHidden() and manager.context_area.count() == 1
    assert "Could not activate workspace vascular" in viewer.statusBar().currentMessage()
    assert viewer.navigation.workspace_snapshot() == nav
    assert viewer.project_presentation() == ui
    assert not events
    manager.registry = builtin_workspaces()
    choose(viewer, "vascular")
    viewer.view_controls.plus.click()
    assert viewer.navigation.view_transform(0).zoom == 1.2
    choose(viewer, "standard")


def test_switch_preserves_loaded_data_segmentation_navigation_and_presentation(viewer, app, tmp_path, monkeypatch):
    scan, choices = prepare_masks(viewer, tmp_path)
    viewer.controller.commit_import(viewer.controller.prepare_import(scan, choices, replace_workspace=True))
    identity = scan.candidates[0].key
    for cell in range(4):
        viewer.controller.assign_series_to_cell(identity, cell_id=cell)
        viewer.controller.set_slice(cell, cell)
    viewer.controller.set_orientation(2, "coronal")
    viewer.controller.change_view(2, "zoom", steps=2)
    viewer.controller.change_view(2, "pan", x=.1, y=.2)
    viewer._toggle_cell_maximized(2)
    app.processEvents()
    controller, imaging, navigation = viewer.controller, viewer.imaging, viewer.navigation
    viewports = tuple(viewer.viewports)
    collage = viewer.workspace
    loaded = imaging.loaded_dataset(identity)
    pixels = loaded.volume.copy()
    arrays = tuple(item.values for item in controller.segmentation.maps())
    values = tuple(array.copy() for array in arrays)
    stamp = controller.project_stamp()
    nav = navigation.workspace_snapshot()
    presentation = viewer.project_presentation()
    catalog = imaging.catalog_revision
    events = []
    controller.subscribe(events.append)

    def forbidden(*args, **kwargs):
        pytest.fail("Switching must not load, hash, render or capture a medical project")

    with monkeypatch.context() as scoped:
        scoped.setattr(controller, "viewport_frame", forbidden)
        scoped.setattr(controller, "capture_project", forbidden)
        scoped.setattr(controller, "prepare_import", forbidden)
        scoped.setattr(imaging, "load_series", forbidden)
        for _ in range(4):
            choose(viewer, "vascular")
            choose(viewer, "standard")
    assert viewer.controller is controller and viewer.imaging is imaging and viewer.navigation is navigation
    assert tuple(viewer.viewports) == viewports and viewer.workspace is collage
    assert navigation.workspace_snapshot() == nav and viewer.project_presentation() == presentation
    assert imaging.catalog_revision == catalog and controller.project_stamp() == stamp
    assert not events
    assert imaging.loaded_dataset(identity) is loaded
    np.testing.assert_array_equal(loaded.volume, pixels)
    for item, array, before in zip(controller.segmentation.maps(), arrays, values):
        assert item.values is array
        np.testing.assert_array_equal(array, before)


def test_global_segmentation_and_fit_remain_available_without_vasc_duplicates(viewer, tmp_path):
    populate(viewer, tmp_path / "image.nii")
    viewer.controller.select_cell(2)
    viewer.controller.change_view(2, "zoom", steps=3)
    choose(viewer, "vascular")
    tools = viewer.workspace_manager.context_area.currentWidget()
    buttons = {button.text(): button for button in tools.findChildren(QAbstractButton)}
    viewer.tool_palettes.select("measure")
    viewer.viewer_toolbar.palettes_button.setChecked(False)
    assert 'Segmentation' not in buttons and 'Fit image' not in buttons
    viewer.viewer_toolbar.palettes_button.setChecked(True)
    viewer.tool_palettes.buttons['segment'].click()
    assert viewer.tool_palettes.current_key() == "segment" and viewer.tool_palettes.isVisible()
    viewer.view_controls.fit.click()
    assert viewer.navigation.view_transform(2).zoom == 1
    assert viewer.navigation.active_cell_id() == 2
    assert all(b.accessibleName() for b in buttons.values() if b.text())
    # VASC-01 shares live presentation. Deliberate changes remain on return.
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.PAIR))
    choose(viewer, "standard")
    assert viewer.workspace.mode == CollageLayout.PAIR


def test_project_save_load_while_vascular_keeps_mode_local(viewer, app, tmp_path):
    descriptor = populate(viewer, tmp_path / "image.nii")
    choose(viewer, "vascular")
    presentation = viewer.project_presentation()
    path = tmp_path / "session.piriview"
    viewer.controller.save_project(viewer.controller.capture_project(presentation), path)
    document, resolver = viewer.controller.read_project(path)
    assert descriptor.dataset_id in {s.dataset_id for s in viewer.controller.series_catalog()}
    # Project presentation remains the existing schema: no VASC palette IDs leak.
    assert presentation.palette == "segment"
    assert "vascular" not in presentation.to_dict().values()
    viewer.controller.set_slice(0, 1)
    viewer.controller.commit_project(viewer.controller.prepare_project(document, resolver), path, viewer.controller.project_stamp())
    app.processEvents()
    assert viewer.workspace_manager.active_id == "vascular"
    choose(viewer, "standard")
    assert viewer.navigation.state(0).slice_index == 0


def test_batch_review_switching_dirty_save_and_next_restore_case_workspace(viewer, app, tmp_path, monkeypatch):
    from test_batch_ui import populate_batch
    from test_segment_editing import stroke

    cases = populate_batch(viewer, tmp_path)
    actions = viewer.batch_actions
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    choose(viewer, "vascular")
    assert actions.start(cases[0].case_id)
    nav = viewer.navigation.workspace_snapshot()
    checkpoint = actions.batch.store.catalogue.case(cases[0].case_id).current.file_id
    choose(viewer, "standard")
    choose(viewer, "vascular")
    assert actions.batch.active_case_id == cases[0].case_id
    assert viewer.navigation.workspace_snapshot() == nav
    assert viewer.tool_palettes.current_key() == "batch"
    stroke(viewer.controller, [(1., 1.)])
    app.processEvents()
    assert actions.batch.content_dirty()
    choose(viewer, "standard")
    assert actions.batch.content_dirty()
    assert actions.batch.store.catalogue.case(cases[0].case_id).current.file_id == checkpoint
    choose(viewer, "vascular")
    assert actions.save()
    assert not actions.batch.content_dirty()
    assert actions.move(1)
    assert actions.batch.active_case_id == cases[1].case_id
    assert viewer.workspace_manager.active_id == "standard"  # Unconfigured case uses its safe default.
    assert actions.end()
