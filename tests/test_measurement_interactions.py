"""Recall, rigid moves and label edits cross Nav2, storage and presentation boundaries."""
from dataclasses import replace
import json
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QDialogButtonBox
from piriview.app.oblique import ObliqueWorkspace
from piriview.core.slab import SlabMode, SlabSettings
from piriview.core.view_transform import ViewTransform
from piriview.preferences import ApplicationPreferences, JsonPreferencesStore, PreferencesService
from piriview.preferences.models import MeasurementAppearance
from piriview.ui.measurement_overlay import screen_geometry, measurement_hit
from piriview.ui.measurement_text import MeasurementTextDialog
from piriview.ui.preferences_dialog import PreferencesDialog
from test_measurements import image_controller, draw
from test_measurement_ui import app, viewer, pixel_position, drag
from test_file_import import controller, open_images, write_nifti
from test_project import save, reload_into, rewrite_archive


@pytest.mark.parametrize("orientation", ["axial", "coronal", "sagittal"])
def test_recall_changes_only_addressed_cell_even_with_sync(image_controller, orientation):
    c = image_controller
    c.set_orientation(0, orientation)
    item = draw(c, 0, (0, 0), (2, 3))
    for cell in (0, 1, 2):
        c.set_scroll_sync_member(cell, True)
    c.set_scroll_sync_enabled(True)
    c.select_cell(2)
    c.set_slab(2, SlabSettings(SlabMode.MIP, 8))
    c.change_view(2, "zoom", steps=3)
    c.change_view(2, "pan", x=.3, y=.2)
    c.set_visible_cells((2,))
    before = c.navigation.workspace_snapshot()
    c.measurement_tools.recall(2, item.annotation_id)
    after = c.navigation.workspace_snapshot()
    assert c.active_cell_id() == 2
    for index in (0, 1, 3):
        assert before['cells'][index] == after['cells'][index]
    assert c.navigation.state(2).orientation == orientation
    assert c.navigation.state(2).slice_index == item.view.slice_index
    assert c.navigation.slab_settings(2).mode == SlabMode.OFF
    assert c.navigation.view_transform(2) == ViewTransform()
    for key in ('window_width', 'window_center', 'pet_min', 'pet_max'):
        assert before['cells'][2]['context'].get(key) == after['cells'][2]['context'].get(key)
    assert c.measurement_tools.overlays(2)
    assert c.measurements.records() == (item,)


@pytest.fixture
def oblique_ruler(tmp_path):
    c = controller()
    image = open_images(c, [write_nifti(tmp_path/'image.nii', np.zeros((24, 24, 24), np.float32))]).descriptors[0]
    c.assign_series_to_cell(image.dataset_id, cell_id=0)
    plan = ObliqueWorkspace(c, 0)
    plan.set_angles((21, -13, 17))
    plan.set_step(1.7)
    plan.commit(0, 0)
    middle = tuple((n-1)/2 for n in c.measurement_tools.target(0).plane.shape)
    return c, draw(c, 0, middle, (middle[0]+2, middle[1]+3))


def test_oblique_recall_restores_exact_stack_after_another_plan(oblique_ruler):
    c, item = oblique_ruler
    saved = c.navigation.state(0).oblique
    plan = ObliqueWorkspace(c, 0)
    plan.set_angles((-20, 4, -31))
    plan.commit(0, 0)
    assert c.navigation.state(0).oblique != saved
    c.measurement_tools.recall(0, item.annotation_id)
    assert c.navigation.state(0).oblique == saved
    assert c.measurement_tools.overlays(0)


