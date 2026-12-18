"""Preferences persist independently; color edits must never navigate or resample."""

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox

from piriview.preferences import ApplicationPreferences, JsonPreferencesStore, OverlayColors, PreferencesService
from piriview.rendering.overlays import LocatorOverlay, ViewportOverlay
from piriview.ui.image_canvas import ImageCanvas
from piriview.ui.main_window import MainWindow
from piriview.ui.preferences_dialog import PreferencesDialog
from test_phase6_ui import app, viewer


COLORS = OverlayColors("#f011dd", "#0bf045", "#a54afa", "#ff7f00")
PREFERENCES = ApplicationPreferences(COLORS)


def test_preference_store_roundtrip_defaults_and_rgb_validation(tmp_path):
    store = JsonPreferencesStore(tmp_path / "config" / "preferences.json")
    assert store.load() == ApplicationPreferences()
    service = PreferencesService(store)
    service.set(PREFERENCES)
    assert PreferencesService(store).current == PREFERENCES
    assert json.loads(store.path.read_text())["schema_version"] == 13
    assert OverlayColors(crosshair="#AAbbCc").crosshair == "#aabbcc"
    for invalid in ("red", "#fff", "#12345600", None, "#gg0000"):
        with pytest.raises(ValueError):
            OverlayColors(crosshair=invalid)


@pytest.mark.parametrize("payload", ['{broken', '[]', '{"schema_version":true}',
    '{"schema_version":1,"overlay_colors":{"crosshair":"red"}}'])
def test_invalid_preferences_fall_back_without_rewriting_file(tmp_path, payload):
    path = tmp_path / "preferences.json"
    path.write_text(payload)
    service = PreferencesService(JsonPreferencesStore(path))
    assert service.current == ApplicationPreferences()
    assert service.warning
    assert path.read_text() == payload


def test_future_schema_is_not_overwritten(tmp_path):
    path = tmp_path / "preferences.json"
    payload = '{"schema_version":99,"future_feature":{"value":42}}'
    path.write_text(payload)
    service = PreferencesService(JsonPreferencesStore(path))
    assert service.current == ApplicationPreferences()
    with pytest.raises(ValueError, match="will not be overwritten"):
        service.set(PREFERENCES)
    assert path.read_text() == payload


def test_failed_atomic_save_preserves_memory_and_previous_file(tmp_path, monkeypatch):
    import piriview.preferences.storage as storage
    store = JsonPreferencesStore(tmp_path / "preferences.json")
    service = PreferencesService(store)
    service.set(PREFERENCES)
    before = store.path.read_bytes()
    def fail_replace(*args):
        raise PermissionError("Settings file is read-only")
    monkeypatch.setattr(storage.os, "replace", fail_replace)
    with pytest.raises(PermissionError):
        service.set(ApplicationPreferences())
    assert service.current == PREFERENCES
    assert store.path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


def test_color_dialog_cancel_apply_reset_and_error_leave_correct_state(app, tmp_path, monkeypatch):
    store = JsonPreferencesStore(tmp_path / "preferences.json")
    service = PreferencesService(store)
    dialog = PreferencesDialog(service.current, service.set)
    dialog.show()
    monkeypatch.setattr("piriview.ui.preferences_dialog.QColorDialog.getColor",
                        lambda *args: QColor(COLORS.crosshair))
    dialog.color_buttons["crosshair"].click()
    assert dialog.draft.overlay_colors.crosshair == COLORS.crosshair
    assert service.current == ApplicationPreferences()
    for button in (*dialog.color_buttons.values(), dialog.reset_button,
                   *dialog.buttons.buttons()):
        assert not button.icon().isNull()
        assert button.toolTip() and button.accessibleName()
    dialog.reject()
    assert not store.path.exists()

    dialog = PreferencesDialog(service.current, service.set)
    dialog.color_buttons["crosshair"].click()
    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
    applied = service.current
    assert applied.overlay_colors.crosshair == COLORS.crosshair
    dialog.reset_button.click()
    assert dialog.draft == ApplicationPreferences()
    dialog.reject()  # Cancel discards the reset, but retains the earlier Apply.
    assert PreferencesService(store).current == applied

    dialog = PreferencesDialog(service.current, service.set)
    monkeypatch.setattr("piriview.ui.preferences_dialog.QColorDialog.getColor", lambda *args: QColor())
    dialog.color_buttons["axial"].click()  # Cancel the picker itself.
    assert dialog.draft == applied
    dialog.reset_button.click()
    dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert PreferencesService(store).current == ApplicationPreferences()

    def fail_save(value):
        raise PermissionError("Read-only location")
    monkeypatch.setattr(store, "save", fail_save)
    dialog = PreferencesDialog(service.current, service.set)
    dialog.show()
    dialog.buttons.button(QDialogButtonBox.StandardButton.Ok).click()
    assert dialog.isVisible()
    assert "not applied" in dialog.message.text()
    assert service.current == ApplicationPreferences()
    dialog.reject()


