"""Real mouse/keyboard ruler editing alongside the existing collage tools."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from piriview.core.slab import SlabMode, SlabSettings
from piriview.ui.measurement_overlay import screen_geometry
from test_phase6_ui import app, viewer, pixel_position
from test_fusion_ui import viewer as fusion_viewer, create_fusion, move
from test_measurements import draw


def drag(view, start, end):
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    move(view, end)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)


def test_draw_edit_cancel_delete_and_keyboard_history(app, viewer):
    panel = viewer.measurement_presenter
    viewer.tool_palettes.select("measure")
    panel.ruler_button.click()
    view = viewer.viewports[0]
    original_nav = viewer.navigation.workspace_snapshot()
    start, end = pixel_position(view, 0, 0), pixel_position(view, 2, 3)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    move(view, end)
    assert not viewer.controller.measurements.records()
    assert view.image_label.measurement_overlays[0].draft
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    saved = viewer.controller.measurements.records()[0]
    assert saved.length_mm == pytest.approx((16 + 2.25)**.5, abs=.06)
    assert viewer.navigation.workspace_snapshot() == original_nav
    assert panel.list.count() == 1 and panel.list.currentItem().data(Qt.ItemDataRole.UserRole) == saved.annotation_id
    # Endpoints are screen-sized handles; each completed drag makes one history entry.
    drag(view, end, pixel_position(view, 3, 4))
    edited = viewer.controller.measurements.records()[0]
    assert edited.annotation_id == saved.annotation_id and edited.length_mm > saved.length_mm
    QTest.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert viewer.controller.measurements.records() == (saved,)
    QTest.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert viewer.controller.measurements.records() == (edited,)
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 3, 4))
    move(view, pixel_position(view, 1, 1))
    QTest.keyClick(view, Qt.Key.Key_Escape)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 1, 1))
    assert viewer.controller.measurements.records() == (edited,)
    QTest.keyClick(view, Qt.Key.Key_Delete)
    assert not viewer.controller.measurements.records()
    QTest.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert viewer.controller.measurements.records() == (edited,)


def test_zoom_pan_select_label_and_other_plane_list_never_copy_measurements(app, viewer):
    c = viewer.controller
    c.set_orientation(1, "axial")
    c.set_slice(1, c.navigation.state(0).slice_index)
    saved = draw(c)
    panel = viewer.measurement_presenter
    viewer.tool_palettes.select("measure")
    panel.select_button.click()
    c.change_view(0, "zoom", steps=2)
    c.change_view(0, "pan", x=.05, y=.05)
    app.processEvents()
    view = viewer.viewports[0]
    overlay = view.image_label.measurement_overlays[0]
    _, _, label = screen_geometry(view.image_label, overlay)
    point = (label.center() + view.image_label.pos()).toPoint()
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
    assert c.measurements.selected_id == saved.annotation_id
    assert c.measurements.records() == (saved,)
    assert len(viewer.viewports[1].image_label.measurement_overlays) == 1
    assert not viewer.viewports[3].image_label.measurement_overlays
    c.set_slice(0, 0)
    assert not view.image_label.measurement_overlays
    assert "Click to recall in the active cell" in panel.list.item(0).toolTip()
    c.select_cell(3)
    assert panel.list.count() == 1 and panel.delete_button.isEnabled()


@pytest.mark.parametrize("change", ["orientation", "replace", "tool", "maximize"])
def test_mouse_draft_cancels_on_view_replacement_and_tool_changes(app, viewer, tmp_path, change):
    from test_file_import import open_images, write_nifti
    viewer.measurement_presenter.ruler_button.click()
    view = viewer.viewports[0]
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 0, 0))
    move(view, pixel_position(view, 2, 3))
    assert viewer.controller.measurements.draft
    if change == "orientation": viewer.controller.set_orientation(0, "coronal")
    elif change == "replace": open_images(viewer.controller, [write_nifti(tmp_path / "new.nii")], replace_workspace=True)
    elif change == "tool": viewer.crosshair_tool_button.click()
    elif change == "maximize": viewer._toggle_cell_maximized(2)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=QPoint(50, 50))
    assert not viewer.controller.measurements.records() and viewer.controller.measurements.draft is None


def test_fusion_ruler_uses_ct_reference_and_wins_over_curtain_when_enabled(app, fusion_viewer):
    window, ids = fusion_viewer
    create_fusion(app, window)
    window.fusion_controls.curtain.click()
    window.measurement_presenter.ruler_button.click()
    view = window.viewports[2]
    before = window.navigation.fusion_display(2)
    drag(view, pixel_position(view, 2, 3.5), pixel_position(view, 4, 5))
    item = window.controller.measurements.records()[0]
    assert item.source_id == ids[0]
    assert "CT + overlay" in window.measurement_presenter.source_label.text()
    assert window.navigation.fusion_display(2) == before
    assert not window.viewports[1].image_label.measurement_overlays  # PET remains a separate source.
    assert window.viewports[0].image_label.measurement_overlays
    window.controller.set_slab(2, SlabSettings(SlabMode.MIP, 10))
    assert window.measurement_presenter.ruler_button.isEnabled()
    assert window.controller.measurement_tools.target(2).view.display.slab_mode == "MIP"
    assert window.viewports[2].image_label.measurement_overlays


def test_measure_palette_selection_and_list_do_not_resample(app, viewer, monkeypatch):
    item = draw(viewer.controller)
    def fail(*args, **kwargs):
        pytest.fail("Measurement selection/history must only repaint overlays")
    monkeypatch.setattr(viewer.controller, "viewport_frame", fail)
    panel = viewer.measurement_presenter
    panel.list.setCurrentRow(-1)
    panel.list.setCurrentRow(0)
    assert viewer.controller.measurements.selected_id == item.annotation_id
    panel.delete_button.click()
    panel.undo_button.click()
    assert viewer.controller.measurements.records() == (item,)
