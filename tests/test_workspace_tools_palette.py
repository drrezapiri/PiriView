"""VASC-02 contextual pages use the existing exclusive palette and state owners."""
from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QAbstractButton, QWidget

from piriview.ui.workspaces.base import WorkspaceDefinition, WorkspaceRegistry
from piriview.ui.workspaces.standard import StandardWorkspace
from test_import_ui import app as app, viewer as viewer
from test_project_ui import populate
from test_viewer_workspaces import choose


def test_registration_content_and_position_use_existing_palette_stack(viewer, app):
    palettes = viewer.tool_palettes
    manager = viewer.workspace_manager
    button = palettes.buttons['workspace']
    page = palettes.pages['workspace']
    assert button.text() == 'Workspace Tools'
    assert button.isHidden() and not page.isVisible()
    assert palettes.current_key() == 'segment'
    assert palettes.selector.indexOf(button) >= 0
    assert not button.icon().isNull() and button.accessibleName() and button.toolTip()
    assert page.widget() is manager.context_area
    assert palettes.stack.indexOf(page) >= 0
    assert palettes.layout().indexOf(manager.context_area) == -1  # no separate top area
    choose(viewer, 'vascular')
    app.processEvents()
    assert button.isVisible() and page.isVisible()
    assert palettes.current_key() == 'workspace'
    assert manager.context_area.currentWidget().title() == 'Vascular'
    texts={b.text() for b in page.findChildren(QAbstractButton)}
    assert {'New Path','Finish Path'} <= texts
    assert not {'Segmentation','Fit image'} & texts
    choose(viewer, 'standard')
    assert button.isHidden() and not page.isVisible()
    assert palettes.current_key() == 'segment'
    button.click()  # an unavailable contextual page cannot be reopened
    assert palettes.current_key() == 'segment'


def test_switch_restores_previous_palette_without_rebuilding_and_remembers_choice(viewer, app):
    palettes = viewer.tool_palettes
    palettes.select('measure')
    original_pages = dict(palettes.pages)
    choose(viewer, 'vascular')
    content = viewer.workspace_manager.context_area.currentWidget()
    assert palettes.current_key() == 'workspace'
    choose(viewer, 'standard')
    assert palettes.current_key() == 'measure'
    choose(viewer, 'vascular')
    assert palettes.current_key() == 'workspace'
    palettes.buttons['segment'].click()  # existing convention: another palette hides this page
    for _ in range(4):
        choose(viewer, 'standard')
        choose(viewer, 'vascular')
        app.processEvents()
        assert palettes.current_key() == 'segment'
        assert viewer.workspace_manager.context_area.currentWidget() is content
    assert palettes.pages == original_pages
    palettes.buttons['workspace'].click()
    assert palettes.current_key() == 'workspace'
    choose(viewer, 'standard')
    choose(viewer, 'vascular')
    assert palettes.current_key() == 'workspace'


def test_manual_panel_hide_survives_refresh_and_workspace_return(viewer, app, tmp_path):
    populate(viewer, tmp_path / 'image.nii')
    choose(viewer, 'vascular')
    toggle = viewer.viewer_toolbar.palettes_button
    toggle.click()
    assert not viewer.tool_palettes.isVisible()
    viewer.controller.select_cell(2)
    viewer.controller.set_slice(2, 1)
    viewer.controller.change_view(2, 'zoom', steps=1)
    assert viewer.workspace_manager.switch('vascular')  # same-workspace selection is not reactivation
    app.processEvents()
    assert not toggle.isChecked() and not viewer.tool_palettes.isVisible()
    choose(viewer, 'standard')
    choose(viewer, 'vascular')
    assert not toggle.isChecked() and not viewer.tool_palettes.isVisible()
    toggle.click()
    assert viewer.tool_palettes.isVisible()
    assert viewer.tool_palettes.current_key() == 'workspace'


def test_repeated_switches_keep_single_page_and_single_action_connection(viewer, tmp_path):
    populate(viewer, tmp_path / 'image.nii')
    choose(viewer, 'vascular')
    page = viewer.tool_palettes.pages['workspace']
    tools = viewer.workspace_manager.context_area.currentWidget()
    count = viewer.workspace_manager.context_area.count()
    for _ in range(10):
        choose(viewer, 'standard')
        choose(viewer, 'vascular')
    assert viewer.tool_palettes.pages['workspace'] is page
    assert viewer.workspace_manager.context_area.currentWidget() is tools
    assert viewer.workspace_manager.context_area.count() == count
    calls = []
    viewer.view_controls.requested.connect(lambda *args: calls.append(args))
    viewer.view_controls.fit.click()
    assert len(calls) == 1


