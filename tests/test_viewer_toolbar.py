"""The new shell must keep cell targeting, source identity and dismissal reliable."""
from dataclasses import replace
import json
import pydicom
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialogButtonBox

from piriview.app.identity import cell_identity
from piriview.preferences import ApplicationPreferences, JsonPreferencesStore, PreferencesService
from piriview.ui.main_window import MainWindow
from piriview.ui.oblique_window import ObliqueWindow
from piriview.ui.preferences_dialog import PreferencesDialog
from piriview.ui.theme import application_theme
from test_import_ui import app, viewer
from test_file_import import open_images, write_nifti
from test_mpr_dicom import write_spatial_series
from test_project_ui import populate
from test_fusion_ui import viewer as fusion_viewer, create_fusion


def test_identity_follows_selected_source_without_guessing_or_reading_pixels(app, viewer, tmp_path, monkeypatch):
    folder = tmp_path / "dicom"
    dataset_id = write_spatial_series(folder)
    for path in folder.glob("*.dcm"):
        ds = pydicom.dcmread(path)
        ds.PatientID = "DEMO-001"
        ds.PatientName = "Demo^Patient"
        ds.StudyDate = "20260821"
        ds.save_as(path, enforce_file_format=True)
    viewer.controller.open_dicom_folder(folder)
    viewer.controller.assign_series_to_cell(dataset_id, cell_id=2)
    viewer.controller.select_cell(2)
    values = viewer.identity_bar.values
    assert values["patient_id"].text() == "DEMO-001"
    assert values["patient_name"].text() == "Demo^Patient"
    assert values["study_date"].text() == "21 Aug 2026"
    assert values["modality"].text() == "CT"
    assert values["cell_id"].text() == "View 3"
    def unexpected(*args, **kwargs):
        pytest.fail("The identity bar must use loaded metadata only")
    with monkeypatch.context() as scoped:
        scoped.setattr(viewer.controller, "viewport_frame", unexpected)
        scoped.setattr(pydicom, "dcmread", unexpected)
        assert cell_identity(viewer.controller, 2).patient_id == "DEMO-001"
        viewer.identity_bar.set_identity(cell_identity(viewer.controller, 2))
    descriptor = open_images(viewer.controller, [write_nifti(tmp_path / "DEMO-001-CT.nii")]).descriptors[0]
    viewer.controller.assign_series_to_cell(descriptor.dataset_id, cell_id=2)
    assert values["patient_id"].text() == "—"
    assert values["study_date"].text() == "—"
    assert values["modality"].text() == "IMAGE"


def test_fusion_identity_names_both_sources(app, fusion_viewer):
    window, ids = fusion_viewer
    create_fusion(app, window)
    identity = cell_identity(window.controller, 2)
    assert identity.modality == "CT + PT"
    assert " | " in identity.series
    window.controller.select_cell(1)
    assert window.identity_bar.values["modality"].text() == "PT"


def test_nested_colormap_picker_stays_usable_inside_attached_panel(app, fusion_viewer):
    window, _ = fusion_viewer
    create_fusion(app, window)
    window.viewer_toolbar.open_panel("fusion")
    combo = window.fused_pet_controls.colormap_combo
    combo.showPopup()
    app.processEvents()
    index = combo.model().index(1, 0)
    QTest.mouseClick(combo.view().viewport(), Qt.MouseButton.LeftButton,
                     pos=combo.view().visualRect(index).center())
    app.processEvents()
    assert combo.currentIndex() == 1
    assert window.navigation.pet_display(2).colormap == combo.itemData(1)
    assert window.viewer_toolbar.panels["fusion"].isVisible()


def test_toolbar_targets_maximized_cell_and_oblique_opens_full_planner(app, viewer, tmp_path, monkeypatch):
    populate(viewer, tmp_path / "image.nii")
    viewer._toggle_cell_maximized(2)
    before = viewer.navigation.workspace_snapshot()
    viewer.view_controls.plus.click()
    assert viewer.navigation.view_transform(2).zoom == 1.2
    assert viewer.navigation.workspace_snapshot()["cells"][0] == before["cells"][0]
    viewer.view_controls.fit.click()
    assert viewer.navigation.workspace_snapshot() == before
    calls = []
    def inspect(dialog):
        calls.append(dialog)
        assert len(dialog.views) == 3
        assert dialog.target_combo.currentData() == 2
        assert dialog.minimumWidth() > 500
        assert not any(p.isVisible() for p in viewer.viewer_toolbar.panels.values())
        dialog.reject()
        return 0
    monkeypatch.setattr(ObliqueWindow, "exec", inspect)
    viewer.viewer_toolbar.open_panel("display")
    viewer.viewer_toolbar.oblique_button.click()
    assert len(calls) == 1
    assert viewer.navigation.workspace_snapshot() == before
    assert not viewer.viewer_toolbar.oblique_button.isChecked()


