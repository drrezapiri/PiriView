"""Real mouse/keyboard painting, owner isolation and Elements presentation."""
import numpy as np
import pytest
from PySide6.QtCore import Qt, QRect
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog, QColorDialog, QFileDialog, QDialog, QDialogButtonBox, QScrollArea
from PySide6.QtGui import QColor, QFont
from piriview.core.slab import SlabMode, SlabSettings
from piriview.preferences import PreferencesService, JsonPreferencesStore
from piriview.imaging.file_loader import load_file
from piriview.segmentation.exporting import NRRD_FILTER
from piriview.ui.segment_editing import CombineSegmentationsDialog, ElementsDialog
from piriview.ui.segmentation_controls import SegmentationControls
from piriview.ui.flow_layout import FlowLayout
from test_roi_ui import app as app, viewer as viewer, roi_viewer as roi_viewer
from test_measurement_ui import drag, pixel_position
from test_fusion_ui import move
from qt_events import hover
from test_project import save, reload_into


@pytest.mark.parametrize("point_size", [9, 16])
def test_segmentation_palette_actions_fit_narrow_and_resized_panel(app, point_size):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    controls = SegmentationControls()
    font = QFont(controls.font()); font.setPointSize(point_size)
    controls.setFont(font)
    scroll.setWidget(controls)
    try:
        # Existing text actions/forms retain their platform/font minimum width.
        # Exercise the narrowest legal panel, not a Linux-specific font metric.
        narrow = max(240, controls.minimumSizeHint().width()
                     + scroll.verticalScrollBar().sizeHint().width() + 2 * scroll.frameWidth())
        for width in (narrow, max(520, narrow + 200), narrow):
            scroll.resize(width, 500)
            scroll.show()
            app.processEvents()
            assert scroll.horizontalScrollBar().maximum() == 0
            for button in (controls.new_button, controls.new_label_button,
                    controls.combine_button, controls.brush_button,
                    controls.eraser_button, controls.rename_button,
                    controls.color_button, controls.delete_button,
                    controls.undo_button, controls.redo_button,
                    controls.prediction_details_button):
                assert button.mapTo(controls, button.rect().topRight()).x() < controls.width()
        actions = next(controls.layout().itemAt(i).layout() for i in range(controls.layout().count())
                       if isinstance(controls.layout().itemAt(i).layout(), FlowLayout))
        assert actions.heightForWidth(100) > actions.heightForWidth(300)
        for width in (100, 300):
            actions.setGeometry(QRect(0, 0, width, actions.heightForWidth(width)))
            buttons = [item.widget() for item in actions.items]
            assert [(b.y(), b.x()) for b in buttons] == sorted((b.y(), b.x()) for b in buttons)
            assert all(b.width() == 32 and b.height() == 32 and b.toolTip() for b in buttons)
            assert all(b.x() + b.width() <= width for b in buttons)
    finally:
        scroll.close()


@pytest.fixture
def segment_viewer(roi_viewer, app, monkeypatch):
    w=roi_viewer
    w.tool_palettes.select('segment')
    monkeypatch.setattr(QInputDialog,'getText',lambda *args,**kwargs:('Test region',True))
    w.segment_controls.new_button.click()
    app.processEvents()
    assert w.controller.segmentation.selected is None
    w.segment_controls.new_label_button.click()
    app.processEvents()
    assert w.controller.segmentation.selected is not None
    return w