def test_workspace_ui_and_scrolls_never_leak_into_project_presentation(viewer, app, tmp_path):
    populate(viewer, tmp_path / 'image.nii')
    palettes = viewer.tool_palettes
    palettes.select('measure')
    choose(viewer, 'vascular')
    content = viewer.workspace_manager.context_area.currentWidget()
    tall=QWidget(content);tall.setMinimumHeight(2000);content.layout().addWidget(tall);tall.show()
    # Native Windows show/layout and the measured-height relay need a Qt turn
    # after this dynamically inserted fixture becomes visible.
    scroll = palettes.scroll_area('workspace').verticalScrollBar()
    for _ in range(100):
        app.processEvents()
        if scroll.maximum()>0:break
        QTest.qWait(20)
    scroll.setValue(scroll.maximum())
    offset = scroll.value()
    assert offset > 0
    state = viewer.project_presentation()
    assert state.palette == 'measure'
    assert 'workspace' not in state.palette_scrolls
    palettes.restore_presentation(replace(state, palette='segment'))
    assert palettes.current_key() == 'workspace'
    assert viewer.project_presentation().palette == 'segment'
    assert scroll.value() == offset
    choose(viewer, 'standard')
    assert palettes.current_key() == 'segment'
    choose(viewer, 'vascular')
    app.processEvents()
    assert scroll.value() == offset


def test_workspace_tools_can_be_selected_and_scrolled_with_keyboard(viewer, app):
    choose(viewer, 'vascular')
    palettes = viewer.tool_palettes
    palettes.select('segment')
    button = palettes.buttons['workspace']
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    app.processEvents()
    assert palettes.current_key() == 'workspace'
    assert palettes.stack.accessibleName() == 'Workspace Tools palette'


@pytest.mark.parametrize('failure', ['factory', 'tools', 'activate'])
def test_failed_content_never_exposes_palette_and_retry_is_clean(viewer, monkeypatch, failure):
    import piriview.ui.workspaces as workspaces

    original = workspaces._vascular_workspace
    class Broken(StandardWorkspace):
        def create_tools(self, context, parent):
            tools = QLabel('Partial', parent)
            if failure == 'tools':
                raise ValueError('synthetic tools error')
            return tools
        def activate(self):
            raise ValueError('synthetic activation error')
    def factory():
        if failure == 'factory':
            raise ImportError('synthetic optional import error')
        return Broken()
    monkeypatch.setattr(workspaces, '_vascular_workspace', factory)
    viewer.workspace_manager.registry = workspaces.builtin_workspaces()
    combo = viewer.viewer_toolbar.workspace_selector
    combo.setCurrentIndex(combo.findData('vascular'))
    assert combo.currentData() == viewer.workspace_manager.active_id == 'standard'
    assert viewer.tool_palettes.buttons['workspace'].isHidden()
    assert viewer.tool_palettes.current_key() == 'segment'
    monkeypatch.setattr(workspaces, '_vascular_workspace', original)
    viewer.workspace_manager.registry = workspaces.builtin_workspaces()
    choose(viewer, 'vascular')
    assert viewer.tool_palettes.current_key() == 'workspace'
    assert sum(b.text() == 'New Path' for b in viewer.tool_palettes.pages['workspace'].findChildren(QAbstractButton)) == 1


def test_batch_palette_keeps_review_controls_and_context_page_returns_to_it(viewer, app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from test_batch_ui import populate_batch

    cases = populate_batch(viewer, tmp_path)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Discard)
    actions = viewer.batch_actions
    assert actions.start(cases[0].case_id)
    choose(viewer, 'vascular')
    assert viewer.tool_palettes.current_key() == 'batch'  # activation must not steal review controls
    assert viewer.tool_palettes.buttons['workspace'].isVisible()
    nav = viewer.navigation.workspace_snapshot()
    viewer.tool_palettes.buttons['workspace'].click()
    state = viewer.project_presentation()
    assert state.palette in ('segment', 'measure') and 'workspace' not in state.palette_scrolls
    choose(viewer, 'standard')
    assert viewer.tool_palettes.current_key() == 'batch'
    assert viewer.navigation.workspace_snapshot() == nav
    choose(viewer, 'vascular')
    viewer.tool_palettes.buttons['workspace'].click()
    assert actions.move(1)
    assert actions.batch.active_case_id == cases[1].case_id
    assert viewer.workspace_manager.active_id == 'standard'
    assert viewer.tool_palettes.current_key() == 'batch'
    assert actions.end()


def test_generic_content_contract_supports_meaningful_standard_tools_without_vasc_imports(app):
    from PySide6.QtWidgets import QComboBox, QToolButton
    from piriview.ui.palettes import ToolPalettePanel
    from piriview.ui.workspaces.base import WorkspaceContext
    from piriview.ui.workspaces.manager import WorkspaceManager
    from piriview.ui.workspaces.palette import WorkspaceToolsPalette

    class Meaningful(StandardWorkspace):
        def create_tools(self, context, parent):
            return QLabel('Available standard tools', parent)
    registry = WorkspaceRegistry()
    registry.register(WorkspaceDefinition('standard', 'Standard Viewer', Meaningful))
    palettes = ToolPalettePanel()
    palettes.add_palette('segment', 'Segmentation', QWidget())
    selector = QComboBox()
    toggle = QToolButton()
    toggle.setCheckable(True)
    manager = WorkspaceManager(registry, selector, WorkspaceContext(lambda _: None, lambda: None))
    bridge = WorkspaceToolsPalette(manager, palettes, toggle)
    assert bridge.manager is manager
    assert not palettes.buttons['workspace'].isHidden()
    assert palettes.current_key() == 'workspace'
    assert manager.context_area.currentWidget().text() == 'Available standard tools'
    palettes.deleteLater()
    selector.deleteLater()
    toggle.deleteLater()
