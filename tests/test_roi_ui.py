"""Exercise ROI mouse paths, list actions, preferences and project menu restoration."""
from dataclasses import replace
import json
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QDialogButtonBox
from piriview.preferences import ApplicationPreferences, PreferencesService, JsonPreferencesStore
from piriview.preferences.models import MeasurementAppearance
from piriview.ui.preferences_dialog import PreferencesDialog
from piriview.ui.measurement_overlay import measurement_hit, screen_geometry
from piriview.ui.measurement_text import MeasurementTextDialog
from test_project_ui import app, viewer
from test_file_import import open_images, write_nifti
from test_measurement_ui import drag, pixel_position
from test_fusion_ui import move
from test_rois import roi


@pytest.fixture
def roi_viewer(viewer, app, tmp_path):
    descriptor = open_images(viewer.controller, [write_nifti(tmp_path/'large.nii', np.arange(32*32*16, dtype=np.float32).reshape(32, 32, 16))]).descriptors[0]
    for cell in range(4):
        viewer.controller.assign_series_to_cell(descriptor.dataset_id, cell_id=cell)
    viewer.controller.select_cell(2)
    viewer._toggle_cell_maximized(2)
    viewer.tool_palettes.select('measure')
    app.processEvents()
    return viewer


@pytest.mark.parametrize('kind', ['circle', 'ellipse', 'polygon', 'freehand'])
def test_real_mouse_roi_creation_move_and_undo_in_maximized_cell(app, roi_viewer, kind):
    window = roi_viewer
    panel, view, c = window.measurement_presenter, window.viewports[2], window.controller
    panel.roi_buttons[kind].click()
    before = c.navigation.workspace_snapshot()
    start, end = pixel_position(view, 12, 12), pixel_position(view, 16, 18)
    if kind in ('circle', 'ellipse'):
        drag(view, start, end)
    elif kind == 'polygon':
        for row, column in ((8, 8), (8, 20), (20, 20), (20, 8)):
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, row, column))
        assert not c.measurements.records()
        QTest.keyClick(view, Qt.Key.Key_Backspace)
        assert len(c.measurements.draft.points) == 3
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 20, 8))
        QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 20, 8))
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 20, 8))
        assert window.workspace.maximized_cell_id == 2
    else:
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 8, 8))
        for row, column in ((8, 20), (20, 20), (20, 8), (8, 8)):
            move(view, pixel_position(view, row, column))
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 8, 8))
    assert len(c.measurements.records()) == 1
    saved = c.measurements.records()[0]
    assert saved.kind == kind
    assert c.navigation.workspace_snapshot() == before
    assert 'Area' in view.image_label.measurement_overlays[0].text
    panel.select_button.click()
    # Label and shape hits share exactly the painted screen geometry.
    canvas = view.image_label
    overlay = canvas.measurement_overlays[0]
    body = canvas.image_to_widget(16, 12) if kind in ('polygon', 'freehand') else canvas.image_to_widget(12, 12)
    assert measurement_hit(canvas, body)[1] == 'body'
    QTest.mouseMove(view, pixel_position(view, 2, 2))
    QTest.mouseMove(view, (body+canvas.pos()).toPoint())
    assert view.cursor().shape() == Qt.CursorShape.SizeAllCursor
    drag(view, (body+canvas.pos()).toPoint(), (body+canvas.pos()+QPointF(20, 20)).toPoint())
    moved = c.measurements.records()[0]
    assert moved.points != saved.points
    delta = np.subtract(moved.points[0], saved.points[0])
    np.testing.assert_allclose(np.subtract(moved.points, saved.points), np.tile(delta, (len(saved.points), 1)))
    QTest.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert c.measurements.records() == (saved,)
    QTest.keyClick(view, Qt.Key.Key_Delete)
    assert not c.measurements.records()


def test_polygon_enter_cancel_and_saved_tool_roundtrip(app, roi_viewer, tmp_path, monkeypatch):
    window = roi_viewer
    panel, view, c = window.measurement_presenter, window.viewports[2], window.controller
    panel.roi_buttons['polygon'].click()
    for row, column in ((8, 8), (8, 20), (20, 20)):
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, row, column))
    QTest.keyClick(view, Qt.Key.Key_Enter)
    saved = c.measurements.records()
    assert len(saved) == 1
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 3, 3))
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert c.measurements.draft is None
    path = tmp_path/'roi.piriview'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args: (str(path), ''))
    assert window.project_actions.save()
    c.measurement_tools.undo()
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(path), ''))
    monkeypatch.setattr(window.project_actions, '_review', lambda document: QMessageBox.StandardButton.Discard)
    window.project_actions.open()
    assert c.measurements.records() == saved
    assert panel.mode == 'polygon'
    assert window.workspace.maximized_cell_id == 2


