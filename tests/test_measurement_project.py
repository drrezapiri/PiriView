"""Measurements restore transactionally and older complete workspaces migrate."""
from piriview.project.migrations import CURRENT_PROJECT_FORMAT_VERSION
from dataclasses import replace
import json
import zipfile
import pytest
from piriview.app.oblique import ObliqueWorkspace
from piriview.core.workspace import WorkspacePresentation
from piriview.project import ProjectSerializer
from test_measurements import image_controller, draw
from test_file_import import controller, open_images, write_nifti
from test_project import save, reload_into, rewrite_archive, rich_workspace
from test_project_ui import app, viewer


def test_rulers_roundtrip_native_oblique_hidden_cells_and_keep_service_identity(rich_workspace, tmp_path):
    c, ids, recipe, ui = rich_workspace
    c.set_visible_cells((0, 1, 2, 3))
    first = draw(c, 0, (2, 2), (4, 5))
    workspace = ObliqueWorkspace(c, 1)
    workspace.set_angles((12, -8, 5))
    workspace.commit(0, 1)
    target = c.measurement_tools.target(1)
    middle = tuple((n-1)/2 for n in target.plane.shape)
    second = draw(c, 1, middle, (middle[0]+1, middle[1]+1))
    c.select_cell(2)
    c.set_visible_cells((2,))
    ui = replace(ui, palette="measure", tool="distance")
    path = tmp_path / "rulers.piriview"
    document, resolver = save(c, path, ui)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION
    assert document.measurements == (first, second)
    restored = controller()
    owner = restored.measurements
    reload_into(restored, path, document, resolver)
    assert restored.measurements is owner and restored.measurements.records() == (first, second)
    assert not owner.can_undo and owner.draft is None and owner.selected_id is None
    assert restored.navigation.workspace_snapshot() == c.navigation.workspace_snapshot()
    restored.set_visible_cells((0, 1, 2, 3))
    assert restored.measurement_tools.overlays(0)
    assert restored.measurement_tools.overlays(1)
    assert first.source_id == ids[0] and second.source_id == ids[1]


@pytest.mark.parametrize("version", [2, 3])
def test_old_workspaces_migrate_to_empty_measurements_without_changing_navigation(image_controller, tmp_path, version):
    c = image_controller
    path = tmp_path / "old.piriview"
    save(c, path)
    def legacy(m):
        for mask in m["masks"]:
            for label in mask["labels"]: label.pop("key_contours")
        m.update(project_format_version=version)
        m.pop('segment_selection')
        m.pop('three_d_scene')
        for mask in m['masks']:
            for label in mask['labels']: label.pop('locked')
    rewrite_archive(path, legacy)
    before_bytes = path.read_bytes()
    document = ProjectSerializer.load(path)
    assert document.project_format_version == CURRENT_PROJECT_FORMAT_VERSION and document.measurements == ()
    restored = controller()
    reload_into(restored, path)
    assert restored.navigation.workspace_snapshot() == c.navigation.workspace_snapshot()
    assert path.read_bytes() == before_bytes


@pytest.mark.parametrize("damage", ["kind", "nan", "plane", "duplicate", "source", "outside", "legacy_nonempty"])
def test_invalid_annotations_fail_before_replacing_live_workspace(image_controller, tmp_path, damage):
    c = image_controller
    draw(c)
    expected = c.measurements.records(), c.navigation.workspace_snapshot()
    path = tmp_path / "corrupt.piriview"
    save(c, path)
    def edit(manifest):
        item = manifest["measurements"][0]
        if damage == "kind": item["kind"] = "smart_roi_unknown"
        elif damage == "nan": item["points"][0][0] = float("nan")
        elif damage == "plane": item["plane"]["row_step"] = [0, 0, 0]
        elif damage == "duplicate": manifest["measurements"].append(item)
        elif damage == "source": item["source_id"] = "missing"
        elif damage == "outside": item["points"][1][0] += 10000
        elif damage == "legacy_nonempty": manifest["project_format_version"] = 3
    rewrite_archive(path, edit)
    with pytest.raises(ValueError):
        document, resolver = c.read_project(path)
        c.prepare_project(document, resolver)
    assert (c.measurements.records(), c.navigation.workspace_snapshot()) == expected


def test_stale_project_load_includes_annotation_revision_and_draft(image_controller, tmp_path):
    c = image_controller
    draw(c)
    path = tmp_path / "saved.piriview"
    document, resolver = save(c, path)
    stamp = c.project_stamp()
    prepared = c.prepare_project(document, resolver)
    c.measurement_tools.begin(0, 1, 1)
    with pytest.raises(ValueError, match="Workspace changed"):
        c.commit_project(prepared, path, stamp)
    with pytest.raises(ValueError, match="Finish or cancel"):
        c.capture_project(WorkspacePresentation())
    c.measurement_tools.cancel()
    c.measurement_tools.delete_selected(0)
    c.measurements.put(replace(c.measurements.records()[0], name="Changed"))
    expected = c.measurements.records()
    with pytest.raises(ValueError, match="Workspace changed"):
        c.commit_project(prepared, path, stamp)
    assert c.measurements.records() == expected


def test_add_keeps_measurements_replace_clears_records_history_and_selection(image_controller, tmp_path):
    c = image_controller
    saved = draw(c)
    open_images(c, [write_nifti(tmp_path / "added.nii")])
    assert c.measurements.records() == (saved,) and c.measurements.can_undo
    open_images(c, [write_nifti(tmp_path / "replaced.nii")], replace_workspace=True)
    assert not c.measurements.records() and not c.measurements.can_undo and c.measurements.selected_id is None


def test_measure_palette_and_ruler_tool_restore_through_project_menu(app, viewer, tmp_path, monkeypatch):
    from test_mpr_dicom import write_spatial_series
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    source = tmp_path / "images"
    identity = write_spatial_series(source)
    viewer.controller.open_dicom_folder(source)
    viewer.controller.assign_series_to_cell(identity, cell_id=2)
    draw(viewer.controller, 2)
    viewer.tool_palettes.select("measure")
    viewer.measurement_presenter.ruler_button.click()
    viewer._toggle_cell_maximized(2)
    path = tmp_path / "session.piriview"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    assert viewer.project_actions.save()
    before = viewer.controller.measurements.records()
    viewer.controller.measurement_tools.undo()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    monkeypatch.setattr(viewer.project_actions, "_review", lambda document: QMessageBox.StandardButton.Discard)
    viewer.project_actions.open()
    app.processEvents()
    assert viewer.controller.measurements.records() == before
    assert viewer.measurement_presenter.ruler_button.isChecked()
    assert viewer.tool_palettes.current_key() == "measure"
    assert viewer.measurement_presenter.list.count() == 1
    assert viewer.viewports[2].image_label.measurement_overlays
    assert not viewer.controller.measurements.can_undo
