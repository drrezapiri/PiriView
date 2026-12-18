"""LUNG-03.1 real Qt presentation, result selection and case boundaries."""
import os
from pathlib import Path
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea
from piriview.core.events import ViewerEvent
from piriview.ui.workspaces.lung_results import LungResults
from piriview.ui.vascular.section import ToolSection
from test_import_ui import app, viewer
from test_lung_perfusion_ui import loaded, wait_for
from test_lung_workspace import lung, identities
from test_viewer_workspaces import choose


def controls(viewer):
    panel = viewer.workspace_manager.context_area.currentWidget()
    return panel.findChildren(ToolSection), panel.findChild(LungResults)


def select(results, identity):
    item = next(results.list.item(i) for i in range(results.list.count())
                if results.list.item(i).data(Qt.ItemDataRole.UserRole) == identity)
    results.list.scrollToItem(item)
    QTest.mouseClick(results.list.viewport(), Qt.MouseButton.LeftButton,
                     pos=results.list.visualItemRect(item).center())


def test_exclusive_sections_default_reentry_and_state_preservation(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    sections, results = controls(viewer)
    assert [s.toggle.text() for s in sections] == ['Volume Selection','Masking','Segmentation','Postprocessing','Quick Perfusion Defect']
    assert [s.toggle.isChecked() for s in sections] == [True,False,False,False,False]
    sections[2].toggle.click()
    ui.cutoff.setValue(sum(ui.range)/2)
    ui.preview.click();wait_for(app, lambda:ui.image is not None)
    cutoff = ui.cutoff.value();source = ui.source
    before = viewer.controller.segmentation.maps()
    assignments = identities(viewer)
    sections[1].toggle.click()
    assert [s.toggle.isChecked() for s in sections] == [False,True,False,False,False]
    assert ui.preview.isChecked() and ui.flash.isActive()
    sections[1].toggle.click()
    assert not any(s.toggle.isChecked() for s in sections)
    assert ui.cutoff.value() == cutoff and ui.source is source
    assert viewer.controller.segmentation.maps() == before and identities(viewer) == assignments
    assert results.isVisible()
    # Returning from the ordinary palette does not reset accordion state.
    viewer.tool_palettes.select('segment');viewer.tool_palettes.select('workspace')
    assert not any(s.toggle.isChecked() for s in sections)
    choose(viewer,'standard');choose(viewer,'lung')
    assert [s.toggle.isChecked() for s in sections] == [True,False,False,False,False]


def test_generation_refresh_selection_palette_and_no_data_mutation(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    sections, results = controls(viewer)
    c = viewer.controller
    unrelated = replace(ui.source.mask, segmentation_id='seg:unrelated', name='Lung perfusion', association='Reviewed')
    c.segmentation.add_snapshots((unrelated,), expected_revision=c.segmentation.revision)
    c.segment_tools.changed()
    assert results.list.count() == 2
    assert unrelated.segmentation_id in {x[0] for x in c.segmentation_options(0)}
    ui.generate.click()
    assert results.list.count() == 3
    identity = c.segmentation.selected[0]
    assignments = identities(viewer);layout = viewer.workspace.presentation()
    before = {m.segmentation_id:m for m in c.segmentation.maps()}
    select(results, identity)
    assert c.segmentation.selected[0] == identity
    assert all(len(c.viewport_frame(cell).label_planes) == 1 for cell in range(3))
    assert all(c.segmentation.get(i) is m for i,m in before.items())
    assert identities(viewer) == assignments and viewer.workspace.presentation() == layout
    results.edit.click()
    assert viewer.tool_palettes.current_key() == 'segment'
    current = viewer.segment_controls.tree.currentItem()
    assert current.data(0,Qt.ItemDataRole.UserRole)[0] == identity
    assert unrelated.segmentation_id in {viewer.segment_controls.tree.topLevelItem(i).data(0,Qt.ItemDataRole.UserRole)
                                       for i in range(viewer.segment_controls.tree.topLevelItemCount())}
    c.set_segment_visible(0,identity,1,False)
    assert c.segment_display_provider is None
    label_id=c.segmentation.label((identity,1))[1].label_id
    assert not next(l for plane in c.viewport_frame(0).label_planes for l in plane.labels if l.label_id==label_id).visible


def test_workspace_switch_and_missing_result_leave_no_stale_overlays(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    _, results = controls(viewer)
    c = viewer.controller
    select(results, ui.source.mask.segmentation_id)
    selected = c.segmentation.get(results.selected_id)
    choose(viewer,'standard')
    assert c.segment_display_provider is None
    assert c.segmentation.get(selected.segmentation_id) is selected
    choose(viewer,'lung')
    assert c.segment_display_provider is not None
    # Replace with a new case's empty segmentation owner; old IDs must disappear.
    c.segmentation.commit((), replace_workspace=True)
    c._emit(ViewerEvent(topic='segments_changed'))
    assert results.list.count() == 0 and results.selected_id is None
    assert all(not c.viewport_frame(i).label_planes for i in range(3))
    assert not results.edit.isEnabled()


def test_project_reload_rebuilds_membership_and_authoritative_selection(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    ui.generate.click()
    _, results = controls(viewer)
    c = viewer.controller
    identity = viewer.workspace_presentations.current_fusion()
    result_ids = {results.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(results.list.count())}
    selected = c.segmentation.selected
    assignments = identities(viewer)
    path = tmp_path/'lung-results.piriview'
    c.save_project(c.capture_project(viewer.project_presentation()),path)
    document,resolver = c.read_project(path)
    c.commit_project(c.prepare_project(document,resolver),path,c.project_stamp())
    app.processEvents()
    assert results.selected_id == selected[0] and c.segmentation.selected == selected
    assert identities(viewer) == assignments
    assert viewer.workspace_presentations.current_fusion() == identity
    assert {results.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(results.list.count())} == result_ids


def test_results_responsive_and_scrollable_at_normal_and_150(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    sections, results = controls(viewer)
    # Native Windows and Linux font metrics have different row heights. Fill
    # beyond the real maximum viewport capacity instead of assuming nine rows
    # must scroll (Windows fits eleven). Keep real generation and the strict
    # scrollbar/visibility assertions below.
    row_height = results.list.sizeHintForRow(0)
    assert row_height > 0
    needed = results.list.maximumHeight() // row_height + 2
    for _ in range(needed):
        count = results.list.count()
        ui.generate.click()
        assert results.list.count() == count + 1, ui.message.text()
    viewer.resize(1100,700)
    app.processEvents()
    root = Path(os.environ.get('LUNG_SCREENSHOT_DIR', tmp_path));root.mkdir(exist_ok=True)
    for section in sections:
        section.toggle.setChecked(True)
        app.processEvents()
        assert results.isVisible() and results.edit.isVisible() and results.delete.isVisible()
        assert results.list.verticalScrollBar().maximum() > 0
        assert results.edit.width() >= results.edit.minimumSizeHint().width()
        scroll = viewer.tool_palettes.scroll_area('workspace')
        position = results.mapTo(scroll.viewport(), results.rect().topLeft())
        assert position.y() >= 0
        assert position.y()+results.height() <= scroll.viewport().height()
        assert scroll.horizontalScrollBar().maximum() == 0
        viewer.grab().save(str(root/f'lung031-{section.toggle.text().replace(" ","-")}-{os.environ.get("QT_SCALE_FACTOR","1")}.png'))


def test_read_only_selection_and_source_replacement(viewer, app, tmp_path, monkeypatch):
    import pytest
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    _, results = controls(viewer)
    c = viewer.controller
    identity = ui.source.mask.segmentation_id
    original_fusion = ui.source.background.masked_metadata['fusion_id']
    c.segmentation.set_read_only_masks((identity,))
    select(results, identity)
    assert c.segmentation.selected[0] == identity
    assert all(c.viewport_frame(i).label_planes for i in range(3))
    results.edit.click()
    with pytest.raises(ValueError, match='Reference-only'):
        c.segmentation.update_label((identity,1), name='Cannot edit')
    viewer.workspace_presentations.load_fusion(original_fusion)
    assert results.list.count() == 0 and results.selected_id is None
    assert not results.edit.isEnabled()
    # The ordinary palette retains ordinary compatible anatomical overlays.
    assert c.segment_display_provider is None


def test_result_selection_preserves_undo_and_reveals_hidden_labels_again(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    _, results = controls(viewer)
    ui.generate.click()
    c = viewer.controller
    identity = c.segmentation.selected[0]
    c.segmentation.update_label((identity,1), name='Edited label')
    c.segment_tools.changed()
    assert c.segmentation.can_undo
    select(results, ui.source.mask.segmentation_id)
    select(results, identity)
    assert c.segmentation.can_undo
    c.segmentation.history()
    assert c.segmentation.label((identity,1))[1].name == 'Perfusion defect'
    c.segment_tools.changed()
    results.edit.click()
    c.set_segment_visible(0, identity,1,False)
    c.set_segment_visible(0, identity,2,False)
    label_ids={l.label_id for l in c.segmentation.get(identity).labels}
    assert not any(l.visible for p in c.viewport_frame(0).label_planes for l in p.labels if l.label_id in label_ids)
    viewer.tool_palettes.select('workspace')
    select(results, identity)  # Same current row: must reveal again on click.
    assert all(l.visible for l in c.viewport_frame(0).label_planes[0].labels)
    assert not any(l.visible for l in c.segmentation.get(identity).labels)


def test_reentry_resets_section_scroll_without_changing_source_choices(viewer, app, tmp_path):
    from PySide6.QtWidgets import QComboBox
    panel = lung(viewer)
    combos = panel.findChildren(QComboBox)
    choices = tuple(w.currentData() for w in combos)
    sections, results = controls(viewer)
    inner = panel.findChild(QScrollArea)
    viewer.resize(1100,700);app.processEvents()
    inner.verticalScrollBar().setValue(inner.verticalScrollBar().maximum())
    sections[0].toggle.setChecked(False)
    choose(viewer,'standard');choose(viewer,'lung')
    app.processEvents()
    assert inner.verticalScrollBar().value() == 0
    assert sections[0].toggle.isChecked()
    assert tuple(w.currentData() for w in combos) == choices


def test_case_clear_discards_results_and_inactive_overlay_policy(viewer, app, tmp_path, monkeypatch):
    ui = loaded(viewer, app, tmp_path, monkeypatch)
    _, results = controls(viewer)
    ui.generate.click()
    assert results.list.count() == 3
    viewer.controller.clear_workspace(reviewed=True)
    app.processEvents()
    assert results.list.count() == 0 and results.selected_id is None
    assert identities(viewer) == (None,)*4
    choose(viewer,'standard')
    assert viewer.controller.segment_display_provider is None
    choose(viewer,'vascular')
    assert viewer.controller.segment_display_provider is None
    choose(viewer,'lung')
    assert results.list.count() == 0
    assert all(viewer.controller.viewport_frame(i) is None for i in range(3))
