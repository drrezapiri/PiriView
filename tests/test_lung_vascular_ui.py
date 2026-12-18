"""Retained Vascular view definitions/dirty annotations across Lung presentation."""
from test_vascular_views_ui import app, viewer, cpr_scene, show, ready
from test_viewer_workspaces import choose


def test_cpr_and_unsaved_paths_return_exactly(cpr_scene, app):
    window, ui, cpr, path = cpr_scene
    show(window, cpr, app, 2, 'straightened')
    show(window, cpr, app, 0, 'orthogonal')
    nav = window.navigation.workspace_snapshot()
    annotations = ui.service.annotations
    assert ui.service.dirty
    choose(window, 'lung'); app.processEvents()
    assert not window.controller.derived_views
    assert all(window.navigation.context(i) is None for i in range(4))
    assert ui.service.annotations == annotations and ui.service.dirty
    choose(window, 'vascular'); ready(app, cpr, 0, 2)
    assert set(window.controller.derived_views) == {0, 2}
    assert window.navigation.workspace_snapshot() == nav
    assert ui.service.annotations == annotations and ui.service.dirty
    assert 'Straightened CPR' in window.viewports[2].info_label.text()
