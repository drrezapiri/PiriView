"""Exercise save/open menu workflows against the live Qt shell."""
from PySide6.QtWidgets import QFileDialog, QMessageBox
from piriview.ui.collage import CollageLayout
from piriview.ui.project_actions import SourceRecoveryDialog
from test_import_ui import app, viewer
from test_file_import import open_images, write_nifti


def populate(window, path):
    descriptor = open_images(window.controller, [write_nifti(path)]).descriptors[0]
    for i in range(4):
        window.controller.assign_series_to_cell(descriptor.dataset_id, cell_id=i)
        window.controller.set_slice(i, i)
    return descriptor


def test_menu_save_cancel_load_and_restore_maximized_collage(viewer, app, tmp_path, monkeypatch):
    populate(viewer, tmp_path/'image.nii')
    viewer.layout_buttons.setCurrentIndex(viewer.layout_buttons.findData(CollageLayout.ONE_PLUS_TWO))
    viewer.controller.change_view(2, 'zoom', steps=2)
    viewer.controller.change_view(2, 'pan', x=.15, y=.1)
    viewer.crosshair_tool_button.setChecked(True)
    viewer.locator_checkbox.setChecked(True)
    viewer.controller.select_crosshair(2, 1, 1)
    viewer.tool_palettes.select('segment')
    viewer._toggle_cell_maximized(2)
    app.processEvents()
    nav = viewer.navigation.workspace_snapshot()
    ui = viewer.project_presentation()
    path = tmp_path/'session.piriview'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    assert viewer.project_actions.save()
    assert viewer.controller.projects.path == str(path)
    # Replace image workspace, preserving the application preference service.
    old_prefs = viewer.controller.preferences
    replacement = write_nifti(tmp_path/'new.nii')
    open_images(viewer.controller, [replacement], replace_workspace=True)
    assert viewer.controller.projects.path is None
    before = viewer.navigation.workspace_snapshot()
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(path), ''))
    monkeypatch.setattr(viewer.project_actions, '_review', lambda document: QMessageBox.StandardButton.Cancel)
    viewer.project_actions.open()
    assert viewer.navigation.workspace_snapshot() == before
    monkeypatch.setattr(viewer.project_actions, '_review', lambda document: QMessageBox.StandardButton.Discard)
    viewer.project_actions.open()
    app.processEvents()
    assert viewer.controller.preferences is old_prefs
    assert viewer.navigation.workspace_snapshot() == nav
    assert viewer.workspace.maximized_cell_id == 2
    assert viewer.tool_palettes.current_key() == ui.palette
    assert viewer.crosshair_tool_button.isChecked() and viewer.locator_checkbox.isChecked()
    assert viewer.viewports[2].isVisible() and not viewer.viewports[0].isVisible()
    assert not viewer.viewports[2].image_label.pixmap().isNull()
    viewer._toggle_cell_maximized(2)
    assert viewer.workspace.mode == CollageLayout.ONE_PLUS_TWO
    assert viewer.navigation.visible_cell_ids() == (0, 1, 2)
    assert viewer.navigation.context(3) == nav['cells'][3]['context']


def test_cancel_save_and_missing_source_recovery_leave_live_workspace(viewer, tmp_path, monkeypatch):
    descriptor = populate(viewer, tmp_path/'image.nii')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: ('', ''))
    assert not viewer.project_actions.save()
    assert viewer.controller.projects.path is None
    path = tmp_path/'session.piriview'
    viewer.controller.save_project(viewer.controller.capture_project(viewer.project_presentation()), path)
    original = tmp_path/'image.nii'
    relocated = tmp_path/'renamed.nii'
    original.rename(relocated)
    document, resolver = viewer.controller.read_project(path)
    dialog = SourceRecoveryDialog(resolver, viewer)
    assert not dialog.continue_button.isEnabled()
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(relocated), ''))
    dialog.locate()
    assert dialog.continue_button.isEnabled()
    dialog.reject()
    dialog.deleteLater()
    assert viewer.controller.series_catalog()[0] == descriptor
    assert viewer.controller.projects.path is None