def test_panels_close_on_toggle_escape_close_and_target_change(app, viewer, tmp_path):
    populate(viewer, tmp_path / "image.nii")
    toolbar = viewer.viewer_toolbar
    before = viewer.navigation.workspace_snapshot()
    for key in ("display", "sync", "crosshair", "slab", "fusion"):
        panel = toolbar.panels[key]
        QTest.mouseClick(panel.anchor, Qt.MouseButton.LeftButton)
        app.processEvents()
        assert panel.isVisible()
        assert panel.frameGeometry().top() >= panel.anchor.mapToGlobal(QPoint(0, panel.anchor.height())).y()
        assert panel.screen().availableGeometry().contains(panel.frameGeometry())
        QTest.mouseClick(panel.anchor, Qt.MouseButton.LeftButton)
        assert not panel.isVisible()
        panel.anchor.click()
        QTest.keyClick(panel, Qt.Key.Key_Escape)
        assert not panel.isVisible()
        panel.anchor.click()
        panel.close_button.click()
        assert not panel.isVisible()
        panel.anchor.click()
        QTest.mouseClick(viewer, Qt.MouseButton.LeftButton, pos=QPoint(5, viewer.height() - 5))
        assert not panel.isVisible()
    assert viewer.navigation.workspace_snapshot() == before
    toolbar.open_panel("display")
    toolbar.panels["sync"].anchor.click()
    assert toolbar.panels["sync"].isVisible()
    assert not toolbar.panels["display"].isVisible()
    toolbar.close_panels()
    toolbar.open_panel("display")
    viewer.controller.select_cell(2)
    assert not toolbar.panels["display"].isVisible()
    toolbar.open_panel("display")
    assert toolbar.panels["display"].title.text().endswith("View 3")
    viewer.controller.assign_series_to_cell(viewer.controller.series_catalog()[0].dataset_id, cell_id=2)
    assert not toolbar.panels["display"].isVisible()


@pytest.mark.parametrize("width,points", [(900, 10), (900, 16), (1280, 12)])
def test_toolbar_and_fusion_popup_fit_small_windows_and_large_fonts(app, fusion_viewer, width, points):
    window, _ = fusion_viewer
    create_fusion(app, window)
    old_font = app.font()
    try:
        font = QFont(old_font)
        font.setPointSize(points)
        app.setFont(font)
        window.resize(width, 700)
        app.processEvents()
        toolbar = window.viewer_toolbar
        for item in toolbar.flow.items:
            assert toolbar.rect().contains(item.widget().geometry())
        toolbar.open_panel("fusion")
        app.processEvents()
        panel = toolbar.panels["fusion"]
        assert panel.screen().availableGeometry().contains(panel.frameGeometry())
        assert panel.scroll.horizontalScrollBar().maximum() == 0
        for widget in (window.fused_pet_controls.minimum_edit, window.fused_pet_controls.maximum_edit,
                       window.edit_alignment_button):
            panel.scroll.ensureWidgetVisible(widget)
            app.processEvents()
            rect = panel.scroll.viewport().rect()
            assert rect.contains(widget.mapTo(panel.scroll.viewport(), widget.rect().center()))
    finally:
        window.viewer_toolbar.close_panels()
        app.setFont(old_font)


def test_theme_migrates_colors_and_apply_cancel_never_changes_navigation(app, viewer, tmp_path, monkeypatch):
    path = tmp_path / "prefs.json"
    path.write_text(json.dumps({"schema_version": 1, "overlay_colors": {"crosshair": "#abcdef"}}))
    service = PreferencesService(JsonPreferencesStore(path))
    assert service.current.theme == "system" and service.current.overlay_colors.crosshair == "#abcdef"
    dialog = PreferencesDialog(service.current, service.set)
    dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("dark"))
    dialog.reject()
    assert service.current.theme == "system"
    dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).click()
    assert PreferencesService(JsonPreferencesStore(path)).current.theme == "dark"
    dialog.reset_button.click()
    assert dialog.draft.theme == "dark"  # Color reset does not change theme.
    before = viewer.navigation.workspace_snapshot()
    manager = application_theme()
    original = viewer.controller.user_preferences()
    def unexpected(*args, **kwargs):
        pytest.fail("Theme edits must not request medical pixels")
    monkeypatch.setattr(viewer.controller, "viewport_frame", unexpected)
    try:
        for theme in ("dark", "light"):
            viewer.controller.set_user_preferences(replace(original, theme=theme))
            app.processEvents()
            assert viewer.navigation.workspace_snapshot() == before
            assert manager.choice == theme
            assert (app.palette().windowText().color().lightness() > app.palette().window().color().lightness()) == (theme == "dark")
            pixmap = viewer.viewer_toolbar.fusion_button.icon().pixmap(24, 24, QIcon.Mode.Normal)
            assert not pixmap.isNull()
            assert viewer.viewports[0].image_label.grab().toImage().pixelColor(2, 2).name() == "#000000"
    finally:
        viewer.controller.set_user_preferences(original)


@pytest.mark.parametrize("legacy", ["view", "fusion"])
def test_old_project_palette_selection_maps_to_segment_without_changing_cells(app, viewer, tmp_path, legacy):
    populate(viewer, tmp_path / "image.nii")
    before = viewer.navigation.workspace_snapshot()
    state = replace(viewer.project_presentation(), palette=legacy,
                    palette_scrolls={legacy: (0, 200)})
    viewer.tool_palettes.restore_presentation(state)
    assert viewer.tool_palettes.current_key() == "segment"
    assert viewer.navigation.workspace_snapshot() == before
