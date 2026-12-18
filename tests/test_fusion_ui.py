import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from dataclasses import replace
import pytest
from pydicom.uid import generate_uid
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from piriview.core.fusion import FusionDisplay
from piriview.ui.collage import CollageLayout
from piriview.ui.fusion_window import FusionWindow
from piriview.ui.main_window import MainWindow
from sync_fixtures import write_sync_pair
from test_phase6_ui import pixel_position
from test_scroll_sync_ui import wheel


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def viewer(app, tmp_path):
    ids = write_sync_pair(tmp_path, enhanced_pet=True, pet_options={'frame_uid': generate_uid()})
    window = MainWindow()
    window.controller.open_dicom_folder(tmp_path)
    for cell, dataset_id in enumerate(ids):
        window.controller.assign_series_to_cell(dataset_id, cell_id=cell)
    window.show()
    app.processEvents()
    yield window, ids
    window.close()
    window.deleteLater()
    app.processEvents()


def create_fusion(app, window):
    dialog = FusionWindow(window.controller, window)
    dialog.show()
    app.processEvents()
    assert dialog._ready
    assert not dialog.commit_button.isEnabled()
    dialog.confirm.click()
    dialog.commit_button.click()
    recipe = dialog.result_descriptor
    assert recipe is not None
    dialog.close()
    dialog.deleteLater()
    window.controller.assign_series_to_cell(recipe.dataset_id, cell_id=2)
    window.controller.assign_series_to_cell(recipe.dataset_id, cell_id=3)
    window.controller.select_cell(2)
    app.processEvents()
    return recipe


def move(widget, point):
    QApplication.sendEvent(widget, QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(point),
        QPointF(widget.mapToGlobal(point)), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))


def curtain_point(view, fraction):
    rect = view.image_label.image_rect()
    return (QPointF(view.image_label.pos()) + QPointF(rect.left() + rect.width()*fraction, rect.center().y())).toPoint()


def test_setup_preview_cancel_manual_commit_and_series_list(app, viewer):
    window, ids = viewer
    before = window.navigation.snapshot()
    dialog = FusionWindow(window.controller, window)
    dialog.show()
    app.processEvents()
    assert len(dialog.views) == 3 and all(v.image_label.pixmap() for v in dialog.views)
    wheel(dialog.views[1], 1)
    dialog.manual_box.click()
    dialog.translations[2].setValue(2)
    dialog._refresh()
    assert window.navigation.snapshot() == before
    assert len(window.controller.series_catalog()) == 2
    assert window.imaging.coordinate_link(*ids) is None
    dialog.reject()
    dialog.deleteLater()
    recipe = create_fusion(app, window)
    assert window.series_list.count() == 3
    assert window.series_list.item(2).data(Qt.ItemDataRole.UserRole) == recipe.dataset_id
    window.viewer_toolbar.open_panel("fusion")
    app.processEvents()
    assert window.fusion_panel.isVisible()
    assert window.wl_preset_combo.isEnabled() and window.fused_pet_controls.isEnabled()
    assert window.slice_slider.maximum() == 8
    edit = FusionWindow(window.controller, window, existing_id=recipe.dataset_id)
    assert not edit.ct_combo.isEnabled() and not edit.pet_combo.isEnabled()
    assert edit.commit_button.text() == 'Apply pair alignment'
    edit.manual_box.click()
    edit.translations[2].setValue(2)
    edit.confirm.click()
    edit.commit_button.click()
    assert len(window.controller.series_catalog()) == 3
    assert window.imaging.coordinate_transform(ids[1], ids[0]).translation == (0, 0, 2)
    edit.deleteLater()


def test_fusion_controls_change_one_cell_and_reset_correct_source(app, viewer):
    window, ids = viewer
    create_fusion(app, window)
    peer = window.navigation.state(3).snapshot()
    window.fusion_controls.opacity.setValue(80)
    window.fusion_controls.curtain.click()
    window.fusion_controls.position.setValue(25)
    window.fused_pet_controls.minimum_edit.setText('0.1')
    window.fused_pet_controls.maximum_edit.setText('3')
    window.fused_pet_controls.apply_button.click()
    window.wl_preset_combo.setCurrentText('Lung')
    window.wl_preset_combo.textActivated.emit('Lung')
    assert window.navigation.fusion_display(2) == FusionDisplay(.8, True, .25)
    assert window.navigation.state(3).snapshot() == peer
    assert window.navigation.pet_display(2).maximum == 3
    assert window.controller.window_level_for_cell(2) == (-600, 1500)
    window.fused_pet_controls.reset_button.click()
    assert window.navigation.pet_display(2).maximum < 10  # PET data, never CT HU
    window.controller.select_cell(3)
    assert window.fusion_controls.opacity.value() == 50
    window.controller.select_cell(0)
    assert not window.fusion_panel.isVisible()