@pytest.mark.parametrize("handle", ["body", "label"])
def test_translation_and_label_drafts_keep_geometry_and_have_one_undo(image_controller, handle):
    c = image_controller
    item = draw(c, 0, (1, 1), (2, 3))
    start = (1.5, 2.)
    anchor = (2.5, 2.)
    original_nav = c.navigation.workspace_snapshot()
    c.measurement_tools.begin(0, *start, item.annotation_id, handle, anchor)
    for delta in (.1, .2, .3):
        c.measurement_tools.move(0, start[0]+delta, start[1]+delta)
    assert c.measurements.records() == (item,)
    c.measurement_tools.move(0, 2., 2.5, finish=True)
    moved = c.measurements.records()[0]
    assert moved.length_mm == pytest.approx(item.length_mm)
    assert c.navigation.workspace_snapshot() == original_nav
    if handle == 'body':
        assert moved.points != item.points
        np.testing.assert_allclose(np.subtract(moved.points[0], item.points[0]), np.subtract(moved.points[1], item.points[1]))
    else:
        assert moved.points == item.points and moved.label_position is not None
    c.measurement_tools.undo()
    assert c.measurements.records() == (item,)
    c.measurement_tools.redo()
    assert c.measurements.records() == (moved,)


def test_body_drag_clamps_both_endpoints_and_moves_custom_label(image_controller):
    c = image_controller
    item = draw(c, 0, (1, 1), (2, 3))
    item = replace(item, label_position=item.plane.geometry.patient_point(1, 0))
    c.measurements.put(item)
    c.measurement_tools.begin(0, 1.5, 2, item.annotation_id, 'body')
    c.measurement_tools.move(0, 3.4, 4.4, finish=True)
    moved = c.measurements.records()[0]
    assert moved.length_mm == pytest.approx(item.length_mm)
    np.testing.assert_allclose(np.subtract(moved.label_position,item.label_position),np.subtract(moved.points[0],item.points[0]))
    for point in moved.points:
        row, col, _ = moved.plane.geometry.pixel_coordinates(point)
        assert -.500001 <= row <= 3.500001 and -.500001 <= col <= 4.500001


def test_name_note_and_labels_roundtrip_and_reject_corrupt_recall(oblique_ruler, tmp_path):
    c, item = oblique_ruler
    target = c.measurement_tools.target(0)
    c.measurement_tools.edit_text(0, item, 'Lesion A', 'Follow-up target', target)
    original = c.measurements.records()[0]
    c.measurements.put(replace(original, label_position=original.plane.geometry.patient_point(12, 14)))
    expected = c.measurements.records()
    path = tmp_path/'labels.piriview'
    document, resolver = save(c, path)
    restored = controller()
    reload_into(restored, path, document, resolver)
    assert restored.measurements.records() == expected
    assert not restored.measurements.can_undo
    restored.set_orientation(0, 'axial')
    restored.measurement_tools.recall(0, item.annotation_id)
    assert restored.navigation.state(0).oblique == item.view.oblique
    rewrite_archive(path, lambda p: p['measurements'][0]['view'].update(slice_index=0))
    with pytest.raises(ValueError):
        reload_into(restored, path)
    assert restored.measurements.records() == expected


@pytest.mark.parametrize('oblique', [False, True])
def test_format4_rulers_keep_points_and_recover_recall(oblique_ruler, tmp_path, oblique):
    c, item = oblique_ruler
    if not oblique:
        c.set_orientation(0, 'coronal')
        item = draw(c, 0, (2, 3), (5, 6))
        c.measurements.restore((item,))
    path = tmp_path/'dev29.piriview'
    save(c, path)
    def old(p):
        p['project_format_version'] = 4
        p.pop('segment_selection')
        p.pop('three_d_scene')
        for mask in p['masks']:
            for label in mask['labels']: label.pop('locked')
        for record in p['measurements']:
            for key in ('label_position','note','view','analysis','extra_contours'):record.pop(key)
    rewrite_archive(path, old)
    before = path.read_bytes()
    restored = controller()
    reload_into(restored, path)
    migrated = restored.measurements.records()[0]
    assert migrated.points == item.points and migrated.view is None
    restored.set_orientation(0, 'axial')
    restored.measurement_tools.recall(0, migrated.annotation_id)
    assert restored.measurement_tools.overlays(0)
    assert path.read_bytes() == before