@pytest.mark.parametrize("orientation", ("axial", "coronal", "sagittal"))
def test_canvas_paints_selected_crosshair_and_locator_colors(app, orientation):
    canvas = ImageCanvas()
    canvas.resize(320, 320)
    pixmap = QPixmap(100, 100)
    pixmap.fill(Qt.GlobalColor.black)
    canvas.setPixmap(pixmap)
    canvas.image_shape = (100, 100)
    canvas.pixel_spacing = (1., 1.)
    overlay = ViewportOverlay((50., 50.), LocatorOverlay((20., 0.), (20., 99.), orientation, orientation))
    canvas.set_overlay(overlay)
    canvas.set_overlay_colors(COLORS)
    canvas.show()
    app.processEvents()
    captured = canvas.grab().toImage()
    # Sample away from labels/intersections; allow anti-aliasing to darken a line.
    def contains_color(point, color):
        target = QColor(color)
        # QWidget geometry is logical; a grab's image contains device pixels.
        scale = captured.devicePixelRatio()
        left, right = round((point.x()-6)*scale), round((point.x()+6)*scale)
        top, bottom = round((point.y()-2)*scale), round((point.y()+2)*scale)
        for y in range(top, bottom+1):
            for x in range(left, right+1):
                actual = captured.pixelColor(x, y)
                if max(abs(actual.red()-target.red()), abs(actual.green()-target.green()),
                       abs(actual.blue()-target.blue())) < 45:
                    return True
        return False
    assert contains_color(canvas.image_to_widget(50, 30), COLORS.crosshair)
    assert contains_color(canvas.image_to_widget(20, 30), COLORS.locator_color(orientation))
    assert canvas._overlay == overlay
    canvas.close()


def test_preferences_repaint_all_cells_without_navigation_or_pixel_work(app, viewer, monkeypatch):
    viewer.crosshair_tool_button.setChecked(True)
    viewer.locator_checkbox.setChecked(True)
    viewer.controller.select_crosshair(0, 1, 2)
    viewer.viewports[2].maximize_requested.emit(2)
    before = viewer.navigation.snapshot()
    overlays = [view.image_label._overlay for view in viewer.viewports]
    revisions = (viewer.imaging.catalog_revision, viewer.imaging.alignment_revision,
                 viewer.controller.segmentation.revision)
    def unexpected_render(*args, **kwargs):
        pytest.fail("Changing overlay colors must not request medical pixels")
    monkeypatch.setattr(viewer.controller, "viewport_frame", unexpected_render)
    viewer.controller.set_user_preferences(PREFERENCES)
    assert viewer.navigation.snapshot() == before
    assert [v.image_label.overlay_colors for v in viewer.viewports] == [COLORS] * 4
    assert [v.image_label._overlay for v in viewer.viewports] == overlays
    assert revisions == (viewer.imaging.catalog_revision, viewer.imaging.alignment_revision,
                          viewer.controller.segmentation.revision)
    assert viewer.preferences_action.text() == "Preferences…"
    assert not viewer.preferences_action.icon().isNull()
    assert viewer.preferences_action.toolTip()


def test_reopen_and_replace_workspace_keep_application_preferences(app, tmp_path):
    from test_import_ui import prepare_masks
    store = JsonPreferencesStore(tmp_path / "config" / "preferences.json")
    first = MainWindow(PreferencesService(store))
    first.controller.set_user_preferences(PREFERENCES)
    first.close()
    window = MainWindow(PreferencesService(store))
    assert all(view.image_label.overlay_colors == COLORS for view in window.viewports)
    scan, choices = prepare_masks(window, tmp_path)
    prepared = window.controller.prepare_import(scan, choices, replace_workspace=True)
    window.controller.commit_import(prepared)
    window.controller.assign_series_to_cell(scan.candidates[0].key, cell_id=0)
    assert window.controller.user_preferences() == PREFERENCES
    assert all(view.image_label.overlay_colors == COLORS for view in window.viewports)
    assert PreferencesService(store).current == PREFERENCES
    window.close()


def test_menu_opens_preferences_without_navigation(app, viewer, monkeypatch):
    before = viewer.navigation.snapshot()
    def inspect_dialog(dialog):
        assert dialog.windowTitle() == "Preferences"
        assert dialog.draft == viewer.controller.user_preferences()
        dialog.reject()
        return 0
    monkeypatch.setattr(PreferencesDialog, "exec", inspect_dialog)
    viewer.preferences_action.trigger()
    assert viewer.navigation.snapshot() == before