def test_curtain_handle_drag_does_not_trigger_crosshair_or_wl_and_stale_drag_cancels(app, viewer):
    window, ids = viewer
    recipe = create_fusion(app, window)
    view = window.viewports[2]
    window.fusion_controls.curtain.click()
    window.crosshair_tool_button.setChecked(True)
    app.processEvents()
    before = window.navigation.snapshot()
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=curtain_point(view, .5))
    move(view, curtain_point(view, .8))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=curtain_point(view, .8))
    assert window.navigation.fusion_display(2).curtain_position == pytest.approx(.8, abs=.015)
    assert window.navigation.crosshair() is None
    assert window.navigation.state(2).slice_index == before['cells'][2]['slice_index']
    assert window.navigation.state(3).snapshot() == before['cells'][3]
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=pixel_position(view, 2, 2))
    assert window.navigation.crosshair() is not None
    # Reassignment invalidates a pressed curtain gesture, including queued moves.
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=curtain_point(view, .8))
    window.controller.assign_series_to_cell(ids[0], cell_id=2)
    replacement = window.navigation.snapshot()
    move(view, curtain_point(view, .2))
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=curtain_point(view, .2))
    assert window.navigation.snapshot() == replacement


@pytest.mark.parametrize('layout', list(CollageLayout))
def test_fusion_scroll_slider_slab_and_hidden_displays_in_all_layouts(app, viewer, layout):
    window, ids = viewer
    recipe = create_fusion(app, window)
    window.controller.assign_series_to_cell(recipe.dataset_id, cell_id=0)
    window.controller.set_fusion_display(0, FusionDisplay(.6, True, .3))
    for cell in range(4):
        window.controller.set_scroll_sync_member(cell, True)
    window.controller.set_scroll_sync_enabled(True)
    window.layout_buttons.setCurrentIndex(window.layout_buttons.findData(layout))
    window.controller.select_cell(0)
    before = window.navigation.snapshot()
    window.slice_slider.setValue(6)
    assert window.navigation.state(0).slice_index == 6
    assert window.navigation.fusion_display(0) == FusionDisplay(.6, True, .3)
    for cell in range(4):
        if cell not in layout.cell_ids:
            assert window.navigation.state(cell).snapshot() == before['cells'][cell]
        elif cell == 1:
            assert window.navigation.state(1).slice_index == 3
    window.resize(1200, 650)
    app.processEvents()
    window.viewer_toolbar.open_panel("fusion")
    scroll = window.viewer_toolbar.panels["fusion"].scroll
    scroll.ensureWidgetVisible(window.edit_alignment_button)
    app.processEvents()
    assert window.height() == 650
    assert scroll.viewport().rect().contains(window.edit_alignment_button.mapTo(scroll.viewport(), window.edit_alignment_button.rect().center()))


@pytest.mark.parametrize('height', (650, 800))
def test_fusion_toolbar_reveals_pet_display_and_updates_only_selected_cell(app, viewer, height):
    from piriview.core.display import PetColormap
    from test_scroll_sync_ui import image_center_color
    window, ids = viewer
    create_fusion(app, window)
    window.resize(1280, height)
    window.controller.select_cell(0)  # Plain CT: fusion controls start hidden.
    window.tool_palettes.buttons["segment"].click()
    app.processEvents()
    before = window.navigation.snapshot()
    ct_display = window.controller.window_level_for_cell(2)
    window.controller.select_cell(2)
    QTest.mouseClick(window.viewer_toolbar.fusion_button, Qt.MouseButton.LeftButton)
    scroll = window.viewer_toolbar.panels["fusion"].scroll
    app.processEvents()
    assert window.controller.active_cell_id() == 2
    assert window.tool_palettes.current_key() == "segment"
    controls = window.fused_pet_controls
    for widget in (controls.minimum_edit, controls.maximum_edit, controls.colormap_combo):
        rect = scroll.viewport().rect()
        assert rect.contains(widget.mapTo(scroll.viewport(), widget.rect().topLeft()))
        assert rect.contains(widget.mapTo(scroll.viewport(), widget.rect().bottomRight()))
    controls.minimum_edit.setText('0.1')
    controls.maximum_edit.setText('3')
    QTest.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)
    controls.colormap_combo.setCurrentIndex(controls.colormap_combo.findData(PetColormap.GRAYSCALE))
    color = image_center_color(window.viewports[2])
    assert color.red() == color.green() == color.blue()
    controls.colormap_combo.setCurrentIndex(controls.colormap_combo.findData(PetColormap.HOT))
    color = image_center_color(window.viewports[2])
    assert color.red() != color.blue()
    assert window.navigation.pet_display(2).maximum == 3
    assert window.controller.window_level_for_cell(2) == ct_display
    for cell in (0, 1, 3):
        assert window.navigation.state(cell).snapshot() == before['cells'][cell]
    assert window.navigation.state(2).slice_index == before['cells'][2]['slice_index']
    assert not hasattr(window.viewports[0], "pet_display_button")
    # The CT shortcut opens Display settings without changing cells.
    window.fusion_palette.ct_button.click()
    app.processEvents()
    assert window.viewer_toolbar.panels["display"].isVisible()
    scroll = window.viewer_toolbar.panels["display"].scroll
    assert window.controller.active_cell_id() == 2
    assert window.wl_preset_combo.isVisible() and window.wl_preset_combo.isEnabled()
    assert scroll.viewport().rect().contains(
        window.wl_preset_combo.mapTo(scroll.viewport(), window.wl_preset_combo.rect().center()))
    window.wl_preset_combo.setCurrentText("Lung")
    window.wl_preset_combo.textActivated.emit("Lung")
    assert window.controller.window_level_for_cell(2) == (-600, 1500)
    assert window.navigation.pet_display(2).maximum == 3