def test_list_rename_reorder_delete_and_repeat_recall(app, roi_viewer, monkeypatch):
    window = roi_viewer
    panel, c = window.measurement_presenter, window.controller
    first = roi(c, cell=2)
    second = roi(c, 'ellipse', end=(16, 20), cell=2)
    assert panel.up_button.isEnabled() and not panel.down_button.isEnabled()
    panel.up_button.click()
    assert c.measurements.records() == (second, first)
    def edit(dialog):
        dialog.name.setText('Lesion A')
        dialog.note.setPlainText('Follow-up')
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(MeasurementTextDialog, 'exec', edit)
    panel.text_button.click()
    renamed = c.measurements.records()[0]
    assert renamed.name == 'Lesion A' and renamed.points == second.points
    panel.down_button.click()
    assert c.measurements.records() == (first, renamed)
    for _ in range(2):
        c.navigation.set_window_level(2, 1, 2)
        row = panel.list.item(1)
        QTest.mouseClick(panel.list.viewport(), Qt.MouseButton.LeftButton, pos=panel.list.visualItemRect(row).center())
        assert c.navigation.context(2)['window_width'] == renamed.view.display.window_width
    panel.delete_button.click()
    assert c.measurements.records() == (first,)


def test_roi_preferences_apply_cancel_restart_and_no_pixel_resampling(app, roi_viewer, tmp_path, monkeypatch):
    c = roi_viewer.controller
    item = roi(c, cell=2)
    c.measurement_tools.overlays(2)  # Cache the committed geometry's statistics.
    store = JsonPreferencesStore(tmp_path/'prefs.json')
    service = PreferencesService(store)
    c.preferences = service
    dialog = PreferencesDialog(service.current, c.set_user_preferences)
    dialog.tabs.setCurrentIndex(1)
    dialog.measurement_fields['show_min'].click()
    dialog.fill_opacity.setValue(25)
    dialog.reject()
    assert service.current == ApplicationPreferences()
    dialog = PreferencesDialog(service.current, c.set_user_preferences)
    dialog.measurement_fields['show_min'].setChecked(True)
    dialog.measurement_fields['show_count'].setChecked(True)
    dialog.fill_opacity.setValue(0)
    def fail(*args, **kwargs):
        pytest.fail('Appearance changes must reuse scalar statistics and displayed pixels')
    monkeypatch.setattr(c.imaging, 'slab_plane', fail)
    monkeypatch.setattr(c, 'viewport_frame', fail)
    assert dialog._apply()
    text = c.measurement_tools.overlays(2, service.current.measurements)[0].text
    assert 'Min' in text and 'Pixels' in text
    assert store.load() == service.current
    dialog._reset_measurements()
    assert dialog.draft.measurements == MeasurementAppearance()
    assert dialog._apply()


def test_previous_preferences_migrate_roi_defaults_without_losing_choices(tmp_path):
    path = tmp_path/'old.json'
    path.write_text(json.dumps({'schema_version':3,'theme':'dark','measurements':{
        'color':'#11bb44','selected_color':'#aa99cc','text_color':'#dddddd',
        'show_name':True,'show_note':False,'show_distance':False}}))
    result = JsonPreferencesStore(path).load()
    assert result.measurements.color == '#11bb44' and result.measurements.show_name
    assert result.measurements.show_area and result.measurements.show_mean
    assert result.theme == 'dark'


def test_ctrl_shift_draw_creates_nested_roi_without_moving_existing_shape(app, roi_viewer):
    window = roi_viewer
    c, view, panel = window.controller, window.viewports[2], window.measurement_presenter
    outer = roi(c, start=(16, 16), end=(16, 26), cell=2)
    panel.roi_buttons['circle'].click()
    start, end = pixel_position(view, 16, 16), pixel_position(view, 16, 20)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier, start)
    move(view, end)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier, end)
    assert len(c.measurements.records()) == 2
    assert c.measurements.records()[0] == outer
    assert c.measurements.records()[1].annotation_id != outer.annotation_id