def test_real_stroke_preview_commit_undo_cursor_and_escape(app,segment_viewer):
    w=segment_viewer;c=w.controller;p=w.segment_controls;v=w.viewports[2]
    p.diameter.setValue(3)
    p.brush_button.click();app.processEvents()
    before=c.navigation.workspace_snapshot()
    start,end=pixel_position(v,10,10),pixel_position(v,10,20)
    QTest.mouseMove(v,pixel_position(v,9,9));app.processEvents()
    QTest.mouseMove(v,start);app.processEvents()
    hover(v, start); app.processEvents()
    assert v.image_label.brush_cursor is not None
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=start)
    move(v,end)
    assert c.segmentation.stroke is not None and not c.segmentation.maps()[0].values.any()
    assert c.viewport_frame(2).label_planes[0].values.any()
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=end)
    saved=c.segmentation.maps()[0].values.copy()
    assert saved.any() and c.segmentation.stroke is None
    assert c.navigation.workspace_snapshot()==before and not c.measurements.records()
    QTest.keyClick(v,Qt.Key.Key_Z,Qt.KeyboardModifier.ControlModifier)
    assert not c.segmentation.maps()[0].values.any()
    QTest.keyClick(v,Qt.Key.Key_Y,Qt.KeyboardModifier.ControlModifier)
    np.testing.assert_array_equal(c.segmentation.maps()[0].values,saved)
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,20,20))
    QTest.keyClick(v,Qt.Key.Key_Escape)
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,20,20))
    np.testing.assert_array_equal(c.segmentation.maps()[0].values,saved)
    p.eraser_button.click()
    drag(v,start,end)
    assert np.count_nonzero(c.segmentation.maps()[0].values)<np.count_nonzero(saved)
    p.undo_button.click();np.testing.assert_array_equal(c.segmentation.maps()[0].values,saved)


def test_threshold_brush_mode_filters_source_values_and_keeps_physical_cursor(app, segment_viewer):
    w = segment_viewer; c = w.controller; p = w.segment_controls; v = w.viewports[2]
    c.select_cell(2)
    _, _, _, dataset = c.segment_tools.source(2)
    from piriview.imaging.mpr import extract_plane
    state = c.navigation.state(2)
    pixels = extract_plane(dataset, state.orientation, state.slice_index).pixels
    first, second = float(pixels[10, 10]), float(pixels[10, 11])
    assert first != second

    p.mode_combo.setCurrentIndex(p.mode_combo.findData('semi_auto'))
    p.threshold_minimum.setValue(first)
    p.threshold_maximum.setValue(first)
    assert p.threshold_widget.isVisible() and p.threshold_range_label.text() == 'Intensity range'
    assert p.brush_button.text() == 'Threshold Brush +'
    assert p.eraser_button.text() == 'Threshold Brush −'
    p.diameter.setValue(1)
    p.brush_button.click(); app.processEvents()
    assert p.brush_button.isChecked(), p.status.text()
    assert v.segment_mode, p.status.text()
    assert v.segment_radii is not None, p.status.text()
    QTest.mouseMove(v, pixel_position(v, 9, 9)); app.processEvents()
    QTest.mouseMove(v, pixel_position(v, 10, 10)); app.processEvents()
    hover(v, pixel_position(v, 10, 10)); app.processEvents()
    assert v.image_label.brush_cursor is not None
    drag(v, pixel_position(v, 10, 10), pixel_position(v, 10, 11))
    plane = c.viewport_frame(2).label_planes[0].values
    assert plane[10, 10] == c.segmentation.selected[1] and plane[10, 11] == 0
    assert 'original source values' in p.status.text()
    p.undo_button.click()
    assert not c.segmentation.maps()[0].values.any()

    p.threshold_minimum.setValue(second + 1)
    p.threshold_maximum.setValue(second)
    assert v.image_label.brush_cursor is None
    assert 'Minimum threshold' in p.status.text()
    p.mode_combo.setCurrentIndex(p.mode_combo.findData('manual'))
    assert not p.threshold_widget.isVisible() and not p.brush_button.isChecked()


def test_list_properties_locks_and_tool_exclusivity(app,segment_viewer,monkeypatch):
    w=segment_viewer;c=w.controller;p=w.segment_controls;v=w.viewports[2]
    item=p.tree.currentItem()
    assert item is not None and item.data(0,Qt.ItemDataRole.UserRole)==c.segmentation.selected
    p.rename_button.click();assert c.segmentation.label()[1].name=='Test region'
    monkeypatch.setattr(QColorDialog,'getColor',lambda *a,**k:QColor(10,80,190))
    p.color_button.click();assert c.segmentation.label()[1].color==(10,80,190)
    item.setCheckState(1,Qt.CheckState.Checked)
    assert c.segmentation.label()[1].locked
    p.brush_button.click()
    assert v.segment_mode and v.segment_radii is None
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,10,10))
    assert not c.segmentation.maps()[0].values.any()
    item.setCheckState(1,Qt.CheckState.Unchecked)
    item.setCheckState(0,Qt.CheckState.Unchecked)
    assert not c.segmentation.label()[1].visible
    item.setCheckState(0,Qt.CheckState.Checked)
    assert v.segment_radii is not None
    w.wl_tool_button.setChecked(True)
    assert not v.segment_mode and not p.brush_button.isChecked()
    p.brush_button.click();assert not w.wl_tool_button.isChecked()
    w.tool_palettes.select('measure')
    assert not v.segment_mode and v.image_label.brush_cursor is None