def test_stale_text_editor_and_body_draft_leave_original(image_controller):
    c = image_controller
    item = draw(c)
    target = c.measurement_tools.target(0)
    c.measurement_tools.begin(0, 1, 1.5, item.annotation_id, 'body')
    c.set_slice(0, 0)
    c.measurement_tools.move(0, 2, 2, finish=True)
    with pytest.raises(ValueError, match='changed'):
        c.measurement_tools.edit_text(0, item, 'stale', '', target)
    assert c.measurements.records() == (item,)


def test_actual_list_click_recalls_again_when_same_row_selected(app, viewer):
    c = viewer.controller
    item = draw(c)
    viewer.tool_palettes.select('measure')
    c.set_orientation(0, 'coronal')
    panel = viewer.measurement_presenter
    row = panel.list.item(0)
    for unused in range(2):
        QTest.mouseClick(panel.list.viewport(), Qt.MouseButton.LeftButton, pos=panel.list.visualItemRect(row).center())
        assert c.navigation.state(0).orientation == item.view.orientation
        assert c.navigation.state(0).slice_index == item.view.slice_index
        c.set_orientation(0, 'coronal')
    assert panel.list.item(0) is row


def test_hover_move_text_edit_and_doubleclick_do_not_maximize(app, viewer, monkeypatch):
    c = viewer.controller
    item = draw(c, 0, (1, 1), (2, 3))
    viewer.tool_palettes.select('measure')
    view = viewer.viewports[0]
    # No tool is armed: existing geometry is still directly editable.
    midpoint = pixel_position(view, 1.5, 2)
    QTest.mouseMove(view, midpoint)
    assert view.cursor().shape() == Qt.CursorShape.SizeAllCursor
    drag(view, midpoint, pixel_position(view, 1.7, 2.2))
    moved = c.measurements.records()[0]
    assert moved.points != item.points and moved.length_mm == pytest.approx(item.length_mm)
    start, end, label = screen_geometry(view.image_label, view.image_label.measurement_overlays[0])
    label_point = (label.center()+view.image_label.pos()).toPoint()
    QTest.mouseMove(view, label_point)
    assert view.cursor().shape() == Qt.CursorShape.OpenHandCursor
    assert measurement_hit(view.image_label, label.center())[1] == 'label'
    endpoint = (start+view.image_label.pos()).toPoint()
    QTest.mouseMove(view, endpoint)
    assert view.cursor().shape() in (Qt.CursorShape.SizeHorCursor,Qt.CursorShape.SizeVerCursor,Qt.CursorShape.SizeFDiagCursor,Qt.CursorShape.SizeBDiagCursor)
    drag(view, label_point, label_point+pixel_position(view, 1, 1)-pixel_position(view, .5, .5))
    labeled = c.measurements.records()[0]
    assert labeled.label_position is not None and labeled.points == moved.points
    def edit(dialog):
        dialog.name.setText('Target 1')
        dialog.note.setPlainText('Check at follow-up')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(MeasurementTextDialog, 'exec', edit)
    _, _, label = screen_geometry(view.image_label, view.image_label.measurement_overlays[0])
    visible = c.navigation.visible_cell_ids()
    QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=(label.center()+view.image_label.pos()).toPoint())
    assert c.navigation.visible_cell_ids() == visible
    assert c.measurements.records()[0].note == 'Check at follow-up'
    assert c.measurements.records()[0].length_mm == labeled.length_mm
    c.measurement_tools.undo()
    assert c.measurements.records() == (labeled,)