def test_stale_navigation_and_slab_cannot_paint(app,segment_viewer):
    w=segment_viewer;c=w.controller;p=w.segment_controls;v=w.viewports[2]
    p.brush_button.click()
    pos=pixel_position(v,10,10)
    QTest.mousePress(v,Qt.MouseButton.LeftButton,pos=pos)
    c.set_slice(2,3)
    QTest.mouseRelease(v,Qt.MouseButton.LeftButton,pos=pos)
    assert not c.segmentation.maps()[0].values.any()
    c.set_slab(2,SlabSettings(SlabMode.MIP,10))
    QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pos)
    assert not c.segmentation.maps()[0].values.any() and 'Slab Off' in p.status.text()


def test_elements_highlight_move_undo_and_saved_masks(app,segment_viewer,tmp_path,monkeypatch):
    w=segment_viewer;c=w.controller;p=w.segment_controls;v=w.viewports[2]
    p.diameter.setValue(1);p.brush_button.click()
    for row,col in ((5,5),(20,20)):
        QTest.mouseClick(v,Qt.MouseButton.LeftButton,pos=pixel_position(v,row,col))
    original=c.segmentation.maps()[0].values.copy()
    w.segment_presenter.disarm()
    d=ElementsDialog(w.segment_presenter,w)
    d.show();d.refresh_elements();app.processEvents()
    assert d.list.count()==2
    d.list.item(0).setSelected(True)
    assert len(c.viewport_frame(2).label_planes)==2
    np.testing.assert_array_equal(c.segmentation.maps()[0].values,original)
    d.move()
    assert len(c.segmentation.maps()[0].labels)==2
    p.undo_button.click();np.testing.assert_array_equal(c.segmentation.maps()[0].values,original)
    assert len(c.segmentation.maps()[0].labels)==1
    d.refresh_elements();d.list.item(0).setSelected(True)
    assert len(c.viewport_frame(2).label_planes)==2
    d.reject();d.deleteLater()
    assert len(c.viewport_frame(2).label_planes)==1
    path=tmp_path/'segments.piriview';save(c,path,w.project_presentation())
    reload_into(c,path)
    np.testing.assert_array_equal(c.segmentation.maps()[0].values,original)
    assert c.segmentation.selected is not None and not c.segmentation.can_undo


def test_brush_preferences_persist_and_failure_restores_control(app,segment_viewer,tmp_path,monkeypatch):
    w=segment_viewer;c=w.controller;p=w.segment_controls
    store=JsonPreferencesStore(tmp_path/'prefs.json')
    c.preferences=PreferencesService(store)
    p.diameter.setValue(8.5)
    assert PreferencesService(store).current.segment_brush_diameter_mm==8.5
    def fail(*args):raise PermissionError('Read only')
    monkeypatch.setattr(store,'save',fail)
    p.diameter.setValue(14)
    assert p.diameter.value()==8.5 and c.user_preferences().segment_brush_diameter_mm==8.5
    assert 'Read only' in p.status.text()


def test_selected_binary_export_from_segment_palette(app, segment_viewer, tmp_path, monkeypatch):
    w = segment_viewer; c = w.controller; p = w.segment_controls; v = w.viewports[2]
    p.diameter.setValue(1); p.brush_button.click()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=pixel_position(v, 5, 5))
    owner = c.segmentation.maps()[0].values.copy()
    target = tmp_path/'selected'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *args, **kwargs: (str(target), NRRD_FILTER))

    p.export_selected_action.trigger(); app.processEvents()

    exported = tmp_path/'selected.nrrd'
    assert exported.is_file()
    np.testing.assert_array_equal(load_file(exported)[0].pixels, owner != 0)
    np.testing.assert_array_equal(c.segmentation.maps()[0].values, owner)
    assert 'Exported selected.nrrd' in p.status.text()


def test_combine_button_creates_selected_multiclass_owner_for_3d(app, segment_viewer, monkeypatch):
    from piriview.ui import segment_editing
    w = segment_viewer; c = w.controller; p = w.segment_controls
    first = c.segmentation.selected
    stroke = lambda point: (c.segment_tools.gesture(2, 'begin', point, .51, False),
                            c.segment_tools.gesture(2, 'finish', point, .51, False))
    stroke((5., 5.))
    second = c.segment_tools.new(2, 'Right lung')
    stroke((10., 10.))
    c.segment_tools.changed(); app.processEvents()
    assert p.combine_button.isEnabled()

    class AcceptedCombination:
        def __init__(self, *args): pass
        def exec(self): return QDialog.DialogCode.Accepted
        def segmentation_ids(self): return first[0], second[0]
        def combined_name(self): return 'Both lungs'
        def overlap_policy(self): return 'error'
        def deleteLater(self): pass

    monkeypatch.setattr(segment_editing, 'CombineSegmentationsDialog', AcceptedCombination)
    p.combine_button.click(); app.processEvents()

    assert len(c.segmentation.maps()) == 3
    combined = c.segmentation.get(c.segmentation.selected[0])
    assert combined.name == 'Both lungs' and len(combined.labels) == 2
    assert c.three_d_state().segmentation_id == combined.segmentation_id
    np.testing.assert_array_equal(c.three_d_scene().mask_values, combined.values)
    assert 'Created Both lungs with 2 segments' in p.status.text()


def test_combine_dialog_requires_two_explicit_sources(app, segment_viewer):
    c = segment_viewer.controller
    current = c.segmentation.selected[0]
    c.segment_tools.new(2, 'Second owner')
    dialog = CombineSegmentationsDialog(c.segmentation.maps(), current)
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isEnabled() and dialog.segmentation_ids() == (current,)
    dialog.list.item(1).setCheckState(Qt.CheckState.Checked); app.processEvents()
    assert ok.isEnabled() and len(dialog.segmentation_ids()) == 2 and not dialog.status.text()
    dialog.name.clear(); app.processEvents()
    assert not ok.isEnabled() and 'Enter a name' in dialog.status.text()


def test_existing_destination_requires_explicit_move_and_updates_selection(app, segment_viewer):
    w = segment_viewer
    c, p = w.controller, w.segment_controls
    service = c.segmentation
    original = service.selected
    p.diameter.setValue(1)
    p.brush_button.click()
    for row, col in ((5, 5), (20, 20)):
        QTest.mouseClick(w.viewports[2], Qt.MouseButton.LeftButton,
                         pos=pixel_position(w.viewports[2], row, col))
    w.segment_presenter.disarm()
    c.segment_tools.new(2, "Other region", original[0])
    mask, target = service.label()
    c.segment_tools.select(2, original)
    dialog = ElementsDialog(w.segment_presenter, w)
    try:
        dialog.refresh_elements()
        assert dialog.destination.count() == 1
        assert dialog.destination.currentData() == (mask.segmentation_id, target.label_id)
        assert not dialog.destination.itemIcon(0).isNull()
        assert not dialog.existing_button.isEnabled()
        dialog.list.selectAll()
        assert dialog.existing_button.isEnabled()
        ml = sum(e.volume_ml for e in dialog.snapshot.elements)
        assert dialog.selection_summary.text() == f"2 selected · {ml:.3f} mL"
        dialog.reject()
        assert service.label()[0] is mask
        dialog.refresh_elements()
        dialog.list.selectAll()
        dialog.existing_button.click()
        assert dialog.list.count() == 0 and not dialog.existing_button.isEnabled()
        changed = service.label()[0]
        np.testing.assert_array_equal(changed.values == target.value, mask.values == original[1])
        p.undo_button.click()
        np.testing.assert_array_equal(service.label()[0].values, mask.values)
        p.redo_button.click()
        np.testing.assert_array_equal(service.label()[0].values, changed.values)
    finally:
        dialog.close()