def test_preferences_contents_persist_repaint_and_failed_save_is_atomic(app, viewer, tmp_path, monkeypatch):
    item = draw(viewer.controller)
    viewer.controller.measurements.put(replace(item, name='Target', note='Review'))
    style = MeasurementAppearance('#123456','#22aa88','#eeeeee',True,True,False)
    prefs = replace(viewer.controller.user_preferences(), measurements=style)
    store = JsonPreferencesStore(tmp_path/'preferences.json')
    service = PreferencesService(store)
    service.set(prefs)
    assert PreferencesService(store).current == prefs
    def fail(*args, **kwargs):pytest.fail('Preferences must not resample')
    monkeypatch.setattr(viewer.controller, 'viewport_frame', fail)
    before = viewer.navigation.workspace_snapshot()
    viewer.controller.set_user_preferences(prefs)
    assert viewer.navigation.workspace_snapshot() == before
    canvas = viewer.viewports[0].image_label
    assert canvas.measurement_appearance == style
    assert canvas.measurement_overlays[0].text == 'Target\nReview'
    dialog = PreferencesDialog(service.current, service.set)
    dialog.measurement_fields['show_distance'].click()
    assert service.current == prefs
    dialog.reject()
    def fail_save(*args):raise PermissionError('Read only')
    monkeypatch.setattr(store,'save',fail_save)
    dialog = PreferencesDialog(service.current, service.set)
    dialog.measurement_fields['show_distance'].click()
    assert not dialog._apply()
    assert service.current == prefs
    dialog.reject()


@pytest.mark.parametrize('version', [1,2])
def test_old_preferences_preserve_colors_and_theme(tmp_path, version):
    path = tmp_path/'prefs.json'
    path.write_text(json.dumps(dict(schema_version=version,overlay_colors={'crosshair':'#123456'},theme='dark')))
    prefs = JsonPreferencesStore(path).load()
    assert prefs.overlay_colors.crosshair == '#123456'
    assert prefs.theme == ('dark' if version==2 else 'system')
    assert prefs.measurements == MeasurementAppearance()


def test_oblique_body_translation_stays_on_plane_and_keeps_length(oblique_ruler):
    c, item = oblique_ruler
    target = c.measurement_tools.target(0)
    start = target.plane.geometry.pixel_coordinates(item.points[0])[:2]
    c.measurement_tools.begin(0,*start,item.annotation_id,'body')
    c.measurement_tools.move(0,start[0]+3,start[1]-2,finish=True)
    moved = c.measurements.records()[0]
    assert moved.points != item.points and moved.length_mm == pytest.approx(item.length_mm)
    assert all(item.plane.geometry.pixel_coordinates(p)[2] < 1e-5 for p in moved.points)
    assert moved.view == item.view


from test_fusion_ui import viewer as fusion_viewer, create_fusion


def test_recall_in_fusion_retains_recipe_and_pet_settings(app, fusion_viewer):
    w, identities = fusion_viewer
    c = w.controller
    item = draw(c,0,(2,2),(4,5))
    create_fusion(app,w)
    c.set_orientation(2,'coronal')
    c.set_slab(2,SlabSettings(SlabMode.MIP,12))
    before = c.navigation.workspace_snapshot()
    fusion = c.navigation.fusion_display(2)
    c.measurement_tools.recall(2,item.annotation_id)
    after = c.navigation.workspace_snapshot()
    for index in (0,1,3):assert after['cells'][index] == before['cells'][index]
    assert c.navigation.fusion_display(2) == fusion
    assert after['cells'][2]['context']['dataset_id'] == before['cells'][2]['context']['dataset_id']
    assert w.viewports[2].image_label.measurement_overlays
    assert not w.viewports[1].image_label.measurement_overlays


def test_measurement_actions_wrap_in_narrow_palette(app, viewer):
    draw(viewer.controller)
    viewer.tool_palettes.select('measure')
    viewer.tool_palettes.setFixedWidth(180)
    viewer.show()
    app.processEvents()
    panel = viewer.measurement_presenter
    for button in (panel.select_button,panel.ruler_button,panel.text_button,panel.undo_button,panel.redo_button,panel.delete_button):
        right = button.mapTo(panel.panel,button.rect().bottomRight()).x()
        assert right < panel.panel.width()
    assert panel.undo_button.mapTo(panel.panel,panel.undo_button.rect().topLeft()).y() > panel.ruler_button.mapTo(panel.panel,panel.ruler_button.rect().topLeft()).y()
